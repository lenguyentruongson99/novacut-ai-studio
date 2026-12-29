"""Import user exports from Muse or Flow. Browser credentials stay on the provider's site."""
from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable, Literal

import aiofiles
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..config import ensure_ffmpeg
from . import film_api
from .film_continuity import last_frame
from .muse_assembly import _probe, _run
from .muse_gateway import MuseError, _validate_mp4
from .muse_pool import BatchOptions, MIN_FREE_BYTES, QueueError

_MAX_FILE = 512 * 1024**2
_MAX_FILM = 2 * 1024**3
_ROOT = "/web/{plan_id}"


class WebExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)
    renderer: Literal["flow_web", "muse_web"]
    voice: Literal["none", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural", "system", "piper", "vieneu",
                   "de-dialogue"] = "none"
    subtitles: StrictBool = False


def _check(draft: film_api.Draft):
    if len(draft.shots) != draft.brief.count:
        raise QueueError("Viết xong kịch bản trước khi nhập video.")


def _folder(root: Path, plan_id: str) -> Path:
    if not re.fullmatch("[0-9a-f]{32}", plan_id):
        raise HTTPException(404, "Không tìm thấy kịch bản.")
    path = root / "web_films" / plan_id
    if path.parent.is_symlink() or path.is_symlink():
        raise QueueError("Thư mục video của kịch bản không hợp lệ.")
    return path


def _scene(folder: Path, idx: int) -> Path:
    return folder / f"scene_{idx:04d}.mp4"


def _check_writable(state, plan_id):
    active = state.muse_assembly
    if active.running and state.muse_queue.gateway_url(active.batch_id) == "web:" + plan_id:
        raise QueueError("Đang ghép phim. Hãy chờ trước khi thay cảnh.")


def _clips(folder: Path, count: int) -> list[dict]:
    result = []
    for idx in range(1, count + 1):
        path = _scene(folder, idx)
        if not path.is_file() or path.is_symlink():
            continue
        stat = path.stat()
        result.append({"index": idx, "bytes": stat.st_size, "version": str(stat.st_mtime_ns)})
    return result


async def _receive(request: Request, path: Path, maximum: int):
    header = request.headers.get("content-length", "")
    if header and (not header.isdecimal() or len(header) > 12 or int(header) > maximum):
        raise QueueError("Video vượt giới hạn dung lượng.", 413)
    used = 0
    async with aiofiles.open(path, "xb") as out:
        async for chunk in request.stream():
            used += len(chunk)
            if used > maximum:
                raise QueueError("Video vượt giới hạn dung lượng.", 413)
            if shutil.disk_usage(path.parent).free < MIN_FREE_BYTES + len(chunk):
                raise QueueError("Không đủ dung lượng để nhập video.", 507)
            await out.write(chunk)
    if used < 32 or (header and int(header) != used):
        raise QueueError("Tệp video rỗng hoặc chưa tải đủ.", 422)


def _check_boxes(path: Path):
    # A fast-start MP4 can still advertise its original duration after a
    # truncated download. Some decoders even report success at packet-aligned
    # EOF. Older QuickTime movies without an ftyp atom use the decode check.
    with path.open("rb") as source:
        if source.read(8)[4:] == b"ftyp":
            _validate_mp4(path, path.stat().st_size)


async def _split(source: Path, scratch: Path, count: int, seconds: float, ffmpeg: str):
    # Seek each cut from the original timeline. Re-encode so an arbitrary cut
    # between two keyframes is accurate even for a single long download.
    for i in range(count):
        await _run(
            ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
            "-ss", f"{i * seconds:.9f}", "-f", "mov", "-i", str(source),
            "-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-t", f"{seconds:.9f}",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-threads", "4",
            "-c:a", "aac", "-b:a", "192k", str(_scene(scratch, i+1)), timeout=240,
        )


def _publish(scratch: Path, folder: Path, indices):
    # Validate every segment before replacing any existing upload. Restore
    # previous files if the local move fails (e.g. an open file on Windows).
    backup = scratch / "old"
    backup.mkdir()
    moved = []
    try:
        for idx in indices:
            dest = _scene(folder, idx)
            saved = _scene(backup, idx)
            if dest.is_symlink():
                raise QueueError("Tệp nhập của cảnh không hợp lệ.")
            if dest.exists():
                dest.replace(saved)
            moved.append((dest, saved))
            _scene(scratch, idx).replace(dest)
    except (OSError, QueueError):
        for dest, saved in reversed(moved):
            if saved.is_file():
                saved.replace(dest)
            else:
                dest.unlink(missing_ok=True)
        raise


def _status(state, draft, folder):
    record = state.muse_queue.db.execute(
        "SELECT b.id, t.overview FROM batches b JOIN film_tracks t ON t.batch_id=b.id "
        "WHERE b.base_url=? ORDER BY b.created_at DESC LIMIT 1", ("web:" + draft.id,)
    ).fetchone()
    clips = _clips(folder, draft.brief.count)
    if record:
        stored = json.loads(record["overview"])
        if stored.get("revision") != draft.revision or stored.get("clips") != clips:
            record = None
    return {"clips": clips, "export": state.muse_assembly.status(record["id"]) if record else None}


def install_web_film(router: APIRouter, workspace: Callable[[], Path]):
    @router.get(_ROOT)
    async def web_status(request: Request, plan_id: str):
        folder = _folder(workspace(), plan_id)
        return _status(request.app.state, film_api.get_plan(plan_id), folder)

    @router.put(_ROOT + "/clips/{index}")
    async def import_web_clip(request: Request, plan_id: str, index: int, revision: int):
        folder = _folder(workspace(), plan_id)
        state = request.app.state
        with film_api._edit(plan_id, revision) as draft:
            _check(draft)
            count = draft.brief.count
            if not 0 <= index <= count:
                raise QueueError("Chỉ số cảnh không hợp lệ.", 422)
            _check_writable(state, plan_id)
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".import-", dir=folder) as tmp:
                scratch = Path(tmp)
                path = _scene(scratch, index)
                await _receive(request, path, _MAX_FILE if index else _MAX_FILM)
                ffmpeg, probe = await asyncio.to_thread(ensure_ffmpeg)
                try:
                    await asyncio.to_thread(_check_boxes, path)
                    width, height, seconds, _ = await _probe(probe, path)
                    length = seconds if index else seconds / count
                    minimum = 2.5 if draft.brief.target_seconds else .1
                    if not math.isfinite(length) or not minimum <= length <= 120:
                        raise QueueError(f"Mỗi cảnh cần dài từ {minimum:g} đến 120 giây. Kiểm tra lại tệp.", 422)
                    if min(width, height) < 2 or width * height > 40_000_000:
                        raise QueueError("Độ phân giải video không phù hợp.", 422)
                    if index:
                        # A single import bypasses _split. Decode the same
                        # streams as export before replacing a working scene.
                        await _run(
                            ffmpeg, "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
                            "-protocol_whitelist", "file", "-threads", "4", "-f", "mov", "-i", str(path),
                            "-map", "0:V:0", "-map", "0:a:0?", "-f", "null", "-", timeout=240,
                        )
                        indices = [index]
                    else:
                        if shutil.disk_usage(folder).free < MIN_FREE_BYTES + path.stat().st_size:
                            raise QueueError("Không đủ chỗ để chia video dài.", 507)
                        indices = range(1, count + 1)
                        await _split(path, scratch, count, length, ffmpeg)
                        for idx in indices:
                            _, _, size, _ = await _probe(probe, _scene(scratch, idx))
                            if not minimum <= size <= 120:
                                raise QueueError(f"Cảnh {idx} sau khi chia không đủ thời lượng.", 422)
                except (MuseError, ValueError, KeyError, TimeoutError):
                    raise QueueError("Không đọc được video. Hãy chọn tệp MP4 hoặc MOV đã tải xong.", 422) from None
                _check_writable(state, plan_id)
                _publish(scratch, folder, indices)
                return _status(state, draft, folder)

    @router.get(_ROOT + "/clips/{index}/frame.jpg")
    async def reference_frame(plan_id: str, index: int):
        folder = _folder(workspace(), plan_id)
        if not 1 <= index <= film_api.get_plan(plan_id).brief.count:
            raise QueueError("Không tìm thấy cảnh.", 404)
        path = _scene(folder, index)
        if not path.is_file() or path.is_symlink():
            raise QueueError("Chưa nhập cảnh này.", 404)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            image = Path(tmp) / "frame.jpg"
            try:
                await last_frame(path, image)
            except (OSError, ValueError, TimeoutError):
                raise QueueError("Không lấy được ảnh cuối. Hãy kiểm tra lại video.", 422) from None
            return Response(image.read_bytes(), media_type="image/jpeg",
                            headers={"Cache-Control": "no-store", "Content-Disposition":
                                     f'attachment; filename="NovaCut-{index:03d}-last.jpg"'})

    @router.get(_ROOT + "/clips/{index}")
    async def preview_clip(plan_id: str, index: int):
        path = _scene(_folder(workspace(), plan_id), index)
        if not 1 <= index <= film_api.get_plan(plan_id).brief.count or path.is_symlink() or not path.is_file():
            raise QueueError("Chưa nhập cảnh này.", 404)
        return FileResponse(path, media_type="video/mp4", headers={"X-Content-Type-Options": "nosniff",
                                                                  "Cache-Control": "no-store"})

    @router.post(_ROOT + "/export")
    async def export_web_film(request: Request, plan_id: str, req: WebExport):
        folder = _folder(workspace(), plan_id)
        state = request.app.state
        state.auto_film.require_idle()
        queue, assembly = state.muse_queue, state.muse_assembly
        with film_api._edit(plan_id, req.revision) as draft:
            _check(draft)
            brief = draft.brief
            clips = _clips(folder, brief.count)
            available = {c["index"] for c in clips}
            missing = [str(i) for i in range(1, brief.count+1) if i not in available]
            if missing:
                raise QueueError("Chưa có video cho cảnh " + ", ".join(missing[:10]) + ".")
            if brief.german_level:
                try:
                    for shot in draft.shots:
                        film_api.validate_german_shot(brief, shot)
                except ValueError as exc:
                    raise QueueError(str(exc), 422) from None
                voice, subtitles = "de-dialogue", True
                lines = [s.model_dump(include={"speaker", "narration", "translation"}) for s in draft.shots]
            else:
                if req.voice == "de-dialogue":
                    raise QueueError("Kịch bản này không có hội thoại song ngữ.", 422)
                voice, subtitles = req.voice, req.subtitles
                lines = [s.narration for s in draft.shots]
            options = BatchOptions(prompts=[s.prompt for s in draft.shots], model=req.renderer,
                                   duration=brief.duration, ratio=brief.ratio, concurrency=1,
                                   target_seconds=brief.target_seconds)

            def ready(bid):
                queue.db.execute("UPDATE items SET status='succeeded' WHERE batch_id=?", (bid,))
                queue.db.execute("UPDATE batches SET status='completed' WHERE id=?", (bid,))
                assembly.register({"id": bid, "total": brief.count}, 1)
                queue.db.execute("""
                    INSERT INTO film_tracks(run_id,batch_id,voice,subtitles,overview,narrations)
                    VALUES(?,?,?,?,?,?)
                """, ("web-" + bid, bid, voice, subtitles, json.dumps(dict(draft.notes(), revision=draft.revision, clips=clips), ensure_ascii=False),
                      json.dumps(lines, ensure_ascii=False)))

            bid = queue._create(options, "web:" + plan_id, folder, on_create=ready)
            return assembly.start(bid)
