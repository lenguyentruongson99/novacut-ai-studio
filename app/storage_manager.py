from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Literal, Optional
import urllib.parse

from .config import BASE_DIR, SETTINGS_FILE
from .media_utils import fast_copy_file

SUBFOLDER_MAP = {
    "downloads": "01_Video_Tai_Ve",
    "translated": "02_Video_Da_Dich_Long_Tieng",
    "ai_created": "03_Video_AI_Veo3_Muse_Dance",
    "edited": "04_Video_Da_Edit_Xoa_Logo",
    "uploads": "05_Kho_Nguyen_Lieu_Tai_Len",
    "tts": "06_Giong_Doc_AI_TTS",
}

MEDIA_EXT_TYPES = {
    ".mp4": "video",
    ".mov": "video",
    ".mkv": "video",
    ".webm": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".m4a": "audio",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".webp": "image",
    ".gif": "image",
    ".srt": "subtitle",
}


def _load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_settings(data: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_output_root() -> Path:
    cfg = _load_settings()
    custom = (cfg.get("output_root") or "").strip()
    root = Path(custom).expanduser() if custom else (BASE_DIR / "Output_Files")
    root.mkdir(parents=True, exist_ok=True)
    for sub in SUBFOLDER_MAP.values():
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def set_output_root(new_path: str) -> Path:
    p = Path(new_path.strip()).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    for sub in SUBFOLDER_MAP.values():
        (p / sub).mkdir(parents=True, exist_ok=True)
    cfg = _load_settings()
    cfg["output_root"] = str(p)
    _save_settings(cfg)
    return p


def choose_folder_via_finder() -> Optional[Path]:
    """Open native macOS Finder folder picker dialog and set chosen folder as output root."""
    script = 'POSIX path of (choose folder with prompt "Chọn thư mục lưu tệp Video, Hình ảnh & Âm thanh:")'
    proc = subprocess.run(
        ["osascript", "-e", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return set_output_root(proc.stdout.strip())


def pick_local_file_via_finder(kind: str = "video") -> Optional[dict]:
    """
    Open native macOS Finder file dialog and return the exact local path IMMEDIATELY (0 seconds, 0 GB copied!),
    enabling instant processing of 10GB–50GB+ 4K/long videos without browser HTTP upload bottlenecks.
    """
    prompt_txt = (
        "Chọn tệp Video trên máy Mac (hỗ trợ tệp nặng 10GB+):"
        if kind == "video"
        else "Chọn tệp Đa phương tiện trên máy Mac:"
    )
    script = f'POSIX path of (choose file with prompt "{prompt_txt}")'
    proc = subprocess.run(
        ["osascript", "-e", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    p = Path(proc.stdout.strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return None
    st = p.stat()
    return {
        "name": p.name,
        "abs_path": str(p),
        "size_mb": round(st.st_size / (1024 * 1024), 2),
    }


def reveal_in_finder(target_path: Optional[str] = None) -> str:
    root = get_output_root()
    if target_path:
        p = Path(target_path).expanduser().resolve()
        if p.exists():
            subprocess.Popen(["open", "-R", str(p)])
            return str(p)
    subprocess.Popen(["open", str(root)])
    return str(root)


def copy_to_mac_downloads(target_path: str, reveal: bool = True) -> str:
    """Copy a saved/generated file directly into ~/Downloads on macOS and optionally highlight it in Finder."""
    src = Path(target_path).expanduser().resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp để lưu: {target_path}")

    dl_dir = Path.home() / "Downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    dest = dl_dir / src.name
    if dest.exists() and dest.resolve() != src.resolve():
        dest = dl_dir / f"{src.stem}_{time.strftime('%H%M%S')}{src.suffix}"
    if dest.resolve() != src.resolve():
        fast_copy_file(src, dest)
    if reveal:
        subprocess.Popen(["open", "-R", str(dest)])
    return str(dest)


def sanitize_filename(name: str, max_len: int = 80) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "file").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return (cleaned[:max_len] or "media_file").strip()


def save_to_output_folder(
    source_file: Path,
    category: Literal["downloads", "translated", "ai_created", "edited", "uploads", "tts"],
    desired_stem: str,
) -> Path:
    """Copy completed media file into the user's organized local Output Folder with a clean non-colliding filename."""
    if not source_file.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp nguồn: {source_file}")

    root = get_output_root()
    sub_dir = root / SUBFOLDER_MAP.get(category, "01_Video_Tai_Ve")
    sub_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_filename(desired_stem)
    ext = source_file.suffix.lower() or ".mp4"
    dest = sub_dir / f"{stem}{ext}"

    if dest.exists() and dest.resolve() != source_file.resolve():
        stamp = time.strftime("%H%M%S")
        dest = sub_dir / f"{stem}_{stamp}{ext}"

    if dest.resolve() != source_file.resolve():
        fast_copy_file(source_file, dest)
    return dest


def list_vault_files(category: Optional[str] = None, media_type: Optional[str] = None) -> list[dict]:
    root = get_output_root()
    items: list[dict] = []

    categories = [category] if (category and category in SUBFOLDER_MAP) else list(SUBFOLDER_MAP.keys())
    for cat in categories:
        folder = root / SUBFOLDER_MAP[cat]
        if not folder.exists():
            continue
        for f in folder.iterdir():
            if not f.is_file() or f.name.startswith("."):
                continue
            ext = f.suffix.lower()
            mtype = MEDIA_EXT_TYPES.get(ext)
            if not mtype:
                continue
            if media_type and mtype != media_type:
                continue
            st = f.stat()
            rel_from_root = f.relative_to(root).as_posix()
            rel_quoted = urllib.parse.quote(rel_from_root, safe="/")
            items.append(
                {
                    "name": f.name,
                    "category": cat,
                    "subfolder": SUBFOLDER_MAP[cat],
                    "media_type": mtype,
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "mtime": st.st_mtime,
                    "abs_path": str(f.resolve()),
                    "rel_path": rel_from_root,
                    "stream_url": f"/api/storage/stream?rel={rel_quoted}",
                    "download_url": f"/api/storage/stream?rel={rel_quoted}&download=true",
                }
            )

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items[:200]


def rename_vault_file(target_path: str, new_name: str) -> dict[str, str]:
    root = get_output_root().resolve()
    src = Path(target_path).expanduser().resolve()
    if not str(src).startswith(str(root)) or not src.is_file():
        raise ValueError("Chỉ cho phép đổi tên tệp nằm trong Kho Tệp lưu trữ.")
    stem = sanitize_filename(Path(new_name).stem or "media_file", max_len=90)
    dest = src.parent / f"{stem}{src.suffix.lower()}"
    if dest.exists() and dest.resolve() != src.resolve():
        raise ValueError(f"Đã có tệp trùng tên '{dest.name}' trong thư mục này.")
    src.rename(dest)
    return {"old_path": str(src), "new_path": str(dest), "name": dest.name}


def delete_vault_file(target_path: str) -> bool:
    from .config import WORKSPACE_DIR

    root = get_output_root().resolve()
    wroot = WORKSPACE_DIR.resolve()
    src = Path(target_path).expanduser().resolve()
    if not (str(src).startswith(str(root)) or str(src).startswith(str(wroot))) or not src.exists():
        raise ValueError("Chỉ cho phép xoá tệp nằm trong Kho Tệp lưu trữ hoặc Workspace.")
    if src.is_file():
        src.unlink(missing_ok=True)
        return True
    return False


def clear_vault_category(category: Optional[str] = None) -> int:
    root = get_output_root().resolve()
    cats = [category] if (category and category in SUBFOLDER_MAP) else list(SUBFOLDER_MAP.keys())
    removed = 0
    for cat in cats:
        folder = root / SUBFOLDER_MAP[cat]
        if not folder.exists():
            continue
        for f in folder.iterdir():
            if f.is_file() and not f.name.startswith("."):
                try:
                    f.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
    return removed


def _folder_size_bytes(folder: Path) -> int:
    if not folder.exists():
        return 0
    tot = 0
    for p in folder.rglob("*"):
        if p.is_file():
            try:
                tot += p.stat().st_size
            except OSError:
                pass
    return tot


def get_storage_disk_stats() -> dict[str, float | int]:
    from .config import WORKSPACE_DIR

    vault_b = _folder_size_bytes(get_output_root())
    temp_dirs = [
        WORKSPACE_DIR / "edits",
        WORKSPACE_DIR / "splicer",
        WORKSPACE_DIR / "oss_powertools",
        WORKSPACE_DIR / "creator_extras",
        WORKSPACE_DIR / "_tmp_vault",
        WORKSPACE_DIR / "downloads",
        WORKSPACE_DIR / "jobs",
    ]
    cache_b = sum(_folder_size_bytes(d) for d in temp_dirs)
    return {
        "vault_mb": round(vault_b / (1024 * 1024), 1),
        "temp_cache_mb": round(cache_b / (1024 * 1024), 1),
    }


def clean_workspace_temp_cache() -> dict[str, float]:
    from .config import WORKSPACE_DIR

    before = get_storage_disk_stats()["temp_cache_mb"]
    temp_dirs = [
        WORKSPACE_DIR / "edits",
        WORKSPACE_DIR / "splicer",
        WORKSPACE_DIR / "oss_powertools",
        WORKSPACE_DIR / "creator_extras",
        WORKSPACE_DIR / "_tmp_vault",
    ]
    for td in temp_dirs:
        if td.exists():
            shutil.rmtree(td, ignore_errors=True)
            td.mkdir(parents=True, exist_ok=True)
    after = get_storage_disk_stats()["temp_cache_mb"]
    return {
        "freed_mb": round(max(0.0, float(before) - float(after)), 1),
        "remaining_cache_mb": float(after),
    }
