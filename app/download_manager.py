from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import time
import uuid
from typing import Optional

from .config import DOWNLOADS_DIR
from .downloader import detect_platform_name, download_universal_media, extract_url
from .schemas import CookieBrowserType, DirectDownloadRequest, DownloadItemStatus, DownloadQualityType
from .storage_manager import save_to_output_folder


class UniversalDownloadManager:
    def __init__(self) -> None:
        self.items: dict[str, DownloadItemStatus] = {}
        self._sem = asyncio.Semaphore(2)
        self._load_existing()

    def _dl_dir(self, dl_id: str) -> Path:
        d = DOWNLOADS_DIR / dl_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(self, item: DownloadItemStatus) -> None:
        (self._dl_dir(item.dl_id) / "dl.json").write_text(item.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing(self) -> None:
        for jf in sorted(DOWNLOADS_DIR.glob("*/dl.json"), reverse=True)[:35]:
            try:
                it = DownloadItemStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                if it.status in ("queued", "running"):
                    it.status = "failed"
                    it.error = "Bị gián đoạn khi khởi động lại máy chủ."
                self.items[it.dl_id] = it
            except Exception:
                continue

    def list_items(self) -> list[DownloadItemStatus]:
        return sorted(self.items.values(), key=lambda x: x.dl_id, reverse=True)[:30]

    def get_item(self, dl_id: str) -> Optional[DownloadItemStatus]:
        return self.items.get(dl_id)

    def delete_item(self, dl_id: str, delete_saved_file: bool = True) -> bool:
        it = self.items.pop(dl_id, None)
        d = DOWNLOADS_DIR / dl_id
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        if it and delete_saved_file and it.saved_disk_path:
            try:
                sp = Path(it.saved_disk_path).expanduser().resolve()
                if sp.is_file():
                    sp.unlink(missing_ok=True)
            except Exception:
                pass
        return it is not None or not d.exists()

    def clear_all(self, delete_saved_files: bool = True) -> int:
        ids = list(self.items.keys())
        for dl_id in ids:
            self.delete_item(dl_id, delete_saved_file=delete_saved_files)
        for sub in DOWNLOADS_DIR.iterdir():
            if sub.is_dir():
                shutil.rmtree(sub, ignore_errors=True)
        return len(ids)

    def prune_by_saved_path(self, abs_path: str) -> None:
        target = str(Path(abs_path).expanduser().resolve())
        to_remove = [
            k for k, v in self.items.items()
            if v.saved_disk_path and str(Path(v.saved_disk_path).expanduser().resolve()) == target
        ]
        for k in to_remove:
            self.delete_item(k, delete_saved_file=False)

    def enqueue_downloads(self, req: DirectDownloadRequest) -> list[DownloadItemStatus]:
        created: list[DownloadItemStatus] = []
        for raw_u in req.urls[:20]:
            if not raw_u or not raw_u.strip():
                continue
            try:
                clean_u = extract_url(raw_u)
            except Exception:
                clean_u = raw_u.strip()
            platform = detect_platform_name(clean_u)
            dl_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
            self._dl_dir(dl_id)

            item = DownloadItemStatus(
                dl_id=dl_id,
                status="queued",
                progress=2,
                message=f"Đang chờ tải từ {platform}...",
                url=clean_u,
                platform=platform,
                title=f"[{platform}] {clean_u[:48]}...",
            )
            self.items[dl_id] = item
            self._save(item)
            asyncio.create_task(
                self._run_one(
                    dl_id=dl_id,
                    url=clean_u,
                    quality=req.quality,
                    cookies_browser=req.cookies_browser,
                    clip_start=req.clip_start,
                    clip_end=req.clip_end,
                )
            )
            created.append(item)
        return created

    async def _run_one(
        self,
        dl_id: str,
        url: str,
        quality: DownloadQualityType,
        cookies_browser: CookieBrowserType,
        clip_start: str,
        clip_end: str,
    ) -> None:
        async with self._sem:
            item = self.items[dl_id]
            dest = self._dl_dir(dl_id)
            item.status = "running"
            item.progress = 4
            item.message = f"Đang kết nối {item.platform} và lấy luồng chất lượng cao..."
            self._save(item)

            def _prog(pct: int, msg: str) -> None:
                item.progress = max(4, min(98, pct))
                item.message = msg
                self._save(item)

            try:
                res = await asyncio.to_thread(
                    download_universal_media,
                    url,
                    dest,
                    quality,
                    cookies_browser,
                    clip_start,
                    clip_end,
                    _prog,
                )
                fname = res["filename"]
                ts_q = int(time.time())
                item.title = res["title"]
                item.platform = res["platform"]
                item.thumbnail = res["thumbnail"]
                item.duration = res["duration"]
                item.resolution_label = res["resolution_label"]
                item.file_size_mb = res["file_size_mb"]
                item.is_audio_only = res["is_audio_only"]
                item.media_filename = fname
                saved_f = await asyncio.to_thread(
                    save_to_output_folder,
                    res["file_path"],
                    "downloads",
                    f"{res['title']} [{res['platform']}]",
                )
                item.saved_disk_path = str(saved_f)
                item.stream_url = f"/api/downloader/{dl_id}/file/{fname}?v={ts_q}"
                item.download_url = f"/api/downloader/{dl_id}/file/{fname}?download=true"
                item.status = "completed"
                item.progress = 100
                item.message = f"Đã tải xong ({res['resolution_label']} • {res['file_size_mb']} MB)!"
                self._save(item)
            except Exception as exc:
                item.status = "failed"
                item.error = str(exc)
                item.message = f"Lỗi: {exc}"
                self._save(item)


download_manager = UniversalDownloadManager()
