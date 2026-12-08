from __future__ import annotations

import asyncio
import math
from pathlib import Path
import subprocess
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import soundfile as sf

from .config import BASE_DIR, COOKING_VLOG_PRESETS, ensure_ffmpeg
from .dance_studio import download_music_from_url, prepare_uploaded_music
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

    fnt: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        fnt = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", max(32, int(width * 0.042)))
    except Exception:
        fnt = ImageFont.load_default()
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


def _fit_clip_to_duration_30fps(
    in_mp4: Path,
    out_mp4: Path,
    target_dur: float,
    width: int,
    height: int,
    rec_overlay_png: Optional[Path] = None,
) -> Path:
    """Scales any AI/fallback video clip cleanly to exact 1080x1920 30fps and target_dur (smooth boomerang if shorter)."""
    ffmpeg, _ = ensure_ffmpeg()
    src_dur = max(0.8, _probe_duration(in_mp4))
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = (
        ["-c:v", "h264_videotoolbox", "-q:v", "72", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    scale_f = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps=30"

    # If clip is slightly shorter than target_dur, gently slow-stretch up to 1.25x or loop smoothly forward-reverse
    if src_dur < target_dur - 0.15:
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
            v_core = f"[0:v]fps=30,trim=duration={target_dur:.3f},setpts=PTS-STARTPTS"
    else:
        in_args = ["-i", str(in_mp4)]
        v_core = f"[0:v]{scale_f},trim=duration={target_dur:.3f},setpts=PTS-STARTPTS"

    if rec_overlay_png and rec_overlay_png.exists():
        cmd = [
            ffmpeg, "-y", *in_args, "-i", str(rec_overlay_png),
            "-filter_complex", f"{v_core}[vb];[vb][1:v]overlay=0:0,fps=30,format=yuv420p[vout]",
            "-map", "[vout]", "-an", "-r", "30", *enc_args, str(out_mp4),
        ]
    else:
        cmd = [
            ffmpeg, "-y", *in_args,
            "-filter_complex", f"{v_core},fps=30,format=yuv420p[vout]",
            "-map", "[vout]", "-an", "-r", "30", *enc_args, str(out_mp4),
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
) -> dict:
    """
    Creates a full 30-90s multi-scene real-human vertical Vietnamese cooking vlog (modeled 1:1 on Kim Anh's
    viral early-morning lunchbox packing Facebook Reel + 3 extra kitchen formats) powered by the unified
    Real-Motion Engine (Kling Fal / Google Veo 3 / Wan 2.2 14B ZeroGPU).
    """
    ffmpeg, _ = ensure_ffmpeg()
    width, height = target_dimensions(req.aspect_ratio)
    preset = next((p for p in COOKING_VLOG_PRESETS if p["id"] == req.preset_id), COOKING_VLOG_PRESETS[0])

    # Build steps list (preset steps, or user's custom line-by-line Vietnamese steps)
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

    # Optional custom narration lines override
    custom_vo_lines = [ln.strip() for ln in (req.voiceover_script_vi or "").splitlines() if ln.strip()]

    # Scale durations proportionally to match requested total duration
    raw_sum = sum(float(s.get("dur", 4.5)) for s in steps_raw) or 39.0
    scale_factor = float(req.duration_seconds) / raw_sum

    cook_dna = preset["cook_dna"]
    if req.custom_cook_prompt.strip():
        cook_dna = await asyncio.to_thread(_translate_to_en, req.custom_cook_prompt.strip())
    kitchen_dna = preset["kitchen_dna"]
    dish_en = ""
    if req.dish_name.strip() and req.dish_name.strip() != preset["default_dish"]:
        dish_en = await asyncio.to_thread(_translate_to_en, req.dish_name.strip())

    has_custom_visual = bool(
        req.custom_cook_prompt.strip()
        or custom_step_lines
        or dish_en
        or (uploaded_cook_photo and uploaded_cook_photo.exists())
        or int(req.seed) != 2029
    )
    assets_dir = get_cooking_assets_dir() / preset["id"]

    # 1. Optional Voiceover synthesis per scene first so clips match voice timing cleanly
    n_steps = len(steps_raw)
    step_durs: list[float] = []
    vo_wavs: list[Optional[Path]] = []
    vo_texts: list[str] = []

    if req.audio_mode == "voiceover_bgm":
        if progress_cb:
            progress_cb(6, f"🎙️ Đang thu giọng thuyết minh tiếng Việt tự nhiên cho {n_steps} cảnh nấu ăn...")
        for i, st in enumerate(steps_raw):
            txt = custom_vo_lines[i] if i < len(custom_vo_lines) else st.get("narration_vi", "")
            vo_texts.append(txt)
            w_path = proj_dir / f"vo_{i + 1:02d}.wav"
            vo_dur = await _synth_narration_wav(txt, req.voice_id, w_path) if txt else 0.0
            base_dur = max(3.0, min(9.5, float(st.get("dur", 4.5)) * scale_factor))
            eff_dur = max(base_dur, vo_dur + 0.45) if vo_dur > 0.2 else base_dur
            step_durs.append(round(eff_dur, 2))
            vo_wavs.append(w_path if vo_dur > 0.2 else None)
    else:
        for st in steps_raw:
            vo_texts.append("")
            vo_wavs.append(None)
            step_durs.append(round(max(3.0, min(10.0, float(st.get("dur", 4.5)) * scale_factor)), 2))

    # 2. Prepare keyframe + REAL 3D motion clip for EVERY scene!
    preview_files: list[str] = []
    norm_clips: list[Path] = []
    real_motion_count = 0
    engines_used: list[str] = []
    cam_motions = ["zoom_in", "pan_right", "zoom_out", "pan_left", "drift_up"]

    rec_png: Optional[Path] = None
    if req.ending_rec_overlay:
        rec_png = _make_camcorder_rec_overlay_png(width, height, proj_dir / "rec_overlay.png")

    caps = motion_capabilities(req.hf_token, req.muse_api_key, req.gemini_api_key)
    has_any_gpu_key = any(caps.values())
    anon_motion_exhausted = False

    for i, st in enumerate(steps_raw):
        step_dur = step_durs[i]
        pct_base = 12 + int((i / max(1, n_steps)) * 72)
        if progress_cb:
            progress_cb(pct_base, f"🍳 Cảnh {i + 1}/{n_steps}: {st['title_vi']} — Đang dựng người thật & chuyển động nấu ăn...")

        kf_path = proj_dir / f"cook_kf_{i + 1:02d}.jpg"
        cached_step = assets_dir / f"{st['key']}.jpg"
        is_overhead = st["image_action"].startswith("OVERHEAD_ONLY:")
        is_hands = st["image_action"].startswith("HANDS_CLOSEUP:")

        if not has_custom_visual and cached_step.exists() and cached_step.stat().st_size > 15_000:
            _fit_cover(Image.open(cached_step), width, height).save(kf_path, format="JPEG", quality=94)
        elif uploaded_cook_photo and uploaded_cook_photo.exists() and i == 0 and not is_overhead:
            _fit_cover(Image.open(uploaded_cook_photo), width, height).save(kf_path, format="JPEG", quality=94)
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
            )
            # If this step had a verified preset image and fetch fell back to default dance model, prefer the real kitchen photo!
            if cached_step.exists() and cached_step.stat().st_size > 15_000 and kf_path.stat().st_size < 12_000:
                _fit_cover(Image.open(cached_step), width, height).save(kf_path, format="JPEG", quality=94)

        preview_files.append(kf_path.name)

        # Animate scene via unified Real-Motion Engine (Kling Fal -> Veo 3 -> Wan 2.2 / Wan 2.1 / LTX ZeroGPU)
        raw_clip = proj_dir / f"cook_raw_{i + 1:02d}.mp4"
        motion_p = st["motion_prompt"]
        if dish_en:
            motion_p = f"{motion_p} Dish being cooked: {dish_en}."

        try:
            if anon_motion_exhausted:
                raise RuntimeError("ANON_ZEROGPU_COOLDOWN")
            _, eng_name = await animate_real_human_clip(
                image_path=kf_path,
                motion_prompt=motion_p,
                out_mp4=raw_clip,
                duration_sec=min(5.0, step_dur),
                seed=req.seed + i * 11,
                hf_token=req.hf_token,
                fal_key=req.muse_api_key,
                gemini_key=req.gemini_api_key,
                preferred=req.motion_engine,
                aspect_ratio=req.aspect_ratio,
            )
            real_motion_count += 1
            if eng_name not in engines_used:
                engines_used.append(eng_name)
        except Exception:
            if req.require_real_motion:
                raise RuntimeError(NO_MOTION_WARNING)
            if not has_any_gpu_key:
                anon_motion_exhausted = True
            # Graceful vlog motion fallback on the real-human kitchen frame
            await asyncio.to_thread(
                render_cinematic_motion_clip,
                kf_path,
                raw_clip,
                step_dur,
                cam_motions[i % len(cam_motions)],
                width,
                height,
                30,
            )

        norm_clip = proj_dir / f"cook_norm_{i + 1:02d}.mp4"
        use_rec = rec_png if (i == n_steps - 1 and rec_png is not None) else None
        await asyncio.to_thread(
            _fit_clip_to_duration_30fps,
            raw_clip,
            norm_clip,
            step_dur,
            width,
            height,
            use_rec,
        )
        norm_clips.append(norm_clip)

    if progress_cb:
        progress_cb(86, "🎬 Đang ghép nhịp Jump-Cut Vlog, hoà âm nhạc bếp & xuất Full HD 1080×1920 30fps...")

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

    total_dur = sum(step_durs)

    # 4. Build master audio track (Voiceover + Cozy BGM, or Music URL/Upload, or Cozy BGM Only)
    master_wav = proj_dir / "cook_master.wav"
    srt_path: Optional[Path] = None

    if uploaded_music and uploaded_music.exists():
        bgm_wav = proj_dir / "cook_bgm_src.wav"
        await asyncio.to_thread(prepare_uploaded_music, uploaded_music, bgm_wav, total_dur + 1.0)
    elif req.audio_mode == "music_url" and req.music_url.strip():
        bgm_wav, _ = await asyncio.to_thread(download_music_from_url, req.music_url.strip(), proj_dir, total_dur + 1.0)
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
        cursor_s = 0.0
        srt_lines: list[str] = []
        srt_idx = 1
        for i, dur_i in enumerate(step_durs):
            w_p = vo_wavs[i]
            if w_p and w_p.exists():
                v_sig, _ = sf.read(str(w_p), dtype="float32")
                if v_sig.ndim > 1:
                    v_sig = np.mean(v_sig, axis=1)
                s0 = int(round((cursor_s + 0.15) * SAMPLE_RATE))
                s1 = min(total_samples, s0 + v_sig.size)
                if s1 > s0:
                    # Duck BGM slightly while speaking
                    mix[s0:s1] *= 0.55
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
        mix = bgm_arr * 0.85

    peak = float(np.max(np.abs(mix))) if mix.size else 1.0
    if peak > 0.94:
        mix *= 0.94 / peak
    sf.write(str(master_wav), mix, SAMPLE_RATE, subtype="PCM_16")

    # 5. Final mux (optional burned subtitles if user opted in; clean canvas like Kim Anh by default!)
    out_mp4 = proj_dir / "output.mp4"
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = (
        ["-c:v", "h264_videotoolbox", "-q:v", "72", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    if req.burn_subtitles and srt_path and srt_path.exists():
        esc_srt = str(srt_path).replace("\\", "\\\\").replace(":", "\\:")
        sub_vf = (
            f"subtitles='{esc_srt}':force_style='FontName=Arial,FontSize=15,PrimaryColour=&H00FFFFFF,"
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
    await asyncio.to_thread(subprocess.run, mux_cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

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

    is_real_motion = real_motion_count > 0
    eng_summary = (
        f"{' + '.join(engines_used)} ({real_motion_count}/{n_steps} cảnh cử động thật)"
        if engines_used
        else "Khung ảnh người thật (Chờ kích hoạt GPU Token)"
    )

    return {
        "output_mp4": out_mp4,
        "thumbnail": thumb.name,
        "preview_images": preview_files,
        "srt_file": srt_path.name if srt_path else None,
        "duration_sec": round(total_dur, 1),
        "shop_caption_pack": build_cooking_caption_pack(req),
        "is_real_motion": is_real_motion,
        "motion_engine_used": eng_summary,
        "motion_warning": None if real_motion_count == n_steps else NO_MOTION_WARNING,
    }
