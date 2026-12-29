"""Offline integration of the Google Cloud adapter with the desktop queue and exports."""
import asyncio
import base64
import json
import sqlite3
import subprocess
import tempfile
import unittest
import uuid
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import numpy as np
import soundfile as sf
from fastapi import FastAPI

from app import storage_manager
from app.ai_creator import film_api, film_dub, muse_api, veo_config
from app.ai_creator.muse_pool import API_PREFIX as API
from app.ai_creator.veo_gateway import VEO_MODELS, VeoGateway
from app.config import ensure_ffmpeg

PROJECT = "novacut-test"
TOKEN = "ya29.fake-value-for-mocked-transport"
AUTH = {"veo_project": PROJECT, "veo_token": TOKEN}
VEO = {"renderer": "veo3", **AUTH, "model": VEO_MODELS[0], "concurrency": 1}
BATCH = {**VEO, "prompts": ["Two adults in a cafe"], "duration": 4, "ratio": "16:9"}
BATCHES = API + "/batches"
AUTO = API + "/auto"


class VeoFlowTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        ffmpeg, cls.probe = ensure_ffmpeg()
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "clip.mp4"
            subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                            "color=teal:s=64x36:r=24:d=0.5", "-c:v", "libx264", str(output)],
                           timeout=30, check=True)
            cls.clip = output.read_bytes()

    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.submissions, self.polls = [], []
        self.scenario = ""
        self.began = asyncio.Event()
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.root, SETTINGS_FILE=self.root / "cfg"))
        stack.enter_context(patch.object(film_api, "PLAN_DB", self.root / "plans.sqlite3"))
        stack.enter_context(patch.multiple(
            muse_api, BASE_DIR=self.root, WORKSPACE_DIR=self.root / "queue",
            VeoGateway=partial(VeoGateway, transport=httpx.MockTransport(self.google)),
            MuseGateway=unittest.mock.Mock(side_effect=AssertionError("No Muse fallback")),
        ))
        stack.enter_context(patch("shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)))
        self.app = FastAPI()
        self.app.include_router(muse_api.router)
        self.life = AsyncExitStack()
        stack.push_async_callback(self.life.aclose)
        await self.open_app()
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ))

    async def open_app(self):
        await self.life.enter_async_context(self.app.router.lifespan_context(self.app))
        self.queue = self.app.state.muse_queue
        self.queue.poll_seconds = 0

    async def google(self, req):
        self.assertEqual(req.url.host, "us-central1-aiplatform.googleapis.com")
        self.assertEqual(req.headers["Authorization"], "Bearer " + TOKEN)
        body = json.loads(req.content)
        if req.url.path.endswith(":predictLongRunning"):
            self.submissions.append(body)
            self.began.set()
            if self.scenario == "timeout":
                raise httpx.ReadTimeout("uncertain")
            if self.scenario == "interrupt":
                await asyncio.Future()
            op = req.url.path.removeprefix("/v1/").split(":")[0] + f"/operations/clip-{len(self.submissions)}"
            return httpx.Response(200, json={"name": op})
        self.assertTrue(req.url.path.endswith(":fetchPredictOperation"))
        op = body["operationName"]
        self.polls.append(op)
        if self.scenario == "expired":
            return httpx.Response(401, text=TOKEN)
        clip = {"mimeType": "video/mp4", "bytesBase64Encoded": base64.b64encode(self.clip).decode()}
        return httpx.Response(200, json={"name": op, "done": True, "response": {"videos": [clip]}})

    async def post(self, url, data, expected=200):
        res = await self.client.post(url, json=data)
        self.assertNotIn(TOKEN, res.text)
        self.assertEqual(res.status_code, expected, res.text)
        return res.json()

    async def wait_batch(self, url):
        await asyncio.wait_for(self.queue.runner, timeout=10)
        res = await self.client.get(url)
        self.assertNotIn(TOKEN, res.text)
        return res.json()

    async def test_local_check_rejects_cross_credentials_and_format_before_billing(self):
        data = await self.post(API + "/check", {"renderer": "veo3", **AUTH})
        self.assertEqual(data["models"], list(VEO_MODELS))
        for changes in ({"base_url": "https://wrong.test"}, {"api_key": "other-key"}, {"renderer": "muse"},
                        {"ratio": "1:1"}, {"duration": 5}, {"concurrency": 5}, {"model": "muse-video"},
                        {"veo_project": "../other-test"}):
            await self.post(BATCHES, {**BATCH, **changes}, 400)
        await self.post(BATCHES, {**BATCH, "veo_token": TOKEN * 400}, 422)
        await self.post(AUTO, {**VEO, "request_id": uuid.uuid4().hex,
                               "plan": {"brief": {"idea": "A happy puppy", "duration": 7}}}, 400)
        self.assertEqual(self.queue.summaries(), [])
        self.assertFalse(self.submissions or self.polls)

    async def test_expired_token_reuses_operation_after_restart_and_rejects_project_swap(self):
        self.scenario = "expired"
        batch = await self.post(BATCHES, BATCH)
        url = BATCHES + "/" + batch["id"]
        self.assertEqual((await self.wait_batch(url))["status"], "paused")
        await self.life.aclose()
        await self.open_app()
        await self.post(url + "/resume", {**AUTH, "veo_project": "another-project"}, 409)
        self.scenario = ""
        await self.post(url + "/resume", AUTH)
        saved = await self.wait_batch(url)
        self.assertEqual((saved["renderer"], saved["succeeded"]), ("veo3", 1))
        self.assertEqual(len(self.submissions), 1)
        self.assertEqual(self.polls[0], self.polls[1])
        self.assertEqual((await self.client.get(saved["items"][0]["url"])).content, self.clip)
        self.assertNotIn(TOKEN, "\n".join(self.queue.db.iterdump()))

    async def test_ambiguous_paid_post_waits_for_explicit_retry(self):
        self.scenario = "timeout"
        batch = await self.post(BATCHES, BATCH)
        url = BATCHES + "/" + batch["id"]
        saved = await self.wait_batch(url)
        self.assertEqual((saved["failed"], len(self.submissions)), (1, 1))
        self.assertIn("tính phí", saved["items"][0]["error"])
        await self.post(url + "/resume", AUTH, 409)
        self.scenario = ""
        await self.post(url + "/retry", AUTH)
        self.assertEqual((await self.wait_batch(url))["succeeded"], 1)
        self.assertEqual(len(self.submissions), 2)

    async def test_batch_request_id_reuses_the_original_job_even_after_restart(self):
        body = {**BATCH, "request_id": uuid.uuid4().hex}
        first = await self.post(BATCHES, body)
        self.assertEqual(first["id"], body["request_id"])
        await self.wait_batch(BATCHES + "/" + first["id"])
        await self.life.aclose()
        await self.open_app()
        duplicate = await self.post(BATCHES, body)
        self.assertEqual(duplicate["succeeded"], 1)
        self.assertEqual(len(self.submissions), 1)
        await self.post(BATCHES, {**body, "veo_project": "another-project"}, 409)
        await self.post(BATCHES, {**body, "request_id": "../../escape"}, 422)

    async def test_interrupting_post_never_resends_on_restart(self):
        self.scenario = "interrupt"
        batch = await self.post(BATCHES, BATCH)
        await asyncio.wait_for(self.began.wait(), timeout=4)
        await self.life.aclose()
        # Simulate a hard stop before queue.close had a chance to reconcile.
        db = self.root / "queue/muse_pool/queue.sqlite3"
        conn = sqlite3.connect(db)
        with conn:
            conn.execute("UPDATE items SET status='running', error=''")
            conn.execute("UPDATE batches SET status='running'")
        conn.close()
        await self.open_app()
        self.assertEqual(self.queue.detail(batch["id"])["failed"], 1)
        await self.post(BATCHES + "/" + batch["id"] + "/resume", AUTH, 409)
        self.assertEqual(len(self.submissions), 1)

    async def test_translation_failure_pauses_before_submission(self):
        with patch.object(veo_config, "_english", side_effect=ValueError(TOKEN)):
            batch = await self.post(BATCHES, {**BATCH, "prompts": ["Hai người uống cà phê"]})
            saved = await self.wait_batch(BATCHES + "/" + batch["id"])
        self.assertEqual(saved["status"], "paused")
        self.assertFalse(self.submissions)
        self.assertIn("chưa gửi", saved["message"])

    async def test_veo_automatic_export_german_and_regular(self):
        async def speech(text, voice, destination, ffmpeg):
            sf.write(destination, .2 * np.sin(np.arange(9600) / 16), 48000)

        for german in (True, False):
            brief = {"idea": "Gọi món ở quán cà phê", "count": 2, "duration": 4, "ratio": "16:9"}
            if german:
                brief["german_level"] = "A1"
            body = {**VEO, "plan": {"brief": brief}, "request_id": uuid.uuid4().hex}
            with patch.object(veo_config, "_english", return_value="Two adults in a cafe."), \
                 patch.object(film_dub, "_speech", speech):
                start = await self.post(AUTO, body)
                self.assertEqual((start["duration"], start["ratio"], start["model"]), (4, "16:9", VEO_MODELS[0]))
                await asyncio.wait_for(self.app.state.auto_film.task, timeout=45)
            saved = (await self.client.get(AUTO + "/" + start["id"])).json()
            self.assertEqual((saved["renderer"], saved["status"], saved["succeeded"]),
                             ("veo3", "completed", 2), saved)
            self.assertTrue(Path(saved["assembly"]["saved_path"]).name.startswith("Veo_"))
            self.assertEqual((await self.client.get(saved["assembly"]["url"])).status_code, 200)
            if german:
                srt = (await self.client.get(saved["assembly"]["srt_url"])).text
                self.assertIn("Was möchten Sie trinken?\nAnh muốn uống gì ạ?", srt)
                self.assertIn("Einen Kaffee, bitte.\nCho tôi một cà phê.", srt)
            await self.post(AUTO, body)
        self.assertEqual(len(self.submissions), 4)
        self.assertTrue(all(x["instances"][0]["prompt"] == "Two adults in a cafe." for x in self.submissions))
        self.assertNotIn(TOKEN, "\n".join(self.queue.db.iterdump()))

    async def test_preset_veo_continues_from_each_final_frame_and_exports_exact_length(self):
        out = self.root / "source.mp4"
        ffmpeg, probe = ensure_ffmpeg()
        await asyncio.to_thread(subprocess.run, [ffmpeg, "-v", "error", "-f", "lavfi", "-i",
            "color=c=gold:s=96x54:r=24:d=6", "-c:v", "libx264", str(out)], check=True, timeout=30)
        self.clip = out.read_bytes()
        body = {**VEO, "request_id": uuid.uuid4().hex, "concurrency": 4,
                "plan": {"brief": {"idea": "A cat follows a butterfly", "target_seconds": 30, "ratio": "16:9"}}}
        with patch.object(veo_config, "_english", return_value="A cat follows a butterfly."):
            first = await self.post(AUTO, body)
            self.assertEqual((first["total"], first["duration"], first["target_seconds"]), (6, 6, 30))
            await asyncio.wait_for(self.app.state.auto_film.task, timeout=60)
        done = (await self.client.get(AUTO)).json()
        self.assertEqual(done["status"], "completed", done)
        batch = self.queue.detail(done["batch_id"])
        self.assertEqual((batch["concurrency"], batch["target_seconds"]), (1, 30))
        self.assertEqual(len(self.submissions), 6)
        self.assertNotIn("image", self.submissions[0]["instances"][0])
        for call in self.submissions[1:]:
            self.assertEqual(call["parameters"]["durationSeconds"], 6)
            image = call["instances"][0]["image"]
            self.assertEqual(image["mimeType"], "image/jpeg")
            self.assertTrue(base64.b64decode(image["bytesBase64Encoded"]).startswith(b"\xff\xd8"))
        self.assertNotIn("bytesBase64Encoded", "\n".join(self.queue.db.iterdump()))
        self.assertEqual(float(subprocess.check_output([probe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", done["assembly"]["saved_path"]])), 30.0)

    async def test_interrupted_first_veo_scene_cannot_be_skipped_on_recovery(self):
        self.scenario = "interrupt"
        body = {**VEO, "request_id": uuid.uuid4().hex, "concurrency": 4,
                "plan": {"brief": {"idea": "A silent film", "target_seconds": 30, "ratio": "16:9"}}}
        with patch.object(veo_config, "_english", return_value="A film."):
            info = await self.post(AUTO, body)
            await asyncio.wait_for(self.began.wait(), timeout=5)
            await self.life.aclose()
        await self.open_app()
        saved = (await self.client.get(AUTO + "/" + info["id"])).json()
        self.assertEqual((saved["failed"], saved["can_retry"]), (6, True))
        await self.post(AUTO + "/" + info["id"] + "/resume", AUTH, 409)
        self.assertEqual(len(self.submissions), 1)
