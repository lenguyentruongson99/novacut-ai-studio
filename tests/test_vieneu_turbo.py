"""Isolated VieNeu Turbo selection and preflight. No model files required."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.ai_creator import local_voice as voice
from app.ai_creator.muse_pool import QueueError
from app.config import venv_executable


class VieNeuTurboTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(voice, "BASE_DIR", self.root))
        self.install = self.root / ".runtime/github/vieneu"
        python = venv_executable(self.install)
        python.parent.mkdir(parents=True)
        python.touch(mode=0o700)  # The worker is mocked. No executable symlink privilege needed.
        lib = "Lib" if os.name == "nt" else "lib/python3.13"
        package = self.install / lib / "site-packages/vieneu"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        self.marker = self.install / ".novacut-v3turbo"
        self.destination = self.root / "voice.wav"

    async def test_only_completed_managed_install_selects_turbo(self):
        self.assertFalse(voice.vieneu_turbo())
        with patch.object(voice, "_voice_command") as command:
            await voice.synthesize_vieneu("Thử giọng.", self.destination)
            self.assertIn('mode="v3nano"', command.await_args.args[0][-1])
        self.marker.touch()
        self.assertTrue(voice.vieneu_turbo())
        (self.install / voice._PENDING).touch()
        self.assertFalse(voice.vieneu_turbo())

    async def test_offline_cpu_with_default_voice_and_stdin(self):
        self.marker.touch()
        line = "Xin chào Việt Nam."
        with patch.object(voice, "_voice_command") as command:
            await voice.synthesize_vieneu(line, self.destination)
        argv, text, destination, *_ = command.await_args.args
        self.assertNotIn(line, str(argv))
        self.assertEqual((text, destination), (line, self.destination))
        engine = Mock()

        def load(**kwargs):
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
            self.assertEqual(os.environ["HF_HUB_DISABLE_TELEMETRY"], "1")
            self.assertEqual(kwargs, {"mode": "v3turbo", "device": "cpu", "threads": 2})
            return engine

        stdin = SimpleNamespace(buffer=io.BytesIO((line + "\n").encode()))
        with (patch.dict(os.environ, HF_HUB_OFFLINE="0"), patch.object(sys, "stdin", stdin),
              patch.dict(sys.modules, {"vieneu": SimpleNamespace(Vieneu=load)})):
            exec(argv[-1], {})
        engine.infer.assert_called_once_with(line)
        engine.save.assert_called_once_with(engine.infer.return_value, "voice.wav")

    async def test_unreadable_preflight_stops_without_fallback(self):
        self.marker.touch()
        with (patch.object(voice, "_voice_command") as command,
              patch("app.ai_creator.film_dub._read_voice", side_effect=ValueError("silent")),
              self.assertRaisesRegex(QueueError, "Turbo")):
            await voice.prepare_vieneu()
        command.assert_awaited_once()
