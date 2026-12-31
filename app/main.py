from __future__ import annotations

import asyncio
from collections import deque
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Literal, Optional
import urllib.parse
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from .ai_creator.config import (
    BUILTIN_BEATS,
    COLOR_GRADES,
    COOKING_VLOG_PRESETS,
    DANCE_STYLES,
    DANCER_PRESETS,
    MC_AVATAR_PRESETS,
    NARRATION_VOICES,
    PROJECTS_DIR as AI_PROJECTS_DIR,
    STORY_PRESETS,
)
from .ai_creator.cooking_studio import create_long_cooking_vlog_video, get_cooking_assets_dir
from .ai_creator.dance_studio import create_female_dance_video, prepare_fashion_model_portrait
from .ai_creator.hypercut_engine import (
    cadence_target_seconds,
    count_total_combinatorial_scenes,
    generate_thousand_scene_plan,
)
from .ai_creator.motion_engine import motion_capabilities
from .ai_creator.film_api import router as film_router
from .ai_creator.listening_api import router as listening_router
from .ai_creator.whatif_api import router as whatif_router
from .ai_creator.github_api import router as github_router
from .ai_creator.muse_api import router as muse_router
from .ai_creator.prompt_director import _translate_to_en, build_storyboard_prompts
from .ai_creator.schemas import (
    CookingVlogRequest,
    DanceGenerateRequest,
    HyperCutPlanRequest,
    PromptDirectorRequest,
    PromptDirectorResponse,
    ScenePlan,
    StoryVideoRequest,
    StudioJobStatus,
    TalkingAvatarRequest,
)
from .ai_creator.story_stitcher import create_seamless_story_movie
from .ai_creator.talking_studio import create_talking_mc_video
from .ai_creator.thumbnail_gen import generate_viral_thumbnail
from .ai_creator.video_engines import target_dimensions
from .auto_publisher import (
    PublishPostRequest,
    SocialAccountsConfig,
    load_social_accounts,
    publisher_manager,
    save_social_accounts,
)
from .config import (
    BASE_DIR,
    DOWNLOAD_QUALITIES,
    DOWNLOADS_DIR,
    JOBS_DIR,
    SOURCE_LANGUAGES,
    SUBTITLE_THEMES,
    SUPPORTED_VOICES,
    TARGET_LANGUAGES,
    WHISPER_MODELS,
    ensure_ffmpeg,
)
from .continuity_memory import BatchContinuityRequest, continuity_manager
from .desktop import open_browser
from .download_manager import download_manager
from .downloader import probe_video_url
from .livestream_engine import (
    CreateFacebookLiveRequest,
    LIVE_DIR,
    ProbeLiveSourceRequest,
    SavedLiveAccount,
    StartLiveRequest,
    TestLiveDestinationRequest,
    create_facebook_page_live_video,
    delete_live_account,
    get_live_cookies_status,
    livestream_manager,
    load_live_accounts,
    probe_live_source,
    save_live_account,
    save_live_cookies_text,
    test_rtmp_destination,
)
from .media_utils import fast_copy_file
from .pipeline import job_manager
from .schemas import (
    BatchUrlJobRequest,
    DirectDownloadRequest,
    JobOptions,
    ProbeUrlRequest,
    RerenderRequest,
    UrlJobRequest,
    VideoEditOptions,
)
from .creator_extras import (
    CustomThumbnailRequest,
    QuickVideoUtilityRequest,
    SplitScreenRequest,
    generate_custom_thumbnail,
    render_split_screen_video,
    run_quick_video_utility,
)
from .storage_manager import (
    MEDIA_EXT_TYPES,
    SUBFOLDER_MAP,
    choose_folder_via_finder,
    clean_workspace_temp_cache,
    clear_vault_category,
    copy_to_mac_downloads,
    delete_vault_file,
    get_finished_folder,
    get_output_root,
    get_storage_disk_stats,
    list_vault_files,
    pick_local_file_via_finder,
    rename_vault_file,
    reveal_in_finder,
    save_to_finished_collection,
    save_to_output_folder,
    set_output_root,
    sync_existing_finished_videos,
)
from .tts_studio import TTS_DIR, TTSGenerateRequest, tts_manager
from .ai_hub import (
    AIAssistantRequest,
    AIConnectionsConfig,
    AITestRequest,
    load_ai_connections,
    run_ai_creator_assistant,
    save_ai_connections,
    test_ai_provider_connection,
    with_project_keys,
)
from .capcut_bridge import (
    CapCutExportRequest,
    CapCutImportRequest,
    export_project_to_capcut,
    extract_from_capcut_draft,
    list_local_capcut_drafts,
    open_capcut_app,
)
from .telegram_hub import (
    TelegramConfig,
    TelegramSendMediaRequest,
    TelegramTestMessageRequest,
    discover_telegram_chats,
    load_telegram_config,
    save_telegram_config,
    send_media_to_telegram,
    send_text_to_telegram,
    telegram_daemon,
    verify_telegram_bot,
)
from .video_editor import (
    EDITS_DIR,
    LOGO_ASSETS_DIR,
    editor_manager,
    extract_snapshot_png,
    extract_video_mp3,
    resolve_protected_subtitle_bundle,
)
from .oss_powertools import (
    remove_logo_background_rembg,
    run_auto_editor_jumpcut,
    run_opencv_smart_face_916,
    run_pyscenedetect_highlights,
    run_spotify_pedalboard_mastering,
)
from .video_narrator import NARRATOR_DIR, VideoNarrateRequest, narrator_manager
from .video_splicer import (
    BatchSplitRequest,
    SPLICER_THUMBS_DIR,
    SPLICER_UPLOADS_DIR,
    SplicerRenderRequest,
    download_url_for_splicer,
    probe_splicer_media,
    run_batch_video_splitter,
    splicer_manager,
)
from .viral_advisor import ViralBlueprintRequest, generate_viral_blueprint
from .vocal_separator import separate_media_vocals
from .yt_reup_studio import (
    YOUTUBE_COPYRIGHT_RULES_GUIDE,
    audit_youtube_copyright_safety,
    condense_movie_to_fair_use_recap,
    transform_segments_to_fair_use_review,
)
from .dramahub_studio import (
    DRAMAHUB_DIR,
    DRAMAHUB_POSTERS_DIR,
    DRAMAHUB_POSTER_STYLES,
    DRAMAHUB_TOPICS,
    DailyAutopostConfig,
    DramaAutoRequest,
    DramaBatchCreateRequest,
    compose_poster_3line_copy,
    detect_drama_watermark_and_sub_band,
    drama_series_publisher,
    dramahub_manager,
    fetch_proxied_cover_bytes,
    generate_viral_drama_poster,
    get_drama_cookie_status,
    get_drama_series_detail,
    poll_bilibili_qr_login,
    save_drama_cookies,
    search_short_dramas,
    start_bilibili_qr_login,
)

app = FastAPI(
    title="NovaCut AI Studio — Tải 4K • Dịch Lồng Tiếng • Phim Ngắn DramaHub A→Z • Phim AI 60fps • Live Đa Luồng FB/TikTok/YT",
    version="11.0.0",
)
app.include_router(muse_router)
app.include_router(film_router)
app.include_router(listening_router)
app.include_router(whatif_router)
app.include_router(github_router)


@app.middleware("http")
async def _no_cache_static_shell(request: Request, call_next):
    p = request.url.path
    is_shell = p in ("/", "/index.html") or p.endswith((".js", ".css", ".html"))
    if is_shell:
        # Strip conditional cache validators so Starlette StaticFiles always serves fresh 200 OK (never 304 stale HTML/CSS/JS!)
        request.scope["headers"] = [
            (k, v)
            for k, v in request.scope.get("headers", [])
            if k.lower() not in (b"if-none-match", b"if-modified-since")
        ]
    resp = await call_next(request)
    if is_shell:
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

AI_JOBS: dict[str, StudioJobStatus] = {}


def _ai_proj_dir(job_id: str) -> Path:
    d = AI_PROJECTS_DIR / job_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_ai_job(job: StudioJobStatus) -> None:
    (_ai_proj_dir(job.job_id) / "job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")


def _load_ai_jobs() -> None:
    for jf in sorted(AI_PROJECTS_DIR.glob("*/job.json"), reverse=True)[:30]:
        try:
            j = StudioJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
            if j.status in ("queued", "running"):
                j.status = "failed"
                j.error = "Tiến trình bị gián đoạn do khởi động lại máy chủ."
            AI_JOBS[j.job_id] = j
        except Exception:
            continue


@app.on_event("startup")
async def _on_startup() -> None:
    ensure_ffmpeg()
    get_output_root()
    _load_ai_jobs()
    publisher_manager.ensure_scheduler()
    drama_series_publisher.ensure_scheduler()
    telegram_daemon.sync_from_config()
    job_manager.schedule_resumable_jobs()


@app.get("/api/instance")
async def api_instance() -> dict:
    return {"app": "novacut", "instance": os.environ.get("NOVACUT_INSTANCE", "")}


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "app_version": "11.0.0",
        "output_root": str(get_output_root()),
        "dramahub_topics": DRAMAHUB_TOPICS,
        "dramahub_poster_styles": DRAMAHUB_POSTER_STYLES,
        "voices": SUPPORTED_VOICES,
        "narration_voices": NARRATION_VOICES,
        "whisper_models": WHISPER_MODELS,
        "source_languages": SOURCE_LANGUAGES,
        "target_languages": TARGET_LANGUAGES,
        "subtitle_themes": SUBTITLE_THEMES,
        "download_qualities": DOWNLOAD_QUALITIES,
        "story_presets": STORY_PRESETS,
        "dancer_presets": DANCER_PRESETS,
        "mc_presets": MC_AVATAR_PRESETS,
        "dance_styles": DANCE_STYLES,
        "builtin_beats": BUILTIN_BEATS,
        "color_grades": COLOR_GRADES,
        "cooking_presets": COOKING_VLOG_PRESETS,
        "motion_capabilities": motion_capabilities(),
        "hypercut_library_size": count_total_combinatorial_scenes(),
    }


# ==============================================================================
# 1. LOCAL FILE STORAGE, MEDIA VAULT & DESKTOP INTEGRATION
# ==============================================================================
class SetFolderRequest(BaseModel):
    path: str


class RevealRequest(BaseModel):
    path: Optional[str] = None


async def _desktop_call(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except (ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/storage/info")
async def api_storage_info(category: Optional[str] = None, media_type: Optional[str] = None):
    fin_dir = get_finished_folder()
    return {
        "output_root": str(get_output_root()),
        "finished_root": str(fin_dir),
        "files": await asyncio.to_thread(list_vault_files, category, media_type),
    }


class SaveFinishedRequest(BaseModel):
    path: str
    title: str = ""
    origin_label: str = "⭐ Video Đã Làm"
    job_id: str = ""


@app.post("/api/storage/save-finished")
async def api_save_to_finished(req: SaveFinishedRequest):
    if not req.path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn video cần lưu.")
    try:
        dest = await asyncio.to_thread(
            save_to_finished_collection,
            Path(req.path),
            req.title.strip() or None,
            req.origin_label or "⭐ Video Đã Làm",
            "finished",
            req.job_id or "",
        )
        return {"saved_path": str(dest), "name": dest.name}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/storage/sync-finished")
async def api_sync_finished():
    return await asyncio.to_thread(sync_existing_finished_videos)


@app.post("/api/storage/reveal-finished")
async def api_reveal_finished_folder():
    fin_dir = get_finished_folder()
    await _desktop_call(reveal_in_finder, str(fin_dir))
    return {"opened": str(fin_dir)}


@app.post("/api/storage/set-folder")
async def api_set_folder(req: SetFolderRequest):
    if not req.path.strip():
        raise HTTPException(status_code=400, detail="Đường dẫn thư mục không được để trống.")
    p = await _desktop_call(set_output_root, req.path)
    return {"output_root": str(p)}


@app.post("/api/storage/choose-folder")
async def api_choose_folder():
    chosen = await _desktop_call(choose_folder_via_finder)
    return {"output_root": str(chosen or get_output_root()), "changed": chosen is not None}


@app.post("/api/storage/reveal")
async def api_reveal_in_finder(req: RevealRequest):
    opened = await _desktop_call(reveal_in_finder, req.path)
    return {"opened": opened}


@app.post("/api/storage/save-to-downloads")
async def api_save_to_mac_downloads(req: RevealRequest):
    if not req.path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp cần lưu về Downloads.")
    try:
        saved = await asyncio.to_thread(copy_to_mac_downloads, req.path, True)
        return {"saved_path": saved}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _form_options(model: type[BaseModel], raw: str):
    """Return a useful client error without echoing the form or embedded API keys."""
    try:
        return model.model_validate_json(raw)
    except ValidationError as exc:
        err = exc.errors(include_input=False, include_url=False)[0]
        location = ".".join(map(str, err["loc"])) or "JSON"
        raise HTTPException(422, f"Thông số không hợp lệ tại {location}. Hãy kiểm tra lại.") from None


async def _stream_upload_to_disk(uf: UploadFile, dest: Path) -> Path:
    """Copy large spooled uploads off the event loop, publishing only complete files."""
    def copy():
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(f".{uuid.uuid4().hex}.part")
        try:
            with part.open("wb") as out:
                shutil.copyfileobj(uf.file, out, length=4 * 1024 * 1024)
                if out.tell() == 0:
                    raise HTTPException(400, "Tệp tải lên trống.")
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
    try:
        await asyncio.to_thread(copy)
    except OSError as exc:
        raise HTTPException(507, "Không lưu được tệp tải lên. Kiểm tra quyền ghi và dung lượng.") from exc
    return dest


def _media_type(path: Path) -> str:
    if path.suffix.lower() == ".srt":
        return "text/plain; charset=utf-8"
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


class PickLocalRequest(BaseModel):
    kind: str = "video"


# Permit previews from a second drive without granting access to the whole drive.
_picked_files: deque[Path] = deque(maxlen=128)


@app.post("/api/storage/pick-local-file")
async def api_pick_local_file(req: PickLocalRequest = PickLocalRequest()):
    """Select media on this computer without uploading it through HTTP."""
    picked = await _desktop_call(pick_local_file_via_finder, req.kind)
    if not picked:
        return {"picked": False}
    _picked_files.append(Path(picked["abs_path"]))
    q_path = urllib.parse.quote(picked["abs_path"], safe="")
    picked["picked"] = True
    picked["stream_url"] = f"/api/storage/stream-abs?path={q_path}"
    return picked


@app.get("/api/storage/stream-abs")
async def api_stream_abs_file(path: str, download: bool = False):
    p = Path(path).expanduser().resolve()
    roots = [Path.home().resolve(), get_output_root().resolve(), BASE_DIR / "workspace"]
    if sys.platform == "darwin":
        roots.append(Path("/Volumes"))
    authorized = p in _picked_files or any(p.is_relative_to(root) for root in roots)
    if not authorized or not p.is_file() or p.suffix.lower() not in MEDIA_EXT_TYPES:
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp đa phương tiện trên máy.")
    mime = _media_type(p)
    if download:
        return FileResponse(p, media_type=mime, filename=p.name)
    return FileResponse(p, media_type=mime)


class RenameVaultRequest(BaseModel):
    path: str
    new_name: str


@app.get("/api/storage/stats")
async def api_storage_stats():
    return await asyncio.to_thread(get_storage_disk_stats)


@app.post("/api/storage/rename")
async def api_storage_rename(req: RenameVaultRequest):
    try:
        return await asyncio.to_thread(rename_vault_file, req.path, req.new_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _check_idle(job) -> None:
    if job and job.status in ("running", "queued", "uploading"):
        raise HTTPException(409, "Tác vụ đang chạy. Hãy chờ hoàn tất trước khi thao tác.")


def _active_saves(category: str | None = None) -> bool:
    groups = {
        "downloads": [download_manager.items],
        "translated": [job_manager.jobs, narrator_manager.jobs, dramahub_manager.jobs],
        "ai_created": [AI_JOBS],
        "edited": [editor_manager.jobs, splicer_manager.jobs],
        "tts": [tts_manager.jobs],
    }
    for name, collections in groups.items():
        if category not in (None, "finished", "uploads", name):
            continue
        if any(j.status in ("queued", "running") for collection in collections for j in collection.values()):
            return True
    return False


class ClearCategoryRequest(BaseModel):
    category: Optional[str] = None


@app.post("/api/storage/delete")
async def api_storage_delete(req: RevealRequest):
    if not req.path:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp cần xoá.")
    try:
        await asyncio.to_thread(delete_vault_file, req.path)
        download_manager.prune_by_saved_path(req.path)
        job_manager.prune_by_saved_path(req.path)
        tts_manager.prune_by_saved_path(req.path)
        return {"deleted": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/storage/clear-category")
async def api_storage_clear_category(request: Request, req: ClearCategoryRequest):
    if "category" not in req.model_fields_set or (req.category is not None and req.category not in SUBFOLDER_MAP):
        raise HTTPException(400, "Hãy chọn một ngăn hợp lệ hoặc xác nhận xoá toàn bộ kho.")
    runner = getattr(getattr(request.app.state, 'muse_queue', None), 'runner', None)
    assembly = getattr(request.app.state, "muse_assembly", None)
    auto_film = getattr(request.app.state, "auto_film", None)
    joining = req.category in (None, "edited", "ai_created", "finished") and (
        (assembly and assembly.running) or (auto_film and auto_film.running)
    )
    if joining or _active_saves(req.category) or (req.category in (None, "ai_created") and runner and not runner.done()):
        raise HTTPException(409, "Đang có tác vụ lưu tệp vào kho. Hãy chờ hoàn tất trước khi dọn.")
    try:
        cnt = await asyncio.to_thread(clear_vault_category, req.category)
    except OSError as exc:
        raise HTTPException(400, "Không thể dọn hết tệp. Hãy kiểm tra quyền ghi của thư mục.") from exc
    if req.category in (None, "downloads"):
        await asyncio.to_thread(download_manager.clear_all, False)
    return {"deleted_count": cnt}


@app.post("/api/storage/clean-cache")
async def api_storage_clean_cache():
    if _active_saves() or editor_manager.cancel_events or splicer_manager._cancel_flags:
        raise HTTPException(409, "Chờ các tác vụ đang xử lý hoàn tất trước khi dọn bộ nhớ nháp.")
    return await asyncio.to_thread(clean_workspace_temp_cache)


@app.post("/api/storage/upload")
async def api_upload_to_vault(files: list[UploadFile] = File(...)):
    saved_items = []
    tmp_dir = BASE_DIR / "workspace" / "_tmp_vault"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    if any(Path(uf.filename or "").suffix.lower() not in MEDIA_EXT_TYPES for uf in files):
        raise HTTPException(400, "Hãy chọn tệp video, ảnh, âm thanh hoặc phụ đề được hỗ trợ.")
    for uf in files:
        fname = uf.filename or "uploaded_file.mp4"
        tmp_p = tmp_dir / f"{uuid.uuid4().hex}{Path(fname).suffix}"
        try:
            await _stream_upload_to_disk(uf, tmp_p)
            dest = await asyncio.to_thread(save_to_output_folder, tmp_p, "uploads", Path(fname).stem)
        finally:
            tmp_p.unlink(missing_ok=True)
        saved_items.append({"name": dest.name, "abs_path": str(dest)})

    return {"uploaded": saved_items, "files": await asyncio.to_thread(list_vault_files)}


@app.get("/api/storage/stream")
async def api_stream_vault_file(rel: str, download: bool = False):
    root = get_output_root().resolve()
    target = (root / rel).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.suffix.lower() not in MEDIA_EXT_TYPES:
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp trong kho lưu trữ.")
    mime = _media_type(target)
    if download:
        return FileResponse(target, media_type=mime, filename=target.name)
    return FileResponse(target, media_type=mime)


# ==============================================================================
# 2. UNIVERSAL 4K VIDEO & WEB DOWNLOADER
# ==============================================================================
@app.post("/api/downloader/probe")
async def api_probe_url(req: ProbeUrlRequest):
    try:
        return await asyncio.to_thread(probe_video_url, req.url, req.cookies_browser)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/downloader/start")
async def api_start_downloads(req: DirectDownloadRequest):
    clean = [u.strip() for u in req.urls if u and u.strip()]
    if not clean:
        raise HTTPException(status_code=400, detail="Vui lòng dán ít nhất 1 đường dẫn video.")
    if len(clean) > 20:
        raise HTTPException(400, "Mỗi lượt tải tối đa 20 đường dẫn.")
    items = download_manager.enqueue_downloads(req.model_copy(update={"urls": clean}))
    return {"count": len(items), "items": items}


@app.get("/api/downloader/list")
async def api_list_downloads():
    return download_manager.list_items()


@app.post("/api/downloader/clear")
async def api_clear_downloads():
    cnt = await asyncio.to_thread(download_manager.clear_all, True)
    return {"deleted_count": cnt, "skipped_count": len(download_manager.items)}


@app.delete("/api/downloader/{dl_id}")
async def api_delete_download_item(dl_id: str):
    _check_idle(download_manager.get_item(dl_id))
    ok = await asyncio.to_thread(download_manager.delete_item, dl_id, True)
    if not ok:
        raise HTTPException(status_code=404, detail="Mục tải này đã được xoá trước đó.")
    return {"deleted": dl_id}


@app.get("/api/downloader/{dl_id}")
async def api_get_download(dl_id: str):
    it = download_manager.get_item(dl_id)
    if not it:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục tải này.")
    return it


@app.get("/api/downloader/{dl_id}/file/{filename}")
async def api_serve_downloaded_file(dl_id: str, filename: str, download: bool = False):
    if filename not in ("media.mp4", "media.mp3", "media.wav"):
        raise HTTPException(status_code=404, detail="Tệp không hợp lệ.")
    fpath = DOWNLOADS_DIR / dl_id / filename
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")

    mtype = "video/mp4" if filename.endswith(".mp4") else ("audio/mpeg" if filename.endswith(".mp3") else "audio/wav")
    if download:
        it = download_manager.get_item(dl_id)
        raw_title = it.title if it else dl_id
        safe_title = "".join(c if c.isalnum() or c in " -_()[]" else "_" for c in raw_title).strip()[:75] or dl_id
        plat = f" [{it.platform}]" if (it and it.platform) else ""
        return FileResponse(fpath, media_type=mtype, filename=f"{safe_title}{plat}{Path(filename).suffix}")
    return FileResponse(fpath, media_type=mtype)


@app.post("/api/downloader/{dl_id}/translate")
async def api_translate_downloaded_item(dl_id: str, options: JobOptions = JobOptions()):
    it = download_manager.get_item(dl_id)
    if not it or it.status != "completed":
        raise HTTPException(status_code=404, detail="Video chưa tải xong.")
    src_file = DOWNLOADS_DIR / dl_id / it.media_filename
    if not src_file.exists() or it.is_audio_only:
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ tệp video.")

    job = job_manager.create_job(options=options, title=it.title, source_url=it.url)
    copied_path = (JOBS_DIR / job.job_id) / f"from_dl{src_file.suffix}"
    try:
        await asyncio.to_thread(fast_copy_file, src_file, copied_path)
    except OSError as exc:
        job_manager._update(job.job_id, status="failed", step="error", error=str(exc), message="Không sao chép được video.")
        raise HTTPException(507, "Không sao chép được video vào thư mục làm việc.") from exc
    asyncio.create_task(job_manager.run_upload_job(job.job_id, copied_path, f"{it.title}.mp4"))
    return job


# ==============================================================================
# 3. AI TRANSLATION, MULTI-VOICE DUBBING & MULTI-SUBTITLE STUDIO
# ==============================================================================
@app.get("/api/jobs")
async def list_jobs(include_segments: bool = False) -> list:
    jobs = job_manager.list_jobs()
    if include_segments:
        return jobs
    return [j.model_copy(update={"segments": []}) for j in jobs]


@app.post("/api/jobs/clear")
async def api_clear_jobs():
    cnt = await asyncio.to_thread(job_manager.clear_all_jobs, False)
    return {"deleted_count": cnt, "skipped_count": len(job_manager.jobs)}


@app.delete("/api/jobs/{job_id}")
async def api_delete_job(job_id: str):
    _check_idle(job_manager.get_job(job_id))
    ok = await asyncio.to_thread(job_manager.delete_job, job_id, False)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục dịch cần xoá.")
    return {"deleted": job_id}


@app.post("/api/jobs/{job_id}/retry")
async def api_retry_job(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình này.")
    _check_idle(job)
    job_manager.mark_rerender_queued(job_id)
    asyncio.create_task(job_manager.resume_existing_job(job_id))
    return job


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình này.")
    return job


@app.post("/api/jobs/url")
async def create_url_job(req: UrlJobRequest):
    if not req.url or not req.url.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập link video.")
    job = job_manager.create_job(options=req.options, title="Đang tải video gốc...", source_url=req.url.strip())
    asyncio.create_task(job_manager.run_url_job(job.job_id, req.url.strip()))
    return job


@app.post("/api/jobs/batch")
async def create_batch_url_jobs(req: BatchUrlJobRequest):
    clean_urls = [u.strip() for u in req.urls if u and u.strip()]
    if not clean_urls:
        raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất 1 đường dẫn video.")
    if len(clean_urls) > 15:
        raise HTTPException(400, "Mỗi lượt dịch tối đa 15 đường dẫn.")
    created_jobs = []
    for idx, url in enumerate(clean_urls, start=1):
        job = job_manager.create_job(
            options=req.options.model_copy(deep=True),
            title=f"[Hàng đợi #{idx}] {url[:42]}...",
            source_url=url,
        )
        asyncio.create_task(job_manager.run_url_job(job.job_id, url))
        created_jobs.append(job)
    return {"count": len(created_jobs), "jobs": created_jobs}


@app.post("/api/jobs/upload")
async def create_upload_job(
    file: Optional[UploadFile] = File(default=None),
    vault_path: str = Form(default=""),
    options_json: str = Form("{}"),
):
    opts = _form_options(JobOptions, options_json or "{}")
    if file and file.filename:
        if file.size == 0:
            raise HTTPException(400, "Tệp tải lên trống.")
        filename = file.filename
        suffix = Path(filename).suffix.lower() or ".mp4"
        job = job_manager.create_job(options=opts, title=Path(filename).stem)
        raw_upload_path = (JOBS_DIR / job.job_id) / f"uploaded_raw{suffix}"
        try:
            await _stream_upload_to_disk(file, raw_upload_path)
            await asyncio.to_thread(save_to_output_folder, raw_upload_path, "uploads", Path(filename).stem)
        except (HTTPException, OSError) as exc:
            job_manager._update(job.job_id, status="failed", step="error", error=str(exc), message="Không lưu được video.")
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(507, "Không lưu được video vào kho.") from exc
        asyncio.create_task(job_manager.run_upload_job(job.job_id, raw_upload_path, filename))
        return job

    if vault_path.strip():
        vp = Path(vault_path.strip()).expanduser().resolve()
        if not vp.is_file():
            raise HTTPException(status_code=404, detail="Tệp đã chọn không tồn tại.")
        job = job_manager.create_job(options=opts, title=vp.stem)
        copied = (JOBS_DIR / job.job_id) / f"from_vault{vp.suffix}"
        try:
            await asyncio.to_thread(fast_copy_file, vp, copied)
        except OSError as exc:
            job_manager._update(job.job_id, status="failed", step="error", error=str(exc), message="Không sao chép được video.")
            raise HTTPException(507, "Không sao chép được video vào thư mục làm việc.") from exc
        asyncio.create_task(job_manager.run_upload_job(job.job_id, copied, vp.name))
        return job

    raise HTTPException(status_code=400, detail="Hãy chọn tệp video từ máy hoặc từ Kho Tệp.")


class JobPreviewClipRequest(BaseModel):
    timestamp_sec: float = 0.0
    duration_sec: float = 5.0
    options: JobOptions


@app.post("/api/jobs/{job_id}/preview-clip")
async def preview_job_5s_clip(job_id: str, req: JobPreviewClipRequest):
    """
    Renders a real 5-second GPU FFmpeg preview clip at `timestamp_sec` in ~1.2s (even on 2-hour movies!)
    so the user can verify exact 1080p Frame + 2-Color Text + Draggable Logo + Dubbed Audio before full render.
    """
    import subprocess as _sp
    import tempfile as _tf
    from .config import ensure_ffmpeg as _ef
    from .media_utils import get_media_info as _gmi
    from .subtitles import render_final_video as _rfv, write_styled_ass as _wsa

    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình này.")
    job_dir = JOBS_DIR / job_id
    src_mp4 = job_dir / "source.mp4"
    if not src_mp4.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp video gốc.")

    def _build_5s() -> dict:
        ff, _ = _ef()
        info = _gmi(src_mp4)
        tot_dur = max(2.0, float(info.get("duration") or job.duration or 10.0))
        clip_dur = min(float(req.duration_sec), tot_dur)
        t0 = max(0.0, min(float(req.timestamp_sec), max(0.0, tot_dur - clip_dur)))

        tgt_lg = req.options.target_lang or job.options.target_lang or "vi"
        audio_src_mp4 = job_dir / f"output_{tgt_lg}.mp4"
        if not audio_src_mp4.exists():
            audio_src_mp4 = job_dir / "output.mp4"

        with _tf.TemporaryDirectory(prefix="novacut_prev5s_") as td:
            td_p = Path(td)
            slice_vid = td_p / "slice_vid.mp4"
            _sp.run(
                [
                    ff, "-y", "-v", "error",
                    "-ss", f"{t0:.3f}", "-t", f"{clip_dur:.3f}",
                    "-i", str(src_mp4),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k",
                    str(slice_vid),
                ],
                check=True,
                timeout=25,
            )
            slice_aud: Optional[Path] = None
            if req.options.output_mode in ("dub_only", "dub_and_sub") and audio_src_mp4.exists():
                cand_a = td_p / "slice_aud.m4a"
                try:
                    _sp.run(
                        [
                            ff, "-y", "-v", "error",
                            "-ss", f"{t0:.3f}", "-t", f"{clip_dur:.3f}",
                            "-i", str(audio_src_mp4),
                            "-vn", "-c:a", "aac", "-b:a", "160k",
                            str(cand_a),
                        ],
                        check=True,
                        timeout=15,
                    )
                    if cand_a.exists() and cand_a.stat().st_size > 512:
                        slice_aud = cand_a
                except Exception:
                    slice_aud = None

            ass_p: Optional[Path] = None
            if not req.options.fast_frame_only_no_sub and job.segments:
                shifted = []
                for s in job.segments:
                    st = s.dub_start if s.dub_start is not None else s.start
                    en = s.dub_end if s.dub_end is not None else s.end
                    if en > t0 and st < t0 + clip_dur:
                        cp = s.model_copy(deep=True)
                        cp.start = max(0.0, st - t0)
                        cp.end = min(clip_dur, en - t0)
                        cp.dub_start = cp.start
                        cp.dub_end = cp.end
                        shifted.append(cp)
                if shifted or req.options.scrolling_ticker_text or req.options.watermark_text:
                    ass_p = _wsa(
                        shifted,
                        td_p,
                        req.options,
                        int(info.get("width") or 1280),
                        int(info.get("height") or 720),
                        True,
                        clip_dur,
                        "prev.ass",
                        tgt_lg,
                    )

            out_prev = _rfv(
                slice_vid,
                td_p,
                req.options,
                slice_aud,
                ass_p,
                total_duration=clip_dur,
                output_filename="output_preview5s.mp4",
            )
            final_prev = job_dir / "output_preview5s.mp4"
            fast_copy_file(out_prev, final_prev)
            return {
                "preview_url": f"/api/jobs/{job_id}/media/output_preview5s.mp4?v={int(time.time() * 1000)}",
                "start_sec": round(t0, 2),
                "duration_sec": round(clip_dur, 2),
            }

    try:
        return await asyncio.to_thread(_build_5s)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể tạo đoạn xem thử 5s: {exc}") from exc


class SingleLinePreviewRequest(BaseModel):
    text: str
    target_lang: str = "vi"
    voice_id: str = ""
    gender: str = "female"
    emotion_override: str = "auto"
    base_speech_rate: int = 0


@app.post("/api/tts/preview-line")
async def api_preview_single_tts_line(req: SingleLinePreviewRequest):
    from fastapi.responses import Response
    from .dubber import synthesize_single_line_preview

    try:
        wav_bytes = await synthesize_single_line_preview(
            raw_text=req.text,
            target_lang=req.target_lang,
            voice_id=req.voice_id,
            gender=req.gender,
            emotion_override=req.emotion_override,
            base_speech_rate=req.base_speech_rate,
        )
        return Response(content=wav_bytes, media_type="audio/wav")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/rerender")
async def rerender_job(job_id: str, req: RerenderRequest):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình này.")
    if job.status in ("running", "queued"):
        raise HTTPException(status_code=409, detail="Tiến trình đang chạy.")
    job_manager.mark_rerender_queued(job_id)
    asyncio.create_task(job_manager.rerender_job(job_id, req.segments, req.options))
    return job_manager.get_job(job_id)


SAFE_SUB_FILE_RE = re.compile(r"^subtitles_[a-zA-Z0-9_\-]+\.(srt|vtt)$")
SAFE_VID_FILE_RE = re.compile(r"^output(?:_[a-zA-Z0-9_\-]+)?\.mp4$")
SAFE_AUD_FILE_RE = re.compile(r"^mixed_dub(?:_[a-zA-Z0-9_\-]+)?\.wav$")


@app.get("/api/jobs/{job_id}/media/{filename}")
async def serve_job_media(job_id: str, filename: str, download: bool = False):
    if filename == "source.mp4" or SAFE_VID_FILE_RE.match(filename):
        media_type = "video/mp4"
    elif SAFE_AUD_FILE_RE.match(filename):
        media_type = "audio/wav"
    elif SAFE_SUB_FILE_RE.match(filename):
        media_type = "text/vtt; charset=utf-8" if filename.endswith(".vtt") else "text/plain; charset=utf-8"
    else:
        raise HTTPException(status_code=404, detail="Tệp không hợp lệ.")

    fpath = JOBS_DIR / job_id / filename
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")

    job = job_manager.get_job(job_id)
    safe_stem = "".join(c if c.isalnum() or c in " -_()" else "_" for c in (job.title if job else job_id)).strip()[:60] or job_id
    if download:
        suffix_tag = filename.replace("subtitles_", "").replace("output.mp4", f"{job.options.target_lang if job else 'vi'}.mp4")
        return FileResponse(fpath, media_type=media_type, filename=f"{safe_stem}_{suffix_tag}")
    return FileResponse(fpath, media_type=media_type)


# ==============================================================================
# 3B. STANDALONE MULTI-LANGUAGE AI TTS VOICE STUDIO
# ==============================================================================
@app.post("/api/tts/generate")
async def api_tts_generate(
    request_json: str = Form(...),
    bgm_file: Optional[UploadFile] = File(default=None),
):
    req = _form_options(TTSGenerateRequest, request_json)
    bgm_path: Optional[Path] = None
    if bgm_file and bgm_file.filename:
        ext = Path(bgm_file.filename).suffix.lower() or ".mp3"
        bgm_path = TTS_DIR / f"bgm_{uuid.uuid4().hex[:6]}{ext}"
        await _stream_upload_to_disk(bgm_file, bgm_path)
    try:
        return tts_manager.start_job(req, bgm_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/tts/list")
async def api_tts_list():
    return tts_manager.list_jobs()


@app.post("/api/tts/clear")
async def api_tts_clear():
    cnt = await asyncio.to_thread(tts_manager.clear_all_jobs, False)
    return {"deleted_count": cnt, "skipped_count": len(tts_manager.jobs)}


@app.delete("/api/tts/{tts_id}")
async def api_tts_delete(tts_id: str):
    _check_idle(tts_manager.get_job(tts_id))
    ok = await asyncio.to_thread(tts_manager.delete_job, tts_id, False)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản thu TTS cần xoá.")
    return {"deleted": tts_id}


@app.get("/api/tts/{tts_id}")
async def api_tts_get(tts_id: str):
    j = tts_manager.get_job(tts_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản thu TTS này.")
    return j


@app.get("/api/tts/{tts_id}/file/{filename}")
async def api_tts_serve_file(tts_id: str, filename: str, download: bool = False):
    if filename not in ("tts_output.mp3", "tts_output.wav", "tts_subtitles.srt"):
        raise HTTPException(status_code=404, detail="Tệp không hợp lệ.")
    fpath = TTS_DIR / tts_id / filename
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")
    mime = "audio/mpeg" if filename.endswith(".mp3") else ("audio/wav" if filename.endswith(".wav") else "text/plain; charset=utf-8")
    if download:
        j = tts_manager.get_job(tts_id)
        stem = "".join(c if c.isalnum() or c in " -_()" else "_" for c in (j.title if j else tts_id)).strip()[:60] or tts_id
        ext = Path(filename).suffix
        return FileResponse(fpath, media_type=mime, filename=f"{stem}{ext}")
    return FileResponse(fpath, media_type=mime)


# ==============================================================================
# 4. PRO VIDEO EDITOR, MULTI-LOGO LAYER CANVAS, BLUR & MUSIC CHANGER
# ==============================================================================
@app.post("/api/editor/upload-logo")
async def api_editor_upload_logo(logo: UploadFile = File(...)):
    ext = Path(logo.filename or "logo.png").suffix.lower() or ".png"
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        ext = ".png"
    fname = f"logo_{int(time.time() * 1000)}_{uuid.uuid4().hex[:5]}{ext}"
    dest = LOGO_ASSETS_DIR / fname
    await _stream_upload_to_disk(logo, dest)
    await asyncio.to_thread(save_to_output_folder, dest, "uploads", f"logo_{Path(logo.filename or 'logo').stem}")
    return {
        "logo_id": fname,
        "name": logo.filename or fname,
        "logo_path": str(dest),
        "preview_url": f"/api/editor/logo-preview/{fname}",
    }


@app.get("/api/editor/logo-preview/{filename}")
async def api_editor_logo_preview(filename: str):
    if "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Tên tệp không hợp lệ.")
    p = LOGO_ASSETS_DIR / filename
    if not p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh logo.")
    ext = p.suffix.lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    return FileResponse(p, media_type=mime)


@app.post("/api/editor/run")
async def api_run_video_editor(
    options_json: str = Form(...),
    video_file: Optional[UploadFile] = File(default=None),
    vault_video_path: str = Form(default=""),
    logo_file: Optional[UploadFile] = File(default=None),
    bgm_file: Optional[UploadFile] = File(default=None),
    vault_bgm_path: str = Form(default=""),
    bg_file: Optional[UploadFile] = File(default=None),
):
    opts = _form_options(VideoEditOptions, options_json)
    prep_dir = EDITS_DIR / f"prep_{uuid.uuid4().hex[:6]}"
    prep_dir.mkdir(parents=True, exist_ok=True)

    src_video: Optional[Path] = None
    if video_file and video_file.filename:
        ext = Path(video_file.filename).suffix.lower() or ".mp4"
        src_video = prep_dir / f"in_video{ext}"
        await _stream_upload_to_disk(video_file, src_video)
        await asyncio.to_thread(save_to_output_folder, src_video, "uploads", Path(video_file.filename).stem)
    elif vault_video_path.strip():
        cand = Path(vault_video_path.strip()).expanduser().resolve()
        if cand.is_file():
            src_video = cand

    if src_video is None or not src_video.exists():
        raise HTTPException(status_code=400, detail="Vui lòng chọn tệp video cần chỉnh sửa / xoá logo / làm mờ.")

    logo_path: Optional[Path] = None
    if logo_file and logo_file.filename:
        ext = Path(logo_file.filename).suffix.lower() or ".png"
        logo_path = prep_dir / f"logo{ext}"
        await _stream_upload_to_disk(logo_file, logo_path)
        await asyncio.to_thread(save_to_output_folder, logo_path, "uploads", f"logo_{Path(logo_file.filename).stem}")

    bgm_path: Optional[Path] = None
    if bgm_file and bgm_file.filename:
        ext = Path(bgm_file.filename).suffix.lower() or ".mp3"
        bgm_path = prep_dir / f"bgm{ext}"
        await _stream_upload_to_disk(bgm_file, bgm_path)
    elif vault_bgm_path.strip():
        cand_a = Path(vault_bgm_path.strip()).expanduser().resolve()
        if cand_a.is_file():
            bgm_path = cand_a

    bg_image_path: Optional[Path] = None
    if bg_file and bg_file.filename:
        ext = Path(bg_file.filename).suffix.lower() or ".jpg"
        bg_image_path = prep_dir / f"custom_bg{ext}"
        await _stream_upload_to_disk(bg_file, bg_image_path)

    if not opts.title or opts.title in ("Video Đã Chỉnh Sửa", "Video_Da_Edit_Xoa_Logo"):
        opts.title = f"{src_video.stem}_Edited"

    return editor_manager.start_edit(src_video, opts, logo_path, bgm_path, bg_image_path)


@app.post("/api/editor/{edit_id}/cancel")
async def api_cancel_edit(edit_id: str):
    j = editor_manager.cancel_job(edit_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình chỉnh sửa.")
    return j


class QuickToolRequest(BaseModel):
    video_path: str
    timestamp_sec: float = 1.0


@app.post("/api/editor/snapshot")
async def api_editor_snapshot(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn một video từ Kho Tệp hoặc máy tính trước khi chụp khung hình.")
    try:
        saved = await asyncio.to_thread(extract_snapshot_png, vp, req.timestamp_sec)
    except (RuntimeError, ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"saved_path": str(saved), "name": saved.name}


@app.post("/api/editor/extract-mp3")
async def api_editor_extract_mp3(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn một video từ Kho Tệp hoặc máy tính trước khi tách nhạc MP3.")
    try:
        saved = await asyncio.to_thread(extract_video_mp3, vp)
    except (RuntimeError, ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"saved_path": str(saved), "name": saved.name}


@app.post("/api/editor/separate-vocals")
async def api_editor_separate_vocals(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video trước khi tách giọng nói gốc.")
    try:
        return await asyncio.to_thread(separate_media_vocals, vp, True, True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class LogoPathRequest(BaseModel):
    logo_path: str


@app.post("/api/editor/logo-remove-bg")
async def api_editor_logo_remove_bg(req: LogoPathRequest):
    src_p = Path(req.logo_path).expanduser().resolve()
    if not src_p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp ảnh Logo để tách nền.")
    fname = f"logo_nobg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.png"
    dest = LOGO_ASSETS_DIR / fname
    try:
        await asyncio.to_thread(remove_logo_background_rembg, src_p, dest)
        await asyncio.to_thread(save_to_output_folder, dest, "uploads", f"Logo_TachNen_{src_p.stem[:30]}")
        return {
            "logo_id": fname,
            "name": f"{src_p.stem}_NoBG.png",
            "logo_path": str(dest),
            "preview_url": f"/api/editor/logo-preview/{fname}",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/powertools/jumpcut-silence")
async def api_powertools_jumpcut(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video trước khi cắt khoảng lặng.")
    try:
        return await asyncio.to_thread(run_auto_editor_jumpcut, vp)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/powertools/split-scenes")
async def api_powertools_split_scenes(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video trước khi tự cắt tách cảnh.")
    try:
        return await asyncio.to_thread(run_pyscenedetect_highlights, vp, 5)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/powertools/smart-face-916")
async def api_powertools_smart_face_916(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video trước khi cắt dọc 9:16 bám khuôn mặt.")
    try:
        return await asyncio.to_thread(run_opencv_smart_face_916, vp)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/powertools/studio-audio")
async def api_powertools_studio_audio(req: QuickToolRequest):
    vp = Path(req.video_path).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video trước khi lọc ồn & nâng cấp âm thanh.")
    try:
        return await asyncio.to_thread(run_spotify_pedalboard_mastering, vp, True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class YtAuditRequest(BaseModel):
    job_id: str = ""
    video_path: str = ""
    options_preview: Optional[dict] = None


class YtCondenseRecapRequest(BaseModel):
    video_path: str
    target_minutes: float = 4.0
    clip_len_sec: float = 3.6
    bgm_mood: str = "suspense_thriller"
    frame_top_text: str = "Tóm Tắt & Phân Tích Phim [Chọn Lọc] Không Thể Rời Mắt"
    frame_bottom_text: str = "Review Phim: [Bản Bình Luận Fair-Use] (HD)"
    blur_bottom_hardsub: bool = True


@app.get("/api/yt-reup/rules")
async def api_yt_reup_rules():
    return YOUTUBE_COPYRIGHT_RULES_GUIDE


@app.post("/api/yt-reup/audit")
async def api_yt_reup_audit(req: YtAuditRequest):
    j_data: Optional[dict] = None
    vp: Optional[Path] = None
    if req.job_id.strip():
        job = job_manager.get_job(req.job_id.strip())
        if job:
            j_data = job.model_dump()
            cand = Path(job.saved_disk_path or "") if job.saved_disk_path else (JOBS_DIR / job.job_id / "output.mp4")
            if cand.is_file():
                vp = cand
    if req.options_preview:
        j_data = j_data or {"duration": 0.0, "options": req.options_preview}
        j_data["options"] = req.options_preview
    if req.video_path.strip() and vp is None:
        cand_v = Path(req.video_path.strip()).expanduser().resolve()
        if cand_v.is_file():
            vp = cand_v
    return await asyncio.to_thread(audit_youtube_copyright_safety, vp, j_data)


@app.post("/api/yt-reup/rewrite-job/{job_id}")
async def api_yt_rewrite_job_fair_use(job_id: str):
    job = job_manager.get_job(job_id)
    if not job or not job.segments:
        raise HTTPException(status_code=404, detail="Chưa có danh sách lời thoại để chuyển thể Review.")
    tgt = job.options.target_lang or "vi"
    rewritten = await asyncio.to_thread(
        transform_segments_to_fair_use_review,
        job.segments,
        job.title,
        tgt,
        None,
    )
    job.segments = rewritten
    job.options.yt_reup_mode = "full_fair_use_review"
    job_manager._save_state(job)
    return job


@app.post("/api/yt-reup/condense-recap")
async def api_yt_condense_recap(req: YtCondenseRecapRequest):
    vp = Path(req.video_path.strip()).expanduser().resolve()
    if not vp.is_file():
        raise HTTPException(status_code=404, detail="Hãy chọn 1 video phim từ Kho Tệp trước khi rút gọn tóm tắt.")
    try:
        return await asyncio.to_thread(
            condense_movie_to_fair_use_recap,
            vp,
            req.target_minutes,
            req.clip_len_sec,
            req.bgm_mood,
            req.frame_top_text,
            req.frame_bottom_text,
            req.blur_bottom_hardsub,
            None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/viral/blueprint")
async def api_viral_blueprint(req: ViralBlueprintRequest):
    try:
        return await asyncio.to_thread(generate_viral_blueprint, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ==============================================================================
# 4B. SEND CONTENT -> AI READS IN VIDEO + AUTO-ALIGNED BURNED SUBTITLES
# ==============================================================================
@app.post("/api/narrator/run")
async def api_run_video_narrator(
    request_json: str = Form(...),
    video_file: Optional[UploadFile] = File(default=None),
    vault_video_path: str = Form(default=""),
):
    req = _form_options(VideoNarrateRequest, request_json)
    src_video: Optional[Path] = None
    if video_file and video_file.filename:
        ext = Path(video_file.filename).suffix.lower() or ".mp4"
        src_video = NARRATOR_DIR / f"up_{uuid.uuid4().hex[:6]}{ext}"
        await _stream_upload_to_disk(video_file, src_video)
        await asyncio.to_thread(save_to_output_folder, src_video, "uploads", Path(video_file.filename).stem)
    elif vault_video_path.strip():
        cand = Path(vault_video_path.strip()).expanduser().resolve()
        if cand.is_file():
            src_video = cand

    try:
        return narrator_manager.start_job(req, src_video)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/narrator/list")
async def api_narrator_list():
    return narrator_manager.list_jobs()


@app.get("/api/narrator/{nar_id}")
async def api_narrator_get(nar_id: str):
    j = narrator_manager.get_job(nar_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình thuyết minh.")
    return j


@app.get("/api/narrator/{nar_id}/file/{filename}")
async def api_narrator_file(nar_id: str, filename: str, download: bool = False):
    if filename not in ("narrated.mp4", "narrated.srt", "narrated_master.wav"):
        raise HTTPException(status_code=404, detail="Tệp không hợp lệ.")
    fpath = NARRATOR_DIR / nar_id / filename
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")
    mime = "video/mp4" if filename.endswith(".mp4") else ("text/plain; charset=utf-8" if filename.endswith(".srt") else "audio/wav")
    if download:
        j = narrator_manager.get_job(nar_id)
        stem = "".join(c if c.isalnum() or c in " -_()" else "_" for c in (j.title if j else nar_id)).strip()[:60] or nar_id
        return FileResponse(fpath, media_type=mime, filename=f"{stem}{Path(filename).suffix}")
    return FileResponse(fpath, media_type=mime)


@app.get("/api/editor/companion-srt")
async def api_editor_companion_srt(video_path: str):
    vp = Path(video_path).expanduser().resolve()
    if not vp.is_file():
        return {"found": False, "has_clean_source": False, "srt_text": "", "srt_path": ""}
    bundle = await asyncio.to_thread(resolve_protected_subtitle_bundle, vp)
    srt_txt = (bundle.get("srt_text") or "").strip()
    has_clean = bool(bundle.get("clean_video") and Path(bundle["clean_video"]).is_file())
    srt_p = str(bundle.get("srt_path") or "")
    return {
        "found": bool(srt_txt),
        "has_clean_source": has_clean,
        "srt_text": srt_txt,
        "srt_path": srt_p,
    }


@app.get("/api/editor/list")
async def api_list_edits():
    return editor_manager.list_jobs()


@app.get("/api/editor/{edit_id}")
async def api_get_edit(edit_id: str):
    j = editor_manager.get_job(edit_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình chỉnh sửa.")
    return j


@app.get("/api/editor/{edit_id}/edited.mp4")
async def api_serve_edited_mp4(edit_id: str, download: bool = False):
    j = editor_manager.get_job(edit_id)
    fpath = EDITS_DIR / edit_id / "edited.mp4"
    if not fpath.is_file() and j and j.status == "completed" and j.saved_disk_path:
        fpath = Path(j.saved_disk_path)
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")
    if download:
        stem = "".join(c if c.isalnum() or c in " -_()" else "_" for c in (j.title if j else edit_id)).strip()[:65]
        return FileResponse(fpath, media_type="video/mp4", filename=f"{stem}.mp4")
    return FileResponse(fpath, media_type="video/mp4")


# ==============================================================================
# 5. UNIFIED AI VIDEO CREATOR HUB (Prompt Builder • Veo 3 • Muse • Kling • Dancer • MC)
# ==============================================================================
class CustomPromptFormRequest(BaseModel):
    subject: str = ""
    action: str = ""
    environment: str = ""
    camera: str = "Smooth 35mm gimbal tracking shot, shallow depth of field"
    lighting: str = "Golden hour volumetric lighting, photorealistic 8k RAW"
    negative: str = "blurry, deformed hands, extra fingers, watermark, text, low quality"


@app.post("/api/creator/build-form-prompt")
async def api_build_form_prompt(req: CustomPromptFormRequest):
    sub_en = await asyncio.to_thread(_translate_to_en, req.subject) if req.subject else "A charismatic young woman"
    act_en = await asyncio.to_thread(_translate_to_en, req.action) if req.action else "walking gracefully and smiling naturally"
    env_en = await asyncio.to_thread(_translate_to_en, req.environment) if req.environment else "in a cinematic neon-lit modern street at night"
    veo_prompt = f"{sub_en}, {act_en}, {env_en}. Camera: {req.camera}. Lighting & Style: {req.lighting}, natural physics, 24fps cinema."
    muse_prompt = f"{sub_en}, natural facial expression and fluid human body motion: {act_en}, {env_en}."
    return {
        "veo3_prompt": veo_prompt,
        "muse_prompt": muse_prompt,
        "kling_prompt": f"{veo_prompt} --neg {req.negative}",
        "negative_prompt": req.negative,
    }


@app.post("/api/creator/prompts", response_model=PromptDirectorResponse)
async def api_creator_prompts(req: PromptDirectorRequest):
    res = await asyncio.to_thread(build_storyboard_prompts, req)
    if req.dialogue_mode:
        roles = ["narrator", "female_lead", "male_lead", "female_lead"]
        for i, sc in enumerate(res.scenes):
            sc.speaker_role = roles[i % len(roles)]  # type: ignore[assignment]
    return res


@app.post("/api/creator/hypercut-plan")
async def api_creator_hypercut_plan(req: HyperCutPlanRequest):
    char_en = await asyncio.to_thread(_translate_to_en, req.character_desc.strip()) if req.character_desc.strip() else ""
    topic_en = await asyncio.to_thread(_translate_to_en, req.topic_vi.strip()) if req.topic_vi.strip() else ""
    raw_plan = await asyncio.to_thread(
        generate_thousand_scene_plan,
        req.domain,
        req.duration_seconds,
        req.cut_cadence,
        char_en,
        "",
        req.topic_vi,
        topic_en,
        req.seed,
    )
    cam_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left", "drift_up"]
    scenes = [
        ScenePlan(
            scene_number=item["shot_index"],
            title=f"{item['scene_code']} • {item['title_vi']}",
            narration="",
            veo3_prompt=item["image_prompt"],
            muse_prompt=item["motion_prompt"],
            camera_motion=cam_cycle[idx % len(cam_cycle)],  # type: ignore[arg-type]
            duration_hint=float(item["dur"]),
        )
        for idx, item in enumerate(raw_plan)
    ]
    return {
        "ok": True,
        "total_library_combinations": count_total_combinatorial_scenes(),
        "shot_count": len(scenes),
        "avg_shot_seconds": cadence_target_seconds(req.cut_cadence),
        "story_title": (req.topic_vi.strip() or f"Siêu Dựng {len(scenes)} Cảnh Nhịp 1 Giây")[:56],
        "character_bible": char_en or "Real 23-year-old Vietnamese protagonist, candid smartphone skin texture & sharp room background",
        "scenes": scenes,
    }


@app.get("/api/memory/profiles")
async def api_list_memory_profiles():
    return continuity_manager.list_profiles()


@app.get("/api/memory/batches")
async def api_list_memory_batches():
    return continuity_manager.list_batches()


@app.post("/api/memory/batch-generate")
async def api_generate_seamless_batch(req: BatchContinuityRequest):
    return await asyncio.to_thread(continuity_manager.generate_seamless_batch, req)


@app.delete("/api/memory/profiles/{profile_id}")
async def api_delete_memory_profile(profile_id: str):
    ok = continuity_manager.delete_profile(profile_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ lịch sử.")
    return {"deleted": profile_id}


@app.get("/api/creator/jobs")
async def api_creator_list_jobs():
    for jf in sorted(AI_PROJECTS_DIR.glob("*/job.json"), reverse=True)[:30]:
        jid = jf.parent.name
        if jid not in AI_JOBS:
            try:
                AI_JOBS[jid] = StudioJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
    return sorted(AI_JOBS.values(), key=lambda j: j.job_id, reverse=True)[:25]


@app.get("/api/creator/jobs/{job_id}")
async def api_creator_get_job(job_id: str):
    j = AI_JOBS.get(job_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án AI.")
    return j


@app.delete("/api/creator/jobs/{job_id}")
async def api_creator_delete_job(job_id: str):
    if "/" in job_id or ".." in job_id:
        raise HTTPException(status_code=400, detail="ID không hợp lệ.")
    if job_id not in AI_JOBS:
        raise HTTPException(404, "Không tìm thấy dự án AI.")
    _check_idle(AI_JOBS[job_id])
    AI_JOBS.pop(job_id, None)
    pdir = AI_PROJECTS_DIR / job_id
    if pdir.exists():
        shutil.rmtree(pdir, ignore_errors=True)
    return {"deleted": job_id}


@app.post("/api/creator/story")
async def api_creator_story(req: StoryVideoRequest):
    job_id = f"ai-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(job_id)
    job = StudioJobStatus(
        job_id=job_id, kind="story", status="running", progress=3, message="Đang khởi tạo đoàn làm phim AI...", title=req.story_title, scenes=req.scenes
    )
    AI_JOBS[job_id] = job
    _save_ai_job(job)

    async def _runner() -> None:
        try:
            def _cb(pct: int, msg: str) -> None:
                job.progress = max(3, min(99, pct))
                job.message = msg
                _save_ai_job(job)

            res = await create_seamless_story_movie(req, pdir, uploaded_clips=None, progress_cb=_cb)
            saved_disk = await asyncio.to_thread(save_to_output_folder, res["output_mp4"], "ai_created", req.story_title)
            job.saved_disk_path = str(saved_disk)
            first_prev = (pdir / res["preview_images"][0]) if res.get("preview_images") else None
            continuity_manager.record_rendered_video(
                req.profile_id,
                req.story_title,
                str(saved_disk),
                str(first_prev) if (first_prev and first_prev.exists()) else None,
            )
            ts_q = int(time.time())
            job.output_video_url = f"/api/creator/jobs/{job_id}/media/output.mp4?v={ts_q}"
            job.srt_url = f"/api/creator/jobs/{job_id}/media/story.srt?v={ts_q}"
            if res.get("thumbnail"):
                job.thumbnail_url = f"/api/creator/jobs/{job_id}/media/{res['thumbnail']}?v={ts_q}"
            if (pdir / "pose_01.jpg").exists():
                job.dressed_model_path = str((pdir / "pose_01.jpg").resolve())
            job.preview_images = [f"/api/creator/jobs/{job_id}/media/{fn}" for fn in res.get("preview_images", [])]
            job.status = "completed"
            job.progress = 100
            job.message = f"Đã dựng xong phim & lưu vào thư mục: {saved_disk.name}"
            _save_ai_job(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            _save_ai_job(job)

    asyncio.create_task(_runner())
    return job


class SaveGpuTokensRequest(BaseModel):
    hf_token: Optional[str] = None
    fal_api_key: Optional[str] = None


@app.post("/api/creator/save-gpu-tokens")
async def api_creator_save_gpu_tokens(req: SaveGpuTokensRequest):
    import httpx

    cfg = load_ai_connections()
    if req.hf_token is not None:
        cfg.hf_token = req.hf_token.strip()
    if req.fal_api_key is not None:
        cfg.fal_api_key = req.fal_api_key.strip()
    saved = save_ai_connections(cfg)
    try:
        from .ai_creator.video_engines import reset_anon_zerogpu_cooldown

        reset_anon_zerogpu_cooldown()
    except Exception:
        pass

    hf_username = ""
    if saved.hf_token.strip().startswith("hf_"):
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                wr = await client.get(
                    "https://huggingface.co/api/whoami-v2",
                    headers={"Authorization": f"Bearer {saved.hf_token.strip()}"},
                )
                if wr.status_code == 200:
                    hf_username = str(wr.json().get("name") or "")
        except Exception:
            pass

    return {
        "ok": True,
        "hf_connected": bool(saved.hf_token.strip()),
        "hf_username": hf_username,
        "fal_connected": bool(saved.fal_api_key.strip()),
    }


@app.get("/api/creator/realistic-model-preview/{preset_id}")
async def api_creator_realistic_model_preview(preset_id: str):
    from .ai_creator.video_engines import get_realistic_models_cache_dir

    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "", preset_id or "") or "tt_shop_hallway_camisole"
    cdir = get_realistic_models_cache_dir()
    for cand in (cdir / f"{safe_id}.jpg", cdir / "default_real_viet_model.jpg"):
        if cand.exists() and cand.stat().st_size > 5000:
            return FileResponse(
                str(cand),
                media_type="image/jpeg",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )
    raise HTTPException(status_code=404, detail="Chưa có ảnh mẫu người thật cho preset này.")


@app.post("/api/creator/tryon-preview")
async def api_creator_tryon_preview(
    request_json: str = Form(...),
    photo: Optional[UploadFile] = File(default=None),
    garment: Optional[UploadFile] = File(default=None),
):
    req = _form_options(DanceGenerateRequest, request_json)
    preview_id = f"tryon-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(preview_id)

    photo_path: Optional[Path] = None
    if photo and photo.filename:
        photo_path = pdir / f"user_char{Path(photo.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(photo, photo_path)

    garment_path: Optional[Path] = None
    if garment and garment.filename:
        garment_path = pdir / f"user_garment{Path(garment.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(garment, garment_path)

    try:
        w, h = target_dimensions(req.aspect_ratio)
        # Force fresh generation/try-on when user explicitly clicks preview
        req.precomputed_model_path = ""
        final_img, prev_files, vton_used = await prepare_fashion_model_portrait(
            req=req,
            proj_dir=pdir,
            width=w,
            height=h,
            uploaded_photo=photo_path,
            uploaded_garment=garment_path,
            progress_cb=None,
        )
        saved_disk = await asyncio.to_thread(
            save_to_output_folder,
            final_img,
            "ai_created",
            f"Mau_Mac_Thu_Do_{int(time.time())}",
        )
        ts_q = int(time.time() * 1000)
        return {
            "ok": True,
            "preview_id": preview_id,
            "model_abs_path": str(saved_disk),
            "preview_url": f"/api/creator/jobs/{preview_id}/media/{final_img.name}?v={ts_q}",
            "gallery_urls": [f"/api/creator/jobs/{preview_id}/media/{fn}?v={ts_q}" for fn in prev_files],
            "engine_used": vton_used or "Z-Image Realism • Người Thật Quay iPhone 9:16",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/creator/dance")
async def api_creator_dance(
    request_json: str = Form(...),
    photo: Optional[UploadFile] = File(default=None),
    music: Optional[UploadFile] = File(default=None),
    garment: Optional[UploadFile] = File(default=None),
    driving_video: Optional[UploadFile] = File(default=None),
):
    req = _form_options(DanceGenerateRequest, request_json)
    job_id = f"ai-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(job_id)

    photo_path: Optional[Path] = None
    if photo and photo.filename:
        photo_path = pdir / f"user_char{Path(photo.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(photo, photo_path)
        await asyncio.to_thread(save_to_output_folder, photo_path, "uploads", Path(photo.filename).stem)

    garment_path: Optional[Path] = None
    if garment and garment.filename:
        garment_path = pdir / f"user_garment{Path(garment.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(garment, garment_path)
        await asyncio.to_thread(save_to_output_folder, garment_path, "uploads", f"QuanAo_{Path(garment.filename).stem}")

    music_path: Optional[Path] = None
    if music and music.filename:
        music_path = pdir / f"user_music{Path(music.filename).suffix.lower() or '.mp3'}"
        await _stream_upload_to_disk(music, music_path)

    driving_path: Optional[Path] = None
    if driving_video and driving_video.filename:
        driving_path = pdir / f"user_driving{Path(driving_video.filename).suffix.lower() or '.mp4'}"
        await _stream_upload_to_disk(driving_video, driving_path)

    job = StudioJobStatus(
        job_id=job_id,
        kind="dance",
        status="running",
        progress=4,
        message="Đang chuẩn bị người mẫu mặc trang phục & phân tích nhịp nhạc...",
        title=req.title,
    )
    AI_JOBS[job_id] = job
    _save_ai_job(job)

    async def _runner() -> None:
        try:
            def _cb(pct: int, msg: str) -> None:
                job.progress = max(4, min(99, pct))
                job.message = msg
                _save_ai_job(job)

            res = await create_female_dance_video(
                req,
                pdir,
                photo_path,
                music_path,
                _cb,
                uploaded_garment=garment_path,
                uploaded_driving_video=driving_path,
            )
            saved_disk = await asyncio.to_thread(save_to_output_folder, res["output_mp4"], "ai_created", req.title)
            job.saved_disk_path = str(saved_disk)
            ts_q = int(time.time())
            job.output_video_url = f"/api/creator/jobs/{job_id}/media/output.mp4?v={ts_q}"
            if res.get("thumbnail"):
                job.thumbnail_url = f"/api/creator/jobs/{job_id}/media/{res['thumbnail']}?v={ts_q}"
            if (pdir / "pose_01.jpg").exists():
                job.dressed_model_path = str((pdir / "pose_01.jpg").resolve())
            job.preview_images = [f"/api/creator/jobs/{job_id}/media/{fn}" for fn in res.get("preview_images", [])]
            job.bpm_detected = res.get("bpm")
            job.shop_caption_pack = res.get("shop_caption_pack")
            job.is_real_motion = bool(res.get("is_real_motion", True))
            job.motion_engine_used = str(res.get("motion_engine_used") or res.get("engine_used") or "")
            job.motion_warning = res.get("motion_warning")
            job.status = "completed"
            job.progress = 100
            eng_tag = f" • {job.motion_engine_used}" if job.motion_engine_used else ""
            job.message = f"✅ Hoàn tất Video Người Mẫu Nhảy Bán Hàng ({res.get('bpm')} BPM{eng_tag}) & đã lưu: {saved_disk.name}"
            _save_ai_job(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            _save_ai_job(job)

    asyncio.create_task(_runner())
    return job


@app.get("/api/creator/motion-status")
async def api_creator_motion_status():
    return motion_capabilities()


@app.get("/api/creator/cooking-preview/{preset_id}")
async def api_creator_cooking_preview(preset_id: str):
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "", preset_id or "") or "kim_anh_lunchbox"
    cdir = get_cooking_assets_dir()
    preset_dir = cdir / safe_id
    candidates: list[Path] = []
    if preset_dir.exists():
        candidates.extend(sorted(preset_dir.glob("*.jpg")))
    candidates.append(cdir / f"{safe_id}.jpg")
    candidates.append(cdir / "kim_anh_lunchbox" / "cook_01_rice.jpg")
    # Fallback to real-human default portrait if cooking asset not yet generated
    from .ai_creator.video_engines import get_realistic_models_cache_dir

    candidates.append(get_realistic_models_cache_dir() / "default_real_viet_model.jpg")
    for cand in candidates:
        if cand.exists() and cand.stat().st_size > 5000:
            return FileResponse(
                str(cand),
                media_type="image/jpeg",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )
    raise HTTPException(status_code=404, detail="Chưa có ảnh mẫu cho phòng nấu ăn này.")


@app.post("/api/creator/cooking")
async def api_creator_cooking(
    request_json: str = Form(...),
    photo: Optional[UploadFile] = File(default=None),
    music: Optional[UploadFile] = File(default=None),
    step_photos: Optional[list[UploadFile]] = File(default=None),
):
    req = _form_options(CookingVlogRequest, request_json)
    job_id = f"ai-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(job_id)

    photo_path: Optional[Path] = None
    if photo and photo.filename:
        photo_path = pdir / f"user_cook{Path(photo.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(photo, photo_path)
        await asyncio.to_thread(save_to_output_folder, photo_path, "uploads", f"NguoiNau_{Path(photo.filename).stem}")

    step_photo_paths: list[Path] = []
    if step_photos:
        for s_idx, sp in enumerate(step_photos[:10]):
            if sp and sp.filename:
                sp_path = pdir / f"user_step_{s_idx + 1:02d}{Path(sp.filename).suffix.lower() or '.jpg'}"
                await _stream_upload_to_disk(sp, sp_path)
                step_photo_paths.append(sp_path)

    music_path: Optional[Path] = None
    if music and music.filename:
        music_path = pdir / f"user_cook_music{Path(music.filename).suffix.lower() or '.mp3'}"
        await _stream_upload_to_disk(music, music_path)

    job = StudioJobStatus(
        job_id=job_id,
        kind="cooking",
        status="running",
        progress=4,
        message="🍳 Đang khởi tạo kịch bản Vlog Nấu Ăn Dài (Chuẩn người thật quay điện thoại)...",
        title=req.title,
    )
    AI_JOBS[job_id] = job
    _save_ai_job(job)

    async def _runner() -> None:
        try:
            def _cb(pct: int, msg: str) -> None:
                job.progress = max(4, min(99, pct))
                job.message = msg
                _save_ai_job(job)

            res = await create_long_cooking_vlog_video(
                req=req,
                proj_dir=pdir,
                uploaded_cook_photo=photo_path,
                uploaded_music=music_path,
                progress_cb=_cb,
                uploaded_step_photos=step_photo_paths,
            )
            saved_disk = await asyncio.to_thread(save_to_output_folder, res["output_mp4"], "ai_created", req.title)
            job.saved_disk_path = str(saved_disk)
            ts_q = int(time.time())
            job.output_video_url = f"/api/creator/jobs/{job_id}/media/output.mp4?v={ts_q}"
            if res.get("thumbnail"):
                job.thumbnail_url = f"/api/creator/jobs/{job_id}/media/{res['thumbnail']}?v={ts_q}"
            if res.get("srt_file"):
                job.srt_url = f"/api/creator/jobs/{job_id}/media/{res['srt_file']}?v={ts_q}"
            job.preview_images = [f"/api/creator/jobs/{job_id}/media/{fn}" for fn in res.get("preview_images", [])]
            job.shop_caption_pack = res.get("shop_caption_pack")
            job.is_real_motion = bool(res.get("is_real_motion", False))
            job.motion_engine_used = str(res.get("motion_engine_used") or "")
            job.motion_warning = res.get("motion_warning")
            job.status = "completed"
            job.progress = 100
            eng_tag = f" • {job.motion_engine_used}" if job.motion_engine_used else ""
            job.message = f"✅ Hoàn tất Vlog Nấu Ăn Dài {res.get('duration_sec')}s{eng_tag} & đã lưu: {saved_disk.name}"
            _save_ai_job(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            _save_ai_job(job)

    asyncio.create_task(_runner())
    return job


@app.post("/api/creator/talking")
async def api_creator_talking(
    request_json: str = Form(...),
    photo: Optional[UploadFile] = File(default=None),
):
    req = _form_options(TalkingAvatarRequest, request_json)
    job_id = f"ai-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(job_id)

    photo_path: Optional[Path] = None
    if photo and photo.filename:
        photo_path = pdir / f"user_mc{Path(photo.filename).suffix.lower() or '.jpg'}"
        await _stream_upload_to_disk(photo, photo_path)

    job = StudioJobStatus(
        job_id=job_id, kind="talking", status="running", progress=4, message="Đang tạo Nữ MC AI & thu âm...", title=req.title
    )
    AI_JOBS[job_id] = job
    _save_ai_job(job)

    async def _runner() -> None:
        try:
            def _cb(pct: int, msg: str) -> None:
                job.progress = max(4, min(99, pct))
                job.message = msg
                _save_ai_job(job)

            res = await create_talking_mc_video(req, pdir, photo_path, _cb)
            saved_disk = await asyncio.to_thread(save_to_output_folder, res["output_mp4"], "ai_created", req.title)
            job.saved_disk_path = str(saved_disk)
            w, h = target_dimensions(req.aspect_ratio)
            prev_imgs = res.get("preview_images", [])
            if prev_imgs:
                await asyncio.to_thread(generate_viral_thumbnail, pdir / prev_imgs[0], pdir / "thumbnail.jpg", req.title, "AI MC", w, h)
                job.thumbnail_url = f"/api/creator/jobs/{job_id}/media/thumbnail.jpg?v={int(time.time())}"
            ts_q = int(time.time())
            job.output_video_url = f"/api/creator/jobs/{job_id}/media/output.mp4?v={ts_q}"
            job.srt_url = f"/api/creator/jobs/{job_id}/media/story.srt?v={ts_q}"
            job.preview_images = [f"/api/creator/jobs/{job_id}/media/{fn}" for fn in prev_imgs]
            job.status = "completed"
            job.progress = 100
            job.message = f"Đã tạo xong Nữ MC AI & lưu: {saved_disk.name}"
            _save_ai_job(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            _save_ai_job(job)

    asyncio.create_task(_runner())
    return job


@app.post("/api/creator/stitch")
async def api_creator_stitch(
    files: list[UploadFile] = File(...),
    request_json: str = Form(...),
):
    req = _form_options(StoryVideoRequest, request_json)
    if not files or len(req.scenes) != len(files):
        raise HTTPException(400, "Số cảnh phải bằng số video cần nối.")
    job_id = f"ai-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    pdir = _ai_proj_dir(job_id)
    saved_clips: list[Path] = []

    for idx, uf in enumerate(files):
        ext = Path(uf.filename or "clip.mp4").suffix.lower() or ".mp4"
        cp = pdir / f"up_{idx + 1:02d}{ext}"
        await _stream_upload_to_disk(uf, cp)
        saved_clips.append(cp)

    job = StudioJobStatus(
        job_id=job_id, kind="stitch", status="running", progress=5, message="Đang nối liền mạch các video...", title=req.story_title
    )
    AI_JOBS[job_id] = job
    _save_ai_job(job)

    async def _runner() -> None:
        try:
            def _cb(pct: int, msg: str) -> None:
                job.progress = max(5, min(99, pct))
                job.message = msg
                _save_ai_job(job)

            res = await create_seamless_story_movie(req, pdir, uploaded_clips=saved_clips, progress_cb=_cb)
            saved_disk = await asyncio.to_thread(save_to_output_folder, res["output_mp4"], "ai_created", req.story_title)
            job.saved_disk_path = str(saved_disk)
            ts_q = int(time.time())
            job.output_video_url = f"/api/creator/jobs/{job_id}/media/output.mp4?v={ts_q}"
            if (pdir / "story.srt").is_file():
                job.srt_url = f"/api/creator/jobs/{job_id}/media/story.srt?v={ts_q}"
            job.preview_images = [f"/api/creator/jobs/{job_id}/media/{fn}" for fn in res.get("preview_images", [])]
            job.status = "completed"
            job.progress = 100
            job.message = f"Đã nối xong phim & lưu: {saved_disk.name}"
            _save_ai_job(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            _save_ai_job(job)

    asyncio.create_task(_runner())
    return job


SAFE_AI_MEDIA_RE = re.compile(r"^[a-zA-Z0-9_\-]+\.(mp4|srt|jpg|png)$")


@app.get("/api/creator/jobs/{job_id}/media/{filename}")
async def api_creator_serve_media(job_id: str, filename: str, download: bool = False):
    if not SAFE_AI_MEDIA_RE.match(filename):
        raise HTTPException(status_code=404, detail="Tệp không hợp lệ.")
    fpath = AI_PROJECTS_DIR / job_id / filename
    if not fpath.is_file() or fpath.resolve().parent.parent != AI_PROJECTS_DIR.resolve():
        raise HTTPException(status_code=404, detail="Tệp chưa sẵn sàng.")
    mtype = _media_type(fpath)
    if download:
        j = AI_JOBS.get(job_id)
        stem = "".join(c if c.isalnum() or c in " -_" else "_" for c in (j.title if j else job_id)).strip()[:55]
        return FileResponse(fpath, media_type=mtype, filename=f"{stem}_{filename}")
    return FileResponse(fpath, media_type=mtype)


# ==============================================================================
# 6. 24/7 CONTINUOUS LIVESTREAMING & MULTI-PLATFORM AUTO-PUBLISHER
# ==============================================================================
class OpenExternalUrlRequest(BaseModel):
    url: str


ALLOWED_EXTERNAL_PREFIXES = (
    "https://www.facebook.com/",
    "https://business.facebook.com/",
    "https://studio.youtube.com",
    "https://livecenter.tiktok.com",
    "https://www.tiktok.com/",
    "https://vt.tiktok.com/",
    "https://t.me/",
    "https://huggingface.co/settings/tokens",
    "https://fal.ai/",
    "https://aistudio.google.com/",
    "https://platform.openai.com/",
)


@app.post("/api/system/open-external")
async def api_open_external_browser(req: OpenExternalUrlRequest):
    u = (req.url or "").strip()
    if not any(u == prefix.rstrip("/") or u.startswith(prefix.rstrip("/") + "/")
               or u.startswith(prefix.rstrip("/") + "?") or u.startswith(prefix.rstrip("/") + "#")
               for prefix in ALLOWED_EXTERNAL_PREFIXES):
        raise HTTPException(status_code=400, detail="URL ngoài danh sách cho phép.")
    await _desktop_call(open_browser, u)
    return {"opened": u}


@app.post("/api/live/facebook-create-live")
async def api_facebook_create_live(req: CreateFacebookLiveRequest):
    try:
        return await create_facebook_page_live_video(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/live/accounts")
async def api_get_live_accounts():
    return load_live_accounts()


@app.post("/api/live/accounts")
async def api_save_live_account(acc: SavedLiveAccount):
    return save_live_account(acc)


@app.delete("/api/live/accounts/{account_id}")
async def api_delete_live_account(account_id: str):
    return delete_live_account(account_id)


@app.get("/api/live/cookies-status")
async def api_live_cookies_status():
    return get_live_cookies_status()


@app.post("/api/live/upload-cookies")
async def api_live_upload_cookies(
    file: Optional[UploadFile] = File(default=None),
    cookies_text: str = Form(default=""),
):
    raw_txt = cookies_text
    if file is not None:
        data = await file.read()
        raw_txt = data.decode("utf-8", errors="ignore")
    return await asyncio.to_thread(save_live_cookies_text, raw_txt)


@app.post("/api/live/test-destination")
async def api_test_live_destination(req: TestLiveDestinationRequest):
    try:
        return await asyncio.to_thread(test_rtmp_destination, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/live/probe-source")
async def api_probe_live_source(req: ProbeLiveSourceRequest):
    try:
        return await asyncio.to_thread(probe_live_source, req.url, req.cookies_browser)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/live/start")
async def api_start_live(req: StartLiveRequest):
    try:
        return await livestream_manager.start_stream(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/live/{stream_id}/monitor.jpg")
async def api_live_monitor_jpg(stream_id: str):
    if "/" in stream_id or ".." in stream_id:
        raise HTTPException(status_code=400, detail="ID không hợp lệ.")
    p = LIVE_DIR / stream_id / "monitor.jpg"
    if not p.exists():
        raise HTTPException(status_code=404, detail="Đang khởi tạo khung hình Live...")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store, max-age=0"})


@app.post("/api/live/{stream_id}/stop")
async def api_stop_live(stream_id: str):
    s = livestream_manager.stop_stream(stream_id)
    if not s:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phát trực tiếp.")
    return s


@app.get("/api/live/list")
async def api_list_live():
    return livestream_manager.list_sessions()


@app.get("/api/publisher/accounts")
async def api_get_pub_accounts():
    acc = load_social_accounts()
    # Mask tokens slightly for display safety while returning full config when needed
    return acc


@app.post("/api/publisher/accounts")
async def api_save_pub_accounts(cfg: SocialAccountsConfig):
    return save_social_accounts(load_social_accounts().model_copy(update=cfg.model_dump(exclude_unset=True)))


@app.post("/api/publisher/post")
async def api_publish_post(req: PublishPostRequest):
    try:
        return publisher_manager.submit_post(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/publisher/list")
async def api_list_published():
    return publisher_manager.list_jobs()


@app.post("/api/publisher/clear")
async def api_clear_published():
    return {"deleted_count": publisher_manager.clear_jobs(), "skipped_count": len(publisher_manager.jobs)}


@app.delete("/api/publisher/{pub_id}")
async def api_delete_published(pub_id: str):
    _check_idle(publisher_manager.jobs.get(pub_id))
    ok = publisher_manager.delete_job(pub_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy lịch sử đăng bài.")
    return {"deleted": pub_id}


# ==============================================================================
# 7. MULTI-CLIP VIDEO CUTTER, MIDDLE-CUTOUT, SPLITTER & TIMELINE MERGER
# ==============================================================================
class SplicerPathRequest(BaseModel):
    path: str


class SplicerUrlRequest(BaseModel):
    url: str


@app.post("/api/splicer/upload-clips")
async def api_splicer_upload_clips(files: list[UploadFile] = File(...)):
    items: list[dict[str, object]] = []
    for uf in files:
        fname = re.sub(r'[\\/:*?"<>|]+', "_", uf.filename or "clip.mp4")
        dest = SPLICER_UPLOADS_DIR / f"clip_{int(time.time() * 1000)}_{uuid.uuid4().hex[:5]}_{fname}"
        await _stream_upload_to_disk(uf, dest)
        try:
            meta = await asyncio.to_thread(probe_splicer_media, dest)
        except (RuntimeError, ValueError, OSError) as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(400, str(exc)) from exc
        q_p = urllib.parse.quote(str(dest), safe="")
        meta["stream_url"] = f"/api/storage/stream-abs?path={q_p}"
        items.append(meta)
    return {"clips": items}


@app.post("/api/splicer/probe-path")
async def api_splicer_probe_path(req: SplicerPathRequest):
    p = Path(req.path).expanduser().resolve()
    if not p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp đã chọn.")
    try:
        meta = await asyncio.to_thread(probe_splicer_media, p)
        q_p = urllib.parse.quote(str(p), safe="")
        meta["stream_url"] = f"/api/storage/stream-abs?path={q_p}"
        return meta
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/splicer/import-url")
async def api_splicer_import_url(req: SplicerUrlRequest):
    if not req.url.strip():
        raise HTTPException(status_code=400, detail="Vui lòng dán đường dẫn video.")
    try:
        dl_p = await asyncio.to_thread(download_url_for_splicer, req.url)
        meta = await asyncio.to_thread(probe_splicer_media, dl_p)
        q_p = urllib.parse.quote(str(dl_p), safe="")
        meta["stream_url"] = f"/api/storage/stream-abs?path={q_p}"
        return meta
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/splicer/upload-bgm")
async def api_splicer_upload_bgm(file: UploadFile = File(...)):
    fname = re.sub(r'[\\/:*?"<>|]+', "_", file.filename or "bgm.mp3")
    dest = SPLICER_UPLOADS_DIR / f"bgm_{int(time.time() * 1000)}_{uuid.uuid4().hex[:5]}_{fname}"
    await _stream_upload_to_disk(file, dest)
    return {"bgm_path": str(dest), "name": dest.name}


@app.get("/api/splicer/thumb/{thumb_name}")
async def api_splicer_thumb(thumb_name: str):
    if "/" in thumb_name or ".." in thumb_name or not thumb_name.endswith(".jpg"):
        raise HTTPException(status_code=400, detail="Ảnh thu nhỏ không hợp lệ.")
    tp = SPLICER_THUMBS_DIR / thumb_name
    if not tp.exists():
        raise HTTPException(status_code=404, detail="Chưa có ảnh thu nhỏ.")
    return FileResponse(tp, media_type="image/jpeg")


@app.post("/api/splicer/render")
async def api_splicer_render(req: SplicerRenderRequest):
    if not req.clips:
        raise HTTPException(status_code=400, detail="Danh sách đoạn cắt ghép đang trống.")
    return splicer_manager.start_job(req)


@app.get("/api/splicer/jobs/{job_id}")
async def api_splicer_job_status(job_id: str):
    job = splicer_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình cắt ghép.")
    return job


@app.post("/api/splicer/jobs/{job_id}/cancel")
async def api_splicer_job_cancel(job_id: str):
    ok = splicer_manager.cancel_job(job_id)
    return {"cancelled": ok}


@app.post("/api/splicer/batch-split")
async def api_splicer_batch_split(req: BatchSplitRequest):
    try:
        return await asyncio.to_thread(run_batch_video_splitter, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/extras/split-screen")
async def api_extras_split_screen(req: SplitScreenRequest):
    try:
        return await asyncio.to_thread(render_split_screen_video, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/extras/thumbnail")
async def api_extras_thumbnail(req: CustomThumbnailRequest):
    try:
        return await asyncio.to_thread(generate_custom_thumbnail, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/extras/quick-util")
async def api_extras_quick_util(req: QuickVideoUtilityRequest):
    try:
        return await asyncio.to_thread(run_quick_video_utility, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ==============================================================================
# 8. 2-WAY TELEGRAM BOT, CHANNEL AUTO-PUBLISHER & PHONE REMOTE CONTROL
# ==============================================================================
class TelegramTokenOnlyRequest(BaseModel):
    bot_token: str = ""


@app.get("/api/telegram/config")
async def api_get_telegram_config():
    return load_telegram_config()


@app.post("/api/telegram/config")
async def api_save_telegram_config(cfg: TelegramConfig):
    changes = cfg.model_dump(exclude_unset=True)
    merged = load_telegram_config().model_copy(update=changes)
    if merged.remote_bot_enabled:
        if not merged.bot_token.strip():
            raise HTTPException(400, "Hãy nhập token của bot để bật điều khiển từ xa.")
        if not merged.allowed_ids():
            raise HTTPException(400, "Hãy nhập ID người dùng Telegram được phép điều khiển, cách nhau bằng dấu phẩy.")
    saved = save_telegram_config(merged)
    telegram_daemon.sync_from_config()
    acc = load_social_accounts()
    if "bot_token" in changes:
        acc.telegram_bot_token = saved.bot_token.strip()
    if "default_chat_id" in changes:
        acc.telegram_chat_id = saved.default_chat_id.strip()
    save_social_accounts(acc)
    return {"config": saved, "status": telegram_daemon.status()}


@app.get("/api/telegram/status")
async def api_telegram_status():
    return telegram_daemon.status()


@app.post("/api/telegram/verify")
async def api_telegram_verify(req: TelegramTokenOnlyRequest):
    tok = req.bot_token.strip() or load_telegram_config().bot_token.strip()
    try:
        return await verify_telegram_bot(tok)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/telegram/discover-chats")
async def api_telegram_discover_chats(req: TelegramTokenOnlyRequest):
    tok = req.bot_token.strip() or load_telegram_config().bot_token.strip()
    try:
        chats = await discover_telegram_chats(tok)
        return {"chats": chats}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/telegram/test")
async def api_telegram_test(req: TelegramTestMessageRequest):
    try:
        return await send_text_to_telegram(req.message, chat_id=req.chat_id, bot_token=req.bot_token)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/telegram/send-media")
async def api_telegram_send_media(req: TelegramSendMediaRequest):
    try:
        msg = await send_media_to_telegram(
            req.file_path,
            caption=req.caption,
            chat_id=req.chat_id,
            button_text=req.button_text,
            button_url=req.button_url,
        )
        return {"ok": True, "message": msg}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ==============================================================================
# 10. GLOBAL AI HUB (GEMINI • CHATGPT • DEEPSEEK) & 2-WAY CAPCUT DESKTOP BRIDGE
# ==============================================================================
def _connection_response(cfg: AIConnectionsConfig) -> dict:
    active = with_project_keys(cfg)
    return {
        "config": cfg,
        "status": {
            f"{name}_connected": bool(getattr(active, f"{name}_api_key").strip())
            for name in ("gemini", "openai", "deepseek", "groq")
        },
    }


@app.get("/api/ai-hub/config")
async def api_get_ai_hub_config():
    return _connection_response(load_ai_connections())


@app.post("/api/ai-hub/config")
async def api_save_ai_hub_config(cfg: AIConnectionsConfig):
    current = load_ai_connections()
    changes = cfg.model_dump(exclude_unset=True)
    for provider in ("openai", "deepseek"):
        url, key = f"{provider}_base_url", f"{provider}_api_key"
        if url in changes and changes[url].strip().rstrip("/") != getattr(current, url).strip().rstrip("/"):
            # A changed target must not silently inherit the previous destination's key.
            if key not in changes and getattr(current, key):
                raise HTTPException(400, "Hãy nhập khóa mới hoặc xóa khóa cũ khi đổi địa chỉ API.")
    saved = save_ai_connections(current.model_copy(update=changes))
    try:
        from .ai_creator.video_engines import reset_anon_zerogpu_cooldown

        reset_anon_zerogpu_cooldown()
    except Exception:
        pass
    return _connection_response(saved)


@app.post("/api/ai-hub/test")
async def api_test_ai_hub_provider(req: AITestRequest):
    try:
        return await asyncio.to_thread(test_ai_provider_connection, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ai-hub/assistant")
async def api_run_ai_assistant(req: AIAssistantRequest):
    try:
        return await asyncio.to_thread(run_ai_creator_assistant, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/capcut/status")
async def api_capcut_status():
    return await asyncio.to_thread(list_local_capcut_drafts)


@app.post("/api/capcut/open-app")
async def api_capcut_open_app():
    try:
        return await asyncio.to_thread(open_capcut_app)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/capcut/export")
async def api_capcut_export(req: CapCutExportRequest):
    try:
        return await asyncio.to_thread(export_project_to_capcut, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/capcut/import-draft")
async def api_capcut_import_draft(req: CapCutImportRequest):
    try:
        return await asyncio.to_thread(extract_from_capcut_draft, req.draft_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ==============================================================================
# 9. DRAMAHUB PRO — SHORT-DRAMA EXPLORER, AUTO A->Z FACTORY, 3D POSTER & SERIES DRIP
# ==============================================================================
class DramaSearchRequest(BaseModel):
    query: str = ""
    topic_id: str = "hot_full"
    source: Literal["bilibili", "youtube", "both"] = "both"
    duration_filter: Literal["all", "full_20_180m", "short_under_20m"] = "all"
    order: Literal["totalrank", "click", "pubdate"] = "totalrank"
    page: int = 1


class DramaSeriesDetailRequest(BaseModel):
    url_or_bvid: str


class DramaSaveCookieRequest(BaseModel):
    bilibili_cookie: Optional[str] = None
    douyin_cookie: Optional[str] = None


class DramaDetectMaskRequest(BaseModel):
    video_path: str


class DramaPosterComposeRequest(BaseModel):
    title_vi: str
    summary_vi: str = ""
    style_id: str = "co_trang"
    badge_text: str = "TRỌN BỘ"


class DramaBatchControlRequest(BaseModel):
    action: Literal["pause", "resume", "cancel", "post_next_now"]


@app.get("/api/dramahub/cookies")
async def api_dramahub_cookie_status():
    return await asyncio.to_thread(get_drama_cookie_status)


@app.post("/api/dramahub/cookies")
async def api_dramahub_save_cookies(req: DramaSaveCookieRequest):
    try:
        return await asyncio.to_thread(save_drama_cookies, req.bilibili_cookie, req.douyin_cookie)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/bili-qr/start")
async def api_dramahub_bili_qr_start():
    try:
        return await asyncio.to_thread(start_bilibili_qr_login)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/dramahub/bili-qr/poll")
async def api_dramahub_bili_qr_poll(qrcode_key: str):
    try:
        return await asyncio.to_thread(poll_bilibili_qr_login, qrcode_key)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/search")
async def api_dramahub_search(req: DramaSearchRequest):
    try:
        return await asyncio.to_thread(
            search_short_dramas,
            req.query,
            req.topic_id,
            req.source,
            req.duration_filter,
            req.order,
            req.page,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/series-detail")
async def api_dramahub_series_detail(req: DramaSeriesDetailRequest):
    try:
        return await asyncio.to_thread(get_drama_series_detail, req.url_or_bvid)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/dramahub/cover-proxy")
async def api_dramahub_cover_proxy(url: str):
    try:
        img_bytes = await asyncio.to_thread(fetch_proxied_cover_bytes, url)
        return Response(content=img_bytes, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/detect-masks")
async def api_dramahub_detect_masks(req: DramaDetectMaskRequest):
    p = Path(req.video_path).expanduser().resolve()
    if not p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp video để dò phụ đề / chữ chìm Bilibili.")
    fname = f"det_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.jpg"
    out_jpg = DRAMAHUB_POSTERS_DIR / fname
    res = await asyncio.to_thread(detect_drama_watermark_and_sub_band, p, out_jpg, None)
    res["preview_url"] = f"/api/dramahub/poster-file/{fname}" if out_jpg.exists() else ""
    return res


@app.post("/api/dramahub/poster/compose-copy")
async def api_dramahub_poster_compose(req: DramaPosterComposeRequest):
    return await asyncio.to_thread(
        compose_poster_3line_copy, req.title_vi, req.summary_vi, req.style_id, req.badge_text
    )


@app.post("/api/dramahub/poster/render")
async def api_dramahub_poster_render(
    line1_ribbon: str = Form(default="Bị coi thường ruồng bỏ"),
    line2_bridge: str = Form(default="ai ngờ thân phận là"),
    line3_hero: str = Form(default="NỮ TỶ PHÚ"),
    style_id: str = Form(default="co_trang"),
    badge_bottom: str = Form(default="TRỌN BỘ"),
    episode_corner_label: str = Form(default=""),
    orientation: Literal["vertical_9_16", "horizontal_16_9_reels_safe"] = Form(default="vertical_9_16"),
    source_video_path: str = Form(default=""),
    bg_image: Optional[UploadFile] = File(default=None),
):
    bg_tmp: Optional[Path] = None
    if bg_image is not None and bg_image.filename:
        bg_tmp = DRAMAHUB_POSTERS_DIR / f"bg_up_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.png"
        await _stream_upload_to_disk(bg_image, bg_tmp)

    vid_p: Optional[Path] = None
    if source_video_path.strip():
        cand = Path(source_video_path.strip()).expanduser().resolve()
        if cand.is_file():
            vid_p = cand

    fname = f"poster_{int(time.time() * 1000)}_{uuid.uuid4().hex[:5]}.jpg"
    out_jpg = DRAMAHUB_POSTERS_DIR / fname
    try:
        await asyncio.to_thread(
            generate_viral_drama_poster,
            out_jpg,
            line1_ribbon,
            line2_bridge,
            line3_hero,
            style_id,
            badge_bottom,
            episode_corner_label,
            orientation,
            bg_tmp,
            vid_p,
        )
        saved = await asyncio.to_thread(save_to_output_folder, out_jpg, "ai_videos", f"PosterDrama_{line3_hero[:28]}")
        return {
            "poster_url": f"/api/dramahub/poster-file/{fname}",
            "saved_path": str(saved),
        }
    finally:
        if bg_tmp is not None:
            bg_tmp.unlink(missing_ok=True)


@app.get("/api/dramahub/poster-file/{filename}")
async def api_dramahub_poster_file(filename: str, download: bool = False):
    if "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Tên tệp không hợp lệ.")
    p = DRAMAHUB_POSTERS_DIR / filename
    if not p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh bìa Poster.")
    return FileResponse(p, filename=filename if download else None)


@app.post("/api/dramahub/jobs")
async def api_dramahub_start_job(
    request_json: str = Form(...),
    video: Optional[UploadFile] = File(default=None),
    logo: Optional[UploadFile] = File(default=None),
):
    req = _form_options(DramaAutoRequest, request_json)
    try:
        up_vid: Optional[Path] = None
        up_logo: Optional[Path] = None
        if video is not None and video.filename:
            up_vid = DRAMAHUB_DIR / f"up_vid_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.mp4"
            await _stream_upload_to_disk(video, up_vid)
        if logo is not None and logo.filename:
            up_logo = DRAMAHUB_DIR / f"up_logo_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.png"
            await _stream_upload_to_disk(logo, up_logo)
        return dramahub_manager.start_job(req, up_vid, up_logo)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/dramahub/jobs")
async def api_dramahub_list_jobs():
    return dramahub_manager.list_jobs()


@app.get("/api/dramahub/jobs/{drama_id}")
async def api_dramahub_get_job(drama_id: str):
    j = dramahub_manager.get_job(drama_id)
    if not j:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình làm phim ngắn.")
    return j


@app.delete("/api/dramahub/jobs/{drama_id}")
async def api_dramahub_delete_job(drama_id: str):
    _check_idle(dramahub_manager.get_job(drama_id))
    ok = await asyncio.to_thread(dramahub_manager.delete_job, drama_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục phim ngắn cần xoá.")
    return {"deleted": drama_id}


@app.get("/api/dramahub/jobs/{drama_id}/file/{filename}")
async def api_dramahub_job_file(drama_id: str, filename: str, download: bool = False):
    if "/" in drama_id or ".." in drama_id or "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Đường dẫn không hợp lệ.")
    p = DRAMAHUB_DIR / drama_id / filename
    if not p.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp thành phẩm.")
    return FileResponse(p, filename=filename if download else None)


@app.get("/api/dramahub/batches")
async def api_dramahub_list_batches():
    return drama_series_publisher.list_batches()


@app.post("/api/dramahub/batches")
async def api_dramahub_create_batch(req: DramaBatchCreateRequest):
    try:
        return drama_series_publisher.create_batch(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/batches/{batch_id}/control")
async def api_dramahub_control_batch(batch_id: str, req: DramaBatchControlRequest):
    try:
        return drama_series_publisher.control_batch(batch_id, req.action)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dramahub/daily-autopost")
async def api_dramahub_update_daily_autopost(cfg: DailyAutopostConfig):
    try:
        return drama_series_publisher.update_daily_config(cfg)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
