"""One-click film creation through ASGI, a simulated Muse and real local FFmpeg."""
import asyncio
import json
import os
import subprocess
import tempfile
import threading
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
from app.ai_creator import film_api, film_dub, muse_api, muse_assembly
from app.ai_creator.muse_gateway import MuseGateway
from app.ai_creator.muse_pool import API_PREFIX
from app.config import ensure_ffmpeg

AUTO = API_PREFIX + "/auto"
BASE = "https://muse.example.test"
KEY = "private-muse-key"
AUTH = {"base_url": BASE, "api_key": KEY}
LESSON = {"idea": "Gọi món ở quán cà phê", "german_level": "A1", "count": 2, "duration": 4}
GERMAN_VOICES = ("de-DE-KatjaNeural", "de-DE-ConradNeural")


class AutoFilmTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        ffmpeg, cls.ffprobe = ensure_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "shot.mp4"
            subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                            "color=cyan:s=64x36:r=30:d=0.2", "-c:v", "libx264", str(clip)],
                           timeout=30, check=True)
            cls.clip = clip.read_bytes()

    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, MUSE_GATEWAY_URL=BASE, MUSE_GATEWAY_API_KEY=""))
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.root, SETTINGS_FILE=self.root / "cfg"))
        stack.enter_context(patch.multiple(
            muse_api, BASE_DIR=self.root, WORKSPACE_DIR=self.root / "queue",
            MuseGateway=partial(MuseGateway, transport=httpx.MockTransport(self.gateway)),
        ))
        stack.enter_context(patch.object(film_api, "PLAN_DB", self.root / "plans.sqlite3"))
        stack.enter_context(patch.object(film_api, "resolve_active_llm_credentials", return_value={"api_key": KEY}))
        stack.enter_context(patch("shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)))
        self.app = FastAPI()
        self.app.include_router(muse_api.router)
        self.app.include_router(film_api.router)
        self.lifespan = AsyncExitStack()
        stack.push_async_callback(self.lifespan.aclose)
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ))
        self.model_access = True
        self.fail_on = None
        self.partial_on = None
        self.submitted = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.downloading = asyncio.Event()
        self.release_media = asyncio.Event()
        self.release_media.set()
        self.calls = []
        self.tasks = []
        self.body = {
            **AUTH, "request_id": str(uuid.uuid4()), "model": "muse-video", "concurrency": 1,
            "plan": {"brief": {"idea": "Mèo cam mở cửa rồi chạy ra vườn", "count": 2,
                               "duration": 5, "ratio": "16:9"}},
        }

    async def gateway(self, request):
        self.calls.append(request)
        if request.url.path == "/v1/models":
            if not self.model_access:
                return httpx.Response(401, text=KEY)
            return httpx.Response(200, json={"data": [{"id": "muse-video", "kind": "video"}]})
        if request.method == "POST" and request.url.path == "/v1/tasks":
            task = json.loads(request.content)
            self.tasks.append(task)
            self.submitted.set()
            await self.release.wait()
            return httpx.Response(202, json={
                "id": task["idempotency_key"], "account_id": "private-account",
                "status": "failed" if len(self.tasks) == self.fail_on else "succeeded",
                "partial": len(self.tasks) == self.partial_on,
                "url": "/api/media/shot.mp4",
            })
        if request.url.path == "/api/media/shot.mp4":
            self.downloading.set()
            await self.release_media.wait()
            return httpx.Response(200, content=self.clip)
        self.fail(f"Unexpected Muse request {request.method} {request.url.path}")

    async def start(self):
        response = await self.client.post(AUTO, json=self.body)
        self.assertIn(response.status_code, (200, 202), response.text)
        self.assertNotIn(KEY, response.text)
        self.url = AUTO + "/" + response.json()["id"]
        return response.json()

    async def finish(self, expected):
        task = self.app.state.auto_film.task
        if task:
            await asyncio.wait_for(task, timeout=60)
        response = await self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(KEY, response.text)
        self.assertNotIn("private-account", response.text)
        result = response.json()
        self.assertEqual(result["status"], expected, result)
        self.assertEqual((await self.client.get(AUTO)).json(), result)
        return result

    async def test_one_click_writes_connected_prompts_and_downloadable_film_once(self):
        self.assertEqual((await self.client.get(AUTO)).json()["status"], "idle")
        started = await self.start()
        result = await self.finish("completed")
        self.assertEqual((result["planned"], result["total"], result["succeeded"]), (2, 2, 2))
        shots = film_api.get_plan(result["plan_id"]).shots
        self.assertEqual(shots[1].start, shots[0].end)
        self.assertEqual([t["prompt"] for t in self.tasks], [shot.prompt for shot in shots])
        for task in self.tasks:
            self.assertEqual((task["model"], task["duration"], task["ratio"]), ("muse-video", 5, "16:9"))
        for request in self.calls:
            self.assertEqual(request.headers.get("Authorization"), "Bearer " + KEY)
        path = Path(result["assembly"]["saved_path"])
        self.assertEqual(path.parent.name, storage_manager.SUBFOLDER_MAP["edited"])
        w, h, duration, audio = await muse_assembly._probe(self.ffprobe, path)
        self.assertEqual((w, h, audio), (64, 36, True))
        self.assertAlmostEqual(duration, 0.4, delta=.04)
        download = await self.client.get(result["assembly"]["url"] + "?download=true")
        self.assertEqual(download.content, path.read_bytes())
        self.assertIn("attachment", download.headers["content-disposition"])

        await self.lifespan.aclose()
        for file in self.root.rglob("*"):
            if file.is_file():
                for secret in (KEY, "private-account"):
                    self.assertNotIn(secret.encode(), file.read_bytes())
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        calls = len(self.calls)
        self.assertEqual((await self.start())["id"], started["id"])
        self.assertEqual((await self.finish("completed"))["batch_id"], result["batch_id"])
        self.assertEqual(len(self.calls), calls)

    async def test_pause_drain_restart_resume_and_competing_starts(self):
        self.release.clear()
        started = await self.start()
        await asyncio.wait_for(self.submitted.wait(), 10)
        self.assertEqual((await self.start())["id"], started["id"])
        other = {**self.body, "request_id": uuid.uuid4().hex}
        self.assertEqual((await self.client.post(AUTO, json=other)).status_code, 409)
        manual = await self.client.post(API_PREFIX + "/batches", json={**AUTH, "prompts": ["other"]})
        self.assertEqual(manual.status_code, 409)
        paused = await self.client.post(self.url + "/pause", json={})
        self.assertIn(paused.json()["status"], ("pausing", "paused"))
        self.release.set()
        stopped = await self.finish("paused")
        self.assertTrue(stopped["can_resume"])
        self.assertEqual(stopped["succeeded"], 1)
        await self.lifespan.aclose()
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        self.assertEqual((await self.client.get(AUTO)).json()["status"], "paused")
        self.assertEqual(len(self.tasks), 1)
        wrong = await self.client.post(self.url + "/resume", json={**AUTH, "base_url": "https://other.test"})
        self.assertIn(wrong.status_code, (400, 409))
        self.assertTrue(all(r.url.host == "muse.example.test" for r in self.calls))
        self.assertTrue((await self.client.post(self.url + "/resume", json=AUTH)).is_success)
        complete = await self.finish("completed")
        self.assertEqual(stopped["batch_id"], complete["batch_id"])
        self.assertEqual(len(self.tasks), 2)
        self.assertNotEqual(self.tasks[0]["prompt"], self.tasks[1]["prompt"])

    async def test_one_click_narration_subtitles_and_captions_follow_real_timing(self):
        self.body.update(voice="vi-VN-HoaiMyNeural", subtitles=True)
        self.body["plan"]["brief"].update(audience="Gia đình có mèo", purpose="Kể chuyện ngắn")
        spoken = []

        async def speech(text, voice, destination, ffmpeg):
            spoken.append((text, voice))
            # 150 ms per test line, while each real MP4 is 200 ms and the brief requested 5 s.
            sf.write(destination, 0.2 * np.sin(np.arange(7200) / 16), 48000)

        with patch.object(film_dub, "_speech", speech):
            await self.start()
            result = await self.finish("completed")
        self.assertEqual(result["audience"], "Gia đình có mèo")
        self.assertEqual(result["purpose"], "Kể chuyện ngắn")
        self.assertEqual(len(set(result["captions"])), 3)
        self.assertTrue(result["can_change_tracks"])
        self.assertEqual(result["voice"], self.body["voice"])
        self.assertTrue(result["subtitles"])
        draft = film_api.get_plan(result["plan_id"])
        self.assertEqual(result["hook"], draft.hook)
        self.assertEqual(spoken, [(s.narration, self.body["voice"]) for s in draft.shots])
        self.assertEqual(len(spoken), 2)
        srt_url = result["assembly"]["srt_url"]
        srt = await self.client.get(srt_url + "?download=true")
        self.assertEqual(srt.status_code, 200)
        self.assertIn("attachment", srt.headers["content-disposition"])
        self.assertIn("00:00:00,000 --> 00:00:00,150", srt.text)
        self.assertIn("00:00:00,200 --> 00:00:00,350", srt.text)
        self.assertIn(spoken[0][0], srt.text)
        output = Path(result["assembly"]["saved_path"])
        self.assertEqual(output.with_suffix(".srt").read_bytes(), srt.content)
        _, _, duration, audio = await muse_assembly._probe(self.ffprobe, output)
        self.assertTrue(audio)
        self.assertAlmostEqual(duration, .4, delta=.04)
        await self.lifespan.aclose()
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        self.assertEqual((await self.finish("completed"))["captions"], result["captions"])
        self.assertEqual((await self.client.get(srt_url)).content, srt.content)
        output.with_suffix(".srt").unlink()
        self.assertEqual((await self.client.get(srt_url)).status_code, 404)
        self.assertNotIn("srt_url", (await self.client.get(self.url)).json()["assembly"])

    async def test_voice_failure_rejoin_with_saved_script_after_deletion_no_new_muse_calls(self):
        self.body.update(voice="vi-VN-NamMinhNeural", subtitles=True)
        with patch.object(film_dub, "_speech", side_effect=RuntimeError(KEY)):
            await self.start()
            failed = await self.finish("failed")
        self.assertTrue(failed["can_resume"])
        self.assertEqual(failed["succeeded"], 2)
        self.assertIsNone(failed["assembly"]["url"])
        before = len(self.calls)
        draft = film_api.get_plan(failed["plan_id"])
        film_api.remove_plan(draft.id, draft.revision)
        with patch.object(film_dub, "_speech", side_effect=AssertionError("Unexpected request")) as speaker:
            response = await self.client.post(self.url + "/resume", json={"voice": "none", "subtitles": True})
            self.assertTrue(response.is_success)
            complete = await self.finish("completed")
            speaker.assert_not_called()
        self.assertEqual(complete["voice"], "none")
        self.assertEqual(complete["batch_id"], failed["batch_id"])
        self.assertEqual(len(self.calls), before)
        cues = await self.client.get(complete["assembly"]["srt_url"])
        self.assertIn(draft.shots[0].narration, cues.text)
        self.assertIn("00:00:00,200 --> 00:00:00,400", cues.text)

    async def test_invalid_voice_or_subtitles_rejected_before_post(self):
        for extra in ({"voice": "some-shell-value"}, {"subtitles": "yes"}):
            res = await self.client.post(AUTO, json={**self.body, **extra})
            self.assertEqual(res.status_code, 422)
            self.assertNotIn(KEY, res.text)
        self.assertEqual(self.calls, [])

    async def test_german_local_default_renders_two_real_scenes_without_muse(self):
        self.body = {"request_id": uuid.uuid4().hex, "plan": {"brief": LESSON}}
        spoken = []

        async def speech(text, voice, destination, ffmpeg):
            spoken.append((text, voice))
            hz = 500 if voice == GERMAN_VOICES[0] else 850
            sf.write(destination, .4 * np.sin(2 * np.pi * hz * np.arange(28800) / 48000), 48000)

        with patch.object(film_dub, "_speech", speech):
            await self.start()
            result = await self.finish("completed")
        self.assertEqual((result["renderer"], result["voice"], result["subtitles"]), ("local", "de-dialogue", True))
        self.assertFalse(result["can_change_tracks"])
        self.assertFalse(self.calls)
        queue = self.app.state.muse_queue
        self.assertEqual(queue.gateway_url(result["batch_id"]), "local:animation")
        draft = film_api.get_plan(result["plan_id"])
        self.assertEqual(spoken, [(s.narration, voice) for s, voice in zip(draft.shots, GERMAN_VOICES)])
        self.assertEqual(len(spoken), 2)
        output = Path(result["assembly"]["saved_path"])
        download = await self.client.get(result["assembly"]["url"] + "?download=true")
        self.assertEqual(download.content, output.read_bytes())
        width, height, duration, audio = await muse_assembly._probe(self.ffprobe, output)
        self.assertTrue(audio)
        self.assertAlmostEqual(width / height, 9 / 16, delta=.01)
        srt = await self.client.get(result["assembly"]["srt_url"])
        self.assertEqual(srt.status_code, 200)
        cues = srt.text.strip().split("\n\n")
        self.assertEqual(len(cues), 2)
        pcm = await asyncio.to_thread(subprocess.check_output, [
            ensure_ffmpeg()[0], "-v", "error", "-nostdin", "-i", str(output),
            "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "f32le", "pipe:1",
        ], timeout=15)
        sound = np.frombuffer(pcm, dtype="<f4")
        elapsed = 0
        for shot, cue, hz in zip(draft.shots, cues, (500, 850)):
            source = queue.media(result["batch_id"], shot.index)
            _, _, length, has_audio = await muse_assembly._probe(self.ffprobe, source)
            self.assertTrue(has_audio)
            self.assertGreaterEqual(length, 1.95)
            self.assertLessEqual(length, 4.05)
            # Check for the requested speaker in the actual audio, not just the database.
            samples = sound[round(elapsed * 8000):round((elapsed + length) * 8000)]
            peak = np.argmax(np.abs(np.fft.rfft(samples))) * 8000 / len(samples)
            self.assertAlmostEqual(peak, hz, delta=10)
            self.assertEqual(cue.splitlines()[2:], [shot.narration, shot.translation])
            self.assertTrue(cue.splitlines()[1].startswith(muse_assembly._timestamp(elapsed) + " --> "))
            elapsed += round(length * 30) / 30
        self.assertAlmostEqual(elapsed, duration, delta=.05)

    async def test_german_muse_export_uses_saved_pair_and_recovers_without_resubmission(self):
        path = "/api/creator/plans"
        created = await self.client.post(path, json={"brief": LESSON})
        self.assertEqual(created.status_code, 200, created.text)
        source = created.json()
        path += "/" + source["id"]
        edit = {
            "index": 1, "revision": 1, "action": "Cô gái mang trà đến.", "camera": "Cận cảnh", "end": "Tách trà",
            "narration": "Hier ist Ihr Tee.", "translation": "Trà của anh đây.",
        }
        self.assertEqual((await self.client.patch(path, json=edit)).status_code, 200)
        self.body.update(renderer="muse", plan={"brief": LESSON}, plan_id=source["id"], revision=1)
        stale = await self.client.post(AUTO, json=self.body)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.calls, [])
        self.body["revision"] = 2
        spoken = []

        async def speech(text, voice, destination, ffmpeg):
            spoken.append((text, voice))
            sf.write(destination, .2 * np.sin(np.arange(7200) / 16), 48000)

        with patch.object(film_api, "plan_chunk", side_effect=AssertionError("must not re-plan")):
            with patch.object(film_dub, "_speech", side_effect=RuntimeError(KEY)):
                await self.start()
                failed = await self.finish("failed")
            self.assertEqual(failed["succeeded"], 2)
            self.assertEqual(failed["renderer"], "muse")
            self.assertTrue(failed["can_resume"])
            self.assertFalse(failed["can_change_tracks"])
            self.assertNotEqual(failed["plan_id"], source["id"])
            draft = film_api.get_plan(failed["plan_id"])
            self.assertEqual(draft.shots[0].narration, edit["narration"])
            self.assertEqual(draft.shots[0].translation, edit["translation"])
            self.assertEqual([t["prompt"] for t in self.tasks], [s.prompt for s in draft.shots])
            calls = len(self.calls)
            film_api.remove_plan(source["id"], 2)
            film_api.remove_plan(draft.id, draft.revision)
            await self.lifespan.aclose()
            await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
            for change in ({"voice": "none"}, {"voice": "vi-VN-HoaiMyNeural"}, {"subtitles": False}):
                response = await self.client.post(self.url + "/resume", json=change)
                self.assertEqual(response.status_code, 409)
            with patch.object(film_dub, "_speech", speech):
                self.assertTrue((await self.client.post(self.url + "/resume", json={})).is_success)
                result = await self.finish("completed")
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.tasks), 2)
        self.assertEqual(result["batch_id"], failed["batch_id"])
        self.assertEqual(spoken, [(s.narration, v) for s, v in zip(draft.shots, GERMAN_VOICES)])
        srt = await self.client.get(result["assembly"]["srt_url"])
        self.assertIn("00:00:00,000 --> 00:00:00,150", srt.text)
        self.assertIn("00:00:00,200 --> 00:00:00,350", srt.text)
        for shot in draft.shots:
            self.assertIn(f"{shot.narration}\n{shot.translation}", srt.text)
        _, _, duration, audio = await muse_assembly._probe(self.ffprobe, Path(result["assembly"]["saved_path"]))
        self.assertTrue(audio)
        self.assertAlmostEqual(duration, .4, delta=.04)

    async def test_local_retry_renders_only_missing_turn_and_never_reaches_muse(self):
        from app.ai_creator.muse_pool import QueueError

        clip = self.root / "synced.mp4"
        await asyncio.to_thread(subprocess.run, [
            ensure_ffmpeg()[0], "-v", "error", "-nostdin",
            "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=0.5",
            "-f", "lavfi", "-i", "sine=frequency=700:sample_rate=48000:duration=0.5",
            "-c:v", "libx264", "-c:a", "aac", str(clip),
        ], check=True, timeout=15)
        attempts = []

        async def render(payload, target, ratio, duration):
            attempts.append(payload)
            if len(attempts) == 2:
                raise QueueError("Tạm mất kết nối giọng Đức.")
            target.write_bytes(clip.read_bytes())

        self.body.update(renderer="local", plan={"brief": {**LESSON, "ratio": "16:9"}})
        with patch("app.ai_creator.german_animation.render_scene", render), patch.object(
            film_dub, "_speech", side_effect=AssertionError("do not dub a pre-synced animation twice")
        ):
            await self.start()
            paused = await self.finish("paused")
            self.assertEqual(paused["succeeded"], 1)
            self.assertTrue(paused["can_resume"])
            self.assertEqual((await self.client.get(API_PREFIX + "/batches")).json(), [])
            await self.lifespan.aclose()
            await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
            resumed = await self.client.post(self.url + "/resume", json={})
            self.assertEqual(resumed.status_code, 200)
            result = await self.finish("completed")
        self.assertEqual(result["batch_id"], paused["batch_id"])
        self.assertEqual([p["index"] for p in attempts], [1, 2, 2])
        self.assertEqual(attempts[1], attempts[2])
        self.assertEqual(attempts[0]["topic"], "cafe")
        self.assertEqual(attempts[1]["level"], "A1")
        self.assertEqual(self.calls, [])

    async def test_invalid_german_modes_and_incomplete_script_prevent_paid_video(self):
        for change in ({"renderer": "local"}, {"voice": "de-dialogue"}, {"renderer": "other"},
                       {"plan": {"brief": LESSON}, "plan_id": uuid.uuid4().hex},
                       {"plan": {"brief": LESSON}, "revision": 1}):
            response = await self.client.post(AUTO, json={**self.body, **change})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn(KEY, response.text)
        self.assertEqual(self.calls, [])
        self.body.update(renderer="muse", plan={"brief": LESSON, "provider": "openai"})
        with patch("app.ai_creator.film_plan.ai_hub.call_llm_text", return_value='{"shots": []}'):
            await self.start()
            result = await self.finish("failed")
        self.assertEqual(result["planned"], 0)
        self.assertFalse(result["batch_id"])
        self.assertEqual(self.tasks, [])

    async def test_piper_checked_before_sending_muse_and_voice_list_refreshes(self):
        from app.ai_creator.muse_pool import QueueError
        self.body["voice"] = "piper"
        with patch("app.ai_creator.auto_film.available_voices", return_value=["piper"]):
            self.assertEqual((await self.client.get(AUTO)).json()["local_voices"], ["piper"])
        with patch("app.ai_creator.auto_film.prepare_piper", side_effect=QueueError("Piper không đọc được.")) as preflight:
            await self.start()
            failed = await self.finish("failed")
        preflight.assert_awaited_once()
        self.assertIn("Piper", failed["message"])
        self.assertFalse(self.calls)

    async def test_unavailable_local_voice_never_sends_lines_to_edge_or_renders_video(self):
        self.body["voice"] = "system"

        async def empty_recording(text, voice, destination, ffmpeg):
            self.assertEqual(voice, "system")
            sf.write(destination, np.zeros(1000), 48000)

        with patch.object(film_dub, "_speech", empty_recording):
            await self.start()
            failed = await self.finish("failed")
        self.assertIn("Linh", failed["message"])
        self.assertEqual(failed["planned"], 0)
        self.assertFalse(failed["batch_id"])
        self.assertFalse(self.calls)

    async def test_retry_only_failed_scene_and_resume_failed_export_without_muse(self):
        self.fail_on = 2
        await self.start()
        stopped = await self.finish("failed")
        self.assertEqual((stopped["succeeded"], stopped["failed"]), (1, 1))
        self.assertTrue(stopped["can_retry"])
        self.assertFalse((stopped["assembly"] or {}).get("url"))
        self.assertEqual(len(self.tasks), 2)
        with patch.object(muse_assembly, "_normalize", side_effect=ValueError("failed encode")):
            self.assertTrue((await self.client.post(self.url + "/retry", json=AUTH)).is_success)
            interrupted = await self.finish("failed")
        self.assertTrue(interrupted["can_resume"])
        self.assertFalse(interrupted["can_retry"])
        self.assertEqual(interrupted["succeeded"], 2)
        self.assertEqual(len(self.tasks), 3)
        self.assertEqual(self.tasks[1]["prompt"], self.tasks[2]["prompt"])
        self.assertNotEqual(self.tasks[1]["idempotency_key"], self.tasks[2]["idempotency_key"])
        calls = len(self.calls)
        self.assertTrue((await self.client.post(self.url + "/resume", json={})).is_success)
        complete = await self.finish("completed")
        self.assertEqual(stopped["batch_id"], complete["batch_id"])
        self.assertEqual(len(self.calls), calls)

    async def test_shutdown_mid_download_recovers_saved_media_without_resubmitting(self):
        self.release_media.clear()
        self.body["plan"]["brief"]["count"] = 1
        await self.start()
        await asyncio.wait_for(self.downloading.wait(), 10)
        running = (await self.client.get(self.url)).json()
        self.assertEqual(running["status"], "rendering")
        await self.lifespan.aclose()
        calls = len(self.calls)
        self.release_media.set()
        await self.lifespan.enter_async_context(self.app.router.lifespan_context(self.app))
        recovered = await self.finish("paused")
        self.assertEqual(recovered["batch_id"], running["batch_id"])
        self.assertEqual(len(self.calls), calls)
        self.assertTrue((await self.client.post(self.url + "/resume", json=AUTH)).is_success)
        result = await self.finish("completed")
        self.assertEqual(result["batch_id"], running["batch_id"])
        self.assertEqual(len(self.tasks), 1)
        self.assertEqual(sum(r.url.path == "/api/media/shot.mp4" for r in self.calls), 2)

    async def test_malformed_requests_never_contact_muse_or_echo_the_key(self):
        for bad in ({"request_id": KEY}, {"concurrency": True}, {"plan": {"brief": {"idea": " "}}},
                    {"plan": {"brief": {"idea": "film", "count": 1001}}}, {"copies": 2}):
            response = await self.client.post(AUTO, json={**self.body, **bad})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn(KEY, response.text)
        self.assertEqual(self.calls, [])
        self.assertEqual((await self.client.get(AUTO)).json()["status"], "idle")

    async def test_gateway_refusal_blocks_paid_planning_and_video_requests(self):
        self.model_access = False
        self.body["plan"]["provider"] = "gemini"
        with patch.object(film_api, "plan_chunk") as planner:
            await self.start()
            result = await self.finish("failed")
            self.assertFalse(result["batch_id"])
            self.assertEqual([r.url.path for r in self.calls], ["/v1/models"])
            planner.assert_not_called()
            self.assertFalse(film_api.PLAN_DB.exists())

    async def test_missing_local_encoder_prevents_paid_work(self):
        with patch("app.ai_creator.auto_film.ensure_ffmpeg", side_effect=RuntimeError(KEY)):
            await self.start()
            failed = await self.finish("failed")
        self.assertIn("FFmpeg", failed["message"])
        self.assertTrue(failed["can_resume"])
        self.assertFalse(film_api.PLAN_DB.exists())
        self.assertFalse(self.calls)

    async def test_partial_requires_explicit_retry_and_keeps_other_scenes(self):
        self.partial_on = 1
        await self.start()
        partial = await self.finish("failed")
        self.assertTrue(partial["can_retry"])
        self.assertEqual(partial["failed"], 1)
        self.assertEqual((await self.client.post(self.url + "/resume", json=AUTH)).status_code, 409)
        self.assertEqual(len(self.tasks), 2)
        self.assertTrue((await self.client.post(self.url + "/retry", json=AUTH)).is_success)
        await self.finish("completed")
        self.assertEqual(len(self.tasks), 3)
        self.assertEqual(self.tasks[0]["prompt"], self.tasks[2]["prompt"])
        self.assertNotEqual(self.tasks[0]["idempotency_key"], self.tasks[2]["idempotency_key"])

    async def test_muse_pool_retry_still_finishes_the_automatic_film(self):
        self.fail_on = 2
        await self.start()
        failed = await self.finish("failed")
        path = f"{API_PREFIX}/batches/{failed['batch_id']}/retry"
        res = await self.client.post(path, json={"api_key": KEY})
        self.assertTrue(res.is_success)
        complete = await self.finish("completed")
        self.assertEqual(failed["batch_id"], complete["batch_id"])
        self.assertEqual(len(self.tasks), 3)

    async def test_pause_during_ai_writing_saves_chunk_before_submitting_any_video(self):
        entered, release = threading.Event(), threading.Event()
        original = film_api.plan_chunk
        offsets = []

        def generate(brief, offset, size, **kwargs):
            offsets.append(offset)
            entered.set()
            if not release.wait(10):
                raise TimeoutError
            return original(brief, offset, size, previous=kwargs["previous"])

        self.body["plan"]["provider"] = "gemini"
        with patch.multiple(film_api, CHUNK=1, plan_chunk=generate):
            await self.start()
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                pause = await self.client.post(self.url + "/pause", json={})
                self.assertEqual(pause.json()["status"], "pausing")
            finally:
                release.set()
            stopped = await self.finish("paused")
            self.assertEqual(stopped["planned"], 1)
            self.assertFalse(self.tasks)
            self.assertTrue((await self.client.post(self.url + "/resume", json=AUTH)).is_success)
            await self.finish("completed")
            self.assertEqual(offsets, [0, 1])

    async def test_resume_reuses_accepted_ai_chunks_before_any_video_is_sent(self):
        original = film_api.plan_chunk
        offsets = []

        def generate(brief, offset, size, **kwargs):
            offsets.append(offset)
            if len(offsets) == 2:
                raise RuntimeError(KEY)
            return original(brief, offset, size, previous=kwargs["previous"])

        self.body["plan"]["provider"] = "gemini"
        with patch.multiple(film_api, CHUNK=1, plan_chunk=generate):
            await self.start()
            stopped = await self.finish("failed")
            self.assertTrue(stopped["can_resume"])
            self.assertEqual(stopped["planned"], 1)
            self.assertEqual(self.tasks, [])
            self.assertTrue((await self.client.post(self.url + "/resume", json=AUTH)).is_success)
            complete = await self.finish("completed")
        self.assertEqual(offsets, [0, 1, 1])
        self.assertEqual(complete["plan_id"], stopped["plan_id"])
        shots = film_api.get_plan(complete["plan_id"]).shots
        self.assertEqual(shots[0].end, shots[1].start)
        self.assertEqual([t["prompt"] for t in self.tasks], [shot.prompt for shot in shots])

    async def test_timed_muse_draft_blocks_after_partial_and_restarts_from_last_good_frame(self):
        clip = self.root / "longer.mp4"
        ffmpeg, _ = ensure_ffmpeg()
        await asyncio.to_thread(
            subprocess.run, [ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                             "color=cyan:s=96x54:r=30:d=3", "-c:v", "libx264", str(clip)],
            timeout=30, check=True,
        )
        self.clip = clip.read_bytes()
        plan = {"brief": {"idea": "Một chú mèo đi tìm chuông", "target_seconds": 30, "ratio": "16:9"}}
        draft = (await self.client.post("/api/creator/plans", json=plan)).json()
        self.body.update(plan=plan, plan_id=draft["id"], revision=draft["revision"], concurrency=4)
        self.partial_on = 2
        await self.start()
        failed = await self.finish("failed")
        self.assertTrue(failed["can_retry"])
        self.assertEqual((len(self.tasks), failed["failed"]), (2, 5))
        self.assertNotIn("images", self.tasks[0])
        self.assertEqual((await self.client.post(self.url + "/resume", json=AUTH)).status_code, 409)
        self.partial_on = None
        self.assertTrue((await self.client.post(self.url + "/retry", json=AUTH)).is_success)
        result = await self.finish("completed")
        self.assertEqual((len(self.tasks), result["succeeded"]), (7, 6))
        self.assertEqual(self.tasks[1]["prompt"], self.tasks[2]["prompt"])
        for task in self.tasks[1:]:
            self.assertTrue(task["images"][0].startswith("data:image/jpeg;base64,"))
        path = Path(result["assembly"]["saved_path"])
        _, _, duration, _ = await muse_assembly._probe(self.ffprobe, path)
        self.assertAlmostEqual(duration, 30, delta=.04)
