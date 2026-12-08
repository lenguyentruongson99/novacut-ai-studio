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
    "finished": "00_Video_Da_Lam_De_Chinh_Sua",
    "downloads": "01_Video_Tai_Ve",
    "translated": "02_Video_Da_Dich_Long_Tieng",
    "ai_created": "03_Video_AI_Veo3_Muse_Dance",
    "edited": "04_Video_Da_Edit_Xoa_Logo",
    "uploads": "05_Kho_Nguyen_Lieu_Tai_Len",
    "tts": "06_Giong_Doc_AI_TTS",
}

FINISHED_SOURCE_LABELS = {
    "translated": "🌐 Đã Dịch & Lồng Tiếng",
    "edited": "✂️ Đã Edit / Đóng Khung",
    "ai_created": "🎬 Video AI Đã Tạo",
    "finished": "⭐ Video Đã Làm",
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
            subprocess.Popen(["open", str(p)] if p.is_dir() else ["open", "-R", str(p)])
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


def _meta_sidecar_path(media_file: Path) -> Path:
    return media_file.parent / f".{media_file.stem}.novacut.json"


def _write_media_meta(media_file: Path, meta: dict) -> None:
    try:
        sp = _meta_sidecar_path(media_file)
        existing = {}
        if sp.exists():
            try:
                existing = json.loads(sp.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        existing.update({k: v for k, v in meta.items() if v is not None})
        sp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _read_media_meta(media_file: Path) -> dict:
    sp = _meta_sidecar_path(media_file)
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def get_finished_folder() -> Path:
    d = get_output_root() / SUBFOLDER_MAP["finished"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_to_finished_collection(
    source_file: Path,
    desired_stem: Optional[str] = None,
    origin_label: str = "⭐ Video Đã Làm",
    source_category: str = "finished",
    job_id: str = "",
    srt_path: Optional[Path] = None,
) -> Path:
    """
    Save/mirror a completed video into `Output_Files/00_Video_Da_Lam_De_Chinh_Sua`
    using macOS APFS clonefile (`fast_copy_file` -> ~0.001s, 0 extra SSD bytes!),
    along with its companion `.srt` (if any) and `.novacut.json` editable project metadata.
    """
    src = Path(source_file).expanduser().resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp video: {source_file}")

    fin_dir = get_finished_folder()
    stem = sanitize_filename(desired_stem or src.stem)
    ext = src.suffix.lower() or ".mp4"
    dest = fin_dir / f"{stem}{ext}"

    if dest.exists() and dest.resolve() != src.resolve():
        # Reuse existing finished slot if it came from the same original_saved_path or same size+mtime
        ex_meta = _read_media_meta(dest)
        if ex_meta.get("original_saved_path") != str(src):
            stamp = time.strftime("%H%M%S")
            dest = fin_dir / f"{stem}_{stamp}{ext}"

    if dest.resolve() != src.resolve():
        fast_copy_file(src, dest)

    # Mirror matching .srt subtitle beside the finished video so Room 5 auto-locks subtitles on Rotate/Flip!
    srt_src = srt_path if (srt_path and Path(srt_path).is_file()) else src.with_suffix(".srt")
    has_srt = False
    if srt_src and Path(srt_src).is_file():
        srt_dest = dest.with_suffix(".srt")
        if srt_dest.resolve() != Path(srt_src).resolve():
            fast_copy_file(Path(srt_src), srt_dest)
        has_srt = True

    _write_media_meta(
        dest,
        {
            "origin_label": origin_label,
            "source_category": source_category,
            "original_saved_path": str(src),
            "job_id": job_id or _read_media_meta(dest).get("job_id", ""),
            "has_srt": has_srt or dest.with_suffix(".srt").is_file(),
            "saved_at": int(time.time()),
        },
    )
    return dest


def sync_existing_finished_videos() -> dict[str, int]:
    """
    One-click (and auto-bootstrap) sync that collects already-finished videos from
    02_Video_Da_Dich_Long_Tieng, 04_Video_Da_Edit_Xoa_Logo, and 03_Video_AI_Veo3_Muse_Dance
    into `00_Video_Da_Lam_De_Chinh_Sua` using APFS clonefile (0 extra SSD space).
    """
    from .config import JOBS_DIR

    root = get_output_root()
    fin_dir = get_finished_folder()

    # Build lookup map: saved_disk_path -> (job_id, output_mode)
    path_to_job: dict[str, tuple[str, str]] = {}
    if JOBS_DIR.exists():
        for st_file in JOBS_DIR.glob("*/state.json"):
            try:
                jd = json.loads(st_file.read_text(encoding="utf-8"))
                jid = jd.get("job_id") or st_file.parent.name
                omode = (jd.get("options") or {}).get("output_mode") or "dub_and_sub"
                sp = jd.get("saved_disk_path")
                if sp:
                    path_to_job[str(Path(sp).expanduser().resolve())] = (jid, omode)
                for v in (jd.get("dubbed_variants") or {}).values():
                    vp = v.get("saved_disk_path")
                    if vp:
                        path_to_job[str(Path(vp).expanduser().resolve())] = (jid, omode)
            except Exception:
                continue

    already_origs: set[str] = set()
    existing_names: set[str] = set()
    for f in fin_dir.iterdir():
        if f.is_file() and not f.name.startswith("."):
            existing_names.add(f.name)
            m = _read_media_meta(f)
            if m.get("original_saved_path"):
                already_origs.add(str(m["original_saved_path"]))

    synced = 0
    for cat in ("translated", "edited", "ai_created"):
        folder = root / SUBFOLDER_MAP[cat]
        if not folder.exists():
            continue
        for f in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime if p.is_file() else 0, reverse=True):
            if not f.is_file() or f.name.startswith("."):
                continue
            if MEDIA_EXT_TYPES.get(f.suffix.lower()) != "video":
                continue
            f_res = str(f.resolve())
            if f_res in already_origs or f.name in existing_names:
                continue
            jid, omode = path_to_job.get(f_res, ("", ""))
            origin_lbl = FINISHED_SOURCE_LABELS.get(cat, "⭐ Video Đã Làm")
            if cat == "translated" and omode == "frame_only":
                origin_lbl = "🖼️ Đã Đóng Khung & Né BQ"
            elif cat == "translated" and omode == "sub_only":
                origin_lbl = "💬 Đã Dịch & Gắn Sub"
            try:
                save_to_finished_collection(
                    f,
                    desired_stem=f.stem,
                    origin_label=origin_lbl,
                    source_category=cat,
                    job_id=jid,
                )
                already_origs.add(f_res)
                existing_names.add(f.name)
                synced += 1
            except Exception:
                continue

    total = sum(
        1 for f in fin_dir.iterdir()
        if f.is_file() and not f.name.startswith(".") and MEDIA_EXT_TYPES.get(f.suffix.lower()) == "video"
    )
    return {"synced": synced, "total_finished": total}


def save_to_output_folder(
    source_file: Path,
    category: Literal["finished", "downloads", "translated", "ai_created", "edited", "uploads", "tts"],
    desired_stem: str,
    *,
    job_id: str = "",
    origin_label: str = "",
    mirror_to_finished: bool = True,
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

    # Automatically mirror every finished video (and matching .srt) into `00_Video_Da_Lam_De_Chinh_Sua`!
    if mirror_to_finished and category in ("translated", "edited", "ai_created"):
        mtype = MEDIA_EXT_TYPES.get(ext)
        if mtype == "video":
            try:
                lbl = origin_label or FINISHED_SOURCE_LABELS.get(category, "⭐ Video Đã Làm")
                save_to_finished_collection(
                    dest,
                    desired_stem=dest.stem,
                    origin_label=lbl,
                    source_category=category,
                    job_id=job_id,
                )
            except Exception:
                pass
        elif mtype == "subtitle":
            # Also mirror matching .srt beside any matching video in `00_Video_Da_Lam_De_Chinh_Sua`
            try:
                fin_dir = get_finished_folder()
                for cand_ext in (".mp4", ".mov", ".mkv", ".webm"):
                    if (fin_dir / f"{dest.stem}{cand_ext}").exists():
                        srt_fin = fin_dir / f"{dest.stem}.srt"
                        fast_copy_file(dest, srt_fin)
                        _write_media_meta(fin_dir / f"{dest.stem}{cand_ext}", {"has_srt": True})
                        break
            except Exception:
                pass

    return dest


def list_vault_files(category: Optional[str] = None, media_type: Optional[str] = None) -> list[dict]:
    root = get_output_root()
    items: list[dict] = []

    categories = [category] if (category and category in SUBFOLDER_MAP) else list(SUBFOLDER_MAP.keys())
    finished_orig_paths: set[str] = set()
    finished_names: set[str] = set()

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
            if cat == "finished" and mtype == "subtitle":
                continue
            if media_type and mtype != media_type:
                continue
            abs_res = str(f.resolve())
            # When listing 'All files' (category is None), avoid duplicating finished videos already shown in 00_Video_Da_Lam_De_Chinh_Sua
            if category is None and cat in ("translated", "edited", "ai_created") and mtype == "video":
                if abs_res in finished_orig_paths or f.name in finished_names:
                    continue
            st = f.stat()
            rel_from_root = f.relative_to(root).as_posix()
            rel_quoted = urllib.parse.quote(rel_from_root, safe="/")
            meta = _read_media_meta(f)
            if mtype == "video" and not meta.get("has_srt") and f.with_suffix(".srt").is_file():
                meta["has_srt"] = True
            if cat == "finished" and mtype == "video":
                finished_names.add(f.name)
                if meta.get("original_saved_path"):
                    finished_orig_paths.add(str(meta["original_saved_path"]))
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
                    "meta": meta,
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
    old_meta = _meta_sidecar_path(src)
    if old_meta.exists():
        try:
            old_meta.rename(_meta_sidecar_path(dest))
        except Exception:
            pass
    old_srt = src.with_suffix(".srt")
    if src.suffix.lower() != ".srt" and old_srt.exists():
        try:
            old_srt.rename(dest.with_suffix(".srt"))
        except Exception:
            pass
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
        _meta_sidecar_path(src).unlink(missing_ok=True)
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
