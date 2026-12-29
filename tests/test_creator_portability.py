"""Offline platform checks. Never open a real desktop application or touch a user's drafts."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from app import capcut_bridge as capcut
from app.ai_creator import github_setup as setup
from app.ai_creator import local_voice, upscayl_install


def executable(file: Path) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    file.chmod(0o700)
    return file


class CreatorPortabilityTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Máy dựng & phim "))).resolve()
        self.tools = self.base / ".runtime/github"
        self.exports = self.base / "exports"
        self.exports.mkdir()
        self.enterContext(patch.object(setup, "BASE_DIR", self.base))
        self.enterContext(patch.object(local_voice, "BASE_DIR", self.base))
        self.enterContext(patch.object(capcut, "CAPCUT_EXPORTS_DIR", self.exports))
        self.enterContext(patch.dict(os.environ, {
            "LOCALAPPDATA": str(self.base), "ProgramFiles": str(self.base),
            "NOVACUT_PIPER_MODEL": "", "NOVACUT_PIPER_BIN": "",
        }))

    @patch.object(sys, "platform", "win32")
    def test_windows_managed_programs(self):
        uv = executable(self.base / ".runtime/bin/uv.exe")
        self.assertEqual(setup._tool("uv"), str(uv))
        for project, name in (("webui", "open-webui"), ("iopaint", "iopaint")):
            exe = executable(self.tools / project / "Scripts" / f"{name}.exe")
            self.assertTrue(setup.installed(project))
            self.assertEqual(setup._command(project)[0][0], str(exe))
        source = self.base / "ComfyUI"
        python = executable(source / ".venv/Scripts/python.exe")
        (source / "main.py").touch()
        with patch.dict(os.environ, NOVACUT_COMFYUI_DIR=str(source)):
            self.assertTrue(setup.installed("comfyui"))
            self.assertEqual(setup._command("comfyui")[0][0], str(python))

    @patch.object(sys, "platform", "win32")
    def test_windows_voice_installations(self):
        for name in ("vieneu", "piper"):
            folder = self.tools / name
            python = executable(folder / "Scripts/python.exe")
            module = folder / "Lib/site-packages" / name
            module.mkdir(parents=True)
            (module / "__init__.py").touch()
            self.assertEqual(local_voice._isolated_python(name, name), python)
        model = self.tools / "piper/voices" / local_voice._PIPER_MODEL
        model.parent.mkdir()
        model.write_bytes(b"fake")
        model.with_suffix(".onnx.json").write_bytes(b"{}")
        self.assertEqual(local_voice._piper_settings()[0][-2:], ["-m", "piper"])
        cli = executable(self.tools / "piper/Scripts/piper.exe")
        self.assertEqual(local_voice._piper_settings(), ([str(cli)], model))

    @patch.object(sys, "platform", "win32")
    def test_windows_child_keeps_system_paths_without_api_keys(self):
        with patch.dict(os.environ, SYSTEMROOT="C:/Windows", TEMP=str(self.base), NOVACUT_MONEYPRINTER_KEY="secret"):
            env = setup._child_env()
            self.assertEqual(env["SYSTEMROOT"], "C:/Windows")
            self.assertEqual(env["TEMP"], str(self.base))
            self.assertEqual(env["LOCALAPPDATA"], str(self.base))
            self.assertNotIn("NOVACUT_MONEYPRINTER_KEY", env)

    @patch.object(sys, "platform", "win32")
    def test_windows_remotion_bypasses_shell_and_rejects_escaping_entry(self):
        node = executable(self.base / ".runtime/bin/node.exe")
        root = self.tools / "remotion"
        package = root / "node_modules/@remotion/cli"
        package.mkdir(parents=True)
        cli = package / "remotion-cli.js"
        cli.touch()
        manifest = package / "package.json"
        manifest.write_text(json.dumps({"bin": {"remotion": cli.name}}), encoding="utf-8")
        self.assertEqual(setup._remotion_command(root), [str(node), str(cli)])
        (package.parent / "other.js").touch()
        manifest.write_text(json.dumps({"bin": "../other.js"}), encoding="utf-8")
        self.assertIsNone(setup._remotion_command(root))

    def test_npm_wheel_finds_the_real_cli(self):
        for name, prefix in (("bin/npm", "lib"), ("npm.cmd", "")):
            npm = executable(self.base / name)
            cli = executable(self.base / prefix / "node_modules/npm/bin/npm-cli.js")
            self.assertEqual(setup._npm_command(str(npm), "node"), ["node", str(cli)])

    def test_upscayl_selects_x64_binary_and_required_libraries(self):
        for system, machine, expected in (
            ("Windows", "AMD64", {"win/bin/upscayl-bin.exe", "win/bin/vcomp140.dll"}),
            ("Linux", "x86_64", {"linux/bin/upscayl-bin"}),
        ):
            with self.subTest(system=system), patch.object(upscayl_install.platform, "system", return_value=system):
                with patch.object(upscayl_install.platform, "machine", return_value=machine):
                    self.assertTrue(upscayl_install.supported())
                    assets = upscayl_install._assets()
                    self.assertIn(upscayl_install._binary_name(), assets)
                    self.assertEqual({v[0] for k, v in assets.items() if k.startswith("bin/")}, expected)
                with patch.object(upscayl_install.platform, "machine", return_value="aarch64"):
                    self.assertFalse(upscayl_install.supported())

    @patch.object(sys, "platform", "win32")
    def test_windows_reads_drafts_and_launches_exe_without_modifying_desktop_index(self):
        exe = self.base / "CapCut/Apps/CapCut.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        root = self.base / "CapCut/User Data/Projects/com.lveditor.draft"
        self.assertEqual(capcut._draft_root(), self.exports)
        self.assertFalse(root.exists())
        draft = root / "Phim thử"
        draft.mkdir(parents=True)
        (draft / "draft_content.json").write_text('{"duration": 2000000}', encoding="utf-8")
        self.assertEqual(capcut.list_local_capcut_drafts()["drafts"][0]["duration_sec"], 2.0)
        with patch.object(capcut.subprocess, "Popen") as popen:
            self.assertFalse(capcut._can_index(root))
            capcut.open_capcut_app()
            popen.assert_called_once_with([str(exe)])

    @patch.object(sys, "platform", "linux")
    def test_linux_editor_uses_browser_and_local_exports(self):
        with patch.object(capcut, "open_browser") as browser, patch.object(capcut.subprocess, "Popen") as popen:
            self.assertEqual(capcut._draft_root(), self.exports)
            self.assertEqual(capcut.open_capcut_app()["mode"], "web_editor")
            browser.assert_called_once_with("https://www.capcut.com/editor")
            popen.assert_not_called()

    def test_capcut_preserves_unknown_index_and_offline_projects(self):
        root = self.base / "profile"
        draft = root / "new"
        draft.mkdir(parents=True)
        index = root / "root_meta_info.json"
        index.write_bytes(b"unknown-format")
        video = draft / "clip.mp4"
        video.touch()
        with patch.object(capcut, "_can_index", return_value=True):
            args = (root, draft, "id", 1000000, 640, 360, video, None, 0, False)
            self.assertFalse(capcut._write_native_capcut_v9_sidecars(*args))
            self.assertEqual(index.read_bytes(), b"unknown-format")
            old = {"draft_name": "old", "draft_fold_path": str(root / "offline")}
            index.write_text(json.dumps({"all_draft_store": [old]}), encoding="utf-8")
            self.assertTrue(capcut._write_native_capcut_v9_sidecars(*args))
            records = json.loads(index.read_text(encoding="utf-8"))["all_draft_store"]
            self.assertEqual(records[0]["draft_name"], draft.name)
            self.assertEqual(records[1:], [old])
