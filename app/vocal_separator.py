from __future__ import annotations

from pathlib import Path
import time
import numpy as np
import soundfile as sf

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .media_utils import get_media_info, run_cmd
from .storage_manager import save_to_output_folder

STEMS_DIR = WORKSPACE_DIR / "vocal_stems"
STEMS_DIR.mkdir(parents=True, exist_ok=True)
SAMPLE_RATE = 44100


def _stft_separate_block(stereo: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[np.ndarray, np.ndarray]:
    """
    Fast vectorized STFT Vocal vs Background/SFX separator.
    - On Stereo sources: uses Frequency-Weighted Mid/Side Azimuthal Wiener Masking
      targeting human vocal fundamentals & formants (145 Hz - 4300 Hz) while keeping
      deep bass (<135 Hz), stereo music/SFX width, and high air (>5200 Hz) intact.
    - On Dual-Mono sources (L ~= R, common on mobile clips): uses Spectral Speech-Band
      Harmonic Attenuation so spoken dialogue is strongly suppressed while ambience remains.
    Returns (bgm_clean_stereo, vocals_isolated_stereo) of same shape as input.
    """
    n_samples = stereo.shape[0]
    if n_samples < 2048:
        return stereo * 0.25, stereo * 0.75

    left = stereo[:, 0].astype(np.float32)
    right = stereo[:, 1].astype(np.float32)
    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)

    is_true_stereo = float(np.sqrt(np.mean(side * side)) / (np.sqrt(np.mean(mid * mid)) + 1e-6)) > 0.045

    n_fft = 2048
    hop = 512
    win = np.hanning(n_fft).astype(np.float32)

    pad_len = n_fft
    mid_p = np.pad(mid, (pad_len, pad_len), mode="reflect")
    side_p = np.pad(side, (pad_len, pad_len), mode="reflect")

    total_p = mid_p.shape[0]
    n_frames = 1 + max(0, (total_p - n_fft) // hop)

    # Strided framing for fast vectorized FFT
    strides = (mid_p.strides[0] * hop, mid_p.strides[0])
    mid_frames = np.lib.stride_tricks.as_strided(mid_p, shape=(n_frames, n_fft), strides=strides) * win
    M = np.fft.rfft(mid_frames, axis=1)

    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr).astype(np.float32)
    # Smooth speech-band weight curve: ramps up 130->240 Hz, plateau 240->3800 Hz, ramps down 3800->5400 Hz
    low_ramp = np.clip((freqs - 125.0) / 115.0, 0.0, 1.0)
    high_ramp = np.clip((5400.0 - freqs) / 1600.0, 0.0, 1.0)
    speech_band = (low_ramp * high_ramp)[None, :]  # (1, F)

    if is_true_stereo:
        side_frames = np.lib.stride_tricks.as_strided(side_p, shape=(n_frames, n_fft), strides=strides) * win
        S = np.fft.rfft(side_frames, axis=1)
        mag_m = np.abs(M) + 1e-7
        mag_s = np.abs(S) + 1e-7

        # Center dominance ratio: near 1.0 when sound is dead-center (vocals), near 0.0 when wide stereo (BGM/SFX)
        center_ratio = np.clip((mag_m - 0.85 * mag_s) / (mag_m + mag_s), 0.0, 1.0) ** 1.35
        vocal_mask = np.clip(center_ratio * speech_band * 0.96, 0.0, 0.96)

        M_vocal = M * vocal_mask
        M_bgm = M * (1.0 - vocal_mask)

        # Reconstruct Mid_bgm & Mid_vocal via overlap-add
        rec_m_bgm = np.zeros(total_p, dtype=np.float32)
        rec_m_voc = np.zeros(total_p, dtype=np.float32)
        norm_w = np.zeros(total_p, dtype=np.float32)
        win_sq = win * win

        ir_bgm = np.fft.irfft(M_bgm, n=n_fft, axis=1).astype(np.float32) * win
        ir_voc = np.fft.irfft(M_vocal, n=n_fft, axis=1).astype(np.float32) * win

        for i in range(n_frames):
            st = i * hop
            rec_m_bgm[st : st + n_fft] += ir_bgm[i]
            rec_m_voc[st : st + n_fft] += ir_voc[i]
            norm_w[st : st + n_fft] += win_sq

        norm_w = np.maximum(norm_w, 1e-6)
        m_bgm_clean = (rec_m_bgm / norm_w)[pad_len : pad_len + n_samples]
        m_voc_clean = (rec_m_voc / norm_w)[pad_len : pad_len + n_samples]

        bgm_out = np.stack([m_bgm_clean + side, m_bgm_clean - side], axis=1)
        voc_out = np.stack([m_voc_clean, m_voc_clean], axis=1)
        return np.clip(bgm_out, -0.99, 0.99), np.clip(voc_out, -0.99, 0.99)

    # Dual-Mono fallback: separate transient/stationary background floor from dynamic speech formants
    mag_m = np.abs(M) + 1e-7
    # Stationary background floor across time frames (25th percentile energy per frequency bin)
    bg_floor = np.percentile(mag_m, 25, axis=0, keepdims=True)
    speech_excess = np.clip((mag_m - 1.25 * bg_floor) / mag_m, 0.0, 1.0)
    vocal_mask = np.clip(speech_excess * speech_band * 0.93, 0.0, 0.93)

    M_vocal = M * vocal_mask
    M_bgm = M * (1.0 - vocal_mask)

    rec_m_bgm = np.zeros(total_p, dtype=np.float32)
    rec_m_voc = np.zeros(total_p, dtype=np.float32)
    norm_w = np.zeros(total_p, dtype=np.float32)
    win_sq = win * win

    ir_bgm = np.fft.irfft(M_bgm, n=n_fft, axis=1).astype(np.float32) * win
    ir_voc = np.fft.irfft(M_vocal, n=n_fft, axis=1).astype(np.float32) * win
    for i in range(n_frames):
        st = i * hop
        rec_m_bgm[st : st + n_fft] += ir_bgm[i]
        rec_m_voc[st : st + n_fft] += ir_voc[i]
        norm_w[st : st + n_fft] += win_sq

    norm_w = np.maximum(norm_w, 1e-6)
    m_bgm_clean = (rec_m_bgm / norm_w)[pad_len : pad_len + n_samples]
    m_voc_clean = (rec_m_voc / norm_w)[pad_len : pad_len + n_samples]

    bgm_out = np.stack([m_bgm_clean, m_bgm_clean], axis=1)
    voc_out = np.stack([m_voc_clean, m_voc_clean], axis=1)
    return np.clip(bgm_out, -0.99, 0.99), np.clip(voc_out, -0.99, 0.99)


def separate_media_vocals(
    input_path: Path,
    export_clean_video: bool = True,
    anti_copyright_pitch: bool = True,
) -> dict[str, str]:
    """
    Streaming block-based (60s chunks, <50 MB RAM even for 10GB+ movies!) vocal & BGM stem separator.
    Saves:
      1. Isolated Original Voice MP3 (Giọng nói gốc tách riêng)
      2. Clean Instrumental/BGM MP3 without original voice (Nhạc nền đã xoá giọng gốc)
      3. Video with Original Voice Removed (-c:v copy 500x speed, keeping clean BGM) ready for new Voice/Sub!
    """
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(input_path)
    if not info["has_audio"]:
        raise ValueError("Video này không có rãnh âm thanh để tách giọng nói.")

    job_dir = STEMS_DIR / f"stem_{int(time.time() * 1000)}"
    job_dir.mkdir(parents=True, exist_ok=True)

    src_wav = job_dir / "src_44k.wav"
    run_cmd([
        ffmpeg, "-y", "-threads", "0", "-i", str(input_path),
        "-vn", "-ar", str(SAMPLE_RATE), "-ac", "2", "-acodec", "pcm_s16le", str(src_wav)
    ])

    bgm_wav = job_dir / "bgm_clean.wav"
    voc_wav = job_dir / "vocals_only.wav"

    block_frames = SAMPLE_RATE * 60  # 60-second streaming blocks
    with sf.SoundFile(str(src_wav), "r") as f_in, \
         sf.SoundFile(str(bgm_wav), "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16") as f_bgm, \
         sf.SoundFile(str(voc_wav), "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16") as f_voc:
        while True:
            chunk = f_in.read(block_frames, dtype="float32", always_2d=True)
            if chunk.shape[0] == 0:
                break
            bgm_blk, voc_blk = _stft_separate_block(chunk, SAMPLE_RATE)
            f_bgm.write(bgm_blk)
            f_voc.write(voc_blk)

    src_wav.unlink(missing_ok=True)

    # Apply subtle Anti-Content-ID pitch shift (+0.35 semitone with exact 1.000x tempo preservation) if requested
    bgm_af = (
        ["-af", f"asetrate={SAMPLE_RATE}*1.0205,aresample={SAMPLE_RATE},atempo={1.0/1.0205:.5f}"]
        if anti_copyright_pitch
        else []
    )

    bgm_mp3 = job_dir / "bgm_clean.mp3"
    voc_mp3 = job_dir / "vocals_only.mp3"
    run_cmd([ffmpeg, "-y", "-i", str(bgm_wav), *bgm_af, "-c:a", "libmp3lame", "-b:a", "320k", str(bgm_mp3)])
    run_cmd([ffmpeg, "-y", "-i", str(voc_wav), "-c:a", "libmp3lame", "-b:a", "320k", str(voc_mp3)])

    stem = input_path.stem[:45]
    saved_bgm = save_to_output_folder(bgm_mp3, "tts", f"NhacNen_DaXoaGiongGoc_{stem}")
    saved_voc = save_to_output_folder(voc_mp3, "tts", f"GiongNoiGoc_TachRieng_{stem}")

    saved_vid_str = ""
    if export_clean_video and info["has_video"]:
        clean_vid = job_dir / "video_no_vocal.mp4"
        v_codec = ["-c:v", "copy", "-tag:v", "avc1"] if info["vcodec"] == "h264" else ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        run_cmd([
            ffmpeg, "-y", "-threads", "0",
            "-i", str(input_path),
            "-i", str(bgm_mp3),
            "-map", "0:v:0", "-map", "1:a:0",
            "-map_metadata", "-1",
            *v_codec,
            "-c:a", "aac", "-b:a", "224k",
            "-shortest", "-movflags", "+faststart",
            str(clean_vid),
        ])
        saved_vid = save_to_output_folder(clean_vid, "edited", f"Video_DaXoaGiongGoc_GiuNhacNen_{stem}")
        saved_vid_str = str(saved_vid)

    bgm_wav.unlink(missing_ok=True)
    voc_wav.unlink(missing_ok=True)

    return {
        "bgm_mp3_path": str(saved_bgm),
        "bgm_name": saved_bgm.name,
        "vocals_mp3_path": str(saved_voc),
        "vocals_name": saved_voc.name,
        "clean_video_path": saved_vid_str,
        "clean_video_name": Path(saved_vid_str).name if saved_vid_str else "",
    }
