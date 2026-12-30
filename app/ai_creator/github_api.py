"""Optional tools for the local creator. No probing, downloads or launches on startup."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from importlib.util import find_spec
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import ai_hub
from ..config import BASE_DIR
from ..oss_powertools import AUTO_EDITOR_BIN
from ..storage_manager import SUBFOLDER_MAP
from . import github_images, github_setup, github_sources, github_video, upscayl_install
from .local_voice import available_voices, vieneu_turbo
from .muse_pool import MIN_FREE_BYTES, QueueError

log = logging.getLogger(__name__)
BASE = "/api/creator/github"
WEBUI = "http://127.0.0.1:8081"
OLLAMA = "http://127.0.0.1:11434"

# Display names, actual integration and what is required to enable it.
TOOLS = {
    "ollama": ("Ollama", "Viết kịch bản, prompt và lời dẫn bằng AI trên máy.",
               "Cài và mở Ollama, tải một mô hình viết tiếng Việt hỗ trợ JSON. Bấm Kiểm tra lại để chọn mô hình."),
    "webui": ("Open WebUI", "Trao đổi ý tưởng với AI trong một cửa sổ riêng.",
              "Cài rồi khởi động Open WebUI ở cổng 8081. Mở giao diện, kết nối Ollama rồi sao chép ý tưởng về NovaCut."),
    "comfyui": ("ComfyUI", "Tạo ảnh từ mô tả và lưu vào Kho tệp.",
                "Sau khi cài, thêm checkpoint SD 1.5 hoặc SDXL dạng .safetensors vào .runtime/github/comfyui/models/checkpoints. "
                "Khởi động ở cổng 8188. Nếu đã có ComfyUI, đặt NOVACUT_COMFYUI_DIR trỏ đến thư mục cài có .venv."),
    "upscayl": ("Upscayl", "Phóng to ảnh 2× hoặc 4× bằng mô hình trên máy.",
                "Cài Upscayl trên máy hoặc đặt NOVACUT_UPSCAYL_BIN và NOVACUT_UPSCAYL_MODELS trong .env. Cần GPU hỗ trợ Vulkan hoặc Metal."),
    "iopaint": ("IOPaint", "Tô lên ảnh để xóa vật thể hoặc dùng ảnh mặt nạ.",
                "Cài và khởi động IOPaint với mô hình LaMa ở cổng 8089. Lần đầu có thể cần tải mô hình. Kho gốc đã lưu trữ."),
    "whisper": ("Faster-Whisper", "Nhận diện lời thoại và tạo phụ đề cho video.",
                "Gói đi kèm NovaCut. Lần đầu chọn một mô hình có thể cần tải dữ liệu về máy."),
    "vieneu": ("VieNeu-TTS", "Đọc lời dẫn từng cảnh bằng giọng Minh Quân.",
               "Cài VieNeu v3 Nano và mô hình tiếng Việt. Khi tạo phim, NovaCut kiểm tra giọng trước khi gửi cảnh cho Muse."),
    "piper": ("Piper", "Lồng tiếng Việt cho phim bằng mô hình ONNX trên máy.",
              "Kho gốc đã lưu trữ. Nút cài dùng gói piper-tts đang được duy trì và tải giọng vi_VN-vais1000-medium."),
    "moneyprinter": ("MoneyPrinterTurbo", "Dựng một video tiếng Việt từ chủ đề và tư liệu Pexels.",
                     "Sau khi cài, cấu hình AI, khóa Pexels và tắt tự đăng trong .runtime/github/moneyprinter/config.toml. "
                     "Khởi động API ở cổng 8080. Nếu dùng bản riêng, đặt NOVACUT_MPT_DIR trong .env."),
    "remotion": ("Remotion", "Xuất bản xem trước MP4 với chữ chuyển động theo từng cảnh.",
                 "Cần Node.js và npm. Cài Remotion kèm trình duyệt dựng phim. Xem điều kiện giấy phép của Remotion trước khi dùng cho doanh nghiệp."),
    "autoeditor": ("Auto-Editor", "Tự động cắt những đoạn im lặng trong video.",
                   "Đi kèm NovaCut. Nếu thiếu, cài lại các gói trong requirements.txt vào .venv."),
}


async def _local(request: Request):
    # The installer and local tool controls must only accept same-origin requests.
    origin = request.headers.get("origin")
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")
            or request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none")):
        raise HTTPException(403, "Chỉ mở công cụ này từ NovaCut trên máy.")
    if request.method == "POST" and not request.url.path.startswith(BASE + "/images/"):
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Yêu cầu phải có định dạng JSON.")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    app.state.github_jobs = {}
    app.state.github_task = None
    try:
        yield
    finally:
        task = app.state.github_task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await github_setup.close_services()


router = APIRouter(lifespan=_lifespan, dependencies=[Depends(_local)], tags=["Công cụ GitHub"])
router.include_router(github_images.router)


async def _probe(url: str) -> dict:
    try:
        async with asyncio.timeout(3), httpx.AsyncClient(trust_env=False, timeout=2) as client:
            async with client.stream("GET", url) as reply:
                reply.raise_for_status()
                buf = bytearray()
                async for chunk in reply.aiter_bytes(65536):
                    buf.extend(chunk)
                    if len(buf) > 2 * 1024**2:
                        return {}
            data = json.loads(buf)
            return data if isinstance(data, dict) else {}
    except (httpx.HTTPError, ValueError, RecursionError, TimeoutError):
        return {}


def _models(data: dict) -> list[str]:
    entries = data.get("models")
    if not isinstance(entries, list):
        return []
    return sorted({m["name"] for m in entries if isinstance(m, dict) and isinstance(m.get("name"), str)
                   and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.:/-]{0,179}", m["name"])
                   and "cloud" not in m["name"].lower() and not m.get("remote_model") and not m.get("remote_host")})


def _sources():
    return {key: github_sources.present(key) for key in TOOLS}


def _can_install(key: str) -> bool:
    if key == "upscayl":
        return upscayl_install.supported()
    return github_setup.can_install(key)


@router.get(BASE)
async def overview(request: Request):
    tags, web, images, mpt, sources = await asyncio.gather(
        _probe(OLLAMA + "/api/tags"), _probe(WEBUI + "/health"), github_images.image_options(),
        github_video.moneyprinter_ready(), asyncio.to_thread(_sources))
    models = _models(tags)
    selected = ai_hub.resolve_active_llm_credentials("ollama")
    model = selected["model"] if selected else ""
    voices = available_voices()
    web_ready = web.get("status") is True
    ready = {
        **{key: state["ready"] for key, state in images.items()},
        "whisper": find_spec("faster_whisper") is not None,
        "autoeditor": os.access(AUTO_EDITOR_BIN, os.X_OK),
        "ollama": model in models, "webui": web_ready,
        "piper": "piper" in voices, "vieneu": "vieneu" in voices,
        "remotion": github_video.remotion_ready(), "moneyprinter": mpt,
    }
    online = {"ollama": isinstance(tags.get("models"), list), "webui": web_ready,
              "moneyprinter": mpt, "comfyui": images["comfyui"].get("online", ready["comfyui"]),
              "iopaint": ready["iopaint"]}
    messages = {key: state["message"] for key, state in images.items()}
    if ready["ollama"]:
        messages["ollama"] = f"Đã chọn {model}."
    elif models:
        messages["ollama"] = "Chọn mô hình trên máy để viết kịch bản."
    elif online["ollama"]:
        messages["ollama"] = "Đã kết nối. Chưa có mô hình cục bộ."
    if mpt:
        try:
            directory = github_setup.source_dir("moneyprinter")
            if not directory:
                raise QueueError("Cần đặt NOVACUT_MPT_DIR để kiểm tra cấu hình tự đăng.")
            github_video.check_moneyprinter_config(directory)
        except QueueError as exc:
            ready["moneyprinter"] = False
            messages["moneyprinter"] = str(exc)
    links = {"ollama": "https://ollama.com/download", "upscayl": "https://github.com/upscayl/upscayl/releases"}
    if web_ready:
        links["webui"] = WEBUI
    if online["comfyui"]:
        links["comfyui"] = github_images.COMFY
    if ready["iopaint"]:
        links["iopaint"] = github_images.IOPAINT
    projects = []
    for key, (name, description, setup) in TOOLS.items():
        if key == "vieneu" and vieneu_turbo():
            description = "Đọc lời dẫn bằng giọng Hải Đăng với VieNeu v3 Turbo."
            setup = "Dùng mô hình trên máy, không cần Internet. NovaCut kiểm tra giọng trước khi gửi cảnh cho Muse."
        installed = (ready[key] or online.get(key, False) or images.get(key, {}).get("installed", False)
                     or github_setup.installed(key))
        message = "Sẵn sàng" if ready[key] else ("Đã cài. Kiểm tra kết nối." if installed else "Cần thiết lập")
        meta = github_sources.MANIFEST[key]
        projects.append(dict(id=key, name=name, description=description, setup=setup, ready=ready[key],
                             message=messages.get(key, message), action_url=links.get(key),
                             url="https://github.com/" + meta["repo"], commit=meta["commit"],
                             source_present=sources[key], can_install=not installed and _can_install(key),
                             can_start=not online.get(key) and github_setup.can_start(key)))
        if key == "vieneu":
            turbo = github_setup.installed("vieneu-turbo")
            projects[-1].update(turbo_ready=turbo, can_install_turbo=not turbo and _can_install("vieneu-turbo"))
    jobs = request.app.state.github_jobs
    return dict(projects=projects, models=models, selected_model=model, checkpoints=images["comfyui"]["checkpoints"],
                free_gb=round(shutil.disk_usage(BASE_DIR).free / 1e9, 1), job=next(reversed(jobs.values()), None))


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Selection(Payload):
    model: str = Field(max_length=180)


class Setup(Payload):
    action: Literal["source", "install", "install-turbo", "start"]


class Topic(Payload):
    idea: str = Field(min_length=1, max_length=2000)
    ratio: Literal["9:16", "16:9", "1:1"]


class Preview(Payload):
    plan_id: str = Field(pattern="^[a-f0-9]{32}$")


@router.post(BASE + "/ollama/model")
async def select_model(req: Selection):
    if req.model and req.model not in _models(await _probe(OLLAMA + "/api/tags")):
        raise HTTPException(422, "Không tìm thấy mô hình này trên máy. Hãy kiểm tra lại Ollama.")
    try:
        ai_hub.select_ollama_model(req.model)
    except OSError:
        raise HTTPException(507, "Không lưu được mô hình Ollama.") from None
    return {"selected_model": ai_hub.selected_ollama_model()}


def _submit(request: Request, project: str, operation, *args):
    state = request.app.state
    if state.github_task and not state.github_task.done():
        raise HTTPException(409, "Hãy đợi tác vụ GitHub hiện tại hoàn tất.")
    jobs = state.github_jobs
    if len(jobs) >= 32:
        jobs.pop(next(iter(jobs)))
    job = dict(id=uuid.uuid4().hex, project=project, status="running", progress=0, message="Đang chuẩn bị…")
    jobs[job["id"]] = job

    def progress(value: int, message: str):
        job.update(progress=value, message=message)

    async def run():
        try:
            output = await operation(*args, progress)
            if output is not None:
                rel = quote(f"{SUBFOLDER_MAP['edited']}/{output.name}")
                url = f"/api/storage/stream?rel={rel}"
                job.update(url=url, download_url=url + "&download=true", saved_path=str(output))
                progress(100, "Đã lưu MP4 vào Kho tệp.")
            job.update(status="completed", progress=100)
        except QueueError as exc:
            job.update(status="failed", message=str(exc))
        except asyncio.CancelledError:
            job.update(status="failed", message="Tác vụ bị gián đoạn.")
            raise
        except Exception as exc:
            log.warning("GitHub job %s failed (%s)", project, type(exc).__name__)
            job.update(status="failed", message="Không hoàn tất được tác vụ. Kiểm tra cài đặt và dung lượng ổ đĩa.")

    state.github_task = asyncio.create_task(run())
    return job.copy()


@router.get(BASE + "/jobs/{job_id}")
async def job_status(request: Request, job_id: str):
    job = request.app.state.github_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Không tìm thấy tác vụ. Kiểm tra Kho tệp trước khi chạy lại.")
    return job


async def _install(key, progress):
    if shutil.disk_usage(BASE_DIR).free < MIN_FREE_BYTES * 2:
        raise QueueError("Cần ít nhất 2 GiB trống để bắt đầu cài đặt.", 507)
    if key in ("upscayl", "moneyprinter", "comfyui"):
        if not await asyncio.to_thread(github_sources.present, key):
            await github_sources.download(key, lambda n, message: progress(n // 10, message))
    if key == "upscayl":
        await asyncio.to_thread(upscayl_install.install, github_sources.archive_path(key), progress)
    else:
        await github_setup.install(key, progress)


@router.post(BASE + "/setup/{project}", status_code=202)
async def setup(request: Request, project: str, req: Setup):
    if project not in TOOLS and not (project == "all" and req.action == "source"):
        raise HTTPException(404, "Không có công cụ này.")
    if req.action == "source":
        return _submit(request, project, github_sources.download, project)
    if (req.action == "install-turbo" and project == "vieneu"
            and _can_install("vieneu-turbo") and not github_setup.installed("vieneu-turbo")):
        return _submit(request, project, _install, "vieneu-turbo")
    if req.action == "install" and _can_install(project):
        return _submit(request, project, _install, project)
    if req.action == "start" and github_setup.can_start(project):
        return _submit(request, project, github_setup.start, project)
    raise HTTPException(409, "Kiểm tra cài đặt và hướng dẫn của công cụ này.")


@router.post(BASE + "/video/moneyprinter", status_code=202)
async def moneyprinter(request: Request, req: Topic):
    return _submit(request, "moneyprinter", github_video.render_moneyprinter, req.idea, req.ratio)


@router.post(BASE + "/video/remotion", status_code=202)
async def remotion(request: Request, req: Preview):
    return _submit(request, "remotion", github_video.render_remotion, req.plan_id)
