import json
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.ai_creator.whatif_script import Draft, Hero, Shot, Story, ai_hub, make_story


EXAMPLES = {
    "float": ("Nếu bạn có thể tắt trọng lực chỉ bằng một cái vỗ tay?", "Schwerelos", "Gravity",
              "ถ้าคุณปิดแรงโน้มถ่วงได้ล่ะ", "¿Y si desaparece la gravedad?", "Et si la gravité disparaissait ?"),
    "magnet": ("Nếu bạn biến thành nam châm?", "Du bist magnetisch!", "A human magnet",
               "ถ้าคุณกลายเป็นแม่เหล็ก", "¡Un IMÁN humano!", "Si tu étais un aimant"),
    "shrink": ("Nếu bạn thu nhỏ bằng ngón tay?", "Du schrumpfst!", "Shrink to thumb size",
               "ถ้าคุณตัวเล็กลง", "¿Y si te encoges?", "Et si tu rétrécissais ?"),
    "grow": ("Nếu bạn cao hơn cả tòa nhà?", "Ein Riese", "Growing taller",
             "ถ้าคุณกลายเป็นยักษ์", "Un gigante en casa", "Un GÉANT en ville"),
    "freeze": ("Nếu bạn có thể dừng thời gian?", "Die Zeit anhalten", "Freeze time",
               "ถ้าคุณหยุดเวลาได้", "Detener el tiempo", "Et si le temps s’arrêtait ?"),
    "jump": ("Nếu bạn có thể nhảy qua mái nhà?", "Springen", "Jump over rooftops",
             "ถ้าคุณกระโดดข้ามหลังคาได้", "Saltar por encima del tejado", "Un saut sur les toits"),
}
SHOT = dict(action="grow", camera="wide", emotion="wow", strength=.5, place="room",
            text="Look up!", seconds=2)


class StoryValidation(unittest.TestCase):
    def test_model_bounds(self):
        for patch_data in ({"idea": " "}, {"idea": "x"*1201}, {"language": "zz"},
                           {"provider": "automatic"}, {"seconds": 12}, {"seconds": "30"},
                           {"hero": {"name": " "}}, {"hero": {"shirt": "#FFF"}},
                           {"hero": {"hair": "#123ZZZ"}}, {"api_key": "bad"}):
            with self.subTest(patch=patch_data), self.assertRaises(ValidationError):
                Draft(**dict({"idea": "ok"}, **patch_data))
        for field, bad in (("seconds", 15.01), ("seconds", .49), ("strength", float("nan")),
                           ("strength", -.01), ("strength", 1.1), ("strength", True),
                           ("text", "x"*201), ("text", "a\x00b"), ("text", " "), ("action", "run"),
                           ("camera", "far"), ("place", "unknown"), ("emotion", "sad")):
            with self.subTest(field=field, value=bad), self.assertRaises(ValidationError):
                Shot(**dict(SHOT, **{field: bad}))

    def test_manual_edit_limits(self):
        info = {"title": "My edit", "idea": "Custom", "language": "en"}
        for n, seconds in ((1, .5), (36, 5), (12, 15)):
            Story(**info, shots=[dict(SHOT, seconds=seconds)] * n)
        for n, seconds in ((0, .5), (37, 1), (36, 5.01)):
            with self.assertRaises(ValidationError):
                Story(**info, shots=[dict(SHOT, seconds=seconds)] * n)
        with self.assertRaises(ValidationError):
            Story(**dict(info, title="a"*101), shots=[SHOT])


class StoryGeneration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch.object(ai_hub, "resolve_active_llm_credentials"))
        self.call = self.enterContext(patch.object(ai_hub, "call_llm_text"))

    async def test_all_local_cuts_are_timed_distinct_and_parallel(self):
        hero = Hero(name="Kim", skin="#ABC123")
        for power, ideas in EXAMPLES.items():
            for seconds, count in [(15, 6), (30, 8), (45, 11), (60, 14)]:
                parallel = []
                titles = set()
                translations = []
                for lang, idea in zip(("vi", "de", "en", "th", "es", "fr"), ideas, strict=True):
                    with self.subTest(idea=idea, seconds=seconds):
                        story = await make_story(Draft(idea=idea, language=lang, seconds=seconds, hero=hero))
                        self.assertEqual(story.language, lang)
                        titles.add(story.title)
                        translations.append([s.text for s in story.shots])
                        if lang == "th":
                            for text in [story.title, *translations[-1]]:
                                self.assertRegex(text, r"[ก-ฮ]")
                        self.assertEqual(story.hero, hero)
                        self.assertEqual(story.shots[0].action, power)
                        self.assertEqual(len(story.shots), count)
                        self.assertEqual(len({s.text for s in story.shots}), count)
                        self.assertAlmostEqual(sum(s.seconds for s in story.shots), seconds)
                        parallel.append([s.model_dump(exclude={"text"}) for s in story.shots])
                self.assertEqual(len(titles), 6)
                for phrases in zip(*translations, strict=True):
                    self.assertEqual(len(set(phrases)), 6)
                for cut in parallel[1:]:
                    self.assertEqual(parallel[0], cut)
        self.resolve.assert_not_called()
        self.call.assert_not_called()

    async def test_unrecognized_idea_never_sent_to_ai(self):
        draft = Draft(idea="  Tat   TRONG\nLUC! ")
        self.assertEqual((await make_story(draft)).shots[0].action, "float")
        with self.assertRaisesRegex(ValueError, "Ollama"):
            await make_story(Draft(idea="Bánh mì biết nói"))
        self.resolve.assert_not_called()
        self.call.assert_not_called()

    async def test_ai_override_and_fenced_response(self):
        content = dict(title="New", shots=[dict(SHOT, text=f"Line {i}") for i in range(6)])
        self.call.return_value = "```json\n" + json.dumps(content) + "\n```"
        for provider, engine, arg in (("cloud", "gemini", "auto"), ("cloud", "openai", "auto"),
                                      ("ollama", "ollama", "ollama")):
            self.resolve.return_value = {"engine": engine, "api_key": "private"}
            draft = Draft(idea="A curious cat", language="en", provider=provider, hero=Hero(name="Leo"))
            story = await make_story(draft)
            self.assertEqual(story.hero.name, "Leo")
            self.assertEqual(sum(s.seconds for s in story.shots), 15)
            self.resolve.assert_called_with(arg)
            prompt = self.call.call_args.args[1]
            self.assertEqual(json.loads(prompt)["shot_count"], 6)
            self.assertNotIn("private", prompt + story.model_dump_json())

    async def test_ai_translates_cover_titles_in_same_call(self):
        titles = {"fr":"En vol !","th":"บินแล้ว!","vi":"Bay nào!","de":"Abheben!","es":"¡A volar!"}
        self.resolve.return_value = {"engine":"ollama"}
        self.call.return_value = json.dumps(dict(title="Fly!", titles=titles,
                                               shots=[dict(SHOT, text=f"Line {i}") for i in range(6)]))
        result = await make_story(Draft(idea="Flying",language="en",provider="ollama"))
        self.assertEqual(result.titles,titles)
        self.call.assert_called_once()
        self.assertEqual(set(json.loads(self.call.call_args.args[1])["thumbnail_languages"]),set(titles))

    async def test_six_languages_share_the_same_idea(self):
        for code, name in (("th", "Thai"), ("es", "Spanish"), ("fr", "French")):
            with self.subTest(language=code):
                local_story = await make_story(Draft(idea=EXAMPLES["float"][0], language=code))
                self.resolve.return_value = {"engine": "ollama"}
                self.call.return_value = local_story.model_dump_json(include={"title", "shots"})
                ai_story = await make_story(Draft(idea=local_story.idea, language=code, provider="ollama"))
                self.assertEqual(ai_story, local_story)
                prompt = json.loads(self.call.call_args.args[1])
                self.assertEqual(prompt["language"], name)
                self.assertIn("syllables_per_shot" if code == "th" else "words_per_shot", prompt)

    async def test_localized_title_can_be_reused_as_an_idea(self):
        for power, ideas in EXAMPLES.items():
            for language in ("vi", "de", "en", "th", "es", "fr"):
                story = await make_story(Draft(idea=ideas[0], language=language))
                localized = await make_story(Draft(idea=story.title, language="fr"))
                self.assertEqual(localized.shots[0].action, power)

    async def test_thai_text_is_distinct_even_without_spaces(self):
        self.resolve.return_value = {"engine": "openai"}
        lines = ["ป่า", "ป้า", "ปา", "ฟ้า", "ฝน", "ลม"]
        self.call.return_value = json.dumps(dict(title="ฟ้า", shots=[dict(SHOT, text=t) for t in lines]))
        story = await make_story(Draft(idea="เรื่องเล่า", language="th", provider="cloud"))
        self.assertEqual([s.text for s in story.shots], lines)

    async def test_configuration_and_failures_are_explicit_and_redacted(self):
        draft = Draft(idea="Gravity", provider="ollama")
        for credentials in (None, {"engine": "openai"}):
            self.resolve.return_value = credentials
            with self.assertRaisesRegex(ValueError, "Ollama"):
                await make_story(draft)
        self.call.assert_not_called()
        self.resolve.return_value = {"engine": "ollama"}
        self.call.side_effect = RuntimeError("private credentials")
        with self.assertRaisesRegex(ValueError, "kết nối") as e:
            await make_story(draft)
        self.assertNotIn("private", str(e.exception))

    async def test_ai_output_is_untrusted(self):
        self.resolve.return_value = {"engine": "openai"}
        shots = [dict(SHOT, text=f"Line {i}") for i in range(6)]
        for response in ("not json", {"shots": shots},
                         {"title": "x", "shots": shots, "hero": {}},
                         {"title": "x", "shots": shots[:-1]},
                         {"title": "x", "shots": [SHOT]*6},
                         {"title": "x", "shots": [dict(shots[0], action="ball")] + shots[1:]},
                         {"title": "x", "shots": [dict(shots[0], seconds=0)] + shots[1:]}):
            self.call.return_value = json.dumps(response)
            with self.assertRaisesRegex(ValueError, "cấu trúc"):
                await make_story(Draft(idea="Gravity", provider="cloud"))
