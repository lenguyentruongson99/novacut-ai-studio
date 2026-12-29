"""Offline integration of the storyboard router, continuity planner and private SQLite store."""

import asyncio
import json
import tempfile
import threading
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from app.ai_creator import film_api, film_plan

API = "/api/creator/plans"
SECRET = "test-key-never-in-plans"


class FilmApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.db = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "plans.db"
        stack.enter_context(patch.object(film_api, "PLAN_DB", self.db))
        stack.enter_context(
            patch.object(
                film_api,
                "resolve_active_llm_credentials",
                side_effect=lambda provider: {"engine": "openai", "api_key": SECRET} if provider == "openai" else None,
            )
        )
        self.provider = stack.enter_context(patch.object(film_plan.ai_hub, "call_llm_text", side_effect=self.reply))
        self.app = FastAPI()
        self.app.include_router(film_api.router)
        self.client = await stack.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
            )
        )
        self.brief = {
            "idea": "Lan đi tìm chiếc hộp ở bờ biển. Lan mở chiếc hộp.",
            "count": 3,
            "character": "Lan đeo vòng xanh",
            "setting": "Bãi cát lúc bình minh",
            "style": "Màu nước",
            "ratio": "16:9",
            "duration": 5,
        }
        self.requests = []
        self.reject = False

    def reply(self, system, raw, creds, **kwargs):
        self.assertEqual(creds["api_key"], SECRET)
        request = json.loads(raw)
        self.requests.append(request)
        if self.reject:
            raise RuntimeError(SECRET)
        return json.dumps(
            {
                "title": "Bí mật",
                "character": "Lan",
                "setting": "Bờ biển",
                "shots": [
                    {
                        "index": i,
                        "title": f"Cảnh {i}",
                        "action": f"Lan tiến thêm bước {i}",
                        "camera": "Máy lùi chậm",
                        "narration": "Mặt trời đang lên.",
                        "start": "Khung mở được AI đề nghị",
                        "end": f"Bước chân số {i} chạm cát",
                    }
                    for i in range(request["first_index"], request["last_index"] + 1)
                ],
            },
            ensure_ascii=False,
        )

    async def create(self, **kwargs):
        response = await self.client.post(API, json={"brief": self.brief, **kwargs})
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertNotIn(SECRET, response.text)
        return response.json()

    def check_links(self, shots):
        for i, shot in enumerate(shots):
            self.assertEqual(shot["index"], i + 1)
            if i:
                self.assertEqual(shot["start"], shots[i - 1]["end"])
            for key in ("start", "end", "action", "camera"):
                self.assertIn(shot[key], shot["prompt"])
            self.assertNotIn("\n", shot["prompt"])

    async def test_timed_dialogue_persists_and_continuation_can_change_or_clear_duration(self):
        previous = None
        for target in (30, 60, 120, 180, None):
            brief = {"idea": "Mua vé tàu", "german_level": "B2", "target_seconds": target}
            extra = {}
            if previous:
                extra = {"continue_from": previous["id"], "source_revision": previous["revision"]}
            draft = await self.create(brief=brief, **extra)
            self.assertEqual(draft["brief"]["target_seconds"], target)
            self.assertEqual(draft["brief"]["duration"], 5 if target else 8)
            self.assertEqual(len(draft["shots"]), target // 5 if target else 6)
            self.check_links(draft["shots"])
            if previous:
                self.assertEqual(draft["shots"][0]["start"], previous["shots"][-1]["end"])
            previous = (await self.client.get(f"{API}/{draft['id']}")).json()
            self.assertEqual(previous, draft)
        self.provider.assert_not_called()

    async def test_timed_ai_preserves_all_previous_beats_and_resolves_only_at_end(self):
        draft = await self.create(brief={**self.brief, "target_seconds": 180}, provider="openai")
        while len(draft["shots"]) < 36:
            response = await self.client.post(f"{API}/{draft['id']}/next", json={"revision": draft["revision"]})
            self.assertEqual(response.status_code, 200)
            draft["shots"].extend(response.json()["shots"])
            draft["revision"] = response.json()["revision"]
        self.check_links(draft["shots"])
        self.assertEqual([r["first_index"] for r in self.requests], [1, 9, 17, 25, 33])
        self.assertEqual(self.requests[-1]["shots_requested"], 4)
        for request in self.requests:
            self.assertEqual(request["target_seconds"], 180)
            self.assertEqual(request["seconds_per_shot"], 5)
            self.assertEqual(request["story_arc"][-1]["last"], 36)
            self.assertEqual(request["story_arc"], self.requests[0]["story_arc"])
            first = request["first_index"]
            self.assertEqual([s["scene"] for s in request["story_so_far"]], list(range(1, first - 1)))
            if first > 1:
                self.assertEqual(request["previous"]["end"], draft["shots"][first - 2]["end"])

    async def test_invalid_preset_does_not_start_an_ai_request(self):
        for target in (15, "60", 60.0, False):
            response = await self.client.post(API, json={
                "brief": {**self.brief, "target_seconds": target}, "provider": "openai",
            })
            self.assertEqual(response.status_code, 422)
        self.provider.assert_not_called()

    async def test_thousand_local_prompts_and_private_history(self):
        draft = await self.create(brief={**self.brief, "count": 1000})
        self.assertEqual(len(draft["shots"]), 1000)
        self.check_links(draft["shots"])
        self.provider.assert_not_called()
        history = (await self.client.get(API)).json()
        self.assertEqual(history["providers"], ["openai"])
        self.assertEqual(history["plans"][0]["ready"], 1000)
        self.assertNotIn("shots", history["plans"][0])
        self.assertNotIn("brief", history["plans"][0])
        self.assertNotIn(SECRET, str(history))
        self.assertEqual((await self.client.get(f"{API}/{draft['id']}")).json(), draft)

    async def test_local_animation_level_speaker_and_translations_survive_reload(self):
        dialogues = set()
        for level in ("A1", "A2", "B1", "B2", "C1"):
            with self.subTest(level=level):
                draft = await self.create(brief={"idea": "Gọi món ở quán cà phê", "german_level": level})
                self.assertEqual(draft["brief"]["german_level"], level)
                self.assertEqual(len(draft["shots"]), 6)
                self.check_links(draft["shots"])
                self.assertEqual(draft["hook"], draft["shots"][0]["narration"])
                self.assertEqual([s["speaker"] for s in draft["shots"]], ["female", "male"] * 3)
                for shot in draft["shots"]:
                    self.assertTrue(shot["narration"] and shot["translation"])
                    self.assertNotEqual(shot["narration"], shot["translation"])
                    self.assertIn("hoạt hình", shot["prompt"])
                dialogues.add(tuple(s["narration"] for s in draft["shots"]))
                self.assertEqual((await self.client.get(f"{API}/{draft['id']}")).json(), draft)
        self.assertEqual(len(dialogues), 5)
        self.provider.assert_not_called()

    def test_every_offline_dialogue_fits_the_shortest_scene_budget(self):
        from app.ai_creator.german_lessons import LESSONS
        from app.ai_creator.german_local import SCENES, topic_for

        self.assertEqual(set(SCENES), set(LESSONS))
        for topic, (name, *_) in SCENES.items():
            self.assertEqual(topic_for(name), topic)
            dialogues = set()
            for level in ("A1", "A2", "B1", "B2", "C1"):
                with self.subTest(topic=topic, level=level):
                    brief = film_plan.FilmBrief(idea=name, duration=4, count=6, german_level=level)
                    board = film_plan.plan_chunk(brief, 0, 6)
                    self.assertEqual([s.speaker for s in board.shots], ["female", "male"] * 3)
                    self.assertEqual([(s.narration, s.translation) for s in board.shots], LESSONS[topic][level])
                    dialogues.add(tuple(s.narration for s in board.shots))
                    self.check_links([s.model_dump() for s in board.shots])
            self.assertEqual(len(dialogues), 5)
        self.provider.assert_not_called()

    async def test_local_lesson_outside_catalog_never_changes_topic_or_calls_ai(self):
        for change in ({"idea": "Hai phi hành gia khám phá sao Hỏa"}, {"count": 7}):
            brief = {"idea": "Gọi món ở quán cà phê", "german_level": "B2", **change}
            response = await self.client.post(API, json={"brief": brief})
            self.assertEqual(response.status_code, 422)
            self.assertIn("Ollama", response.json()["detail"])
        self.provider.assert_not_called()
        self.assertEqual((await self.client.get(API)).json()["plans"], [])

    async def test_german_edits_require_complete_pairs_and_preserve_roles(self):
        brief = {"idea": "Gọi món ở quán cà phê", "count": 2, "duration": 4, "german_level": "A1"}
        draft = await self.create(brief=brief)
        path = f"{API}/{draft['id']}"
        change = {
            "revision": 1, "index": 1, "action": "Cô gái đưa thực đơn.", "camera": "Cận cảnh",
            "end": "Thực đơn trên bàn.", "narration": "Darf ich Ihnen einen Tee bringen?",
        }
        for update in ({}, {"translation": " "}, {"translation": "Được.", "narration": "Ja. " * 8}):
            res = await self.client.patch(path, json={**change, **update})
            self.assertEqual(res.status_code, 422)
        self.assertEqual((await self.client.get(path)).json(), draft)
        change["translation"] = "Tôi mang trà cho anh nhé?"
        updated = await self.client.patch(path, json=change)
        self.assertEqual(updated.status_code, 200, updated.text)
        saved = (await self.client.get(path)).json()
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(saved["hook"], change["narration"])
        self.assertEqual(saved["shots"][0]["translation"], change["translation"])
        self.assertEqual(saved["shots"][1]["start"], change["end"])
        self.assertEqual([s["speaker"] for s in saved["shots"]], ["female", "male"])
        self.check_links(saved["shots"])
        for level in ("A2", None):
            response = await self.client.post(API, json={
                "continue_from": draft["id"], "source_revision": 2, "brief": {**brief, "german_level": level},
            })
            self.assertEqual(response.status_code, 422)
        self.provider.assert_not_called()

    async def test_invalid_lesson_or_monolingual_ai_script_creates_no_draft(self):
        brief = {"idea": "Gọi món ở quán cà phê", "german_level": "A1"}
        for change in ({"count": 1}, {"duration": 3}, {"german_level": "C2"}):
            res = await self.client.post(API, json={"provider": "openai", "brief": {**brief, **change}})
            self.assertEqual(res.status_code, 422)
        self.provider.assert_not_called()
        # The default fake AI replies with a regular Vietnamese-only story.
        res = await self.client.post(API, json={"provider": "openai", "brief": brief})
        self.assertEqual(res.status_code, 502)
        self.assertNotIn(SECRET, res.text)
        self.provider.assert_called_once()
        self.assertEqual((await self.client.get(API)).json()["plans"], [])

    async def test_notes_persist_across_ollama_portions_and_older_plans_still_load(
        self,
    ):
        creds = {"engine": "ollama", "api_key": SECRET}
        with patch.object(
            film_api,
            "resolve_active_llm_credentials",
            side_effect=lambda name: creds if name == "ollama" else None,
        ):
            self.assertEqual((await self.client.get(API)).json()["providers"], ["ollama"])
            draft = await self.create(provider="ollama", brief={**self.brief, "count": film_api.CHUNK + 1})
            path = f"{API}/{draft['id']}"
            notes = {k: draft[k] for k in ("audience", "purpose", "hook", "captions")}
            self.assertTrue(all(notes.values()))
            self.assertEqual(len(set(notes["captions"])), 3)
            response = await self.client.post(path + "/next", json={"revision": draft["revision"]})
            saved = (await self.client.get(path)).json()
            for key, value in notes.items():
                self.assertEqual(response.json()[key], value)
                self.assertEqual(saved.pop(key), value)
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(self.requests[1]["audience"], notes["audience"])
            self.assertEqual(self.requests[1]["purpose"], notes["purpose"])
            self.assertNotIn("opening_seconds", self.requests[1])
            for key in ("audience", "purpose"):
                saved["brief"].pop(key)
            old = film_api.Draft.model_validate(saved)
            self.assertEqual(old.notes(), {"audience": "", "purpose": "", "hook": "", "captions": []})
            self.assertEqual(old.shots[0].prompt, saved["shots"][0]["prompt"])

    async def test_edit_rebuilds_adjacent_prompts_and_revision_protects_deletion(self):
        draft = await self.create()
        path = f"{API}/{draft['id']}"
        changes = {
            "index": 1,
            "revision": 1,
            "action": "Lan cúi xuống.",
            "camera": "Cận cảnh bàn tay",
            "end": "Tay phải chạm vào chiếc hộp.",
            "narration": "Tìm được rồi!",
        }
        edit = await self.client.patch(path, json=changes)
        self.assertEqual(edit.status_code, 200)
        result = edit.json()
        self.assertEqual(result["revision"], 2)
        self.assertEqual(len(result["shots"]), 2)
        self.assertEqual(result["shots"][1]["start"], changes["end"])
        self.assertEqual(result["hook"], changes["narration"])
        self.assertIn(result["hook"], result["captions"][0])
        self.assertNotIn(draft["hook"], result["captions"][0])
        self.assertIn(changes["action"], result["shots"][0]["prompt"])
        self.assertNotIn(draft["shots"][0]["end"], result["shots"][1]["prompt"])
        saved = (await self.client.get(path)).json()
        self.assertEqual(saved["hook"], result["hook"])
        self.assertEqual(saved["captions"], result["captions"])
        self.check_links(saved["shots"])
        self.assertEqual(saved["shots"][-1], draft["shots"][-1])
        self.assertEqual((await self.client.patch(path, json=changes)).status_code, 409)
        self.assertEqual((await self.client.delete(path, params={"revision": 1})).status_code, 409)
        self.assertEqual((await self.client.delete(path, params={"revision": 2})).status_code, 200)
        self.assertEqual((await self.client.get(path)).status_code, 404)
        self.assertEqual((await self.client.get(API)).json()["plans"], [])

    async def test_sequel_starts_on_saved_last_frame_and_inherits_identity(self):
        original = await self.create()
        next_idea = {
            "idea": "Lan nhấc chiếc chìa khóa lên.",
            "count": 1,
            "character": "Không dùng",
            "duration": 6,
            "audience": "Người đã xem tập trước",
            "purpose": "Hé lộ bí mật",
        }
        parent = {
            "continue_from": original["id"],
            "source_revision": original["revision"],
        }
        second = await self.create(brief=next_idea, **parent)
        self.assertEqual(second["continue_from"], original["id"])
        self.assertEqual(len(second["shots"]), 1)
        shot = second["shots"][0]
        self.assertEqual(shot["start"], original["shots"][-1]["end"])
        for name in ("setting", "character", "style", "ratio"):
            self.assertEqual(second["brief"][name], original["brief"][name])
            self.assertIn(original["brief"][name], shot["prompt"])
        self.assertEqual(second["brief"]["duration"], 6)
        self.assertEqual(second["audience"], next_idea["audience"])
        self.assertEqual(second["purpose"], next_idea["purpose"])
        self.assertNotEqual(second["captions"], original["captions"])
        self.assertEqual(second["brief"]["idea"], next_idea["idea"])
        stale = await self.client.post(API, json={"brief": next_idea, **parent, "source_revision": 99})
        self.assertEqual(stale.status_code, 409)

    async def test_failed_ai_chunk_keeps_checkpoint_retry_uses_edited_end(self):
        n = film_api.CHUNK
        draft = await self.create(provider="openai", brief={**self.brief, "count": n + 2})
        path = f"{API}/{draft['id']}"
        self.assertEqual(len(draft["shots"]), n)
        self.assertEqual(
            (
                await self.client.post(
                    API,
                    json={
                        "brief": self.brief,
                        "continue_from": draft["id"],
                        "source_revision": 1,
                    },
                )
            ).status_code,
            409,
        )
        self.reject = True
        failed = await self.client.post(path + "/next", json={"revision": 1})
        self.assertEqual(failed.status_code, 502)
        self.assertNotIn(SECRET, failed.text)
        self.assertEqual((await self.client.get(path)).json(), draft)
        anchor = "Chiếc hộp mở hé trong tay Lan."
        changed = await self.client.patch(
            path,
            json={
                "revision": 1,
                "index": n,
                "action": "Lan bấm chốt",
                "camera": "Cận cảnh",
                "narration": "",
                "end": anchor,
            },
        )
        self.assertEqual(changed.status_code, 200)
        self.reject = False
        self.assertEqual(
            (await self.client.post(path + "/next", json={"revision": 1})).status_code,
            409,
        )
        self.assertEqual(len(self.requests), 2)
        retry = await self.client.post(path + "/next", json={"revision": 2})
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(self.requests[-1]["previous"]["end"], anchor)
        points = self.requests[-1]["story_so_far"]
        self.assertEqual(points[0]["scene"], 1)
        self.assertEqual(points[-1]["scene"], self.requests[-1]["first_index"] - 2)
        self.assertNotIn("prompt", points[0])
        self.assertEqual(self.requests[-1]["first_index"], n + 1)
        self.assertEqual(self.requests[-1]["shots_requested"], 2)
        self.assertEqual(retry.json()["shots"][0]["start"], anchor)
        self.assertEqual(retry.json()["revision"], 3)
        saved = (await self.client.get(path)).json()
        self.assertEqual(len(saved["shots"]), n + 2)
        self.check_links(saved["shots"])
        self.assertEqual(
            (await self.client.post(path + "/next", json={"revision": 3})).status_code,
            409,
        )
        self.assertEqual(len(self.requests), 3)
        self.assertNotIn(SECRET.encode(), self.db.read_bytes())

    async def test_invalid_and_unconnected_requests_do_not_create_plans(self):
        for brief in (
            {"idea": " "},
            {"idea": "Thử", "count": 1001},
            {"idea": "A", "count": True},
        ):
            self.assertEqual((await self.client.post(API, json={"brief": brief})).status_code, 422)
        response = await self.client.post(API, json={"brief": self.brief, "provider": "gemini"})
        self.assertEqual(response.status_code, 400)
        self.provider.assert_not_called()
        self.assertEqual((await self.client.get(API)).json()["plans"], [])

    async def test_simultaneous_next_requests_send_one_provider_request(self):
        draft = await self.create(provider="openai", brief={**self.brief, "count": film_api.CHUNK + 1})
        path = f"{API}/{draft['id']}"
        entered, release = threading.Event(), threading.Event()

        def hold_reply(*args, **kwargs):
            entered.set()
            if not release.wait(timeout=5):
                raise RuntimeError("test timed out")
            return self.reply(*args, **kwargs)

        self.provider.side_effect = hold_reply
        first = asyncio.create_task(self.client.post(path + "/next", json={"revision": 1}))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            duplicate = await self.client.post(path + "/next", json={"revision": 1})
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(
                (await self.client.delete(path, params={"revision": 1})).status_code,
                409,
            )
            self.assertEqual((await self.client.get(path)).json(), draft)
        finally:
            release.set()
            result = await asyncio.wait_for(first, timeout=5)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.provider.call_count, 2)  # Initial portion and first continuation.
