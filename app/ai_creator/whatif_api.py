"""Local What If studio. Each completed job publishes a fixed set of private files."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..config import WORKSPACE_DIR
from ..storage_manager import SUBFOLDER_MAP, get_output_root
from . import local_voice, whatif_media
from .whatif_script import Draft, Story, make_story, LANGUAGE_NAMES
from .whatif_cover import LANGS, CATALOG
from .listening_render import WHATIF_VOICES

PREFIX = "/api/whatif"
ROOT = WORKSPACE_DIR / "whatif"
ID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
MIME = {".jpg": "image/jpeg", ".mp4": "video/mp4", ".glb": "model/gltf-binary",
        ".srt": "application/x-subrip", ".wav": "audio/wav", ".json": "application/json",
        ".zip": "application/zip"}
NAMES = {"WhatIf" + ext for ext in MIME} | {"WhatIf-boards.jpg", "WhatIf-preview.mp4", "WhatIf-test.mp4"}


NAMES.update(f"WhatIf-{lang}.jpg" for lang in LANGS)
NAMES.add("WhatIf-covers.zip")


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    kind: Literal["boards", "preview", "render", "test", "covers"]
    story: Story | None = None
    ratio: Literal["9:16", "16:9", "1:1"] = "9:16"
    voice: Literal["female", "male", "silent", "piper"] = "silent"
    captions: bool = True
    effects: bool = True
    quality: Literal["720p", "1080p"] = "720p"
    brand: str = Field(default="", max_length=64, pattern=r"^[^\x00-\x1f]*$")
    glb: bool = False
    narration: ID | None = None

    @model_validator(mode="after")
    def validate_story(self):
        if self.kind != "test" and self.story is None:
            raise ValueError("Hãy tạo kịch bản trước khi dựng.")
        if self.kind in ("preview", "render") and not self.narration and self.voice == "piper" and self.story.language != "vi":
            raise ValueError("Giọng Piper chỉ dùng cho tiếng Việt.")
        return self


def _files(jid, names):
    return [{"label": name, "url": f"{PREFIX}/jobs/{jid}/files/{name}"} for name in names]


def _load(jid):
    folder = ROOT / jid
    src = folder / "status.json"
    try:
        if not re.fullmatch(r"[a-f0-9]{32}", jid) or folder.is_symlink() or src.is_symlink():
            raise ValueError
        item = json.loads(src.read_text(encoding="utf-8"))
        if (not isinstance(item, dict) or item.get("id") != jid
                or item.get("status") not in ("running", "failed", "cancelled", "done")
                or not isinstance(item.get("created"), (int, float))
                or not isinstance(item.get("files"), list) or not isinstance(item.get("payload"), dict)
                or not isinstance(item.get("output"), str)
                or any(not isinstance(f, dict) or f.get("label") not in NAMES for f in item["files"])):
            raise ValueError
        item["files"] = _files(jid, (f["label"] for f in item["files"]))
        return item
    except (TypeError, OSError, ValueError):
        raise HTTPException(404, "Không tìm thấy dự án 3D.") from None


class Job:
    def __init__(self, req):
        self.id = uuid.uuid4().hex
        self.folder = ROOT / self.id
        self.folder.mkdir(parents=True)
        self.output = get_output_root() / SUBFOLDER_MAP["ai_created"] / ("WhatIf_" + self.id)
        self.stopped = False
        self.state = dict(id=self.id, kind=req.kind, payload=req.model_dump(mode="json"),
                          status="running", progress=0, message="Đang chuẩn bị cảnh 3D…",
                          created=time.time(), files=[])
        self.save()

    def save(self):
        tmp = self.folder / "status.tmp"
        tmp.write_text(json.dumps(dict(self.state, output=str(self.output)), ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.folder / "status.json")

    def progress(self, value, message):
        if self.stopped:
            raise asyncio.CancelledError()
        self.state.update(progress=min(99, max(self.state["progress"], int(value))), message=message)

    def publish(self, folder, names):
        if not names or any(n not in NAMES or not (folder/n).is_file() or (folder/n).is_symlink()
                            or not (folder/n).stat().st_size for n in names):
            raise OSError("Invalid rendered files")
        # The output directory may be on a different volume from the workspace.
        self.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.output.parent, prefix=".whatif-") as tmp:
            target = Path(tmp) / self.output.name
            target.mkdir()
            for name in names:
                self.progress(99, "Đang lưu tệp…")
                shutil.move(str(folder / name), str(target / name))
            self.progress(99, "Đang lưu tệp…")
            if self.output.exists() or self.output.is_symlink():
                raise OSError("Output changed")
            target.rename(self.output)

    async def run(self):
        try:
            with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                work = Path(tmp)
                names, meta = await whatif_media.create(self.state["payload"], work, ROOT,
                                                       self.progress, lambda: self.stopped)
                await asyncio.to_thread(self.publish, work, names)
                self.state.update(meta, files=_files(self.id, names), status="done", progress=100,
                                  message="Hoàn tất. Các tệp đã lưu trong thư mục video AI.")
        except asyncio.CancelledError:
            self.state.update(status="cancelled", message="Đã dừng dựng phim.")
        except whatif_media.MediaError as exc:
            self.state.update(status="failed", message=str(exc)[:300])
        except Exception:
            logging.getLogger(__name__).exception("What If job %s failed", self.id)
            self.state.update(status="failed", message="Không xuất được phim. Kiểm tra FFmpeg, ổ đĩa và quyền ghi.")
        finally:
            self.save()


@asynccontextmanager
async def _lifetime(app):
    app.state.whatif_active = {}
    app.state.whatif_writing = asyncio.Lock()
    app.state.whatif_audio = asyncio.Lock()
    try:
        yield
    finally:
        active = list(app.state.whatif_active.values())
        for job, _ in active:
            job.stopped = True
        await asyncio.gather(*(task for _, task in active), return_exceptions=True)


router = APIRouter(prefix=PREFIX, tags=["What If 3D"], lifespan=_lifetime)


@router.get("/info")
async def info(request: Request):
    piper = "piper" in await asyncio.to_thread(local_voice.available_voices)
    return {"piper": piper, "voices": ["silent", "female", "male"] + (["piper"] if piper else []),
            "languages": list(LANGS), "voice_names": {lang: [name.rsplit("-", 1)[-1].removesuffix("Neural")
             for name in WHATIF_VOICES[lang]] for lang in LANGS},
            "titles": CATALOG, "language_names": LANGUAGE_NAMES, "ratios": ["9:16", "16:9", "1:1"],
            "qualities": ["720p", "1080p"], "active": next(iter(request.app.state.whatif_active), None)}


@router.post("/validate")
async def validate_story(story: Story):
    """Check imported projects without calling an AI provider or starting a job."""
    return story


@router.post("/draft")
async def draft(request: Request, req: Draft):
    lock = request.app.state.whatif_writing
    if lock.locked():
        raise HTTPException(409, "Đang viết kịch bản. Chờ tác vụ này hoàn tất.")
    async with lock:
        try:
            return await make_story(req)
        except ValueError as exc:
            raise HTTPException(422, str(exc)[:300]) from None
        except Exception:
            raise HTTPException(502, "Chưa viết được kịch bản. Kiểm tra nguồn viết đã chọn.") from None


@router.post("/audio")
async def upload_audio(request: Request):
    lock = request.app.state.whatif_audio
    if lock.locked():
        raise HTTPException(409, "Đang chuẩn bị một bản thu.")
    async with lock:
        folder = ROOT / "recordings"
        if folder.is_symlink():
            raise HTTPException(400, "Thư mục bản thu không hợp lệ.")
        folder.mkdir(parents=True, exist_ok=True)
        key = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            src = Path(tmp) / "upload"
            with src.open("xb") as stream:
                async for chunk in request.stream():
                    if stream.tell() + len(chunk) > 24 * 1024**2:
                        raise HTTPException(413, "Bản thu cần nhỏ hơn hoặc bằng 24 MiB.")
                    stream.write(chunk)
            try:
                duration = await asyncio.to_thread(whatif_media.decode, src, folder / f"{key}.wav")
            except whatif_media.MediaError as exc:
                raise HTTPException(422, str(exc)) from None
        return {"id": key, "duration": duration}


@router.post("/jobs", status_code=202)
async def start(request: Request, req: RenderRequest):
    active = request.app.state.whatif_active
    if active:
        raise HTTPException(409, "Đang dựng một phim 3D. Chờ hoàn tất hoặc dừng tác vụ trước.")
    if req.kind in ("preview", "render"):
        if req.narration:
            path = ROOT / "recordings" / f"{req.narration}.wav"
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                raise HTTPException(404, "Bản thu không còn trên máy. Hãy tải lại.")
        elif req.voice == "piper" and "piper" not in local_voice.available_voices():
            raise HTTPException(422, "Chưa có Piper. Hãy cài giọng tiếng Việt hoặc chọn giọng khác.")
    try:
        job = Job(req)
    except OSError:
        raise HTTPException(503, "Kiểm tra quyền ghi thư mục lưu video.") from None
    task = asyncio.create_task(job.run())
    active[job.id] = (job, task)
    task.add_done_callback(lambda _: active.pop(job.id, None))
    return dict(job.state)


def _state(request, jid):
    active = request.app.state.whatif_active.get(jid)
    if active:
        return dict(active[0].state)
    item = _load(jid)
    item.pop("output")
    if item["status"] == "running":
        item.update(status="failed", message="NovaCut đã khởi động lại. Mở kịch bản đã lưu để dựng lại.")
    return item


@router.get("/jobs")
async def history(request: Request):
    result = []
    recent = sorted((p for p in ROOT.glob("*/status.json")
                     if re.fullmatch(r"[a-f0-9]{32}", p.parent.name)
                     and not p.is_symlink() and not p.parent.is_symlink()),
                    key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in recent[:30]:
        try:
            result.append(_state(request, path.parent.name))
        except HTTPException:
            continue
    return {"jobs": sorted(result, key=lambda job: job["created"], reverse=True)[:30]}


@router.get("/jobs/{jid}")
async def status(request: Request, jid: ID):
    return _state(request, jid)


@router.post("/jobs/{jid}/cancel")
async def cancel(request: Request, jid: ID):
    active = request.app.state.whatif_active.get(jid)
    if active and active[0].state["status"] == "running":
        active[0].stopped = True
        active[0].state["message"] = "Đang dừng…"
    return _state(request, jid)


@router.get("/jobs/{jid}/files/{name}")
def file(jid: ID, name: str, download: bool = False):
    data = _load(jid)
    folder = Path(data["output"])
    path = folder / name
    if (name not in NAMES or data["status"] != "done" or folder.name != "WhatIf_" + jid
            or folder.parent.name != SUBFOLDER_MAP["ai_created"] or folder.is_symlink()
            or path.is_symlink() or not path.is_file() or not any(f["label"] == name for f in data["files"])):
        raise HTTPException(404, "Không tìm thấy tệp của dự án 3D.")
    return FileResponse(path, filename=name, media_type=MIME[path.suffix],
                        content_disposition_type="attachment" if download else "inline")
