from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import textwrap
from typing import Literal, Optional
import urllib.parse

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from pydantic import BaseModel, Field

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .frame_designer import load_system_font
from .media_utils import ffmpeg_has_encoder, get_media_info, run_cmd
from .storage_manager import save_to_output_folder
from .video_splicer import parse_timecode_flexible

EXTRAS_DIR = WORKSPACE_DIR / "creator_extras"
EXTRAS_DIR.mkdir(parents=True, exist_ok=True)


def _job_folder(prefix: str) -> Path:
    EXTRAS_DIR.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=EXTRAS_DIR))


def _load_unicode_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return load_system_font(size_px)


# ==============================================================================
# 1. MULTI-FRAME SIMULTANEOUS SPLIT-SCREEN & PiP REACTION COMPOSITOR
# ==============================================================================
class SplitScreenRequest(BaseModel):
    video1_path: str
    video2_path: str
    layout: Literal[
        "top_bottom_9_16",
        "top60_bot40_9_16",
        "left_right_16_9",
        "pip_bottom_right",
        "pip_bottom_left",
        "pip_top_right",
    ] = "top_bottom_9_16"
    audio_source: Literal["video1_only", "video2_only", "mix_both"] = "video1_only"
    duration_mode: Literal["match_video1", "shortest"] = "match_video1"
    max_duration_sec: Optional[float] = None
    title: str = "Video_GhepDoiManHinh"


def render_split_screen_video(req: SplitScreenRequest) -> dict[str, object]:
    v1 = Path(req.video1_path).expanduser().resolve()
    v2 = Path(req.video2_path).expanduser().resolve()
    if not v1.is_file():
        raise FileNotFoundError("Không tìm thấy Video 1 (Video chính).")
    if not v2.is_file():
        raise FileNotFoundError("Không tìm thấy Video 2 (Video phụ / nền giải trí / cam góc).")

    ffmpeg, _ = ensure_ffmpeg()
    has_vt = ffmpeg_has_encoder("h264_videotoolbox")
    info1 = get_media_info(v1)
    info2 = get_media_info(v2)

    dur1 = float(info1.get("duration") or 0.0)
    dur2 = float(info2.get("duration") or 0.0)
    if min(dur1, dur2) <= 0:
        raise ValueError("Không đọc được thời lượng của một trong hai video.")
    target_dur = dur1 if req.duration_mode == "match_video1" else min(dur1, dur2)
    if req.max_duration_sec and req.max_duration_sec > 0:
        target_dur = min(target_dur, float(req.max_duration_sec))

    wdir = _job_folder("split_")
    out_mp4 = wdir / "split_out.mp4"

    v_enc = (
        ["-c:v", "h264_videotoolbox", "-b:v", "8M", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if has_vt
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    try:
        if req.layout == "top_bottom_9_16":
            out_w, out_h = 1080, 1920
            h_top, h_bot = 960, 960
            v_fc = (
                f"[0:v]scale={out_w}:{h_top}:force_original_aspect_ratio=increase,crop={out_w}:{h_top},setsar=1,fps=30[vt];"
                f"[1:v]scale={out_w}:{h_bot}:force_original_aspect_ratio=increase,crop={out_w}:{h_bot},setsar=1,fps=30[vb];"
                f"[vt][vb]vstack=inputs=2,drawbox=x=0:y={h_top - 3}:w={out_w}:h=6:color=white@0.85:t=fill,format=yuv420p[vout]"
            )
        elif req.layout == "top60_bot40_9_16":
            out_w, out_h = 1080, 1920
            h_top, h_bot = 1152, 768
            v_fc = (
                f"[0:v]scale={out_w}:{h_top}:force_original_aspect_ratio=increase,crop={out_w}:{h_top},setsar=1,fps=30[vt];"
                f"[1:v]scale={out_w}:{h_bot}:force_original_aspect_ratio=increase,crop={out_w}:{h_bot},setsar=1,fps=30[vb];"
                f"[vt][vb]vstack=inputs=2,drawbox=x=0:y={h_top - 3}:w={out_w}:h=6:color=gold@0.9:t=fill,format=yuv420p[vout]"
            )
        elif req.layout == "left_right_16_9":
            out_w, out_h = 1920, 1080
            w_half = 960
            v_fc = (
                f"[0:v]scale={w_half}:{out_h}:force_original_aspect_ratio=increase,crop={w_half}:{out_h},setsar=1,fps=30[vl];"
                f"[1:v]scale={w_half}:{out_h}:force_original_aspect_ratio=increase,crop={w_half}:{out_h},setsar=1,fps=30[vr];"
                f"[vl][vr]hstack=inputs=2,drawbox=x={w_half - 3}:y=0:w=6:h={out_h}:color=white@0.85:t=fill,format=yuv420p[vout]"
            )
        else:
            # Picture-in-Picture (PiP Reaction / Cam góc)
            is_vert = info1.get("height", 1080) > info1.get("width", 1920)
            out_w, out_h = (1080, 1920) if is_vert else (1920, 1080)
            pip_w = 340 if is_vert else 500
            pip_h = 454 if is_vert else 282
            pos_map = {
                "pip_bottom_right": f"W-w-36:H-h-48",
                "pip_bottom_left": f"36:H-h-48",
                "pip_top_right": f"W-w-36:48",
            }
            ov_xy = pos_map.get(req.layout, "W-w-36:H-h-48")
            v_fc = (
                f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},setsar=1,fps=30[vmain];"
                f"[1:v]scale={pip_w - 8}:{pip_h - 8}:force_original_aspect_ratio=increase,crop={pip_w - 8}:{pip_h - 8},"
                f"pad={pip_w}:{pip_h}:4:4:gold,setsar=1,fps=30[vpip];"
                f"[vmain][vpip]overlay={ov_xy}:shortest=1,format=yuv420p[vout]"
            )

        has_a1 = bool(info1.get("has_audio"))
        has_a2 = bool(info2.get("has_audio"))
        inputs = ["-t", f"{target_dur:.3f}", "-i", str(v1)]
        if req.duration_mode == "match_video1" and dur2 < target_dur:
            inputs.extend(["-stream_loop", "-1", "-t", f"{target_dur:.3f}", "-i", str(v2)])
        else:
            inputs.extend(["-t", f"{target_dur:.3f}", "-i", str(v2)])

        if req.audio_source == "mix_both" and has_a1 and has_a2:
            fc = (
                f"{v_fc};"
                f"[0:a]aresample=44100,volume=1.0[a1];"
                f"[1:a]aresample=44100,volume=0.85[a2];"
                f"[a1][a2]amix=inputs=2:duration=longest:dropout_transition=0,alimiter=limit=0.96,apad[aout]"
            )
            a_map = ["-map", "[aout]"]
        elif has_a1 or has_a2:
            source = 1 if has_a2 and (not has_a1 or req.audio_source == "video2_only") else 0
            fc = f"{v_fc};[{source}:a]aresample=44100,apad[aout]"
            a_map = ["-map", "[aout]"]
        else:
            inputs.extend(["-f", "lavfi", "-t", f"{target_dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"])
            fc = v_fc
            a_map = ["-map", "2:a:0"]

        cmd = [
            ffmpeg, "-y", "-threads", "0",
            *inputs,
            "-filter_complex", fc,
            "-map", "[vout]",
            *a_map,
            *v_enc,
            "-c:a", "aac", "-b:a", "192k",
            "-t", f"{target_dur:.3f}", "-movflags", "+faststart",
            str(out_mp4),
        ]
        run_cmd(cmd)
        saved = save_to_output_folder(out_mp4, "edited", req.title or "Video_GhepDoiManHinh")
        q_p = urllib.parse.quote(str(saved), safe="")
        return {
            "saved_path": str(saved),
            "name": saved.name,
            "duration": round(target_dur, 2),
            "stream_url": f"/api/storage/stream-abs?path={q_p}",
            "download_url": f"/api/storage/stream-abs?path={q_p}&download=true",
        }
    finally:
        shutil.rmtree(wdir, ignore_errors=True)


# ==============================================================================
# 2. VIRAL CLICK-MAGNET THUMBNAIL DESIGNER (16:9 YT / 9:16 TIKTOK / 4:5 FB)
# ==============================================================================
class CustomThumbnailRequest(BaseModel):
    media_path: str
    timestamp_sec: float = Field(default=1.5, ge=0.0)
    aspect_ratio: Literal["16:9", "9:16", "4:5", "1:1"] = "16:9"
    headline: str = "BÍ MẬT KHÔNG AI NGỜ TỚI!"
    sub_headline: str = ""
    badge_text: str = "🔥 HOT"
    theme: Literal["yt_gold_fire", "breaking_red", "cyber_neon", "cinema_clean"] = "yt_gold_fire"


THUMB_THEMES = {
    "yt_gold_fire": {
        "title_fill": (255, 224, 58),
        "sub_fill": (255, 255, 255),
        "badge_bg": (225, 29, 72),
        "border": (250, 204, 21),
    },
    "breaking_red": {
        "title_fill": (255, 255, 255),
        "sub_fill": (254, 240, 138),
        "badge_bg": (220, 38, 38),
        "border": (239, 68, 68),
    },
    "cyber_neon": {
        "title_fill": (56, 235, 255),
        "sub_fill": (251, 114, 153),
        "badge_bg": (147, 51, 234),
        "border": (56, 189, 248),
    },
    "cinema_clean": {
        "title_fill": (255, 255, 255),
        "sub_fill": (226, 232, 240),
        "badge_bg": (15, 23, 42),
        "border": (255, 255, 255),
    },
}


def generate_custom_thumbnail(req: CustomThumbnailRequest) -> dict[str, object]:
    src = Path(req.media_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError("Không tìm thấy tệp Video / Ảnh để tạo Thumbnail.")

    dims = {
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
        "4:5": (1080, 1350),
        "1:1": (1080, 1080),
    }
    tw, th = dims.get(req.aspect_ratio, (1920, 1080))
    wdir = _job_folder("thumb_")
    # Decode to RGB first. FFmpeg 8 can reject limited-range YUV in its MJPEG
    # encoder, and Pillow already encodes the finished thumbnail as JPEG.
    raw_frame = wdir / "frame.png"
    out_jpg = wdir / "thumbnail_viral.jpg"

    try:
        if src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            base_im = Image.open(src).convert("RGB")
        else:
            ffmpeg, _ = ensure_ffmpeg()
            info = get_media_info(src)
            dur = float(info.get("duration") or 5.0)
            seek = min(max(0.0, float(req.timestamp_sec)), max(0.0, dur - 0.1))
            # Sparse videos can end before the seek timestamp despite a longer audio track.
            for timestamp in (seek, 0) if seek else (0,):
                try:
                    run_cmd([
                        ffmpeg, "-nostdin", "-y", "-ss", f"{timestamp:.2f}", "-i", str(src),
                        "-frames:v", "1", "-pix_fmt", "rgb24", "-update", "1", str(raw_frame),
                    ])
                except RuntimeError:
                    if not timestamp:
                        raise
                    raw_frame.unlink(missing_ok=True)
                    continue
                if raw_frame.is_file() and raw_frame.stat().st_size:
                    break
            else:
                raise ValueError("Không đọc được khung hình từ video này.")
            base_im = Image.open(raw_frame).convert("RGB")

        # Smart center-crop / blurred pad to target aspect
        src_ar = base_im.width / max(1, base_im.height)
        tgt_ar = tw / th
        if abs(src_ar - tgt_ar) < 0.35:
            scale = max(tw / base_im.width, th / base_im.height)
            nw, nh = int(round(base_im.width * scale)), int(round(base_im.height * scale))
            resized = base_im.resize((nw, nh), Image.Resampling.LANCZOS)
            left = (nw - tw) // 2
            top = (nh - th) // 2
            canvas = resized.crop((left, top, left + tw, top + th))
        else:
            bg = base_im.resize((tw, th), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(28))
            bg = ImageEnhance.Brightness(bg).enhance(0.55)
            scale = min(tw / base_im.width, th / base_im.height)
            fw, fh = int(round(base_im.width * scale)), int(round(base_im.height * scale))
            fg = base_im.resize((fw, fh), Image.Resampling.LANCZOS)
            bg.paste(fg, ((tw - fw) // 2, (th - fh) // 2))
            canvas = bg

        canvas = ImageEnhance.Color(canvas).enhance(1.22)
        canvas = ImageEnhance.Contrast(canvas).enhance(1.12)
        canvas = ImageEnhance.Sharpness(canvas).enhance(1.25)

        rgba = canvas.convert("RGBA")
        grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad)
        grad_start = int(th * 0.44)
        for y in range(grad_start, th):
            p = (y - grad_start) / max(1, th - grad_start)
            alpha = int(225 * (p ** 1.35))
            gdraw.line([(0, y), (tw, y)], fill=(6, 10, 22, alpha))
        rgba = Image.alpha_composite(rgba, grad)

        draw = ImageDraw.Draw(rgba)
        style = THUMB_THEMES.get(req.theme, THUMB_THEMES["yt_gold_fire"])

        # Outer CTR frame border
        draw.rectangle([6, 6, tw - 7, th - 7], outline=(*style["border"], 235), width=10)

        # Top-left Badge Tag
        badge = (req.badge_text or "").strip()
        if badge:
            bfont = _load_unicode_font(44 if tw >= 1400 else 38)
            bb = draw.textbbox((0, 0), badge, font=bfont)
            bw, bh = bb[2] - bb[0] + 48, bb[3] - bb[1] + 26
            bx, by = 48, 44
            draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=18, fill=(*style["badge_bg"], 242), outline=(255, 255, 255, 220), width=3)
            draw.text((bx + 24, by + 10), badge, font=bfont, fill=(255, 255, 255, 255))

        # Big Headline at Bottom
        headline = (req.headline or "").strip().upper()
        if headline:
            max_chars = 22 if tw >= 1400 else 15
            lines = textwrap.wrap(headline, width=max_chars)[:3]
            h_size = 98 if (tw >= 1400 and len(lines) <= 2) else (82 if tw >= 1400 else 74)
            hfont = _load_unicode_font(h_size)
            sub_txt = (req.sub_headline or "").strip()
            sfont = _load_unicode_font(44 if tw >= 1400 else 38)

            line_heights = []
            for ln in lines:
                tb = draw.textbbox((0, 0), ln, font=hfont, stroke_width=8)
                line_heights.append(tb[3] - tb[1] + 12)

            sub_h = 62 if sub_txt else 0
            cur_y = th - sum(line_heights) - sub_h - 56
            for ln, lh in zip(lines, line_heights):
                tb = draw.textbbox((0, 0), ln, font=hfont, stroke_width=8)
                lw = tb[2] - tb[0]
                lx = max(40, (tw - lw) // 2)
                # Drop shadow + crisp thick black stroke
                draw.text((lx + 5, cur_y + 6), ln, font=hfont, fill=(0, 0, 0, 210), stroke_width=8, stroke_fill=(0, 0, 0, 210))
                draw.text((lx, cur_y), ln, font=hfont, fill=(*style["title_fill"], 255), stroke_width=8, stroke_fill=(8, 10, 18, 255))
                cur_y += lh

            if sub_txt:
                sb = draw.textbbox((0, 0), sub_txt, font=sfont, stroke_width=4)
                sx = max(40, (tw - (sb[2] - sb[0])) // 2)
                draw.text((sx, cur_y + 8), sub_txt, font=sfont, fill=(*style["sub_fill"], 255), stroke_width=4, stroke_fill=(0, 0, 0, 240))

        rgba.convert("RGB").save(out_jpg, format="JPEG", quality=94)
        stem = f"Thumbnail_{req.aspect_ratio.replace(':', 'x')}_{src.stem[:28]}"
        saved = save_to_output_folder(out_jpg, "edited", stem)
        q_p = urllib.parse.quote(str(saved), safe="")
        return {
            "saved_path": str(saved),
            "name": saved.name,
            "width": tw,
            "height": th,
            "stream_url": f"/api/storage/stream-abs?path={q_p}",
            "download_url": f"/api/storage/stream-abs?path={q_p}&download=true",
        }
    finally:
        shutil.rmtree(wdir, ignore_errors=True)


# ==============================================================================
# 3. QUICK 1-CLICK VIDEO UTILITIES: REVERSE, HIGH-COLOR GIF & ZALO/WEB COMPRESSOR
# ==============================================================================
class QuickVideoUtilityRequest(BaseModel):
    video_path: str
    utility: Literal["reverse", "gif", "compress_light"]
    start_time: Optional[str | float] = None
    end_time: Optional[str | float] = None


def run_quick_video_utility(req: QuickVideoUtilityRequest) -> dict[str, object]:
    src = Path(req.video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError("Không tìm thấy tệp video nguồn.")

    ffmpeg, _ = ensure_ffmpeg()
    has_vt = ffmpeg_has_encoder("h264_videotoolbox")
    info = get_media_info(src)
    full_dur = float(info.get("duration") or 0.0)

    st = parse_timecode_flexible(req.start_time) or 0.0
    et = parse_timecode_flexible(req.end_time)
    if et is None or et > full_dur:
        et = full_dur
    if et <= st:
        raise ValueError("Thời điểm bắt đầu phải nằm trong video và trước thời điểm kết thúc.")

    wdir = _job_folder("util_")

    try:
        if req.utility == "gif":
            # Clamp GIF duration to max 12s for smooth lightweight sharing
            gif_dur = min(12.0, et - st)
            out_gif = wdir / "clip.gif"
            run_cmd([
                ffmpeg, "-y", "-threads", "0",
                "-ss", f"{st:.2f}", "-t", f"{gif_dur:.2f}",
                "-i", str(src),
                "-vf", "fps=12,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer",
                str(out_gif),
            ])
            saved = save_to_output_folder(out_gif, "edited", f"AnhDong_GIF_{src.stem[:30]}")
        elif req.utility == "reverse":
            # Safe RAM-friendly cap (max 60s reverse segment; FFmpeg reverse buffers decoded frames)
            rev_dur = min(60.0, et - st)
            out_mp4 = wdir / "reversed.mp4"
            v_enc = (
                ["-c:v", "h264_videotoolbox", "-b:v", "6M", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
                if has_vt
                else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
            )
            if info.get("has_audio"):
                run_cmd([
                    ffmpeg, "-y", "-threads", "0",
                    "-ss", f"{st:.2f}", "-t", f"{rev_dur:.2f}",
                    "-i", str(src),
                    "-vf", "reverse,format=yuv420p",
                    "-af", "areverse",
                    *v_enc, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(out_mp4),
                ])
            else:
                run_cmd([
                    ffmpeg, "-y", "-threads", "0",
                    "-ss", f"{st:.2f}", "-t", f"{rev_dur:.2f}",
                    "-i", str(src),
                    "-vf", "reverse,format=yuv420p",
                    *v_enc, "-movflags", "+faststart",
                    str(out_mp4),
                ])
            saved = save_to_output_folder(out_mp4, "edited", f"TuaNguoc_{src.stem[:34]}")
        else:
            # Smart Lightweight Compressor for Zalo / Messenger / Discord / Web (shrinks 60-85% while crisp)
            out_mp4 = wdir / "compressed.mp4"
            trim_args: list[str] = []
            if st > 0.05 or et < full_dur - 0.05:
                trim_args = ["-ss", f"{st:.2f}", "-to", f"{et:.2f}"]
            run_cmd([
                ffmpeg, "-y", "-threads", "0",
                *trim_args,
                "-i", str(src),
                "-vf", "scale='min(1280,iw)':-2:flags=lanczos,format=yuv420p",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-tag:v", "avc1",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                str(out_mp4),
            ])
            saved = save_to_output_folder(out_mp4, "edited", f"NenNhe_ZaloWeb_{src.stem[:32]}")

        orig_mb = round(src.stat().st_size / (1024 * 1024), 2)
        new_mb = round(saved.stat().st_size / (1024 * 1024), 2)
        q_p = urllib.parse.quote(str(saved), safe="")
        return {
            "saved_path": str(saved),
            "name": saved.name,
            "orig_mb": orig_mb,
            "new_mb": new_mb,
            "stream_url": f"/api/storage/stream-abs?path={q_p}",
            "download_url": f"/api/storage/stream-abs?path={q_p}&download=true",
        }
    finally:
        shutil.rmtree(wdir, ignore_errors=True)
