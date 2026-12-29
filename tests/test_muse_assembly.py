"""Offline ordered Muse assembly, with real FFmpeg clips and no account calls."""
import asyncio
import json
import subprocess
import tempfile
import unittest
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np
from fastapi import FastAPI

from app import storage_manager
from app.ai_creator import muse_api, muse_assembly
from app.ai_creator.muse_gateway import MuseGateway
from app.ai_creator.muse_pool import API_PREFIX, BatchOptions
from app.config import ensure_ffmpeg


class AssemblyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.ffmpeg, _ = ensure_ffmpeg()
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.root, SETTINGS_FILE=self.root / "cfg"))
        stack.enter_context(patch.multiple(
            muse_api, BASE_DIR=self.root, WORKSPACE_DIR=self.root / "queue",
            MuseGateway=partial(MuseGateway, transport=httpx.MockTransport(self.gateway)),
        ))
        self.app = FastAPI()
        self.app.include_router(muse_api.router)
        await stack.enter_async_context(self.app.router.lifespan_context(self.app))
        self.queue = self.app.state.muse_queue
        self.assembly = self.app.state.muse_assembly
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver"
        ))
        self.files = {}
        self.downloaded = []

    def ff(self, *args):
        return subprocess.check_output([self.ffmpeg, "-loglevel", "error", "-nostdin", *args], timeout=12)

    def clip(self, color, *, size="160x90", fps=24, with_audio=False):
        audio = ["-f", "lavfi", "-i", "sine=frequency=600:duration=0.3"] if with_audio else []
        path = self.root / f"{color}.mp4"
        self.ff("-f", "lavfi", "-i", f"color={color}:s={size}:r={fps}:d=0.5", *audio,
                "-t", "0.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path))
        self.files[color] = path.read_bytes()

    async def gateway(self, req):
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "muse-video", "kind": "video"}]})
        if req.url.path == "/v1/tasks":
            body = json.loads(req.content)
            key = body["idempotency_key"]
            color = body["prompt"]
            return httpx.Response(200, json={"id": key, "status": "succeeded", "url": f"/api/media/{color}.mp4"})
        color = Path(req.url.path).stem
        if color == "red":
            await asyncio.sleep(.05)
        self.downloaded.append(color)
        return httpx.Response(200, content=self.files[color])

    async def batch(self, prompts, copies=1):
        response = await self.client.post(f"{API_PREFIX}/batches", json={
            "prompts": prompts, "copies": copies, "ratio": "16:9", "base_url": "http://localhost:1412",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["copies"], copies)
        await asyncio.wait_for(self.queue.runner, 5)
        self.bid = response.json()["id"]
        self.url = f"{API_PREFIX}/batches/{self.bid}"
        detail = (await self.client.get(self.url)).json()
        self.assertEqual(detail["succeeded"], len(prompts) * copies, detail)

    async def render(self, expected="completed"):
        response = await self.client.post(self.url + "/assemble")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "running")
        await asyncio.wait_for(self.assembly.task, 20)
        data = (await self.client.get(self.url + "/assemble")).json()
        self.assertEqual(data["status"], expected, data)
        self.assertEqual((await self.client.get(self.url)).json()["assembly"], data)
        return data

    async def test_order_audio_padding_and_published_file(self):
        await asyncio.to_thread(self.clip, "red", with_audio=True)
        await asyncio.to_thread(self.clip, "blue", size="88x160", fps=30)
        await self.batch(["red", "blue"])
        self.assertEqual(self.downloaded, ["blue", "red"])
        data = await self.render()
        path = Path(data["saved_path"])
        self.assertEqual(path.parent.name, storage_manager.SUBFOLDER_MAP["edited"])
        for t, channel in (("0.1", 0), ("0.7", 2)):
            pixel = self.ff("-ss", t, "-i", str(path), "-vf", "crop=2:2", "-frames:v", "1",
                            "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
            self.assertGreater(pixel[channel], 210)
        audio = np.frombuffer(self.ff("-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"), dtype="<i2")
        self.assertGreater(np.max(np.abs(audio[500:1500])), 500)
        self.assertLess(np.max(np.abs(audio[3500:7500])), 50)
        self.assertAlmostEqual(len(audio) / 8000, 1, delta=.04)
        resp = await self.client.get(data["url"] + "?download=true")
        self.assertEqual(resp.content, path.read_bytes())
        self.assertIn("attachment", resp.headers["content-disposition"])
        self.assertEqual((await self.client.post(self.url + "/assemble")).json(), data)
        path.unlink()
        self.assertEqual((await self.client.get(data["url"])).status_code, 404)
        self.assertEqual((await self.client.get(self.url + "/assemble")).json()["status"], "failed")

    async def test_reject_incomplete_legacy_mixed_and_missing(self):
        await asyncio.to_thread(self.clip, "blue")
        await self.batch(["blue"], copies=2)
        self.assertEqual((await self.client.post(self.url + "/assemble")).status_code, 409)
        await self.batch(["blue"])
        source = self.queue.media(self.bid, 1)
        for state in ("partial", "failed", "running"):
            self.queue._update(self.bid, 1, status=state)
            self.assertEqual((await self.client.post(self.url + "/assemble")).status_code, 409)
        self.queue._update(self.bid, 1, status="succeeded")
        source.unlink()
        self.assertEqual((await self.client.post(self.url + "/assemble")).status_code, 409)
        with self.queue.db:
            self.queue.db.execute("DELETE FROM muse_assemblies WHERE batch_id=?", (self.bid,))
        self.assertIsNone((await self.client.get(self.url)).json()["copies"])
        self.assertEqual((await self.client.post(self.url + "/assemble")).status_code, 409)

    async def test_bad_download_does_not_publish_and_can_be_repaired(self):
        await asyncio.to_thread(self.clip, "red")
        await self.batch(["red"])
        path = self.queue.media(self.bid, 1)
        path.write_bytes(b"truncated")
        result = await self.render("failed")
        self.assertIn("cảnh 1", result["message"])
        self.assertEqual(storage_manager.list_vault_files(category="edited"), [])
        path.write_bytes(self.files["red"])
        await self.render()

    async def test_one_thousand_entries_use_one_ordered_manifest(self):
        # Reuse the same two-frame source, then actually mux all thousand scenes.
        # Two frames at 30 fps cannot be represented as a whole millisecond.
        src = self.root / "tiny.mp4"
        await asyncio.to_thread(self.ff, "-f", "lavfi", "-i", "color=red:s=32x18:r=30:d=0.06",
                                "-t", "0.0666667", "-c:v", "libx264", str(src))
        clip = self.root / "tiny.mov"
        duration = await muse_assembly._normalize(self.ffmpeg, src, clip, (32, 18), 2/30, False)
        batch = BatchOptions(prompts=[f"scene {i+1}" for i in range(1000)], ratio="16:9")
        self.bid = self.queue._create(batch, "http://localhost:1412", self.root)
        with self.queue.db:
            self.queue.db.execute("UPDATE items SET status='succeeded' WHERE batch_id=?", (self.bid,))
            self.queue.db.execute("UPDATE batches SET status='completed' WHERE id=?", (self.bid,))
        self.assembly.register(self.queue.detail(self.bid), copies=1)
        self.url = f"{API_PREFIX}/batches/{self.bid}"
        probe = muse_assembly._probe
        seen = []

        async def cached_probe(ffprobe, source):
            if source == src:
                return 32, 18, duration, False
            return await probe(ffprobe, source)

        async def cached_clip(_, source, target, size, seconds, audio):
            seen.append(target.name)
            target.hardlink_to(clip)
            return seconds

        with (patch.object(self.queue, "media", return_value=src),
              patch.object(muse_assembly, "_probe", cached_probe),
              patch.object(muse_assembly, "_normalize", cached_clip)):
            result = await self.render()
        self.assertEqual(seen, [f"clip_{i:04}.mov" for i in range(1, 1001)])
        elapsed = (await probe(ensure_ffmpeg()[1], Path(result["saved_path"])))[2]
        self.assertAlmostEqual(elapsed, 1000*duration, delta=0.01)
