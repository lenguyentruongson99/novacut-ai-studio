"""Offline HTTP integration tests for the router, SQLite queue and gateway adapter."""
import asyncio
from contextlib import AsyncExitStack
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
import httpx

from app.ai_creator import muse_api
from app.ai_creator.muse_gateway import MuseGateway


API = "/api/creator/muse"
BASE = "https://configured.example.test"
KEY = "configured-private-key"
OVERRIDE = "temporary-private-key"
MP4 = b"".join((12).to_bytes(4, "big") + kind + b"isom" for kind in (b"ftyp", b"moov", b"mdat"))


class MuseApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.workspace = self.root / "workspace"
        self.output = self.root / "output"
        (self.output / muse_api.SUBFOLDER_MAP["ai_created"]).mkdir(parents=True)
        stack.enter_context(patch.dict(os.environ))
        os.environ.pop("MUSE_GATEWAY_URL", None)
        os.environ.pop("MUSE_GATEWAY_API_KEY", None)
        os.environ.pop("GOOGLE_CLOUD_PROJECT", None)
        os.environ.pop("NOVACUT_VEO_PROJECT", None)
        stack.enter_context(patch("app.ai_creator.veo_config.BASE_DIR", self.root))
        (self.root / ".env").write_text(f"MUSE_GATEWAY_URL={BASE}\nMUSE_GATEWAY_API_KEY={KEY}\n")
        self.calls = []
        self.submitted = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        factory = partial(MuseGateway, transport=httpx.MockTransport(self._gateway))
        stack.enter_context(patch.multiple(
            muse_api, BASE_DIR=self.root, WORKSPACE_DIR=self.workspace,
            get_output_root=lambda: self.output, MuseGateway=factory,
        ))
        self.space = SimpleNamespace(free=10 * 1024**3)
        stack.enter_context(patch("shutil.disk_usage", return_value=self.space))

        # Use the real router lifespan without starting NovaCut's unrelated background services.
        self.app = FastAPI()
        self.app.include_router(muse_api.router)
        self.lifespan = AsyncExitStack()
        stack.push_async_callback(self.lifespan.aclose)
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ))

    async def _gateway(self, req):
        self.calls.append(req)
        if req.url.path == "/v1/models":
            if req.headers.get("Authorization") == "Bearer invalid":
                return httpx.Response(401, text=KEY)
            return httpx.Response(200, json={"data": [{"id": "muse-video", "kind": "video"}]})
        if req.method == "POST" and req.url.path == "/v1/tasks":
            self.submitted.set()
            await self.release.wait()
            key = json.loads(req.content)["idempotency_key"]
            return httpx.Response(202, json={
                "id": "task_" + key, "status": "succeeded", "account_id": "private-account",
                "url": "/api/media/movie.mp4",
            })
        if req.url.path == "/api/media/movie.mp4":
            return httpx.Response(200, content=MP4)
        self.fail(f"Unexpected gateway request {req.method} {req.url.path}")

    def assert_private(self, response):
        for secret in (KEY, OVERRIDE, "private-account"):
            self.assertNotIn(secret.encode(), response.content)

    async def test_key_scoped_to_configured_gateway(self):
        config = await self.client.get(API + "/config")
        self.assert_private(config)
        self.assertEqual(config.json(), {
            "base_url": BASE + "/v1", "has_key": True, "free_bytes": self.space.free,
            "veo_project": "", "veo_models": ["veo-3.1-fast-generate-001", "veo-3.1-generate-001"],
        })
        remote = "https://other.example.test"
        for body, expected in (
            ({}, f"Bearer {KEY}"),
            ({"base_url": BASE + "/v1/"}, f"Bearer {KEY}"),
            ({"base_url": "http://localhost:1412"}, None),
            ({"base_url": remote, "api_key": OVERRIDE}, f"Bearer {OVERRIDE}"),
        ):
            reply = await self.client.post(API + "/check", json=body)
            self.assert_private(reply)
            self.assertEqual(reply.json(), {"models": ["muse-video"]})
            self.assertEqual(self.calls[-1].headers.get("Authorization"), expected)
        before = len(self.calls)
        denied = await self.client.post(API + "/check", json={"base_url": remote})
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(len(self.calls), before)
        denied = await self.client.post(API + "/check", json={"api_key": "invalid"})
        self.assertEqual(denied.status_code, 401)
        self.assert_private(denied)
        os.environ["MUSE_GATEWAY_URL"] = remote
        self.assertFalse((await self.client.get(API + "/config")).json()["has_key"])
        self.assertEqual((await self.client.post(API + "/check", json={})).status_code, 400)

    async def test_invalid_batches_do_not_echo_input_or_reach_gateway(self):
        for values in (
            {"prompts": []}, {"prompts": ["  "]}, {"prompts": ["a" * 20001]},
            {"prompts": ["p"] * 1001}, {"copies": 501}, {"copies": 0}, {"copies": True},
            {"concurrency": 101}, {"concurrency": 0}, {"duration": 61}, {"duration": 0},
            {"ratio": "2:1"}, {"api_key": OVERRIDE * 300}, {"unexpected": OVERRIDE},
            {OVERRIDE: "unexpected field name"},
        ):
            with self.subTest(fields=list(values)):
                body = {"prompts": ["a", "b"], "api_key": OVERRIDE, **values}
                reply = await self.client.post(API + "/batches", json=body)
                self.assertEqual(reply.status_code, 422)
                self.assert_private(reply)
        self.assertEqual(self.calls, [])
        self.assertEqual((await self.client.get(API + "/batches")).json(), [])

    async def test_low_disk_and_unknown_model_do_not_start_a_batch(self):
        bad_model = await self.client.post(API + "/batches", json={"prompts": ["a"], "model": "muse-chat"})
        self.assertEqual(bad_model.status_code, 400)
        self.space.free = 100
        low = await self.client.post(API + "/batches", json={"prompts": ["a"]})
        self.assertEqual(low.status_code, 507)
        self.assertEqual([req.url.path for req in self.calls], ["/v1/models"])
        self.assertEqual((await self.client.get(API + "/batches")).json(), [])

    async def test_create_download_and_reopen_queue(self):
        batch = await self.client.post(API + "/batches", json={
            "api_key": OVERRIDE, "prompts": ["Bình minh"], "duration": 60, "concurrency": 100,
        })
        self.assertEqual(batch.status_code, 200)
        self.assert_private(batch)
        url = API + "/batches/" + batch.json()["id"]
        queue = self.app.state.muse_queue
        await asyncio.wait_for(queue.runner, timeout=5)
        self.assertEqual([req.url.path for req in self.calls], ["/v1/models", "/v1/tasks", "/api/media/movie.mp4"])
        for req in self.calls:
            self.assertEqual(req.headers.get("Authorization"), f"Bearer {OVERRIDE}")
        await self.lifespan.aclose()
        with self.assertRaises(sqlite3.ProgrammingError):
            queue.db.execute("SELECT 1")
        for file in self.workspace.rglob("*"):
            if file.is_file():
                for secret in (KEY, OVERRIDE, "private-account"):
                    self.assertNotIn(secret.encode(), file.read_bytes())
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        detail = await self.client.get(url)
        self.assert_private(detail)
        self.assertEqual(detail.json()["status"], "completed")
        self.assertEqual(detail.json()["accounts_used"], 1)
        media = detail.json()["items"][0]["url"]
        self.assertEqual(media, url + "/media/1")
        response = await self.client.get(media + "?download=true")
        self.assertEqual(response.content, MP4)
        self.assertEqual(response.headers["content-type"], "video/mp4")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertEqual((await self.client.get(url + "/media/0")).status_code, 404)
        self.assertEqual((await self.client.get(url + "/media/2")).status_code, 404)
        self.assertEqual((await self.client.post(url + "/retry", json={})).status_code, 409)

    async def test_pause_drains_running_task_then_resume(self):
        self.release.clear()
        body = {"prompts": ["a", "b"], "concurrency": 1}
        batch = await self.client.post(API + "/batches", json=body)
        url = API + "/batches/" + batch.json()["id"]
        await asyncio.wait_for(self.submitted.wait(), timeout=5)
        self.assertEqual((await self.client.post(API + "/batches", json=body)).status_code, 409)
        self.assertEqual((await self.client.post(url + "/pause")).json()["status"], "paused")
        self.release.set()
        await asyncio.wait_for(self.app.state.muse_queue.runner, timeout=5)
        self.assertEqual((await self.client.get(url)).json()["queued"], 1)
        resumed = await self.client.post(url + "/resume", json={})
        self.assertEqual(resumed.status_code, 200)
        await asyncio.wait_for(self.app.state.muse_queue.runner, timeout=5)
        self.assertEqual((await self.client.get(url)).json()["succeeded"], 2)
        self.assertEqual(sum(req.method == "POST" for req in self.calls), 2)
