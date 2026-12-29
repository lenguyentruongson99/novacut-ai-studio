"""Offline one-click narration with a fixture CLI and no installed speech models."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.ai_creator import film_dub, local_voice
from app.ai_creator.muse_pool import QueueError
from app.config import venv_executable

# Runs as a subprocess so the input boundary and WAV validation are tested too.
_PIPER = """
import json, struct, sys, wave
from pathlib import Path
model = Path(sys.argv[2])
assert sys.argv[1:] == ["-m", str(model), "-f", "voice.wav"]
line = sys.stdin.buffer.read().decode("utf-8").rstrip("\\n")
model.with_suffix(".log").write_text(json.dumps([line, sys.argv[2]]))
with wave.open("voice.wav", "wb") as output:
    output.setparams((1, 2, 22050, 0, "NONE", "PCM"))
    output.writeframes(struct.pack("<h", 0 if model.read_bytes() == b"silent" else 5000) * 2205)
"""


class PiperVoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Giọng đọc ")))
        self.enterContext(patch.object(local_voice, "BASE_DIR", self.root))
        self.enterContext(patch.dict(os.environ, {}))
        for name in ("NOVACUT_PIPER_BIN", "NOVACUT_PIPER_MODEL"):
            os.environ.pop(name, None)
        self.install = self.root / ".runtime/github/piper"
        self.bin = venv_executable(self.install, "piper")
        self.model = self.install / "voices/vi_VN-vais1000-medium.onnx"
        self.cfg = self.model.with_suffix(".onnx.json")
        for folder in (self.bin.parent, self.model.parent):
            folder.mkdir(parents=True)
        self.bin.write_text(_PIPER, encoding="utf-8")
        self.bin.chmod(0o700)

        # The fixture is a Python script, even when named piper.exe. Run it in a
        # real subprocess without depending on shebangs, shell quoting or links.
        run = local_voice._voice_command

        async def run_fixture(command, *args):
            if command[0] == str(self.bin):
                command = [sys.executable, "-I", *command]
            await run(command, *args)

        self.enterContext(patch.object(local_voice, "_voice_command", new=run_fixture))
        self.model.write_bytes(b"fixture")
        self.cfg.write_text('{"language":{"code":"vi_VN"}}')

    async def test_preflight_and_scene_use_offline_voice_with_literal_stdin(self):
        self.assertIn("piper", local_voice.available_voices())
        await local_voice.prepare_piper()
        log = self.model.with_suffix(".log")
        self.assertEqual(json.loads(log.read_text()), ["Xin chào.", str(self.model)])
        line = "-m Việt Nam $HOME; tiếng Việt 'dễ đọc'!"
        with patch("app.tts_studio.synthesize_phrase") as edge:
            audio, rate = await film_dub._record(line, "piper", self.root, "not-used")
            edge.assert_not_awaited()
        self.assertEqual((len(audio), rate), (2205, 22050))
        self.assertEqual(json.loads(log.read_text()), [line, str(self.model)])
        self.assertFalse(list(self.root.glob(".voice-*")))

    async def test_require_config_success_and_nonempty_audio(self):
        self.cfg.unlink()
        self.assertNotIn("piper", local_voice.available_voices())
        with self.assertRaisesRegex(QueueError, "Piper"):
            await local_voice.prepare_piper()
        self.cfg.write_text("{}")
        self.model.write_bytes(b"silent")
        with self.assertRaisesRegex(QueueError, "Piper"):
            await local_voice.prepare_piper()
        self.bin.write_text('raise SystemExit("private upstream message")\n', encoding="utf-8")
        with self.assertRaises(QueueError) as caught:
            await local_voice.prepare_piper()
        self.assertNotIn("private upstream message", str(caught.exception))

    async def test_config_can_override_local_binary_and_model_without_fallback(self):
        self.bin = self.bin.rename(self.root / "bin riêng")
        model = self.model.rename(self.root / "voice.onnx")
        self.cfg.rename(model.with_suffix(".onnx.json"))
        (self.root / ".env").write_text('NOVACUT_PIPER_BIN="bin riêng"\nNOVACUT_PIPER_MODEL=voice.onnx\n', encoding="utf-8")
        self.assertEqual(local_voice._piper_settings(), ([str(self.bin)], model))
        await local_voice.prepare_piper()
        os.environ["NOVACUT_PIPER_BIN"] = "does-not-exist"
        self.assertNotIn("piper", local_voice.available_voices())
        with self.assertRaisesRegex(QueueError, "Piper"):
            await local_voice.prepare_piper()

    async def test_timeout_cleans_only_workdir_and_preserves_previous_audio(self):
        target = self.root / "voice.wav"
        target.write_bytes(b"keep")
        with self.assertRaisesRegex(QueueError, "Piper"):
            await local_voice._voice_command(
                [sys.executable, "-c", "import time;time.sleep(60)"], "Xin chào", target, "Piper", .1
            )
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertFalse(list(self.root.glob(".voice-*")))

    async def test_isolated_python_installs_do_not_need_global_modules(self):
        self.bin.unlink()
        for name, module in (("piper", "piper_tts"), ("vieneu", "vieneu")):
            folder = self.root / ".runtime/github" / name
            python = venv_executable(folder)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch(mode=0o700)
            lib = "Lib" if os.name == "nt" else "lib/python3.12"
            package = folder / lib / "site-packages" / module
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("")
        utf8 = ["-X", "utf8"] if os.name == "nt" else []
        self.assertEqual(local_voice._piper_settings()[0], [
            str(venv_executable(self.install)), "-I", *utf8, "-m", "piper_tts"
        ])
        self.assertIn("vieneu", local_voice.available_voices())
        with patch.object(local_voice, "_voice_command") as command:
            await local_voice.prepare_vieneu()
            await local_voice.synthesize_vieneu("Cánh cửa mở ra.", self.root / "speech.wav")
            self.assertEqual(command.await_count, 2)
            args = command.await_args.args
            self.assertEqual(Path(args[0][0]), venv_executable(self.install.parent / "vieneu"))
            self.assertEqual(args[1], "Cánh cửa mở ra.")
            self.assertNotIn(args[1], str(args[0]))
