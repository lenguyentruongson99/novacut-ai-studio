"""Source snapshots from the original projects, separate from installed runtimes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import tempfile
import zipfile
import zlib
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import aiofiles
import httpx

from ..config import BASE_DIR
from .muse_pool import MIN_FREE_BYTES, QueueError

SOURCES = BASE_DIR / ".runtime/github/sources"
MANIFEST = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
MAX_BYTES = 1024**3


def archive_path(project: str) -> Path:
    if project not in MANIFEST:
        raise QueueError("Không có dự án này trong NovaCut.", 404)
    return SOURCES / f"{project}.zip"


def _verify(project: str, path: Path) -> None:
    # A branch ZIP and the ZIP for its commit have different top-level directories.
    expected = MANIFEST[project]
    prefix = expected["repo"].split("/")[-1] + "-"
    try:
        if not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= MAX_BYTES:
            # The original branch archives were fully checked at pinning time.
            # GitHub repacks the same commit under another directory for /zip/<sha>.
            with path.open("rb") as raw:
                if hashlib.file_digest(raw, "sha256").hexdigest() == expected.get("snapshot_sha256"):
                    return
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                root = entries[0].filename.split("/")[0] + "/"
                if (archive.comment == expected["commit"].encode("ascii")
                        and root.startswith(prefix) and root + "README.md" in archive.NameToInfo
                        and len(entries) < 100_000 and sum(e.file_size for e in entries) <= 4 * MAX_BYTES
                        and all(e.filename.startswith(root) and ".." not in e.filename.split("/")
                                and "\\" not in e.filename and not e.flag_bits & 1 for e in entries)
                        and archive.testzip() is None):
                    return
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError, IndexError, EOFError, zlib.error):
        pass
    raise QueueError("Tệp ZIP bị hỏng hoặc không đúng phiên bản GitHub.")


@lru_cache(maxsize=32)
def _verified(project: str, path: Path, mtime_ns: int, size: int) -> bool:
    try:
        _verify(project, path)
        return True
    except QueueError:
        return False


def present(project: str) -> bool:
    path = archive_path(project)
    try:
        stat = path.lstat()
        return _verified(project, path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return False


async def _fetch(client: httpx.AsyncClient, project: str, progress: Callable[[str], None]) -> None:
    path = archive_path(project)
    meta = MANIFEST[project]
    # Use the immutable commit and the codeload endpoint, never a URL supplied by the client.
    url = f"https://codeload.github.com/{meta['repo']}/zip/{meta['commit']}"
    if path.exists() or path.is_symlink():
        raise QueueError(f"Đã có {path.name} khác phiên bản hoặc bị hỏng. Đổi tên tệp này trước khi tải lại.")
    if shutil.disk_usage(SOURCES).free < MIN_FREE_BYTES + MAX_BYTES:
        raise QueueError("Cần ít nhất 2 GiB trống để tải mã nguồn.", 507)
    with tempfile.TemporaryDirectory(dir=SOURCES) as stage:
        target = Path(stage) / "archive.part"
        size = 0
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise QueueError(f"GitHub trả về lỗi {response.status_code} khi tải {meta['repo']}.")
            async with aiofiles.open(target, "xb") as handle:
                async for chunk in response.aiter_bytes(256 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise QueueError("Tệp mã nguồn vượt quá giới hạn 1 GiB.")
                    await handle.write(chunk)
                    progress(f"{size / 1024**2:.1f} MiB")
        progress("Đang kiểm tra tệp ZIP")
        await asyncio.to_thread(_verify, project, target)
        path.hardlink_to(target)  # atomic, and never clobber an existing file


async def download(project: str, progress: Callable[[int, str], None]) -> None:
    projects = list(MANIFEST) if project == "all" else [project]
    try:
        if SOURCES.is_symlink() or SOURCES.parent.is_symlink():
            raise QueueError("Thư mục mã nguồn phải nằm trong NovaCut.")
        SOURCES.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=False) as client:
            for i, key in enumerate(projects):
                if await asyncio.to_thread(present, key):
                    continue
                label = f"{i + 1}/{len(projects)} · {MANIFEST[key]['repo']}"

                def update(detail, name=label, percent=100 * i // len(projects)):
                    progress(percent, f"{name} · {detail}")

                update("Đang tải…")
                await _fetch(client, key, update)
        progress(100, "Đã lưu mã nguồn trong .runtime/github/sources.")
    except httpx.HTTPError:
        raise QueueError("Không tải được mã nguồn. Kiểm tra kết nối GitHub rồi thử lại.") from None
    except OSError:
        raise QueueError("Không ghi được tệp ZIP. Kiểm tra thư mục .runtime/github/sources và dung lượng.") from None
