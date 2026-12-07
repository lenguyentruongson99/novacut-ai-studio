from __future__ import annotations

import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import time
from typing import Optional
import uuid
import zipfile

from pydantic import BaseModel
import pycapcut as cc

from .config import JOBS_DIR, WORKSPACE_DIR, ensure_ffmpeg
from .media_utils import fast_copy_file, get_media_info
from .pipeline import job_manager
from .storage_manager import save_to_output_folder
from .subtitles import _balance_subtitle_lines, _compute_clean_timings, _fmt_srt_time

CAPCUT_EXPORTS_DIR = WORKSPACE_DIR / "capcut_exports"
CAPCUT_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


class CapCutExportRequest(BaseModel):
    job_id: str = ""
    video_path: str = ""
    audio_path: str = ""
    srt_path: str = ""
    draft_title: str = ""
    subtitle_lang: str = ""
    use_clean_source_video: bool = True
    open_capcut_after: bool = False


class CapCutImportRequest(BaseModel):
    draft_name: str


def get_macos_capcut_draft_root() -> Path:
    """
    Returns standard macOS CapCut Desktop draft directory:
    `~/Movies/CapCut/User Data/Projects/com.lveditor.draft`
    (Shared directly with `com.lemon.lvoverseas` container symlink on macOS).
    """
    home = Path.home()
    std_root = home / "Movies" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
    std_root.mkdir(parents=True, exist_ok=True)
    return std_root


def detect_capcut_app() -> tuple[bool, str, str]:
    candidates = [
        Path("/Applications/CapCut.app"),
        Path.home() / "Applications" / "CapCut.app",
    ]
    for app_p in candidates:
        if app_p.exists():
            ver = ""
            plist_p = app_p / "Contents" / "Info.plist"
            if plist_p.exists():
                try:
                    with plist_p.open("rb") as f:
                        pl = plistlib.load(f)
                    ver = str(pl.get("CFBundleShortVersionString") or "")
                except Exception:
                    ver = ""
            return True, str(app_p), ver
    return False, "", ""


def _is_capcut_running() -> bool:
    try:
        res = subprocess.run(["pgrep", "-x", "CapCut"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        return res.returncode == 0
    except Exception:
        return False


def _gracefully_quit_capcut_for_reload() -> bool:
    """
    CapCut Desktop 9.x caches `root_meta_info.json` in RAM while running and overwrites disk on exit.
    Quitting CapCut cleanly BEFORE writing `root_meta_info.json` (and relaunching right after) guarantees
    CapCut indexes the new project at #1 on its Home Screen immediately without losing open draft data!
    """
    if not _is_capcut_running():
        return False
    try:
        subprocess.run(
            ["osascript", "-e", 'tell application "CapCut" to quit'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
        )
    except Exception:
        pass

    for _ in range(14):
        if not _is_capcut_running():
            return True
        time.sleep(0.22)

    try:
        subprocess.run(["pkill", "-TERM", "-x", "CapCut"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        time.sleep(0.5)
    except Exception:
        pass
    return True


def list_local_capcut_drafts() -> dict:
    installed, app_path, app_ver = detect_capcut_app()
    draft_root = get_macos_capcut_draft_root()
    drafts: list[dict] = []

    if draft_root.exists():
        for d in sorted(draft_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not d.is_dir() or d.name.startswith("."):
                continue
            info_f = d / "draft_info.json"
            if not info_f.exists():
                info_f = d / "draft_content.json"
            if not info_f.exists():
                continue
            try:
                raw = json.loads(info_f.read_text(encoding="utf-8"))
                mats = raw.get("materials") or {}
                texts = mats.get("texts") or []
                vids = mats.get("videos") or []
                dur_sec = round(float(raw.get("duration") or 0) / 1_000_000.0, 1)
                first_vid = str(vids[0].get("path") or "") if vids else ""
                drafts.append(
                    {
                        "draft_name": d.name,
                        "draft_path": str(d),
                        "duration_sec": dur_sec,
                        "subtitle_count": len(texts),
                        "video_count": len(vids),
                        "primary_video_path": first_vid,
                        "modified_ts": int(d.stat().st_mtime),
                    }
                )
            except Exception:
                continue

    return {
        "capcut_installed": installed,
        "capcut_app_path": app_path,
        "capcut_version": app_ver,
        "draft_root": str(draft_root),
        "drafts": drafts[:40],
    }


def open_capcut_app() -> dict:
    installed, app_path, app_ver = detect_capcut_app()
    if installed and app_path:
        subprocess.Popen(["open", "-a", app_path])
        return {"opened": True, "mode": "desktop_app", "app_path": app_path, "version": app_ver}
    subprocess.Popen(["open", "https://www.capcut.com/editor"])
    return {"opened": True, "mode": "web_editor", "url": "https://www.capcut.com/editor"}


def _sanitize_draft_name(raw: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (raw or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned)
    # CRITICAL: strip trailing spaces/dots/underscores AFTER slicing so macOS/CapCut paths NEVER end with a space!
    cleaned = cleaned[:52].strip(" ._")
    return cleaned or "NovaCut_CapCut_Draft"


def _extract_cover_jpg(video_path: Path, cover_dest: Path) -> bool:
    ffmpeg, _ = ensure_ffmpeg()
    for ss in ("1.0", "0.0"):
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    ss,
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=640:-2",
                    "-q:v",
                    "3",
                    str(cover_dest),
                ],
                check=True,
                timeout=10,
            )
            if cover_dest.exists() and cover_dest.stat().st_size > 300:
                return True
        except Exception:
            continue
    return False


def _write_native_capcut_v9_sidecars(
    draft_root: Path,
    draft_dir: Path,
    draft_id: str,
    duration_us: int,
    width: int,
    height: int,
    bundled_video: Path,
    bundled_audio: Optional[Path],
    aud_dur_us: int,
    has_cover: bool,
) -> None:
    """
    Writes 100% native CapCut Desktop v9.x sidecar files (`draft_meta_info.json`,
    `draft_virtual_store.json`, `draft_agency_config.json`, `draft_biz_config.json`, `draft_settings`)
    and updates `root_meta_info.json` so CapCut Home Screen & Media Bin display the draft immediately.
    """
    now_sec = int(time.time())
    now_us = int(time.time() * 1_000_000)

    vid_mat_id = str(uuid.uuid4()).lower()
    mat_values: list[dict] = [
        {
            "ai_group_type": "",
            "create_time": now_sec,
            "duration": duration_us,
            "enter_from": 0,
            "extra_info": bundled_video.name,
            "file_Path": str(bundled_video),
            "height": height,
            "id": vid_mat_id,
            "import_time": now_sec,
            "import_time_ms": now_us,
            "item_source": 1,
            "material_color_tag": "",
            "md5": "",
            "metetype": "video",
            "roughcut_time_range": {"duration": duration_us, "start": 0},
            "sub_time_range": {"duration": -1, "start": -1},
            "type": 0,
            "width": width,
        }
    ]
    virtual_children = [{"child_id": vid_mat_id, "parent_id": ""}]

    if bundled_audio is not None and bundled_audio.exists() and aud_dur_us > 0:
        aud_mat_id = str(uuid.uuid4()).lower()
        mat_values.append(
            {
                "ai_group_type": "",
                "create_time": now_sec,
                "duration": aud_dur_us,
                "enter_from": 0,
                "extra_info": bundled_audio.name,
                "file_Path": str(bundled_audio),
                "height": 0,
                "id": aud_mat_id,
                "import_time": now_sec,
                "import_time_ms": now_us,
                "item_source": 1,
                "material_color_tag": "",
                "md5": "",
                "metetype": "music",
                "roughcut_time_range": {"duration": aud_dur_us, "start": 0},
                "sub_time_range": {"duration": -1, "start": -1},
                "type": 0,
                "width": 0,
            }
        )
        virtual_children.append({"child_id": aud_mat_id, "parent_id": ""})

    total_bytes = sum(f.stat().st_size for f in draft_dir.rglob("*") if f.is_file())
    cover_abs = str(draft_dir / "draft_cover.jpg") if has_cover else ""

    draft_meta = {
        "cloud_draft_cover": False,
        "cloud_draft_sync": False,
        "cloud_package_completed_time": "",
        "draft_cloud_capcut_purchase_info": "",
        "draft_cloud_last_action_download": False,
        "draft_cloud_package_type": "",
        "draft_cloud_purchase_info": "",
        "draft_cloud_template_id": "",
        "draft_cloud_tutorial_info": "",
        "draft_cloud_videocut_purchase_info": "",
        "draft_cover": "draft_cover.jpg" if has_cover else "",
        "draft_deeplink_url": "",
        "draft_enterprise_info": {
            "draft_enterprise_extra": "",
            "draft_enterprise_id": "",
            "draft_enterprise_name": "",
            "enterprise_material": [],
        },
        "draft_fold_path": str(draft_dir),
        "draft_has_unfinished_aigc_video_effect": False,
        "draft_id": draft_id,
        "draft_is_ae_produce": False,
        "draft_is_ai_packaging_used": False,
        "draft_is_ai_shorts": False,
        "draft_is_ai_translate": False,
        "draft_is_article_video_draft": False,
        "draft_is_cloud_temp_draft": False,
        "draft_is_from_deeplink": "false",
        "draft_is_infinite_canvas_draft": False,
        "draft_is_invisible": False,
        "draft_is_pippit_draft": False,
        "draft_is_web_article_video": False,
        "draft_materials": [
            {"type": 0, "value": mat_values},
            {"type": 1, "value": []},
            {"type": 2, "value": []},
            {"type": 3, "value": []},
            {"type": 6, "value": []},
        ],
        "draft_materials_copied_info": [],
        "draft_name": draft_dir.name,
        "draft_need_rename_folder": False,
        "draft_new_version": "",
        "draft_removable_storage_device": "",
        "draft_root_path": str(draft_root),
        "draft_segment_extra_info": [],
        "draft_timeline_materials_size_": total_bytes,
        "draft_type": "",
        "draft_web_article_video_enter_from": "",
        "pippit_avatar_url": "",
        "pippit_extra_info": "",
        "pippit_id": "",
        "pippit_user_name": "",
        "tm_draft_cloud_completed": "",
        "tm_draft_cloud_entry_id": -1,
        "tm_draft_cloud_modified": 0,
        "tm_draft_cloud_parent_entry_id": -1,
        "tm_draft_cloud_space_id": -1,
        "tm_draft_cloud_user_id": -1,
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_draft_removed": 0,
        "tm_duration": duration_us,
    }
    (draft_dir / "draft_meta_info.json").write_text(
        json.dumps(draft_meta, ensure_ascii=False), encoding="utf-8"
    )

    virtual_store = {
        "draft_materials": [],
        "draft_virtual_store": [
            {
                "type": 0,
                "value": [
                    {
                        "creation_time": 0,
                        "display_name": "",
                        "filter_type": 0,
                        "id": "",
                        "import_time": 0,
                        "import_time_us": 0,
                        "material_color_tag": "",
                        "sort_sub_type": 0,
                        "sort_type": 0,
                        "subdraft_filter_type": 0,
                    }
                ],
            },
            {"type": 1, "value": virtual_children},
            {"type": 2, "value": []},
        ],
    }
    (draft_dir / "draft_virtual_store.json").write_text(
        json.dumps(virtual_store, ensure_ascii=False), encoding="utf-8"
    )
    (draft_dir / "draft_agency_config.json").write_text(
        json.dumps(
            {
                "is_auto_agency_enabled": False,
                "is_auto_agency_popup": False,
                "is_single_agency_mode": False,
                "marterials": None,
                "use_converter": False,
                "video_resolution": min(width, height),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (draft_dir / "draft_biz_config.json").write_text("", encoding="utf-8")
    (draft_dir / "draft_settings").write_text(
        f"[General]\ndraft_create_time={now_sec}\ndraft_last_edit_time={now_sec}\nreal_edit_keys=1\nreal_edit_seconds=0\n",
        encoding="utf-8",
    )

    # Clean up any legacy trailing-space NovaCut folders on disk so CapCut never trips over invalid folder names
    for sub in list(draft_root.iterdir()):
        if sub.is_dir() and sub.name.startswith("NovaCut_") and sub.name.endswith(" "):
            shutil.rmtree(sub, ignore_errors=True)

    # Prepend full CapCut 9.x entry to `root_meta_info.json`
    root_meta_path = draft_root / "root_meta_info.json"
    root_data: dict = {"all_draft_store": [], "draft_ids": 1, "root_path": str(draft_root)}
    if root_meta_path.exists():
        try:
            loaded = json.loads(root_meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("all_draft_store"), list):
                root_data = loaded
        except Exception:
            pass

    store: list[dict] = [
        item
        for item in root_data.get("all_draft_store", [])
        if isinstance(item, dict)
        and item.get("draft_fold_path") != str(draft_dir)
        and item.get("draft_name") != draft_dir.name
        and Path(str(item.get("draft_fold_path") or "")).exists()
    ]
    store.insert(
        0,
        {
            "cloud_draft_cover": False,
            "cloud_draft_sync": False,
            "draft_cloud_last_action_download": False,
            "draft_cloud_purchase_info": "",
            "draft_cloud_template_id": "",
            "draft_cloud_tutorial_info": "",
            "draft_cloud_videocut_purchase_info": "",
            "draft_cover": cover_abs,
            "draft_fold_path": str(draft_dir),
            "draft_id": draft_id,
            "draft_is_ai_shorts": False,
            "draft_is_cloud_temp_draft": False,
            "draft_is_infinite_canvas_draft": False,
            "draft_is_invisible": False,
            "draft_is_pippit_draft": False,
            "draft_is_web_article_video": False,
            "draft_json_file": str(draft_dir / "draft_info.json"),
            "draft_name": draft_dir.name,
            "draft_new_version": "",
            "draft_root_path": str(draft_root),
            "draft_timeline_materials_size": total_bytes,
            "draft_type": "",
            "draft_web_article_video_enter_from": "",
            "pippit_avatar_url": "",
            "pippit_extra_info": "",
            "pippit_id": "",
            "pippit_user_name": "",
            "streaming_edit_draft_ready": True,
            "tm_draft_cloud_completed": "",
            "tm_draft_cloud_entry_id": -1,
            "tm_draft_cloud_modified": 0,
            "tm_draft_cloud_parent_entry_id": -1,
            "tm_draft_cloud_space_id": -1,
            "tm_draft_cloud_user_id": -1,
            "tm_draft_create": now_us,
            "tm_draft_modified": now_us,
            "tm_draft_removed": 0,
            "tm_duration": duration_us,
        },
    )
    root_data["all_draft_store"] = store
    root_data["draft_ids"] = max(int(root_data.get("draft_ids") or 1), len(store) + 1)
    root_meta_path.write_text(json.dumps(root_data, ensure_ascii=False), encoding="utf-8")


def export_project_to_capcut(req: CapCutExportRequest) -> dict:
    """
    Exports a NovaCut translation job (in the exact selected language version!) OR any local video + audio + SRT
    directly into macOS CapCut Desktop v9.x (`com.lveditor.draft`) AND refreshes running CapCut so the new project
    appears at #1 Top-Left on CapCut's Home Screen immediately!
    """
    draft_root = get_macos_capcut_draft_root()
    src_video: Optional[Path] = None
    src_audio: Optional[Path] = None
    temp_srt: Optional[Path] = None
    chosen_srt: Optional[Path] = None
    base_title = req.draft_title.strip()

    if req.job_id.strip():
        job = job_manager.get_job(req.job_id.strip())
        if not job:
            raise ValueError("Không tìm thấy tiến trình dịch để xuất sang CapCut.")
        jdir = JOBS_DIR / job.job_id
        clean_mp4 = jdir / "source.mp4"
        sub_lg = (req.subtitle_lang or job.options.target_lang or "vi").strip()
        lang_mp4 = jdir / f"output_{sub_lg}.mp4"
        out_mp4 = lang_mp4 if lang_mp4.exists() else (jdir / "output.mp4")

        if req.use_clean_source_video and clean_mp4.exists():
            src_video = clean_mp4
        elif out_mp4.exists():
            src_video = out_mp4
        elif clean_mp4.exists():
            src_video = clean_mp4

        # Pick the exact dubbed audio matching `sub_lg` (never attach Vietnamese audio to a foreign language draft!)
        lang_wav = jdir / f"mixed_dub_{sub_lg}.wav"
        if lang_wav.exists() and (req.use_clean_source_video or not out_mp4.exists()):
            src_audio = lang_wav
        elif sub_lg == (job.options.target_lang or "vi"):
            for cand_wav in ("mixed_dub.wav", "dubbed_audio.wav"):
                if (jdir / cand_wav).exists() and (req.use_clean_source_video or not out_mp4.exists()):
                    src_audio = jdir / cand_wav
                    break

        cand_srt = jdir / f"subtitles_{sub_lg}.srt"
        if cand_srt.exists():
            chosen_srt = cand_srt
        elif job.segments:
            use_dub = bool(src_audio is not None)
            timings = _compute_clean_timings(job.segments, use_dub)
            blocks: list[str] = []
            for idx, ((s, e), seg) in enumerate(zip(timings, job.segments), start=1):
                txt = (seg.extra_translations.get(sub_lg) or seg.vi_text or seg.orig_text).strip()
                if not txt:
                    continue
                wrapped = _balance_subtitle_lines(txt, max_line_chars=38)
                blocks.append(f"{idx}\n{_fmt_srt_time(s)} --> {_fmt_srt_time(e)}\n{wrapped}\n")
            temp_srt = CAPCUT_EXPORTS_DIR / f"tmp_{uuid.uuid4().hex[:6]}.srt"
            temp_srt.write_text("\n".join(blocks), encoding="utf-8")
            chosen_srt = temp_srt

        if not base_title:
            base_title = f"NovaCut_{sub_lg.upper()}_{job.title}"
    else:
        if not req.video_path.strip():
            raise ValueError("Vui lòng chọn video hoặc tiến trình dịch cần chuyển sang CapCut.")
        vp = Path(req.video_path.strip()).expanduser().resolve()
        if not vp.exists():
            raise ValueError(f"Không tìm thấy tệp video: {vp}")
        src_video = vp
        if req.audio_path.strip():
            ap = Path(req.audio_path.strip()).expanduser().resolve()
            if ap.exists():
                src_audio = ap
        if req.srt_path.strip():
            sp = Path(req.srt_path.strip()).expanduser().resolve()
            if sp.exists():
                chosen_srt = sp
        else:
            sibling_srt = vp.with_suffix(".srt")
            if sibling_srt.exists():
                chosen_srt = sibling_srt
        if not base_title:
            base_title = f"NovaCut_{vp.stem}"

    if src_video is None or not src_video.exists():
        raise ValueError("Không tìm thấy tệp video nguồn để đóng gói dự án CapCut.")

    minfo = get_media_info(src_video)
    width = max(360, int(minfo.get("width") or 1080))
    height = max(360, int(minfo.get("height") or 1920))
    fps = 30

    stamp = time.strftime("%H%M%S")
    clean_stem = _sanitize_draft_name(base_title)[:44].strip(" ._")
    draft_name = _sanitize_draft_name(f"{clean_stem}_{stamp}")
    draft_dir = draft_root / draft_name
    res_dir = draft_dir / "Resources"

    # If CapCut is currently open on the Mac, quit it cleanly FIRST so it flushes its RAM index before we register our draft!
    was_capcut_running = _gracefully_quit_capcut_for_reload()

    df = cc.DraftFolder(str(draft_root))
    sf = df.create_draft(draft_name, width, height, fps, allow_replace=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    bundled_video = res_dir / f"video{src_video.suffix.lower() or '.mp4'}"
    fast_copy_file(src_video, bundled_video)

    sf.add_track(cc.TrackType.video, "NovaCut_Video")
    vm = cc.VideoMaterial(str(bundled_video))
    vid_dur_us = int(vm.duration)
    vid_vol = 0.0 if src_audio is not None else 1.0
    sf.add_segment(
        cc.VideoSegment(vm, cc.Timerange(0, vid_dur_us), volume=vid_vol),
        "NovaCut_Video",
    )

    has_dub_track = False
    bundled_audio: Optional[Path] = None
    aud_dur_us = 0
    if src_audio is not None and src_audio.exists():
        bundled_audio = res_dir / f"ai_voiceover{src_audio.suffix.lower() or '.wav'}"
        fast_copy_file(src_audio, bundled_audio)
        sf.add_track(cc.TrackType.audio, "NovaCut_AIVoice")
        am = cc.AudioMaterial(str(bundled_audio))
        aud_dur_us = min(vid_dur_us, int(am.duration)) if vid_dur_us > 0 else int(am.duration)
        if aud_dur_us > 0:
            sf.add_segment(
                cc.AudioSegment(am, cc.Timerange(0, aud_dur_us), volume=1.0),
                "NovaCut_AIVoice",
            )
            has_dub_track = True

    subtitle_count = 0
    if chosen_srt is not None and chosen_srt.exists() and chosen_srt.stat().st_size > 5:
        bundled_srt = res_dir / "subtitles.srt"
        fast_copy_file(chosen_srt, bundled_srt)
        sf.add_track(cc.TrackType.text, "NovaCut_Subtitles")
        font_sz = 8.5 if height > width else 7.5
        style_ref = cc.TextSegment(
            "NovaCut",
            cc.trange("0s", "1s"),
            style=cc.TextStyle(
                size=font_sz,
                bold=True,
                align=1,
                color=(1.0, 0.92, 0.18),
                auto_wrapping=True,
                max_line_width=0.86,
            ),
            clip_settings=cc.ClipSettings(transform_y=-0.74),
            border=cc.TextBorder(color=(0.05, 0.05, 0.05), width=42),
        )
        sf.import_srt(str(bundled_srt), "NovaCut_Subtitles", style_reference=style_ref)
        subtitle_count = len(re.findall(r"-->", bundled_srt.read_text(encoding="utf-8", errors="ignore")))

    if temp_srt and temp_srt.exists():
        temp_srt.unlink(missing_ok=True)

    sf.save()

    cover_jpg = draft_dir / "draft_cover.jpg"
    has_cover = _extract_cover_jpg(bundled_video, cover_jpg)

    installed, _, app_ver = detect_capcut_app()
    content_path = draft_dir / "draft_content.json"
    content_data = json.loads(content_path.read_text(encoding="utf-8"))
    draft_uuid = str(uuid.uuid4()).upper()
    plat_obj = {
        "app_id": 359289,
        "app_source": "cc",
        "app_version": app_ver or "9.9.0",
        "os": "mac",
    }
    content_data["id"] = draft_uuid
    content_data["name"] = draft_name
    content_data["new_version"] = "195.0.0"
    content_data["version"] = 360000
    content_data["platform"] = plat_obj
    content_data["last_modified_platform"] = plat_obj
    serialized = json.dumps(content_data, ensure_ascii=False, indent=2)
    content_path.write_text(serialized, encoding="utf-8")
    (draft_dir / "draft_info.json").write_text(serialized, encoding="utf-8")
    (draft_dir / "draft_info.json.bak").write_text(serialized, encoding="utf-8")

    _write_native_capcut_v9_sidecars(
        draft_root=draft_root,
        draft_dir=draft_dir,
        draft_id=draft_uuid,
        duration_us=vid_dur_us,
        width=width,
        height=height,
        bundled_video=bundled_video,
        bundled_audio=bundled_audio,
        aud_dur_us=aud_dur_us,
        has_cover=has_cover,
    )

    # Also build a portable .zip CapCut Project Pack in Output_Files
    zip_tmp = CAPCUT_EXPORTS_DIR / f"{draft_name}.zip"
    with zipfile.ZipFile(zip_tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_p in draft_dir.rglob("*"):
            if file_p.is_file():
                zf.write(file_p, arcname=str(Path(draft_name) / file_p.relative_to(draft_dir)))

    saved_zip = save_to_output_folder(zip_tmp, "edited", f"CapCutDraft_{draft_name}")
    zip_tmp.unlink(missing_ok=True)

    opened_info = None
    if req.open_capcut_after or was_capcut_running:
        opened_info = open_capcut_app()

    return {
        "ok": True,
        "draft_name": draft_name,
        "draft_dir": str(draft_dir),
        "saved_zip_path": str(saved_zip),
        "width": width,
        "height": height,
        "has_dub_track": has_dub_track,
        "subtitle_count": subtitle_count,
        "capcut_installed": installed,
        "capcut_version": app_ver,
        "opened": opened_info,
    }


def extract_from_capcut_draft(draft_name: str) -> dict:
    """
    Reads an existing CapCut Desktop project on the Mac, extracts all subtitle blocks to a free `.SRT`
    file in Output_Files, and returns the primary video path so the user can send it directly to Room 2!
    """
    draft_root = get_macos_capcut_draft_root()
    draft_dir = (draft_root / draft_name).resolve()
    if not str(draft_dir).startswith(str(draft_root.resolve())) or not draft_dir.exists():
        raise ValueError("Không tìm thấy dự án CapCut đã chọn.")

    info_f = draft_dir / "draft_info.json"
    if not info_f.exists():
        info_f = draft_dir / "draft_content.json"
    if not info_f.exists():
        raise ValueError("Dự án CapCut này chưa có tệp cấu trúc timeline.")

    raw = json.loads(info_f.read_text(encoding="utf-8"))
    mats = raw.get("materials") or {}
    vids = mats.get("videos") or []
    texts_map: dict[str, str] = {}
    for tm in mats.get("texts") or []:
        tid = str(tm.get("id") or "")
        raw_c = tm.get("content") or ""
        extracted_txt = ""
        if isinstance(raw_c, str) and raw_c.strip().startswith("{"):
            try:
                extracted_txt = str(json.loads(raw_c).get("text") or "").strip()
            except Exception:
                extracted_txt = ""
        if not extracted_txt:
            extracted_txt = str(raw_c).strip()
        if tid and extracted_txt:
            texts_map[tid] = extracted_txt

    cues: list[tuple[float, float, str]] = []
    for trk in raw.get("tracks") or []:
        if trk.get("type") != "text":
            continue
        for seg in trk.get("segments") or []:
            mid = str(seg.get("material_id") or "")
            txt = texts_map.get(mid, "").strip()
            trng = seg.get("target_timerange") or {}
            start_s = float(trng.get("start") or 0) / 1_000_000.0
            dur_s = float(trng.get("duration") or 0) / 1_000_000.0
            if txt and dur_s > 0.05:
                cues.append((start_s, start_s + dur_s, txt))

    cues.sort(key=lambda x: x[0])
    saved_srt_str = ""
    if cues:
        srt_lines = [
            f"{idx}\n{_fmt_srt_time(s)} --> {_fmt_srt_time(e)}\n{tx}\n"
            for idx, (s, e, tx) in enumerate(cues, start=1)
        ]
        tmp_srt = CAPCUT_EXPORTS_DIR / f"extracted_{_sanitize_draft_name(draft_name)}.srt"
        tmp_srt.write_text("\n".join(srt_lines), encoding="utf-8")
        saved_srt = save_to_output_folder(tmp_srt, "translated", f"CapCutSub_{_sanitize_draft_name(draft_name)}")
        tmp_srt.unlink(missing_ok=True)
        saved_srt_str = str(saved_srt)

    primary_video = ""
    for v in vids:
        vp = str(v.get("path") or "").strip()
        if vp and Path(vp).exists():
            primary_video = vp
            break

    return {
        "ok": True,
        "draft_name": draft_name,
        "primary_video_path": primary_video,
        "extracted_subtitle_count": len(cues),
        "saved_srt_path": saved_srt_str,
        "preview_lines": [c[2] for c in cues[:8]],
    }
