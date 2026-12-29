"""Offline contract tests for the Muse task API. No credentials or render calls."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from app.ai_creator.muse_gateway import MuseError, MuseGateway, normalize_base_url


BASE = "http://127.0.0.1:1412"
VIDEO = "/api/media/media-abc.mp4"
SECRET = "test-key"
# ISO BMFF structure only. The adapter checks the container, not the codec.
MP4 = b"".join((12).to_bytes(4, "big") + kind + b"isom" for kind in (b"ftyp", b"moov", b"mdat"))


def gateway(handler, key=SECRET):
    return MuseGateway(BASE, key, transport=httpx.MockTransport(handler))


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_url(self):
        for base in (BASE, "http://[::1]:1412", "http://localhost", "https://example.org"):
            for ending in ("", "/", "/v1", "/v1/"):
                self.assertEqual(normalize_base_url(base + ending), base + "/v1")
        for url in (
            "http://example.org", "http://localhost.example.org", "ftp://localhost",
            "https://secret@example.org", BASE + "/admin", BASE + "?secret", BASE + "#secret",
            BASE + ":bad", "http://", "", "https://bad host", "http://localhost:65536",
            BASE + "?", BASE + "/v1#", "https://@example.org", "https://bad\\host",
            "https://user:test-key@example.org", "https://host/test-key/../v1", None,
        ):
            with self.subTest(url=url), self.assertRaises(MuseError) as exc:
                normalize_base_url(url)
            self.assertNotIn(SECRET, str(exc.exception))
        with self.assertRaises(MuseError):
            MuseGateway(BASE, "bad\r\nheader")

    async def test_submit_poll_download(self):
        payload = {
            "model": "combo", "prompt": "Bình minh", "ratio": "9:16",
            "duration": 12, "idempotency_key": "batch-01-0001",
        }

        def handle(request):
            self.assertEqual(request.headers["Authorization"], f"Bearer {SECRET}")
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [
                    {"id": "muse-chat", "kind": "chat"}, {"id": "muse-video", "kind": "video"},
                    {"id": "combo", "kind": "video"}, {"id": "muse-image", "kind": "image"},
                ]})
            if request.url.path == "/v1/tasks":
                self.assertEqual(request.method, "POST")
                self.assertEqual(json.loads(request.content), payload)
                return httpx.Response(202, json={"id": "task_123", "status": "running"})
            if request.url.path == "/v1/tasks/task_123":
                return httpx.Response(200, json={
                    "id": "task_123", "status": "succeeded", "url": BASE + VIDEO, "partial": True,
                })
            self.assertEqual(request.url.path, VIDEO)
            return httpx.Response(200, content=MP4)

        async with gateway(handle) as client:
            self.assertEqual(await client.check(), ["muse-video", "combo"])
            task = await client.submit(**payload)
            result = await client.poll(task["id"])
            self.assertTrue(result["partial"])
            with tempfile.TemporaryDirectory() as root:
                path = Path(root) / "subdir" / "0001.mp4"
                await client.download(result, path)
                self.assertEqual(path.read_bytes(), MP4)
                await client.download({"media": [{"kind": "video", "url": VIDEO}]}, path)
                self.assertEqual(list(path.parent.iterdir()), [path])

    async def test_local_without_key(self):
        def handle(request):
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, json={"data": []})

        async with gateway(handle, key="") as client:
            self.assertEqual(await client.check(), [])

    async def test_checkpoint_media_path(self):
        async with gateway(lambda request: self.fail("Unexpected request")) as client:
            self.assertEqual(client.media_path({"url": BASE + VIDEO}), VIDEO)
            self.assertEqual(client.media_path({"url": VIDEO}), VIDEO)
            self.assertIsNone(client.media_path({"url": VIDEO + "?sig=" + SECRET}))
            self.assertIsNone(client.media_path({"url": VIDEO + "?"}))
            with self.assertRaises(MuseError) as exc:
                client.media_path({"url": "https://example.org" + VIDEO + "?sig=" + SECRET})
            self.assertNotIn(SECRET, str(exc.exception))

    async def test_stop_reading_oversized_json(self):
        class LargeBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                for _ in range(33):
                    yield b" " * (64 * 1024)
                raise AssertionError("Read beyond limit")

        async with gateway(lambda request: httpx.Response(200, stream=LargeBody())) as client:
            with self.assertRaisesRegex(MuseError, "2 MiB"):
                await client.check()

    async def test_http_errors_do_not_echo_secrets_or_retry(self):
        for status in (400, 401, 403, 404, 408, 429, 502):
            calls = []

            def handle(request):
                calls.append(request)
                return httpx.Response(status, text=SECRET, headers={"Retry-After": "7"})

            async with gateway(handle) as client:
                with self.subTest(status=status), self.assertRaises(MuseError) as exc:
                    await client.check()
                self.assertEqual(len(calls), 1)
                self.assertEqual(exc.exception.retryable, status in (408, 429, 502))
                self.assertEqual(exc.exception.retry_after, 7)
                self.assertEqual(exc.exception.status, status)
                self.assertNotIn(SECRET, str(exc.exception))

    async def test_invalid_task_or_response(self):
        for response in (
            httpx.Response(200, text=SECRET), httpx.Response(200, json=[]),
            httpx.Response(200, json={"id": "other", "status": "running"}),
            httpx.Response(200, json={"id": "task_1", "status": SECRET}),
            httpx.Response(200, json={"id": "../admin", "status": "running"}),
        ):
            async with gateway(lambda request: response) as client:
                with self.assertRaises(MuseError) as exc:
                    await client.poll("task_1")
                self.assertNotIn(SECRET, str(exc.exception))

    async def test_block_foreign_origin_unexpected_paths_and_redirects(self):
        calls = []

        def handle(request):
            calls.append(request.url)
            return httpx.Response(302, headers={"Location": "https://example.org" + VIDEO})

        async with gateway(handle) as client:
            with tempfile.TemporaryDirectory() as root:
                path = Path(root) / "x.mp4"
                for url in (
                    "https://example.org" + VIDEO, "https://127.0.0.1:1412" + VIDEO,
                    "http://127.0.0.1:1413" + VIDEO, "//example.org" + VIDEO,
                    BASE + "/v1/tasks", "/api/media/../admin", "/api/media/%2e%2e%2fadmin",
                    "http://secret@127.0.0.1:1412" + VIDEO, None,
                ):
                    with self.subTest(url=url), self.assertRaises(MuseError):
                        await client.download({"url": url}, path)
                with self.assertRaises(MuseError):
                    await client.poll("../admin")
                self.assertFalse(calls)
                with self.assertRaises(MuseError):
                    await client.download({"url": VIDEO}, path)
                self.assertEqual(calls, [httpx.URL(BASE + VIDEO)])
                self.assertFalse(path.exists())

    async def test_bad_download_never_replaces_existing_video(self):
        class BrokenStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield MP4
                raise httpx.ReadTimeout(SECRET)

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "x.mp4"
            path.write_bytes(b"existing")
            for response in (
                httpx.Response(200, content=b"<html>oops</html>"),
                httpx.Response(200, content=MP4[:-1]),
                httpx.Response(200, content=MP4, headers={"Content-Length": "99"}),
                httpx.Response(200, content=MP4, headers={"Content-Length": "9999999999"}),
                httpx.Response(200, stream=BrokenStream()),
            ):
                async with gateway(lambda request: response) as client:
                    with self.assertRaises(MuseError) as exc:
                        await client.download({"url": VIDEO}, path)
                    self.assertNotIn(SECRET, str(exc.exception))
                    self.assertEqual(path.read_bytes(), b"existing")
                    self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertTrue(exc.exception.retryable)

    async def test_cleanup_after_cancel_or_disk_error(self):
        class Interrupted(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield MP4
                raise asyncio.CancelledError()

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "x.mp4"
            async with gateway(lambda request: httpx.Response(200, stream=Interrupted())) as client:
                with self.assertRaises(asyncio.CancelledError):
                    await client.download({"url": VIDEO}, path)
            async with gateway(lambda request: httpx.Response(200, content=MP4)) as client:
                with patch.object(Path, "replace", side_effect=OSError(SECRET)):
                    with self.assertRaises(MuseError) as exc:
                        await client.download({"url": VIDEO}, path)
                self.assertEqual(exc.exception.status, 507)
                self.assertNotIn(SECRET, str(exc.exception))
            self.assertEqual(list(path.parent.iterdir()), [])
