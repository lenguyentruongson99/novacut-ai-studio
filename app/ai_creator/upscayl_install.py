"""Install only the pinned Upscayl resources for the current operating system."""
from __future__ import annotations

import hashlib
import os
import platform
import stat
import tempfile
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path

from ..config import BASE_DIR
from .muse_pool import QueueError

# The original main archive and the pinned GitHub archive differ in root name.
_ROOTS = ("upscayl-main", "upscayl-a00d55fee90e0f9435d5eaa86e76700df8199af8")
# Never use an archive-provided destination path, permissions or checksum.
_MODEL = "upscayl-standard-4x"
_ASSETS = {
    "bin/upscayl-bin": ("mac/bin/upscayl-bin", 28_799_752,
                        "6cd3485f42e7561305670d7a7134c8364070c8c5b51effb766801f3734ddcd25"),
    f"models/{_MODEL}.param": (f"models/{_MODEL}.param", 116_029,
                              "35330ececcea33b6c397a72548e788d5d53becee4734c50b7fada36e89f10a86"),
    f"models/{_MODEL}.bin": (f"models/{_MODEL}.bin", 33_424_520,
                            "713ee713b0353afaa27976f0563a64a5043bd70b9bd8936c2e26e25ebcdbcddf"),
}


# Same pinned source archive as macOS. The Windows release binary needs
# vcomp140.dll, not the development runtime included alongside it.
_NATIVE_BINARIES = {
    "Windows": {
        "bin/upscayl-bin.exe": ("win/bin/upscayl-bin.exe", 6_467_072,
                                "704fd622984220c8c646a8dff4c7eba1cc62fbb8c47383996f38571f76b73fbf"),
        "bin/vcomp140.dll": ("win/bin/vcomp140.dll", 196_688,
                             "d49b394de1154176b39611c37c669ebff50aa5a818dbd5ff3d2214a299368ddd"),
    },
    "Linux": {
        "bin/upscayl-bin": ("linux/bin/upscayl-bin", 11_628_504,
                            "a7aad1d831d1130762101be3cba8cefe2ceb2d1d010cce4d876cfc022226dab4"),
    },
}


def _assets() -> dict[str, tuple[str, int, str]]:
    binaries = _NATIVE_BINARIES.get(platform.system())
    if not binaries:
        return _ASSETS
    return {**binaries, **{rel: entry for rel, entry in _ASSETS.items() if rel.startswith("models/")}}


def _binary_name() -> str:
    return "bin/upscayl-bin.exe" if platform.system() == "Windows" else "bin/upscayl-bin"


def supported() -> bool:
    """The archive has x64 PE/ELF binaries and a universal macOS 12.7+ binary."""
    if platform.system() in _NATIVE_BINARIES:
        return platform.machine().lower() in ("amd64", "x86_64")
    if platform.system() != "Darwin" or platform.machine() not in ("arm64", "x86_64"):
        return False
    try:
        return tuple(map(int, platform.mac_ver()[0].split(".")[:2])) >= (12, 7)
    except ValueError:
        return False


def _destination(base: Path) -> Path:
    root = base / ".runtime/github/upscayl"
    if any(p.is_symlink() for p in (root.parent.parent, root.parent, root)):
        raise QueueError("Thư mục cài Upscayl không được là liên kết tượng trưng.")
    return root


def verified_paths(base: Path) -> tuple[Path, Path, str] | None:
    """Recheck the bundled files before using them as a fallback to the app."""
    if not supported():
        return None
    try:
        root = _destination(base)
        for rel, (_, size, digest) in _assets().items():
            path = root / rel
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                return None
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    return None
        binary = root / _binary_name()
        if os.access(binary, os.X_OK):
            return binary, root / "models", _MODEL
    except (OSError, QueueError):
        return None
    return None


def _extract(archive: Path, stage: Path, progress: Callable[[int, str], None]) -> None:
    with zipfile.ZipFile(archive) as source:
        roots = {name.partition("/")[0] for name in source.namelist()}.intersection(_ROOTS)
        if len(roots) != 1:
            raise QueueError("Thư mục gốc trong ZIP không khớp với phiên bản Upscayl đã kiểm tra.")
        prefix = roots.pop() + "/resources/"
        assets = _assets()
        for n, (rel, (member, size, expected)) in enumerate(assets.items()):
            progress(10 + n * 90 // len(assets), f"Đang kiểm tra {Path(rel).name}.")
            entries = [item for item in source.infolist() if item.filename == prefix + member]
            if (len(entries) != 1 or entries[0].file_size != size
                    or stat.S_IFMT(entries[0].external_attr >> 16) not in (0, stat.S_IFREG)):
                raise QueueError("Tệp trong ZIP không khớp với phiên bản Upscayl đã kiểm tra.")
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with source.open(entries[0]) as src, target.open("xb") as out:
                while chunk := src.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            if digest.hexdigest() != expected:
                raise QueueError("Mã SHA-256 của tệp Upscayl không khớp. Đã dừng cài đặt.")
    (stage / _binary_name()).chmod(0o700)


def install(archive: Path, progress: Callable[[int, str], None]) -> None:
    if not supported():
        raise QueueError("Bản Upscayl đi kèm hỗ trợ Windows x64, Linux x64 và macOS 12.7 trở lên trên Intel hoặc Apple Silicon.")
    try:
        root = _destination(BASE_DIR)
        if root.exists():
            if not verified_paths(BASE_DIR):
                raise QueueError("Thư mục Upscayl đã có dữ liệu khác. Hãy kiểm tra trước khi cài lại.")
        else:
            if archive.is_symlink() or not archive.is_file():
                raise QueueError("Hãy tải mã nguồn Upscayl trước khi cài.")
            root.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".upscayl-", dir=root.parent) as work:
                stage = Path(work) / "upscayl"
                _extract(archive, stage, progress)
                stage.rename(root)
        progress(100, "Đã kiểm tra và cài Upscayl cùng mô hình 4×.")
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, ValueError):
        raise QueueError("Không đọc được ZIP của Upscayl. Hãy kiểm tra lại tệp đã tải.") from None
    except OSError:
        raise QueueError("Không cài được Upscayl. Kiểm tra quyền ghi và dung lượng trống.") from None
