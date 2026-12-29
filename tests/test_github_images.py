"""Exercise the image routes with local test fixtures, no servers or models required."""
import asyncio
import base64
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from PIL import Image, PngImagePlugin

from app import storage_manager
from app.ai_creator import github_images as images

API = "/api/creator/github/images"
MODEL = "models/sd1.5.safetensors"
PROMPT = {"prompt": "Cầu Tràng Tiền lúc hoàng hôn", "checkpoint": MODEL, "ratio": "16:9"}


def png(size=(32, 16), *, mask=False):
    im = Image.new("RGBA", size, (255, 255, 255, 0) if mask else "red")
    if mask:
        im.putpixel((1, 1), (255, 255, 255, 255))
    meta = PngImagePlugin.PngInfo()
    meta.add_text("private", "private-metadata")
    data = io.BytesIO()
    im.save(data, "PNG", pnginfo=meta)
    return data.getvalue()


class GitHubImageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(images, "_metal_available", return_value=True))
        self.models = self.work / "Các mô hình"
        self.models.mkdir()
        for extension in ("bin", "param"):
            (self.models / f"upscayl-standard-4x.{extension}").touch()
        stack.enter_context(patch.dict(os.environ, NOVACUT_UPSCAYL_BIN=sys.executable,
                                       NOVACUT_UPSCAYL_MODELS=str(self.models)))
        stack.enter_context(patch.multiple(storage_manager, BASE_DIR=self.work, SETTINGS_FILE=self.work / "settings"))
        stack.enter_context(patch.object(images, "BASE_DIR", self.work))
        self.queue = []
        self.requests = []

        def local_service(req):
            self.requests.append(req)
            self.assertEqual(req.url.host, "127.0.0.1")
            if req.url.path == "/object_info/CheckpointLoaderSimple":
                self.assertEqual(req.url.port, 8188)
                options = [[MODEL, "../system.safetensors", "old.ckpt"]]
                return httpx.Response(200, json={"CheckpointLoaderSimple": {"input": {
                    "required": {"ckpt_name": options}
                }}})
            if req.url.path == "/api/v1/server-config":
                self.assertEqual(req.url.port, 8089)
                return httpx.Response(200, json={"modelInfos": [{"name": "lama"}]})
            if not self.queue:
                self.fail("Unexpected request to a local image service")
            return self.queue.pop(0)

        def factory(url):
            return httpx.AsyncClient(base_url=url, transport=httpx.MockTransport(local_service))

        stack.enter_context(patch.object(images, "_client", factory))
        app = FastAPI()
        app.include_router(images.router)
        self.client = await stack.enter_async_context(
            httpx.AsyncClient(base_url="http://testserver", transport=httpx.ASGITransport(app=app))
        )

    def verify_saved(self, response, expected_size):
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        saved = Path(data["saved_path"])
        self.assertEqual(saved.parent, storage_manager.get_output_root() / storage_manager.SUBFOLDER_MAP["ai_created"])
        self.assertNotIn(b"private-metadata", saved.read_bytes())
        self.assertTrue(data["url"].startswith("/api/storage/stream?rel="))
        self.assertEqual(data["download_url"], data["url"] + "&download=true")
        with Image.open(saved) as im:
            self.assertEqual(im.size, expected_size)
            self.assertEqual(im.size, (data["width"], data["height"]))

    async def test_upscayl_missing_metal_not_ready(self):
        with patch.object(images, "_metal_available", return_value=False):
            state = await images._detect("upscayl")
        self.assertTrue(state["installed"])
        self.assertFalse(state["ready"])
        self.assertIn("Metal", state["message"])

    async def test_options_and_idle_detection_without_starting_services(self):
        result = (await self.client.get(API + "/options")).json()
        self.assertTrue(all(service["ready"] for service in result.values()))
        self.assertEqual(result["comfyui"]["checkpoints"], [MODEL])
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(all(req.method == "GET" for req in self.requests))
        with patch.dict(os.environ, NOVACUT_UPSCAYL_BIN="~novacut_nonexistent_account/upscayl-bin"):
            partially_available = await images.image_options()
            self.assertFalse(partially_available["upscayl"]["ready"])
            self.assertTrue(partially_available["comfyui"]["ready"])
        (self.models / "upscayl-standard-4x.bin").unlink()
        with patch.object(images, "_request", side_effect=httpx.ConnectError("no local process")):
            unavailable = await images.image_options()
            self.assertTrue(all(not service["ready"] for service in unavailable.values()))

    async def test_comfy_generate_retrieves_only_named_output(self):
        self.queue = [
            httpx.Response(200, json={"prompt_id": "test-id"}),
            httpx.Response(200, json={}),
            httpx.Response(200, json={"test-id": {"outputs": {"9": {"images": [
                {"type": "output", "filename": "NovaCut_00001_.png", "subfolder": ""}
            ]}}}}),
            httpx.Response(200, content=png((768, 432))),
        ]
        with patch.object(asyncio, "sleep", new=AsyncMock()):
            result = await self.client.post(API + "/comfyui", data=PROMPT)
        self.verify_saved(result, (768, 432))
        self.assertEqual([req.url.path for req in self.requests][1:],
                         ["/prompt", "/history/test-id", "/history/test-id", "/view"])
        workflow = json.loads(self.requests[1].content)["prompt"]
        self.assertEqual(workflow["4"]["inputs"]["ckpt_name"], MODEL)
        self.assertEqual(workflow["6"]["inputs"]["text"], PROMPT["prompt"])
        self.assertEqual(workflow["5"]["inputs"], {"width": 768, "height": 432, "batch_size": 1})
        self.assertEqual(self.requests[-1].url.params["filename"], "NovaCut_00001_.png")

    async def test_unsafe_or_unlisted_models_and_service_paths_never_forwarded(self):
        for bad in ({"ratio": "x"}, {"checkpoint": "../system.safetensors"},
                    {"checkpoint": "not-listed.safetensors"}, {"prompt": "   "}):
            res = await self.client.post(API + "/comfyui", data={**PROMPT, **bad})
            self.assertEqual(res.status_code, 422)
        self.assertFalse(any(req.method == "POST" for req in self.requests))
        for reply in (
            httpx.Response(200, json={"prompt_id": "http://unrelated.test/x"}),
            httpx.Response(307, headers={"location": "https://unrelated.test/image"}),
            httpx.Response(500, text="private detail"),
        ):
            self.queue = [reply]
            res = await self.client.post(API + "/comfyui", data=PROMPT)
            self.assertEqual(res.status_code, 502)
            self.assertNotIn("private detail", res.text)
        self.assertFalse(any(req.url.path.startswith("/history") for req in self.requests))

    async def test_inpaint_normalizes_transparent_brush_and_removes_private_metadata(self):
        self.queue = [httpx.Response(200, content=png())]
        result = await self.client.post(API + "/iopaint", files={
            "image": ("../../sample.png", png()), "mask": ("mask.png", png(mask=True))
        })
        self.verify_saved(result, (32, 16))
        req = self.requests[-1]
        self.assertEqual(req.url.path, "/api/v1/inpaint")
        body = json.loads(req.content)
        self.assertNotIn(b"private-metadata", base64.b64decode(body["image"]))
        with Image.open(io.BytesIO(base64.b64decode(body["mask"]))) as mask:
            self.assertEqual(mask.getpixel((1, 1)), 255)
            self.assertEqual(mask.getpixel((0, 0)), 0)

    async def test_bad_masks_images_and_scales_do_not_send_data(self):
        for content in (png(), png((12, 12), mask=True), b"invalid"):
            res = await self.client.post(API + "/iopaint", files={"image": png(), "mask": content})
            self.assertEqual(res.status_code, 422)
        res = await self.client.post(API + "/upscayl", data={"scale": 3}, files={"image": png()})
        self.assertEqual(res.status_code, 422)
        with patch.object(images, "INPUT_BYTES", 32):
            res = await self.client.post(API + "/upscayl", files={"image": png()})
            self.assertEqual(res.status_code, 413)
        self.assertFalse(self.requests)

    async def test_upscayl_command_fixed_paths_and_cleanup(self):
        folders = []

        async def fake_process(*args, cwd, **kwargs):
            folders.append(Path(cwd))
            self.assertEqual(args[0], sys.executable)
            self.assertEqual(args[5:], ("-s", "2", "-m", str(self.models), "-n", "upscayl-standard-4x", "-f", "png"))
            self.assertEqual(Path(args[2]), Path(cwd) / "input.png")
            self.assertNotIn(b"private-metadata", Path(args[2]).read_bytes())
            Path(args[4]).write_bytes(png((64, 32)))
            return SimpleNamespace(returncode=0, wait=AsyncMock(return_value=0))

        with patch.object(asyncio, "create_subprocess_exec", fake_process):
            res = await self.client.post(API + "/upscayl", files={"image": ("-n;;.jpeg", png())})
        self.verify_saved(res, (64, 32))
        self.assertFalse(folders[0].exists())

    async def test_refuse_malformed_processing_results_and_concurrent_jobs(self):
        for content in (png((64, 98)), b"fake picture"):
            self.queue = [httpx.Response(200, content=content)]
            res = await self.client.post(API + "/iopaint", files={"image": png(), "mask": png(mask=True)})
            self.assertEqual(res.status_code, 502)
        async with images._rendering:
            res = await self.client.post(API + "/comfyui", data=PROMPT)
            self.assertEqual(res.status_code, 409)
        self.assertEqual(storage_manager.list_vault_files(), [])

    async def test_upscayl_cancellation_reaps_process_and_cleans_workdir(self):
        started = asyncio.Event()
        folders = []
        proc = SimpleNamespace(returncode=None)

        async def wait():
            started.set()
            if proc.returncode is None:
                await asyncio.Event().wait()

        def kill():
            proc.returncode = -9

        async def spawn(*_args, cwd, **_kwargs):
            folders.append(Path(cwd))
            return proc

        proc.wait = wait
        proc.kill = kill
        with patch.object(asyncio, "create_subprocess_exec", spawn):
            task = asyncio.create_task(images._upscale(Image.new("RGB", (16, 16)), 2))
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(proc.returncode, -9)
        self.assertFalse(folders[0].exists())
