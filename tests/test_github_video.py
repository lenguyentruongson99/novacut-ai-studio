"""Local fixtures exercise the actual job, ffprobe and vault code. No remote service is called."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app import storage_manager
from app.ai_creator import film_api
from app.ai_creator import github_video as video
from app.ai_creator.muse_pool import QueueError

SCHEMA = {
    "info": {"title": "MoneyPrinterTurbo"},
    "paths": {"/api/v1/videos": {"post": {}}, "/api/v1/tasks/{task_id}": {"get": {}}},
}
RESULT = "/tasks/test-1/final-1.mp4"


def task(**fields):
    return httpx.Response(200, json={"status": 200, "data": {"task_id": "test-1", **fields}})


class GitHubVideoTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        ffmpeg, _ = video.ensure_ffmpeg()
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "test.mp4"
            subprocess.run([
                ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=teal:s=720x1280:r=24:d=2",
                "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", str(output),
            ], check=True, timeout=30)
            cls.fixture = output.read_bytes()

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(video, "BASE_DIR", self.work))
        stack.enter_context(patch.object(video.github_setup, "BASE_DIR", self.work))
        stack.enter_context(patch.object(film_api, "PLAN_DB", self.work / "plans.sqlite"))
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.work, SETTINGS_FILE=self.work / "settings"))
        stack.enter_context(patch.dict(os.environ, NOVACUT_MPT_DIR=str(self.work), NOVACUT_MONEYPRINTER_KEY=""))
        (self.work / ".env").write_text("NOVACUT_MONEYPRINTER_KEY=local-test-key")
        self.config = self.work / "config.toml"
        self.config.write_text("[app]\nupload_post_auto_upload = false")
        self.requests = []
        self.queue = []
        self.schema = SCHEMA
        self.events = []

        def handler(request):
            self.requests.append(request)
            self.assertEqual(request.url.host, "127.0.0.1")
            self.assertEqual(request.url.port, 8080)
            if request.url.path == "/openapi.json":
                self.assertNotIn("x-api-key", request.headers)
                return httpx.Response(200, json=self.schema)
            self.assertEqual(request.headers["x-api-key"], "local-test-key")
            self.assertTrue(self.queue, "Unexpected extra API request")
            return self.queue.pop(0)

        def client():
            return httpx.AsyncClient(base_url=video.MPT, transport=httpx.MockTransport(handler))

        stack.enter_context(patch.object(video, "_client", side_effect=client))

    def progress(self, percent, message):
        self.events.append(percent)

    def verify_saved(self, path):
        self.assertEqual(path.parent, storage_manager.get_output_root() / storage_manager.SUBFOLDER_MAP["edited"])
        self.assertEqual(path.read_bytes(), self.fixture)
        self.assertEqual(self.events[-1], 99)

    async def test_mpt_auth_poll_and_download(self):
        self.assertTrue(await video.moneyprinter_ready())
        self.queue = [
            task(), task(state=4, progress=30), task(state=1, videos=[video.MPT + RESULT]),
            httpx.Response(200, content=self.fixture),
        ]
        with patch.object(asyncio, "sleep", new=AsyncMock()):
            output = await video.render_moneyprinter(" Chợ sáng ", "9:16", self.progress)
        self.verify_saved(output)
        self.assertIn(30, self.events)
        self.assertEqual([r.url.path for r in self.requests[2:]],
                         ["/api/v1/videos", "/api/v1/tasks/test-1", "/api/v1/tasks/test-1", RESULT])
        self.assertEqual(self.requests[2].method, "POST")
        payload = json.loads(self.requests[2].content)
        self.assertEqual(payload["video_subject"], "Chợ sáng")
        self.assertEqual(payload["video_count"], 1)
        self.assertEqual(payload["video_aspect"], "9:16")
        self.assertTrue(payload["voice_name"].startswith("vi-VN-"))
        self.assertEqual((payload["bgm_file"], payload["bgm_type"], payload["bgm_volume"]), ("", "", 0))

    async def test_mpt_never_submits_to_unrecognized_server(self):
        self.schema = {"info": {"title": "Another service"}, "paths": SCHEMA["paths"]}
        self.assertFalse(await video.moneyprinter_ready())
        with self.assertRaises(QueueError):
            await video.render_moneyprinter("private", "9:16", self.progress)
        self.assertTrue(all(req.method == "GET" and not req.content for req in self.requests))

    async def test_mpt_rejects_automatic_publishing_and_unverified_config(self):
        for content in ("[app]\nupload_post_auto_upload=true", "[other]", "[broken", ""):
            self.config.write_text(content)
            with self.assertRaises(QueueError):
                await video.render_moneyprinter("private", "9:16", self.progress)
        self.config.unlink()
        with self.assertRaises(QueueError):
            await video.render_moneyprinter("private", "9:16", self.progress)
        self.assertFalse(self.requests)

    async def test_mpt_refuses_foreign_files_and_wrong_task(self):
        for path in ("https://example.org" + RESULT, "/tasks/test-2/final-1.mp4", "/tasks/test-1/../a.mp4"):
            self.queue = [task(), task(state=1, videos=[path])]
            with self.assertRaises(QueueError):
                await video.render_moneyprinter("private", "9:16", self.progress)
        self.queue = [task(task_id="../secret")]
        with self.assertRaises(QueueError):
            await video.render_moneyprinter("private", "9:16", self.progress)
        self.assertTrue(all(r.url.path in ("/openapi.json", "/api/v1/videos", "/api/v1/tasks/test-1")
                            for r in self.requests))

    async def test_mpt_redacts_provider_errors_and_rejects_bad_video(self):
        for replies in (
            [httpx.Response(401, text="local-test-key")],
            [task(), task(state=-1, error="local-test-key")],
            [task(), task(state=1, videos=[RESULT]), httpx.Response(302, headers={"location": "https://example.org"})],
            [task(), task(state=1, videos=[RESULT]), httpx.Response(200, content=b"local-test-key")],
        ):
            self.queue = replies
            with self.assertRaises(QueueError) as error:
                await video.render_moneyprinter("private", "9:16", self.progress)
            self.assertNotIn("local-test-key", str(error.exception))
        self.assertFalse(list(self.work.rglob("*.mp4")))

    def draft(self, duration=1):
        return film_api.create_plan(film_api.CreatePlan(brief=film_api.FilmBrief(
            idea="Mặt trời mọc trên biển. Một con thuyền ra khơi.", duration=duration, count=2,
        )))

    def mock_runtime(self):
        modules = video._runtime() / "node_modules"
        for pkg in ("react", "react-dom", "remotion"):
            (modules / pkg).mkdir(parents=True)
            (modules / pkg / "package.json").write_text("{}")
        if sys.platform == "win32":
            cli = modules / "@remotion/cli/remotion.js"
            cli.parent.mkdir(parents=True)
            cli.with_name("package.json").write_text(json.dumps({"bin": {"remotion": cli.name}}))
            cli.touch()
            return cli.resolve()
        cli = modules / ".bin" / "remotion"
        cli.parent.mkdir()
        cli.touch(mode=0o700)
        return cli

    async def test_remotion_uses_saved_order_safe_props_and_local_cli(self):
        self.assertFalse(video.remotion_ready())
        cli = self.mock_runtime()
        draft = self.draft()
        draft.shots[0].narration = 'Lời thoại "tiếng Việt" </script>'
        draft.shots[1].narration = ""
        film_api._save(draft)
        spawn = asyncio.create_subprocess_exec

        async def fake_spawn(*args, **kwargs):
            if sys.platform == "win32" and args[0] == "/test/node":
                args = args[1:]
            if args[0] != str(cli):
                return await spawn(*args, **kwargs)  # actual ffprobe
            self.assertEqual(args[1], "render")
            self.assertEqual(Path(args[2]).read_bytes(), video.ENTRY.read_bytes())
            self.assertEqual(args[3], "NovaCut")
            self.assertNotIn(draft.shots[0].narration, str(args))
            props = json.loads(Path(args[5].removeprefix("--props=")).read_text())
            self.assertEqual(props["secondsPerShot"], 1)
            self.assertEqual([s["text"] for s in props["shots"]], [draft.shots[0].narration, draft.shots[1].action])
            self.assertEqual((props["width"], props["height"]), (720, 1280))
            Path(args[4]).write_bytes(self.fixture)
            stdout = asyncio.StreamReader()
            stdout.feed_data(b"Rendered 24/48\n")
            stdout.feed_eof()
            return SimpleNamespace(stdout=stdout, wait=AsyncMock(return_value=0), returncode=0)

        with patch.object(asyncio, "create_subprocess_exec", new=fake_spawn), patch.object(
            video.github_setup, "_tool", return_value="/test/node",
        ):
            output = await video.render_remotion(draft.id, self.progress)
        self.verify_saved(output)
        self.assertIn(52, self.events)
        self.assertFalse(self.requests)
        self.assertFalse(list(video._runtime().glob("render-*")))

    async def test_remotion_requires_complete_saved_plan(self):
        draft = self.draft()
        draft.shots.pop()
        film_api._save(draft)
        with self.assertRaisesRegex(QueueError, "Hoàn tất"):
            await video.render_remotion(draft.id, self.progress)
        with self.assertRaisesRegex(QueueError, "kịch bản"):
            await video.render_remotion("absent", self.progress)
        self.assertFalse(self.requests)

    async def test_remotion_rejects_incomplete_render_and_removes_scratch(self):
        self.mock_runtime()
        draft = self.draft(duration=3)

        async def incomplete(work, output, seconds, progress):
            self.assertEqual(seconds, 6)
            output.write_bytes(self.fixture)

        with (
            patch.object(video, "remotion_ready", return_value=True),
            patch.object(video, "_execute_remotion", incomplete),
            self.assertRaisesRegex(QueueError, "chưa đủ cảnh"),
        ):
            await video.render_remotion(draft.id, self.progress)
        self.assertFalse(list(self.work.rglob("*.mp4")))
