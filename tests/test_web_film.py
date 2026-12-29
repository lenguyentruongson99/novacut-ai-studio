"""ASGI uploads, final-frame references and local exports with no video accounts."""
import asyncio
import io
import subprocess
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import numpy as np
import soundfile as sf
from fastapi import FastAPI
from PIL import Image

from app import storage_manager
from app.ai_creator import film_api, film_dub, muse_api, muse_assembly, web_film
from app.ai_creator.muse_pool import API_PREFIX
from app.config import ensure_ffmpeg

WEB = API_PREFIX + "/web"
RATE = 48_000


class WebFilmTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg, cls.ffprobe = ensure_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp:
            def clip(name, video):
                path = Path(tmp) / name
                subprocess.run([
                    cls.ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i", video,
                    "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=48000:duration=18",
                    "-shortest", "-c:v", "libx264", "-g", "240", "-sc_threshold", "0", "-c:a", "aac",
                    "-movflags", "+faststart", str(path),
                ], check=True, timeout=30)
                return path.read_bytes()

            whole = "color=red:s=160x90:r=24:d=18"
            for i, color in enumerate(("lime", "blue", "yellow", "magenta", "white"), 1):
                whole += f",drawbox=t=fill:color={color}:enable='gte(t,{i*3})'"
            cls.whole = clip("film.mp4", whole)
            # The only cyan frame is a non-keyframe at the very end.
            cls.single = clip("shot.mp4", "color=red:s=160x90:r=24:d=6,drawbox=t=fill:color=cyan:enable='eq(n,143)'")
            cls.other = clip("shot.mov", "color=blue:s=160x90:r=24:d=3")
            cls.short = clip("short.mp4", "color=lime:s=160x90:r=24:d=1")

    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.root, SETTINGS_FILE=self.root / "cfg"))
        stack.enter_context(patch.multiple(muse_api, BASE_DIR=self.root, WORKSPACE_DIR=self.root / "workspace"))
        stack.enter_context(patch.object(film_api, "PLAN_DB", self.root / "plans.sqlite3"))
        stack.enter_context(patch("shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)))
        self.blocked = [stack.enter_context(patch.object(owner, name, side_effect=AssertionError(name)))
                        for owner, name in ((muse_api, "VeoGateway"), (muse_api, "MuseGateway"),
                                            (httpx.AsyncHTTPTransport, "handle_async_request"))]
        self.spoken = []
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.release.set()

        async def speech(text, voice, destination, _ffmpeg):
            self.spoken.append((text, voice))
            self.entered.set()
            await self.release.wait()
            hz = 840 if voice == "de-DE-ConradNeural" else 720
            sf.write(destination, .3 * np.sin(2 * np.pi * hz * np.arange(RATE) / RATE), RATE)

        stack.enter_context(patch.object(film_dub, "_speech", speech))
        self.app = FastAPI()
        self.app.include_router(film_api.router)
        self.app.include_router(muse_api.router)
        self.life = AsyncExitStack()
        stack.push_async_callback(self.life.aclose)
        await self.restart()
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ))

    async def asyncTearDown(self):
        self.release.set()
        for blocked in self.blocked:
            blocked.assert_not_called()

    async def restart(self):
        await self.life.aclose()
        await self.life.enter_async_context(self.app.router.lifespan_context(self.app))

    async def plan(self, *, german=False, preset=True):
        brief = {"idea": "Gọi món ở quán cà phê" if german else "Mèo cam ra vườn hái táo", "ratio": "16:9"}
        if preset:
            brief["target_seconds"] = 30
        else:
            brief.update(count=2, duration=5)
        if german:
            brief["german_level"] = "A1"
        response = await self.client.post("/api/creator/plans", json={"provider": "local", "brief": brief})
        self.assertEqual(response.status_code, 200, response.text)
        self.draft = response.json()
        self.url = WEB + "/" + self.draft["id"]
        self.revision = self.draft["revision"]
        self.assertEqual(await self.status(), {"clips": [], "export": None})

    async def status(self):
        response = await self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def upload(self, index, body, code=200, *, revision=None):
        response = await self.client.put(
            f"{self.url}/clips/{index}", params={"revision": self.revision if revision is None else revision},
            content=body, headers={"content-type": "video/mp4"},
        )
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    async def reference(self, index):
        response = await self.client.get(f"{self.url}/clips/{index}/frame.jpg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/jpeg")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("attachment", response.headers["content-disposition"])
        with Image.open(io.BytesIO(response.content)) as image:
            self.assertEqual(image.format, "JPEG")
            return image.getpixel((image.width // 2, image.height // 2))

    async def start(self, renderer, code=200, **options):
        response = await self.client.post(self.url + "/export", json={
            "revision": self.revision, "renderer": renderer, **options,
        })
        self.assertEqual(response.status_code, code, response.text)
        if code == 200:
            self.assertEqual(response.json()["status"], "running")

    async def finish(self, seconds):
        await asyncio.wait_for(self.app.state.muse_assembly.task, 60)
        status = await self.status()
        output = status["export"]
        self.assertEqual(output["status"], "completed", output)
        film = Path(output["saved_path"])
        video, audio, container = await muse_assembly._streams(self.ffprobe, film)
        self.assertEqual(int(video["nb_frames"]), seconds * 30)
        for stream in (video, audio, container):
            self.assertAlmostEqual(float(stream["duration"]), seconds, delta=.001)
        download = await self.client.get(output["url"] + "?download=true")
        self.assertEqual(download.content, film.read_bytes())
        self.assertEqual((await self.client.get(API_PREFIX + "/batches")).json(), [])
        self.assertIsNone(self.app.state.muse_queue.runner)
        await self.restart()
        self.assertEqual(await self.status(), status)
        self.assertEqual((await self.client.get(output["url"])).content, download.content)
        return output

    async def test_split_in_order_replace_one_and_export_german_after_restart(self):
        await self.plan(german=True)
        whole = await self.upload(0, self.whole)
        self.assertEqual([c["index"] for c in whole["clips"]], list(range(1, 7)))
        self.assertTrue(all(c["bytes"] and c["version"] for c in whole["clips"]))
        self.assertGreater((await self.reference(1))[0], 220)
        self.assertGreater((await self.reference(2))[1], 220)
        self.assertGreater((await self.reference(3))[2], 220)
        self.assertGreater(min(await self.reference(6)), 220)
        changed = await self.upload(2, self.single)
        self.assertEqual(changed["clips"][0], whole["clips"][0])
        self.assertEqual(changed["clips"][2:], whole["clips"][2:])
        self.assertEqual(changed["clips"][1]["bytes"], len(self.single))
        red, green, blue = await self.reference(2)
        self.assertLess(red, 25)
        self.assertGreater(min(green, blue), 220)
        preview = await self.client.get(self.url + "/clips/2")
        self.assertEqual(preview.content, self.single)
        self.assertEqual(preview.headers["cache-control"], "no-store")
        await self.restart()
        self.assertEqual(await self.status(), changed)
        self.release.clear()
        await self.start("flow_web", voice="none", subtitles=False)
        try:
            await asyncio.wait_for(self.entered.wait(), 10)
            self.assertEqual((await self.status())["export"]["status"], "running")
            await self.upload(1, self.other, 409)
            await self.start("flow_web", 409)
        finally:
            self.release.set()
        output = await self.finish(30)
        shots = self.draft["shots"]
        voices = {"male": "de-DE-ConradNeural", "female": "de-DE-KatjaNeural"}
        self.assertEqual(self.spoken, [(s["narration"], voices[s["speaker"]]) for s in shots])
        self.assertEqual({v for _, v in self.spoken}, set(voices.values()))
        subtitles = (await self.client.get(output["srt_url"])).text.strip().split("\n\n")
        self.assertEqual(len(subtitles), 6)
        for i, (cue, shot) in enumerate(zip(subtitles, shots)):
            self.assertEqual(cue.splitlines(), [
                str(i + 1), f"00:00:{5*i:02},000 --> 00:00:{5*i+5:02},000", shot["narration"], shot["translation"],
            ])

    async def test_regular_preset_muse_web_voice_and_subtitles(self):
        await self.plan()
        await self.upload(0, self.whole)
        await self.start("muse_web", 422, voice="de-dialogue")
        await self.start("muse_web", voice="vi-VN-HoaiMyNeural", subtitles=True)
        output = await self.finish(30)
        self.assertEqual(self.spoken, [(s["narration"], "vi-VN-HoaiMyNeural") for s in self.draft["shots"]])
        srt = (await self.client.get(output["srt_url"])).text
        self.assertIn("00:00:25,000 -->", srt)
        updated = await self.upload(1, self.single)
        self.assertIsNone(updated["export"])
        self.assertTrue(Path(output["saved_path"]).is_file())

    async def test_without_preset_preserves_uploaded_movie_and_mp4_durations(self):
        await self.plan(preset=False)
        await self.upload(2, self.other)
        await self.upload(1, self.single)
        await self.start("muse_web")
        output = await self.finish(9)
        self.assertNotIn("srt_url", output)
        self.assertFalse(self.spoken)
        first = self.draft["shots"][0]
        edit = {key: first[key] for key in ("index", "action", "end", "camera")}
        edit.update(revision=self.revision, narration="Chú mèo đã đến vườn.")
        changed = await self.client.patch("/api/creator/plans/" + self.draft["id"], json=edit)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertIsNone((await self.status())["export"])
        await self.start("muse_web", 409)

    async def test_split_rolls_back_on_locked_destination(self):
        await self.plan()
        await self.upload(1, self.single)
        saved = await self.upload(2, self.other)
        replace = Path.replace

        def locked(source, dest):
            if source.parent.name.startswith(".import-") and dest.name == "scene_0002.mp4":
                raise PermissionError("locked destination")
            return replace(source, dest)

        with patch.object(Path, "replace", locked):
            await self.upload(0, self.whole, 507)
        self.assertEqual(await self.status(), saved)
        self.assertEqual((await self.client.get(self.url + "/clips/1")).content, self.single)
        self.assertEqual((await self.client.get(self.url + "/clips/2")).content, self.other)
        self.assertFalse(list(self.root.rglob(".import-*")))

    async def test_fast_start_file_with_a_valid_header_but_missing_or_corrupt_frames(self):
        await self.plan()
        saved = await self.upload(0, self.whole)
        old = (await self.client.get(self.url + "/clips/1")).content
        for index, data in ((1, self.single), (0, self.whole)):
            # Metadata and duration are readable with half the file missing.
            payload = data.index(b"mdat") + 4
            self.assertLess(data.index(b"moov"), payload)
            self.assertLess(payload, len(data) // 2)
            broken = (data[:len(data) // 2], data[:-20], data[:payload] + bytes(len(data) - payload))
            for body in broken:
                with self.subTest(index=index, size=len(body)):
                    await self.upload(index, body, 422)
                    self.assertEqual(await self.status(), saved)
                    self.assertEqual((await self.client.get(self.url + "/clips/1")).content, old)
        wrong_length = await self.client.put(
            self.url + "/clips/1", params={"revision": self.revision}, content=self.single,
            headers={"content-length": str(len(self.single) + 1)},
        )
        self.assertEqual(wrong_length.status_code, 422)
        self.assertEqual(await self.status(), saved)
        self.assertFalse(list(self.root.rglob(".import-*")))

    async def test_invalid_upload_and_wrong_revision_do_not_destroy_an_existing_scene(self):
        await self.plan()
        self.assertEqual((await self.client.get(WEB + "/invalid-id")).status_code, 404)
        self.assertEqual((await self.client.get(self.url + "/clips/2/frame.jpg")).status_code, 404)
        self.assertEqual((await self.client.get(self.url + "/clips/2")).status_code, 404)
        saved = await self.upload(1, self.single)
        await self.start("flow_web", 409)
        await self.upload(1, self.other, 409, revision=self.revision + 1)
        for index, body in ((7, self.other), (-1, self.single), (1, b""), (1, b"not an MP4" * 40),
                            (1, self.short), (0, self.single)):
            with self.subTest(index=index, size=len(body)):
                await self.upload(index, body, 422)
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=10)):
            await self.upload(1, self.single, 507)

        async def chunks():
            yield b"a" * 40
            yield b"b" * 40

        with patch.object(web_film, "_MAX_FILE", 64):
            await self.upload(1, self.single, 413)
            await self.upload(1, chunks(), 413)
        self.assertEqual(await self.status(), saved)
        self.assertEqual((await self.client.get(self.url + "/clips/1")).content, self.single)
        self.assertEqual(self.app.state.muse_queue.summaries(), [])
        self.assertFalse(list(self.root.rglob(".import-*")))
