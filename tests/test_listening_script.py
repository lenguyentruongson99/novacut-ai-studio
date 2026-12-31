"""Podcast script and subtitle tests. No network, API keys or speech models."""
import copy
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from app.ai_creator import listening_script as scripts


class ListeningScriptTests(unittest.TestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch.object(
            scripts.ai_hub, "resolve_active_llm_credentials", side_effect=lambda name: {
                "engine": "ollama" if name == "ollama" else "openai", "api_key": "not-a-real-key",
            },
        ))
        self.chat = self.enterContext(patch.object(scripts.ai_hub, "call_llm_text", side_effect=self.reply))
        self.translate = self.enterContext(patch(
            "app.translator._translate_google_gtx_context_batch",
            side_effect=lambda rows, target, source: [f"{target} {row}" for row in rows],
        ))
        self.requests = []

    def reply(self, system, prompt, credentials, **kwargs):
        self.assertIn("original", system)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertTrue(kwargs["json_mode"])
        data = json.loads(prompt)
        self.requests.append(data)
        chapter = data["chapter_index"]
        return json.dumps({
            "title": "One night", "subtitle": "Một đêm",
            "speakers": {"female": "Anna", "male": "Tom"}, "chapter": f"Part {chapter}",
            "summary": f"The travellers finish part {chapter}.",
            "lines": [
                {"speaker": "male" if i % 2 else "female", "text": f"Let's try {chapter} and {i}.",
                 "translation": f"Thử {chapter} và {i}."}
                for i in range(data["turns_required"])
            ],
        })

    def test_original_story_has_four_complete_unique_chapters(self):
        data = scripts.write_episode("Chuyến tàu cuối", "B1", "de", "vi", 630)
        self.assertEqual((data["title"], data["subtitle"]), ("Der letzte Zug", "Chuyến tàu cuối"))
        self.assertEqual(data["speakers"], {"female": "Mara", "male": "Jonas"})
        lines = data["lines"]
        self.assertEqual(len(lines), 96)
        chapters = list(dict.fromkeys(row["chapter"] for row in lines))
        self.assertEqual(len(chapters), 4)
        self.assertEqual([row["speaker"] for row in lines], ["female", "male"] * 48)
        self.assertEqual([row["chapter"] for row in lines], [ch for ch in chapters for _ in range(24)])
        for field in ("text", "translation"):
            self.assertEqual(len({row[field] for row in lines}), len(lines))
        for line in lines:
            self.assertTrue(7 <= len(line["text"].split()) <= 11)
            self.assertTrue(line["translation"])
        self.assertIn("gelben Koffer", lines[-1]["text"])
        self.resolve.assert_not_called()
        self.chat.assert_not_called()
        self.translate.assert_not_called()

    def test_all_edits_are_reversible_and_can_restore_subtitles_offline(self):
        for seconds, length in ((30, 4), (60, 10), (120, 20), (180, 30), (300, 46), (600, 90), (630, 96)):
            with self.subTest(seconds=seconds):
                source = scripts.write_episode("Der letzte Zug", "B1", "de", "vi", seconds)
                reverse = scripts.write_episode("Chuyến tàu cuối", "B1", "vi", "de", seconds)
                mono = scripts.write_episode("Der letzte Zug", "B1", "de", "", seconds)
                self.assertEqual(len(mono["lines"]), length)
                self.assertEqual(mono["subtitle"], "")
                self.assertTrue(all(row["translation"] == "" for row in mono["lines"]))
                self.assertEqual(scripts.translate_episode(source, "vi", "de"), reverse)
                self.assertEqual(scripts.translate_episode(reverse, "de", "vi"), source)
                self.assertEqual(scripts.translate_episode(mono, "de", "vi"), source)
                self.assertEqual(scripts.translate_episode(reverse, "de", ""), mono)
        self.assertEqual(scripts.translate_title("Chuyến tàu cuối", "de"), "Der letzte Zug")
        self.translate.assert_not_called()

    def test_invalid_options_never_send_anything(self):
        base = dict(idea="Der letzte Zug", level="B1", lang="de", second="vi", seconds=630)
        for bad in ({"idea": "Another story"}, {"idea": ""}, {"seconds": 630.0}, {"seconds": 29},
                    {"seconds": 5401}, {"seconds": 5400}, {"level": "C2"}, {"level": "A1"},
                    {"lang": "fr"}, {"lang": "pt-BR"}, {"second": "de"}, {"provider": "auto"}):
            with self.subTest(values=bad), self.assertRaises(ValueError):
                scripts.write_episode(**{**base, **bad})
        self.resolve.assert_not_called()
        self.translate.assert_not_called()
        self.chat.assert_not_called()

    def test_90_minutes_use_balanced_chapters_one_resolution_and_full_continuity(self):
        reports = []
        data = scripts.write_episode("A night bus", "C1", "en", "vi", 5400, "ollama",
                                     lambda pct, note: reports.append(pct))
        self.resolve.assert_called_once_with("ollama")
        self.assertEqual(len(self.requests), 35)
        self.assertEqual(len(data["lines"]), 822)
        self.assertEqual(reports, sorted(reports))
        self.assertEqual((reports[0], reports[-1]), (0, 100))
        self.assertEqual(sum(r["final_chapter"] for r in self.requests), 1)
        self.assertTrue(self.requests[-1]["final_chapter"])
        n = 0
        for index, request in enumerate(self.requests):
            self.assertEqual(request["chapter_index"], index + 1)
            self.assertIn(request["turns_required"], (22, 24))
            self.assertEqual(request["cefr"], "C1")
            self.assertEqual(len(request["earlier_chapters"]), index)
            if index:
                self.assertEqual(request["speakers"], data["speakers"])
                self.assertEqual(request["last_turns"], data["lines"][n-4:n])
                self.assertEqual(request["earlier_chapters"][-1], f"The travellers finish part {index}.")
            n += request["turns_required"]
        self.translate.assert_not_called()
        self.assertNotIn("not-a-real-key", str(data))

    def test_cloud_only_when_selected_and_monolingual_means_no_subtitles(self):
        for lang in scripts.LANGUAGES:
            with self.subTest(language=lang):
                board = scripts.write_episode("A new town", "B1", lang, "", 30, "cloud")
                self.assertEqual(self.requests[-1]["language"], scripts.LANGUAGES[lang])
                self.assertEqual(self.requests[-1]["translation_language"], "")
                self.assertTrue(all(not line["translation"] for line in board["lines"]))
                self.assertEqual(board["subtitle"], "")
        self.resolve.assert_called_with("auto")
        self.translate.assert_not_called()

    def test_writing_errors_do_not_leak_or_fall_back(self):
        self.resolve.side_effect = None
        self.resolve.return_value = None
        with self.assertRaisesRegex(ValueError, "Ollama"):
            scripts.write_episode("A night bus", "C1", "en", "vi", 30, "ollama")
        self.resolve.return_value = {"engine": "openai"}
        with self.assertRaisesRegex(ValueError, "Ollama"):
            scripts.write_episode("A night bus", "C1", "en", "vi", 30, "ollama")
        self.chat.assert_not_called()
        self.chat.side_effect = RuntimeError("private-key")
        with self.assertRaisesRegex(ValueError, "chương") as failed:
            scripts.write_episode("A night bus", "C1", "en", "vi", 30, "cloud")
        self.assertNotIn("private-key", str(failed.exception))
        self.chat.assert_called_once()
        self.translate.assert_not_called()

    def test_missing_or_invalid_turns_do_not_silently_produce_a_partial_episode(self):
        for defect in ("speaker", "translation", "length", "duplicate", "missing"):
            def broken(*args, **kwargs):
                data = json.loads(self.reply(*args, **kwargs))
                first = data["lines"][0]
                if defect == "speaker":
                    first["speaker"] = "male"
                if defect == "translation":
                    first["translation"] = "  "
                if defect == "length":
                    first["text"] = "One " * 20
                if defect == "duplicate":
                    first["text"] = data["lines"][1]["text"]
                if defect == "missing":
                    data["lines"].pop()
                return json.dumps(data)

            self.chat.side_effect = broken
            with self.subTest(defect=defect), self.assertRaisesRegex(ValueError, "Chương"):
                scripts.write_episode("A new town", "B1", "en", "vi", 30, "cloud")

    def test_new_tracks_are_translated_directly_from_original_and_keep_edits(self):
        source = scripts.write_episode("Der letzte Zug", "B1", "de", "vi", 180)
        source["lines"][0]["text"] = "Ist der Zug schon weg?"
        original = copy.deepcopy(source)
        progress = []
        output = scripts.translate_episode(source, "es", "fr", lambda pct, msg: progress.append(pct))
        self.assertEqual(source, original)
        self.assertEqual(progress[-1], 100)
        for call in self.translate.call_args_list:
            texts, language, source_code = call.args
            self.assertLessEqual(len(texts), 10)
            self.assertIn(language, ("es", "fr"))
            self.assertEqual(source_code, "de")
        for old, new in zip(source["lines"], output["lines"]):
            self.assertEqual(new["speaker"], old["speaker"])
            self.assertEqual(new["text"], "es " + old["text"])
            self.assertEqual(new["translation"], "fr " + old["text"])
            self.assertEqual(new["chapter"], "es " + old["chapter"])
        self.assertEqual(scripts.translate_title("Un billet", "it"), "it Un billet")
        self.translate.assert_called_with(["Un billet"], "it", "auto")

    def test_reviewed_english_dialogue_and_all_cover_titles_need_no_network(self):
        source = scripts.write_episode("Der letzte Zug", "B1", "de", "vi", 630)
        for lang in scripts.LANGUAGES:
            self.assertTrue(scripts.translate_title("Chuyến tàu cuối", lang))
        english = scripts.translate_episode(source, "en", "vi")
        self.assertEqual(english["title"], "The Last Train")
        self.assertEqual(len(english["lines"]), 96)
        self.assertIn("yellow suitcase", english["lines"][-1]["text"])
        self.assertEqual(scripts.translate_episode(english, "de", "vi"), source)
        self.translate.assert_not_called()

    def test_repeated_user_lines_preserve_each_translation_and_only_fill_blanks(self):
        episode = {"title": "My trip", "subtitle": "Chuyến đi", "lang": "en", "second": "vi",
                   "lines": [{"text": "Right!", "translation": translation, "speaker": role, "chapter": "1"}
                             for role, translation in (("female", "Rẽ phải!"), ("male", "Đúng rồi!"),
                                                       ("female", ""), ("male", "Đi bên phải!"))]}
        translated = scripts.translate_episode(episode, "en", "vi")
        self.translate.assert_called_once_with(["Right!"], "vi", "en")
        self.assertEqual([row["translation"] for row in translated["lines"]],
                         ["Rẽ phải!", "Đúng rồi!", "vi Right!", "Đi bên phải!"])
        reverse = scripts.translate_episode(translated, "vi", "en")
        self.assertEqual([row["text"] for row in reverse["lines"]],
                         [row["translation"] for row in translated["lines"]])
        self.assertEqual(self.translate.call_count, 1)
        self.assertEqual(episode["lines"][2]["translation"], "")

    def test_missing_socksio_uses_timed_google_request_once_and_reports_throttle(self):
        self.translate.side_effect = ImportError("Missing socksio")
        with patch.object(scripts, "urlopen") as request:
            response = MagicMock()
            response.read.return_value = json.dumps([[["⟦1⟧ A day in Berlin"]]]).encode()
            request.return_value.__enter__.return_value = response
            self.assertEqual(scripts.translate_title("Ein Tag in Berlin", "en"), "A day in Berlin")
            self.assertEqual(request.call_args.kwargs["timeout"], 12)
            self.assertTrue(request.call_args.args[0].full_url.startswith("https://translate.googleapis.com/"))
            request.side_effect = HTTPError("https://example.test", 429, "throttled", {}, None)
            with self.assertRaisesRegex(ValueError, "giới hạn"):
                scripts.translate_title("Ein Tag in Berlin", "en")
            self.assertEqual(request.call_count, 2)

    def test_translation_timeout_and_incomplete_batch_are_safe(self):
        source = scripts.write_episode("Der letzte Zug", "B1", "de", "", 30)
        del source["lang"]
        for bad in (None, [], ["one"]):
            self.translate.side_effect = None
            self.translate.return_value = bad
            with self.assertRaisesRegex(ValueError, "Google Dịch"):
                scripts.translate_episode(source, "fr", "es")
            self.assertEqual(self.translate.call_args.args[2], "auto")
        self.translate.side_effect = TimeoutError("private")
        with self.assertRaisesRegex(ValueError, "Google Dịch") as failed:
            scripts.translate_title("Station", "vi")
        self.assertNotIn("private", str(failed.exception))
