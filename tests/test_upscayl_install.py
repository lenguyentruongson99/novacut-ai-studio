"""Only small inert fake assets are used here. Never launch an image processor."""
import hashlib
import os
import stat
import tempfile
import unittest
import warnings
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from app.ai_creator import github_images, upscayl_install as installer
from app.ai_creator.muse_pool import QueueError


class UpscaylInstallTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = self.base / ".runtime/github/upscayl"
        self.archive = self.base / "upscayl.zip"
        self.events = []
        self.data = {rel: rel.encode() for rel in installer._ASSETS}
        self.members = {}
        pins = {}
        for rel, (member, _, _) in installer._ASSETS.items():
            data = self.data[rel]
            self.members[rel] = "upscayl-main/resources/" + member
            pins[rel] = (member, len(data), hashlib.sha256(data).hexdigest())
        stack.enter_context(patch.object(installer, "_ASSETS", pins))
        stack.enter_context(patch.object(installer, "BASE_DIR", self.base))
        stack.enter_context(patch.object(github_images, "BASE_DIR", self.base))
        stack.enter_context(patch.object(installer.platform, "system", return_value="Darwin"))
        stack.enter_context(patch.object(installer.platform, "machine", return_value="arm64"))
        stack.enter_context(patch.object(installer.platform, "mac_ver", return_value=("12.7", (), "arm64")))

    def make_archive(self, issue="", root="upscayl-main"):
        with zipfile.ZipFile(self.archive, "w") as z:
            z.writestr("../../outside", b"ignore")
            z.writestr(root + "/resources/other", b"ignore")
            for rel, name in self.members.items():
                name = name.replace("upscayl-main", root)
                data = self.data[rel]
                if rel.endswith(".bin"):
                    if issue == "missing":
                        continue
                    if issue == "digest":
                        data = b"x" * len(data)
                    if issue == "size":
                        data += b"x"
                    if issue == "symlink":
                        name = zipfile.ZipInfo(name)
                        name.external_attr = (stat.S_IFLNK | 0o777) << 16
                    if issue == "duplicate":
                        z.writestr(name, data)
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="Duplicate name:")
                    z.writestr(name, data)

    def install(self):
        installer.install(self.archive, lambda pct, message: self.events.append(pct))

    def test_install_only_three_files_and_recheck(self):
        self.make_archive()
        self.install()
        self.assertEqual(self.events[-1], 100)
        self.assertEqual({p.relative_to(self.root).as_posix(): p.read_bytes()
                          for p in self.root.rglob("*") if p.is_file()}, self.data)
        self.assertFalse((self.base / "outside").exists())
        binary = self.root / "bin/upscayl-bin"
        self.assertTrue(os.access(binary, os.X_OK))
        expected = (binary, self.root / "models", "upscayl-standard-4x")
        self.assertEqual(installer.verified_paths(self.base), expected)
        self.install()
        binary.write_bytes(b"x" * binary.stat().st_size)
        self.assertIsNone(installer.verified_paths(self.base))
        with self.assertRaises(QueueError):
            self.install()
        self.assertTrue(binary.read_bytes().startswith(b"x"))

    def test_native_installs_verify_the_binary_and_runtime_libraries(self):
        for system, machine, name in (("Windows", "AMD64", "upscayl-bin.exe"),
                                      ("Linux", "x86_64", "upscayl-bin")):
            with self.subTest(system=system), ExitStack() as stack:
                base = self.base / system
                stack.enter_context(patch.object(installer, "BASE_DIR", base))
                stack.enter_context(patch.object(installer.platform, "system", return_value=system))
                stack.enter_context(patch.object(installer.platform, "machine", return_value=machine))
                pins = {}
                with zipfile.ZipFile(self.archive, "w") as archive:
                    for rel, (member, _, _) in installer._assets().items():
                        data = rel.encode()
                        archive.writestr("upscayl-main/resources/" + member, data)
                        if rel.startswith("bin/"):
                            pins[rel] = (member, len(data), hashlib.sha256(data).hexdigest())
                stack.enter_context(patch.dict(installer._NATIVE_BINARIES, {system: pins}))
                self.install()
                binary, models, _ = installer.verified_paths(base)
                self.assertEqual(binary.name, name)
                self.assertTrue((models / "upscayl-standard-4x.bin").is_file())
                asset = binary.parent / "vcomp140.dll" if system == "Windows" else binary
                asset.write_bytes(b"x" * asset.stat().st_size)
                self.assertIsNone(installer.verified_paths(base))

    def test_no_partial_publication_on_bad_input(self):
        for issue in ["missing", "size", "digest", "symlink", "duplicate", "broken"]:
            with self.subTest(issue=issue):
                self.make_archive(issue)
                if issue == "broken":
                    self.archive.write_bytes(b"not a zip")
                with self.assertRaises(QueueError):
                    self.install()
                self.assertFalse(self.root.exists())
                self.assertFalse(list(self.root.parent.glob(".upscayl-*")))

    def test_pinned_github_archive_name(self):
        pinned = "upscayl-a00d55fee90e0f9435d5eaa86e76700df8199af8"
        self.make_archive(root="upscayl-other")
        with self.assertRaises(QueueError):
            self.install()
        self.make_archive(root=pinned)
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("upscayl-main/resources/mac/bin/upscayl-bin", b"another")
        with self.assertRaises(QueueError):
            self.install()
        self.make_archive(root=pinned)
        self.install()
        self.assertIsNotNone(installer.verified_paths(self.base))

    def test_host_and_path_checks(self):
        with patch.object(installer.platform, "mac_ver", return_value=("12.6.9", (), "x86_64")):
            self.assertFalse(installer.supported())
        with patch.object(installer.platform, "machine", return_value="x86_64"):
            self.assertTrue(installer.supported())
        with patch.object(installer.platform, "system", return_value="Linux"):
            with self.assertRaises(QueueError):
                self.install()
        with self.assertRaises(QueueError):
            self.install()
        self.make_archive()
        self.root.parent.mkdir(parents=True)
        try:
            self.root.symlink_to(self.base, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Windows accounts without symlink privileges can still exercise the guard.
            self.enterContext(patch.object(Path, "is_symlink", autospec=True,
                                           side_effect=lambda path: path == self.root))
        with self.assertRaises(QueueError):
            self.install()
        self.assertFalse((self.base / "bin").exists())

    def test_explicit_configuration_wins_over_fallback(self):
        self.make_archive()
        self.install()
        path = self.base / "custom/bin/upscayl-bin"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fake")
        path.chmod(0o700)
        with patch.dict(os.environ, NOVACUT_UPSCAYL_BIN=str(path),
                        NOVACUT_UPSCAYL_MODELS=str(self.root / "models")):
            self.assertEqual(github_images._upscayl_paths()[0], path)
            path.unlink()
            self.assertIsNone(github_images._upscayl_paths())
