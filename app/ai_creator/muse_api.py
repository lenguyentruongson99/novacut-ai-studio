"""NovaCut HTTP endpoints for the Muse video queue."""
from __future__ import annotations

import os
import shutil
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator

from ..storage_manager import SUBFOLDER_MAP, get_output_root
from .auto_film import AutoFilm
from .config import BASE_DIR, WORKSPACE_DIR
from .film_api import CreatePlan
from .muse_assembly import MuseAssembly
from .muse_gateway import MuseError, MuseGateway, normalize_base_url
from .muse_pool import API_PREFIX, LOCAL_SOURCE, BatchOptions, MuseQueue, QueueError
from .veo_config import configured_veo_project
from .web_film import install_web_film
from .veo_gateway import VEO_MODELS, VeoGateway, is_veo, normalize_project

DEFAULT_URL = "http://127.0.0.1:1412/v1"


def _output() -> Path:
    return get_output_root() / SUBFOLDER_MAP["ai_created"]


def _settings() -> tuple[str, str]:
    env = dotenv_values(BASE_DIR / ".env", interpolate=False)
    file_url = env.get("MUSE_GATEWAY_URL") or DEFAULT_URL
    url = normalize_base_url(os.getenv("MUSE_GATEWAY_URL") or file_url)
    key = os.getenv("MUSE_GATEWAY_API_KEY")
    if key is None and url == normalize_base_url(file_url):
        key = env.get("MUSE_GATEWAY_API_KEY")
    return url, (key or "").strip()


def _connection(url: str, key: SecretStr):
    default, configured_key = _settings()
    base = normalize_base_url(url) if url else default
    # A per-request address must never receive the key of another gateway.
    token = key.get_secret_value().strip() or (configured_key if base == default else "")
    if base.startswith("https://") and not token:
        raise QueueError("Hãy nhập khóa API khi kết nối Gateway qua HTTPS.", 400)
    return partial(MuseGateway, base, token)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: SecretStr = Field(default=SecretStr(""), max_length=4096)
    veo_project: str = Field(default="", max_length=64)
    veo_token: SecretStr = Field(default=SecretStr(""), max_length=8192, exclude=True)


class Connection(Credentials):
    base_url: str = Field(default="", max_length=2048)


class VideoConnection(Connection):
    renderer: Literal["muse", "veo3"] = "muse"


class NewBatch(VideoConnection, BatchOptions):
    request_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


def _veo(req: Credentials, *, expected: str = ""):
    if req.api_key.get_secret_value() or getattr(req, "base_url", ""):
        raise QueueError("Cấu hình Veo không dùng địa chỉ hoặc khóa Muse.", 400)
    project = normalize_project(req.veo_project or configured_veo_project())
    if expected and "veo:" + project != expected:
        raise QueueError("Hãy chọn lại đúng dự án Google Cloud đã tạo lô Veo này.")
    return "veo:" + project, partial(VeoGateway, project, req.veo_token.get_secret_value().strip())


def _validate_veo(req, clip):
    if "model" not in req.model_fields_set:
        req.model = VEO_MODELS[0]
    if req.model not in VEO_MODELS or req.concurrency > 4:
        raise QueueError("Chọn Veo 3.1 Fast hoặc Standard và 1–4 video chạy cùng lúc.", 400)
    duration = 6 if getattr(clip, "target_seconds", None) else clip.duration
    if duration not in (4, 6, 8) or clip.ratio not in ("16:9", "9:16"):
        raise QueueError("Veo 3.1 hỗ trợ cảnh dài 4, 6 hoặc 8 giây với tỷ lệ 9:16 hoặc 16:9.", 400)


def _muse(req: Credentials, base: str = ""):
    if req.veo_project or req.veo_token.get_secret_value():
        raise QueueError("Chọn Veo 3.1 để dùng cấu hình Google Cloud.", 400)
    return _connection(base or getattr(req, "base_url", ""), req.api_key)


Voice = Literal["none", "system", "vieneu", "piper", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural", "de-dialogue"]


class NewFilm(Connection):
    request_id: str = Field(pattern=r"^(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})$")
    plan: CreatePlan
    plan_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    revision: int | None = Field(default=None, ge=1, strict=True)
    renderer: Literal["local", "muse", "veo3"] = "muse"
    model: str = Field(default="muse-video", min_length=1, max_length=256, pattern=r"\S")
    concurrency: int = Field(default=4, ge=1, le=100, strict=True)
    # Legacy clients keep the original soundtrack unless the user selects narration.
    voice: Voice = "none"
    subtitles: StrictBool = False

    @model_validator(mode="after")
    def film_mode(self):
        if (self.plan_id is None) != (self.revision is None):
            raise ValueError("Cần mã và phiên bản kịch bản.")
        if self.plan.brief.german_level:
            if "renderer" not in self.model_fields_set:
                self.renderer = "local"
            self.voice, self.subtitles = "de-dialogue", True
        elif self.renderer == "local" or self.voice == "de-dialogue" or (self.plan_id and not self.plan.brief.target_seconds):
            raise ValueError("Cần chọn trình độ tiếng Đức.")
        return self


class ResumeFilm(Connection):
    voice: Voice | None = None
    subtitles: StrictBool | None = None


class MuseRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # FastAPI's default validation response may echo the original body, including the key.
                error = exc.errors()[0]
                field = "" if error["type"] == "extra_forbidden" else ".".join(map(str, error["loc"][1:]))
                reason = "Mỗi lô chỉ được tạo tối đa 1.000 video." if error["type"] == "value_error" and request.url.path.endswith("/batches") else (
                    f"Thông tin tạo video không hợp lệ ({field or 'dữ liệu gửi lên'})."
                )
                raise HTTPException(422, reason) from None
            except QueueError as exc:
                raise HTTPException(exc.status, str(exc)) from None
            except MuseError as exc:
                raise HTTPException(exc.status or 502, str(exc)) from None
            except OSError:
                raise HTTPException(507, "Không truy cập được ổ đĩa lưu video Muse.") from None

        return route


@asynccontextmanager
async def _lifespan(app: FastAPI):
    queue = MuseQueue(WORKSPACE_DIR / "muse_pool" / "queue.sqlite3")
    app.state.muse_queue = queue
    app.state.muse_assembly = MuseAssembly(queue)
    app.state.auto_film = AutoFilm(queue, app.state.muse_assembly)
    try:
        yield
    finally:
        await app.state.auto_film.close()
        await app.state.muse_assembly.close()
        await queue.close()


router = APIRouter(prefix=API_PREFIX, route_class=MuseRoute, lifespan=_lifespan, tags=["Muse Pool"])


install_web_film(router, lambda: WORKSPACE_DIR)


@router.get("/config")
async def config():
    url, key = _settings()
    return {"base_url": url, "has_key": bool(key), "free_bytes": shutil.disk_usage(_output()).free,
            "veo_project": configured_veo_project(), "veo_models": list(VEO_MODELS)}


@router.post("/check")
async def check(req: VideoConnection):
    factory = _veo(req)[1] if req.renderer == "veo3" else _muse(req)
    async with factory() as gateway:
        return {"models": await gateway.check()}


@router.get("/auto")
async def latest_film(request: Request):
    return request.app.state.auto_film.status()


@router.get("/auto/{run_id}")
async def film_status(request: Request, run_id: str):
    return request.app.state.auto_film.status(run_id)


@router.post("/auto")
async def create_film(request: Request, req: NewFilm):
    if req.renderer == "local":
        return request.app.state.auto_film.start(req, LOCAL_SOURCE, None, _output())
    if req.renderer == "veo3":
        _validate_veo(req, req.plan.brief)
        base, factory = _veo(req)
        return request.app.state.auto_film.start(req, base, factory, _output())
    base = normalize_base_url(req.base_url) if req.base_url else _settings()[0]
    return request.app.state.auto_film.start(req, base, _muse(req, base), _output())


@router.post("/auto/{run_id}/pause")
async def pause_film(request: Request, run_id: str):
    return request.app.state.auto_film.pause(run_id)


def _continue_film(request: Request, run_id: str, req: Connection, retry: bool):
    film = request.app.state.auto_film
    state = film.status(run_id)
    factory = None
    # If every clip is saved, joining is local and does not require a working gateway.
    if state["renderer"] == "veo3" and state["succeeded"] < state["total"]:
        _, factory = _veo(req, expected=state["base_url"])
    elif state["renderer"] == "muse" and state["succeeded"] < state["total"]:
        base = state["base_url"]
        if req.base_url and normalize_base_url(req.base_url) != base:
            raise QueueError("Hãy chọn đúng Gateway ban đầu của phim này trong Muse Pool.")
        if not req.base_url and req.api_key.get_secret_value() and _settings()[0] != base:
            raise QueueError("Chọn lại địa chỉ Gateway của phim trước khi gửi khóa API.")
        factory = _muse(req, base)
    options = req.model_dump(include={"voice", "subtitles"}, exclude_none=True)
    return film.resume(run_id, factory, _output(), retry, **options)


@router.post("/auto/{run_id}/resume")
async def resume_film(request: Request, run_id: str, req: ResumeFilm):
    return _continue_film(request, run_id, req, False)


@router.post("/auto/{run_id}/retry")
async def retry_film(request: Request, run_id: str, req: Connection):
    return _continue_film(request, run_id, req, True)


@router.post("/batches")
async def create(request: Request, req: NewBatch):
    queue = request.app.state.muse_queue
    assembly = request.app.state.muse_assembly
    if req.target_seconds is not None:
        raise QueueError("Chọn thời lượng phim trong mục Từ ý tưởng.", 400)
    if req.renderer == "veo3":
        _validate_veo(req, req)
        base, factory = _veo(req)
        if req.request_id and queue.summaries(req.request_id):
            if queue.gateway_url(req.request_id) != base:
                raise QueueError("Mã yêu cầu này đã thuộc một dự án khác.")
            return assembly.detail(queue.detail(req.request_id))
    else:
        factory = _muse(req)
    request.app.state.auto_film.require_idle()
    batch = await queue.start(
        factory, options=req, folder=_output()
    )
    assembly.register(batch, req.copies)
    return assembly.detail(batch)


@router.get("/batches")
async def batches(request: Request):
    return [b for b in request.app.state.muse_queue.summaries() if b["renderer"] in ("veo3", "muse")]


@router.get("/batches/{batch_id}")
async def detail(request: Request, batch_id: str):
    return request.app.state.muse_assembly.detail(request.app.state.muse_queue.detail(batch_id))


@router.post("/batches/{batch_id}/pause")
async def pause(request: Request, batch_id: str):
    queue = request.app.state.muse_queue
    queue.pause(batch_id)
    return request.app.state.muse_assembly.detail(queue.detail(batch_id))


async def _restart(request: Request, batch_id: str, req: Credentials, retry: bool):
    queue = request.app.state.muse_queue
    request.app.state.auto_film.require_idle()
    base = queue.gateway_url(batch_id)
    if base.startswith("web:"):
        raise QueueError("Hãy mở lại kịch bản để thay đổi các cảnh đã nhập.")
    if is_veo(base):
        _, factory = _veo(req, expected=base)
    else:
        factory = None if base == LOCAL_SOURCE else _muse(req, base)
    batch = await queue.start(factory, batch_id=batch_id, retry=retry)
    request.app.state.auto_film.follow_batch(batch_id)
    return request.app.state.muse_assembly.detail(batch)


@router.post("/batches/{batch_id}/resume")
async def resume(request: Request, batch_id: str, req: Credentials):
    return await _restart(request, batch_id, req, False)


@router.post("/batches/{batch_id}/retry")
async def retry_failed(request: Request, batch_id: str, req: Credentials):
    return await _restart(request, batch_id, req, True)


@router.get("/batches/{batch_id}/media/{index}")
async def media(request: Request, batch_id: str, index: int, download: bool = False):
    if not 1 <= index <= 1000:
        raise HTTPException(404, "Chỉ số video không hợp lệ.")
    path = request.app.state.muse_queue.media(batch_id, index)
    return FileResponse(path, media_type="video/mp4", filename=path.name if download else None)


@router.post("/batches/{batch_id}/assemble")
async def assemble(request: Request, batch_id: str):
    auto = request.app.state.auto_film
    if auto.running and auto.status()["batch_id"] != batch_id:
        raise QueueError("Đang tạo phim tự động. Vui lòng chờ trước khi ghép lô khác.")
    return request.app.state.muse_assembly.start(batch_id)


@router.get("/batches/{batch_id}/assemble")
async def assembly_status(request: Request, batch_id: str):
    return request.app.state.muse_assembly.status(batch_id)


@router.get("/batches/{batch_id}/assembled.mp4")
async def assembled_media(request: Request, batch_id: str, download: bool = False):
    path = request.app.state.muse_assembly.media(batch_id)
    return FileResponse(path, media_type="video/mp4", filename=path.name if download else None)


@router.get("/batches/{batch_id}/assembled.srt")
async def assembled_subtitles(request: Request, batch_id: str, download: bool = True):
    path = request.app.state.muse_assembly.subtitle_file(batch_id)
    if not path:
        raise HTTPException(404, "Phim này chưa có tệp phụ đề.")
    return FileResponse(path, media_type="application/x-subrip", filename=path.name if download else None)
