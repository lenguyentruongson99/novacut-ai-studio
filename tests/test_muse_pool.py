"""Offline batch, replay and recovery tests. All media stays in a temporary directory."""
import asyncio
import json
import tempfile
import unittest
from collections import Counter
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.ai_creator.muse_gateway import MuseGateway
from app.ai_creator.muse_pool import BatchOptions, MuseQueue, QueueError

URL = "http://127.0.0.1:1412/v1"
MP4 = b"".join((12).to_bytes(4, "big") + kind + b"isom" for kind in (b"ftyp", b"moov", b"mdat"))


class MusePoolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.space = SimpleNamespace(free=20 * 1024**3)
        disk = patch("shutil.disk_usage", return_value=self.space)
        disk.start()
        self.addCleanup(disk.stop)
        self.db_path = self.root / "test.sqlite3"
        self.queue = MuseQueue(self.db_path, poll_seconds=0)
        self.calls = Counter()
        self.payloads = []
        self.active = set()
        self.peak = 0
        self.factory = partial(MuseGateway, URL, transport=httpx.MockTransport(self.respond))
        self.override = None

    async def asyncTearDown(self):
        await self.queue.close()

    async def respond(self, request):
        path = request.url.path
        self.calls[path] += 1
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "pool", "kind": "video"}]})
        if path == "/v1/tasks":
            self.payloads.append(json.loads(request.content))
        if self.override:
            response = await self.override(path)
            if response:
                return response
        if path == "/v1/tasks":
            number = len(self.payloads)
            self.active.add(number)
            self.peak = max(self.peak, len(self.active))
            return httpx.Response(202, json={"id": f"task_{number}", "status": "running"})
        if path.startswith("/v1/tasks/task_"):
            number = int(path.rsplit("_", 1)[1])
            self.active.discard(number)
            return httpx.Response(200, json={
                "id": f"task_{number}", "status": "succeeded", "account_id": f"mock-{number % 100}",
                "url": f"/api/media/{number}.mp4", "partial": number == 2,
            })
        if path.startswith("/api/media/"):
            return httpx.Response(200, content=MP4)
        self.fail(f"Unexpected endpoint {path}")

    async def create(self, **settings):
        options = BatchOptions(model="pool", **settings)
        info = await self.queue.start(self.factory, options=options, folder=self.root)
        return info["id"]

    async def finish(self, bid):
        await asyncio.wait_for(self.queue.runner, timeout=60)
        return self.queue.detail(bid)

    async def test_preflight_and_atomic_start(self):
        self.assertFalse(self.queue.busy)
        self.assertEqual(await self.queue.preflight(self.factory, "pool", self.root, URL.removesuffix("/v1")), URL)
        with self.assertRaises(QueueError):
            await self.queue.preflight(self.factory, "pool", self.root, "http://localhost:1412")
        self.assertEqual(self.calls["/v1/models"], 1)
        with self.assertRaises(QueueError):
            await self.queue.preflight(self.factory, "missing", self.root)
        self.assertEqual(self.queue.summaries(), [])
        self.assertFalse(self.queue.busy)

        self.queue.db.execute("CREATE TABLE owners (bid TEXT)")
        options = BatchOptions(model="pool", prompts=["one", "two"])

        def link(bid):
            self.assertTrue(self.queue.busy)
            self.assertTrue(self.queue.db.in_transaction)
            self.assertEqual(self.queue.detail(bid)["total"], 2)
            self.queue.db.execute("INSERT INTO owners VALUES (?)", (bid,))

        def fail_link(bid):
            link(bid)
            raise QueueError("Cannot save film")

        with self.assertRaisesRegex(QueueError, "Cannot save film"):
            await self.queue.start(self.factory, options=options, folder=self.root, on_create=fail_link)
        for table in ("owners", "batches", "items"):
            self.assertFalse(self.queue.db.execute(f"SELECT 1 FROM {table}").fetchone())
        self.assertFalse(self.queue.busy)
        self.assertIsNone(self.queue.runner)
        self.assertEqual(self.payloads, [])
        batch = await self.queue.start(self.factory, options=options, folder=self.root, on_create=link)
        self.assertFalse(self.queue.db.in_transaction)
        self.assertTrue(self.queue.busy)
        self.assertEqual(self.queue.db.execute("SELECT bid FROM owners").fetchone()[0], batch["id"])
        await self.finish(batch["id"])
        self.assertFalse(self.queue.busy)

    async def test_partial_retry_preserves_previous_clip_until_new_download_succeeds(self):
        bid = await self.create(prompts=["one", "two"], concurrency=1)
        batch = await self.finish(bid)
        self.assertEqual((batch["succeeded"], batch["partial"]), (1, 1))
        path = self.queue.media(bid, 2)
        with self.assertRaises(QueueError):
            await self.queue.start(self.factory, batch_id=bid, retry=True)

        async def truncated(url):
            if url == "/api/media/3.mp4":
                return httpx.Response(200, content=b"truncated")

        self.override = truncated
        await self.queue.start(self.factory, batch_id=bid, retry=True, include_partial=True)
        row = self.queue.db.execute("SELECT * FROM items WHERE batch_id=? AND idx=2", (bid,)).fetchone()
        self.assertEqual((row["attempt"], row["partial"], row["status"]), (2, 0, "queued"))
        self.assertIsNone(row["task_id"])
        self.assertIsNone(row["media_path"])
        self.assertIsNone(row["account"])
        batch = await self.finish(bid)
        self.assertEqual((batch["succeeded"], batch["failed"]), (1, 1))
        self.assertEqual(path.read_bytes(), MP4)
        with self.assertRaises(QueueError):
            self.queue.media(bid, 2)

        fresh = MP4.replace(b"isom", b"mp42")

        async def recovered(url):
            if url == "/api/media/3.mp4":
                return httpx.Response(200, content=fresh)

        await self.queue.close()
        self.queue = MuseQueue(self.db_path, poll_seconds=0)
        self.override = recovered
        await self.queue.start(self.factory, batch_id=bid, retry=True, include_partial=True)
        batch = await self.finish(bid)
        self.assertEqual(batch["succeeded"], 2)
        self.assertEqual(self.queue.media(bid, 2).read_bytes(), fresh)
        self.assertEqual(self.calls["/api/media/3.mp4"], 2)
        self.assertEqual([p["prompt"] for p in self.payloads], ["one", "two", "two"])
        self.assertNotEqual(self.payloads[1]["idempotency_key"], self.payloads[2]["idempotency_key"])

    async def test_100_accounts_1000_videos(self):
        # Run the same HTTP adapter as production, with no network or clock delay.
        asyncio.get_running_loop().set_debug(False)
        prompts = [f"Cảnh quay {i}" for i in range(100)]
        bid = await self.create(prompts=prompts, copies=10, concurrency=100, duration=30, ratio="16:9")
        batch = await self.finish(bid)
        self.assertEqual((batch["status"], batch["succeeded"], batch["partial"]), ("completed", 999, 1))
        self.assertEqual(batch["accounts_used"], 100)
        self.assertEqual(batch["items"][1]["status"], "partial")
        self.assertEqual(self.peak, 100)
        self.assertEqual(len(self.payloads), 1000)
        self.assertEqual(len({p["idempotency_key"] for p in self.payloads}), 1000)
        self.assertEqual(Counter(p["prompt"] for p in self.payloads), {p: 10 for p in prompts})
        for payload in self.payloads:
            self.assertEqual((payload["model"], payload["duration"], payload["ratio"]), ("pool", 30, "16:9"))
            self.assertNotIn("account", payload)
            self.assertNotIn("thread", payload)
        outputs = list(self.root.glob("Muse_*.mp4"))
        self.assertEqual(len(outputs), 1000)
        self.assertTrue(all(p.read_bytes() == MP4 for p in outputs))

    async def test_restart_recovers_task_id_before_new_submissions(self):
        polled = asyncio.Event()

        async def hold(path):
            if path == "/v1/tasks/task_1":
                polled.set()
                await asyncio.Event().wait()

        self.override = hold
        bid = await self.create(prompts=["one", "two"], concurrency=1)
        await asyncio.wait_for(polled.wait(), timeout=5)
        await self.queue.close()
        self.queue = MuseQueue(self.db_path, poll_seconds=0)
        self.assertEqual(self.queue.detail(bid)["status"], "paused")
        self.assertEqual(len(self.payloads), 1)
        self.override = None
        await self.queue.start(self.factory, batch_id=bid)
        batch = await self.finish(bid)
        self.assertEqual([p["prompt"] for p in self.payloads], ["one", "two"])
        self.assertEqual(self.calls["/v1/tasks/task_1"], 2)
        self.assertEqual(batch["succeeded"] + batch["partial"], 2)

    async def test_retry_reuses_cached_media_but_rerenders_terminal_failure(self):
        async def failures(path):
            if path == "/v1/tasks/task_1":
                return httpx.Response(200, json={"status": "failed", "id": "task_1", "error": "secret"})
            if path == "/api/media/2.mp4":
                return httpx.Response(200, content=b"truncated")

        self.override = failures
        bid = await self.create(prompts=["bad render", "bad download", "ok"], concurrency=1)
        batch = await self.finish(bid)
        self.assertEqual(batch["failed"], 2)
        self.assertNotIn("secret", str(batch))
        self.override = None
        await self.queue.start(self.factory, batch_id=bid, retry=True)
        batch = await self.finish(bid)
        self.assertEqual((batch["succeeded"], batch["partial"], batch["failed"]), (2, 1, 0))
        self.assertEqual(self.calls["/v1/tasks/task_2"], 1)
        self.assertEqual(self.calls["/api/media/2.mp4"], 2)
        self.assertEqual([r["prompt"] for r in self.payloads], ["bad render", "bad download", "ok", "bad render"])
        self.assertNotEqual(self.payloads[0]["idempotency_key"], self.payloads[3]["idempotency_key"])

    async def test_rate_limit_blocks_new_batches_and_reuses_same_key(self):
        async def limited(path):
            if path == "/v1/tasks":
                return httpx.Response(429, headers={"Retry-After": "600"})

        self.override = limited
        bid = await self.create(prompts=["one", "two"], concurrency=1)
        batch = await self.finish(bid)
        self.assertEqual((batch["status"], batch["queued"]), ("paused", 2))
        with self.assertRaises(QueueError) as err:
            await self.create(prompts=["another"])
        self.assertEqual(err.exception.status, 429)
        self.assertEqual(self.calls["/v1/models"], 1)
        self.override = None
        with patch("time.time", return_value=batch["retry_at"] + 1):
            await self.queue.start(self.factory, batch_id=bid)
            batch = await self.finish(bid)
        self.assertEqual(batch["status"], "completed")
        self.assertEqual(self.payloads[0], self.payloads[1])

    async def test_pause_during_post_retry_prevents_another_submission(self):
        submitted = asyncio.Event()

        async def transient(path):
            if path == "/v1/tasks":
                submitted.set()
                return httpx.Response(503)

        self.override = transient
        bid = await self.create(prompts=["one"], concurrency=1)
        await asyncio.wait_for(submitted.wait(), timeout=5)
        self.queue.pause(bid)
        batch = await self.finish(bid)
        self.assertEqual((batch["status"], batch["queued"], len(self.payloads)), ("paused", 1, 1))

    async def test_repeated_failures_pause_before_consuming_remaining_queue(self):
        async def failed(path):
            if path == "/v1/tasks":
                return httpx.Response(400)

        self.override = failed
        bid = await self.create(prompts=["invalid"], copies=1000, concurrency=1)
        batch = await self.finish(bid)
        self.assertEqual((batch["status"], batch["failed"], batch["queued"]), ("paused", 5, 995))
