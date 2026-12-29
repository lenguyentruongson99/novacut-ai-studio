"""Desktop integration tests that do not open dialogs or change user settings."""
from collections import deque
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import httpx

from app import config, desktop, downloader, main, media_utils, storage_manager as storage


def platform(module, name):
    return patch.object(module, "sys", SimpleNamespace(platform=name, executable=sys.executable))


class PortableFiles(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.video = self.root / "Tập 2 & O'Brien.mp4"
        self.video.write_bytes(b"movie")

    def test_copy_on_windows_and_linux_never_needs_cp(self):
        for system in ("win32", "linux"):
            with self.subTest(system=system), platform(media_utils, system), patch.object(subprocess, "run") as run:
                dest = self.root / system / self.video.name
                self.assertEqual(media_utils.fast_copy_file(self.video, dest), dest)
                self.assertEqual(dest.read_bytes(), b"movie")
                run.assert_not_called()

    def test_copy_falls_back_and_does_not_truncate_existing_video(self):
        dest = self.root / "export.mp4"
        with platform(media_utils, "darwin"), patch.object(subprocess, "run", side_effect=FileNotFoundError):
            media_utils.fast_copy_file(self.video, dest)
            self.video.write_bytes(b"other")
            with patch.object(media_utils.shutil, "copyfile", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    media_utils.fast_copy_file(self.video, dest)
        self.assertEqual(dest.read_bytes(), b"movie")
        self.assertFalse(list(self.root.glob("*.part")))

    def test_download_copy_survives_file_manager_failure(self):
        folder = self.root / "Tải xuống"
        with patch.object(storage, "downloads_directory", return_value=folder), patch.object(
            storage, "reveal_path", side_effect=RuntimeError
        ):
            first = Path(storage.copy_to_mac_downloads(str(self.video)))
            second = Path(storage.copy_to_mac_downloads(str(self.video)))
        self.assertEqual(first, folder / self.video.name)
        self.assertNotEqual(first, second)
        self.assertEqual(second.read_bytes(), b"movie")

    def test_file_manager_only_reveals_files(self):
        for system, expected in (
            ("win32", ["explorer.exe", "/select,", str(self.video)]),
            ("darwin", ["open", "-R", str(self.video)]),
            ("linux", ["xdg-open", str(self.root)]),
        ):
            with self.subTest(system=system), platform(desktop, system), patch.object(subprocess, "Popen") as launch:
                desktop.reveal_path(self.video)
                launch.assert_called_once_with(expected)
                desktop.reveal_path(self.root)
                launch.assert_called_with([expected[0], str(self.root)])

    def test_windows_dialog_decodes_unicode_and_cancel_keeps_current_folder(self):
        selected = subprocess.CompletedProcess([], 0, str(self.video) + "\r\n", "")
        cancelled = subprocess.CompletedProcess([], 0, "", "")
        with platform(desktop, "win32"), patch.object(
            subprocess, "run", side_effect=[selected, cancelled]
        ) as run, patch.object(storage, "set_output_root") as update:
            self.assertEqual(storage.pick_local_file_via_finder()["abs_path"], str(self.video))
            self.assertIsNone(storage.choose_folder_via_finder())
            update.assert_not_called()
            for call, expected in zip(run.call_args_list, ("OpenFileDialog", "FolderBrowserDialog")):
                self.assertEqual(call.args[0][0], "powershell.exe")
                self.assertIn(expected, call.args[0][-1])
                self.assertNotIn(self.video.name, call.args[0][-1])
                self.assertEqual(call.kwargs["encoding"], "utf-8")

    def test_cancel_macos_and_linux_dialogs_does_not_open_a_second_dialog(self):
        for system, message in (("darwin", "User canceled. (-128)"), ("linux", "")):
            with self.subTest(system=system), platform(desktop, system), patch.object(
                desktop.shutil, "which", return_value="zenity"
            ), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", message)) as run:
                self.assertIsNone(desktop.choose_path())
                self.assertEqual(run.call_count, 1)

    def test_safe_windows_stems(self):
        for name in ("NUL", "aux.2026", "Com1", "lpt²", "con", "PRN."):
            self.assertTrue(storage.sanitize_filename(name).startswith("_"))
        self.assertEqual(storage.sanitize_filename("Tập 2.3"), "Tập 2.3")
        self.assertEqual(storage.sanitize_filename("file.more", max_len=5), "file")

    def test_folder_selection_replaces_invalid_settings_without_creating_foreign_paths(self):
        settings = self.root / "settings.json"
        output = self.root / "Thư mục phim"
        with patch.multiple(storage, BASE_DIR=self.root, SETTINGS_FILE=settings):
            for invalid in ('[]', '{"output_root":123}', '{"output_root":"foreign/path"}'):
                settings.write_text(invalid, encoding="utf-8")
                self.assertEqual(storage.get_output_root(), self.root / "Output_Files")
            with patch.object(storage, "choose_path", return_value=output):
                self.assertEqual(storage.choose_folder_via_finder(), output)
            self.assertEqual(storage.get_output_root(), output)
            self.assertTrue((output / storage.SUBFOLDER_MAP["translated"]).is_dir())
            with patch.object(Path, "replace", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    storage.set_output_root(str(self.root / "different"))
            self.assertEqual(storage.get_output_root(), output)
            self.assertFalse(list(self.root.glob("*.part")))

    def test_runtime_detects_bundled_tools_before_any_download(self):
        with platform(config, "win32"):
            self.assertEqual(config.venv_executable(self.root), self.root / "Scripts/python.exe")
        tools = self.root / ".runtime/ffmpeg/bin"
        tools.mkdir(parents=True)
        expected = []
        for name in ("ffmpeg", "ffprobe"):
            binary = tools / (name + ".exe" if sys.platform == "win32" else name)
            binary.touch(mode=0o700)
            expected.append(binary)
        with patch.object(config, "BASE_DIR", self.root), patch.dict(os.environ, {"PATH": ""}), patch(
            "static_ffmpeg.add_paths"
        ) as download:
            # shutil.which can use PATHEXT's uppercase .EXE on Windows.
            for _ in range(2):
                self.assertEqual(list(map(Path, config.ensure_ffmpeg())), expected)
            self.assertEqual(os.environ["PATH"].split(os.pathsep).count(str(tools)), 1)
            download.assert_not_called()

    def test_native_node_bundled_in_windows_python_environment(self):
        wheel = self.root / "Python tiếng Việt/nodejs_wheel"
        wheel.mkdir(parents=True)
        (wheel / "node.exe").touch()
        spec = SimpleNamespace(submodule_search_locations=[str(wheel)])
        config._wheel_node_dir.cache_clear()
        self.addCleanup(config._wheel_node_dir.cache_clear)
        with platform(config, "win32"), patch.object(config, "find_spec", return_value=spec), patch.dict(
            os.environ, PATH=""
        ):
            config.ensure_runtime_paths()
            self.assertIn(str(wheel), os.environ["PATH"].split(os.pathsep))

    def test_probe_caption_and_download_use_the_same_optional_node_runtime(self):
        url = "https://www.youtube.com/watch?v=test"
        video = self.root / "raw_dl.mp4"
        video.write_bytes(b"movie")
        node = str(self.root / "Python tiếng Việt/node.exe")
        with (
            patch.object(downloader.shutil, "which", return_value=node) as which,
            patch.object(downloader, "ensure_runtime_paths"),
            patch.object(downloader, "ensure_ffmpeg", return_value=("ffmpeg", "ffprobe")),
            patch.object(downloader.yt_dlp, "YoutubeDL") as ydl,
            patch.object(downloader, "_finalize_media_container", return_value=video),
            patch.object(downloader, "get_media_info", return_value={"width": 8, "height": 8, "duration": 3}),
        ):
            ydl.return_value.__enter__.return_value.extract_info.return_value = {"title": "Demo"}
            downloader.probe_video_url(url)
            result = downloader.download_video_from_url(url, self.root)
            self.assertEqual(result["video_path"].read_bytes(), b"movie")
            self.assertEqual(ydl.call_count, 3)
            for call in ydl.call_args_list:
                self.assertEqual(call.args[0]["js_runtimes"], {"deno": {}, "node": {"path": node}})
            which.return_value = None
            self.assertNotIn("js_runtimes", downloader._yt_dlp_defaults(url))

    def test_ffconcat_with_quotes_unicode_and_spaces(self):
        wav = self.video.with_suffix(".wav")
        with wave.open(str(wav), "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            f.writeframes(b"\0\0" * 800)
        manifest = self.root / "list.txt"
        manifest.write_text((media_utils.ffconcat_entry(wav) + "\n") * 2, encoding="utf-8")
        out = self.root / "result.wav"
        ffmpeg, _ = config.ensure_ffmpeg()
        media_utils.run_cmd([ffmpeg, "-v", "error", "-f", "concat", "-safe", "0",
                             "-i", str(manifest), "-c", "copy", str(out)])
        with wave.open(str(out), "rb") as f:
            self.assertEqual(f.getnframes(), 1600)
        with self.assertRaises(ValueError):
            media_utils.ffconcat_entry(self.root / "bad\nfile.mp4")


class PortableApi(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
        ))

    async def test_launcher_identifier(self):
        with patch.dict(os.environ, NOVACUT_INSTANCE="test-process"):
            response = await self.client.get("/api/instance")
        self.assertEqual(response.json(), {"app": "novacut", "instance": "test-process"})

    async def test_preview_permission_is_limited_to_picked_file(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        video = root / "Phim & tập 3.mp4"
        video.write_bytes(b"video")
        neighbor = root / "not-selected.mp4"
        neighbor.write_bytes(b"other")
        with patch.object(main, "_picked_files", deque(maxlen=128)), patch.object(
            Path, "home", return_value=root / "home"
        ), patch.object(main, "get_output_root", return_value=root / "output"), patch.object(
            storage, "choose_path", return_value=video
        ):
            url = "/api/storage/stream-abs"
            self.assertEqual((await self.client.get(url, params={"path": str(video)})).status_code, 404)
            picked = (await self.client.post("/api/storage/pick-local-file", json={"kind": "video"})).json()
            self.assertEqual((await self.client.get(picked["stream_url"])).content, b"video")
            self.assertEqual((await self.client.get(url, params={"path": str(neighbor)})).status_code, 404)

    async def test_headless_picker_has_useful_error(self):
        with platform(desktop, "linux"), patch.object(desktop.shutil, "which", return_value=None), patch.object(
            subprocess, "run", side_effect=OSError
        ):
            response = await self.client.post("/api/storage/pick-local-file", json={})
        self.assertEqual(response.status_code, 400)
        self.assertIn("trình duyệt", response.json()["detail"])

    async def test_open_browser_checks_domain_before_launch(self):
        with patch.object(desktop.webbrowser, "open", return_value=True) as launch:
            path = "/api/system/open-external"
            bad = await self.client.post(path, json={"url": "https://studio.youtube.com.invalid/"})
            self.assertEqual(bad.status_code, 400)
            launch.assert_not_called()
            url = "https://studio.youtube.com/"
            response = await self.client.post(path, json={"url": url})
            self.assertEqual(response.json(), {"opened": url})
            launch.assert_called_once_with(url)
