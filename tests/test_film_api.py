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
