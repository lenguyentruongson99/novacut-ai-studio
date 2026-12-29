"""Offline Google Cloud REST, billing boundaries and file publication tests."""
import asyncio
import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from PIL import Image

from app.ai_creator import veo_gateway as veo
from app.ai_creator.muse_gateway import MuseError

PROJECT = "novacut-demo"
TOKEN = "ya29.mock-not-a-real-token"
PREFIX = f"projects/{PROJECT}/locations/us-central1/publishers/google/models/"
RESOURCE = PREFIX + veo.VEO_MODELS[0]
OPERATION = RESOURCE + "/operations/bdf567bd-6365-4766-b234-9425f8f71505"
SUBMIT = dict(model=veo.VEO_MODELS[0], prompt="A cat walks into a cafe.", duration=6, ratio="9:16",
              idempotency_key="batch-01")
VIDEO = b"".join((12).to_bytes(4, "big") + kind + b"isom" for kind in (b"ftyp", b"moov", b"mdat"))


def inline(data=VIDEO):
    return {"mimeType": "video/mp4", "bytesBase64Encoded": base64.b64encode(data).decode()}


def client(handler, token=TOKEN):
    return veo.VeoGateway(PROJECT, token, transport=httpx.MockTransport(handler))


class VeoGatewayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    async def test_local_validation_and_unsupported_inputs_never_start_render(self):
        self.assertEqual(veo.normalize_project("  " + PROJECT), PROJECT)
        for invalid in (None, "short", "UPPER-case", "my-cloud-", "ab/../cloud", "x" * 31, "a?token=secret"):
            with self.subTest(project=invalid), self.assertRaises(MuseError):
                veo.normalize_project(invalid)
        for token in ("AIza-fake", "Bearer " + TOKEN, TOKEN + "\nExtra: header", " ", None, 123):
            with self.subTest(token=token), self.assertRaises(MuseError) as caught:
                veo.VeoGateway(PROJECT, token)
            self.assertNotIn(TOKEN, str(caught.exception))
        async with client(lambda _: self.fail("unexpected request")) as gateway:
            self.assertEqual(gateway.base_url, "veo:" + PROJECT)
            self.assertTrue(veo.is_veo(gateway.base_url))
            self.assertFalse(veo.is_veo("https://example.com/veo:"))
            self.assertEqual(await gateway.check(), ["veo-3.1-fast-generate-001", "veo-3.1-generate-001"])
            for update in ({"duration": 5}, {"duration": 6.0}, {"ratio": "1:1"}, {"prompt": " "},
                           {"model": "veo-3.1-generate-preview"}, {"model": "../admin"}):
                with self.subTest(update=update), self.assertRaises(MuseError):
                    await gateway.submit(**{**SUBMIT, **update})
            for operation in (None, "invalid", OPERATION + "?token", OPERATION.replace(PROJECT, "other-project"),
                              OPERATION.replace("us-central1", "global"), OPERATION + "/../secret"):
                with self.subTest(operation=operation), self.assertRaises(MuseError):
                    await gateway.poll(operation)

    async def test_submit_poll_and_publish_inline_without_extra_request(self):
        calls = []

        def handler(request):
            calls.append(request)
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["Authorization"], "Bearer " + TOKEN)
            self.assertEqual(request.headers["Accept-Encoding"], "identity")
            self.assertNotIn(TOKEN.encode(), request.content)
            method = "predictLongRunning" if len(calls) == 1 else "fetchPredictOperation"
            self.assertEqual(str(request.url), f"https://us-central1-aiplatform.googleapis.com/v1/{RESOURCE}:{method}")
            if len(calls) == 1:
                self.assertEqual(json.loads(request.content), {
                    "instances": [{"prompt": SUBMIT["prompt"]}],
                    "parameters": {"aspectRatio": "9:16", "durationSeconds": 6, "generateAudio": False,
                                   "resolution": "720p", "sampleCount": 1},
                })
                return httpx.Response(200, json={"name": OPERATION})
            self.assertEqual(json.loads(request.content), {"operationName": OPERATION})
            if len(calls) == 2:
                return httpx.Response(200, json={"name": OPERATION})
            return httpx.Response(200, json={"name": OPERATION, "done": True,
                                            "response": {"raiMediaFilteredCount": 0, "videos": [inline()]}})

        async with client(handler) as gateway:
            task = await gateway.submit(**SUBMIT)
            self.assertEqual(task, {"id": OPERATION, "status": "running"})
            self.assertEqual(await gateway.poll(task["id"]), task)
            task = await gateway.poll(task["id"])
            self.assertEqual(task["status"], "succeeded")
            self.assertIsNone(gateway.media_path(task))
            dest = self.root / "Thư mục" / "cảnh 1.mp4"
            await gateway.download(task, dest)
            self.assertEqual(dest.read_bytes(), VIDEO)
            self.assertEqual(list(dest.parent.iterdir()), [dest])
            self.assertEqual(len(calls), 3)

    async def test_initial_image_uses_detected_content_and_is_validated_before_post(self):
        source = self.root / "photo"
        calls = []

        def handler(request):
            calls.append(json.loads(request.content)["instances"][0])
            return httpx.Response(200, json={"name": OPERATION})

        async with client(handler) as gateway:
            for fmt in ("JPEG", "PNG"):
                Image.new("RGB", (128, 96), "blue").save(source, fmt)
                await gateway.submit(**SUBMIT, init_image_path=source)
                self.assertEqual(calls[-1]["image"], {
                    "mimeType": "image/" + fmt.lower(),
                    "bytesBase64Encoded": base64.b64encode(source.read_bytes()).decode(),
                })
                with patch.object(veo, "_MAX_IMAGE_BYTES", source.stat().st_size - 1):
                    with self.assertRaises(MuseError):
                        await gateway.submit(**SUBMIT, init_image_path=source)
                source.write_bytes(source.read_bytes()[:30])
                with self.assertRaises(MuseError):
                    await gateway.submit(**SUBMIT, init_image_path=source)
            Image.new("RGB", (128, 96)).save(source, "GIF")
            for path in (self.root, self.root / "missing.jpg", source):
                with self.assertRaises(MuseError):
                    await gateway.submit(**SUBMIT, init_image_path=path)
        self.assertEqual(len(calls), 2)

    async def test_never_retry_uncertain_billed_call_or_follow_redirect(self):
        for issue in (httpx.ReadTimeout(TOKEN), httpx.WriteError(TOKEN), httpx.Response(502, text=TOKEN),
                      httpx.Response(408), httpx.Response(302, headers={"Location": "https://foreign.test"}),
                      httpx.Response(200, text=TOKEN), httpx.Response(200, json=[]),
                      httpx.Response(200, json={"name": OPERATION.replace(PROJECT, "foreign")}),
                      httpx.Response(200, json={"name": OPERATION.replace(*veo.VEO_MODELS)}),
                      httpx.Response(200, headers={"Content-Length": "100000000"})):
            calls = []

            def handler(request):
                calls.append(request)
                if isinstance(issue, Exception):
                    raise issue
                return issue

            async with client(handler) as gateway:
                with self.subTest(issue=issue), self.assertRaises(veo.AmbiguousSubmission) as caught:
                    await gateway.submit(**SUBMIT)
                self.assertFalse(caught.exception.retryable)
                self.assertNotIn(TOKEN, str(caught.exception))
                self.assertEqual(len(calls), 1)

    async def test_no_submit_on_connection_failure_and_bounded_stream_without_length(self):
        def offline(request):
            raise httpx.ConnectTimeout(TOKEN)

        async with client(offline) as gateway:
            with self.assertRaises(MuseError) as caught:
                await gateway.submit(**SUBMIT)
            self.assertNotIsInstance(caught.exception, veo.AmbiguousSubmission)
            self.assertNotIn(TOKEN, str(caught.exception))

        class Oversized(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b" " * (128 * 1024)
                raise AssertionError("response must stop before reading the rest")

        async with client(lambda _: httpx.Response(200, stream=Oversized())) as gateway:
            with self.assertRaises(veo.AmbiguousSubmission):
                await gateway.submit(**SUBMIT)
            with patch.object(veo, "MAX_VIDEO_BYTES", 1024), self.assertRaises(MuseError) as caught:
                await gateway.poll(OPERATION)
            self.assertTrue(caught.exception.retryable)

    async def test_known_rejections_and_polling_errors_do_not_expose_google_details(self):
        for status in (400, 401, 403, 404, 429):
            async with client(lambda _: httpx.Response(status, text=TOKEN, headers={"Retry-After": "7"})) as gateway:
                with self.assertRaises(MuseError) as caught:
                    await gateway.submit(**SUBMIT)
                self.assertNotIsInstance(caught.exception, veo.AmbiguousSubmission)
                self.assertFalse(caught.exception.retryable)
                self.assertEqual(caught.exception.status, status)
                self.assertNotIn(TOKEN, str(caught.exception))
                with self.assertRaises(MuseError) as caught:
                    await gateway.poll(OPERATION)
                self.assertEqual(caught.exception.retryable, status == 429)
                self.assertEqual(caught.exception.retry_after, 7)
        for payload in ({"error": {"message": TOKEN}},
                        {"response": {"raiMediaFilteredCount": 1, "raiMediaFilteredReasons": [TOKEN]}}):
            async with client(lambda _: httpx.Response(200, json={"name": OPERATION, "done": True, **payload})) as gateway:
                result = await gateway.poll(OPERATION)
                self.assertEqual(result["status"], "failed")
                self.assertNotIn(TOKEN, str(result))
        for payload in ({"name": OPERATION + "x"}, {"name": OPERATION, "done": "false"},
                        {"name": OPERATION, "done": True, "response": {"videos": []}}):
            async with client(lambda _: httpx.Response(200, json=payload)) as gateway:
                with self.assertRaises(MuseError):
                    await gateway.poll(OPERATION)

    async def test_invalid_video_cancellation_and_disk_error_preserve_target(self):
        dest = self.root / "existing.mp4"
        dest.write_bytes(b"previous")
        async with client(lambda _: self.fail("no arbitrary downloads")) as gateway:
            for payload in ({"url": "https://example.com"}, {"gcsUri": "gs://other/clip.mp4"}, inline(VIDEO[:-1]),
                            inline(b"not a movie"), {**inline(), "mimeType": "text/html"},
                            {**inline(), "bytesBase64Encoded": "!"}):
                with self.assertRaises(MuseError):
                    await gateway.download(payload, dest)
            with patch.object(veo, "MAX_VIDEO_BYTES", len(VIDEO) - 1):
                with self.assertRaises(MuseError):
                    await gateway.download(inline(), dest)
            with patch.object(asyncio, "sleep", side_effect=asyncio.CancelledError()):
                with self.assertRaises(asyncio.CancelledError):
                    await gateway.download(inline(), dest)
            with patch.object(Path, "replace", side_effect=OSError(TOKEN)):
                with self.assertRaises(MuseError) as caught:
                    await gateway.download(inline(), dest)
                self.assertEqual(caught.exception.status, 507)
                self.assertNotIn(TOKEN, str(caught.exception))
            self.assertEqual(dest.read_bytes(), b"previous")
            self.assertEqual(list(self.root.iterdir()), [dest])

    async def test_gcloud_resolves_explicit_absolute_command_only_and_hides_failures(self):
        exe = self.root / ("gcloud.cmd" if veo.sys.platform == "win32" else "gcloud")
        exe.touch(mode=0o700)
        with (patch.object(veo.os, "get_exec_path", return_value=["", ".", str(self.root)]),
              patch.object(subprocess, "run", return_value=SimpleNamespace(stdout=TOKEN.encode() + b"\n")) as run):
            self.assertEqual(veo._gcloud_token(), TOKEN)
            self.assertEqual(run.call_args.args[0], [str(exe), "auth", "print-access-token", "--quiet"])
            self.assertFalse(run.call_args.kwargs["shell"])
            run.side_effect = subprocess.CalledProcessError(1, TOKEN)
            with self.assertRaises(MuseError) as caught:
                veo._gcloud_token()
            self.assertNotIn(TOKEN, str(caught.exception))

    async def test_cli_refreshes_after_expiry_and_never_overrides_an_explicit_token(self):
        calls = []

        def handler(request):
            calls.append(request.headers["Authorization"])
            if len(calls) == 1:
                return httpx.Response(401)
            return httpx.Response(200, json={"name": OPERATION})

        with patch.object(veo, "_gcloud_token", side_effect=["old", "renewed", "refreshed"]) as cli:
            async with client(handler, token="") as gateway:
                await asyncio.gather(gateway.check(), gateway.check())
                self.assertEqual(cli.call_count, 1)
                await gateway.poll(OPERATION)
                gateway._renew_at = 0
                await gateway.poll(OPERATION)
            async with client(handler) as gateway:
                await gateway.check()
                await gateway.poll(OPERATION)
            self.assertEqual(cli.call_count, 3)
        self.assertEqual(calls, ["Bearer old", "Bearer renewed", "Bearer refreshed", "Bearer " + TOKEN])
