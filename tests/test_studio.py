"""Offline checks of the real NovaCut API, disk exports and render pipeline."""
import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import httpx

from app import (
    ai_hub, auto_publisher, config, download_manager, downloader, dubber, main, media_utils,
    pipeline, storage_manager as vault, telegram_hub as tg, tts_studio as tts, video_editor, video_narrator as nar,
)
from app.ai_creator import muse_api


class StudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        jobs, speech, narrator = [self.root / name for name in ("jobs", "tts", "narrator")]
        for module, opts in (
            (vault, dict(BASE_DIR=self.root, SETTINGS_FILE=self.root / "settings.json")),
            (config, dict(JOBS_DIR=jobs, WORKSPACE_DIR=self.root / "workspace")),
            (pipeline, dict(JOBS_DIR=jobs)),
            (tts, dict(TTS_DIR=speech)),
            (nar, dict(NARRATOR_DIR=narrator)),
            (video_editor, dict(SUB_LOCK_REGISTRY=self.root / "registry.json")),
            (auto_publisher, dict(PUB_CONFIG_FILE=self.root / "social.json")),
            (ai_hub, dict(BASE_DIR=self.root, AI_CONNECTIONS_FILE=self.root / "hub.json")),
            (downloader, dict(WORKSPACE_DIR=self.root)),
            (tg, dict(TG_CONFIG_FILE=self.root / "telegram.json")),
            (download_manager, dict(DOWNLOADS_DIR=self.root / "downloads")),
            (muse_api, dict(WORKSPACE_DIR=self.root, BASE_DIR=self.root)),
        ):
            stack.enter_context(patch.multiple(module, **opts))
        stack.enter_context(patch.multiple(
            main, AI_PROJECTS_DIR=self.root / "ai", AI_JOBS={}, JOBS_DIR=jobs, TTS_DIR=speech,
            NARRATOR_DIR=narrator, job_manager=pipeline.JobManager(), tts_manager=tts.TTSStudioManager(),
            download_manager=download_manager.UniversalDownloadManager(), narrator_manager=nar.VideoNarratorManager(),
        ))
        # Exercise FastAPI startup and shutdown, with external services disabled.
        for obj, method in (
            (main.publisher_manager, "ensure_scheduler"), (main.drama_series_publisher, "ensure_scheduler"),
            (main.telegram_daemon, "sync_from_config"), (main.job_manager, "schedule_resumable_jobs"),
        ):
            stack.enter_context(patch.object(obj, method))
        await stack.enter_async_context(main.app.router.lifespan_context(main.app))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
        ))

    async def test_shell_and_workspaces(self):
        for path in (
            "/", "/app.js", "/muse.js", "/muse.css", "/openapi.json", "/api/config",
            "/api/jobs", "/api/downloader/list", "/api/tts/list", "/api/narrator/list",
            "/api/editor/list", "/api/creator/jobs", "/api/creator/motion-status",
            "/api/creator/muse/batches", "/api/creator/muse/config", "/api/live/list",
            "/api/storage/info", "/api/publisher/list", "/api/dramahub/jobs", "/api/dramahub/batches",
            "/api/ai-hub/config", "/api/memory/profiles", "/api/memory/batches",
        ):
            with self.subTest(path=path):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 200)
                if path.endswith(".js"):
                    self.assertIn("no-store", response.headers["cache-control"])

    async def test_invalid_requests_and_active_jobs(self):
        response = await self.client.post("/api/tts/generate", data={"request_json": '{"key":"secret123"'})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret123", response.text)
        for path in ("/api/jobs/unknown", "/api/tts/unknown", "/api/downloader/unknown"):
            self.assertEqual((await self.client.delete(path)).status_code, 404)
        job = main.job_manager.create_job(pipeline.JobOptions())
        for method, path in (("DELETE", f"/api/jobs/{job.job_id}"), ("POST", f"/api/jobs/{job.job_id}/retry"),
                             ("POST", "/api/storage/clean-cache")):
            self.assertEqual((await self.client.request(method, path)).status_code, 409)
        self.assertEqual((await self.client.post("/api/jobs/clear")).json(), {"deleted_count": 0, "skipped_count": 1})
        self.assertTrue((main.JOBS_DIR / job.job_id / "job.json").is_file())
        job.status = "failed"
        self.assertEqual((await self.client.delete(f"/api/jobs/{job.job_id}")).status_code, 200)

    async def test_vault_large_listing_and_clear_validation(self):
        folder = vault.get_output_root() / vault.SUBFOLDER_MAP["tts"]
        for n in range(205):
            (folder / f"record_{n}.mp3").write_bytes(b"audio")
        note = folder / "notes.txt"
        note.write_text("keep")
        for body in ({}, {"category": "unknown"}):
            r = await self.client.post("/api/storage/clear-category", json=body)
            self.assertEqual(r.status_code, 400)
        items = (await self.client.get("/api/storage/info")).json()["files"]
        self.assertEqual(len(items), 205)
        self.assertEqual((await self.client.get(items[0]["stream_url"])).content, b"audio")
        self.assertEqual((await self.client.get("/api/storage/stream", params={"rel": str(note)})).status_code, 404)
        r = await self.client.post("/api/storage/clear-category", json={"category": "tts"})
        self.assertEqual(r.json(), {"deleted_count": 205})
        self.assertEqual(note.read_text(), "keep")

    async def test_safe_exports_titles_and_subtitles(self):
        sample = self.root / "file.mp4"
        sample.write_bytes(b"original")
        old = vault.save_to_output_folder(sample, "edited", "Tập 1")
        sample.write_bytes(b"new")
        saves = await asyncio.gather(*[
            asyncio.to_thread(vault.save_to_output_folder, sample, "translated", "Tập 1") for _ in range(4)
        ])
        self.assertEqual(len(set(saves)), 4)
        self.assertEqual(old.read_bytes(), b"original")
        self.assertEqual(len(vault.list_vault_files(media_type="video")), 5)
        self.assertEqual(vault.sync_existing_finished_videos()["synced"], 0)
        sub = self.root / "script.srt"
        sub.write_text("Hai")
        new = next(p for p in saves if p.stem == old.stem)
        vault.save_to_output_folder(sub, "translated", new.stem)
        self.assertEqual(vault.find_finished_copy(new).with_suffix(".srt").read_text(), "Hai")
        self.assertFalse(vault.find_finished_copy(old).with_suffix(".srt").exists())
        rename = vault.rename_vault_file(str(new), "Tập 1.2")
        self.assertEqual(rename["name"], "Tập 1.2.mp4")
        self.assertTrue(Path(rename["new_path"]).with_suffix(".srt").is_file())
        outside = self.root / "Output_Files_extra" / "test.mp4"
        outside.parent.mkdir()
        outside.write_bytes(b"outside")
        with self.assertRaises(ValueError):
            vault.delete_vault_file(str(outside))
        self.assertTrue(outside.is_file())

    async def test_settings_and_provider_selection(self):
        for path, key, changes in (
            ("/api/ai-hub/config", "hf_token", {"deepseek_api_key": "local-test"}),
            ("/api/publisher/accounts", "telegram_chat_id", {"facebook_page_id": "local-test"}),
        ):
            await self.client.post(path, json={key: "keep"})
            data = (await self.client.post(path, json=changes)).json()
            self.assertEqual(data.get("config", data)[key], "keep")
            data = (await self.client.post(path, json={key: ""})).json()
            self.assertEqual(data.get("config", data)[key], "")
        self.assertIsNone(ai_hub.resolve_active_llm_credentials("openai"))
        self.assertIsNone(ai_hub.resolve_active_llm_credentials("free", "ignore"))
        self.assertEqual(ai_hub.resolve_active_llm_credentials("deepseek", "explicit")["base_url"],
                         "https://api.deepseek.com/v1")
        with self.assertRaises(ValueError):
            ai_hub.resolve_active_llm_credentials("deepseek", inline_base_url="https://custom.invalid")
        f = self.root / "live_cookies.txt"
        f.write_text("# Netscape HTTP Cookie File")
        opts = {}
        downloader._apply_browser_cookies(opts, "cookies_file")
        self.assertEqual(opts["cookiefile"], str(f))

    def make_video(self):
        source = self.root / "test.mp4"
        ffmpeg, _ = config.ensure_ffmpeg()
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=24:duration=2", "-c:v", "libx264", str(source)],
                       check=True, timeout=20)
        return source

    async def test_frame_only_export_history_keeps_files(self):
        options = pipeline.JobOptions(output_mode="frame_only",
                                     custom_srt_text="1\n00:00:00,100 --> 00:00:01,600\nMột cảnh thử.\n")
        job = main.job_manager.create_job(options)
        with patch.object(pipeline, "_translate_single_free") as translate:
            await main.job_manager.run_upload_job(job.job_id, self.make_video(), "Cảnh thử.mp4")
            translate.assert_not_called()
        self.assertEqual(job.status, "completed", job.error)
        self.assertIsNotNone(job.srt_vi_url)
        path = Path(job.saved_disk_path)
        self.assertTrue(path.is_file())
        self.assertTrue(path.with_suffix(".srt").is_file())
        self.assertEqual((await self.client.get(job.output_video_url)).status_code, 200)
        self.assertEqual((await self.client.post("/api/jobs/clear")).json()["deleted_count"], 1)
        self.assertTrue(path.is_file())
        self.assertTrue(path.with_suffix(".srt").is_file())

    async def test_speech_and_narration(self):
        sample = self.root / "mock.mp3"
        ffmpeg, _ = config.ensure_ffmpeg()
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=550:duration=0.45", str(sample)], check=True, timeout=10)

        class MockVoice:
            def __init__(self, **kwargs):
                pass

            async def save(self, path):
                shutil.copyfile(sample, path)

        script = "Đầu tiên.\nCâu thứ hai."
        with patch.object(tts.edge_tts, "Communicate", MockVoice):
            voice = main.tts_manager.start_job(tts.TTSGenerateRequest(text=script))
            video = main.narrator_manager.start_job(nar.VideoNarrateRequest(script_text=script), self.make_video())
            async with asyncio.timeout(30):
                while any(job.status in ("running", "queued") for job in (voice, video)):
                    await asyncio.sleep(.05)
        for job in (voice, video):
            self.assertEqual(job.status, "completed", job.error)
            response = await self.client.get(job.srt_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.text.count("-->"), 2)
        self.assertTrue(media_utils.get_media_info(Path(video.saved_disk_path))["has_audio"])
        self.assertTrue(Path(video.saved_disk_path).with_suffix(".srt").exists())
        self.assertEqual((await self.client.delete(f"/api/tts/{voice.tts_id}")).status_code, 200)
        self.assertTrue(Path(voice.saved_mp3_path).exists())
        self.assertTrue(Path(voice.saved_srt_path).exists())

    async def test_empty_speech_is_retried_then_reported(self):
        ffmpeg, _ = config.ensure_ffmpeg()
        attempts = []

        class EmptyVoice:
            def __init__(self, **kwargs):
                pass

            async def save(self, path):
                attempts.append(path)
                Path(path).write_bytes(b"bad")

        with patch.object(tts.edge_tts, "Communicate", EmptyVoice):
            with self.assertRaisesRegex(RuntimeError, "câu 2"):
                await tts.synthesize_phrase(1, "A", "vi-VN-HoaiMyNeural", "vi", 0, 0, self.root / "test.wav", ffmpeg)
        self.assertEqual(len(attempts), 3)
        self.assertFalse(Path(attempts[0]).exists())

    async def test_telegram_authorization_and_recipient(self):
        daemon = tg.TelegramRemoteDaemon()
        self.assertFalse(daemon._is_authorized("42", "-99", tg.TelegramConfig()))
        cfg = tg.TelegramConfig(allowed_user_ids="4, 42")
        self.assertTrue(daemon._is_authorized("42", "-99", cfg))
        self.assertFalse(daemon._is_authorized("99", "42", cfg))
        values = dict(remote_bot_enabled=True, bot_token="offline", default_chat_id="123")
        path = "/api/telegram/config"
        for invalid in ("", "-123", "42, typo"):
            r = await self.client.post(path, json=dict(values, allowed_user_ids=invalid))
            self.assertEqual(r.status_code, 400)
        self.assertEqual((await self.client.post(path, json=dict(values, allowed_user_ids="42"))).status_code, 200)
        self.assertEqual(auto_publisher.load_social_accounts().telegram_chat_id, "123")
        await self.client.post(path, json={"default_chat_id": ""})
        self.assertEqual(auto_publisher.load_social_accounts().telegram_chat_id, "")
        self.assertEqual(tg.load_telegram_config().allowed_user_ids, "42")

    async def test_telegram_preserves_vault_selection(self):
        daemon = tg.TelegramRemoteDaemon()
        path = vault.get_output_root() / vault.SUBFOLDER_MAP["edited"] / "one.mp4"
        path.write_bytes(b"1")
        with (patch.object(tg, "send_text_to_telegram"),
              patch.object(tg, "get_storage_disk_stats", return_value={"vault_mb": 1}),
              patch.object(tg, "send_media_to_telegram") as send):
            await daemon._handle_command("test", "42", "/kho")
            (path.parent / "two.mp4").write_bytes(b"2")
            await daemon._handle_command("test", "42", "/gui_1")
            self.assertEqual(send.await_args.args[0], str(path))
            path.unlink()
            await daemon._handle_command("test", "42", "/gui_1")
            await daemon._handle_command("test", "42", "/gui_0")
            await daemon._handle_command("test", "55", "/gui_1")
            self.assertEqual(send.await_count, 1)

    async def test_script_indices_and_numeric_content(self):
        text = "1\n00:00:00,000 --> 00:00:03,000\n2026\n\n2\n00:00:03,000 --> 00:00:04,500\nXin chào"
        for split in (nar._split_into_short_sub_phrases, tts._split_script_into_items):
            self.assertEqual([v for _, v in split(text, "vi", "voice", False)], ["2026", "Xin chào"])
            self.assertEqual(split("2027", "vi", "voice", False)[0][1], "2027")

    async def test_invalid_download_range(self):
        for start, end in (("abc", ""), ("-2", ""), ("00:04", "00:01"), ("NaN", "4")):
            with self.assertRaises(ValueError), patch.object(downloader.yt_dlp, "YoutubeDL") as ydl:
                downloader.download_universal_media("https://example.test/a", self.root, "1080p", "none", start, end)
            ydl.assert_not_called()

    async def test_interrupted_source_is_recovered_from_original(self):
        job = main.job_manager.create_job(pipeline.JobOptions(output_mode="frame_only"))
        d = main.JOBS_DIR / job.job_id
        raw = d / "uploaded_raw.mov"
        raw.write_bytes(b"raw")
        restored = pipeline.JobManager()
        self.assertIn(job.job_id, restored._resumable_job_ids)
        (d / "source.mp4").write_bytes(b"x" * 2048)
        with patch.object(restored, "run_upload_job") as rerun:
            await restored.resume_existing_job(job.job_id)
            self.assertEqual(rerun.await_args.args[1], raw)

    async def test_dubbing_uses_independent_provider_and_reports_missing_line(self):
        opts = pipeline.JobOptions(
            translation_engine="deepseek", api_key="job-only", api_base_url="https://example.invalid/v1",
            tts_engine="openai_tts",
        )
        job = main.job_manager.create_job(opts)
        folder = main.JOBS_DIR / job.job_id
        self.assertNotIn("job-only", (folder / "job.json").read_text())
        self.assertNotIn("job-only", (await self.client.get(f"/api/jobs/{job.job_id}")).text)
        segment = pipeline.SegmentItem(id=4, start=0, end=1, orig_text="One", vi_text="Một.")
        with patch.object(dubber, "_synthesize_one_tts", return_value=(4, None)) as synth:
            with self.assertRaisesRegex(RuntimeError, "câu 1"):
                await dubber.build_dubbed_audio(self.root / "unused", [segment], opts, folder, False, 1)
        self.assertEqual(synth.await_args.kwargs["openai_key"], "")
        self.assertEqual(synth.await_args.kwargs["openai_base"], "https://api.openai.com/v1")

    async def test_project_keys_are_not_returned_saved_or_routed_to_a_custom_host(self):
        (self.root / ".env").write_text("OPENAI_API_KEY=from-project\nGROQ_API_KEY=other-secret\n")
        self.assertEqual(ai_hub.resolve_active_llm_credentials("openai")["api_key"], "from-project")
        result = await self.client.get("/api/ai-hub/config")
        self.assertTrue(result.json()["status"]["groq_connected"])
        self.assertNotIn("other-secret", result.text)
        result = await self.client.post("/api/ai-hub/config", json={"openai_base_url": "https://other.invalid"})
        self.assertFalse(result.json()["status"]["openai_connected"])
        self.assertNotIn("from-project", ai_hub.AI_CONNECTIONS_FILE.read_text())
        self.assertIsNone(ai_hub.resolve_active_llm_credentials("openai"))

    async def test_connection_check_does_not_reuse_key_on_custom_endpoint(self):
        cfg = ai_hub.AIConnectionsConfig(deepseek_api_key="existing")
        ai_hub.save_ai_connections(cfg)
        with patch.object(ai_hub, "call_llm_text", return_value="ok") as call:
            with self.assertRaises(ValueError):
                ai_hub.test_ai_provider_connection(ai_hub.AITestRequest(provider="deepseek", base_url="https://other.invalid"))
            call.assert_not_called()
            ai_hub.test_ai_provider_connection(ai_hub.AITestRequest(provider="deepseek"))
            self.assertEqual(call.call_args.args[2]["api_key"], "existing")
        response = await self.client.post("/api/ai-hub/config", json={"deepseek_base_url": "https://other.invalid"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ai_hub.load_ai_connections(), cfg)

    async def test_clean_cache_preserves_timeline_and_edit_outputs(self):
        d = config.WORKSPACE_DIR / "edits" / "example"
        d.mkdir(parents=True)
        (d / "edit.json").write_text("{}")
        (d / "edited.mp4").write_bytes(b"cache")
        timeline = config.WORKSPACE_DIR / "splicer" / "uploads" / "clip.mp4"
        timeline.parent.mkdir(parents=True)
        timeline.write_bytes(b"timeline")
        output = vault.get_output_root() / vault.SUBFOLDER_MAP["edited"] / "final.mp4"
        output.write_bytes(b"complete")
        job = video_editor.EditJobStatus(edit_id="example", status="completed", saved_disk_path=str(output))
        with patch.object(main, "EDITS_DIR", d.parent), patch.object(main.editor_manager, "get_job", return_value=job):
            vault.clean_workspace_temp_cache()
            self.assertTrue((d / "edit.json").is_file())
            self.assertFalse((d / "edited.mp4").exists())
            self.assertTrue(timeline.is_file())
            response = await self.client.get("/api/editor/example/edited.mp4")
            self.assertEqual(response.content, b"complete")

    async def test_vault_rejects_empty_or_unsupported_upload(self):
        with patch.object(main, "BASE_DIR", self.root):
            for filename, content in (("x.mp4", b""), ("x.bin", b"unknown")):
                response = await self.client.post("/api/storage/upload", files={"files": (filename, content)})
                self.assertEqual(response.status_code, 400)
            response = await self.client.post("/api/storage/upload", files={"files": ("test.avi", b"test")})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["files"]), 1)
            self.assertFalse(list(self.root.rglob("*.part")))
