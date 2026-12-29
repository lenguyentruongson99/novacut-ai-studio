"""Managed source installs use fake dependency commands and tiny local ZIPs."""
import asyncio
import hashlib
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import tomllib

from app.ai_creator import github_checkout, github_setup, github_sources
from app.ai_creator.muse_pool import QueueError
from app.config import venv_executable


class CheckoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / ".runtime/github"
        (self.root / "sources").mkdir(parents=True)
        self.enterContext(patch.object(github_sources, "SOURCES", self.root / "sources"))
        self.enterContext(patch.object(github_setup, "BASE_DIR", self.base))
        self.uv = str(self.base / ("uv.exe" if os.name == "nt" else "uv"))
        self.enterContext(patch.object(github_setup, "_tool", return_value=self.uv))
        self.enterContext(patch.dict(os.environ, NOVACUT_COMFYUI_DIR="", NOVACUT_MPT_DIR=""))
        self.enterContext(patch.dict(github_checkout._TREES))
        self.progress = Mock()

    @staticmethod
    def files(project):
        files = {"requirements.txt": b"dummy==1", "README.md": b"title"}
        if project == "comfyui":
            files["main.py"] = b"# inert"
        else:
            files["app/asgi.py"] = b"# inert"
            files["requirements-security.txt"] = b"pillow>=13"
            files["config.example.toml"] = (
                b'listen_host = "0.0.0.0"\nlisten_port = 8080\n[app]\napi_key = ""\n'
                b'upload_post_enabled = false\nupload_post_auto_upload = false\n'
            )
        return files

    def archive(self, project="comfyui", *, commit=False, update=None, bad=None, link=None, prefix=None):
        files = self.files(project)
        if update:
            files.update(update)
        meta = github_sources.MANIFEST[project]
        branch = github_checkout._TREES[project][0]
        ref = meta["commit"] if commit else branch
        root = prefix or meta["repo"].split("/")[-1] + "-" + ref + "/"
        content = bytearray()
        for name, data in sorted(files.items()):
            content += len(name.encode()).to_bytes(4, "big") + name.encode()
            content += len(data).to_bytes(8, "big") + hashlib.sha256(data).digest()
        github_checkout._TREES[project] = (branch, hashlib.sha256(content).hexdigest())
        if bad:
            files.update(bad)
        with zipfile.ZipFile(github_sources.archive_path(project), "w") as archive:
            archive.comment = meta["commit"].encode("ascii")
            archive.writestr(root, b"")
            for name, data in reversed(list(files.items())):
                entry = zipfile.ZipInfo(root + name)
                if name == link:
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(entry, data)

    async def fake_uv(self, argv, cwd, step):
        self.assertEqual(argv[:2], [self.uv, "--no-config"])
        self.assertTrue(cwd.is_relative_to(self.root))
        if "venv" in argv:
            self.assertIn("--relocatable", argv)
            self.assertIn("3.12", argv)
            python = venv_executable(Path(argv[-1]))
            python.parent.mkdir(parents=True)
            python.touch(mode=0o700)
        else:
            self.assertEqual(argv[-2:], ["-r", "requirements.txt"])
            self.assertEqual(argv[argv.index("--python") + 1], str(venv_executable(cwd / ".venv")))

    async def test_branch_and_commit_roots_work_in_private_environments(self):
        with patch.object(github_setup, "_run", side_effect=self.fake_uv) as run:
            for project in ("comfyui", "moneyprinter"):
                self.archive(project, commit=project == "moneyprinter")
                self.assertTrue(github_setup.can_install(project))
                await github_setup.install(project, self.progress)
                self.assertEqual(github_setup.source_dir(project), self.root / project)
                self.assertFalse(github_setup.can_install(project))
                self.assertTrue(github_setup.installed(project))
                self.assertTrue(github_setup.can_start(project))
            self.assertIn("requirements-security.txt", run.call_args.args[0])
            config = tomllib.loads((self.root / "moneyprinter/config.toml").read_text())
            self.assertEqual(config["listen_host"], "127.0.0.1")
            self.assertFalse(config["app"]["upload_post_auto_upload"])
            self.assertFalse(config["app"]["upload_post_enabled"])
            self.assertFalse(config["app"]["api_key"])

    async def test_no_install_for_rewritten_or_unsafe_archive(self):
        examples = [
            {"bad": {"main.py": b"changed"}},
            {"bad": {"unexpected.py": b""}},
            {"bad": {"../escape.py": b""}},
            {"bad": {"a//file": b""}},
            {"bad": {"A\\B": b""}},
            {"bad": {"MAIN.PY": b""}},
            {"link": "main.py"},
            {"prefix": "ComfyUI-unpinned/"},
        ]
        with patch.object(github_setup, "_run") as run:
            for sample in examples:
                self.archive(**sample)
                with self.assertRaises(QueueError):
                    await github_setup.install("comfyui", self.progress)
                self.assertEqual(list(self.root.iterdir()), [self.root / "sources"])
            run.assert_not_called()

    async def test_rejects_auto_upload_or_filled_keys_even_in_pinned_config(self):
        example = self.files("moneyprinter")["config.example.toml"]
        with patch.object(github_setup, "_run") as run:
            for changed in (example.replace(b"false", b"true"), example.replace(b'""', b'"example"')):
                self.archive("moneyprinter", update={"config.example.toml": changed})
                with self.assertRaises(QueueError):
                    await github_setup.install("moneyprinter", self.progress)
            run.assert_not_called()

    async def test_env_and_existing_source_always_win(self):
        self.archive()
        settings = self.base / ".env"
        settings.write_text(f"NOVACUT_COMFYUI_DIR={self.base / 'missing'}\n", encoding="utf-8")
        with patch.object(github_setup, "_run") as run:
            self.assertFalse(github_setup.can_install("comfyui"))
            with self.assertRaises(QueueError):
                await github_setup.install("comfyui", self.progress)
            settings.unlink()
            user = self.root / "comfyui"
            user.mkdir()
            data = user / "main.py"
            data.write_text("personal")
            self.assertIsNone(github_setup.source_dir("comfyui"))
            with self.assertRaises(QueueError):
                await github_setup.install("comfyui", self.progress)
            self.assertEqual(data.read_text(), "personal")
            run.assert_not_called()

    async def test_dependency_failure_and_cancel_leave_clean_retry(self):
        self.archive()
        for error in (QueueError("dependency"), asyncio.CancelledError()):
            with patch.object(github_setup, "_run", side_effect=error), self.assertRaises(type(error)):
                await github_setup.install("comfyui", self.progress)
            self.assertEqual(list(self.root.iterdir()), [self.root / "sources"])
        with patch.object(github_setup, "_run", side_effect=self.fake_uv):
            await github_setup.install("comfyui", self.progress)
            self.assertTrue(github_setup.installed("comfyui"))
