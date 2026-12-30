"""Run the creator tools through ASGI without accessing a user's services or keys."""
import asyncio
import io
import os
import tempfile
import unittest
import zipfile
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from app import ai_hub
from app.ai_creator import github_api as api
from app.ai_creator import github_sources as src
from app.ai_creator.muse_pool import QueueError

BASE = api.BASE
ORIGIN = "http://127.0.0.1:8765"


class GitHubAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.multiple(ai_hub, OLLAMA_SELECTION=self.work / "model", AI_CONNECTIONS_FILE=self.work / "ai"))
        stack.enter_context(patch.dict(os.environ, NOVACUT_OLLAMA_MODEL=""))
        stack.enter_context(patch.object(src, "SOURCES", self.work / "sources"))
        self.tags = {"models": [{"name": "local:2b"}, {"name": "bad:cloud"},
                                 {"name": "server", "remote_host": "https://example.invalid"}, None]}
        self.probe = stack.enter_context(patch.object(api, "_probe", side_effect=lambda url:
                                        self.tags if url.startswith(api.OLLAMA) else {"status": True}))
        self.images = dict(
            comfyui={"ready": False, "online": True, "checkpoints": [], "message": "Thiếu mô hình"},
            iopaint={"ready": False, "message": "Offline"},
            upscayl={"ready": False, "installed": True, "message": "GPU"},
        )
        stack.enter_context(patch.object(api.github_images, "image_options", return_value=self.images))
        stack.enter_context(patch.object(api.github_video, "moneyprinter_ready", return_value=False))
        stack.enter_context(patch.object(api.github_setup, "installed", return_value=False))
        stack.enter_context(patch.object(api.github_setup, "can_start", return_value=False))
        stack.enter_context(patch.object(api.github_setup, "close_services", new=AsyncMock()))
        self.app = FastAPI()
        self.app.include_router(api.router)
        await stack.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url=ORIGIN, headers={"Origin": ORIGIN}))

    async def test_catalog_distinguishes_ready_installed_downloaded(self):
        self.probe.assert_not_called()
        data = (await self.client.get(BASE)).json()
        self.assertEqual(len(data["projects"]), 11)
        rows = {item["id"]: item for item in data["projects"]}
        self.assertEqual(rows.keys(), src.MANIFEST.keys())
        self.assertFalse(any(item["source_present"] for item in data["projects"]))
        self.assertFalse(rows["upscayl"]["can_install"] or rows["upscayl"]["ready"])
        self.assertFalse(rows["comfyui"]["can_start"])
        self.assertEqual(rows["webui"]["action_url"], api.WEBUI)
        self.assertEqual(data["models"], ["local:2b"])
        self.assertIsNone(data["job"])
        self.assertIn(BASE + "/images/{tool}", self.app.openapi()["paths"])

    async def test_turbo_setup_is_separate_from_narration_and_scoped_to_vieneu(self):
        payload = {"action": "install-turbo"}
        with (patch.object(api, "available_voices", return_value=["vieneu"]),
              patch.object(api.github_setup, "can_install", return_value=True),
              patch.object(api.github_setup, "install", new=AsyncMock(return_value=None)) as install,
              patch.object(api.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10))):
            row = next(p for p in (await self.client.get(BASE)).json()["projects"] if p["id"] == "vieneu")
            self.assertTrue(row["ready"] and row["can_install_turbo"])
            self.assertFalse(row["turbo_ready"] or row["can_install"])
            self.assertEqual((await self.client.post(BASE + "/setup/piper", json=payload)).status_code, 409)
            self.assertEqual((await self.client.post(BASE + "/setup/vieneu-turbo", json=payload)).status_code, 404)
            done = await self.finish(await self.client.post(BASE + "/setup/vieneu", json=payload))
            self.assertEqual((done["status"], done["project"]), ("completed", "vieneu"))
            self.assertEqual(install.await_args.args[0], "vieneu-turbo")
            api.github_setup.installed.return_value = True
            self.assertEqual((await self.client.post(BASE + "/setup/vieneu", json=payload)).status_code, 409)
            install.assert_awaited_once()

    async def test_ollama_select_and_revalidate(self):
        path = BASE + "/ollama/model"
        for name in ("bad:cloud", "server", "secret", "   !"):
            self.assertEqual((await self.client.post(path, json={"model": name})).status_code, 422)
        self.assertFalse(ai_hub.OLLAMA_SELECTION.exists())
        self.assertEqual((await self.client.post(path, json={"model": "local:2b"})).status_code, 200)
        self.assertEqual(ai_hub.resolve_active_llm_credentials("ollama")["model"], "local:2b")
        self.assertTrue((await self.client.get(BASE)).json()["projects"][0]["ready"])
        self.tags["models"] = []
        self.assertFalse((await self.client.get(BASE)).json()["projects"][0]["ready"])
        await self.client.post(path, json={"model": ""})
        self.assertIsNone(ai_hub.resolve_active_llm_credentials("ollama"))

    async def test_guard_and_setup_allowlist(self):
        path = BASE + "/setup/"
        with patch.object(src, "download") as download:
            for headers in ({"origin": "https://example.com"}, {"host": "example.com", "origin": "http://example.com"},
                            {"sec-fetch-site": "cross-site"}):
                r = await self.client.post(path + "all", json={"action": "source"}, headers=headers)
                self.assertEqual(r.status_code, 403)
            self.assertEqual((await self.client.post(path + "all", content=b'{"action":"source"}')).status_code, 415)
            for key, payload, code in (("all", {"action": "install"}, 404), ("foo", {"action": "source"}, 404),
                                       ("ollama", {"action": "start"}, 409), ("webui", {"action": "exec"}, 422),
                                       ("piper", {"action": "install", "url": "file:///tmp"}, 422)):
                self.assertEqual((await self.client.post(path + key, json=payload)).status_code, code)
            download.assert_not_called()

    async def finish(self, response):
        self.assertEqual(response.status_code, 202, response.text)
        await asyncio.wait_for(self.app.state.github_task, 3)
        return (await self.client.get(BASE + "/jobs/" + response.json()["id"])).json()

    async def test_concurrent_jobs_and_video_publication(self):
        gate = asyncio.Event()

        async def render(idea, ratio, progress):
            self.assertEqual((idea, ratio), ("Hà Nội", "9:16"))
            progress(50, "Đang dựng")
            await gate.wait()
            return self.work / "Thành phố #1.mp4"

        with patch.object(api.github_video, "render_moneyprinter", side_effect=render):
            r = await self.client.post(BASE + "/video/moneyprinter", json={"idea": " Hà Nội ", "ratio": "9:16"})
            status = (await self.client.get(BASE)).json()["job"]
            self.assertEqual(status["status"], "running")
            self.assertEqual(status["progress"], 50)
            other = await self.client.post(BASE + "/setup/all", json={"action": "source"})
            self.assertEqual(other.status_code, 409)
            gate.set()
            done = await self.finish(r)
        self.assertEqual(done["status"], "completed")
        self.assertIn("%231.mp4&download=true", done["download_url"])
        self.assertNotIn("Hà Nội", str(done))
        self.assertEqual((await self.client.get(BASE + "/jobs/unknown")).status_code, 404)

    async def test_render_failure_and_validation(self):
        with patch.object(api.github_video, "render_remotion", side_effect=QueueError("Thiếu cảnh")) as render:
            path = BASE + "/video/remotion"
            self.assertEqual((await self.client.post(path, json={"plan_id": "../x"})).status_code, 422)
            job = await self.finish(await self.client.post(path, json={"plan_id": "a" * 32}))
            self.assertEqual((job["status"], job["message"]), ("failed", "Thiếu cảnh"))
            self.assertEqual(render.await_count, 1)
        with patch.object(api.github_setup, "can_install", return_value=True), \
                patch.object(api.github_setup, "install", side_effect=ValueError("private provider data")):
            job = await self.finish(await self.client.post(BASE + "/setup/webui", json={"action": "install"}))
            self.assertNotIn("private provider data", str(job))
            self.assertEqual(job["status"], "failed")

    async def test_start_and_install_dispatch(self):
        async def run(key, callback):
            callback(100, "Đã xong")
        for kind in ("install", "start"):
            with (patch.object(api.github_setup, kind, side_effect=run) as action,
                  patch.object(api.github_setup, "can_" + kind, return_value=True),
                  patch.object(api.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10))):
                job = await self.finish(await self.client.post(BASE + "/setup/webui", json={"action": kind}))
                action.assert_awaited_once()
                self.assertEqual(job["status"], "completed")
                self.assertEqual(job["message"], "Đã xong")


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(src, "SOURCES", self.work / "sources"))
        self.enterContext(patch.object(src.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10)))
        self.urls = []
        self.bodies = {}
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.reply))
        self.enterContext(patch.object(src.httpx, "AsyncClient", return_value=self.client))

    def reply(self, request):
        self.urls.append(str(request.url))
        return httpx.Response(200, content=self.bodies[str(request.url)])

    def archive(self, key, bad="", revision=None):
        meta = src.MANIFEST[key]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            folder = meta["repo"].split("/")[-1] + "-" + meta["commit"] + "/"
            z.comment = (revision or meta["commit"]).encode()
            z.writestr(folder + "README.md", "demo")
            if bad:
                z.writestr(folder + bad, "bad")
        self.bodies[f"https://codeload.github.com/{meta['repo']}/zip/{meta['commit']}"] = buf.getvalue()
        return buf.getvalue()

    async def test_all_skip_existing_and_validate_every_pin(self):
        src.SOURCES.mkdir()
        for name in src.MANIFEST:
            body = self.archive(name)
            if name == "piper":
                src.archive_path(name).write_bytes(body)
        await src.download("all", lambda *_: None)
        self.assertEqual(len(self.urls), 10)
        self.assertTrue(all(src.present(name) for name in src.MANIFEST))
        self.assertEqual(len(list(src.SOURCES.iterdir())), 11)
        self.assertTrue(all(len(m["snapshot_sha256"]) == 64 for m in src.MANIFEST.values()))

    async def test_traversal_and_wrong_revision_rejected(self):
        for case in ({"bad": "../escape"}, {"revision": "a" * 40}):
            path = self.work / "bad.zip"
            path.write_bytes(self.archive("piper", **case))
            with self.assertRaises(QueueError):
                src._verify("piper", path)
        with self.assertRaises(QueueError):
            await src.download("piper", lambda *_: None)
        self.assertEqual(list(src.SOURCES.iterdir()), [])

    async def test_keep_conflicting_local_files(self):
        src.SOURCES.mkdir()
        path = src.archive_path("ollama")
        path.write_bytes(b"personal file")
        with self.assertRaises(QueueError):
            await src.download("ollama", lambda *_: None)
        self.assertFalse(self.urls)
        self.assertEqual(path.read_bytes(), b"personal file")
