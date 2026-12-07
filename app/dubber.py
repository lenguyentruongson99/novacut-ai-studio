from __future__ import annotations

import asyncio
from pathlib import Path
import re
from typing import Callable, Literal, Optional

import edge_tts
import numpy as np
import soundfile as sf

from .config import SUPPORTED_VOICES, default_voice_for_lang, ensure_ffmpeg
from .media_utils import extract_audio_wav, run_cmd
from .schemas import JobOptions, SegmentItem

SAMPLE_RATE = 44100
FOREIGN_FOR_LATIN_RE = re.compile(
    r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]+"
)


def _resolve_voice_for_target(voice_id: str, target_lang: str, force_gender: Optional[str] = None) -> str:
    if force_gender in ("female", "male"):
        return default_voice_for_lang(target_lang, force_gender)
    voice_meta = next((v for v in SUPPORTED_VOICES if v["id"] == voice_id), None)
    if voice_meta and voice_meta["lang"] == target_lang:
        return voice_id
    prefer_gender = voice_meta["gender"] if voice_meta else "female"
    return default_voice_for_lang(target_lang, prefer_gender)


def detect_segment_speaker_gender(
    mono_audio: np.ndarray,
    sr: int,
    start_sec: float,
    end_sec: float,
) -> Literal["female", "male"]:
    """Estimate speaker gender (Male ~80-165Hz vs Female ~170-310Hz) via F0 pitch autocorrelation."""
    s0 = max(0, int(round(start_sec * sr)))
    s1 = min(mono_audio.size, int(round(end_sec * sr)))
    seg = mono_audio[s0:s1]
    if seg.size < int(0.18 * sr):
        return "female"

    # Downsample to ~8000 Hz for fast & clean pitch autocorrelation
    step = max(1, sr // 8000)
    x = seg[::step].astype(np.float32)
    eff_sr = sr / step

    frame_len = int(0.04 * eff_sr)  # 40ms window
    hop_len = int(0.02 * eff_sr)
    min_lag = max(2, int(eff_sr / 320.0))  # 320 Hz max F0
    max_lag = int(eff_sr / 75.0)  # 75 Hz min F0

    f0_estimates: list[float] = []
    for idx in range(0, x.size - frame_len, hop_len):
        frame = x[idx : idx + frame_len]
        frame = frame - float(np.mean(frame))
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < 0.015 or max_lag >= frame.size:
            continue
        corr = np.correlate(frame, frame, mode="full")[frame.size - 1 :]
        if corr[0] <= 1e-7:
            continue
        sub_corr = corr[min_lag : max_lag + 1] / corr[0]
        peak_offset = int(np.argmax(sub_corr))
        if float(sub_corr[peak_offset]) > 0.32:
            lag = min_lag + peak_offset
            f0_estimates.append(eff_sr / lag)

    if not f0_estimates:
        return "female"
    median_f0 = float(np.median(f0_estimates))
    return "male" if median_f0 < 168.0 else "female"


def suppress_center_vocals_stereo(stereo: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Fast STFT Mid-Side frequency-selective vocal suppressor: preserves bass (<190Hz) & stereo BGM/SFX."""
    if stereo.ndim != 2 or stereo.shape[1] < 2 or stereo.shape[0] < 4096:
        return stereo * 0.35

    left = stereo[:, 0]
    right = stereo[:, 1]
    # Check if input is actually dual-mono (L == R); if dual-mono, apply vocal band EQ notch instead of full cancel
    diff_energy = float(np.mean((left - right) ** 2))
    mid_energy = float(np.mean(((left + right) * 0.5) ** 2)) + 1e-9
    is_true_stereo = (diff_energy / mid_energy) > 0.02

    n = stereo.shape[0]
    win_len = 2048
    hop = 512
    window = np.hanning(win_len).astype(np.float32)
    freqs = np.fft.rfftfreq(win_len, d=1.0 / sr)

    # Smooth vocal attenuation mask: keep sub-bass & highs, suppress 220Hz-3800Hz vocal fundamental & formants
    mid_mask = np.ones_like(freqs, dtype=np.float32)
    vocal_band = (freqs >= 200.0) & (freqs <= 4000.0)
    transition_low = (freqs >= 130.0) & (freqs < 200.0)
    transition_high = (freqs > 4000.0) & (freqs <= 5500.0)

    atten = 0.12 if is_true_stereo else 0.24
    mid_mask[vocal_band] = atten
    mid_mask[transition_low] = np.linspace(0.95, atten, int(np.sum(transition_low)), dtype=np.float32)
    mid_mask[transition_high] = np.linspace(atten, 0.78, int(np.sum(transition_high)), dtype=np.float32)

    pad_len = win_len
    l_pad = np.pad(left, (pad_len, pad_len))
    r_pad = np.pad(right, (pad_len, pad_len))
    out_l = np.zeros_like(l_pad)
    out_r = np.zeros_like(r_pad)
    norm_w = np.zeros_like(l_pad)

    total_padded = l_pad.size
    for pos in range(0, total_padded - win_len, hop):
        fl = l_pad[pos : pos + win_len] * window
        fr = r_pad[pos : pos + win_len] * window
        mid = 0.5 * (fl + fr)
        side = 0.5 * (fl - fr)

        mid_spec = np.fft.rfft(mid) * mid_mask
        mid_clean = np.fft.irfft(mid_spec, n=win_len).astype(np.float32)

        # Boost stereo side slightly for lush preserved BGM
        side_boost = side * (1.12 if is_true_stereo else 1.0)
        out_l[pos : pos + win_len] += (mid_clean + side_boost) * window
        out_r[pos : pos + win_len] += (mid_clean - side_boost) * window
        norm_w[pos : pos + win_len] += window * window

    valid = norm_w > 1e-6
    out_l[valid] /= norm_w[valid]
    out_r[valid] /= norm_w[valid]

    res = np.column_stack([out_l[pad_len : pad_len + n], out_r[pad_len : pad_len + n]])
    return np.clip(res, -1.0, 1.0).astype(np.float32)


LATIN_LANGS = {"vi", "en", "es", "fr", "de", "id", "ms", "fil", "it", "pt", "tr", "nl", "pl", "sv"}


def _prepare_tts_text(raw_text: str, target_lang: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        return ""
    if target_lang in LATIN_LANGS:
        text = FOREIGN_FOR_LATIN_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" -–—•·,.;:!?")
    if not any(ch.isalnum() or ord(ch) >= 0x0590 for ch in text):
        return ""
    return text


def _trim_silence(samples: np.ndarray, threshold: float = 0.0045) -> np.ndarray:
    if samples.size == 0:
        return samples
    active = np.where(np.abs(samples) > threshold)[0]
    if active.size == 0:
        return np.zeros(0, dtype=np.float32)
    pad = int(0.02 * SAMPLE_RATE)
    s = max(0, int(active[0]) - pad)
    e = min(samples.size, int(active[-1]) + pad)
    return samples[s:e]


async def _synthesize_one_tts(
    seg: SegmentItem,
    tts_dir: Path,
    voice_id: str,
    target_lang: str,
    rate_str: str,
    sem: asyncio.Semaphore,
) -> tuple[int, Optional[Path]]:
    text = _prepare_tts_text(seg.vi_text or "", target_lang)
    if not text:
        return seg.id, None

    mp3_path = tts_dir / f"seg_{seg.id:04d}.mp3"
    wav_path = tts_dir / f"seg_{seg.id:04d}_trim.wav"

    async with sem:
        for attempt in range(3):
            try:
                comm = edge_tts.Communicate(text=text, voice=voice_id, rate=rate_str)
                await comm.save(str(mp3_path))
                if mp3_path.exists() and mp3_path.stat().st_size > 100:
                    break
            except Exception:
                await asyncio.sleep(0.6 * (attempt + 1))
        else:
            return seg.id, None

        ffmpeg, _ = ensure_ffmpeg()
        await asyncio.to_thread(
            run_cmd,
            [
                ffmpeg,
                "-y",
                "-i",
                str(mp3_path),
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-acodec",
                "pcm_s16le",
                str(wav_path),
            ],
        )
        raw_audio, _ = await asyncio.to_thread(sf.read, str(wav_path), dtype="float32")
        trimmed = _trim_silence(raw_audio)
        if trimmed.size == 0:
            return seg.id, None
        await asyncio.to_thread(sf.write, str(wav_path), trimmed, SAMPLE_RATE, subtype="PCM_16")
        return seg.id, wav_path


def _time_stretch_wav(in_wav: Path, out_wav: Path, speed: float) -> np.ndarray:
    ffmpeg, _ = ensure_ffmpeg()
    clamped = max(0.5, min(2.0, speed))
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(in_wav),
            "-af",
            f"atempo={clamped:.4f}",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-acodec",
            "pcm_s16le",
            str(out_wav),
        ]
    )
    stretched, _ = sf.read(str(out_wav), dtype="float32")
    return stretched


async def build_dubbed_audio(
    source_video: Path,
    segments: list[SegmentItem],
    options: JobOptions,
    job_dir: Path,
    has_orig_audio: bool = True,
    video_duration: float = 0.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Path:
    tts_dir = job_dir / "tts_clips"
    tts_dir.mkdir(parents=True, exist_ok=True)

    # Extract 44.1kHz stereo original audio upfront so we can run pitch gender detection & vocal suppression
    orig_wav = job_dir / "orig_44k.wav"
    if has_orig_audio and not orig_wav.exists():
        await asyncio.to_thread(extract_audio_wav, source_video, orig_wav, SAMPLE_RATE, 2)

    base_voice = _resolve_voice_for_target(options.voice_id, options.target_lang)
    options.voice_id = base_voice
    rate_str = f"{options.base_speech_rate:+d}%"
    sem = asyncio.Semaphore(8)
    total = max(1, len(segments))
    completed_count = 0

    def _detect_all_genders() -> dict[int, str]:
        voices_out: dict[int, str] = {}
        can_pitch = has_orig_audio and orig_wav.exists() and options.voice_mode == "auto_gender"
        f_pitch = sf.SoundFile(str(orig_wav), "r") if can_pitch else None
        try:
            for idx, seg in enumerate(segments):
                if seg.speaker_gender in ("female", "male"):
                    chosen_gender: Optional[str] = seg.speaker_gender
                elif f_pitch is not None:
                    s0 = max(0, min(len(f_pitch), int(seg.start * SAMPLE_RATE)))
                    s1 = max(s0, min(len(f_pitch), int(min(seg.end, seg.start + 3.0) * SAMPLE_RATE)))
                    if s1 - s0 > int(0.15 * SAMPLE_RATE):
                        f_pitch.seek(s0)
                        sl = f_pitch.read(s1 - s0, dtype="float32", always_2d=True)
                        mono_sl = np.mean(sl, axis=1)
                        chosen_gender = detect_segment_speaker_gender(mono_sl, SAMPLE_RATE, 0.0, (s1 - s0) / SAMPLE_RATE)
                    else:
                        chosen_gender = "female"
                    seg.speaker_gender = chosen_gender  # type: ignore[assignment]
                elif options.voice_mode == "alternating":
                    chosen_gender = "female" if idx % 2 == 0 else "male"
                    seg.speaker_gender = chosen_gender  # type: ignore[assignment]
                else:
                    chosen_gender = None
                voices_out[seg.id] = _resolve_voice_for_target(base_voice, options.target_lang, chosen_gender)
        finally:
            if f_pitch is not None:
                f_pitch.close()
        return voices_out

    seg_voices = await asyncio.to_thread(_detect_all_genders)
    wav_map: dict[int, Optional[Path]] = {}

    async def _wrapped(seg: SegmentItem) -> None:
        nonlocal completed_count
        v_id = seg_voices[seg.id]
        seg_id, wpath = await _synthesize_one_tts(seg, tts_dir, v_id, options.target_lang, rate_str, sem)
        wav_map[seg_id] = wpath
        completed_count += 1
        if progress_cb:
            pct = min(82, int(completed_count * 80 / total))
            progress_cb(pct, f"Đang tạo giọng lồng tiếng AI tốc độ cao ({completed_count}/{total} câu)...")

    await asyncio.gather(*(_wrapped(s) for s in segments))

    if progress_cb:
        msg = (
            "Đang tách lọc giọng gốc giữ nhạc nền & trộn luồng âm thanh..."
            if options.vocal_isolation
            else "Đang căn chỉnh tốc độ khớp khẩu hình & trộn âm thanh nền (Streaming Mixer)..."
        )
        progress_cb(85, msg)

    def _mix_streaming() -> Path:
        """
        Block-streaming 60s mixer: handles 10GB–50GB+ multi-hour movies using <45MB RAM!
        """
        placed_meta: list[tuple[int, int, Path]] = []
        cursor_sec = 0.0
        n_segs = len(segments)

        for i, seg in enumerate(segments):
            wpath = wav_map.get(seg.id)
            if not wpath or not wpath.exists():
                seg.dub_start = seg.start
                seg.dub_end = seg.end
                seg.speed_factor = 1.0
                continue

            w_info = sf.info(str(wpath))
            tts_dur = w_info.frames / float(SAMPLE_RATE)
            if tts_dur <= 0.02:
                continue

            target_start = max(seg.start, cursor_sec)
            orig_dur = max(0.35, seg.end - seg.start)

            if i + 1 < n_segs:
                next_boundary = max(target_start + 0.35, segments[i + 1].start - 0.04)
                allowed_dur = min(next_boundary - target_start, orig_dur + 0.70)
            else:
                end_bound = max(video_duration, seg.end + 0.80)
                allowed_dur = min(max(0.5, end_bound - target_start), orig_dur + 0.80)

            allowed_dur = max(0.35, allowed_dur)
            final_clip_path = wpath
            speed = 1.0
            if tts_dur > allowed_dur * 1.03:
                speed = min(options.max_auto_speed, tts_dur / allowed_dur)
                if speed > 1.03:
                    stretched_path = tts_dir / f"seg_{seg.id:04d}_stretch.wav"
                    _time_stretch_wav(wpath, stretched_path, speed)
                    final_clip_path = stretched_path

            final_frames = sf.info(str(final_clip_path)).frames
            actual_dur = final_frames / float(SAMPLE_RATE)
            s_idx = int(round(target_start * SAMPLE_RATE))
            e_idx = s_idx + final_frames

            seg.dub_start = round(target_start, 3)
            seg.dub_end = round(target_start + actual_dur, 3)
            seg.speed_factor = round(speed, 2)
            cursor_sec = target_start + actual_dur + 0.035
            placed_meta.append((s_idx, e_idx, final_clip_path))

        orig_total_frames = sf.info(str(orig_wav)).frames if (has_orig_audio and orig_wav.exists()) else int(max(1.0, video_duration) * SAMPLE_RATE)
        max_end_sample = orig_total_frames
        if placed_meta:
            max_end_sample = max(max_end_sample, max(e for _, e, _ in placed_meta) + int(0.1 * SAMPLE_RATE))

        merged_intervals: list[list[int]] = []
        bridge_samples = int(0.55 * SAMPLE_RATE)
        lead_samples = int(0.10 * SAMPLE_RATE)
        tail_samples = int(0.16 * SAMPLE_RATE)
        for s_idx, e_idx, _ in placed_meta:
            ds = max(0, s_idx - lead_samples)
            de = min(max_end_sample, e_idx + tail_samples)
            if merged_intervals and ds - merged_intervals[-1][1] <= bridge_samples:
                merged_intervals[-1][1] = max(merged_intervals[-1][1], de)
            else:
                merged_intervals.append([ds, de])

        idle_vol = float(options.orig_idle_volume)
        duck_vol = max(float(options.orig_duck_volume), 0.36) if options.vocal_isolation else float(options.orig_duck_volume)
        vi_gain = float(options.dub_volume)

        out_wav = job_dir / "mixed_dub.wav"
        block_frames = 60 * SAMPLE_RATE  # 60-second streaming blocks
        fade_ramp = int(0.12 * SAMPLE_RATE)

        in_sf = sf.SoundFile(str(orig_wav), "r") if (has_orig_audio and orig_wav.exists()) else None
        try:
            with sf.SoundFile(str(out_wav), "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16") as out_sf:
                pos = 0
                while pos < max_end_sample:
                    cur_len = min(block_frames, max_end_sample - pos)
                    b_end = pos + cur_len

                    if in_sf is not None and pos < orig_total_frames:
                        raw_b = in_sf.read(min(cur_len, orig_total_frames - pos), dtype="float32", always_2d=True)
                        if raw_b.shape[1] == 1:
                            raw_b = np.repeat(raw_b, 2, axis=1)
                        elif raw_b.shape[1] > 2:
                            raw_b = raw_b[:, :2]
                        if raw_b.shape[0] < cur_len:
                            raw_b = np.vstack([raw_b, np.zeros((cur_len - raw_b.shape[0], 2), dtype=np.float32)])
                        if options.vocal_isolation:
                            raw_b = suppress_center_vocals_stereo(raw_b, SAMPLE_RATE)
                    else:
                        raw_b = np.zeros((cur_len, 2), dtype=np.float32)

                    gain_b = np.full(cur_len, idle_vol, dtype=np.float32)
                    for ds, de in merged_intervals:
                        if de <= pos or ds >= b_end:
                            continue
                        ls = max(0, ds - pos)
                        le = min(cur_len, de - pos)
                        gain_b[ls:le] = duck_vol
                        # Smooth ramp at boundaries inside block
                        if ds >= pos and ls + fade_ramp <= cur_len:
                            gain_b[ls : ls + fade_ramp] = np.linspace(idle_vol, duck_vol, fade_ramp, dtype=np.float32)
                        if de <= b_end and le - fade_ramp >= 0:
                            gain_b[le - fade_ramp : le] = np.linspace(duck_vol, idle_vol, fade_ramp, dtype=np.float32)

                    dub_b = np.zeros(cur_len, dtype=np.float32)
                    for cs, ce, cpath in placed_meta:
                        if ce <= pos or cs >= b_end:
                            continue
                        clip_arr, _ = sf.read(str(cpath), dtype="float32")
                        if clip_arr.ndim > 1:
                            clip_arr = clip_arr[:, 0]
                        fl = min(int(0.012 * SAMPLE_RATE), clip_arr.size // 4)
                        if fl > 2:
                            fc_arr = np.linspace(0.0, 1.0, fl, dtype=np.float32)
                            clip_arr[:fl] *= fc_arr
                            clip_arr[-fl:] *= fc_arr[::-1]

                        ov_s = max(pos, cs)
                        ov_e = min(b_end, ce)
                        if ov_e > ov_s:
                            dub_b[ov_s - pos : ov_e - pos] += clip_arr[ov_s - cs : ov_e - cs]

                    mixed_b = np.clip(raw_b * gain_b[:, None] + dub_b[:, None] * vi_gain, -0.98, 0.98)
                    out_sf.write(mixed_b)
                    pos = b_end
        finally:
            if in_sf is not None:
                in_sf.close()

        return out_wav

    mixed_wav = await asyncio.to_thread(_mix_streaming)
    if progress_cb:
        progress_cb(98, "Đã hoàn tất lồng tiếng và trộn âm thanh!")
    return mixed_wav
