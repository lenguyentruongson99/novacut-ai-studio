"""Offline planning and deterministic handoffs across editable / cloud portions."""

import json
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.ai_creator import film_plan as plan


class FilmPlanTests(unittest.TestCase):
    def test_target_seconds_normalizes_count_and_duration_only_for_valid_presets(self):
        for seconds in (30, 60, 120, 180):
            for fields in ({}, {"count": 6, "duration": 8}, {"count": 999, "duration": 2}):
                brief = plan.FilmBrief(idea="Tàu vũ trụ", target_seconds=seconds, **fields)
                self.assertEqual((brief.count, brief.duration), (seconds // 5, 5))
                self.assertEqual(plan.FilmBrief.model_validate_json(brief.model_dump_json()), brief)
        for bad in ("60", 30.0, True, 45, -30, 0, [], {}):
            with self.subTest(value=bad), self.assertRaises(ValidationError):
                plan.FilmBrief(idea="Tàu vũ trụ", target_seconds=bad)
        custom = plan.FilmBrief(idea="Tàu vũ trụ", target_seconds=None, duration=7, count=9)
        self.assertEqual((custom.count, custom.duration), (9, 7))

    def test_every_timed_dialogue_is_complete_unique_and_continuous(self):
        from app.ai_creator.german_dialogues import SCRIPTS
        from app.ai_creator.german_local import SCENES

        self.assertEqual(set(SCENES), set(SCRIPTS))
        for key, (name, *_) in SCENES.items():
            self.assertEqual(len(SCRIPTS[key].strip().splitlines()), 36)
            for seconds in (30, 60, 120, 180):
                versions = set()
                for level in ("A1", "A2", "B1", "B2", "C1"):
                    with self.subTest(topic=key, seconds=seconds, level=level):
                        brief = plan.FilmBrief(idea=name, german_level=level, target_seconds=seconds)
                        portion = plan.plan_chunk(brief, 0, brief.count)
                        shots = portion.shots
                        self.assertEqual(len(shots) * brief.duration, seconds)
                        self.assertEqual(portion.hook, shots[0].narration)
                        self.assertEqual([s.speaker for s in shots], ["female", "male"] * (seconds // 10))
                        self.assertEqual(len({s.narration for s in shots}), brief.count)
                        self.assertEqual(len({s.translation for s in shots}), brief.count)
                        self.assertTrue(all(s.translation and s.narration for s in shots))
                        self.assertTrue(all(len(s.narration.split()) <= plan.german_word_limit(brief) for s in shots))
                        self.assertEqual([s.start for s in shots[1:]], [s.end for s in shots[:-1]])
                        versions.add(tuple(s.narration for s in shots))
                self.assertEqual(len(versions), 5)

    def test_timed_local_adventures_keep_their_ending_without_filler_or_repeated_turns(self):
        for idea, clue, ending in (
            ("Mèo vàng đi tìm chiếc chuông bạc ở chợ đêm", "tiếng chuông", "chiếc chuông bạc"),
            ("Lan đi tìm chú chó bị lạc", "dấu chân", "ôm chặt chú chó"),
            ("Hai anh em đi khám phá vũ trụ", "tín hiệu", "bình minh"),
        ):
            for seconds in (30, 60, 120, 180):
                with self.subTest(idea=idea, seconds=seconds):
                    brief = plan.FilmBrief(idea=idea, target_seconds=seconds)
                    shots = plan.plan_chunk(brief, 0, brief.count).shots
                    self.assertIn(clue, " ".join(s.narration for s in shots))
                    self.assertIn(ending, shots[-1].narration)
                    self.assertTrue(all(s.narration for s in shots))
                    self.assertEqual(len({s.narration for s in shots}), brief.count)
                    self.assertEqual(len({s.action for s in shots}), brief.count)
                    self.assertEqual([s.start for s in shots[1:]], [s.end for s in shots[:-1]])

    def test_timed_dialogue_can_be_resumed_mid_exchange(self):
        brief = plan.FilmBrief(idea="Đặt phòng khách sạn", german_level="B1", target_seconds=180)
        whole = plan.plan_chunk(brief, 0, 36).shots
        first = plan.plan_chunk(brief, 0, 13)
        second = plan.plan_chunk(brief, 13, 23, previous=first.shots[-1])
        self.assertEqual(first.shots + second.shots, whole)

    def test_publication_notes_from_idea_and_first_three_seconds(self):
        examples = (
            (
                "Mèo vàng đi tìm chiếc chuông bạc ở chợ đêm Hội An",
                "động vật",
                "chuông bạc",
                "chuông bạc",
            ),
            ("Quảng cáo chai nước hoa", "chọn chai nước hoa", "nước hoa", "nước hoa"),
            ("Minh pha cà phê", "pha cà phê", "pha cà phê", "cà phê"),
            (
                "Cách hỏi giá bằng tiếng Đức B1",
                "tiếng Đức trình độ B1",
                "tiếng Đức",
                "tiếng Đức",
            ),
        )
        for idea, audience, detail, hook in examples:
            with (
                self.subTest(idea=idea),
                patch.object(plan.ai_hub, "call_llm_text") as chat,
            ):
                brief = plan.FilmBrief(idea=idea, count=6, duration=8)
                board = plan.plan_chunk(brief, 0, 6)
                chat.assert_not_called()
                self.assertIn(audience, board.audience)
                self.assertIn(detail, board.purpose)
                self.assertIn(hook, board.hook)
                self.assertEqual(board.shots[0].narration, board.hook)
                self.assertLessEqual(len(board.hook.split()), 8)
                self.assertEqual(len(set(board.captions)), 3)
                self.assertTrue(all("\n" not in caption for caption in board.captions))
                self.assertIn(board.hook, board.captions[0])
                self.assertIn("3 giây đầu", board.shots[0].prompt)
                self.assertTrue(all("3 giây đầu" not in s.prompt for s in board.shots[1:]))

    def test_brief_overrides_timing_and_short_onscreen_beat(self):
        for duration in (1, 2, 3, 8):
            brief = plan.FilmBrief(
                idea="Lan mở chiếc hộp. Lan thấy một bức ảnh nhỏ bên trong chiếc hộp màu vàng.",
                count=2,
                duration=duration,
                audience="  Người\nxem  ",
                purpose="Kể chuyện",
            )
            board = plan.plan_chunk(brief, 0, 2)
            self.assertEqual((board.audience, board.purpose), ("Người xem", "Kể chuyện"))
            self.assertIn(f"{min(duration, 3)} giây đầu", board.shots[0].prompt)
            self.assertIn("chiếc hộp màu vàng", board.shots[1].action)
            self.assertTrue(all(len(s.narration.split()) <= duration * 2.7 for s in board.shots))
            self.assertLessEqual(len(board.hook.split()), min(duration, 3) * 2.7)

    def test_course_and_service_intros_use_a_demonstration_instead_of_packaging(self):
        for idea, audience, focus, demo in (
            (
                "Giới thiệu khóa luyện thi Goethe B1 cho người Việt",
                "Người Việt",
                "Goethe B1",
                "Học viên",
            ),
            (
                "Quảng cáo lớp học tiếng Đức B2 dành cho người mới",
                "Người mới",
                "tiếng Đức B2",
                "Học viên",
            ),
            ("Giới thiệu ứng dụng học từ vựng", "ứng dụng", "từ vựng", "điện thoại"),
            ("Giới thiệu dịch vụ pha cà phê", "dịch vụ", "pha cà phê", "điện thoại"),
        ):
            with self.subTest(idea=idea):
                brief = plan.FilmBrief(idea=idea, count=4, duration=6)
                board = plan.plan_chunk(brief, 0, 4)
                self.assertIn(audience, board.audience)
                self.assertIn(focus, board.purpose)
                self.assertIn(focus, " ".join(board.captions))
                self.assertTrue(all(s.narration for s in board.shots))
                self.assertIn("nhắn tin", board.shots[-1].narration.lower())
                self.assertIn(demo, board.shots[0].action)
                self.assertTrue(all("độ dày" not in s.prompt for s in board.shots))
                self.assertEqual(
                    [s.start for s in board.shots[1:]],
                    [s.end for s in board.shots[:-1]],
                )

    def test_ai_publication_copy_respects_brief_and_repairs_bad_metadata_in_one_call(
        self,
    ):
        brief = plan.FilmBrief(idea="Lan mở chiếc hộp.", count=1, audience="Học sinh")
        answer = {
            "title": "Hộp quà",
            "character": "Lan",
            "setting": "Sân nhà",
            "audience": "Nhóm người khác",
            "purpose": "Gợi tò mò",
            "hook": "Ai đã gửi chiếc hộp?",
            "captions": ["Chờ Lan mở hộp!", "Chờ Lan mở hộp.", None],
            "shots": [
                {
                    "index": 1,
                    "title": "Món quà",
                    "narration": "Lan mở hộp.",
                    "action": "Lan mở hộp",
                    "camera": "Máy tiến gần",
                    "start": "Hộp trên bàn",
                    "end": "Nắp hộp mở",
                }
            ],
        }
        with patch.object(plan.ai_hub, "call_llm_text", return_value=json.dumps(answer)) as chat:
            board = plan.plan_chunk(brief, 0, 1, creds={"engine": "ollama"})
        self.assertEqual(chat.call_count, 1)
        request = json.loads(chat.call_args.args[1])
        self.assertEqual((request["audience"], request["opening_seconds"]), ("Học sinh", 3))
        self.assertEqual(board.audience, brief.audience)
        self.assertEqual(board.purpose, answer["purpose"])
        self.assertEqual(board.hook, answer["hook"])
        self.assertEqual(board.shots[0].narration, board.hook)
        self.assertEqual(board.captions[0], answer["captions"][0])
        self.assertNotIn(answer["captions"][1], board.captions)
        self.assertEqual(len(set(board.captions)), 3)

    def test_input_beats_keep_their_order_and_anchors(self):
        brief = plan.FilmBrief(
            idea="1. Lan đi dọc bến cảng.\n2. Lan nhặt tờ giấy.\n- Lan mở tờ giấy.",
            count=3,
            character="Lan mặc áo xanh\nđeo kính",
            setting="Bến tàu Cát Lái",
            style="Tranh màu nước",
            duration=5,
            ratio="16:9",
        )
        with patch.object(plan.ai_hub, "call_llm_text") as remote:
            board = plan.plan_chunk(brief, 0, 3)
            remote.assert_not_called()
        self.assertEqual(
            [shot.action for shot in board.shots],
            ["Lan đi dọc bến cảng", "Lan nhặt tờ giấy", "Lan mở tờ giấy"],
        )
        self.assertEqual(board.character, "Lan mặc áo xanh đeo kính")
        for i, shot in enumerate(board.shots):
            self.assertEqual(shot.index, i + 1)
            self.assertEqual(len(shot.prompt.splitlines()), 1)
            for anchor in (
                brief.character,
                brief.setting,
                brief.style,
                "5 giây",
                "16:9",
                shot.start,
                shot.action,
                shot.end,
                shot.camera,
            ):
                self.assertIn(anchor, shot.prompt)
            if i:
                self.assertEqual(shot.start, board.shots[i - 1].end)

    def test_local_film_uses_the_subject_and_action_not_a_stock_cast(self):
        examples = (
            ("Chú mèo đi tìm nhà trong đêm mưa", "Chú mèo", "dấu vết", "nhà"),
            ("Nam bước trong sương gặp cô bán hoa", "Nam", "cô bán hoa", "sương"),
            ("Lan đạp xe qua thung lũng", "Lan", "đạp xe", "phía xa"),
            ("Quảng cáo chai nước hoa", "chai nước hoa", "bề mặt", "đường viền"),
            ("Minh pha cà phê", "Minh", "cà phê", "đong"),
        )
        for idea, who, middle, detail in examples:
            with self.subTest(idea=idea):
                board = plan.plan_chunk(plan.FilmBrief(idea=idea), 0, 6)
                self.assertEqual(board.character, who)
                text = " ".join(s.action for s in board.shots)
                self.assertIn(middle, text)
                self.assertIn(detail, text)
                self.assertEqual(len({s.narration for s in board.shots}), 6)
                self.assertNotIn("Minh Anh", text)

    def test_full_batch_matches_paged_generation(self):
        brief = plan.FilmBrief(idea="Chú mèo đi tìm chủ giữa đêm mưa", count=1000)
        board = plan.plan_chunk(brief, 0, 1000)
        self.assertEqual(len({s.prompt for s in board.shots}), 1000)
        self.assertEqual([s.index for s in board.shots], list(range(1, 1001)))
        self.assertEqual([s.start for s in board.shots[1:]], [s.end for s in board.shots[:-1]])
        next_brief = brief.model_copy(update={"character": board.character, "setting": board.setting})
        page = plan.plan_chunk(next_brief, 992, 8, board.shots[991])
        self.assertEqual(page.shots, board.shots[-8:])
        follow = plan.plan_chunk(
            plan.FilmBrief(idea="Chú mèo trở về", count=1),
            0,
            1,
            previous=page.shots[-1],
        )
        self.assertEqual(follow.shots[0].start, page.shots[-1].end)

    def test_invalid_inputs(self):
        for kwargs in (
            {"count": 1001},
            {"count": 0},
            {"duration": 0},
            {"idea": "  "},
            {"idea": "a" * 20001},
            {"audience": "x" * 241},
            {"purpose": "x" * 241},
        ):
            with self.assertRaises(ValidationError):
                plan.FilmBrief(**{"idea": "Phố cổ", **kwargs})
        brief = plan.FilmBrief(idea="Hội An", count=3)
        for start, size in ((-1, 1), (0, 0), (0, 4), (1, 2)):
            with self.assertRaises(ValueError):
                plan.plan_chunk(brief, start, size)

    def test_ai_continuation_enforces_locked_fields_and_builds_prompts_locally(self):
        brief = plan.FilmBrief(idea="Linh hái hoa", count=3, setting="Đồi chè", character="Linh áo tím")
        previous = plan.plan_chunk(brief, 0, 1).shots[0]
        response = {
            "title": "Buổi sáng",
            "character": "Nhân vật khác",
            "setting": "Nơi khác",
            "shots": [
                {
                    "index": n,
                    "title": "Hái hoa",
                    "narration": "Hoa đã nở.",
                    "action": f"Hái bông thứ {n}",
                    "start": "Sai khung đầu",
                    "end": f"Tay cầm {n} bông",
                    "camera": "Máy nghiêng\nnhẹ",
                    "prompt": "Prompt cũ",
                }
                for n in (2, 3)
            ],
        }
        creds = {"api_key": "offline-secret"}
        with patch.object(plan.ai_hub, "call_llm_text", return_value=json.dumps(response)) as chat:
            page = plan.plan_chunk(brief, 1, 2, previous, creds)
        self.assertTrue(chat.call_args.kwargs["json_mode"])
        self.assertEqual(json.loads(chat.call_args.args[1])["previous"]["end"], previous.end)
        self.assertNotIn(creds["api_key"], chat.call_args.args[1])
        self.assertEqual(page.character, brief.character)
        self.assertEqual(page.setting, brief.setting)
        self.assertEqual(page.shots[0].start, previous.end)
        self.assertEqual(page.shots[1].start, page.shots[0].end)
        for shot in page.shots:
            self.assertIn(brief.character, shot.prompt)
            self.assertNotIn("Prompt cũ", shot.prompt)
            self.assertNotIn("Sai khung đầu", shot.prompt)
            self.assertNotIn("\n", shot.prompt)
            self.assertEqual(shot.prompt, plan.build_prompt(brief, shot))
        shot.action = "Đặt hoa vào giỏ"
        self.assertIn(shot.action, plan.build_prompt(brief, shot))

    def test_no_silent_ai_fallback_or_secret_in_error(self):
        brief = plan.FilmBrief(idea="Vườn cây", count=1)
        for result in (
            "secret-value",
            '{"shots":[]}',
            '{"shots":[{}]}',
            RuntimeError("secret-value"),
        ):
            with patch.object(plan.ai_hub, "call_llm_text", side_effect=[result]):
                with self.assertRaises(ValueError) as error:
                    plan.plan_chunk(brief, 0, 1, creds={"api_key": "secret-value"})
                self.assertNotIn("secret-value", str(error.exception))

    def test_action_is_staged_once_and_long_outlines_keep_the_final_beat(self):
        brief = plan.FilmBrief(idea="Lan nhặt chiếc hộp. Lan mở chiếc hộp.", count=6)
        board = plan.plan_chunk(brief, 0, 6)
        actions = " ".join(s.action for s in board.shots)
        self.assertEqual(actions.count("Lan nhặt chiếc hộp"), 1)
        self.assertEqual(actions.count("Lan mở chiếc hộp"), 1)
        self.assertLess(actions.index("nhặt"), actions.index("đã mở"))
        long_idea = "Bờ hồ " * 150 + "làn sương cuối cùng"
        board = plan.plan_chunk(plan.FilmBrief(idea=long_idea, count=6), 0, 6)
        self.assertIn("làn sương cuối cùng", " ".join(s.action for s in board.shots))

    def test_topic_prefixes_genre_and_resolution(self):
        topics = (
            (
                "làm phim hoạt hình về 2 anh em du hành vũ trụ",
                "2 anh em",
                "hoạt hình",
                "vành đá",
                "quỹ đạo an toàn",
            ),
            (
                "cảnh quay quảng cáo cà phê buổi sáng",
                "cà phê",
                "quảng cáo",
                "cối xay",
                "Ly cà phê",
            ),
            (
                "Một cô gái tìm lại chú chó bị lạc giữa cơn mưa",
                "Một cô gái",
                "mưa",
                "tiếng sủa",
                "ôm chặt",
            ),
        )
        for idea, hero, visual, beat, ending in topics:
            with self.subTest(idea=idea):
                board = plan.plan_chunk(plan.FilmBrief(idea=idea), 0, 6)
                self.assertEqual(board.character, hero)
                self.assertTrue(all(visual in shot.prompt for shot in board.shots))
                self.assertIn(beat, " ".join(shot.narration for shot in board.shots[1:-1]))
                self.assertIn(ending, board.shots[-1].narration)
                self.assertTrue(all(shot.narration for shot in board.shots))
        self.assertEqual(plan.FilmBrief(idea=topics[0][0], style="2D").style, "2D")


class GermanAnimationTests(unittest.TestCase):
    @staticmethod
    def response():
        return {
            "title": "Chuyến tàu cuối",
            "character": "Lena mặc áo xanh, Paul đeo ba lô vàng",
            "setting": "Sân ga Berlin vào buổi tối",
            "hook": "Liệu hai bạn có kịp chuyến tàu cuối?",
            "shots": [
                {
                    "index": 1, "speaker": "female", "title": "Hỏi đường",
                    "narration": "Entschuldigung, fährt der letzte Zug nach Köln auch von hier ab?",
                    "translation": "Xin lỗi, chuyến tàu cuối đến Köln cũng khởi hành từ đây à?",
                    "start": "Lena cạnh cột đèn", "action": "Lena chỉ vào đường ray",
                    "end": "Lena nhìn sang Paul", "camera": "Máy tiến chậm",
                },
                {
                    "index": 2, "speaker": "male", "title": "Đổi đường ray",
                    "narration": "Nein, heute fährt er von Gleis zwölf ab.",
                    "translation": "Không, hôm nay tàu khởi hành từ đường ray số mười hai.",
                    "start": "Khung đầu sai", "action": "Paul quay về phía cầu thang",
                    "end": "Paul bước lên cầu thang", "camera": "Máy đi theo Paul",
                },
            ],
        }

    def test_cefr_and_alternating_roles_keep_whole_opening_and_aligned_translation(self):
        guides = set()
        for level, budget in (("A1", 14), ("A2", 15), ("B1", 16), ("B2", 16), ("C1", 17)):
            brief = plan.FilmBrief(idea="Lỡ tàu ở Berlin", count=2, german_level=level)
            answer = self.response()
            with self.subTest(level=level), patch.object(
                plan.ai_hub, "call_llm_text", return_value=json.dumps(answer)
            ) as chat:
                board = plan.plan_chunk(brief, 0, 2, creds={"engine": "ollama"})
                system, payload, _creds = chat.call_args.args
                request = json.loads(payload)
                self.assertIn("tiếng Đức", system)
                self.assertIn("translation", system)
                self.assertNotIn("hook_words", request)
                self.assertEqual(request["german_level"], level)
                self.assertEqual(request["max_words_per_turn"], budget)
                self.assertEqual(request["speaker_order"], ["female", "male"])
                guides.add(request["level_guidance"])
                self.assertIn(level, board.audience)
                self.assertEqual(board.hook, answer["shots"][0]["narration"])
                self.assertEqual(len(set(board.captions)), 3)
                self.assertEqual(board.shots[0].end, board.shots[1].start)
                for shot, data, role in zip(board.shots, answer["shots"], ("nữ", "nam")):
                    for key in ("narration", "translation", "speaker"):
                        self.assertEqual(getattr(shot, key), data[key])
                    self.assertIn("hoạt hình", shot.prompt)
                    self.assertIn(f"nhân vật {role}", shot.prompt)
                    self.assertIn("im lặng", shot.prompt)
                    self.assertIn(board.character, shot.prompt)
                    self.assertNotIn(shot.narration, shot.prompt)
                    self.assertNotIn(shot.translation, shot.prompt)
                edited = board.shots[0].model_copy(update={"narration": "Wann fährt der nächste Zug nach Köln ab?"})
                self.assertEqual(plan.film_notes(brief, edited=edited).hook, edited.narration)
        self.assertEqual(len(guides), 5)

    def test_continuation_does_not_restart_female_or_change_cast(self):
        brief = plan.FilmBrief(idea="Hoạt hình 2D ở sân ga", german_level="B1", count=2,
                                character="Lena và Paul", setting="Berlin")
        data = self.response()
        previous = plan.Shot.model_validate(data["shots"].pop(0))
        with patch.object(plan.ai_hub, "call_llm_text", return_value=json.dumps(data)) as chat:
            page = plan.plan_chunk(brief, 1, 1, previous, {"engine": "ollama"}, [previous])
        info = json.loads(chat.call_args.args[1])
        self.assertEqual(info["speaker_order"], ["male"])
        self.assertEqual(info["previous"]["translation"], previous.translation)
        self.assertEqual(info["previous"]["speaker"], "female")
        self.assertEqual(page.shots[0].start, previous.end)
        self.assertEqual(page.character, brief.character)
        self.assertEqual(page.setting, brief.setting)
        self.assertIn("2D", page.shots[0].prompt)

    def test_invalid_or_partial_ai_dialogue_is_never_truncated_or_dubbed(self):
        with self.assertRaises(ValidationError):
            plan.FilmBrief(idea="Berlin", german_level="C2")
        brief = plan.FilmBrief(idea="Berlin", german_level="A1", count=2)
        for changes in (
            {"speaker": "male"}, {"speaker": None}, {"translation": "  "}, {"narration": ""},
            {"narration": "Xin chào, bạn khỏe không?"}, {"narration": "Hallo!", "translation": "Hallo."},
            {"narration": "Hello! How are you?"}, {"translation": "Ich möchte zur Haltestelle."},
            {"narration": "[Lena]: Hallo!"}, {"translation": "<b>Xin chào</b>"},
            {"translation": "123?"}, {"translation": "x" * 161}, {"narration": "Nein. " * 15},
        ):
            data = self.response()
            data["shots"][0].update(changes)
            with self.subTest(changes=changes), patch.object(
                plan.ai_hub, "call_llm_text", return_value=json.dumps(data)
            ) as chat:
                with self.assertRaises(ValueError):
                    plan.plan_chunk(brief, 0, 2, creds={"engine": "ollama"})
                self.assertEqual(chat.call_count, 1)

    def test_other_films_keep_vietnamese_hook_even_for_german_subject(self):
        brief = plan.FilmBrief(idea="Luyện nghe tiếng Đức ở nhà ga", count=2)
        data = self.response()
        data["shots"][0].update(narration="Sắp đến ga.", speaker="người dẫn")
        data["shots"][1]["narration"] = "Paul nhìn đồng hồ."
        with patch.object(plan.ai_hub, "call_llm_text", return_value=json.dumps(data)) as chat:
            board = plan.plan_chunk(brief, 0, 2, creds={"engine": "ollama"})
        self.assertNotIn("german_level", json.loads(chat.call_args.args[1]))
        self.assertEqual(board.shots[0].narration, data["hook"])
        self.assertTrue(all(not s.speaker and not s.translation for s in board.shots))
