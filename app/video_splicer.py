from __future__ import annotations

import asyncio
import math
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Callable, Literal, Optional
import uuid

from PIL import Image
from pydantic import BaseModel, Field

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .downloader import _headers_for_url, extract_url
from .media_utils import (
    fast_copy_file,
    ffconcat_entry,
    ffmpeg_has_encoder,
    get_media_info,
    run_cmd,
    run_ffmpeg_with_progress,
)
from .storage_manager import save_to_output_folder

SPLICER_DIR = WORKSPACE_DIR / "splicer"
SPLICER_DIR.mkdir(parents=True, exist_ok=True)
SPLICER_UPLOADS_DIR = SPLICER_DIR / "uploads"
SPLICER_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
SPLICER_THUMBS_DIR = SPLICER_DIR / "thumbs"
SPLICER_THUMBS_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def parse_timecode_flexible(raw: Optional[str | float | int]) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        v = float(raw)
        return v if v >= 0 else None
    s = str(raw).strip()
    if not s or s.lower() in ("end", "het", "đến hết", "den het", "full", "max"):
        return None
    if ":" not in s:
        try:
            v = float(s.replace(",", "."))
            return max(0.0, v)
        except ValueError:
            return None
    parts = [p.strip().replace(",", ".") for p in s.split(":")]
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        return max(0.0, nums[0] * 60.0 + nums[1])
    if len(nums) == 3:
        return max(0.0, nums[0] * 3600.0 + nums[1] * 60.0 + nums[2])
    return None


def probe_splicer_media(media_path: Path) -> dict[str, object]:
    if not media_path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp: {media_path}")

    # The cache may have been removed by the workspace cleanup command.
    SPLICER_THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    ext = media_path.suffix.lower()
    thumb_id = f"th_{abs(hash((str(media_path.resolve()), media_path.stat().st_mtime_ns))) % (10**12)}.jpg"
    thumb_path = SPLICER_THUMBS_DIR / thumb_id

    if ext in IMAGE_EXTS:
        with Image.open(media_path) as im:
            w, h = im.size
            if not thumb_path.exists():
                rgb = im.convert("RGB")
                rgb.thumbnail((320, 180))
                rgb.save(thumb_path, format="JPEG", quality=82)
        return {
            "path": str(media_path),
            "name": media_path.name,
            "is_image": True,
            "duration": 4.0,
            "width": w,
            "height": h,
            "has_audio": False,
            "size_mb": round(media_path.stat().st_size / (1024 * 1024), 2),
            "thumb_url": f"/api/splicer/thumb/{thumb_id}",
        }

    info = get_media_info(media_path)
    if not info.get("has_video"):
        raise ValueError(f"Tệp không có hình ảnh video: {media_path.name}")
    dur = max(0.2, float(info.get("duration") or 0.0))
    if not thumb_path.exists():
        ffmpeg, _ = ensure_ffmpeg()
        seek_t = min(max(0.0, dur * 0.15), max(0.0, dur - 0.1))
        try:
            run_cmd([
                ffmpeg, "-y",
                "-ss", f"{seek_t:.2f}",
                "-i", str(media_path),
                "-frames:v", "1",
                "-vf", "scale=320:-2",
                "-q:v", "5",
                str(thumb_path),
            ])
        except Exception:
            pass

    return {
        "path": str(media_path),
        "name": media_path.name,
        "is_image": False,
        "duration": round(dur, 3),
        "width": int(info.get("width") or 1280),
        "height": int(info.get("height") or 720),
        "has_audio": bool(info.get("has_audio")),
        "vcodec": str(info.get("vcodec") or ""),
        "size_mb": round(media_path.stat().st_size / (1024 * 1024), 2),
        "thumb_url": f"/api/splicer/thumb/{thumb_id}" if thumb_path.exists() else "",
    }


def download_url_for_splicer(raw_url: str) -> Path:
    import yt_dlp

    url = extract_url(raw_url)
    ffmpeg_path, _ = ensure_ffmpeg()
    SPLICER_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    uid_tag = uuid.uuid4().hex[:7]
    out_tmpl = str(SPLICER_UPLOADS_DIR / f"urlclip_{int(time.time())}_{uid_tag}.%(ext)s")
    ydl_opts = {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best",
        "merge_output_format": "mp4",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "http_headers": _headers_for_url(url),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)
    matches = sorted(SPLICER_UPLOADS_DIR.glob(f"urlclip_*_{uid_tag}.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not matches:
        raise RuntimeError("Không tải được video từ đường dẫn đã nhập.")
    return matches[0]


class SpliceClipItem(BaseModel):
    clip_id: str = ""
    path: str
    label: str = ""
    start_time: Optional[str | float] = 0.0
    end_time: Optional[str | float] = None
    image_duration: float = Field(default=4.0, ge=0.5, le=60.0)
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    volume: float = Field(default=1.0, ge=0.0, le=2.5)
    muted: bool = False
    mirror: bool = False
    vertical_flip: bool = False
    rotate_deg: Literal[0, 90, 180, 270] = 0


class SplicerRenderRequest(BaseModel):
    title: str = "Video_CatGhep"
    clips: list[SpliceClipItem]
    engine_mode: Literal["auto_smart", "fast_lossless", "pro_normalized"] = "auto_smart"
    aspect_ratio: Literal["auto_first", "16:9", "9:16", "4:5", "1:1", "original"] = "auto_first"
    fit_mode: Literal["blur_pad", "crop_fill", "stretch_exact", "black_pad"] = "blur_pad"
    resolution: Literal["720p", "1080p", "1440p", "2160p"] = "1080p"
    transition: Literal[
        "none",
        "fade",
        "fadeblack",
        "fadewhite",
        "smoothleft",
        "smoothright",
        "wipeleft",
        "circleopen",
    ] = "none"
    transition_dur: float = Field(default=0.45, ge=0.15, le=2.0)
    bgm_path: str = ""
    bgm_volume: float = Field(default=0.35, ge=0.0, le=2.0)
    normalize_audio: bool = True
    logo_path: str = ""
    logo_position: Literal["top_right", "top_left", "bottom_right", "bottom_left", "center"] = "top_right"
    logo_scale_pct: int = Field(default=15, ge=3, le=60)
    logo_opacity: float = Field(default=0.92, ge=0.1, le=1.0)


class BatchSplitRequest(BaseModel):
    video_path: str
    split_mode: Literal["by_seconds", "by_parts"] = "by_seconds"
    segment_seconds: float = Field(default=60.0, ge=3.0, le=7200.0)
    num_parts: int = Field(default=3, ge=2, le=60)
    fast_stream_copy: bool = True
    title_prefix: str = ""


class SplicerJobStatus(BaseModel):
    job_id: str
    title: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    progress: int = 0
    message: str = "Đang chuẩn bị bàn cắt ghép..."
    clip_count: int = 0
    total_duration: float = 0.0
    saved_path: Optional[str] = None
    stream_url: Optional[str] = None
    download_url: Optional[str] = None
    error: Optional[str] = None
    created_at: float = Field(default_factory=time.time)


def _resolve_canvas_dimensions(
    aspect_ratio: str,
    resolution: str,
    first_w: int,
    first_h: int,
) -> tuple[int, int]:
    base_short = {"720p": 720, "1080p": 1080, "1440p": 1440, "2160p": 2160}.get(resolution, 1080)
    if aspect_ratio in ("auto_first", "original"):
        if first_w >= first_h:
            ar = first_w / max(1, first_h)
            h = base_short
            w = int(round(h * ar))
        else:
            ar = first_h / max(1, first_w)
            w = base_short
            h = int(round(w * ar))
    elif aspect_ratio == "16:9":
        h = base_short
        w = int(round(h * 16 / 9))
    elif aspect_ratio == "9:16":
        w = base_short
        h = int(round(w * 16 / 9))
    elif aspect_ratio == "4:5":
        w = base_short
        h = int(round(w * 5 / 4))
    elif aspect_ratio == "1:1":
        w = base_short
        h = base_short
    else:
        w, h = first_w, first_h

    w = max(64, w - (w % 2))
    h = max(64, h - (h % 2))
    return w, h


def _build_video_fit_filter(
    out_w: int,
    out_h: int,
    fit_mode: str,
    mirror: bool,
    speed: float,
    vertical_flip: bool = False,
    rotate_deg: int = 0,
) -> str:
    ops: list[str] = []
    if rotate_deg == 90:
        ops.append("transpose=1")
    elif rotate_deg == 180:
        ops.append("transpose=1,transpose=1")
    elif rotate_deg == 270:
        ops.append("transpose=2")
    if mirror:
        ops.append("hflip")
    if vertical_flip:
        ops.append("vflip")
    if abs(speed - 1.0) > 0.01:
        ops.append(f"setpts={1.0 / speed:.5f}*PTS")

    pre = (",".join(ops) + ",") if ops else ""

    if fit_mode == "stretch_exact":
        return f"{pre}scale={out_w}:{out_h}:flags=lanczos,setsar=1,fps=30,format=yuv420p"
    if fit_mode == "crop_fill":
        return (
            f"{pre}scale={out_w}:{out_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={out_w}:{out_h},setsar=1,fps=30,format=yuv420p"
        )
    if fit_mode == "black_pad":
        return (
            f"{pre}scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p"
        )
    # Default: blur_pad (Ambient Blur Studio Background)
    bw = max(32, (out_w // 4) - ((out_w // 4) % 2))
    bh = max(32, (out_h // 4) - ((out_h // 4) % 2))
    return (
        f"{pre}split=2[vbg0][vfg0];"
        f"[vbg0]scale={bw}:{bh}:force_original_aspect_ratio=increase,"
        f"crop={bw}:{bh},boxblur=16:2,eq=brightness=-0.10:saturation=1.18,"
        f"scale={out_w}:{out_h},setsar=1[vbg];"
        f"[vfg0]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1[vfg];"
        f"[vbg][vfg]overlay=(W-w)/2:(H-h)/2:shortest=1,fps=30,format=yuv420p"
    )


def _build_atempo_chain(speed: float) -> str:
    s = max(0.25, min(4.0, float(speed)))
    parts: list[str] = []
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 0.01:
        parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def _can_use_fast_lossless(req: SplicerRenderRequest, metas: list[dict[str, object]]) -> bool:
    if req.engine_mode == "pro_normalized":
        return False
    if req.transition != "none" or bool(req.bgm_path.strip()) or bool(req.logo_path.strip()):
        return False
    if req.engine_mode == "auto_smart":
        # Only use stream-copy automatically when user requested original aspect & single or identical H.264 streams without sub-second speed/volume edits
        if req.aspect_ratio != "original":
            return False
    for c, m in zip(req.clips, metas):
        if m.get("is_image"):
            return False
        # Concatenating trimmed stream copies can include preroll from the
        # previous keyframe. Use frame-accurate cuts for a multi-clip edit.
        if len(metas) > 1:
            end = parse_timecode_flexible(c.end_time)
            if (parse_timecode_flexible(c.start_time) or 0) > 0 or (
                end and end < float(m["duration"])
            ):
                return False
        if abs(c.speed - 1.0) > 0.01 or abs(c.volume - 1.0) > 0.01 or c.muted or c.mirror or c.vertical_flip or c.rotate_deg != 0:
            return False
    if len(metas) > 1:
        ref = (metas[0].get("width"), metas[0].get("height"), metas[0].get("vcodec"), metas[0].get("has_audio"))
        for m in metas[1:]:
            if (m.get("width"), m.get("height"), m.get("vcodec"), m.get("has_audio")) != ref:
                return False
    if metas and metas[0].get("vcodec") != "h264":
        return False
    return True


def _chain_xfade_pair_or_batch(
    seg_paths: list[Path],
    transition: str,
    transition_dur: float,
    out_mp4: Path,
    v_enc: list[str],
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    durs = [max(0.35, float(get_media_info(p).get("duration") or 1.0)) for p in seg_paths]
    min_d = min(durs)
    td = min(float(transition_dur), min_d * 0.38)

    if len(seg_paths) == 1:
        fast_copy_file(seg_paths[0], out_mp4)
        return out_mp4

    # Fallback to zero-loss concat if transition is disabled or clips are ultra-short (<0.35s)
    if transition == "none" or td < 0.12:
        list_txt = out_mp4.parent / f"concat_{uuid.uuid4().hex[:6]}.txt"
        lines = [ffconcat_entry(p) for p in seg_paths]
        list_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run_cmd([
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_txt),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out_mp4),
        ])
        list_txt.unlink(missing_ok=True)
        return out_mp4

    # If >10 clips with xfade, fold in batches of 8 to keep filtergraph ultra-lightweight
    if len(seg_paths) > 10:
        batch_outs: list[Path] = []
        chunk_sz = 8
        for idx in range(0, len(seg_paths), chunk_sz):
            sub = seg_paths[idx : idx + chunk_sz]
            b_out = out_mp4.parent / f"batch_xf_{idx // chunk_sz}_{uuid.uuid4().hex[:5]}.mp4"
            _chain_xfade_pair_or_batch(sub, transition, td, b_out, v_enc, None, cancel_event)
            batch_outs.append(b_out)
        return _chain_xfade_pair_or_batch(batch_outs, transition, td, out_mp4, v_enc, progress_cb, cancel_event)

    inputs: list[str] = []
    fc_parts: list[str] = []
    for idx, p in enumerate(seg_paths):
        inputs.extend(["-i", str(p)])
        fc_parts.append(f"[{idx}:v]settb=AVTB,fps=30,format=yuv420p[sv{idx}]")
        fc_parts.append(f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[sa{idx}]")

    cum_dur = durs[0]
    prev_v = "sv0"
    prev_a = "sa0"
    for idx in range(1, len(seg_paths)):
        offset = max(0.05, cum_dur - td)
        out_v = f"xv{idx}"
        out_a = f"xa{idx}"
        fc_parts.append(
            f"[{prev_v}][sv{idx}]xfade=transition={transition}:duration={td:.3f}:offset={offset:.3f}[{out_v}]"
        )
        fc_parts.append(
            f"[{prev_a}][sa{idx}]acrossfade=d={td:.3f}:c1=tri:c2=tri[{out_a}]"
        )
        prev_v = out_v
        prev_a = out_a
        cum_dur = offset + durs[idx]

    cmd = [
        ffmpeg, "-y", "-threads", "0",
        *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", f"[{prev_v}]",
        "-map", f"[{prev_a}]",
        *v_enc,
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    run_ffmpeg_with_progress(
        cmd,
        total_duration=max(0.5, cum_dur),
        progress_cb=progress_cb,
        stage_prefix="Đang ghép chuyển cảnh mượt",
        cancel_event=cancel_event,
    )
    return out_mp4


def execute_splicer_job(
    req: SplicerRenderRequest,
    work_dir: Path,
    progress_cb: Callable[[int, str], None],
    cancel_event: threading.Event,
) -> tuple[Path, float]:
    if not req.clips:
        raise ValueError("Danh sách cắt ghép đang trống. Vui lòng thêm ít nhất 1 đoạn Video hoặc Ảnh!")

    ffmpeg, _ = ensure_ffmpeg()
    has_vt = ffmpeg_has_encoder("h264_videotoolbox")

    metas: list[dict[str, object]] = []
    for idx, clip in enumerate(req.clips):
        p = Path(clip.path)
        if not p.exists():
            raise FileNotFoundError(f"Đoạn #{idx + 1} không tồn tại: {clip.path}")
        metas.append(probe_splicer_media(p))

    first_w = int(metas[0]["width"])  # type: ignore[arg-type]
    first_h = int(metas[0]["height"])  # type: ignore[arg-type]
    if req.clips[0].rotate_deg in (90, 270):
        first_w, first_h = first_h, first_w
    out_w, out_h = _resolve_canvas_dimensions(req.aspect_ratio, req.resolution, first_w, first_h)

    total_pixels = out_w * out_h
    v_bitrate = "14M" if total_pixels >= 3600000 else ("9M" if total_pixels >= 2000000 else "6M")
    v_enc = (
        ["-c:v", "h264_videotoolbox", "-b:v", v_bitrate, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if has_vt
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    # ==========================================================================
    # PATH A: ULTRA-FAST LOSSLESS STREAM COPY (0 RE-ENCODE)
    # ==========================================================================
    if _can_use_fast_lossless(req, metas):
        progress_cb(12, "⚡ Đang cắt & nối siêu tốc không nén lại (Stream-Copy Lossless)...")
        seg_files: list[Path] = []
        n_clips = len(req.clips)
        for idx, (clip, meta) in enumerate(zip(req.clips, metas)):
            if cancel_event.is_set():
                raise RuntimeError("Đã huỷ tiến trình cắt ghép.")
            src = Path(clip.path)
            full_dur = float(meta["duration"])  # type: ignore[arg-type]
            st = parse_timecode_flexible(clip.start_time) or 0.0
            et = parse_timecode_flexible(clip.end_time)
            if et is None or et <= 0 or et > full_dur:
                et = full_dur
            if et <= st + 0.08:
                raise ValueError(f"Đoạn #{idx + 1}: Mốc kết thúc ({et:.2f}s) phải lớn hơn mốc bắt đầu ({st:.2f}s).")

            seg_p = work_dir / f"lossless_seg_{idx:03d}.mp4"
            if st <= 0.02 and abs(et - full_dur) <= 0.05:
                fast_copy_file(src, seg_p)
            else:
                run_cmd([
                    ffmpeg, "-y",
                    "-ss", f"{st:.3f}",
                    "-to", f"{et:.3f}",
                    "-i", str(src),
                    "-c", "copy",
                    "-movflags", "+faststart",
                    str(seg_p),
                ])
            seg_files.append(seg_p)
            pct = 15 + int((idx + 1) * 70 / max(1, n_clips))
            progress_cb(pct, f"⚡ Đã cắt siêu tốc đoạn {idx + 1}/{n_clips}...")

        merged_raw = work_dir / "merged_final.mp4"
        if len(seg_files) == 1:
            fast_copy_file(seg_files[0], merged_raw)
        else:
            list_txt = work_dir / "lossless_concat.txt"
            list_txt.write_text(
                "\n".join(ffconcat_entry(p) for p in seg_files) + "\n",
                encoding="utf-8",
            )
            run_cmd([
                ffmpeg, "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(list_txt),
                "-c", "copy",
                "-movflags", "+faststart",
                str(merged_raw),
            ])

        if cancel_event.is_set():
            raise RuntimeError("Đã huỷ tiến trình cắt ghép.")
        final_dur = float(get_media_info(merged_raw).get("duration") or 0.0)
        saved = save_to_output_folder(merged_raw, "edited", req.title or "Video_CatGhep")
        return saved, final_dur

    # ==========================================================================
    # PATH B: FRAME-ACCURATE MULTI-CLIP NORMALIZER + XFADE + GLOBAL BGM
    # ==========================================================================
    n_clips = len(req.clips)
    seg_paths: list[Path] = []
    stage1_weight = 68 if (req.transition != "none" and n_clips > 1) else 88

    for idx, (clip, meta) in enumerate(zip(req.clips, metas)):
        if cancel_event.is_set():
            raise RuntimeError("Đã huỷ tiến trình cắt ghép.")

        src = Path(clip.path)
        is_img = bool(meta.get("is_image"))
        seg_out = work_dir / f"norm_seg_{idx:03d}.mp4"

        if is_img:
            dur = max(0.5, float(clip.image_duration or 4.0))
            v_flt = _build_video_fit_filter(out_w, out_h, req.fit_mode, clip.mirror, 1.0, clip.vertical_flip, clip.rotate_deg)
            cmd = [
                ffmpeg, "-y", "-threads", "0",
                "-loop", "1", "-t", f"{dur:.3f}", "-i", str(src),
                "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-filter_complex", f"[0:v]{v_flt}[vout]",
                "-map", "[vout]", "-map", "1:a:0",
                *v_enc,
                "-r", "30", "-video_track_timescale", "30000",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-shortest",
                str(seg_out),
            ]
            base_pct = int(idx * stage1_weight / n_clips)
            span_pct = max(2, int(stage1_weight / n_clips))
            run_ffmpeg_with_progress(
                cmd,
                total_duration=dur,
                progress_cb=lambda p, msg, b=base_pct, sp=span_pct, i=idx: progress_cb(
                    b + int(p * sp / 100),
                    f"Đang dựng ảnh #{i + 1}/{n_clips} ({p}%)",
                ),
                stage_prefix=f"Đoạn ảnh #{idx + 1}",
                cancel_event=cancel_event,
            )
            seg_paths.append(seg_out)
            continue

        full_dur = float(meta["duration"])  # type: ignore[arg-type]
        st = parse_timecode_flexible(clip.start_time) or 0.0
        et = parse_timecode_flexible(clip.end_time)
        if et is None or et <= 0 or et > full_dur:
            et = full_dur
        if et <= st + 0.08:
            raise ValueError(f"Đoạn #{idx + 1} ({src.name}): Mốc Đến ({et:.2f}s) phải lớn hơn mốc Từ ({st:.2f}s).")

        raw_dur = et - st
        spd = max(0.25, min(4.0, float(clip.speed or 1.0)))
        out_seg_dur = max(0.25, raw_dur / spd)

        v_flt = _build_video_fit_filter(out_w, out_h, req.fit_mode, clip.mirror, spd, clip.vertical_flip, clip.rotate_deg)
        has_aud = bool(meta.get("has_audio")) and not clip.muted and clip.volume > 0.001

        seek_args = ["-ss", f"{st:.3f}", "-t", f"{raw_dur:.3f}", "-i", str(src)]
        if has_aud:
            a_ops: list[str] = []
            atempo = _build_atempo_chain(spd)
            if atempo:
                a_ops.append(atempo)
            if req.normalize_audio:
                a_ops.append("loudnorm=I=-16:TP=-1.5:LRA=11")
            # Apply user volume after normalization so loudnorm cannot undo it.
            if abs(clip.volume - 1.0) > 0.01:
                a_ops.append(f"volume={clip.volume:.3f}")
            a_ops.append("aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo")
            # A short soundtrack must not truncate the picture via -shortest.
            a_ops.append(f"apad=whole_dur={out_seg_dur:.3f}")
            a_chain = ",".join(a_ops)
            fc = f"[0:v]{v_flt}[vout];[0:a]{a_chain}[aout]"
            cmd = [
                ffmpeg, "-y", "-threads", "0",
                *seek_args,
                "-filter_complex", fc,
                "-map", "[vout]", "-map", "[aout]",
                *v_enc,
                "-r", "30", "-video_track_timescale", "30000",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-shortest",
                str(seg_out),
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-threads", "0",
                *seek_args,
                "-f", "lavfi", "-t", f"{out_seg_dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-filter_complex", f"[0:v]{v_flt}[vout]",
                "-map", "[vout]", "-map", "1:a:0",
                *v_enc,
                "-r", "30", "-video_track_timescale", "30000",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-shortest",
                str(seg_out),
            ]

        base_pct = 4 + int(idx * stage1_weight / n_clips)
        span_pct = max(2, int(stage1_weight / n_clips))
        run_ffmpeg_with_progress(
            cmd,
            total_duration=out_seg_dur,
            progress_cb=lambda p, msg, b=base_pct, sp=span_pct, i=idx: progress_cb(
                min(92, b + int(p * sp / 100)),
                f"✂️ Đang cắt & chuẩn hoá đoạn {i + 1}/{n_clips}: {p}%",
            ),
            stage_prefix=f"Đoạn #{idx + 1}",
            cancel_event=cancel_event,
        )
        seg_paths.append(seg_out)

    # Stage 2: Join / Xfade all normalized clips
    joined_mp4 = work_dir / "joined_master.mp4"
    progress_cb(stage1_weight + 4, f"🔗 Đang ghép nối liền mạch {n_clips} đoạn...")
    _chain_xfade_pair_or_batch(
        seg_paths=seg_paths,
        transition=req.transition,
        transition_dur=req.transition_dur,
        out_mp4=joined_mp4,
        v_enc=v_enc,
        progress_cb=lambda p, msg: progress_cb(
            min(96, stage1_weight + 4 + int(p * (94 - stage1_weight) / 100)),
            msg,
        ),
        cancel_event=cancel_event,
    )

    # Stage 2B: Optional Persistent Image Logo Stamp Across Merged Video
    cur_master = joined_mp4
    if req.logo_path and Path(req.logo_path).exists():
        progress_cb(95, "🏷️ Đang đóng dấu Ảnh Logo lên toàn video cắt ghép...")
        logo_stamped = work_dir / "joined_with_logo.mp4"
        lw = max(32, int(round(out_w * req.logo_scale_pct / 100.0)))
        pos_map = {
            "top_right": "W-w-28:28",
            "top_left": "28:28",
            "bottom_right": "W-w-28:H-h-36",
            "bottom_left": "28:H-h-36",
            "center": "(W-w)/2:(H-h)/2",
        }
        ov_xy = pos_map.get(req.logo_position, "W-w-28:28")
        run_cmd([
            ffmpeg, "-y", "-threads", "0",
            "-i", str(cur_master),
            "-i", str(Path(req.logo_path)),
            "-filter_complex",
            f"[1:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={req.logo_opacity:.2f}[lg];"
            f"[0:v][lg]overlay={ov_xy}:format=auto,format=yuv420p[vlg]",
            "-map", "[vlg]", "-map", "0:a:0",
            *v_enc, "-c:a", "copy", "-movflags", "+faststart",
            str(logo_stamped),
        ])
        cur_master = logo_stamped

    # Stage 3: Optional Global Background Music Mix (0 video re-encode!)
    final_mp4 = cur_master
    if req.bgm_path and req.bgm_volume > 0 and Path(req.bgm_path).is_file():
        progress_cb(97, "🎵 Đang hoà trộn nhạc nền xuyên suốt toàn video...")
        bgm_mixed = work_dir / "joined_with_bgm.mp4"
        bv = float(req.bgm_volume)
        run_cmd([
            ffmpeg, "-y", "-threads", "0",
            "-i", str(cur_master),
            "-stream_loop", "-1", "-i", str(Path(req.bgm_path)),
            "-filter_complex",
            f"[1:a]volume={bv:.3f},aresample=44100[bgm];"
            f"[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.96[amixout]",
            "-map", "0:v:0", "-map", "[amixout]",
            "-c:v", "copy", "-tag:v", "avc1",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(bgm_mixed),
        ])
        final_mp4 = bgm_mixed

    if cancel_event.is_set():
        raise RuntimeError("Đã huỷ tiến trình cắt ghép.")
    progress_cb(99, "💾 Đang đóng gói MP4 H.264 & lưu vào Kho Tệp...")
    final_dur = float(get_media_info(final_mp4).get("duration") or 0.0)
    saved = save_to_output_folder(final_mp4, "edited", req.title or "Video_CatGhep")
    return saved, round(final_dur, 2)


def run_batch_video_splitter(req: BatchSplitRequest) -> dict[str, object]:
    """
    Splits a long video into multiple equal-duration or N-part episodes (e.g. TikTok/Reels
    Phần 1, Phần 2, Phần 3...) and saves every part into Output_Files/04_Video_Da_Edit_Xoa_Logo.
    """
    src = Path(req.video_path)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp video cần chia nhỏ.")

    ffmpeg, _ = ensure_ffmpeg()
    has_vt = ffmpeg_has_encoder("h264_videotoolbox")
    info = get_media_info(src)
    total_dur = float(info.get("duration") or 0.0)
    if total_dur < 2.0:
        raise ValueError("Video quá ngắn (< 2 giây), không thể chia thành nhiều phần.")

    if not info.get("has_video"):
        raise ValueError("Tệp cần chia không có luồng hình ảnh video.")
    if req.split_mode == "by_parts":
        count = req.num_parts
        seg_len = total_dur / count
    else:
        seg_len = req.segment_seconds
        count = math.ceil(total_dur / seg_len)
        # Merge a tiny tail only for fixed-length splits. Respect explicit N.
        if count > 1 and total_dur - (count - 1) * seg_len < 1.2:
            count -= 1

    ranges = [(i * seg_len, (i + 1) * seg_len if i < count - 1 else total_dur) for i in range(count)]
    work_dir = SPLICER_DIR / f"split_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    prefix = re.sub(r'[\\/:*?"<>|]+', "_", (req.title_prefix or src.stem).strip())[:36] or "TapVideo"

    can_copy = req.fast_stream_copy and info.get("vcodec") == "h264"
    v_enc = (
        ["-c:v", "h264_videotoolbox", "-b:v", "7M", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if has_vt
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    exported: list[dict[str, object]] = []
    try:
        for idx, (st, et) in enumerate(ranges, start=1):
            tmp_mp4 = work_dir / f"part_{idx:02d}.mp4"
            if can_copy:
                run_cmd([
                    ffmpeg, "-y",
                    "-ss", f"{st:.3f}",
                    "-to", f"{et:.3f}",
                    "-i", str(src),
                    "-c", "copy",
                    "-movflags", "+faststart",
                    str(tmp_mp4),
                ])
            else:
                run_cmd([
                    ffmpeg, "-y", "-threads", "0",
                    "-ss", f"{st:.3f}",
                    "-to", f"{et:.3f}",
                    "-i", str(src),
                    *v_enc,
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(tmp_mp4),
                ])
            saved = save_to_output_folder(tmp_mp4, "edited", f"{prefix}_Phan{idx:02d}")
            import urllib.parse

            q_saved = urllib.parse.quote(str(saved), safe="")
            exported.append({
                "part": idx,
                "name": saved.name,
                "saved_path": str(saved),
                "start_sec": round(st, 2),
                "end_sec": round(et, 2),
                "duration": round(et - st, 2),
                "stream_url": f"/api/storage/stream-abs?path={q_saved}",
                "download_url": f"/api/storage/stream-abs?path={q_saved}&download=true",
            })
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    return {
        "count": len(exported),
        "total_duration": round(total_dur, 2),
        "parts": exported,
    }


class SplicerManager:
    def __init__(self) -> None:
        self.jobs: dict[str, SplicerJobStatus] = {}
        self._cancel_flags: dict[str, threading.Event] = {}

    def start_job(self, req: SplicerRenderRequest) -> SplicerJobStatus:
        job_id = uuid.uuid4().hex[:10]
        job = SplicerJobStatus(
            job_id=job_id,
            title=req.title or "Video_CatGhep",
            status="queued",
            progress=2,
            message="Đang khởi tạo tiến trình cắt ghép...",
            clip_count=len(req.clips),
        )
        cancel_ev = threading.Event()
        self.jobs[job_id] = job
        self._cancel_flags[job_id] = cancel_ev
        asyncio.create_task(self._run_job(job_id, req, cancel_ev))
        return job

    def get_job(self, job_id: str) -> Optional[SplicerJobStatus]:
        return self.jobs.get(job_id)

    def cancel_job(self, job_id: str) -> bool:
        ev = self._cancel_flags.get(job_id)
        job = self.jobs.get(job_id)
        if ev:
            ev.set()
        if job and job.status in ("queued", "running"):
            job.status = "cancelled"
            job.message = "Đã huỷ xuất video cắt ghép."
            return True
        return False

    async def _run_job(
        self,
        job_id: str,
        req: SplicerRenderRequest,
        cancel_ev: threading.Event,
    ) -> None:
        job = self.jobs[job_id]
        if cancel_ev.is_set():
            self._cancel_flags.pop(job_id, None)
            return
        job.status = "running"
        work_dir = SPLICER_DIR / f"job_{job_id}"
        work_dir.mkdir(parents=True, exist_ok=True)

        def _on_prog(pct: int, msg: str) -> None:
            if cancel_ev.is_set():
                return
            job.progress = max(job.progress, min(99, pct))
            job.message = msg

        try:
            saved_path, total_dur = await asyncio.to_thread(
                execute_splicer_job,
                req,
                work_dir,
                _on_prog,
                cancel_ev,
            )
            if cancel_ev.is_set():
                return
            import urllib.parse

            enc_p = urllib.parse.quote(str(saved_path), safe="")
            job.saved_path = str(saved_path)
            job.total_duration = total_dur
            job.stream_url = f"/api/storage/stream-abs?path={enc_p}"
            job.download_url = f"/api/storage/stream-abs?path={enc_p}&download=true"
            job.progress = 100
            job.status = "completed"
            job.message = f"✓ Đã cắt ghép hoàn tất {len(req.clips)} đoạn ({total_dur:.1f}s) → {saved_path.name}"
        except Exception as exc:
            if cancel_ev.is_set():
                job.status = "cancelled"
                job.message = "Đã dừng tiến trình cắt ghép theo yêu cầu."
            else:
                job.status = "failed"
                job.error = str(exc)
                job.message = f"Lỗi cắt ghép: {exc}"
        finally:
            self._cancel_flags.pop(job_id, None)
            shutil.rmtree(work_dir, ignore_errors=True)


splicer_manager = SplicerManager()
