"""Isolated publishing scheduler tests with a frozen clock and no external services."""

import asyncio
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import auto_publisher as publisher
from app import dramahub_studio as drama


class PublishingTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.videos = [root / f"episode-{i}.mp4" for i in (1, 2)]
        for file in self.videos:
            file.write_bytes(b"dummy")
        self.current = datetime(2027, 1, 3, 19, 30, tzinfo=timezone(timedelta(hours=7)))
        self.clock = SimpleNamespace(time=lambda: self.current.timestamp())
        self.tasks = Mock()
        self.submit = Mock(return_value=SimpleNamespace(status="completed", results={"webhook": "ok"}))
        blocked = Mock(side_effect=AssertionError("External I/O is forbidden in scheduler tests"))
        http = SimpleNamespace(AsyncClient=blocked, Client=blocked, post=blocked, get=blocked)
        stack.enter_context(patch.multiple(
            publisher, PUB_HISTORY_FILE=root / "history.json", PUB_CONFIG_FILE=root / "config.json",
            time=self.clock, asyncio=self.tasks, httpx=http,
            upload_to_youtube=blocked, upload_to_facebook=blocked, upload_to_tiktok=blocked, trigger_webhook=blocked,
        ))
        stack.enter_context(patch.multiple(
            drama, DRAMAHUB_BATCHES_JSON=root / "batches.json", DRAMAHUB_AUTOPOST_JSON=root / "daily.json",
            time=self.clock, datetime=SimpleNamespace(now=lambda: self.current), asyncio=self.tasks, httpx=http,
            load_telegram_config=lambda: SimpleNamespace(bot_token="", default_chat_id=""),
            send_text_to_telegram=blocked, send_media_to_telegram=blocked,
            publisher_manager=SimpleNamespace(submit_post=self.submit),
        ))
        self.addCleanup(blocked.assert_not_called)
        stack.enter_context(patch.object(publisher.AutoPublisherManager, "ensure_scheduler"))
        stack.enter_context(patch.object(drama.DramaSeriesPublisher, "ensure_scheduler"))
        self.execute = stack.enter_context(patch.object(publisher.AutoPublisherManager, "_execute_publish", new=Mock()))
        self.posts = publisher.AutoPublisherManager()
        self.series = drama.DramaSeriesPublisher()

    def post(self, schedule=""):
        return self.posts.submit_post(publisher.PublishPostRequest(
            video_path=str(self.videos[0]), title="Test", platforms=["youtube", "tiktok", "youtube"],
            schedule_iso=schedule, youtube_privacy="private", tiktok_privacy="SELF_ONLY",
        ))

    def batch(self, **options):
        return self.series.create_batch(drama.DramaBatchCreateRequest(
            series_title="Episodes", video_paths=[str(p) for p in self.videos], platforms=["webhook"], **options,
        ))

    def test_invalid_and_past_dates_never_trigger_immediate_uploads(self):
        for schedule in ("nonsense", "2027-02-30T08:30", self.current.isoformat(),
                         (self.current - timedelta(minutes=5)).isoformat()):
            with self.subTest(schedule=schedule), self.assertRaises(ValueError):
                self.post(schedule)
        self.assertFalse(self.posts.jobs)
        self.tasks.create_task.assert_not_called()
        self.execute.assert_not_called()

    def test_due_once_across_restarts_with_offset_and_privacy(self):
        due = self.current + timedelta(hours=1)
        job = self.post(f" {due.astimezone(timezone.utc).isoformat()} ")
        restored = publisher.AutoPublisherManager()
        restored._run_due(due.timestamp() - 1)
        self.execute.assert_not_called()
        for tick in (0, 1, 20):
            restored._run_due(due.timestamp() + tick)
        self.tasks.create_task.assert_called_once()
        self.execute.assert_called_once()
        pub_id, req = self.execute.call_args.args
        self.assertEqual(pub_id, job.pub_id)
        self.assertEqual(req.platforms, ["youtube", "tiktok"])
        self.assertEqual((req.youtube_privacy, req.tiktok_privacy), ("private", "SELF_ONLY"))
        self.assertEqual(restored.jobs[pub_id].status, "uploading")
        restarted = publisher.AutoPublisherManager()
        self.assertEqual(restarted.jobs[pub_id].status, "failed")
        restarted._run_due(due.timestamp() + 30)
        self.execute.assert_called_once()

    def test_clear_preserves_scheduled_and_in_progress_posts_beyond_history_limit(self):
        scheduled = self.post((self.current + timedelta(hours=1)).isoformat())
        running = self.post()
        for i in range(42):
            job = running.model_copy(update={"pub_id": str(i), "status": "completed",
                                             "created_at": self.clock.time() + i + 1})
            self.posts.jobs[job.pub_id] = job
        self.posts._save()
        restored = publisher.AutoPublisherManager()
        self.assertIn(scheduled.pub_id, {job.pub_id for job in restored.list_jobs()})
        self.assertIn(running.pub_id, restored.jobs)
        self.assertEqual(self.posts.clear_jobs(), 42)
        self.assertEqual(set(self.posts.jobs), {scheduled.pub_id, running.pub_id})
        self.assertFalse(self.posts.delete_job(running.pub_id))
        self.assertEqual(self.posts.jobs[running.pub_id].status, "uploading")
        self.assertTrue(self.posts.delete_job(scheduled.pub_id))
        self.assertNotIn(scheduled.pub_id, publisher.AutoPublisherManager().jobs)

    def test_interrupted_series_requires_review(self):
        batch = self.batch()
        batch.items[0].status = "posting"
        self.series._save()
        restored = drama.DramaSeriesPublisher()
        recovered = restored.batches[batch.batch_id]
        self.assertEqual(recovered.status, "paused")
        self.assertEqual([ep.status for ep in recovered.items], ["failed", "waiting"])
        self.assertFalse(asyncio.run(restored._post_one_from_batch(recovered, manual=True)))
        self.submit.assert_not_called()

    def test_paused_and_cancelled_states_block_manual_and_scheduled_posts(self):
        batch = self.batch()
        self.current += timedelta(minutes=1)
        for action in ("pause", "cancel"):
            self.series.control_batch(batch.batch_id, action)
            for manual in (False, True):
                self.assertFalse(asyncio.run(self.series._post_one_from_batch(batch, manual=manual)))
            with self.assertRaises(ValueError):
                self.series.control_batch(batch.batch_id, "post_next_now")
        with self.assertRaises(ValueError):
            self.series.control_batch(batch.batch_id, "resume")
        self.submit.assert_not_called()
        self.tasks.create_task.assert_not_called()

    def test_cancel_during_upload_does_not_resume_next_episode(self):
        batch = self.batch()
        record = self.submit.return_value
        record.status = "uploading"

        async def cancel(_):
            self.series.control_batch(batch.batch_id, "cancel")
            record.status = "completed"

        self.tasks.sleep = cancel
        self.assertTrue(asyncio.run(self.series._post_one_from_batch(batch, manual=True)))
        self.assertEqual(batch.status, "cancelled")
        self.assertEqual([ep.status for ep in batch.items], ["done", "waiting"])
        self.assertFalse(asyncio.run(self.series._post_one_from_batch(batch, manual=True)))
        self.submit.assert_called_once()

    def test_daily_limit_and_minimum_interval_survive_restart(self):
        batch = self.batch(daily_cap=1)
        self.assertFalse(asyncio.run(self.series._post_one_from_batch(batch)))
        self.current += timedelta(minutes=1)
        self.assertTrue(asyncio.run(self.series._post_one_from_batch(batch)))
        self.assertFalse(asyncio.run(self.series._post_one_from_batch(batch)))
        self.current += timedelta(hours=1)
        restored = drama.DramaSeriesPublisher()
        batch = restored.batches[batch.batch_id]
        self.assertFalse(asyncio.run(restored._post_one_from_batch(batch, manual=True)))
        self.submit.assert_called_once()
        self.current += timedelta(hours=23)
        self.assertTrue(asyncio.run(restored._post_one_from_batch(batch)))
        self.assertEqual(batch.status, "completed")
        self.assertEqual(self.submit.call_count, 2)
        self.assertEqual(restored.list_batches()["posts_last_24h"], 1)

    def test_manual_upload_reserves_capacity_across_batches_and_uses_fixed_hashtags(self):
        first = self.batch(daily_cap=1, fixed_hashtags="#tapmoi #phim")
        second = self.batch(daily_cap=1)
        restored = drama.DramaSeriesPublisher()
        record = self.submit.return_value
        record.status = "uploading"
        while_busy = []

        async def finish(_):
            record.status = "completed"
            while_busy.append(await restored._post_one_from_batch(restored.batches[second.batch_id], manual=True))

        self.tasks.sleep = finish
        self.assertTrue(asyncio.run(restored._post_one_from_batch(restored.batches[first.batch_id], manual=True)))
        self.assertEqual(while_busy, [False])
        self.submit.assert_called_once()
        self.assertEqual(self.submit.call_args.args[0].hashtags, "#tapmoi #phim")
        self.assertEqual(restored.batches[second.batch_id].items[0].status, "waiting")

    def test_daily_slots_validate_normalize_and_respect_pause_and_gap(self):
        for times in ([], ["19:00", "24:00"], ["07:60"], ["invalid"]):
            with self.subTest(times=times), self.assertRaises(ValueError):
                self.series.update_daily_config(drama.DailyAutopostConfig(enabled=True, daily_times=times))
        self.series.update_daily_config(drama.DailyAutopostConfig(
            enabled=True, daily_times=["19:00", "7:00", "07:00"], platforms=["webhook"],
        ))
        self.assertEqual(self.series.daily_cfg.daily_times, ["07:00", "19:00"])
        paused = self.batch()
        self.series.control_batch(paused.batch_id, "pause")
        waiting = self.batch()
        waiting.next_post_at = self.clock.time() + 1800
        self.series._save()
        self.current += timedelta(minutes=1)
        self.tasks.sleep = AsyncMock(side_effect=[None, None, asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(self.series._worker_loop())
        self.submit.assert_not_called()
        self.assertEqual(self.series.daily_cfg.fired_slots, ["2027-01-03 19:00"])
        restored = drama.DramaSeriesPublisher()
        self.assertEqual(restored.daily_cfg.fired_slots, self.series.daily_cfg.fired_slots)


if __name__ == "__main__":
    unittest.main()
