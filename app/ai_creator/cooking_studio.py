from __future__ import annotations

import asyncio
import math
from pathlib import Path
import subprocess
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw
import soundfile as sf

from ..frame_designer import load_system_font
from .config import BASE_DIR, COOKING_VLOG_PRESETS, ensure_ffmpeg
from .dance_studio import _prepare_static_room_fg_layers, download_music_from_url, prepare_uploaded_music
from .hypercut_engine import cadence_target_seconds, get_hypercut_assets_dir, render_lifelike_60fps_human_shot
from .motion_engine import NO_MOTION_WARNING, animate_real_human_clip, motion_capabilities
from .prompt_director import _translate_to_en
from .schemas import CookingVlogRequest
from .story_stitcher import _probe_duration, _synth_narration_wav
from .thumbnail_gen import generate_viral_thumbnail
from .video_engines import (
    _fit_cover,
    fetch_photorealistic_image,
    ffmpeg_has_videotoolbox,
    render_cinematic_motion_clip,
    target_dimensions,
)

SAMPLE_RATE = 44100


def get_cooking_assets_dir() -> Path:
    d = BASE_DIR / "static" / "realistic_cooking"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cooking_3d_cache_dir() -> Path:
    d = BASE_DIR / "workspace" / "cooking_3d_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _resolve_safe_local_image(raw_path: str) -> Optional[Path]:
    raw = (raw_path or "").strip()
    if not raw:
        return None
    try:
        cand = Path(raw).expanduser().resolve()
        allowed_roots = (
            BASE_DIR.resolve(),
            (BASE_DIR / "Output_Files").resolve(),
            (BASE_DIR / "workspace").resolve(),
            (BASE_DIR / "static").resolve(),
        )
        if not any(cand == root or root in cand.parents for root in allowed_roots):
            return None
        if cand.is_file() and cand.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and cand.stat().st_size:
            return cand
    except Exception:
        return None
    return None


def _synthesize_step_kitchen_asmr(step_meta: dict, duration_sec: float, seed: int = 2029) -> np.ndarray:
    """
    Synthesizes realistic action-matched stereo kitchen Foley (pan sizzle, soup ladle pour,
    wooden chopping / lid snaps, thermos/bag zipper rustle) so cooking vlogs sound genuinely alive.
    """
    n_samples = max(1024, int(round(duration_sec * SAMPLE_RATE)))
    rng = np.random.default_rng(abs(int(seed)) % 2_147_483_647)
    t = np.arange(n_samples, dtype=np.float32) / SAMPLE_RATE
    left = np.zeros(n_samples, dtype=np.float32)
    right = np.zeros(n_samples, dtype=np.float32)

    blob = " ".join(
        str(step_meta.get(k, "")).lower() for k in ("key", "title_vi", "narration_vi", "image_action")
    )

    is_sizzle = any(k in blob for k in ("meat", "sear", "stirfry", "braise", "fire", "season", "áp chảo", "xào", "kho", "lửa"))
    is_liquid = any(k in blob for k in ("soup", "garden", "canh", "rửa", "múc"))
    is_chop_snap = any(k in blob for k in ("prep", "slice", "lids", "thermos", "seal", "thớt", "cắt", "thái", "đậy nắp", "cặp lồng"))
    is_zip_bag = any(k in blob for k in ("bag", "túi", "kéo khoá", "zip"))

    if is_sizzle:
        # Crisp high-frequency oil micro-crackle + random tiny sizzle pops
        white_l = rng.normal(0.0, 1.0, n_samples + 2).astype(np.float32)
        white_r = rng.normal(0.0, 1.0, n_samples + 2).astype(np.float32)
        hp_l = np.diff(white_l, n=2)
        hp_r = np.diff(white_r, n=2)
        mod = 0.68 + 0.32 * np.sin(2.0 * np.pi * 1.35 * t)
        left += 0.14 * hp_l * mod
        right += 0.14 * hp_r * mod
        n_pops = max(10, int(duration_sec * 16))
        for _ in range(n_pops):
            p0 = int(rng.integers(0, max(1, n_samples - 900)))
            plen = min(750, n_samples - p0)
            pt = np.arange(plen, dtype=np.float32) / SAMPLE_RATE
            freq = float(rng.uniform(2400.0, 5600.0))
            pop = float(rng.uniform(0.10, 0.26)) * np.sin(2.0 * np.pi * freq * pt) * np.exp(-pt * 130.0)
            pan = float(rng.uniform(0.3, 0.7))
            left[p0 : p0 + plen] += pop * (1.0 - pan) * 1.4
            right[p0 : p0 + plen] += pop * pan * 1.4

    elif is_liquid:
        # Gentle broth ladle / garden water splash droplets
        n_drops = max(6, int(duration_sec * 3.8))
        for di in range(n_drops):
            center_s = 0.25 + (di + float(rng.uniform(-0.18, 0.18))) * ((duration_sec - 0.5) / max(1, n_drops))
            p0 = max(0, min(n_samples - 2400, int(round(center_s * SAMPLE_RATE))))
            plen = min(int(0.16 * SAMPLE_RATE), n_samples - p0)
            if plen <= 32:
                continue
            pt = np.arange(plen, dtype=np.float32) / SAMPLE_RATE
            f0 = float(rng.uniform(380.0, 760.0))
            sweep = f0 * (1.0 + 1.15 * (pt / max(0.02, pt[-1])))
            drop = 0.24 * np.sin(2.0 * np.pi * sweep * pt) * np.exp(-pt * 24.0)
            left[p0 : p0 + plen] += drop * 0.92
            right[p0 : p0 + plen] += drop * 1.05
        # Soft water stream bed
        flow = np.convolve(rng.normal(0.0, 0.05, n_samples).astype(np.float32), np.ones(18, dtype=np.float32) / 18.0, mode="same")
        left += flow * 0.85
        right += flow * 0.95

    elif is_chop_snap:
        # Crisp wooden board chops or container lid snap clicks
        interval = 0.52 if ("prep" in blob or "slice" in blob or "thớt" in blob or "thái" in blob) else 0.78
        cur = 0.28
        while cur < duration_sec - 0.22:
            p0 = int(round(cur * SAMPLE_RATE))
            plen = min(int(0.09 * SAMPLE_RATE), n_samples - p0)
            if plen > 24:
                pt = np.arange(plen, dtype=np.float32) / SAMPLE_RATE
                thud = 0.28 * np.sin(2.0 * np.pi * 290.0 * pt) * np.exp(-pt * 75.0)
                click = 0.22 * np.sin(2.0 * np.pi * 1680.0 * pt) * np.exp(-pt * 170.0)
                burst = 0.12 * rng.normal(0.0, 1.0, plen).astype(np.float32) * np.exp(-pt * 210.0)
                hit = thud + click + burst
                left[p0 : p0 + plen] += hit * 0.96
                right[p0 : p0 + plen] += hit * 0.88
            cur += interval + float(rng.uniform(-0.08, 0.11))

    else:
        # Gentle scoop / plating ceramic taps + optional lunch-bag zipper glide
        for tap_t in np.arange(0.35, max(0.5, duration_sec - 0.3), 0.95):
            p0 = int(round(float(tap_t) * SAMPLE_RATE))
            plen = min(int(0.08 * SAMPLE_RATE), n_samples - p0)
            if plen > 20:
                pt = np.arange(plen, dtype=np.float32) / SAMPLE_RATE
                clink = 0.17 * (
                    np.sin(2.0 * np.pi * 920.0 * pt) * np.exp(-pt * 85.0)
                    + 0.45 * np.sin(2.0 * np.pi * 2180.0 * pt) * np.exp(-pt * 140.0)
                )
                left[p0 : p0 + plen] += clink * 0.9
                right[p0 : p0 + plen] += clink * 1.0
        if is_zip_bag and duration_sec > 1.6:
            z0 = int(round(min(duration_sec * 0.45, duration_sec - 1.0) * SAMPLE_RATE))
            zlen = min(int(0.68 * SAMPLE_RATE), n_samples - z0)
            if zlen > 200:
                zt = np.arange(zlen, dtype=np.float32) / SAMPLE_RATE
                teeth = 0.5 + 0.5 * np.sin(2.0 * np.pi * (82.0 + 38.0 * zt) * zt)
                zsig = 0.18 * np.diff(rng.normal(0.0, 1.0, zlen + 1).astype(np.float32)) * teeth * np.hanning(zlen)
                left[z0 : z0 + zlen] += zsig
                right[z0 : z0 + zlen] += zsig * 0.92

    # Smooth edge fades to guarantee zero click at jump-cuts
    fade_n = min(int(0.14 * SAMPLE_RATE), n_samples // 5)
    if fade_n > 8:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        left[:fade_n] *= ramp
        right[:fade_n] *= ramp
        left[-fade_n:] *= ramp[::-1]
        right[-fade_n:] *= ramp[::-1]

    stereo = np.column_stack([left, right])
    pk = float(np.max(np.abs(stereo))) if stereo.size else 1.0
    if pk > 0.55:
        stereo *= 0.55 / pk
    return stereo


def render_static_kitchen_human_motion_clip(
    image_path: Path,
    out_mp4: Path,
    duration: float,
    width: int,
    height: int,
    fps: int = 30,
    wave_ending: bool = False,
    pose_sequence: Optional[list[Path]] = None,
    motion_style: str = "",
) -> Path:
    """
    Keeps the indoor kitchen cabinets, stove, and counter 100% locked-still (true tripod camera!)
    while articulating all 17 MoveNet joints (arms, wrists/spatula/paddle, shoulders, head, waist & legs)
    and morphing smoothly across sequential kitchen poses when available!
    """
    from .limb_kinematics import get_cached_human_rig, render_multipose_optical_flow_clip

    style_eff = motion_style or ("cook_wave_rec" if wave_ending else "cook_stir_scoop")
    seq_paths = [p for p in (pose_sequence or [image_path]) if p and p.exists()]
    rig_check = get_cached_human_rig(seq_paths[0], width, height) if seq_paths else None
    if rig_check is None:
        return render_cinematic_motion_clip(image_path, out_mp4, duration, "zoom_in", width, height, fps)

    return render_multipose_optical_flow_clip(
        pose_paths=seq_paths,
        out_mp4=out_mp4,
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        bpm=118.0,
        style=style_eff,
        has_steam=not wave_ending,
        rec_overlay_rgba=None,
    )


def build_cooking_caption_pack(req: CookingVlogRequest) -> dict:
    dish = (req.dish_name or "").strip() or "mâm cơm nhà nóng hổi"
    return {
        "captions": [
            f"chuyên mục dậy sớm nấu ăn cho chồng mỗi ngày ({dish}). tui không siêng thời thế bắt tui siêng 🤣",
            f"Sáng nào cũng lục đục chuẩn bị {dish} gọn gàng thế này đây cả nhà ơi 🍱 Ai chấm điểm cho hộp cơm hôm nay nào?",
            f"Vào bếp làm nhanh {dish} nóng hổi thơm lừng ✨ Lưu ngay công thức nấu cơm nhà cực đưa cơm nha!",
        ],
        "hashtags": "#nauan #comnha #comhop #bento #daysomnauan #vlognauan #angihomnay #reels #xuhuong",
        "cart_audio_tip": (
            "Mẹo đăng Facebook Reels / TikTok ăn đề xuất cao: Giữ khung hình sạch không chèn chữ kín màn hình, "
            "đặt câu dẫn hài hước đời thường ở phần Caption (như mẫu trên) để kéo bình luận tự nhiên!"
        ),
    }


def _make_camcorder_rec_overlay_png(width: int, height: int, out_png: Path) -> Path:
    """Draws the crisp camcorder viewfinder ● REC overlay from Kim Anh's viral cooking vlog ending."""
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)

    margin = int(width * 0.055)
    b_len = int(width * 0.085)
    bw = max(4, int(width * 0.0055))
    white = (255, 255, 255, 232)

    # 4 corner L-brackets
    corners = [
        ((margin, margin), (margin + b_len, margin), (margin, margin + b_len)),
        ((width - margin, margin), (width - margin - b_len, margin), (width - margin, margin + b_len)),
        ((margin, height - margin), (margin + b_len, height - margin), (margin, height - margin - b_len)),
        (
            (width - margin, height - margin),
            (width - margin - b_len, height - margin),
            (width - margin, height - margin - b_len),
        ),
    ]
    for p0, p1, p2 in corners:
        dr.line([p0, p1], fill=white, width=bw)
        dr.line([p0, p2], fill=white, width=bw)

    # Top-left red dot + REC text
    dot_r = max(11, int(width * 0.015))
    dot_cx = margin + int(width * 0.055)
    dot_cy = margin + int(height * 0.042)
    dr.ellipse((dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r), fill=(239, 68, 68, 250))

    fnt = load_system_font(max(32, int(width * 0.042)))
    dr.text((dot_cx + dot_r + 14, dot_cy - dot_r - 7), "REC", font=fnt, fill=white)

    # Top-right battery icon
    bat_w = int(width * 0.082)
    bat_h = int(width * 0.042)
    bx1 = width - margin - int(width * 0.045)
    bx0 = bx1 - bat_w
    by0 = dot_cy - bat_h // 2
    by1 = by0 + bat_h
    dr.rectangle((bx0, by0, bx1, by1), outline=white, width=max(3, bw - 1))
    dr.rectangle((bx1, by0 + bat_h // 4, bx1 + max(6, bw + 2), by1 - bat_h // 4), fill=white)
    pad = max(5, bw)
    bar_w = max(6, (bat_w - pad * 4) // 3)
    for k in range(3):
        x_a = bx0 + pad + k * (bar_w + pad // 2)
        dr.rectangle((x_a, by0 + pad, x_a + bar_w, by1 - pad), fill=white)

    # Subtle center focus crosshair
    cx, cy = width // 2, height // 2
    cr = int(width * 0.032)
    dr.line([(cx - cr, cy), (cx - cr // 3, cy)], fill=(255, 255, 255, 165), width=max(2, bw // 2))
    dr.line([(cx + cr // 3, cy), (cx + cr, cy)], fill=(255, 255, 255, 165), width=max(2, bw // 2))
    dr.line([(cx, cy - cr), (cx, cy - cr // 3)], fill=(255, 255, 255, 165), width=max(2, bw // 2))
    dr.line([(cx, cy + cr // 3), (cx, cy + cr)], fill=(255, 255, 255, 165), width=max(2, bw // 2))

    ov.save(out_png)
    return out_png


def _synthesize_cozy_morning_vlog_bgm(out_wav: Path, duration_sec: float) -> Path:
    """Synthesizes a warm, cozy acoustic morning-kitchen lo-fi progression (100% copyright-free)."""
    total_samples = max(SAMPLE_RATE, int(round(duration_sec * SAMPLE_RATE)))
    t = np.arange(total_samples, dtype=np.float32) / SAMPLE_RATE
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    # Warm Cmaj7 -> Am7 -> Fmaj7 -> G6 chord progression (every 2.0 seconds)
    chords = [
        (261.63, 329.63, 392.00, 493.88),
        (220.00, 261.63, 329.63, 392.00),
        (174.61, 220.00, 261.63, 329.63),
        (196.00, 246.94, 293.66, 329.63),
    ]
    bar_sec = 2.0
    n_bars = int(math.ceil(duration_sec / bar_sec))
    for b in range(n_bars):
        s0 = int(round(b * bar_sec * SAMPLE_RATE))
        s1 = min(total_samples, int(round((b + 1) * bar_sec * SAMPLE_RATE)))
        if s0 >= total_samples or s1 <= s0:
            break
        lt = np.arange(s1 - s0, dtype=np.float32) / SAMPLE_RATE
        chord = chords[b % len(chords)]
        # Soft electric piano warm pad + gentle arpeggio plucks
        pad_env = np.minimum(1.0, lt / 0.14) * np.exp(-lt * 0.65)
        sig_l = np.zeros_like(lt)
        sig_r = np.zeros_like(lt)
        for ni, freq in enumerate(chord):
            sig_l += 0.11 * np.sin(2 * np.pi * freq * lt) * pad_env
            sig_r += 0.11 * np.sin(2 * np.pi * (freq * 1.0025) * lt) * pad_env
            # Gentle quarter-note bell pluck
            p_start = int(round(ni * 0.45 * SAMPLE_RATE))
            if p_start < lt.size:
                pt = lt[p_start:] - lt[p_start]
                pluck = 0.095 * (np.sin(2 * np.pi * (freq * 2.0) * pt) + 0.3 * np.sin(4 * np.pi * (freq * 2.0) * pt)) * np.exp(-pt * 5.2)
                if ni % 2 == 0:
                    sig_l[p_start:] += pluck
                    sig_r[p_start:] += pluck * 0.72
                else:
                    sig_l[p_start:] += pluck * 0.72
                    sig_r[p_start:] += pluck
        left[s0:s1] += sig_l
        right[s0:s1] += sig_r

    # Subtle cozy bass pulse
    bass_env = 0.5 + 0.5 * np.sin(2 * np.pi * 0.5 * t)
    bass = 0.08 * np.sin(2 * np.pi * 130.81 * t) * bass_env
    left += bass
    right += bass

    # Fade in/out
    fade_n = min(int(0.8 * SAMPLE_RATE), total_samples // 6)
    if fade_n > 10:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        left[:fade_n] *= ramp
        right[:fade_n] *= ramp
        left[-fade_n:] *= ramp[::-1]
        right[-fade_n:] *= ramp[::-1]

    stereo = np.column_stack([left, right])
    peak = float(np.max(np.abs(stereo))) if stereo.size else 1.0
    if peak > 0.88:
        stereo *= 0.88 / peak
    sf.write(str(out_wav), stereo, SAMPLE_RATE, subtype="PCM_16")
    return out_wav


def _format_srt_ts(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms_part = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms_part:03d}"


def _shot_durations(duration: float, count: int, fps: int) -> list[float]:
    # Round cumulative boundaries so repeated short cuts don't drift from the narration.
    total_frames = max(count, round(duration * fps))
    edges = [round(i * total_frames / count) for i in range(count + 1)]
    return [(right - left) / fps for left, right in zip(edges, edges[1:])]


def _fit_clip_to_duration_30fps(
    in_mp4: Path,
    out_mp4: Path,
    target_dur: float,
    width: int,
    height: int,
    rec_overlay_png: Optional[Path] = None,
    fps: int = 30,
    start_sec: Optional[float] = None,
) -> Path:
    """Scales any AI/fallback video clip cleanly to exact 1080x1920 target FPS (30 or 60fps) and target_dur."""
    ffmpeg, _ = ensure_ffmpeg()
    fps_int = 60 if int(fps) >= 50 else 30
    src_dur = max(0.4, _probe_duration(in_mp4))
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = (
        ["-c:v", "h264_videotoolbox", "-realtime", "false", "-allow_sw", "1", "-q:v", "72", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    fps_interp = f"minterpolate=fps={fps_int}:mi_mode=blend" if fps_int == 60 else "fps=30"
    scale_f = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,{fps_interp}"

    # If clip is slightly shorter than target_dur, gently slow-stretch up to 1.25x or loop smoothly forward-reverse
    if start_sec is not None:
        # Rapid cuts must advance through the source instead of replaying its first second.
        in_args = [
            "-stream_loop", "-1", "-ss", f"{start_sec % src_dur:.5f}",
            "-t", f"{target_dur + 0.15:.5f}", "-i", str(in_mp4),
        ]
        v_core = f"[0:v]{scale_f},setpts=PTS-STARTPTS"
    elif src_dur < target_dur - 0.15:
        ratio = target_dur / src_dur
        if ratio <= 1.28:
            v_core = f"[0:v]{scale_f},setpts={ratio:.4f}*PTS,trim=duration={target_dur:.3f},setpts=PTS-STARTPTS"
            in_args = ["-i", str(in_mp4)]
        else:
            # Make seamless forward + reverse clip so it never freezes or jump-cuts mid-shot
            unit = out_mp4.with_name(out_mp4.stem + "_unit.mp4")
            subprocess.run(
                [
                    ffmpeg, "-y", "-i", str(in_mp4),
                    "-filter_complex",
                    f"[0:v]{scale_f},split=2[f][r];[r]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rev];[f][rev]concat=n=2:v=1:a=0[u]",
                    "-map", "[u]", *enc_args, str(unit),
                ],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            in_args = ["-stream_loop", "-1", "-t", f"{target_dur:.3f}", "-i", str(unit)]
            v_core = f"[0:v]fps={fps_int},trim=duration={target_dur:.3f},setpts=PTS-STARTPTS"
    else:
        in_args = ["-i", str(in_mp4)]
        v_core = f"[0:v]{scale_f},trim=duration={target_dur:.3f},setpts=PTS-STARTPTS"

    v_core += f",tpad=stop_mode=clone:stop_duration=0.25,trim=duration={target_dur:.5f}"
    if rec_overlay_png and rec_overlay_png.exists():
        cmd = [
            ffmpeg, "-y", *in_args, "-i", str(rec_overlay_png),
            "-filter_complex", f"{v_core}[vb];[vb][1:v]overlay=0:0,fps={fps_int},format=yuv420p[vout]",
            "-map", "[vout]", "-an", "-r", str(fps_int), *enc_args, str(out_mp4),
        ]
    else:
        cmd = [
            ffmpeg, "-y", *in_args,
            "-filter_complex", f"{v_core},fps={fps_int},format=yuv420p[vout]",
            "-map", "[vout]", "-an", "-r", str(fps_int), *enc_args, str(out_mp4),
        ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    unit_p = out_mp4.with_name(out_mp4.stem + "_unit.mp4")
    if unit_p.exists():
        unit_p.unlink(missing_ok=True)
    return out_mp4


async def create_long_cooking_vlog_video(
    req: CookingVlogRequest,
    proj_dir: Path,
    uploaded_cook_photo: Optional[Path] = None,
    uploaded_music: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    uploaded_step_photos: Optional[list[Path]] = None,
) -> dict:
    """
    Creates a full 30-90s multi-scene real-human vertical Vietnamese cooking vlog (modeled 1:1 on Kim Anh's
    viral early-morning lunchbox packing Facebook Reel + 3 extra kitchen formats) powered by the unified
    Real-Motion Engine (Kling Fal / Google Veo 3.1 / Wan 2.2 14B ZeroGPU).
    """
    ffmpeg, _ = ensure_ffmpeg()
    proj_dir = proj_dir.resolve()
    width, height = target_dimensions(req.aspect_ratio)
    preset = next((p for p in COOKING_VLOG_PRESETS if p["id"] == req.preset_id), COOKING_VLOG_PRESETS[0])

    # Build steps list (preset steps, user's custom line-by-line Vietnamese steps, or uploaded multi-photo sequence)
    valid_step_photos = [p for p in (uploaded_step_photos or []) if p and p.is_file() and p.stat().st_size][:10]
    bridged_koc_photo = _resolve_safe_local_image(req.precomputed_cook_path)
    primary_cook_photo = uploaded_cook_photo if (uploaded_cook_photo and uploaded_cook_photo.is_file()) else bridged_koc_photo
    if req.precomputed_cook_path.strip() and not primary_cook_photo and not valid_step_photos:
        raise ValueError("Không tìm thấy ảnh mẫu đã khóa. Hãy bỏ khóa hoặc chọn lại ảnh.")

    veo = req.veo_options() if req.motion_engine == "veo3" else {}
    steps_raw = list(preset["steps"])
    custom_step_lines = [ln.strip() for ln in (req.custom_steps_vi or "").splitlines() if ln.strip()]
    if len(custom_step_lines) >= 2:
        steps_raw = []
        for idx, line_vi in enumerate(custom_step_lines[:10]):
            en_act = await asyncio.to_thread(_translate_to_en, line_vi)
            is_over = any(k in line_vi.lower() for k in ("cận cảnh", "toàn bộ", "mâm cơm", "4 hộp"))
            steps_raw.append(
                {
                    "key": f"custom_{idx + 1:02d}",
                    "title_vi": line_vi[:60],
                    "narration_vi": line_vi,
                    "image_action": (
                        f"OVERHEAD_ONLY: Unedited handheld 45-degree top-down iPhone 15 close-up (NO person visible) of {en_act}"
                        if is_over
                        else f"standing at the kitchen counter in a natural 3/4 side-back tripod view, {en_act}"
                    ),
                    "motion_prompt": f"The real Vietnamese cook naturally performs: {en_act}, brisk realistic everyday kitchen hand movements, steam and natural lighting, 100% static tripod smartphone camera.",
                    "dur": max(3.5, round(req.duration_seconds / len(custom_step_lines), 1)),
                }
            )
    elif len(valid_step_photos) >= 2:
        # Match scene count cleanly to the user's real uploaded step photos (preserving preset narration style where available)
        if len(valid_step_photos) <= len(steps_raw):
            steps_raw = steps_raw[: len(valid_step_photos)]
        else:
            extra_n = len(valid_step_photos) - len(steps_raw)
            for ex_i in range(extra_n):
                steps_raw.append(
                    {
                        "key": f"user_photo_{len(steps_raw) + 1:02d}",
                        "title_vi": f"Cảnh món ăn thực tế #{len(steps_raw) + 1}",
                        "narration_vi": "Hoàn thiện từng món gọn gàng, nóng hổi thơm lừng cả căn bếp nhỏ.",
                        "image_action": "standing at the kitchen counter finishing plating the dish",
                        "motion_prompt": "Natural everyday Vietnamese kitchen cooking movement, warm rising steam, static tripod smartphone camera.",
                        "dur": 4.5,
                    }
                )

    if veo and req.veo_clip_limit is not None and len(steps_raw) > req.veo_clip_limit:
        raise ValueError("Số cảnh vượt mức đã xác nhận. Kiểm tra lại các ảnh và bước nấu ăn trước khi chạy Veo.")

    # Optional custom narration lines override
    custom_vo_lines = [ln.strip() for ln in (req.voiceover_script_vi or "").splitlines() if ln.strip()]

    # Scale durations proportionally to match requested total duration
    raw_sum = sum(float(s.get("dur", 4.5)) for s in steps_raw) or 39.0
    hc_assets = get_hypercut_assets_dir()
    taste_src = hc_assets / "tt_cook_taste_hook.jpg"
    teaser_dur = 1.65 if req.tiktok_vlog_style == "reverse_hook_tasting" and taste_src.is_file() else 0.0
    scale_factor = (float(req.duration_seconds) - teaser_dur) / raw_sum

    cook_dna = preset["cook_dna"]
    if req.custom_cook_prompt.strip():
        cook_dna = await asyncio.to_thread(_translate_to_en, req.custom_cook_prompt.strip())
    kitchen_dna = preset["kitchen_dna"]
    builtin_dishes = {p["default_dish"].strip() for p in COOKING_VLOG_PRESETS} | {
        "Cơm trắng, canh bí đỏ, gà áp chảo tiêu đen, rau củ luộc đóng hộp 4 ngăn"
    }
    dish_en = ""
    if req.dish_name.strip() and req.dish_name.strip() not in builtin_dishes:
        dish_en = await asyncio.to_thread(_translate_to_en, req.dish_name.strip())

    has_custom_visual = bool(
        req.custom_cook_prompt.strip()
        or custom_step_lines
        or dish_en
        or (primary_cook_photo and primary_cook_photo.exists())
        or valid_step_photos
        or int(req.seed) != 2029
    )
    assets_dir = get_cooking_assets_dir() / preset["id"]
    cache_3d_dir = get_cooking_3d_cache_dir() / preset["id"]
    cache_3d_dir.mkdir(parents=True, exist_ok=True)

    # 1. Optional Voiceover synthesis per scene first so clips match voice timing cleanly
    n_steps = len(steps_raw)
    step_durs: list[float] = []
    vo_wavs: list[Optional[Path]] = []
    vo_texts: list[str] = []

    if req.audio_mode == "voiceover_bgm":
        if progress_cb:
            progress_cb(6, f"🎙️ Đang thu song song giọng thuyết minh tiếng Việt cho {n_steps} cảnh nấu ăn...")
        vo_sem = asyncio.Semaphore(6)

        async def _synth_cook_vo(idx_v: int, st_v: dict) -> tuple[str, Optional[Path], float]:
            txt_v = custom_vo_lines[idx_v] if idx_v < len(custom_vo_lines) else st_v.get("narration_vi", "")
            w_p = proj_dir / f"vo_{idx_v + 1:02d}.wav"
            async with vo_sem:
                dur_v = await _synth_narration_wav(txt_v, req.voice_id, w_p) if txt_v else 0.0
            base_d = float(st_v.get("dur", 4.5)) * scale_factor
            eff_d = max(base_d, dur_v + 0.45) if dur_v > 0.2 else base_d
            return txt_v, (w_p if dur_v > 0.2 else None), round(eff_d, 2)

        vo_results = await asyncio.gather(*(_synth_cook_vo(idx_v, st_v) for idx_v, st_v in enumerate(steps_raw)))
        for txt_v, wp_v, ed_v in vo_results:
            vo_texts.append(txt_v)
            vo_wavs.append(wp_v)
            step_durs.append(ed_v)
    else:
        for st in steps_raw:
            vo_texts.append("")
            vo_wavs.append(None)
            step_durs.append(round(float(st.get("dur", 4.5)) * scale_factor, 2))

    # 2. Prepare keyframe + REAL 3D motion clip for EVERY scene!
    preview_files: list[str] = []
    norm_clips: list[Path] = []
    real_motion_count = 0
    engines_used: list[str] = []
    cam_motions = ["zoom_in", "pan_right", "zoom_out", "pan_left", "drift_up"]

    rec_png: Optional[Path] = None
    rec_rgba_arr: Optional[np.ndarray] = None
    if req.ending_rec_overlay:
        rec_png = _make_camcorder_rec_overlay_png(width, height, proj_dir / "rec_overlay.png")
        rec_rgba_arr = np.asarray(Image.open(rec_png).convert("RGBA"), dtype=np.uint8)

    fps_int = 60 if int(req.target_fps) >= 50 else 30
    is_rapid_cut = req.cut_cadence != "classic_4_2s"
    shot_target_sec = cadence_target_seconds(req.cut_cadence)
    total_visual_cuts = 0

    from .tiktok_viral_formats import make_cooking_tiktok_step_overlay_rgba

    # Optional 1.65s Reverse-Hook First-Bite Tasting Teaser at 0:00 (@chou.iu 937K-like TikTok hook!)
    if teaser_dur:
        teaser_ov = make_cooking_tiktok_step_overlay_rgba(
            width, height, req.tiktok_vlog_style, 0, n_steps,
            step_title_vi="Thử miếng đầu tiên nóng hổi!", dish_name_vi=req.dish_name,
            is_overhead=False, is_teaser_hook=True,
        )
        teaser_mp4 = proj_dir / "cook_norm_00_teaser.mp4"
        await asyncio.to_thread(
            render_lifelike_60fps_human_shot,
            taste_src, teaser_mp4, teaser_dur, width, height, fps_int,
            "wide_24mm", True, False, teaser_ov, req.seed + 99, "cook_stir_scoop", 120.0,
        )
        norm_clips.append(teaser_mp4)
        total_visual_cuts += 1

    has_any_gpu_key = bool(veo) or any(motion_capabilities(req.hf_token, req.muse_api_key).values())
    consecutive_anon_failures = 0

    for i, st in enumerate(steps_raw):
        step_dur = step_durs[i]
        pct_base = 12 + int((i / max(1, n_steps)) * 72)
        if progress_cb:
            progress_cb(pct_base, f"🍳 Cảnh {i + 1}/{n_steps}: {st['title_vi']} — Đang dựng người thật & chuyển động nấu ăn...")

        kf_path = proj_dir / f"cook_kf_{i + 1:02d}.jpg"
        cached_step = assets_dir / f"{st['key']}.jpg"
        cached_3d_mp4 = cache_3d_dir / f"{st['key']}_3d.mp4"
        is_overhead = st["image_action"].startswith("OVERHEAD_ONLY:")
        is_hands = st["image_action"].startswith("HANDS_CLOSEUP:")

        if i < len(valid_step_photos):
            _fit_cover(Image.open(valid_step_photos[i]), width, height).save(kf_path, format="JPEG", quality=94)
        elif not has_custom_visual and cached_step.exists() and cached_step.stat().st_size > 15_000:
            _fit_cover(Image.open(cached_step), width, height).save(kf_path, format="JPEG", quality=94)
        elif primary_cook_photo and i == 0 and not is_overhead:
            _fit_cover(Image.open(primary_cook_photo), width, height).save(kf_path, format="JPEG", quality=94)
        else:
            if is_overhead:
                img_prompt = st["image_action"].replace("OVERHEAD_ONLY:", "").strip()
                if dish_en:
                    img_prompt = f"{img_prompt}, featuring {dish_en}"
            elif is_hands:
                img_prompt = st["image_action"].replace("HANDS_CLOSEUP:", "").strip()
            else:
                dish_clause = f", preparing {dish_en}" if dish_en else ""
                img_prompt = (
                    f"Unedited candid vertical 9:16 iPhone 15 video frame of {cook_dna}, "
                    f"{st['image_action']}{dish_clause}, inside {kitchen_dna}"
                )
            await asyncio.to_thread(
                fetch_photorealistic_image,
                img_prompt,
                kf_path,
                width,
                height,
                req.seed + i * 7,
                req.hf_token,
                "",
                False,
                allow_credentials=not veo,
            )
            # If this step had a verified preset/bridged image and fetch fell back, prefer the real human kitchen/model photo!
            if kf_path.stat().st_size < 12_000:
                if primary_cook_photo and not is_overhead:
                    _fit_cover(Image.open(primary_cook_photo), width, height).save(kf_path, format="JPEG", quality=94)
                elif cached_step.exists() and cached_step.stat().st_size > 15_000:
                    _fit_cover(Image.open(cached_step), width, height).save(kf_path, format="JPEG", quality=94)

        preview_files.append(kf_path.name)

        # Animate scene via unified Real-Motion Engine (with cached 3D reuse on unaltered preset scenes + smart overhead conservation)
        raw_clip = proj_dir / f"cook_raw_{i + 1:02d}.mp4"
        motion_p = st["motion_prompt"]
        if dish_en:
            motion_p = f"{motion_p} Dish being cooked: {dish_en}."

        got_real_3d = False
        if not veo and not has_custom_visual and cached_3d_mp4.exists() and cached_3d_mp4.stat().st_size > 25_000:
            raw_clip.write_bytes(cached_3d_mp4.read_bytes())
            real_motion_count += 1
            got_real_3d = True
            if "Wan 2.2 14B 3D" not in engines_used:
                engines_used.append("Wan 2.2 14B 3D")
        elif not ((is_overhead or req.speed_mode == "turbo") and not has_any_gpu_key and not req.require_real_motion):
            try:
                if not has_any_gpu_key and consecutive_anon_failures >= 1:
                    raise RuntimeError("ANON_ZEROGPU_COOLDOWN")
                _, eng_name = await animate_real_human_clip(
                    image_path=kf_path,
                    motion_prompt=motion_p,
                    out_mp4=raw_clip,
                    duration_sec=min(5.0, step_dur),
                    seed=req.seed + i * 11,
                    hf_token=req.hf_token,
                    fal_key=req.muse_api_key,
                    **veo,
                    preferred=req.motion_engine,
                    aspect_ratio=req.aspect_ratio,
                )
                real_motion_count += 1
                got_real_3d = True
                consecutive_anon_failures = 0
                if eng_name not in engines_used:
                    engines_used.append(eng_name)
                if not veo and not has_custom_visual and raw_clip.exists() and raw_clip.stat().st_size > 25_000:
                    try:
                        cached_3d_mp4.write_bytes(raw_clip.read_bytes())
                    except Exception:
                        pass
            except Exception:
                if veo:
                    raise
                if req.require_real_motion:
                    raise RuntimeError(f"Không thể tạo chuyển động 3D cho cảnh {i + 1}. Hãy kiểm tra dịch vụ và khóa API.")
                if not has_any_gpu_key:
                    consecutive_anon_failures += 1

        use_rec = rec_png if (i == n_steps - 1 and rec_png is not None) else None
        use_rec_rgba = rec_rgba_arr if (i == n_steps - 1 and rec_rgba_arr is not None) else None
        tiktok_step_ov = make_cooking_tiktok_step_overlay_rgba(
            width, height, req.tiktok_vlog_style, i, n_steps,
            step_title_vi=st.get("title_vi", ""), dish_name_vi=req.dish_name,
            is_overhead=is_overhead, is_teaser_hook=False,
        )
        if tiktok_step_ov is not None and use_rec_rgba is not None:
            a_t = tiktok_step_ov[:, :, 3:4].astype(np.float32) / 255.0
            a_r = use_rec_rgba[:, :, 3:4].astype(np.float32) / 255.0
            a_o = np.clip(a_t + a_r * (1.0 - a_t), 1e-6, 1.0)
            rgb_o = (tiktok_step_ov[:, :, :3].astype(np.float32) * a_t + use_rec_rgba[:, :, :3].astype(np.float32) * a_r * (1.0 - a_t)) / a_o
            combined_ov_rgba: Optional[np.ndarray] = np.dstack([np.clip(rgb_o, 0, 255).astype(np.uint8), np.clip(a_o * 255.0, 0, 255).astype(np.uint8)])
        else:
            combined_ov_rgba = tiktok_step_ov if tiktok_step_ov is not None else use_rec_rgba
        if tiktok_step_ov is not None:
            step_ov_png = proj_dir / f"step_ov_{i + 1:02d}.png"
            Image.fromarray(combined_ov_rgba, mode="RGBA").save(step_ov_png)
            use_rec = step_ov_png
        use_rec_rgba = combined_ov_rgba
        blob_k = f"{st.get('key', '')} {st.get('title_vi', '')} {st.get('image_action', '')}".lower()
        step_has_steam = any(w in blob_k for w in ("rice", "soup", "meat", "sear", "stirfry", "braise", "fire", "cơm", "canh", "áp chảo", "xào", "kho", "nóng"))
        if i == n_steps - 1 or "wave" in blob_k or "vẫy" in blob_k:
            step_motion_style = "cook_wave_rec"
        elif any(w in blob_k for w in ("veg", "prep", "slice", "lid", "close", "thermos", "rau", "thái", "đậy")):
            step_motion_style = "cook_chop_pack"
        else:
            step_motion_style = "cook_stir_scoop"

        # Build sequential multi-pose & B-roll source pool for real arm/hand/spatula movement on unaltered Kim Anh kitchen scenes
        step_pose_pool: list[Path] = [kf_path]
        if not has_custom_visual and preset["id"] == "kim_anh_lunchbox":
            if any(w in blob_k for w in ("rice", "cơm")):
                for nm in ("seq_cook_01.jpg", "seq_cook_02.jpg"):
                    if (hc_assets / nm).exists():
                        step_pose_pool.append(hc_assets / nm)
            elif any(w in blob_k for w in ("meat", "sear", "stirfry", "gà", "xào", "áp chảo")):
                for nm in ("seq_cook_03.jpg", "seq_cook_04.jpg", "hc_cook_wok_toss.jpg"):
                    if (hc_assets / nm).exists():
                        step_pose_pool.append(hc_assets / nm)
            elif any(w in blob_k for w in ("soup", "canh")):
                if (hc_assets / "hc_cook_taste_smile.jpg").exists():
                    step_pose_pool.append(hc_assets / "hc_cook_taste_smile.jpg")
            elif any(w in blob_k for w in ("veg", "prep", "slice", "rau", "thái")):
                if (hc_assets / "hc_cook_chop_hands.jpg").exists():
                    step_pose_pool.append(hc_assets / "hc_cook_chop_hands.jpg")
            elif i == n_steps - 1 or "wave" in blob_k:
                if (hc_assets / "seq_cook_05.jpg").exists():
                    step_pose_pool.append(hc_assets / "seq_cook_05.jpg")
        elif not has_custom_visual and preset["id"] == "cottagecore_garden_minivlog" and not is_overhead:
            for nm in ("tt_minivlog_garden_01.jpg", "tt_minivlog_garden_02.jpg"):
                if (hc_assets / nm).exists():
                    step_pose_pool.append(hc_assets / nm)

        if got_real_3d:
            if is_rapid_cut and step_dur >= shot_target_sec * 1.6:
                # Cut real 3D video clip into brisk multi-focal 1s sub-shots at target FPS!
                n_sub = max(2, min(8, int(round(step_dur / shot_target_sec))))
                start_sec = 0.0
                for sub_i, sub_dur in enumerate(_shot_durations(step_dur, n_sub, fps_int)):
                    sub_out = proj_dir / f"cook_norm_{i + 1:02d}_{sub_i + 1:02d}.mp4"
                    await asyncio.to_thread(
                        _fit_clip_to_duration_30fps,
                        raw_clip,
                        sub_out,
                        sub_dur,
                        width,
                        height,
                        use_rec,
                        fps_int,
                        start_sec,
                    )
                    start_sec += sub_dur
                    norm_clips.append(sub_out)
                    total_visual_cuts += 1
            else:
                norm_clip = proj_dir / f"cook_norm_{i + 1:02d}.mp4"
                await asyncio.to_thread(
                    _fit_clip_to_duration_30fps,
                    raw_clip,
                    norm_clip,
                    step_dur,
                    width,
                    height,
                    use_rec,
                    fps_int,
                )
                norm_clips.append(norm_clip)
                total_visual_cuts += 1
        elif is_rapid_cut:
            # HYPER-CUT 1-SECOND / SUB-SECOND MULTI-ANGLE 60FPS LIFELIKE LIMB-KINEMATICS MONTAGE!
            n_sub = max(2, min(10, int(round(step_dur / max(0.45, shot_target_sec)))))
            sub_durs = _shot_durations(step_dur, n_sub, fps_int)
            if is_overhead:
                sub_framings = ["wide_24mm", "action_macro_50mm", "overhead_showcase", "medium_35mm"]
            else:
                sub_framings = ["wide_24mm", "action_macro_50mm", "face_reaction_85mm", "medium_35mm"]

            from concurrent.futures import ThreadPoolExecutor

            def _render_sub_one(sub_i: int) -> Path:
                frm_mode = sub_framings[sub_i % len(sub_framings)]
                src_for_sub = step_pose_pool[sub_i % len(step_pose_pool)]
                sub_out = proj_dir / f"cook_norm_{i + 1:02d}_{sub_i + 1:02d}.mp4"
                render_lifelike_60fps_human_shot(
                    src_for_sub,
                    sub_out,
                    sub_durs[sub_i],
                    width,
                    height,
                    fps_int,
                    frm_mode,
                    step_has_steam and frm_mode in ("action_macro_50mm", "overhead_showcase", "wide_24mm"),
                    not (i == 0 and sub_i == 0),
                    use_rec_rgba,
                    req.seed + i * 31 + sub_i * 7,
                    step_motion_style,
                    118.0,
                )
                return sub_out

            def _run_step_pool() -> list[Path]:
                with ThreadPoolExecutor(max_workers=min(3, n_sub)) as ex:
                    return list(ex.map(_render_sub_one, range(n_sub)))

            step_subs = await asyncio.to_thread(_run_step_pool)
            norm_clips.extend(step_subs)
            total_visual_cuts += len(step_subs)
        else:
            # Classic multi-pose 4s tripod shot with 17-joint MoveNet arm/hand/waist kinematics
            if not is_overhead and not is_hands:
                tripod_seq = [p for p in step_pose_pool if "hc_cook_chop_hands" not in p.name]
                await asyncio.to_thread(
                    render_static_kitchen_human_motion_clip,
                    kf_path,
                    raw_clip,
                    step_dur,
                    width,
                    height,
                    fps_int,
                    i == n_steps - 1,
                    tripod_seq,
                    step_motion_style,
                )
            else:
                await asyncio.to_thread(
                    render_cinematic_motion_clip,
                    kf_path,
                    raw_clip,
                    step_dur,
                    cam_motions[i % len(cam_motions)],
                    width,
                    height,
                    fps_int,
                )
            norm_clip = proj_dir / f"cook_norm_{i + 1:02d}.mp4"
            await asyncio.to_thread(
                _fit_clip_to_duration_30fps,
                raw_clip,
                norm_clip,
                step_dur,
                width,
                height,
                use_rec,
                fps_int,
            )
            norm_clips.append(norm_clip)
            total_visual_cuts += 1

    if progress_cb:
        progress_cb(86, f"🎬 Đang ghép {total_visual_cuts} cảnh cắt nhanh {fps_int}fps, hoà âm ASMR bếp & xuất Full HD 1080×1920...")

    # 3. Concatenate all normalized 30fps clips with crisp authentic vlog jump-cuts
    concat_txt = proj_dir / "cook_concat.txt"
    concat_txt.write_text("\n".join(f"file '{c.name}'" for c in norm_clips), encoding="utf-8")
    video_only = proj_dir / "cook_video_only.mp4"
    await asyncio.to_thread(
        subprocess.run,
        [
            ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c:v", "copy", str(video_only),
        ],
        cwd=str(proj_dir),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    total_dur = teaser_dur + sum(step_durs)

    # 4. Build master audio track (Voiceover + Cozy BGM, Upbeat Vinahouse BGM, Music URL/Upload, or Cozy BGM Only)
    master_wav = proj_dir / "cook_master.wav"
    srt_path: Optional[Path] = None

    if uploaded_music and uploaded_music.exists():
        bgm_wav = proj_dir / "cook_bgm_src.wav"
        await asyncio.to_thread(prepare_uploaded_music, uploaded_music, bgm_wav, total_dur + 1.0)
    elif req.audio_mode == "music_url" and req.music_url.strip():
        bgm_wav, _ = await asyncio.to_thread(download_music_from_url, req.music_url.strip(), proj_dir, total_dur + 1.0)
    elif req.audio_mode == "vinahouse_bgm":
        from .dance_studio import synthesize_dance_music

        bgm_wav = proj_dir / "cook_vinahouse_bgm.wav"
        await asyncio.to_thread(synthesize_dance_music, bgm_wav, total_dur + 1.0, 134, "vinahouse")
    else:
        bgm_wav = proj_dir / "cook_cozy_bgm.wav"
        await asyncio.to_thread(_synthesize_cozy_morning_vlog_bgm, bgm_wav, total_dur + 1.0)

    bgm_arr, _ = sf.read(str(bgm_wav), dtype="float32", always_2d=True)
    total_samples = max(SAMPLE_RATE, int(round(total_dur * SAMPLE_RATE)))
    if bgm_arr.shape[0] < total_samples:
        reps = int(math.ceil(total_samples / max(1, bgm_arr.shape[0])))
        bgm_arr = np.tile(bgm_arr, (reps, 1))[:total_samples]
    else:
        bgm_arr = bgm_arr[:total_samples]
    if bgm_arr.shape[1] == 1:
        bgm_arr = np.column_stack([bgm_arr[:, 0], bgm_arr[:, 0]])

    if req.audio_mode == "voiceover_bgm":
        mix = bgm_arr * 0.22
        cursor_s = teaser_dur
        srt_lines: list[str] = []
        srt_idx = 1
        for i, dur_i in enumerate(step_durs):
            if req.kitchen_asmr:
                a0 = int(round(cursor_s * SAMPLE_RATE))
                foley = _synthesize_step_kitchen_asmr(steps_raw[i], dur_i, req.seed + i * 19)
                a1 = min(total_samples, a0 + foley.shape[0])
                if a1 > a0:
                    mix[a0:a1] += foley[: a1 - a0] * 0.18
            w_p = vo_wavs[i]
            if w_p and w_p.exists():
                v_sig, _ = sf.read(str(w_p), dtype="float32")
                if v_sig.ndim > 1:
                    v_sig = np.mean(v_sig, axis=1)
                s0 = int(round((cursor_s + 0.15) * SAMPLE_RATE))
                s1 = min(total_samples, s0 + v_sig.size)
                if s1 > s0:
                    # Duck BGM+Foley slightly while speaking
                    mix[s0:s1] *= 0.58
                    mix[s0:s1, 0] += v_sig[: s1 - s0] * 0.96
                    mix[s0:s1, 1] += v_sig[: s1 - s0] * 0.96
                if vo_texts[i]:
                    v_len = v_sig.size / SAMPLE_RATE
                    srt_lines.append(
                        f"{srt_idx}\n{_format_srt_ts(cursor_s + 0.15)} --> {_format_srt_ts(cursor_s + 0.15 + v_len)}\n{vo_texts[i]}\n"
                    )
                    srt_idx += 1
            cursor_s += dur_i
        if srt_lines:
            srt_path = proj_dir / "cooking.srt"
            srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    else:
        mix = bgm_arr * 0.82
        if req.kitchen_asmr:
            cursor_s = teaser_dur
            for i, dur_i in enumerate(step_durs):
                a0 = int(round(cursor_s * SAMPLE_RATE))
                foley = _synthesize_step_kitchen_asmr(steps_raw[i], dur_i, req.seed + i * 19)
                a1 = min(total_samples, a0 + foley.shape[0])
                if a1 > a0:
                    mix[a0:a1] += foley[: a1 - a0] * 0.24
                cursor_s += dur_i

    peak = float(np.max(np.abs(mix))) if mix.size else 1.0
    if peak > 0.94:
        mix *= 0.94 / peak
    sf.write(str(master_wav), mix, SAMPLE_RATE, subtype="PCM_16")

    # 5. Final mux (optional burned subtitles if user opted in; clean canvas like Kim Anh by default!)
    out_mp4 = proj_dir / "output.mp4"
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = (
        ["-c:v", "h264_videotoolbox", "-realtime", "false", "-allow_sw", "1", "-q:v", "72", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    if req.burn_subtitles and srt_path and srt_path.exists():
        sub_vf = (
            f"subtitles='{srt_path.name}':force_style='FontName=Arial,FontSize=15,PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=55'"
        )
        mux_cmd = [
            ffmpeg, "-y", "-i", str(video_only), "-i", str(master_wav),
            "-vf", sub_vf, "-map", "0:v:0", "-map", "1:a:0",
            *enc_args, "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
        ]
    else:
        mux_cmd = [
            ffmpeg, "-y", "-i", str(video_only), "-i", str(master_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
        ]
    await asyncio.to_thread(subprocess.run, mux_cmd, cwd=proj_dir, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # Thumbnail from overhead food showcase or first frame
    thumb_src = proj_dir / (preview_files[4] if len(preview_files) >= 5 else preview_files[0])
    thumb = await asyncio.to_thread(
        generate_viral_thumbnail,
        thumb_src,
        proj_dir / "thumbnail.jpg",
        req.title or preset["default_title"],
        f"VLOG NẤU ĂN • {int(round(total_dur))}s",
        width,
        height,
    )

    human_step_count = max(1, sum(1 for st in steps_raw if not st["image_action"].startswith("OVERHEAD_ONLY:")))
    is_real_motion = real_motion_count > 0
    avg_cut_s = round(total_dur / max(1, total_visual_cuts), 2)
    eng_summary = (
        f"{' + '.join(engines_used)} • {total_visual_cuts} cảnh ({avg_cut_s}s/cảnh • {fps_int}fps)"
        if engines_used
        else f"MoveNet 17-Khớp Xương & Hyper-Cut {fps_int}fps • {total_visual_cuts} cảnh ({avg_cut_s}s/cảnh • Cử động Tay/Muôi/Chảo)"
    )
    if real_motion_count >= human_step_count:
        mot_warn = None
    elif real_motion_count > 0:
        mot_warn = (
            f"ℹ️ Đã tạo chuyển động người thật 3D cho {real_motion_count}/{human_step_count} cảnh nhân vật "
            f"(các cảnh còn lại giữ chân máy tĩnh vì hết lượt GPU miễn phí ẩn danh — dán mã hf_... hoặc Fal/Gemini để chạy 3D 100% tất cả các cảnh)."
        )
    else:
        mot_warn = NO_MOTION_WARNING

    return {
        "output_mp4": out_mp4,
        "thumbnail": thumb.name,
        "preview_images": preview_files,
        "srt_file": srt_path.name if srt_path else None,
        "duration_sec": round(total_dur, 1),
        "shop_caption_pack": build_cooking_caption_pack(req),
        "is_real_motion": is_real_motion,
        "motion_engine_used": eng_summary,
        "motion_warning": mot_warn,
    }
