"""Validate immutable source trees before installing their dependencies."""
from __future__ import annotations

import hashlib
import stat
import unicodedata
import zipfile
import zlib
from pathlib import Path

import tomllib

from . import github_sources
from .muse_pool import QueueError

# A commit archive has a different root name and compression than the branch
# archive. Pin all relative filenames, byte lengths and content hashes instead.
_TREES = {
    "comfyui": ("master", "0a0199adb0860fa7ea928552029c77038ea929b3d8114bf23a3b2d469a612ce8"),
    "moneyprinter": ("main", "aa18c75a115277b5d61d1d58a4b2b47f767cd975d391eed197d7a0b3ed8996bd"),
}
_RECEIPT = ".novacut-source"
_LIMIT = 256 * 1024**2


def managed(project: str, path: Path) -> bool:
    receipt = path / _RECEIPT
    try:
        return (not path.is_symlink() and not receipt.is_symlink() and receipt.is_file()
                and receipt.stat().st_size == 64 and receipt.read_text(encoding="ascii") == _TREES[project][1])
    except (OSError, ValueError):
        return False


def _unpack(project: str, archive: zipfile.ZipFile, target: Path) -> str:
    meta = github_sources.MANIFEST[project]
    repo = meta["repo"].split("/")[-1]
    entries = archive.infolist()
    if not 0 < len(entries) <= 4096 or sum(entry.file_size for entry in entries) > _LIMIT:
        raise ValueError
    root = entries[0].filename
    if (archive.comment != meta["commit"].encode("ascii")
            or root not in (f"{repo}-{_TREES[project][0]}/", f"{repo}-{meta['commit']}/")):
        raise ValueError
    seen = set()
    tree = hashlib.sha256()
    for entry in sorted(entries, key=lambda e: e.filename):
        if (not entry.filename.startswith(root) or entry.orig_filename != entry.filename
                or entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError
        directory = entry.is_dir()
        # GitHub stores most entries with DOS attributes only (Unix mode 0).
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if (kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or (entry.external_attr & 0x10 and not directory) or (directory and entry.file_size)):
            raise ValueError
        name = entry.filename[len(root):].removesuffix("/")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen:
            raise ValueError
        seen.add(key)
        if entry.filename == root:
            continue
        parts = name.split("/")
        if (any(p in ("", ".", "..") for p in parts) or "\\" in name or ":" in name
                or parts[0].casefold() in {".venv", _RECEIPT, "config.toml"}):
            raise ValueError
        if directory:
            continue  # Create only directories needed by the authenticated files.
        path = target.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        data_hash = hashlib.sha256()
        with archive.open(entry) as source, path.open("xb") as dest:
            while chunk := source.read(256 * 1024):
                data_hash.update(chunk)
                dest.write(chunk)
            if dest.tell() != entry.file_size:
                raise ValueError
        name_bytes = name.encode("utf-8")
        tree.update(len(name_bytes).to_bytes(4, "big"))
        tree.update(name_bytes)
        tree.update(entry.file_size.to_bytes(8, "big"))
        tree.update(data_hash.digest())
    return tree.hexdigest()


def _moneyprinter_settings(target: Path) -> None:
    raw = (target / "config.example.toml").read_text(encoding="utf-8-sig")
    raw = raw.replace('listen_host = "0.0.0.0"', 'listen_host = "127.0.0.1"', 1)
    settings = tomllib.loads(raw)
    app = settings["app"]
    if (settings["listen_host"] != "127.0.0.1" or settings["listen_port"] != 8080
            or app["upload_post_enabled"] is not False or app["upload_post_auto_upload"] is not False):
        raise ValueError
    for section in settings.values():
        if isinstance(section, dict):
            for name, value in section.items():
                if value and any(word in name.lower() for word in ("key", "token", "password", "secret")):
                    raise ValueError
    with (target / "config.toml").open("x", encoding="utf-8") as config:
        config.write(raw)


def unpack(project: str, target: Path) -> None:
    """Write only to fresh private staging. Never run code from a ZIP."""
    try:
        source = github_sources.archive_path(project)
        if (project not in _TREES or source.is_symlink() or source.parent.is_symlink()
                or not source.is_file() or not 0 < source.stat().st_size <= _LIMIT):
            raise ValueError
        with zipfile.ZipFile(source) as archive:
            digest = _unpack(project, archive, target)
        if digest != _TREES[project][1]:
            raise ValueError
        if project == "moneyprinter":
            _moneyprinter_settings(target)
        (target / _RECEIPT).write_text(digest, encoding="ascii")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        raise QueueError("Không xác minh được ZIP GitHub. Kiểm tra đúng phiên bản và dung lượng đĩa.") from None
