"""Offline ASGI integration tests for podcast jobs, storage, artwork and localization."""

import asyncio
import io
import json
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from PIL import Image

from app.ai_creator import listening_api as api


URL = api.PREFIX
SAMPLE = {"idea": "Chuyến tàu cuối", "level": "B1", "lang": "de", "second": "vi", "seconds": 30}
PRIVATE = "private-provider-credential"


def picture(size=(240, 160)):
    with io.BytesIO() as buffer:
        Image.new("RGB", size, (49, 123, 164)).save(buffer, "PNG")
        return buffer.getvalue()


class ListeningApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        base = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix="NovaCut test "))).resolve()
        self.root = base / "drafts"
        self.output = base / "Video đã lưu"
        self.stack.enter_context(patch.object(api, "ROOT", self.root))
        self.stack.enter_context(patch.object(api, "get_output_root", return_value=self.output))
        self.translate = self.stack.enter_context(patch.object(
            api.listening_script, "_translate_batch", side_effect=AssertionError("Unexpected online translation"),
        ))
        self.writer = self.stack.enter_context(patch.object(
            api.listening_script.ai_hub, "call_llm_text", side_effect=AssertionError("Unexpected online writing"),
        ))
        self.render = self.stack.enter_context(patch.object(
            api.listening_render, "render_episode", side_effect=self.fake_render,
        ))
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.fail_language = None
        await self.open_session()

    async def open_session(self):
        self.session = AsyncExitStack()
        self.stack.push_async_callback(self.session.aclose)
        self.app = FastAPI()
        self.app.include_router(api.router)
        await self.session.enter_async_context(self.app.router.lifespan_context(self.app))
        self.client = await self.session.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ))
        self.session.callback(self.release.set)

    async def fake_render(self, episode, lang, second, level, seconds, images, dest, progress, cancel, *,
                          voice_cache, local_vi=False, natural=True, expressive=False, fit_voice=False):
        if local_vi:
            self.assertEqual(lang, "vi")
        progress(1, 3, "Recording")
        self.entered.set()
        await asyncio.wait_for(self.release.wait(), timeout=10)
        if cancel():
            raise asyncio.CancelledError
        if self.fail_language == lang:
            raise RuntimeError(PRIVATE)
        (dest / "subtitles.srt").write_text(episode["lines"][0]["text"], encoding="utf-8")
        (dest / "movie.mp4").write_bytes(b"offline-movie-" + lang.encode())
        progress(3, 3, "Complete")

    def publication(self, **changes):
        episode = api.listening_script.write_episode("Der letzte Zug", "B1", "de", "vi", 30)
        return {**SAMPLE, "languages": ["de"], "episode": episode, **changes}

    async def start(self, kind="draft", payload=None):
        response = await self.client.post(f"{URL}/{kind}", json=payload or SAMPLE)
        self.assertEqual(response.status_code, 202, response.text[:400])
        job = response.json()
        self.assertRegex(job["id"], "^[a-f0-9]{32}$")
        self.assertEqual(job["kind"], kind)
        self.assertNotIn("output", job)
        return job["id"]

    async def finish(self, jid, expected="done"):
        active = self.app.state.listening_active.get(jid)
        if active is not None:
            await asyncio.wait_for(asyncio.shield(active[1]), timeout=15)
            await asyncio.sleep(0)  # Run the task's removal callback.
        response = await self.client.get(f"{URL}/jobs/{jid}")
        self.assertEqual(response.status_code, 200, response.text[:400])
        job = response.json()
        self.assertEqual(job["status"], expected, job["message"])
        self.assertNotIn("output", job)
        self.assertNotIn(PRIVATE, response.text)
        self.assertNotIn(jid, self.app.state.listening_active)
        return job

    async def test_short_draft_download_history_and_reopen(self):
        jid = await self.start()
        job = await self.finish(jid)
        self.assertEqual(job["progress"], 100)
        self.assertEqual(job["config"]["provider"], "local")
        self.assertEqual(job["episode"]["title"], "Der letzte Zug")
        self.assertEqual(job["episode"]["subtitle"], "Chuyến tàu cuối")
        self.assertEqual(job["episode"]["speakers"], {"female": "Mara", "male": "Jonas"})
        self.assertEqual([row["speaker"] for row in job["episode"]["lines"]], ["female", "male"] * 2)
        self.assertTrue(all(row["translation"] for row in job["episode"]["lines"]))
        self.assertEqual(len(job["files"]), 1)
        file = job["files"][0]
        self.assertEqual(file["label"], "NovaCut-script.json")
        await self.session.aclose()
        await self.open_session()
        self.assertEqual(await self.finish(jid), job)
        listing = (await self.client.get(f"{URL}/jobs")).json()
        self.assertEqual([row["id"] for row in listing], [jid])
        self.assertNotIn("episode", listing[0])
        self.assertNotIn("output", listing[0])
        for download in (False, True):
            result = await self.client.get(file["url"], params={"download": download})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), job["episode"])
            self.assertTrue(result.headers["content-disposition"].startswith("attachment" if download else "inline"))
            self.assertIn(file["label"], result.headers["content-disposition"])
        self.writer.assert_not_called()
        self.translate.assert_not_called()
        self.render.assert_not_called()

    async def test_local_english_track_and_no_secondary_subtitle(self):
        job = await self.finish(await self.start(payload={**SAMPLE, "lang": "en", "second": ""}))
        episode = job["episode"]
        self.assertEqual((episode["lang"], episode["second"]), ("en", ""))
        self.assertEqual(episode["title"], "The Last Train")
        self.assertTrue(all(not row["translation"] for row in episode["lines"]))
        self.assertIn("train", episode["lines"][0]["text"])
        self.translate.assert_not_called()

    async def test_invalid_options_are_rejected_before_reserving_or_rendering(self):
        for update in ({"seconds": 29}, {"seconds": 5401}, {"seconds": "30"}, {"seconds": True},
                       {"lang": "xx"}, {"second": "de"}, {"idea": " "}, {"level": "C2"},
                       {"provider": "unsupported"}, {"api_key": PRIVATE}):
            with self.subTest(fields=update):
                response = await self.client.post(f"{URL}/draft", json={**SAMPLE, **update})
                self.assertEqual(response.status_code, 422)
        for update in ({"languages": []}, {"languages": ["de", "de"]},
                       {"images": ["not-an-id"]}, {"images": ["a" * 32] * 9},
                       {"seconds": 5400}, {"episode": {"title": "Empty", "lines": []}}):
            with self.subTest(fields=update):
                response = await self.client.post(f"{URL}/render", json=self.publication(**update))
                self.assertEqual(response.status_code, 422)
        missing = await self.client.post(f"{URL}/covers", json=self.publication(images=["a" * 32]))
        self.assertEqual(missing.status_code, 404)
        self.assertEqual((await self.client.get(f"{URL}/jobs")).json(), [])
        self.assertFalse(self.app.state.listening_active)
        self.render.assert_not_called()
        self.writer.assert_not_called()

    async def test_busy_cancel_keeps_finished_files_and_releases_slot(self):
        self.release.clear()
        jid = await self.start("render", self.publication())
        address = f"{URL}/jobs/{jid}"
        try:
            await asyncio.wait_for(self.entered.wait(), timeout=10)
            live = (await self.client.get(address)).json()
            self.assertEqual(live["status"], "running")
            self.assertGreater(live["progress"], 0)
            self.assertLess(live["progress"], 100)
            self.assertEqual((await self.client.post(f"{URL}/draft", json=SAMPLE)).status_code, 409)
            self.assertEqual((await self.client.post(address + "/cancel")).status_code, 200)
        finally:
            self.release.set()
        stopped = await self.finish(jid, "cancelled")
        self.assertEqual({f["label"] for f in stopped["files"]}, {"NovaCut-B1-de.jpg", "NovaCut-B1-de.json"})
        for file in stopped["files"]:
            self.assertEqual((await self.client.get(file["url"])).status_code, 200)
        self.assertEqual((await self.client.post(address + "/cancel")).json()["status"], "cancelled")
        await self.finish(await self.start())

    async def test_interrupted_job_is_recoverable_after_restart(self):
        jid = await self.start()
        old = await self.finish(jid)
        await self.session.aclose()
        # Simulate a process exit between the file move and final status update.
        path = self.root / jid / "status.json"
        status = json.loads(path.read_text(encoding="utf-8"))
        status.update(status="running", progress=76)
        path.write_text(json.dumps(status), encoding="utf-8")
        await self.open_session()
        interrupted = await self.finish(jid, "failed")
        self.assertIn("khởi động lại", interrupted["message"])
        self.assertEqual(interrupted["episode"], old["episode"])
        self.assertEqual((await self.client.get(old["files"][0]["url"])).json(), old["episode"])
        self.assertEqual((await self.client.get(f"{URL}/jobs")).json()[0]["status"], "failed")
        await self.finish(await self.start())

    async def test_unreadable_or_malformed_history_entries_do_not_hide_valid_jobs(self):
        healthy = await self.finish(await self.start())
        records = [
            "{", "[]", "{}", {"id": healthy["id"]}, {"status": "unknown"},
            {"output": None}, {"output": ""}, {"files": "invalid"}, {"files": [None]},
            {"files": [{"url": "/missing-label"}]}, {"files": [{"label": "missing-url"}]},
        ]
        for i, defect in enumerate(records, 1):
            jid = f"{i:032x}"
            folder = self.root / jid
            folder.mkdir()
            record = defect if isinstance(defect, str) else json.dumps({
                "id": jid, "output": str(self.output / ("Podcast_" + jid)),
                "status": "done", "files": [], **defect,
            })
            (folder / "status.json").write_text(record, encoding="utf-8")
            with self.subTest(defect=defect):
                self.assertEqual((await self.client.get(f"{URL}/jobs/{jid}")).status_code, 404)
                result = await self.client.get(f"{URL}/jobs/{jid}/files/NovaCut-script.json")
                self.assertEqual(result.status_code, 404)
        listing = (await self.client.get(f"{URL}/jobs")).json()
        self.assertEqual([item["id"] for item in listing], [healthy["id"]])

    async def test_bundled_station_illustration_is_available_without_a_job(self):
        response = await self.client.get(f"{URL}/art/station")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/png")
        with Image.open(io.BytesIO(response.content)) as image:
            self.assertEqual(image.format, "PNG")
            self.assertGreater(image.width, image.height)
        self.assertEqual((await self.client.get(f"{URL}/jobs")).json(), [])

    async def test_story_assets_and_original_cover_stay_available(self):
        for resource, mime in (("story","image/png"), ("font","font/ttf")):
            response = await self.client.get(f"{URL}/art/{resource}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], mime)
        for style in ("story","classic"):
            job = await self.finish(await self.start("covers", self.publication(cover_style=style)))
            self.assertEqual(job["status"], "done")
            body = (await self.client.get(job["files"][0]["url"])).content
            with Image.open(io.BytesIO(body)) as cover:
                self.assertEqual(cover.size, (1280,720))
                self.assertEqual(min(cover.getpixel((175,420)))>230, style=="story")
        self.assertEqual((await self.client.post(f"{URL}/covers", json=self.publication(cover_style="bad"))).status_code,422)

    async def test_audition_is_limited_to_four_lines_and_keeps_the_full_script(self):
        async def clip(episode, lang, level, dest, progress, cancel, **kwargs):
            (dest/"preview.wav").write_bytes(b"RIFF-voice")
        ep=api.listening_script.write_episode("Der letzte Zug", "B1", "de", "vi", 630)
        pub=self.publication(episode=ep, languages=["vi"], local_vi=True)
        with patch.object(api.listening_render,"render_preview",side_effect=clip) as recording:
            job=await self.finish(await self.start("preview",pub))
        self.assertEqual(job["episode"]["lines"],ep["lines"])
        sample=recording.await_args.args[0]["lines"]
        self.assertEqual([s["text"] for s in sample],[s["translation"] for s in ep["lines"][:4]])
        self.assertTrue(recording.await_args.kwargs["local_vi"])
        self.assertFalse(recording.await_args.kwargs["expressive"])
        self.assertEqual(len(job["files"]),1)
        response=await self.client.get(job["files"][0]["url"])
        self.assertEqual(response.headers["content-type"], "audio/wav")
        self.assertEqual(response.content,b"RIFF-voice")
        self.render.assert_not_called()
        self.translate.assert_not_called()

    async def test_no_ambiguous_or_unrequested_billed_modes(self):
        for kind,changes in [
                ("covers",dict(expressive=True)), ("preview",dict(languages=["de","vi"])),
                ("preview",dict(expressive="yes")), ("render",dict(local_vi=True,expressive=True)),
                ("render",dict(natural=False,expressive=True)), ("render",dict(natural=False,fit_voice=True))]:
            response=await self.client.post(f"{URL}/{kind}",json=self.publication(**changes))
            self.assertEqual(response.status_code,422)
        self.render.assert_not_called()
        job=await self.finish(await self.start("render", self.publication(fit_voice=True,seconds=5400)))
        self.assertEqual(job["status"],"done")
        self.assertTrue(self.render.await_args.kwargs["fit_voice"])
        self.assertFalse(self.render.await_args.kwargs["expressive"])

    async def test_image_upload_and_real_custom_cover(self):
        image = await self.client.post(f"{URL}/images", content=picture(), headers={"content-type": "image/png"})
        self.assertEqual(image.status_code, 200)
        data = image.json()
        self.assertRegex(data["id"], "^[0-9a-f]{32}$")
        saved = await self.client.get(data["url"])
        self.assertEqual(saved.headers["content-type"], "image/jpeg")
        with Image.open(io.BytesIO(saved.content)) as source:
            self.assertEqual((source.size, source.format), ((1280, 720), "JPEG"))
        pub = self.publication(images=[data["id"]], languages=["de", "vi"], titles={"vi": "Những ngày còn lại"})
        with patch.object(api, "draw_cover", wraps=api.draw_cover) as drawing:
            job = await self.finish(await self.start("covers", pub))
        self.assertEqual([call.args[-1] for call in drawing.call_args_list], ["Der letzte Zug", "Những ngày còn lại"])
        self.assertEqual([f["label"] for f in job["files"]], ["NovaCut-B1-de.jpg", "NovaCut-B1-vi.jpg"])
        for file in job["files"]:
            cover = await self.client.get(file["url"])
            self.assertEqual(cover.status_code, 200)
            self.assertNotEqual(cover.content, saved.content)
            with Image.open(io.BytesIO(cover.content)) as result:
                self.assertEqual((result.size, result.format), ((1280, 720), "JPEG"))
                # The unshaded right edge retains our uploaded color even after JPEG encoding.
                self.assertLess(max(abs(x - y) for x, y in zip(result.getpixel((1220, 300)), (49, 123, 164))), 8)
        self.render.assert_not_called()
        self.translate.assert_not_called()

    async def test_invalid_and_oversized_artwork_is_not_published(self):
        for body in (b"", b"not an image", picture((95, 150))):
            self.assertEqual((await self.client.post(f"{URL}/images", content=body)).status_code, 422)

        async def large_upload():
            block = b"x" * 1024**2
            for _ in range(12):
                yield block
            yield b"x"

        oversized = await self.client.post(f"{URL}/images", content=large_upload())
        self.assertEqual(oversized.status_code, 413)
        self.assertFalse(list((self.root / "images").glob("*")))
        self.assertEqual((await self.client.get(f"{URL}/images/{'b'*32}")).status_code, 404)

    async def test_language_swap_and_title_overrides_keep_the_original_draft(self):
        pub = self.publication(languages=["vi", "de"], local_vi=True,
                               titles={"vi": "Tiếng Việt", "de": "Am Bahnhof"})
        original = pub["episode"]
        original["lines"][0]["translation"] = "Jonas, sao chị không thấy tàu của mình nữa?"
        job = await self.finish(await self.start("render", pub))
        self.assertEqual(job["episode"], original)
        self.assertEqual([args.args[1:5] for args in self.render.await_args_list],
                         [("vi", "de", "B1", 30), ("de", "vi", "B1", 30)])
        self.assertEqual([args.kwargs["local_vi"] for args in self.render.await_args_list], [True, False])
        self.assertEqual(len(job["files"]), 8)
        assets = {f["label"]: f["url"] for f in job["files"]}
        for lang in ("de", "vi"):
            prefix = "NovaCut-B1-" + lang
            localized = (await self.client.get(assets[prefix + ".json"])).json()
            self.assertEqual(localized["title"], pub["titles"][lang])
            for old, current in zip(original["lines"], localized["lines"], strict=True):
                self.assertEqual(current["text"], old["translation" if lang == "vi" else "text"])
                self.assertEqual(current["translation"], old["text" if lang == "vi" else "translation"])
                self.assertEqual(current["speaker"], old["speaker"])
            subtitle = await self.client.get(assets[prefix + ".srt"])
            self.assertTrue(subtitle.headers["content-type"].startswith("application/x-subrip"))
            self.assertEqual(subtitle.text, localized["lines"][0]["text"])
            movie = await self.client.get(assets[prefix + ".mp4"])
            self.assertEqual(movie.headers["content-type"], "video/mp4")
            self.assertEqual(movie.content, b"offline-movie-" + lang.encode())
        self.translate.assert_not_called()

    async def test_partial_failure_keeps_the_previous_version_and_hides_provider_details(self):
        self.fail_language = "vi"
        job = await self.finish(await self.start("render", self.publication(languages=["de", "vi"])), "failed")
        files = {f["label"]: f["url"] for f in job["files"]}
        self.assertNotIn("NovaCut-B1-vi.mp4", files)
        self.assertNotIn("NovaCut-B1-vi.srt", files)
        self.assertEqual((await self.client.get(files["NovaCut-B1-de.mp4"])).content, b"offline-movie-de")
        self.assertNotIn(PRIVATE, (await self.client.get(f"{URL}/jobs")).text)
        await self.finish(await self.start())

    async def test_unpublished_or_missing_files_are_not_downloadable(self):
        job = await self.finish(await self.start())
        file = job["files"][0]
        directory = self.output / api.SUBFOLDER_MAP["edited"] / ("Podcast_" + job["id"])
        (directory / "NovaCut-unpublished.json").write_text(PRIVATE, encoding="utf-8")
        base = file["url"].rsplit("/", 1)[0]
        for name in ("NovaCut-unpublished.json", "status.json", "NovaCut-script.txt", "other.json"):
            result = await self.client.get(f"{base}/{name}")
            self.assertEqual(result.status_code, 404)
            self.assertNotIn(PRIVATE, result.text)
        (directory / file["label"]).unlink()
        self.assertEqual((await self.client.get(file["url"])).status_code, 404)
        self.assertEqual((await self.client.get(f"{URL}/jobs/not-an-id")).status_code, 422)
        self.assertEqual((await self.client.get(f"{URL}/jobs/{'a'*32}")).status_code, 404)

    async def test_file_and_picture_links_are_rejected_when_symlinks_are_supported(self):
        job = await self.finish(await self.start())
        file = job["files"][0]
        path = self.output / api.SUBFOLDER_MAP["edited"] / ("Podcast_" + job["id"]) / file["label"]
        hidden = self.root / "unpublished"
        hidden.write_text(PRIVATE, encoding="utf-8")
        path.unlink()
        try:
            path.symlink_to(hidden)
        except (OSError, NotImplementedError):
            self.skipTest("This account cannot create symbolic links.")
        self.assertEqual((await self.client.get(file["url"])).status_code, 404)
        (self.root / "images").mkdir(exist_ok=True)
        iid = "c" * 32
        (self.root / "images" / f"{iid}.jpg").symlink_to(hidden)
        self.assertEqual((await self.client.get(f"{URL}/images/{iid}")).status_code, 404)
        self.assertEqual((await self.client.post(f"{URL}/covers", json=self.publication(images=[iid]))).status_code, 404)
