"""Offline checks for platform-specific fonts, file names and file locks."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import dubber, frame_designer as frames, livestream_engine as live


class MediaCompatibilityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_windows_frame_fonts_honor_windir_and_size(self):
        root = self.root / "Windows"
        bold = root / "Fonts/arialbd.ttf"
        bold.parent.mkdir(parents=True)
        bold.touch()
        with patch.dict(os.environ, WINDIR=str(root)), patch.object(
            frames, "sys", SimpleNamespace(platform="win32")
        ), patch.object(frames.ImageFont, "truetype") as load:
            load.return_value.getname.return_value = ("Arial", "Bold")
            frames._load_font(48, apply_user_scale=False)
            load.assert_called_once_with(str(bold), 48)
            self.assertEqual(frames.ass_font_name(), "Arial")

    def test_linux_font_selection_and_sized_pillow_fallback(self):
        with patch.object(frames, "sys", SimpleNamespace(platform="linux")):
            paths = list(frames._system_font_paths(True, False, "modern_bold"))
            self.assertIn(Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), paths)
            with patch.object(frames, "_system_font_paths", return_value=()):
                self.assertEqual(frames.load_system_font(42).size, 42)

    def test_browser_status_uses_local_and_roaming_profile_folders(self):
        local = self.root / "Local"
        roaming = self.root / "Roaming"
        (local / "Microsoft/Edge/User Data").mkdir(parents=True)
        (roaming / "Mozilla/Firefox/Profiles").mkdir(parents=True)
        with patch.dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(roaming)), patch.object(
            live, "sys", SimpleNamespace(platform="win32")
        ), patch.object(live, "LIVE_COOKIES_FILE", self.root / "missing.txt"):
            status = live.get_live_cookies_status()
            self.assertEqual(status["detected_browsers"], ["edge", "firefox"])

    def test_live_playlist_escapes_unicode_and_apostrophe(self):
        clip = self.root / "Cảnh O'Brien.mp4"
        with patch.object(live, "get_media_info", return_value={"has_video": True, "has_audio": False}):
            playlist, has_audio = live._prepare_seamless_playlist([clip], self.root, 160, 90, 30)
        self.assertFalse(has_audio)
        entry = playlist.read_text(encoding="utf-8")
        self.assertTrue(entry.startswith("file 'file:"))
        self.assertIn("Cảnh O'\\''Brien.mp4", entry)

    def test_cache_survives_windows_replace_denied(self):
        dest = self.root / "cache.wav"
        dubber._cache_wav(dest, b"previous")
        source = self.root / "source.wav"
        source.write_bytes(b"new")
        with patch.object(Path, "replace", side_effect=PermissionError):
            dubber._cache_wav(dest, source)
        self.assertEqual(dest.read_bytes(), b"previous")
        self.assertFalse(list(self.root.glob(".tmp_*")))
        dubber._cache_wav(dest, source)
        self.assertEqual(dest.read_bytes(), b"new")
