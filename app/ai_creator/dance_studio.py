from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import re
import subprocess
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance
import soundfile as sf
import yt_dlp

from .config import BASE_DIR, BUILTIN_BEATS, DANCE_STYLES, DANCER_PRESETS, ensure_ffmpeg
from .motion_engine import NO_MOTION_WARNING, animate_real_human_clip
from .prompt_director import _translate_to_en
from .schemas import DanceGenerateRequest
from .thumbnail_gen import generate_viral_thumbnail
from .video_engines import (
    _fit_cover,
    apply_virtual_tryon_garment,
    extract_last_frame,
    fetch_photorealistic_image,
    ffmpeg_has_videotoolbox,
    generate_muse_cloud_clip,
    generate_veo3_clip,
    generate_viggle_remake_dance_clip,
    generate_wan_realistic_dance_clip,
    target_dimensions,
)

SAMPLE_RATE = 44100
URL_RE = re.compile(r"https?://[^\s<>\"'】）\]]+")


def download_music_from_url(raw_url: str, proj_dir: Path, max_duration: float) -> tuple[Path, float]:
    """Download audio stream directly from Bilibili, YouTube, TikTok, or SoundCloud link."""
    m = URL_RE.search(raw_url.strip())
    if not m:
        raise ValueError("Đường dẫn nhạc không hợp lệ.")
    url = m.group(0).rstrip(".,;!")
    ffmpeg_path, _ = ensure_ffmpeg()
    out_tmpl = str(proj_dir / "dl_music.%(ext)s")

    headers = {"User-Agent": "Mozilla/5.0 Chrome/126.0.0.0"}
    if "bilibili.com" in url or "b23.tv" in url:
        headers["Referer"] = "https://www.bilibili.com/"

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "http_headers": headers,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)

    candidates = sorted(proj_dir.glob("dl_music.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not candidates:
        raise RuntimeError("Không tải được âm thanh từ đường dẫn này.")

    out_wav = proj_dir / "dance_music.wav"
    return prepare_uploaded_music(candidates[0], out_wav, max_duration)


def download_reference_dance_video(raw_url: str, proj_dir: Path, max_duration: float = 10.0) -> Path:
    """Downloads a clean H.264 vertical reference dance clip from a TikTok / Shorts URL for 1:1 motion cloning."""
    m = URL_RE.search(raw_url.strip())
    if not m:
        raise ValueError("Đường dẫn video điệu nhảy mẫu không hợp lệ.")
    url = m.group(0).rstrip(".,;!")
    ffmpeg_path, _ = ensure_ffmpeg()
    out_tmpl = str(proj_dir / "dl_dance_ref.%(ext)s")
    ydl_opts = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "http_headers": {"User-Agent": "Mozilla/5.0 Chrome/126.0.0.0"},
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)
    cands = [p for p in sorted(proj_dir.glob("dl_dance_ref.*"), key=lambda p: p.stat().st_size, reverse=True) if p.suffix.lower() not in (".part", ".ytdl")]
    if not cands:
        raise RuntimeError("Không tải được video vũ đạo mẫu từ đường dẫn này.")
    trimmed = proj_dir / "dance_ref_trimmed.mp4"
    subprocess.run(
        [
            ffmpeg_path, "-y", "-i", str(cands[0]), "-t", f"{min(12.0, max(4.0, max_duration)):.2f}",
            "-vf", "scale=540:960:force_original_aspect_ratio=increase,crop=540:960,fps=24",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(trimmed),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return trimmed


def build_tiktok_shop_caption_pack(req: DanceGenerateRequest, bpm: float) -> dict:
    outfit_vi = (req.outfit_prompt or "").strip() or "Set đồ xinh tôn dáng"
    shop_tag = (req.shop_tag_text or "").strip()
    tag_note = f" ({shop_tag})" if shop_tag else ""
    return {
        "captions": [
            f"Lên form {outfit_vi}{tag_note} xinh hết nước chấm luôn mấy bà ơi 😙 Hàng sẵn trong giỏ góc trái nha!",
            f"Đứng nhún nhẹ theo nhạc thôi mà form {outfit_vi} tôn dáng cực đỉnh ✨ Bấm vào giỏ hàng săn voucher ngay nhé!",
            f"Mặc em {outfit_vi} này đi chơi hay hẹn hò đều xinh xỉu 💕 Số lượng có hạn ở giỏ hàng bên dưới ạ!",
        ],
        "hashtags": "#xuhuong #hottrend #shopquanao #thoitrangnu #outfit #phoidoxinh #tiepthilienket #dance",
        "cart_audio_tip": (
            "Đã bật Bảo Vệ Âm Thanh Giỏ Hàng (+1.8% lệch tần tự nhiên) giúp hạn chế quét tắt tiếng nhạc khi gắn giỏ hàng TikTok Shop. "
            "Mẹo thêm: Khi đăng lên TikTok có gắn Giỏ hàng vàng, bạn cũng có thể bấm 'Thêm âm thanh → Nhạc thương mại' kéo âm lượng nhạc thương mại xuống 1% và giữ Âm thanh gốc 100% để lách kiểm duyệt nhạc tuyệt đối!"
        ),
        "bpm": bpm,
    }


def synthesize_dance_music(out_wav: Path, duration: float, bpm: int = 128, style: str = "edm") -> Path:
    """Synthesize punchy stereo club/Vinahouse/K-pop/Hip-Hop dance music in 44.1kHz."""
    total_samples = max(SAMPLE_RATE, int(round(duration * SAMPLE_RATE)))
    beat_sec = 60.0 / bpm

    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)
    rng = np.random.default_rng(108)

    total_beats = int(math.ceil(duration / beat_sec))
    for b in range(total_beats):
        s0 = int(round(b * beat_sec * SAMPLE_RATE))
        if s0 >= total_samples:
            break

        # Hard punchy kick (extra punchy for vinahouse!)
        k_len = min(int(0.24 * SAMPLE_RATE), total_samples - s0)
        kt = np.arange(k_len, dtype=np.float32) / SAMPLE_RATE
        top_f = 180.0 if style == "vinahouse" else 155.0
        freq_curve = 46.0 + top_f * np.exp(-kt * 30.0)
        phase = 2 * np.pi * np.cumsum(freq_curve) / SAMPLE_RATE
        kick_amp = 0.80 if style == "vinahouse" else 0.72
        kick = kick_amp * np.tanh(1.4 * np.sin(phase)) * np.exp(-kt * 11.0)
        left[s0 : s0 + k_len] += kick
        right[s0 : s0 + k_len] += kick

        # Vinahouse off-beat bouncy bass hit right at half-beat!
        if style == "vinahouse":
            ob = s0 + int(round(0.5 * beat_sec * SAMPLE_RATE))
            if ob < total_samples:
                ob_len = min(int(0.20 * SAMPLE_RATE), total_samples - ob)
                obt = np.arange(ob_len, dtype=np.float32) / SAMPLE_RATE
                ob_bass = 0.52 * np.tanh(2.5 * np.sin(2 * np.pi * 65.41 * obt)) * np.exp(-obt * 9.0)
                left[ob : ob + ob_len] += ob_bass
                right[ob : ob + ob_len] += ob_bass

        if b % 2 == 1:
            c_len = min(int(0.16 * SAMPLE_RATE), total_samples - s0)
            ct = np.arange(c_len, dtype=np.float32) / SAMPLE_RATE
            noise = rng.standard_normal(c_len).astype(np.float32)
            clap = 0.36 * noise * np.exp(-ct * 22.0) + 0.18 * np.sin(2 * np.pi * 210.0 * ct) * np.exp(-ct * 26.0)
            left[s0 : s0 + c_len] += clap * 1.05
            right[s0 : s0 + c_len] += clap * 0.95

        for sub in range(4):
            hs = s0 + int(round(sub * 0.25 * beat_sec * SAMPLE_RATE))
            if hs >= total_samples:
                break
            h_len = min(int((0.09 if sub == 2 else 0.04) * SAMPLE_RATE), total_samples - hs)
            ht = np.arange(h_len, dtype=np.float32) / SAMPLE_RATE
            hat = (0.16 if sub == 2 else 0.07) * rng.standard_normal(h_len).astype(np.float32) * np.exp(
                -ht * (35.0 if sub == 2 else 65.0)
            )
            left[hs : hs + h_len] += hat * 0.9
            right[hs : hs + h_len] += hat * 1.1

    if style == "kpop":
        notes = [261.63, 329.63, 392.00, 329.63, 293.66, 349.23, 440.00, 392.00]
        bass_roots = [65.41, 73.42, 82.41, 73.42]
    elif style == "disco":
        notes = [293.66, 369.99, 440.00, 587.33, 329.63, 440.00, 493.88, 587.33]
        bass_roots = [73.42, 82.41, 98.00, 82.41]
    elif style == "hiphop":
        notes = [196.00, 233.08, 293.66, 261.63, 196.00, 233.08, 311.13, 293.66]
        bass_roots = [49.00, 49.00, 58.27, 55.00]
    elif style == "house":
        notes = [220.00, 261.63, 329.63, 293.66, 196.00, 246.94, 293.66, 261.63]
        bass_roots = [55.00, 65.41, 49.00, 61.74]
    else:  # edm / vinahouse
        notes = [261.63, 329.63, 392.00, 523.25, 293.66, 392.00, 493.88, 523.25]
        bass_roots = [65.41, 73.42, 82.41, 65.41]

    eighth_sec = beat_sec * 0.5
    total_eighths = int(math.ceil(duration / eighth_sec))
    for step in range(total_eighths):
        s0 = int(round(step * eighth_sec * SAMPLE_RATE))
        if s0 >= total_samples:
            break
        n_len = min(int(eighth_sec * 0.92 * SAMPLE_RATE), total_samples - s0)
        nt = np.arange(n_len, dtype=np.float32) / SAMPLE_RATE

        lead_f = notes[step % len(notes)]
        bass_f = bass_roots[(step // 4) % len(bass_roots)]
        pluck_env = np.exp(-nt * 8.0)
        lead_l = 0.21 * (np.sin(2 * np.pi * lead_f * nt) + 0.45 * np.sin(4 * np.pi * lead_f * nt)) * pluck_env
        lead_r = 0.21 * (np.sin(2 * np.pi * (lead_f * 1.004) * nt) + 0.45 * np.sin(4 * np.pi * lead_f * nt)) * pluck_env

        pump = 1.0 - 0.65 * np.exp(-nt * 14.0) if step % 2 == 0 else 0.95
        bass = 0.30 * np.tanh(2.2 * np.sin(2 * np.pi * bass_f * nt)) * pump

        left[s0 : s0 + n_len] += lead_l + bass
        right[s0 : s0 + n_len] += lead_r + bass

    stereo = np.column_stack([left, right])
    peak = float(np.max(np.abs(stereo))) if stereo.size > 0 else 1.0
    if peak > 0.95:
        stereo *= 0.95 / peak
    sf.write(str(out_wav), stereo, SAMPLE_RATE, subtype="PCM_16")
    return out_wav


def prepare_uploaded_music(in_audio: Path, out_wav: Path, max_duration: float) -> tuple[Path, float]:
    ffmpeg, _ = ensure_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(in_audio),
            "-t",
            f"{max_duration:.2f}",
            "-ac",
            "2",
            "-ar",
            str(SAMPLE_RATE),
            "-acodec",
            "pcm_s16le",
            str(out_wav),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    info = sf.info(str(out_wav))
    return out_wav, float(info.duration)


def analyze_music_beats(wav_path: Path, fps: int = 24) -> dict:
    audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    mono = np.mean(audio, axis=1)
    duration = mono.size / sr
    total_frames = max(fps, int(round(duration * fps)))
    hop = max(1, int(round(sr / fps)))

    bass_env = np.zeros(total_frames, dtype=np.float32)
    rms_env = np.zeros(total_frames, dtype=np.float32)
    win_size = min(2048, mono.size)
    hann = np.hanning(win_size).astype(np.float32)
    freqs = np.fft.rfftfreq(win_size, d=1.0 / sr)
    bass_mask = (freqs >= 38.0) & (freqs <= 165.0)

    for f in range(total_frames):
        center = f * hop
        s0 = max(0, center - win_size // 2)
        chunk = mono[s0 : s0 + win_size]
        if chunk.size < win_size:
            chunk = np.pad(chunk, (0, win_size - chunk.size))
        rms_env[f] = float(np.sqrt(np.mean(chunk * chunk) + 1e-8))
        spec = np.abs(np.fft.rfft(chunk * hann))
        bass_env[f] = float(np.mean(spec[bass_mask])) if np.any(bass_mask) else rms_env[f]

    if np.max(bass_env) > 1e-6:
        p95 = float(np.percentile(bass_env, 96)) or float(np.max(bass_env))
        bass_env = np.clip(bass_env / max(1e-6, p95), 0.0, 1.0)
    if np.max(rms_env) > 1e-6:
        rms_env = np.clip(rms_env / float(np.max(rms_env)), 0.0, 1.0)

    onset = np.maximum(0.0, np.diff(bass_env, prepend=bass_env[0]))
    best_bpm = 128.0
    if onset.size > fps * 3:
        ac = np.correlate(onset - np.mean(onset), onset - np.mean(onset), mode="full")[onset.size - 1 :]
        min_lag = max(4, int(round(fps * 60.0 / 165.0)))
        max_lag = min(ac.size - 1, int(round(fps * 60.0 / 88.0)))
        if max_lag > min_lag:
            best_lag = min_lag + int(np.argmax(ac[min_lag : max_lag + 1]))
            best_bpm = round(60.0 * fps / best_lag, 1)

    return {
        "duration": duration,
        "total_frames": total_frames,
        "bpm": best_bpm,
        "kick_env": bass_env,
        "rms_env": rms_env,
    }


def _articulate_groove_warp(
    img: Image.Image,
    width: int,
    height: int,
    beat_pos: float,
    kick_val: float,
    cam_shot: str = "wide",
) -> Image.Image:
    """Apply rhythmic body groove + Multi-Cam MV framing (wide full-body / medium waist-up / close beauty)."""
    bounce_y = abs(math.sin(math.pi * beat_pos)) * 0.022 * height
    sway_x = math.sin(math.pi * 0.5 * beat_pos) * 0.026 * width
    tilt_rad = math.sin(math.pi * 0.5 * beat_pos) * 0.018

    bw, bh = img.size
    if cam_shot == "closeup":
        base_zoom = 0.56
        focus_y = bh * 0.30
    elif cam_shot == "medium":
        base_zoom = 0.74
        focus_y = bh * 0.39
    else:
        base_zoom = 0.90
        focus_y = bh * 0.49

    zoom = base_zoom - 0.040 * kick_val
    crop_w = width * zoom
    crop_h = height * zoom
    cx = bw * 0.5 + sway_x * (0.65 if cam_shot != "wide" else 1.0)
    cy = focus_y + bounce_y * (0.65 if cam_shot != "wide" else 1.0)

    cos_t = math.cos(tilt_rad)
    sin_t = math.sin(tilt_rad)
    sx = crop_w / width
    sy = crop_h / height

    a = sx * cos_t
    b = -sy * sin_t
    d = sx * sin_t
    e = sy * cos_t
    c = cx - a * (width * 0.5) - b * (height * 0.5)
    f_off = cy - d * (width * 0.5) - e * (height * 0.5)

    return img.transform(
        (width, height),
        Image.Transform.AFFINE,
        (a, b, c, d, e, f_off),
        resample=Image.Resampling.BICUBIC,
    )


def _draw_stage_beat_fx(
    frame: Image.Image,
    beat_pos: float,
    kick_val: float,
    rms_val: float,
    f_idx: int,
    particles_mode: str = "none",
) -> Image.Image:
    if particles_mode == "none":
        return frame
    w, h = frame.size
    if kick_val > 0.35:
        frame = ImageEnhance.Brightness(frame).enhance(1.0 + 0.11 * (kick_val - 0.35))
        frame = ImageEnhance.Contrast(frame).enhance(1.0 + 0.08 * (kick_val - 0.35))

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")

    glow_alpha = int(18 + 54 * kick_val)
    r_spot = int(min(w, h) * 0.42)
    draw.ellipse((-r_spot // 2, -r_spot // 2, r_spot, r_spot), fill=(251, 114, 153, glow_alpha))
    draw.ellipse((w - r_spot, -r_spot // 2, w + r_spot // 2, r_spot), fill=(0, 174, 236, glow_alpha))

    # Stage particles: sparkles / sakura petals / club lasers
    if particles_mode == "sparkles":
        for pi in range(18):
            px = int((w * ((pi * 0.173 + f_idx * 0.0025 * (1 + pi % 3)) % 1.0)))
            py = int((h * ((pi * 0.291 - f_idx * 0.006 * (1 + pi % 2)) % 1.0)))
            rad = int(2 + 4 * kick_val * ((pi % 3) + 1) * 0.4)
            al = int(85 + 145 * kick_val)
            draw.ellipse((px - rad, py - rad, px + rad, py + rad), fill=(255, 245, 200, al))
    elif particles_mode == "sakura":
        for pi in range(16):
            px = int((w * ((pi * 0.21 + math.sin(f_idx * 0.05 + pi) * 0.06 + f_idx * 0.002) % 1.0)))
            py = int((h * ((pi * 0.31 + f_idx * 0.007 * (1 + pi % 2)) % 1.0)))
            draw.ellipse((px - 5, py - 3, px + 5, py + 3), fill=(255, 182, 210, 185))
    elif particles_mode == "lasers":
        for li in range(4):
            angle_shift = math.sin(beat_pos * 0.8 + li * 1.4) * w * 0.42
            lx_top = int(w * (0.2 + 0.2 * li))
            lx_bot = int(w * 0.5 + angle_shift)
            col = (0, 245, 212, int(45 + 110 * kick_val)) if li % 2 == 0 else (255, 55, 166, int(45 + 110 * kick_val))
            draw.line([(lx_top, 0), (lx_bot, h)], fill=col, width=int(2 + 4 * kick_val))

    # Sleek music spectrum bar at bottom
    num_bars = 24
    bar_area_w = int(w * 0.68)
    start_x = (w - bar_area_w) // 2
    step_x = bar_area_w / num_bars
    bar_w = max(4, int(step_x * 0.58))
    base_y = h - 26

    for bi in range(num_bars):
        wave = 0.5 + 0.5 * math.sin(beat_pos * math.pi * 2.0 + bi * 0.55 + f_idx * 0.15)
        bh_px = int(6 + (34 * kick_val + 22 * rms_val) * wave)
        x0 = int(start_x + bi * step_x)
        col = (251, 114, 153, 185) if bi % 2 == 0 else (0, 205, 255, 185)
        draw.rounded_rectangle((x0, base_y - bh_px, x0 + bar_w, base_y), radius=3, fill=col)

    return Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")


_REMBG_SESSION = None
_REMBG_LOCK = None


def _get_cached_rembg_session():
    global _REMBG_SESSION, _REMBG_LOCK
    import os
    import threading
    from rembg import new_session

    u2_dir = BASE_DIR / "workspace" / "u2net_models"
    u2_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("U2NET_HOME", str(u2_dir))

    if _REMBG_LOCK is None:
        _REMBG_LOCK = threading.Lock()
    with _REMBG_LOCK:
        if _REMBG_SESSION is None:
            _REMBG_SESSION = new_session("u2netp")
        return _REMBG_SESSION


def _prepare_static_room_fg_layers(pose_img: Image.Image, width: int, height: int) -> Optional[tuple[np.ndarray, np.ndarray]]:
    """
    Separates the real human foreground from the indoor room background ONCE using a cached rembg u2net
    session + OpenCV inpaint, so even when free cloud GPUs hit anonymous quota cooldown, the room stays
    100% locked-still while only the person performs smooth rhythmic hip-sway / waist-wave (uốn eo) or cooking motion.
    """
    try:
        import cv2
        from rembg import remove

        base = _fit_cover(pose_img, width, height).convert("RGB")
        bg_rgb = np.asarray(base, dtype=np.uint8)
        sess = _get_cached_rembg_session()
        small_in = base.resize((max(320, width // 2), max(320, height // 2)), Image.Resampling.BILINEAR)
        mask_im = remove(small_in, session=sess, only_mask=True)
        alpha = cv2.resize(np.asarray(mask_im, dtype=np.uint8), (width, height), interpolation=cv2.INTER_LINEAR)
        # Verify reasonable person mask (between 8% and 88% of frame)
        fg_ratio = float(np.mean(alpha > 128))
        if fg_ratio < 0.08 or fg_ratio > 0.88:
            return None

        # Feather alpha edges slightly for natural hair/shoulder blending
        alpha_f = np.clip(cv2.GaussianBlur(alpha.astype(np.float32), (7, 7), 0), 0, 255).astype(np.uint8)
        fg_arr = np.dstack([bg_rgb, alpha_f])
        small_w, small_h = width // 3, height // 3
        bg_small = cv2.resize(bg_rgb, (small_w, small_h), interpolation=cv2.INTER_AREA)
        mask_small = cv2.resize((alpha > 60).astype(np.uint8) * 255, (small_w, small_h), interpolation=cv2.INTER_NEAREST)
        kernel = np.ones((15, 15), np.uint8)
        mask_dil = cv2.dilate(mask_small, kernel, iterations=1)
        inpainted_small = cv2.inpaint(bg_small, mask_dil, 9, cv2.INPAINT_TELEA)
        clean_bg = cv2.resize(inpainted_small, (width, height), interpolation=cv2.INTER_CUBIC)
        # Keep untouched outer background pixels razor sharp from original photo
        outer_m = cv2.GaussianBlur(cv2.resize(mask_dil, (width, height)).astype(np.float32) / 255.0, (21, 21), 0)[:, :, None]
        static_bg = np.clip(bg_rgb.astype(np.float32) * (1.0 - outer_m) + clean_bg.astype(np.float32) * outer_m, 0, 255).astype(np.uint8)
        return fg_arr, static_bg
    except Exception:
        return None


def _render_isolated_waist_sway_frame(
    fg_rgba: np.ndarray,
    static_bg_rgb: np.ndarray,
    grid_x: np.ndarray,
    grid_y: np.ndarray,
    norm_y: np.ndarray,
    beat_pos: float,
    kick_v: float,
) -> Image.Image:
    """Applies smooth anatomical S-curve waist-wave (uốn eo), hip sway & shoulder groove ONLY to the human foreground."""
    import cv2

    h, w = fg_rgba.shape[:2]
    # Smooth rhythmic hip & waist wave (strongest at waist/hips y=0.55..0.85, opposite subtle counter-balance at shoulders y=0.22..0.42)
    phase = math.pi * beat_pos
    hip_bell = np.exp(-((norm_y - 0.72) / 0.20) ** 2)
    shoulder_bell = np.exp(-((norm_y - 0.30) / 0.16) ** 2)
    head_bell = np.exp(-((norm_y - 0.16) / 0.12) ** 2)

    amp_hip = w * (0.014 + 0.006 * kick_v)
    amp_sh = w * (0.007 + 0.003 * kick_v)
    amp_y = h * (0.009 * abs(math.sin(phase)) + 0.006 * kick_v)

    dx = (
        amp_hip * math.sin(phase) * hip_bell
        - amp_sh * math.sin(phase - 0.45) * shoulder_bell
        + (w * 0.007) * math.sin(phase + 0.35) * head_bell
    )
    # Upper body bobs down slightly on the beat while bottom anchor stays planted
    upper_weight = np.clip(1.0 - (norm_y - 0.15) / 0.85, 0.0, 1.0)
    dy = amp_y * upper_weight

    map_x = (grid_x - dx[:, None]).astype(np.float32)
    map_y = (grid_y - dy[:, None]).astype(np.float32)
    warped = cv2.remap(fg_rgba, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))

    a = (warped[:, :, 3:4].astype(np.float32)) / 255.0
    comp = warped[:, :, :3].astype(np.float32) * a + static_bg_rgb.astype(np.float32) * (1.0 - a)
    return Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8), mode="RGB")


def render_beat_choreography_video(
    pose_image_paths: list[Path],
    music_wav: Path,
    out_mp4: Path,
    width: int,
    height: int,
    beat_effects: bool = True,
    single_photo_only: bool = False,
    camera_cut_mode: str = "multicam_mv",
    stage_particles: str = "sparkles",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    target_fps: int = 60,
    dance_style_id: str = "uon_eo_mua_tay",
    shop_tag_text: str = "",
    shop_safe_audio: bool = True,
) -> float:
    ffmpeg, _ = ensure_ffmpeg()
    fps_int = 60 if int(target_fps) >= 50 else 30
    kin_style = (
        "dance_soi_dong"
        if any(k in (dance_style_id or "").lower() for k in ("soi_dong", "mua_may", "shuffle", "energetic", "disco"))
        else "dance_uon_eo_mua_tay"
    )

    if camera_cut_mode == "locked_tiktok_static":
        from .limb_kinematics import render_multipose_optical_flow_clip

        beat_data = analyze_music_beats(music_wav, fps=24)
        bpm = float(beat_data["bpm"])
        total_dur = max(3.5, float(beat_data["duration"]))
        raw_video = out_mp4.with_name("dance_visual_only.mp4")
        active_poses = [pose_image_paths[0]] if single_photo_only else list(pose_image_paths)
        if progress_cb:
            progress_cb(
                66,
                f"💃 Đang dựng cử động xương khớp 17 khớp MoveNet ({len(active_poses)} tư thế • {fps_int}fps • {bpm} BPM)...",
            )
        render_multipose_optical_flow_clip(
            pose_paths=active_poses,
            out_mp4=raw_video,
            duration=total_dur,
            width=width,
            height=height,
            fps=fps_int,
            bpm=bpm,
            style=kin_style,
            has_steam=False,
            rec_overlay_rgba=None,
        )
        overlay_png = _make_shop_tag_overlay_png(width, height, shop_tag_text, out_mp4.parent / "shop_tag_ov.png")
        a_filter = (
            "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96"
            if shop_safe_audio
            else "aresample=44100"
        )
        enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
        enc_args = (
            ["-c:v", enc, "-q:v", "74", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
            if enc == "h264_videotoolbox"
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        )
        if overlay_png and overlay_png.exists():
            subprocess.run(
                [
                    ffmpeg, "-y", "-i", str(raw_video), "-t", f"{total_dur:.3f}", "-i", str(music_wav), "-i", str(overlay_png),
                    "-filter_complex", f"[0:v][2:v]overlay=0:0,fps={fps_int},format=yuv420p[vout];[1:a]{a_filter}[aout]",
                    "-map", "[vout]", "-map", "[aout]", *enc_args,
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            )
        else:
            subprocess.run(
                [
                    ffmpeg, "-y", "-i", str(raw_video), "-t", f"{total_dur:.3f}", "-i", str(music_wav),
                    "-filter_complex", f"[1:a]{a_filter}[aout]",
                    "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            )
        raw_video.unlink(missing_ok=True)
        return bpm

    beat_data = analyze_music_beats(music_wav, fps=24)
    fps = 24
    total_frames = beat_data["total_frames"]
    bpm = beat_data["bpm"]
    kick_env = beat_data["kick_env"]
    rms_env = beat_data["rms_env"]

    overscan_w, overscan_h = int(width * 1.20), int(height * 1.20)
    loaded_poses = [_fit_cover(Image.open(p), overscan_w, overscan_h) for p in pose_image_paths]
    if not loaded_poses:
        raise RuntimeError("Không có khung hình nhân vật để dựng video nhảy.")

    raw_video = out_mp4.with_name("dance_visual_only.mp4")
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    cmd = [
        ffmpeg,
        "-y",
        "-nostats",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        enc,
        "-pix_fmt",
        "yuv420p",
    ]
    if enc == "h264_videotoolbox":
        cmd += ["-q:v", "72"]
    else:
        cmd += ["-preset", "veryfast", "-crf", "19"]
    cmd.append(str(raw_video))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    frames_per_beat = max(8.0, (60.0 / bpm) * fps)
    beats_per_pose = 2.0
    n_poses = len(loaded_poses)
    shot_pattern = ["wide", "wide", "medium", "wide", "closeup", "medium"]

    # Precompute isolated real-human foreground & rock-solid static room background when in single-photo static fallback
    iso_layers: Optional[tuple[np.ndarray, np.ndarray]] = None
    iso_gx = iso_gy = iso_ny = None
    if camera_cut_mode == "locked_tiktok_static" and (single_photo_only or n_poses == 1):
        iso_layers = _prepare_static_room_fg_layers(Image.open(pose_image_paths[0]), width, height)
        if iso_layers is not None:
            iso_gx, iso_gy = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
            iso_ny = np.linspace(0.0, 1.0, height, dtype=np.float32)

    for f_idx in range(total_frames):
        beat_pos = f_idx / frames_per_beat
        kick_v = float(kick_env[f_idx])
        rms_v = float(rms_env[f_idx])

        bar_idx = int(beat_pos // 4.0)
        if camera_cut_mode == "locked_tiktok_static":
            cam_shot = "static_tiktok"
        elif camera_cut_mode == "multicam_mv":
            cam_shot = shot_pattern[bar_idx % len(shot_pattern)]
        else:
            cam_shot = "wide"

        if cam_shot == "static_tiktok":
            # 100% locked static room frame (no tilting walls/doors!)
            bw, bh = loaded_poses[0].size
            x0, y0 = max(0, (bw - width) // 2), max(0, (bh - height) // 2)
            if single_photo_only or n_poses == 1:
                if iso_layers is not None and iso_gx is not None and iso_gy is not None and iso_ny is not None:
                    frame = _render_isolated_waist_sway_frame(
                        iso_layers[0], iso_layers[1], iso_gx, iso_gy, iso_ny, beat_pos, kick_v
                    )
                else:
                    pulse = 1.0 - (0.012 * abs(math.sin(math.pi * beat_pos)) + 0.014 * kick_v)
                    cw, ch = width * pulse, height * pulse
                    cx, cy = bw * 0.5, bh * 0.5 + (height * 0.5 - ch * 0.5) * 0.35
                    frame = loaded_poses[0].transform(
                        (width, height),
                        Image.Transform.AFFINE,
                        (cw / width, 0.0, cx - cw * 0.5, 0.0, ch / height, cy - ch * 0.5),
                        resample=Image.Resampling.BICUBIC,
                    )
            else:
                pose_slot = beat_pos / beats_per_pose
                idx_a = int(math.floor(pose_slot)) % n_poses
                idx_b = (idx_a + 1) % n_poses
                frac = pose_slot - math.floor(pose_slot)
                fa = loaded_poses[idx_a].crop((x0, y0, x0 + width, y0 + height))
                if frac < 0.78:
                    frame = fa
                else:
                    alpha = 0.5 - 0.5 * math.cos(math.pi * ((frac - 0.78) / 0.22))
                    fb = loaded_poses[idx_b].crop((x0, y0, x0 + width, y0 + height))
                    frame = Image.blend(fa, fb, alpha)
        elif single_photo_only or n_poses == 1:
            frame = _articulate_groove_warp(loaded_poses[0], width, height, beat_pos, kick_v, cam_shot)
        else:
            pose_slot = beat_pos / beats_per_pose
            idx_a = int(math.floor(pose_slot)) % n_poses
            idx_b = (idx_a + 1) % n_poses
            frac = pose_slot - math.floor(pose_slot)

            if frac < 0.84:
                frame = _articulate_groove_warp(loaded_poses[idx_a], width, height, beat_pos, kick_v, cam_shot)
            else:
                alpha = (frac - 0.84) / 0.16
                alpha = 0.5 - 0.5 * math.cos(math.pi * alpha)
                fa = _articulate_groove_warp(loaded_poses[idx_a], width, height, beat_pos, kick_v, cam_shot)
                fb = _articulate_groove_warp(loaded_poses[idx_b], width, height, beat_pos, kick_v, cam_shot)
                frame = Image.blend(fa, fb, alpha)

        if beat_effects and stage_particles != "none":
            frame = _draw_stage_beat_fx(frame, beat_pos, kick_v, rms_v, f_idx, stage_particles)

        proc.stdin.write(frame.tobytes())

        if progress_cb and f_idx % 24 == 0:
            pct = 62 + int(f_idx * 30 / max(1, total_frames))
            progress_cb(pct, f"Đang dựng MV vũ đạo đa góc máy {bpm} BPM ({int(f_idx * 100 / total_frames)}%)...")

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Lỗi dựng hình nhảy theo nhạc: {err[-300:]}")

    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(raw_video),
            "-i",
            str(music_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    raw_video.unlink(missing_ok=True)
    return bpm


def _compose_preset_identity_prompt(
    preset: dict,
    custom_character_vi: str,
    outfit_vi: str,
    framing_mode: str,
) -> str:
    eff_framing = preset.get("framing", "three_quarter_thigh") if framing_mode == "auto_preset" else framing_mode
    framing_en = (
        "RAW full-body head-to-toe vertical 9:16 photograph including shoes"
        if eff_framing == "full_body_shoes"
        else "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph"
    )
    outfit_en = ""
    if outfit_vi.strip():
        tr_out = _translate_to_en(outfit_vi.strip())
        outfit_en = tr_out if tr_out.lower().startswith("wearing") else f"wearing {tr_out}"

    if custom_character_vi.strip():
        char_en = _translate_to_en(custom_character_vi.strip())
        room_en = preset.get("room_prompt", "standing in a cozy warm Vietnamese apartment room, iPhone 15 Pro natural indoor lighting")
        parts = [f"{framing_en} of {char_en}", "natural realistic human skin pores, expressive eyes"]
        if outfit_en:
            parts.append(outfit_en)
        parts.append(room_en)
        return ", ".join(parts)

    if outfit_en and preset.get("base_person_prompt") and preset.get("room_prompt"):
        base_p = preset["base_person_prompt"]
        if eff_framing == "full_body_shoes":
            base_p = base_p.replace("3/4 thigh-up", "full-body head-to-toe").replace("3/4 upper-thigh-up", "full-body head-to-toe")
        elif eff_framing == "three_quarter_thigh":
            base_p = base_p.replace("full-body head-to-toe", "3/4 thigh-up")
        return f"{base_p}, {outfit_en}, {preset['room_prompt']}"

    ident = preset["identity_prompt"]
    if eff_framing == "full_body_shoes":
        ident = ident.replace("3/4 thigh-up", "full-body head-to-toe").replace("3/4 upper-thigh-up", "full-body head-to-toe")
    elif eff_framing == "three_quarter_thigh":
        ident = ident.replace("full-body head-to-toe", "3/4 thigh-up")
    return ident


def _make_shop_tag_overlay_png(width: int, height: int, shop_tag_text: str, out_png: Path) -> Optional[Path]:
    txt = (shop_tag_text or "").strip()
    if not txt:
        return None
    from PIL import ImageFont

    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    fnt: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        fnt = ImageFont.truetype("/System/Library/Fonts/SFNSRounded.ttf", max(24, int(width * 0.028)))
        fnt.set_variation_by_axes([400, 760])
    except Exception:
        try:
            fnt = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", max(24, int(width * 0.028)))
        except Exception:
            fnt = ImageFont.load_default()
    bb = dr.textbbox((0, 0), txt, font=fnt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    px, py = 22, 12
    x0 = 32
    y0 = int(height * 0.055)
    x1 = x0 + tw + px * 2
    y1 = y0 + th + py * 2
    dr.rounded_rectangle((x0, y0, x1, y1), radius=(y1 - y0) // 2, fill=(15, 23, 42, 172), outline=(255, 255, 255, 110), width=2)
    dr.text((x0 + px, y0 + py - bb[1]), txt, font=fnt, fill=(255, 255, 255, 248))
    ov.save(out_png)
    return out_png


def assemble_realistic_tiktok_dance_mp4(
    raw_clips: list[Path],
    music_wav: Path,
    out_mp4: Path,
    width: int,
    height: int,
    target_dur: float,
    bpm: float,
    shop_tag_text: str = "",
    shop_safe_audio: bool = True,
    target_fps: int = 60,
) -> Path:
    """
    Assembles 1 or more real Wan 2.2 / Kling AI dance clips into a crisp Full-HD 1080x1920 30fps
    TikTok fashion video locked to the music track with seamless forward-reverse phrase looping (0 jump cuts!).
    """
    ffmpeg, ffprobe = ensure_ffmpeg()
    proj_dir = out_mp4.parent

    # 1. Concatenate chained raw clips if > 1
    if len(raw_clips) == 1:
        joined_raw = raw_clips[0]
    else:
        joined_raw = proj_dir / "wan_joined_raw.mp4"
        concat_list = proj_dir / "wan_concat.txt"
        concat_list.write_text("\n".join(f"file '{c.name}'" for c in raw_clips), encoding="utf-8")
        subprocess.run(
            [
                ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                str(joined_raw),
            ],
            cwd=str(proj_dir),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    # Probe raw dance phrase duration
    pr = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(joined_raw)],
        capture_output=True,
        text=True,
    )
    try:
        phrase_dur = max(1.5, float((pr.stdout or "").strip()))
    except Exception:
        phrase_dur = 3.6

    # Gentle BPM rhythmic tempo alignment (0.92x .. 1.08x) so dance groove matches song BPM naturally!
    ideal_speed = max(0.92, min(1.08, (bpm / 120.0) if bpm > 0 else 1.0))
    pts_mul = 1.0 / ideal_speed

    # Build seamless forward + reverse boomerang unit so looping for 10s-30s songs has ZERO jump cut!
    need_boomerang = target_dur > (phrase_dur / ideal_speed + 0.35)
    overlay_png = _make_shop_tag_overlay_png(width, height, shop_tag_text, proj_dir / "shop_tag_ov.png")

    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = ["-c:v", enc, "-b:v", "9M", "-pix_fmt", "yuv420p", "-tag:v", "avc1"] if enc == "h264_videotoolbox" else ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]

    fps_int = 60 if int(target_fps) >= 50 else 30
    fps_flt = f"minterpolate=fps={fps_int}:mi_mode=blend" if fps_int == 60 else "fps=30"
    unit_mp4 = proj_dir / "wan_boomerang_unit.mp4"
    if need_boomerang:
        # Trim 1 frame at turnaround so motion never pauses at peak
        fc_unit = (
            f"[0:v]setpts={pts_mul:.4f}*PTS,{fps_flt},scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},unsharp=5:5:0.45:3:3:0.0,split=2[vf][vr0];"
            f"[vr0]trim=start_frame=1,reverse,setpts=PTS-STARTPTS[vr];"
            f"[vf][vr]concat=n=2:v=1:a=0,format=yuv420p[vunit]"
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(joined_raw),
                "-filter_complex", fc_unit, "-map", "[vunit]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                str(unit_mp4),
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        loop_input = ["-stream_loop", "-1", "-t", f"{target_dur:.3f}", "-i", str(unit_mp4)]
        base_v_chain = f"[0:v]fps={fps_int}"
    else:
        loop_input = ["-t", f"{target_dur:.3f}", "-i", str(joined_raw)]
        base_v_chain = (
            f"[0:v]setpts={pts_mul:.4f}*PTS,{fps_flt},scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},unsharp=5:5:0.45:3:3:0.0"
        )

    a_filter = (
        "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96"
        if shop_safe_audio
        else "aresample=44100"
    )

    if overlay_png and overlay_png.exists():
        fc_final = f"{base_v_chain}[vb];[vb][2:v]overlay=0:0,format=yuv420p[vout];[1:a]{a_filter}[aout]"
        cmd = [
            ffmpeg, "-y",
            *loop_input,
            "-t", f"{target_dur:.3f}", "-i", str(music_wav),
            "-i", str(overlay_png),
            "-filter_complex", fc_final,
            "-map", "[vout]", "-map", "[aout]",
            *enc_args,
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ]
    else:
        fc_final = f"{base_v_chain},format=yuv420p[vout];[1:a]{a_filter}[aout]"
        cmd = [
            ffmpeg, "-y",
            *loop_input,
            "-t", f"{target_dur:.3f}", "-i", str(music_wav),
            "-filter_complex", fc_final,
            "-map", "[vout]", "-map", "[aout]",
            *enc_args,
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ]

    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    unit_mp4.unlink(missing_ok=True)
    return out_mp4


def render_hypercut_60fps_fashion_video(
    pose_image_paths: list[Path],
    music_wav: Path,
    out_mp4: Path,
    width: int,
    height: int,
    cut_mode: str = "hypercut_1s_lookbook",
    target_fps: int = 60,
    shop_tag_text: str = "",
    shop_safe_audio: bool = True,
    seed: int = 2026,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    dance_style_id: str = "uon_eo_mua_tay",
) -> tuple[float, int]:
    """
    Renders a rapid-fire 0.6s-1.0s multi-angle 60fps fashion lookbook & dance montage synced to music beats,
    combining 3D foreground/background binocular depth parallax, physiological iPhone handheld IMU drift,
    articulated waist/shoulder/head groove, and 50ms beat-whip shutter motion blur!
    """
    from .hypercut_engine import render_lifelike_60fps_human_shot

    ffmpeg, _ = ensure_ffmpeg()
    proj_dir = out_mp4.parent.resolve()
    fps_int = 60 if int(target_fps) >= 50 else 30
    beat_data = analyze_music_beats(music_wav, fps=24)
    bpm = float(beat_data["bpm"])
    total_dur = max(4.0, float(beat_data["duration"]))
    beat_sec = 60.0 / max(75.0, min(170.0, bpm))

    if cut_mode == "hypercut_beat_0_6s":
        shot_target = max(0.50, min(0.78, beat_sec))
    else:
        shot_target = max(0.85, min(1.12, beat_sec * 2.0))

    n_shots = max(6, min(90, int(round(total_dur / shot_target))))
    base_dur = total_dur / n_shots
    framing_cycle = ["wide_24mm", "action_macro_50mm", "face_reaction_85mm", "medium_35mm"]

    from concurrent.futures import ThreadPoolExecutor

    kin_style = (
        "dance_soi_dong"
        if any(k in (dance_style_id or "").lower() for k in ("soi_dong", "mua_may", "shuffle", "energetic", "disco"))
        else "dance_uon_eo_mua_tay"
    )
    if progress_cb:
        progress_cb(62, f"⚡ Đang dựng đa nhân {n_shots} cảnh ({shot_target:.2f}s/cảnh • {fps_int}fps xương khớp MoveNet)...")

    def _render_hc_shot(si: int) -> Path:
        src_img = pose_image_paths[si % len(pose_image_paths)]
        framing = framing_cycle[si % len(framing_cycle)]
        clip_p = proj_dir / f"hc_fash_{si + 1:03d}.mp4"
        render_lifelike_60fps_human_shot(
            image_path=src_img,
            out_mp4=clip_p,
            duration=base_dur,
            width=width,
            height=height,
            fps=fps_int,
            framing=framing,
            has_steam=False,
            whip_entry=(si > 0),
            rec_overlay_rgba=None,
            seed=seed + si * 13,
            motion_style=kin_style,
            bpm=bpm,
        )
        return clip_p

    with ThreadPoolExecutor(max_workers=min(3, max(1, n_shots))) as ex:
        shot_clips = list(ex.map(_render_hc_shot, range(n_shots)))

    concat_txt = proj_dir / "hc_fash_concat.txt"
    concat_txt.write_text("\n".join(f"file '{c.name}'" for c in shot_clips), encoding="utf-8")
    vid_only = proj_dir / "hc_fash_vid.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "copy", str(vid_only)],
        cwd=str(proj_dir),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    overlay_png = _make_shop_tag_overlay_png(width, height, shop_tag_text, proj_dir / "shop_tag_ov.png")
    a_filter = (
        "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96"
        if shop_safe_audio
        else "aresample=44100"
    )
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    enc_args = (
        ["-c:v", enc, "-q:v", "74", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )

    if overlay_png and overlay_png.exists():
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(vid_only), "-t", f"{total_dur:.3f}", "-i", str(music_wav), "-i", str(overlay_png),
                "-filter_complex", f"[0:v][2:v]overlay=0:0,fps={fps_int},format=yuv420p[vout];[1:a]{a_filter}[aout]",
                "-map", "[vout]", "-map", "[aout]", *enc_args,
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
            ],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    else:
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(vid_only), "-t", f"{total_dur:.3f}", "-i", str(music_wav),
                "-filter_complex", f"[1:a]{a_filter}[aout]",
                "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
            ],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    return bpm, n_shots


async def prepare_fashion_model_portrait(
    req: DanceGenerateRequest,
    proj_dir: Path,
    width: int,
    height: int,
    uploaded_photo: Optional[Path] = None,
    uploaded_garment: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[Path, list[str], str]:
    """
    Step 1 of the TikTok Fashion Dance Pipeline:
    1) Reuses precomputed dressed model if provided, OR uses uploaded model photo, OR generates a photorealistic
       9:16 model in one of the 7 TikTok Shop rooms/studios.
    2) If `uploaded_garment` (a photo of the real shirt/dress/set the user wants to sell) is provided, runs
       AI Virtual Try-On to dress the photorealistic model in that EXACT clothing product!
    Returns `(final_model_jpg, preview_filenames, vton_engine_used)`.
    """
    preview_files: list[str] = []
    preset = next((p for p in DANCER_PRESETS if p["id"] == req.preset_id), DANCER_PRESETS[0])
    style_meta = next((s for s in DANCE_STYLES if s["id"] == req.dance_style_id), DANCE_STYLES[0])
    poses_list: list[str] = style_meta["poses"]

    # Case A: Reuse already-approved Virtual Try-On portrait across multiple songs!
    if req.precomputed_model_path.strip():
        pre_p = Path(req.precomputed_model_path.strip()).expanduser().resolve()
        if pre_p.exists():
            dest = proj_dir / "pose_01.jpg"
            _fit_cover(Image.open(pre_p), width, height).save(dest, format="JPEG", quality=94)
            preview_files.append(dest.name)
            return dest, preview_files, "Ảnh mẫu đã mặc đồ sẵn"

    # Case B: Base model image (uploaded model photo OR photorealistic Flux generation)
    base_model_path = proj_dir / ("model_base.jpg" if (uploaded_garment and uploaded_garment.exists()) else "pose_01.jpg")
    if uploaded_photo and uploaded_photo.exists():
        _fit_cover(Image.open(uploaded_photo), width, height).save(base_model_path, format="JPEG", quality=94)
    else:
        if progress_cb:
            progress_cb(16, "📷 AI đang chụp người mẫu người thật 100% (Z-Image Realism • không da nhựa, không xoá phông ảo)...")
        identity_p = await asyncio.to_thread(
            _compose_preset_identity_prompt,
            preset,
            req.custom_character_prompt,
            req.outfit_prompt,
            req.framing_mode,
        )
        has_garment_file = bool(uploaded_garment and uploaded_garment.exists())
        has_custom_override = bool(
            req.custom_character_prompt.strip()
            or (req.outfit_prompt.strip() and not has_garment_file)
            or int(req.seed) != 2026
        )
        await asyncio.to_thread(
            fetch_photorealistic_image,
            f"{identity_p}, standing naturally facing the smartphone camera with relaxed arms and soft natural human expression, full outfit clearly visible",
            base_model_path,
            width,
            height,
            req.seed,
            req.hf_token,
            preset["id"],
            not has_custom_override,
        )
    preview_files.append(base_model_path.name)

    # Case C: Apply Real AI Virtual Try-On if shop owner uploaded a clothing product photo!
    vton_used = ""
    if uploaded_garment and uploaded_garment.exists():
        garm_copy = proj_dir / "shop_garment.jpg"
        _fit_cover(Image.open(uploaded_garment), 768, 1024).save(garm_copy, format="JPEG", quality=94)
        preview_files.append(garm_copy.name)
        if progress_cb:
            progress_cb(28, "👗 AI đang mặc bộ quần áo sản phẩm thật của bạn lên người mẫu (Virtual Try-On)...")
        garment_desc_en = ""
        if req.outfit_prompt.strip():
            garment_desc_en = await asyncio.to_thread(_translate_to_en, req.outfit_prompt.strip())
        dressed_path = proj_dir / "pose_01.jpg"
        _, vton_used = await asyncio.to_thread(
            apply_virtual_tryon_garment,
            base_model_path,
            garm_copy,
            dressed_path,
            width,
            height,
            req.garment_category,
            garment_desc_en or "fashionable outfit",
            req.seed,
            req.hf_token,
            req.muse_api_key,
        )
        # Put final dressed model FIRST in gallery so thumbnail & preview highlight the dressed result
        preview_files.insert(0, dressed_path.name)
        return dressed_path, preview_files, vton_used

    return base_model_path, preview_files, vton_used


async def create_female_dance_video(
    req: DanceGenerateRequest,
    proj_dir: Path,
    uploaded_photo: Optional[Path] = None,
    uploaded_music: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    uploaded_garment: Optional[Path] = None,
    uploaded_driving_video: Optional[Path] = None,
) -> dict:
    width, height = target_dimensions(req.aspect_ratio)

    music_wav = proj_dir / "dance_music.wav"
    if uploaded_music and uploaded_music.exists():
        if progress_cb:
            progress_cb(8, "Đang xử lý tệp nhạc tải lên & phân tích nhịp trống...")
        _, actual_dur = await asyncio.to_thread(
            prepare_uploaded_music, uploaded_music, music_wav, req.duration_seconds
        )
    elif req.music_url.strip():
        if progress_cb:
            progress_cb(8, "Đang rút nhạc gốc trực tiếp từ đường dẫn TikTok / YouTube / Bilibili...")
        _, actual_dur = await asyncio.to_thread(
            download_music_from_url, req.music_url.strip(), proj_dir, req.duration_seconds
        )
    else:
        if progress_cb:
            progress_cb(8, "Đang hoà âm bản nhạc nhảy bắt trend & phân tích nhịp Bass...")
        beat_meta = next((b for b in BUILTIN_BEATS if b["id"] == req.builtin_beat_id), BUILTIN_BEATS[0])
        await asyncio.to_thread(
            synthesize_dance_music,
            music_wav,
            req.duration_seconds,
            int(beat_meta["bpm"]),
            str(beat_meta["style"]),
        )
        actual_dur = req.duration_seconds

    beat_info = await asyncio.to_thread(analyze_music_beats, music_wav, 24)
    bpm = float(beat_info["bpm"])

    preset = next((p for p in DANCER_PRESETS if p["id"] == req.preset_id), DANCER_PRESETS[0])
    identity = await asyncio.to_thread(
        _compose_preset_identity_prompt,
        preset,
        req.custom_character_prompt,
        req.outfit_prompt,
        req.framing_mode,
    )

    style_meta = next((s for s in DANCE_STYLES if s["id"] == req.dance_style_id), DANCE_STYLES[0])
    poses_list: list[str] = style_meta["poses"]
    wan_p1 = style_meta.get(
        "wan_prompt_1",
        "The model performs an upbeat rhythmic TikTok fashion dance in place, gentle hip sway and graceful hand gestures, natural smile, realistic fabric movement, static locked-off camera.",
    )
    wan_p2 = style_meta.get("wan_prompt_2", wan_p1)

    fallback_single_groove = False

    user_had_custom_photo = bool(
        (uploaded_photo and uploaded_photo.exists())
        or (uploaded_garment and uploaded_garment.exists())
        or req.precomputed_model_path.strip()
        or req.custom_character_prompt.strip()
        or req.outfit_prompt.strip()
    )

    def _apply_optional_conversion_pill(target_mp4: Path, fps_v: int) -> None:
        if req.conversion_pill_style == "none":
            return
        from .tiktok_viral_formats import make_fashion_conversion_overlay_rgba

        ov_arr = make_fashion_conversion_overlay_rgba(
            width, height, req.conversion_pill_style, req.hook_headline_vi, req.model_size_badge
        )
        if ov_arr is None:
            return
        pill_png = proj_dir / "tt_conv_pill.png"
        Image.fromarray(ov_arr, mode="RGBA").save(pill_png)
        tmp_mp4 = proj_dir / "tt_conv_out.mp4"
        ffmpeg_bin, _ = ensure_ffmpeg()
        enc_c = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
        enc_a = (
            ["-c:v", enc_c, "-q:v", "74", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
            if enc_c == "h264_videotoolbox"
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        )
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-nostats", "-loglevel", "error",
                "-i", str(target_mp4), "-i", str(pill_png),
                "-filter_complex", f"[0:v][1:v]overlay=0:0,fps={fps_v},format=yuv420p[vout]",
                "-map", "[vout]", "-map", "0:a?", *enc_a, "-c:a", "copy", "-movflags", "+faststart", str(tmp_mp4),
            ],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        tmp_mp4.replace(target_mp4)

    # =========================================================================
    # MODE 0 (VIRAL TIKTOK FORMATS v10.0): BEAT-DROP TRANSFORM / 50-50 SPLIT / MULTI-SET HAUL
    # =========================================================================
    if req.tiktok_format in ("beat_drop_transform", "split_50_50_compare", "tryon_set1_set2_haul"):
        from .tiktok_viral_formats import (
            make_fashion_conversion_overlay_rgba,
            render_beat_drop_transformation_video,
            render_split_50_50_compare_video,
        )
        from .hypercut_engine import render_lifelike_60fps_human_shot

        hc_dir = BASE_DIR / "static" / "realistic_hypercut"
        fps_v = 60 if int(req.target_fps) >= 50 else 30
        out_mp4 = proj_dir / "output.mp4"
        v_previews: list[str] = []

        before_src = hc_dir / "tt_trans_before_home.jpg"
        if uploaded_photo and uploaded_photo.exists() and uploaded_garment and uploaded_garment.exists():
            dressed_img, v_previews, vton_lbl = await prepare_fashion_model_portrait(
                req=req, proj_dir=proj_dir, width=width, height=height,
                uploaded_photo=uploaded_photo, uploaded_garment=uploaded_garment, progress_cb=progress_cb,
            )
            before_src = proj_dir / "model_base.jpg" if (proj_dir / "model_base.jpg").exists() else uploaded_photo
            after_srcs = [dressed_img]
        elif user_had_custom_photo:
            dressed_img, v_previews, vton_lbl = await prepare_fashion_model_portrait(
                req=req, proj_dir=proj_dir, width=width, height=height,
                uploaded_photo=uploaded_photo, uploaded_garment=uploaded_garment, progress_cb=progress_cb,
            )
            after_srcs = [dressed_img]
        else:
            vton_lbl = ""
            if preset["id"] == "tt_vanity_fitcheck_crop":
                after_srcs = [hc_dir / "tt_mirror_fitcheck_01.jpg", hc_dir / "tt_mirror_fitcheck_02.jpg"]
            elif preset["id"] == "tt_cardigan_bedroom":
                after_srcs = [hc_dir / "seq_dance_02.jpg", hc_dir / "seq_dance_03.jpg", hc_dir / "seq_dance_04.jpg"]
            else:
                after_srcs = [hc_dir / "tt_trans_after_glam_01.jpg", hc_dir / "tt_trans_after_glam_02.jpg"]

        before_fit = proj_dir / "pose_before.jpg"
        _fit_cover(Image.open(before_src), width, height).save(before_fit, format="JPEG", quality=93)
        if before_fit.name not in v_previews:
            v_previews.append(before_fit.name)
        after_fits: list[Path] = []
        for idx_a, ap in enumerate(after_srcs, start=1):
            if ap.exists():
                af = proj_dir / f"pose_after_{idx_a:02d}.jpg"
                _fit_cover(Image.open(ap), width, height).save(af, format="JPEG", quality=93)
                after_fits.append(af)
                if af.name not in v_previews:
                    v_previews.append(af.name)

        if req.tiktok_format == "beat_drop_transform":
            if progress_cb:
                progress_cb(62, f"✨ Đang dựng Biến Hình Đập Nhịp Beat-Drop ({fps_v}fps • {bpm} BPM)...")
            await asyncio.to_thread(
                render_beat_drop_transformation_video,
                before_fit, after_fits or [before_fit], music_wav, out_mp4,
                width, height, fps_v, bpm,
                req.conversion_pill_style, req.hook_headline_vi, req.model_size_badge, req.shop_safe_audio,
            )
            eng_lbl = f"TikTok Biến Hình Beat-Drop {fps_v}fps (MoveNet 17-Khớp{' + ' + vton_lbl if vton_lbl else ''})"
        elif req.tiktok_format == "split_50_50_compare":
            if progress_cb:
                progress_cb(62, f"⚖️ Đang dựng So Kè Đôi 50/50 Trước & Sau ({fps_v}fps • {bpm} BPM)...")
            await asyncio.to_thread(
                render_split_50_50_compare_video,
                before_fit, (after_fits[0] if after_fits else before_fit), music_wav, out_mp4,
                width, height, fps_v, bpm,
                req.hook_headline_vi, req.model_size_badge, req.shop_safe_audio,
            )
            eng_lbl = f"TikTok So Kè 50/50 Song Song {fps_v}fps (MoveNet 17-Khớp)"
        else:
            # tryon_set1_set2_haul: Multi-Set Try-On Haul (Set 1 -> Set 2 -> Set 3) with CapCut sparkle badges!
            if progress_cb:
                progress_cb(62, f"🛍️ Đang dựng Haul Thử Đồ Đa Set (Set 1 → Set 2 → Set 3 • {fps_v}fps)...")
            haul_sets = (
                after_fits
                if user_had_custom_photo and len(after_fits) >= 1
                else [
                    p for p in [
                        hc_dir / "seq_dance_02.jpg",
                        hc_dir / "tt_mirror_fitcheck_02.jpg",
                        hc_dir / "tt_trans_after_glam_02.jpg",
                    ] if p.exists()
                ]
            )
            v_previews = []
            for idx_h, hp in enumerate(haul_sets, start=1):
                dst_h = proj_dir / f"haul_set_{idx_h:02d}.jpg"
                _fit_cover(Image.open(hp), width, height).save(dst_h, format="JPEG", quality=93)
                v_previews.append(dst_h.name)
            n_shots = max(6, int(round(actual_dur / 1.15)))
            sub_dur = actual_dur / n_shots
            haul_clips: list[Path] = []
            for si in range(n_shots):
                set_no = ((si * len(haul_sets)) // n_shots) % len(haul_sets)
                ov_set = make_fashion_conversion_overlay_rgba(
                    width, height,
                    req.conversion_pill_style if req.conversion_pill_style != "none" else "comic_set_sparkle",
                    hook_text=req.hook_headline_vi,
                    size_badge_text=req.model_size_badge,
                    set_label=f"Set {set_no + 1} ✨",
                )
                c_p = proj_dir / f"haul_clip_{si + 1:02d}.mp4"
                frm = ["wide_24mm", "medium_35mm", "face_reaction_85mm"][si % 3]
                await asyncio.to_thread(
                    render_lifelike_60fps_human_shot,
                    haul_sets[set_no], c_p, sub_dur, width, height, fps_v,
                    frm, False, si > 0, ov_set, req.seed + si * 11, "dance_soi_dong", bpm,
                )
                haul_clips.append(c_p)
            ffmpeg_bin, _ = ensure_ffmpeg()
            ct = proj_dir / "haul_concat.txt"
            ct.write_text("\n".join(f"file '{c.name}'" for c in haul_clips), encoding="utf-8")
            vo = proj_dir / "haul_vo.mp4"
            await asyncio.to_thread(
                subprocess.run,
                [ffmpeg_bin, "-y", "-nostats", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(ct), "-c:v", "copy", str(vo)],
                cwd=str(proj_dir), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            af = "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96" if req.shop_safe_audio else "aresample=44100"
            await asyncio.to_thread(
                subprocess.run,
                [
                    ffmpeg_bin, "-y", "-nostats", "-loglevel", "error",
                    "-i", str(vo), "-t", f"{actual_dur:.3f}", "-i", str(music_wav),
                    "-filter_complex", f"[1:a]{af}[aout]", "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
                ],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            eng_lbl = f"TikTok Haul Thử Đồ Đa Set {fps_v}fps ({len(haul_sets)} Set • MoveNet 17-Khớp)"

        thumb_src = after_fits[0] if after_fits else before_fit
        thumb = await asyncio.to_thread(
            generate_viral_thumbnail, thumb_src, proj_dir / "thumbnail.jpg",
            req.hook_headline_vi.strip() or req.title, f"TIKTOK TREND • {bpm} BPM", width, height,
        )
        return {
            "output_mp4": out_mp4,
            "thumbnail": thumb.name,
            "preview_images": v_previews,
            "bpm": bpm,
            "shop_caption_pack": build_tiktok_shop_caption_pack(req, bpm),
            "is_real_motion": True,
            "motion_engine_used": eng_lbl,
            "motion_warning": None,
        }

    has_cloud_gpu_key = any(motion_capabilities(req.hf_token, req.muse_api_key, req.gemini_api_key).values())
    skip_anon_cloud_wait = (
        req.speed_mode == "turbo"
        and req.motion_mode == "wan22_realistic_dance"
        and not has_cloud_gpu_key
        and not req.require_real_motion
    )
    # =========================================================================
    # MODE 1 (NEW DEFAULT): REALISTIC WAN 2.2 / VIGGLE MOTION-CLONE / KLING DANCE
    # =========================================================================
    if (not skip_anon_cloud_wait) and req.motion_mode in ("wan22_realistic_dance", "viggle_motion_clone", "kling_fal_cloud"):
        ref_img, preview_files, vton_used = await prepare_fashion_model_portrait(
            req=req,
            proj_dir=proj_dir,
            width=width,
            height=height,
            uploaded_photo=uploaded_photo,
            uploaded_garment=uploaded_garment,
            progress_cb=progress_cb,
        )

        raw_clips: list[Path] = []
        engine_used = ""

        if req.motion_mode == "viggle_motion_clone":
            drv_vid: Optional[Path] = uploaded_driving_video if (uploaded_driving_video and uploaded_driving_video.exists()) else None
            drv_url = (req.driving_dance_url or req.music_url or preset.get("ref_tiktok_url") or "").strip()
            if drv_vid is None and drv_url:
                if progress_cb:
                    progress_cb(36, "🕺 Đang tải video vũ đạo TikTok mẫu để sao chép chuẩn 100% động tác nhảy...")
                try:
                    drv_vid = await asyncio.to_thread(download_reference_dance_video, drv_url, proj_dir, actual_dur)
                except Exception:
                    drv_vid = None
            if drv_vid and drv_vid.exists():
                if progress_cb:
                    progress_cb(48, "🕺 Viggle AI đang ghép người mẫu mặc đồ shop nhảy theo đúng 100% động tác video mẫu...")
                try:
                    c_vig = proj_dir / "viggle_clone_01.mp4"
                    _, engine_used = await asyncio.to_thread(
                        generate_viggle_remake_dance_clip,
                        drv_vid,
                        ref_img,
                        "Swap the person with @1 keeping exact clothing, face and natural lighting while matching every dance movement.",
                        c_vig,
                        req.seed,
                        req.hf_token,
                    )
                    raw_clips.append(c_vig)
                except Exception:
                    pass

        if req.motion_mode == "kling_fal_cloud":
            if progress_cb:
                progress_cb(45, "🔥 Kling AI / Wan Cloud đang dựng chuyển động nhảy thật (múa tay • uốn eo) của người mẫu...")
            c1 = proj_dir / "kling_clip_01.mp4"
            _, engine_used = await animate_real_human_clip(
                image_path=ref_img,
                motion_prompt=wan_p1,
                out_mp4=c1,
                duration_sec=min(5.0, max(3.5, actual_dur)),
                seed=req.seed,
                hf_token=req.hf_token,
                fal_key=req.muse_api_key,
                gemini_key=req.gemini_api_key,
                preferred="kling",
                aspect_ratio=req.aspect_ratio,
            )
            raw_clips.append(c1)
        elif not raw_clips:
            if progress_cb:
                progress_cb(40, "💃 Động cơ Chuyển Động Thật (Kling / Veo 3 / Wan 2.2) đang tạo múa tay, uốn eo, lắc hông & độ rũ vải thật...")
            try:
                clip1_dur = min(5.0, max(3.5, actual_dur))
                c1 = proj_dir / "wan_dance_01.mp4"
                _, engine_used = await animate_real_human_clip(
                    image_path=ref_img,
                    motion_prompt=wan_p1,
                    out_mp4=c1,
                    duration_sec=clip1_dur,
                    seed=req.seed,
                    hf_token=req.hf_token,
                    fal_key=req.muse_api_key,
                    gemini_key=req.gemini_api_key,
                    preferred="auto",
                    aspect_ratio=req.aspect_ratio,
                )
                raw_clips.append(c1)

                # If song >= 7.0s, chain a 2nd seamless dance phrase from the exact last frame of Clip 1!
                if actual_dur >= 7.0:
                    if progress_cb:
                        progress_cb(68, f"💃 Đã xong tổ hợp nhảy #1 ({engine_used})! Đang nối liền mạch tổ hợp động tác #2...")
                    try:
                        last_f = await asyncio.to_thread(extract_last_frame, c1, proj_dir / "wan_last_01.jpg")
                        c2 = proj_dir / "wan_dance_02.mp4"
                        await animate_real_human_clip(
                            image_path=last_f,
                            motion_prompt=wan_p2,
                            out_mp4=c2,
                            duration_sec=4.0,
                            seed=req.seed + 7,
                            hf_token=req.hf_token,
                            fal_key=req.muse_api_key,
                            gemini_key=req.gemini_api_key,
                            preferred="auto",
                            aspect_ratio=req.aspect_ratio,
                        )
                        raw_clips.append(c2)
                    except Exception:
                        # Clip 1 succeeded; graceful boomerang loop on Clip 1 if quota hit on Clip 2!
                        pass
            except Exception:
                if req.require_real_motion:
                    raise RuntimeError(NO_MOTION_WARNING)
                if progress_cb:
                    progress_cb(55, "⚡ GPU đám mây miễn phí đang hết lượt ẩn danh — chuyển sang tách nền phòng tĩnh + lắc eo/vai tự nhiên (dán HF Token miễn phí hoặc Fal Key để có múa tay 3D 100%)...")

        if raw_clips:
            if progress_cb:
                progress_cb(86, f"🎵 Đang khớp nhịp nhạc {bpm} BPM, nâng nét Full HD 1080×1920 30fps & xuất MP4...")
            out_mp4 = proj_dir / "output.mp4"
            await asyncio.to_thread(
                assemble_realistic_tiktok_dance_mp4,
                raw_clips,
                music_wav,
                out_mp4,
                width,
                height,
                actual_dur,
                bpm,
                req.shop_tag_text,
                req.shop_safe_audio,
                req.target_fps,
            )
            thumb = await asyncio.to_thread(
                generate_viral_thumbnail,
                ref_img,
                proj_dir / "thumbnail.jpg",
                req.song_banner_text.strip() or req.title,
                f"SHOP AI • {bpm} BPM",
                width,
                height,
            )
            return {
                "output_mp4": out_mp4,
                "thumbnail": thumb.name,
                "preview_images": preview_files,
                "bpm": bpm,
                "engine_used": f"{engine_used}{' + ' + vton_used if vton_used else ''}",
                "shop_caption_pack": build_tiktok_shop_caption_pack(req, bpm),
                "is_real_motion": True,
                "motion_engine_used": engine_used,
                "motion_warning": None,
            }
        # If raw_clips remained empty due to ZeroGPU anonymous cooldown, fall through smoothly to static-locked multi-pose using ref_img!
        # Keep the exact dressed model (never regenerate new poses that would lose the shop garment!)
        uploaded_photo = ref_img
        fallback_single_groove = True

    preview_files = []
    pose_paths: list[Path] = []

    if req.motion_mode == "veo3_dance":
        ref_img = uploaded_photo if (uploaded_photo and uploaded_photo.exists()) else (proj_dir / "pose_01.jpg")
        if not ref_img.exists():
            if progress_cb:
                progress_cb(18, "Đang tạo ảnh mẫu nhân vật nữ giống thật cho Veo 3...")
            await asyncio.to_thread(
                fetch_photorealistic_image,
                f"{identity}, standing naturally facing camera with relaxed arms and soft natural expression",
                ref_img,
                width,
                height,
                req.seed,
                req.hf_token,
                preset["id"],
            )
        preview_files.append(ref_img.name)

        n_clips = max(1, int(math.ceil(actual_dur / 6.0)))
        veo_clips: list[Path] = []
        cur_frame = ref_img
        for ci in range(n_clips):
            if progress_cb:
                progress_cb(25 + int(ci * 55 / n_clips), f"Google Veo 3 đang tạo đoạn nhảy #{ci + 1}/{n_clips}...")
            c_out = proj_dir / f"veo_dance_{ci + 1:02d}.mp4"
            dance_p = (
                f"{identity}. {poses_list[ci % len(poses_list)]}. "
                f"Smooth realistic dance choreography in rhythm to upbeat music, fluid full-body dance movement, 24fps."
            )
            await generate_veo3_clip(
                prompt=dance_p,
                out_mp4=c_out,
                api_key=req.gemini_api_key or "",
                veo_model=req.veo_model,
                aspect_ratio=req.aspect_ratio,
                init_image_path=cur_frame,
            )
            veo_clips.append(c_out)
            cur_frame = extract_last_frame(c_out, proj_dir / f"veo_last_{ci + 1:02d}.png")

        ffmpeg, _ = ensure_ffmpeg()
        concat_txt = proj_dir / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{c.name}'" for c in veo_clips), encoding="utf-8")
        out_mp4 = proj_dir / "output.mp4"
        await asyncio.to_thread(
            subprocess.run,
            [
                ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-i", str(music_wav), "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(out_mp4),
            ],
            cwd=str(proj_dir), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        thumb = await asyncio.to_thread(generate_viral_thumbnail, ref_img, proj_dir / "thumbnail.jpg", req.title, "AI DANCE MV", width, height)
        beat_info = await asyncio.to_thread(analyze_music_beats, music_wav, 24)
        return {"output_mp4": out_mp4, "thumbnail": thumb.name, "preview_images": preview_files, "bpm": beat_info["bpm"]}

    if req.motion_mode == "musepose_cloud":
        ref_img = uploaded_photo if (uploaded_photo and uploaded_photo.exists()) else (proj_dir / "pose_01.jpg")
        if not ref_img.exists():
            await asyncio.to_thread(
                fetch_photorealistic_image,
                f"{identity}, standing naturally facing camera with relaxed arms and soft natural expression",
                ref_img,
                width,
                height,
                req.seed,
                req.hf_token,
                preset["id"],
            )
        preview_files.append(ref_img.name)
        raw_muse = proj_dir / "muse_raw.mp4"
        await generate_muse_cloud_clip(
            prompt=f"{identity}, realistic full-body rhythmic dance performance",
            out_mp4=raw_muse,
            provider="fal",
            api_key=req.muse_api_key or "",
            endpoint="fal-ai/wan-i2v",
            ref_image_path=ref_img,
            driving_video_url=req.muse_driving_video_url,
        )
        ffmpeg, _ = ensure_ffmpeg()
        out_mp4 = proj_dir / "output.mp4"
        await asyncio.to_thread(
            subprocess.run,
            [
                ffmpeg, "-y", "-stream_loop", "-1", "-i", str(raw_muse), "-i", str(music_wav),
                "-map", "0:v:0", "-map", "1:a:0", "-t", f"{actual_dur:.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-movflags", "+faststart", str(out_mp4),
            ],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        thumb = await asyncio.to_thread(generate_viral_thumbnail, ref_img, proj_dir / "thumbnail.jpg", req.title, "MUSE DANCE", width, height)
        beat_info = await asyncio.to_thread(analyze_music_beats, music_wav, 24)
        return {"output_mp4": out_mp4, "thumbnail": thumb.name, "preview_images": preview_files, "bpm": beat_info["bpm"]}

    # Instant 100% Free Photorealistic Limb-Kinematics & Multi-Pose Choreography Modes
    hc_seq_dir = BASE_DIR / "static" / "realistic_hypercut"
    preset_multipose_map = {
        "tt_cardigan_bedroom": (
            ["seq_dance_full_01.jpg", "seq_dance_full_02.jpg", "seq_dance_full_03.jpg"]
            if req.framing_mode == "full_body_shoes"
            else ["seq_dance_01.jpg", "seq_dance_02.jpg", "seq_dance_03.jpg", "seq_dance_04.jpg"]
        ),
        "tt_beatdrop_glam_red": ["tt_trans_after_glam_01.jpg", "tt_trans_after_glam_02.jpg"],
        "tt_vanity_fitcheck_crop": ["tt_mirror_fitcheck_01.jpg", "tt_mirror_fitcheck_02.jpg"],
    }
    use_bundled_multipose = (not user_had_custom_photo) and (preset["id"] in preset_multipose_map)

    if use_bundled_multipose:
        seq_names = preset_multipose_map[preset["id"]]
        seq_candidates = [hc_seq_dir / nm for nm in seq_names if (hc_seq_dir / nm).exists()]
        if len(seq_candidates) >= 2:
            for idx_s, sp in enumerate(seq_candidates, start=1):
                dst_p = proj_dir / f"pose_{idx_s:02d}.jpg"
                _fit_cover(Image.open(sp), width, height).save(dst_p, format="JPEG", quality=93)
                pose_paths.append(dst_p)
                preview_files.append(dst_p.name)

    if not pose_paths and uploaded_photo and uploaded_photo.exists():
        fitted_path = proj_dir / "pose_01.jpg"
        img = _fit_cover(Image.open(uploaded_photo), width, height)
        img.save(fitted_path, quality=93)
        pose_paths.append(fitted_path)
        preview_files.append(fitted_path.name)

    if not pose_paths and (req.motion_mode == "single_photo_groove" or fallback_single_groove):
        if progress_cb:
            progress_cb(25, "AI đang chụp ảnh chân dung toàn thân nhân vật nữ siêu thực...")
        p1 = proj_dir / "pose_01.jpg"
        await asyncio.to_thread(
            fetch_photorealistic_image,
            f"{identity}, standing naturally facing camera with relaxed arms and soft natural expression",
            p1,
            width,
            height,
            req.seed,
            req.hf_token,
            preset["id"],
        )
        pose_paths.append(p1)
        preview_files.append(p1.name)
    elif not pose_paths:
        selected_poses = poses_list[:2]
        if progress_cb:
            progress_cb(20, "AI đang tạo bộ động tác vũ đạo & góc máy MV chân thực của nhân vật nữ...")

        def _gen_two_poses() -> list[Path]:
            p_a = fetch_photorealistic_image(
                f"{identity}, {selected_poses[0]}, consistent real human face and identical outfit",
                proj_dir / "pose_01.jpg",
                width,
                height,
                req.seed,
                req.hf_token,
                preset["id"],
            )
            p_b = fetch_photorealistic_image(
                f"{identity}, {selected_poses[1]}, consistent real human face and identical outfit",
                proj_dir / "pose_02.jpg",
                width,
                height,
                req.seed + 1,
                req.hf_token,
            )
            img_a = Image.open(p_a).convert("RGB")
            img_b = Image.open(p_b).convert("RGB")
            w_a, h_a = img_a.size
            closeup = img_a.crop((int(w_a * 0.11), int(h_a * 0.04), int(w_a * 0.89), int(h_a * 0.82))).resize(
                (width, height), Image.Resampling.LANCZOS
            )
            p_c = proj_dir / "pose_03.jpg"
            closeup.save(p_c, format="JPEG", quality=93)

            med = img_b.crop((int(w_a * 0.07), int(h_a * 0.06), int(w_a * 0.93), int(h_a * 0.92))).resize(
                (width, height), Image.Resampling.LANCZOS
            )
            p_d = proj_dir / "pose_04.jpg"
            med.save(p_d, format="JPEG", quality=93)
            return [p_a, p_c, p_b, p_d]

        generated = await asyncio.to_thread(_gen_two_poses)
        for gp in generated:
            pose_paths.append(gp)
            preview_files.append(gp.name)

    fps_out = 60 if int(req.target_fps) >= 50 else 30
    if progress_cb:
        progress_cb(60, f"Đã chuẩn bị {len(pose_paths)} tư thế! Đang dựng cử động tay chân & uốn eo {fps_out}fps...")

    out_mp4 = proj_dir / "output.mp4"
    if req.camera_cut_mode in ("hypercut_1s_lookbook", "hypercut_beat_0_6s"):
        bpm, n_cuts = await asyncio.to_thread(
            render_hypercut_60fps_fashion_video,
            pose_paths,
            music_wav,
            out_mp4,
            width,
            height,
            req.camera_cut_mode,
            req.target_fps,
            req.shop_tag_text,
            req.shop_safe_audio,
            req.seed,
            progress_cb,
            req.dance_style_id,
        )
    else:
        single_lock = (req.motion_mode == "single_photo_groove" or fallback_single_groove) and (not use_bundled_multipose)
        bpm = await asyncio.to_thread(
            render_beat_choreography_video,
            pose_paths,
            music_wav,
            out_mp4,
            width,
            height,
            req.beat_effects,
            single_lock,
            "locked_tiktok_static" if fallback_single_groove else req.camera_cut_mode,
            req.stage_particles,
            progress_cb,
            req.target_fps,
            req.dance_style_id,
            req.shop_tag_text,
            req.shop_safe_audio,
        )

        await asyncio.to_thread(_apply_optional_conversion_pill, out_mp4, fps_out)

    thumb = await asyncio.to_thread(
        generate_viral_thumbnail,
        pose_paths[0],
        proj_dir / "thumbnail.jpg",
        req.song_banner_text.strip() or req.title,
        f"DANCE • {bpm} BPM",
        width,
        height,
    )

    return {
        "output_mp4": out_mp4,
        "thumbnail": thumb.name,
        "preview_images": preview_files,
        "bpm": bpm,
        "shop_caption_pack": build_tiktok_shop_caption_pack(req, bpm),
        "is_real_motion": len(pose_paths) >= 2,
        "motion_engine_used": (
            f"MoveNet 17-Khớp Xương & Optical Flow {fps_out}fps ({len(pose_paths)} tư thế múa tay • uốn eo • bước chân)"
            if len(pose_paths) >= 2
            else f"MoveNet 17-Khớp Xương Động Học {fps_out}fps (Cử động Tay • Chân • Eo • Vai)"
        ),
        "motion_warning": NO_MOTION_WARNING if (fallback_single_groove and len(pose_paths) < 2) else None,
    }
