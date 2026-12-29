from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import hashlib
from pathlib import Path
import re
import shutil
from typing import Callable, Literal, Optional
from uuid import uuid4

import edge_tts
import httpx
import numpy as np
import soundfile as sf

from .ai_hub import resolve_active_llm_credentials
from .config import SUPPORTED_VOICES, WORKSPACE_DIR, default_voice_for_lang, ensure_ffmpeg, resolve_edge_voice_preset
from .media_utils import extract_audio_wav, run_cmd
from .schemas import JobOptions, SegmentItem
from .yt_reup_studio import generate_unique_cinema_bgm_wav

TTS_CACHE_DIR = WORKSPACE_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _cache_wav(destination: Path, source: Path | bytes) -> None:
    """Keep concurrent requests from reading a partial WAV or sharing a temporary file."""
    pending = destination.with_name(f".tmp_{uuid4().hex}.wav")
    try:
        if isinstance(source, bytes):
            pending.write_bytes(source)
        else:
            shutil.copyfile(source, pending)
        pending.replace(destination)
    except OSError:
        # Windows can deny replacement while another job is reading the old file.
        # The completed audio for this request is independent of the optional cache.
        with suppress(OSError):
            pending.unlink(missing_ok=True)


try:
    from pedalboard import Compressor, Gain, HighShelfFilter, HighpassFilter, Limiter, PeakFilter, Pedalboard, time_stretch as pb_time_stretch
    from pedalboard.io import AudioFile as PbAudioFile

    _VOICE_MASTER_BOARD: Optional[Pedalboard] = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=80.0),
            PeakFilter(cutoff_frequency_hz=155.0, gain_db=1.6, q=0.95),   # Natural chest warmth
            PeakFilter(cutoff_frequency_hz=280.0, gain_db=-2.1, q=1.25),  # Remove boxy low-mid muddiness!
            PeakFilter(cutoff_frequency_hz=2950.0, gain_db=2.6, q=0.95),  # Broadcast vocal clarity & articulation!
            HighShelfFilter(cutoff_frequency_hz=4800.0, gain_db=1.6),     # Crisp consonant air
            PeakFilter(cutoff_frequency_hz=7300.0, gain_db=-1.4, q=1.4),  # Smooth digital sibilance
            Compressor(threshold_db=-18.5, ratio=2.5, attack_ms=6.0, release_ms=90.0),
            Gain(gain_db=1.8),
            Limiter(threshold_db=-0.7),
        ]
    )
except Exception:
    _VOICE_MASTER_BOARD = None
    pb_time_stretch = None  # type: ignore[assignment]
    PbAudioFile = None  # type: ignore[assignment]

SAMPLE_RATE = 44100
LATIN_LANGS = {"vi", "en", "es", "fr", "de", "id", "ms", "fil", "it", "pt", "tr", "nl", "pl", "sv"}
FOREIGN_FOR_LATIN_RE = re.compile(
    r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]+"
)
QUESTION_TAIL_RE = re.compile(
    r"(?:\b(?:sao|chưa|không|đâu|hả|nhỉ|à|ư|vậy sao|thế nào|tại sao|làm sao)\s*$|(?:ไหม|เหรอ|หรือเปล่า|อะไรนะ|ทำไม|ยังไง|หรือ)\s*$|[吗呢か？\?]\s*$)",
    re.IGNORECASE,
)
SAD_OR_DEEP_WORDS_RE = re.compile(
    r"(?:\b(?:tiếc nuối|đau|buồn|khóc|nước mắt|cô đơn|lặng lẽ|nhớ|thương|nghẹn|ước|xót xa|mệt mỏi|thở dài|xin lỗi|đừng khóc|tha thứ|sorry|sad|alone|miss|regret|tears|cry|forgive)\b|ขอโทษ|เสียใจ|ร้องไห้|น้ำตา|คิดถึง|เหงา|เจ็บปวด|สงสาร|对不起|难过|眼泪)",
    re.IGNORECASE,
)
EXCITED_WORDS_RE = re.compile(
    r"(?:\b(?:tuyệt vời|kinh ngạc|bất ngờ|không thể tin|cực kỳ|siêu|đỉnh|bùng nổ|ngay lập tức|chấn động|trời ơi|thật sao|cái gì|amazing|incredible|shocking|wow|unbelievable|really)\b|โอ้โห|จริงเหรอ|อะไรนะ|ไม่น่าเชื่อ|สุดยอด|ตกใจ|天哪|不可思议)",
    re.IGNORECASE,
)
ANGRY_INTENSE_RE = re.compile(
    r"(?:\b(?:cút|im đi|im miệng|đồ khốn|chết tiệt|dừng lại|đừng có|dám|khốn nạn|vô lý|tức giận|đứng lại|shut up|get out|damn|stop|bastard|how dare|angry)\b|โกรธ|หยุด|ออกไป|อย่ามา|หุบปาก|บ้าไปแล้ว|กล้าดียังไง|闭嘴|混蛋|住手|滚开)",
    re.IGNORECASE,
)


def _resolve_voice_for_target(voice_id: str, target_lang: str, force_gender: Optional[str] = None) -> str:
    if force_gender in ("female", "male"):
        return default_voice_for_lang(target_lang, force_gender)
    voice_meta = next((v for v in SUPPORTED_VOICES if v["id"] == voice_id), None)
    if voice_meta and voice_meta["lang"] == target_lang:
        return voice_id
    prefer_gender = voice_meta["gender"] if voice_meta else "female"
    return default_voice_for_lang(target_lang, prefer_gender)


def _estimate_segment_f0_hz(
    mono_audio: np.ndarray,
    sr: int,
    start_sec: float,
    end_sec: float,
) -> Optional[float]:
    """Estimate speaker median fundamental frequency F0 (Hz) via pitch autocorrelation."""
    s0 = max(0, int(round(start_sec * sr)))
    s1 = min(mono_audio.size, int(round(end_sec * sr)))
    seg = mono_audio[s0:s1]
    if seg.size < int(0.18 * sr):
        return None

    step = max(1, sr // 8000)
    x = seg[::step].astype(np.float32)
    eff_sr = sr / step

    frame_len = int(0.04 * eff_sr)
    hop_len = int(0.02 * eff_sr)
    min_lag = max(2, int(eff_sr / 320.0))
    max_lag = int(eff_sr / 75.0)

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
        return None
    return float(np.median(f0_estimates))


def detect_segment_speaker_gender(
    mono_audio: np.ndarray,
    sr: int,
    start_sec: float,
    end_sec: float,
) -> Literal["female", "male"]:
    """Estimate speaker gender (Male ~80-165Hz vs Female ~170-310Hz) via F0 pitch autocorrelation."""
    median_f0 = _estimate_segment_f0_hz(mono_audio, sr, start_sec, end_sec)
    if median_f0 is None:
        return "female"
    return "male" if median_f0 < 168.0 else "female"


def suppress_center_vocals_stereo(stereo: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Vectorized 2D-STFT Mid-Side vocal suppressor (~40x faster than Python loop): preserves bass (<190Hz) & stereo BGM/SFX."""
    if stereo.ndim != 2 or stereo.shape[1] < 2 or stereo.shape[0] < 4096:
        return stereo * 0.35

    left = stereo[:, 0]
    right = stereo[:, 1]
    diff_energy = float(np.mean((left - right) ** 2))
    mid_energy = float(np.mean(((left + right) * 0.5) ** 2)) + 1e-9
    is_true_stereo = (diff_energy / mid_energy) > 0.02

    n = stereo.shape[0]
    win_len = 2048
    hop = 512  # win_len == 4 * hop -> exact 4-phase contiguous overlap-add!
    window = np.hanning(win_len).astype(np.float32)
    win_sq = window * window
    freqs = np.fft.rfftfreq(win_len, d=1.0 / sr)

    mid_mask = np.ones_like(freqs, dtype=np.float32)
    vocal_band = (freqs >= 200.0) & (freqs <= 4000.0)
    transition_low = (freqs >= 130.0) & (freqs < 200.0)
    transition_high = (freqs > 4000.0) & (freqs <= 5500.0)

    atten = 0.12 if is_true_stereo else 0.24
    mid_mask[vocal_band] = atten
    mid_mask[transition_low] = np.linspace(0.95, atten, int(np.sum(transition_low)), dtype=np.float32)
    mid_mask[transition_high] = np.linspace(atten, 0.78, int(np.sum(transition_high)), dtype=np.float32)

    pad_len = win_len
    raw_padded = n + 2 * pad_len
    rem = (raw_padded - win_len) % hop
    extra_tail = (hop - rem) % hop
    l_pad = np.pad(left, (pad_len, pad_len + extra_tail))
    r_pad = np.pad(right, (pad_len, pad_len + extra_tail))

    l_frames = np.lib.stride_tricks.sliding_window_view(l_pad, win_len)[::hop] * window
    r_frames = np.lib.stride_tricks.sliding_window_view(r_pad, win_len)[::hop] * window

    mid_frames = 0.5 * (l_frames + r_frames)
    side_boost = 0.5 * (l_frames - r_frames) * (1.12 if is_true_stereo else 1.0)

    mid_spec = np.fft.rfft(mid_frames, axis=-1) * mid_mask[None, :]
    mid_clean = np.fft.irfft(mid_spec, n=win_len, axis=-1).astype(np.float32)

    rec_l = (mid_clean + side_boost) * window
    rec_r = (mid_clean - side_boost) * window

    n_frames = rec_l.shape[0]
    n_phases = win_len // hop  # 4
    out_blocks = n_frames + n_phases - 1
    out_l_2d = np.zeros((out_blocks, hop), dtype=np.float32)
    out_r_2d = np.zeros((out_blocks, hop), dtype=np.float32)
    norm_2d = np.zeros((out_blocks, hop), dtype=np.float32)

    for ph in range(n_phases):
        c0, c1 = ph * hop, (ph + 1) * hop
        out_l_2d[ph : ph + n_frames] += rec_l[:, c0:c1]
        out_r_2d[ph : ph + n_frames] += rec_r[:, c0:c1]
        norm_2d[ph : ph + n_frames] += win_sq[c0:c1]

    out_l = out_l_2d.reshape(-1)
    out_r = out_r_2d.reshape(-1)
    norm_w = norm_2d.reshape(-1)

    valid = norm_w > 1e-6
    out_l[valid] /= norm_w[valid]
    out_r[valid] /= norm_w[valid]

    res = np.column_stack([out_l[pad_len : pad_len + n], out_r[pad_len : pad_len + n]])
    return np.clip(res, -1.0, 1.0).astype(np.float32)


def _prepare_expressive_tts_text(
    raw_text: str,
    target_lang: str,
    continues_next: bool = False,
) -> str:
    """
    Preserves & enriches expressive punctuation (`?`, `!`, `…`, `,`) and natural breath pauses
    so Neural & Acting TTS engines deliver genuine human intonation, emotion, and emphasis!
    Avoids forcing hard full-stop periods on mid-sentence fragments (`continues_next=True`)
    so consecutive movie lines flow smoothly instead of sounding stiff/chopped.
    """
    text = (raw_text or "").strip()
    if not text:
        return ""
    if target_lang in LATIN_LANGS:
        text = FOREIGN_FOR_LATIN_RE.sub(" ", text)
    # Strip only leading bullets/dashes, NEVER strip ending `.`, `?`, `!`, `…`!
    text = re.sub(r"\s+", " ", text).lstrip(" -–—•·").strip()
    if not any(ch.isalnum() or ord(ch) >= 0x0590 for ch in text):
        return ""

    # Insert subtle natural breath comma on long breathless Vietnamese/English clauses
    if target_lang == "vi" and "," not in text and ";" not in text and len(text.split()) >= 11:
        text = re.sub(
            r"\s+(nhưng|vì vậy|tuy nhiên|cho nên|để rồi|bởi vì|trong khi|mà còn|thế nhưng)\s+",
            r", \1 ",
            text,
            count=1,
            flags=re.IGNORECASE,
        )
    elif target_lang == "en" and "," not in text and len(text.split()) >= 12:
        text = re.sub(
            r"\s+(but|because|however|while|although|though)\s+",
            r", \1 ",
            text,
            count=1,
            flags=re.IGNORECASE,
        )

    # Ensure ending intonation punctuation exists without forcing dead-stops on mid-sentence clauses
    if text[-1] not in ".?!…？！。,，":
        if QUESTION_TAIL_RE.search(text):
            text = f"{text}?"
        elif EXCITED_WORDS_RE.search(text) or ANGRY_INTENSE_RE.search(text):
            text = f"{text}!"
        elif continues_next:
            # Keep phrasing open/flowing into the next segment!
            if target_lang in LATIN_LANGS:
                text = f"{text},"
        elif target_lang not in ("th", "zh", "ja", "lo", "km"):
            text = f"{text}."
    return text


def _compute_segment_prosody(
    text: str,
    seg_idx: int,
    energy_ratio: float,
    base_rate: int,
    emotion_style: str,
    char_pitch_offset_hz: int = 0,
    emotion_override: Optional[str] = None,
) -> tuple[str, str, str, str, float]:
    """
    Computes dynamic `(rate_str, pitch_str, volume_str, acting_instruction, emotion_gain_scale)`
    per sentence from explicit per-line character emotion override OR original actor vocal energy + F0 timbre!
    """
    rate_d = base_rate
    pitch_d = char_pitch_offset_hz
    vol_d = 2
    emo_gain = 1.0

    # Subtle human conversational micro-cadence across consecutive sentences
    cadence_cycle = (-1, +2, 0, +1, -2)
    pitch_d += cadence_cycle[seg_idx % len(cadence_cycle)]

    is_question = text.endswith(("?", "？")) or bool(QUESTION_TAIL_RE.search(text))
    is_angry = bool(ANGRY_INTENSE_RE.search(text))
    is_exclaim = text.endswith(("!", "！")) or bool(EXCITED_WORDS_RE.search(text))
    is_deep_sad = "..." in text or "…" in text or bool(SAD_OR_DEEP_WORDS_RE.search(text))

    # Style baseline
    if emotion_style == "storytelling_warm":
        rate_d -= 4
        pitch_d -= 3
        acting_note = "Read with warm, heartfelt storytelling emotion, gentle pauses, and deep empathy."
    elif emotion_style == "energetic_viral":
        rate_d += 4
        pitch_d += 3
        vol_d += 6
        acting_note = "Read with vibrant, engaging creator energy, punchy keyword emphasis, and lively intonation."
    elif emotion_style == "dramatic_cinema":
        rate_d -= 2
        pitch_d -= 4
        vol_d += 5
        acting_note = "Read like a dramatic movie trailer / cinema narrator with suspense, weight, and crisp emphasis."
    elif emotion_style == "calm_documentary":
        rate_d -= 2
        pitch_d -= 1
        acting_note = "Read like an articulate, calm National Geographic documentary narrator with clear emphasis."
    else:
        acting_note = "Read naturally like a real voice actor performing a character in a movie with authentic emotion and breathing."

    # Explicit per-line character acting override takes top priority!
    ov = (emotion_override or "auto").lower()
    if ov == "angry":
        rate_d += 6
        pitch_d += 6
        vol_d += 12
        emo_gain = 1.18
        acting_note += " Deliver with fierce anger, sharp confrontation, and forceful dramatic intensity!"
    elif ov == "sad":
        rate_d -= 8
        pitch_d -= 5
        vol_d -= 6
        emo_gain = 0.83
        acting_note += " Deliver with deep sorrow, tender vulnerability, and slow emotional weight."
    elif ov == "excited":
        rate_d += 5
        pitch_d += 6
        vol_d += 10
        emo_gain = 1.14
        acting_note += " Deliver with high excitement, surprise, and bright expressive energy!"
    elif ov == "whisper":
        rate_d -= 9
        pitch_d -= 4
        vol_d -= 10
        emo_gain = 0.76
        acting_note += " Deliver softly, intimately, and gently like a close confidential murmur."
    elif ov == "dramatic":
        rate_d -= 4
        pitch_d -= 5
        vol_d += 7
        emo_gain = 1.10
        acting_note += " Deliver with deep cinematic authority, suspense, and serious gravitas."
    # Otherwise mirror original actor's real vocal intensity & character emotion!
    elif is_angry or (is_exclaim and energy_ratio > 1.32):
        rate_d += 5
        pitch_d += 5
        vol_d += 10
        emo_gain = 1.15
        acting_note += " Character is angry, urgent, or confronting someone — deliver with strong intensity and sharp emphasis!"
    elif is_deep_sad:
        rate_d -= 7
        pitch_d -= 4
        vol_d -= 5
        emo_gain = 0.85
        acting_note += " Character is emotional, apologetic, or sorrowful — soften voice, slow down, and linger with feeling."
    elif is_exclaim or energy_ratio > 1.28:
        rate_d += 4
        pitch_d += 5
        vol_d += 8
        emo_gain = 1.11
        acting_note += " Character is excited or shocked — project lively, expressive energy!"
    elif is_question:
        pitch_d += 4
        emo_gain = 1.03
        acting_note += " Character is asking a question — use natural rising curiosity inflection."
    elif energy_ratio < 0.65:
        rate_d -= 6
        pitch_d -= 3
        vol_d -= 6
        emo_gain = 0.84
        acting_note += " Original actor speaks softly or intimately — keep voice gentle and close."

    rate_clamped = max(-22, min(32, rate_d))
    pitch_clamped = max(-12, min(14, pitch_d))
    vol_clamped = max(-12, min(20, vol_d))
    return f"{rate_clamped:+d}%", f"{pitch_clamped:+d}Hz", f"{vol_clamped:+d}%", acting_note, emo_gain


def _master_voice_audio(samples: np.ndarray, emotion_gain_scale: float = 1.0) -> np.ndarray:
    if samples.size == 0:
        return samples
    audio = samples.astype(np.float32)
    if _VOICE_MASTER_BOARD is not None:
        try:
            audio = _VOICE_MASTER_BOARD(audio, SAMPLE_RATE).astype(np.float32)
        except Exception:
            pass
    # Preserve real character loudness dynamics (soft/sad vs normal vs dramatic/angry) instead of flattening all lines!
    rms = float(np.sqrt(np.mean(audio * audio)))
    if rms > 1e-4:
        target_rms = 0.215 * max(0.76, min(1.22, float(emotion_gain_scale)))
        gain = min(2.2, max(0.70, target_rms / rms))
        audio = audio * gain
    peak = float(np.max(np.abs(audio)))
    if peak > 0.92:
        audio = np.tanh(audio * (1.05 / peak)) * 0.91
    return np.clip(audio, -0.96, 0.96).astype(np.float32)


def _trim_silence(samples: np.ndarray, threshold: float = 0.0040) -> np.ndarray:
    if samples.size == 0:
        return samples
    active = np.where(np.abs(samples) > threshold)[0]
    if active.size == 0:
        return np.zeros(0, dtype=np.float32)
    # Keep natural 35ms onset & 70ms release breath tail + smooth cosine edge fades so words NEVER sound chopped!
    pad_head = int(0.035 * SAMPLE_RATE)
    pad_tail = int(0.070 * SAMPLE_RATE)
    s = max(0, int(active[0]) - pad_head)
    e = min(samples.size, int(active[-1]) + pad_tail)
    clipped = samples[s:e].astype(np.float32, copy=True)
    fade_in = min(int(0.012 * SAMPLE_RATE), clipped.size // 4)
    fade_out = min(int(0.024 * SAMPLE_RATE), clipped.size // 3)
    if fade_in > 4:
        t_in = np.linspace(0.0, np.pi, fade_in, dtype=np.float32)
        clipped[:fade_in] *= 0.5 * (1.0 - np.cos(t_in))
    if fade_out > 4:
        t_out = np.linspace(0.0, np.pi, fade_out, dtype=np.float32)
        clipped[-fade_out:] *= 0.5 * (1.0 + np.cos(t_out))
    return clipped


async def _try_gemini_acting_tts(
    text: str,
    gender: str,
    acting_note: str,
    api_key: str,
    out_raw_wav: Path,
) -> bool:
    """Calls Gemini 2.5 Native Audio Acting TTS (`gemini-2.5-flash-preview-tts`) for real human acting!"""
    if not api_key:
        return False
    voice_name = "Aoede" if gender == "female" else "Charon"
    prompt_txt = f"[{acting_note}]\n{text}"
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent"
    try:
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt_txt}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": voice_name}
                            }
                        },
                    },
                },
            )
            if resp.status_code != 200:
                return False
            part = (
                resp.json()
                .get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("inlineData", {})
            )
            b64 = part.get("data")
            if not b64:
                return False
            pcm_bytes = base64.b64decode(b64)
            pcm_24k = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            tmp_24k = out_raw_wav.with_name(out_raw_wav.stem + "_24k.wav")
            await asyncio.to_thread(sf.write, str(tmp_24k), pcm_24k, 24000, subtype="PCM_16")
            ffmpeg, _ = ensure_ffmpeg()
            await asyncio.to_thread(
                run_cmd,
                [ffmpeg, "-y", "-i", str(tmp_24k), "-ac", "1", "-ar", str(SAMPLE_RATE), "-acodec", "pcm_s16le", str(out_raw_wav)],
            )
            tmp_24k.unlink(missing_ok=True)
            return out_raw_wav.exists() and out_raw_wav.stat().st_size > 200
    except Exception:
        return False


async def _try_openai_acting_tts(
    text: str,
    gender: str,
    acting_note: str,
    api_key: str,
    base_url: str,
    out_mp3: Path,
) -> bool:
    """Calls OpenAI `gpt-4o-mini-tts` with acting instructions!"""
    if not api_key:
        return False
    voice_name = "coral" if gender == "female" else "ash"
    clean_base = (base_url or "https://api.openai.com/v1").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                f"{clean_base}/audio/speech",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-4o-mini-tts",
                    "voice": voice_name,
                    "input": text,
                    "instructions": acting_note,
                    "response_format": "mp3",
                },
            )
            if resp.status_code != 200 or len(resp.content) < 200:
                return False
            out_mp3.write_bytes(resp.content)
            return True
    except Exception:
        return False


def _decode_mp3_to_mono_44k(mp3_path: Path, fallback_wav_path: Path) -> np.ndarray:
    """Fast C++ in-process MP3 -> 44.1kHz mono float32 decode via Pedalboard (zero ffmpeg subprocess overhead!)."""
    if PbAudioFile is not None:
        try:
            with PbAudioFile(str(mp3_path)).resampled_to(SAMPLE_RATE) as af:
                arr = af.read(af.frames)
            if arr.size > 0:
                mono = arr[0] if arr.shape[0] == 1 else np.mean(arr, axis=0)
                return mono.astype(np.float32)
        except Exception:
            pass

    ffmpeg, _ = ensure_ffmpeg()
    run_cmd(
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
            str(fallback_wav_path),
        ]
    )
    raw_audio, _ = sf.read(str(fallback_wav_path), dtype="float32")
    return raw_audio.reshape(-1).astype(np.float32)


async def _synthesize_one_tts(
    seg: SegmentItem,
    seg_idx: int,
    tts_dir: Path,
    voice_id: str,
    gender: str,
    target_lang: str,
    energy_ratio: float,
    options: JobOptions,
    gemini_key: str,
    openai_key: str,
    openai_base: str,
    sem: asyncio.Semaphore,
    char_pitch_offset_hz: int = 0,
    continues_next: bool = False,
) -> tuple[int, Optional[Path]]:
    spoken_raw = seg.extra_translations.get(target_lang) or seg.vi_text or ""
    text = _prepare_expressive_tts_text(spoken_raw, target_lang, continues_next=continues_next)
    if not text:
        return seg.id, None

    emo_ov = seg.emotion_override or "auto"
    rate_str, pitch_str, vol_str, acting_note, emo_gain = _compute_segment_prosody(
        text=text,
        seg_idx=seg_idx,
        energy_ratio=energy_ratio,
        base_rate=options.base_speech_rate,
        emotion_style=options.emotion_style,
        char_pitch_offset_hz=char_pitch_offset_hz,
        emotion_override=emo_ov,
    )

    mp3_path = tts_dir / f"seg_{seg.id:04d}.mp3"
    wav_path = tts_dir / f"seg_{seg.id:04d}_trim.wav"

    cache_sig = f"v5|{options.tts_engine}|{voice_id}|{gender}|{emo_ov}|{rate_str}|{pitch_str}|{vol_str}|{emo_gain:.2f}|{text}"
    cache_key = hashlib.sha1(cache_sig.encode("utf-8")).hexdigest()
    cached_wav = TTS_CACHE_DIR / f"{cache_key}.wav"
    if cached_wav.exists() and cached_wav.stat().st_size > 256:
        try:
            await asyncio.to_thread(shutil.copyfile, cached_wav, wav_path)
            return seg.id, wav_path
        except Exception:
            pass

    async with sem:
        if cached_wav.exists() and cached_wav.stat().st_size > 256:
            try:
                await asyncio.to_thread(shutil.copyfile, cached_wav, wav_path)
                return seg.id, wav_path
            except Exception:
                pass

        used_cloud_wav = False
        if options.tts_engine == "gemini_tts" and gemini_key:
            used_cloud_wav = await _try_gemini_acting_tts(text, gender, acting_note, gemini_key, wav_path)

        used_cloud_mp3 = False
        if not used_cloud_wav and options.tts_engine == "openai_tts" and openai_key:
            used_cloud_mp3 = await _try_openai_acting_tts(text, gender, acting_note, openai_key, openai_base, mp3_path)

        if not used_cloud_wav and not used_cloud_mp3:
            sibling_voices = [
                v["id"] for v in SUPPORTED_VOICES if v["lang"] == target_lang and v["id"] != voice_id
            ]
            alt_voice = sibling_voices[0] if sibling_voices else voice_id
            attempt_specs = [
                (voice_id, rate_str, pitch_str, vol_str),
                (voice_id, rate_str, pitch_str, vol_str),
                (voice_id, "+0%", "+0Hz", "+0%"),
                (alt_voice, rate_str, "+0Hz", "+0%"),
            ]
            for attempt, (v_try, r_try, p_try, vol_try) in enumerate(attempt_specs):
                try:
                    ev_voice, ev_rate, ev_pitch = resolve_edge_voice_preset(v_try, r_try, p_try)
                    comm = edge_tts.Communicate(
                        text=text,
                        voice=ev_voice,
                        rate=ev_rate,
                        pitch=ev_pitch,
                        volume=vol_try,
                    )
                    await comm.save(str(mp3_path))
                    if mp3_path.exists() and mp3_path.stat().st_size > 100:
                        break
                except Exception:
                    await asyncio.sleep(0.45 * (attempt + 1))
            else:
                return seg.id, None

        if used_cloud_wav:
            raw_audio, _ = await asyncio.to_thread(sf.read, str(wav_path), dtype="float32")
        else:
            raw_audio = await asyncio.to_thread(_decode_mp3_to_mono_44k, mp3_path, wav_path)

        trimmed = _trim_silence(raw_audio)
        if trimmed.size == 0:
            return seg.id, None
        mastered = await asyncio.to_thread(_master_voice_audio, trimmed, emo_gain)
        await asyncio.to_thread(sf.write, str(wav_path), mastered, SAMPLE_RATE, subtype="PCM_16")
        await asyncio.to_thread(_cache_wav, cached_wav, wav_path)
        return seg.id, wav_path


def _time_stretch_wav(in_wav: Path, out_wav: Path, speed: float) -> np.ndarray:
    clamped = max(0.58, min(1.85, speed))
    if pb_time_stretch is not None:
        try:
            raw, _ = sf.read(str(in_wav), dtype="float32")
            stretched = pb_time_stretch(
                raw.reshape(-1).astype(np.float32),
                SAMPLE_RATE,
                stretch_factor=float(clamped),
                pitch_shift_in_semitones=0.0,
                high_quality=True,
                transient_mode="crisp",
                retain_phase_continuity=True,
                preserve_formants=True,
            ).reshape(-1)
            stretched = _master_voice_audio(stretched)
            sf.write(str(out_wav), stretched, SAMPLE_RATE, subtype="PCM_16")
            return stretched
        except Exception:
            pass

    ffmpeg, _ = ensure_ffmpeg()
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
    stretched = _master_voice_audio(stretched)
    sf.write(str(out_wav), stretched, SAMPLE_RATE, subtype="PCM_16")
    return stretched


async def synthesize_single_line_preview(
    raw_text: str,
    target_lang: str = "vi",
    voice_id: str = "",
    gender: str = "female",
    emotion_override: str = "auto",
    base_speech_rate: int = 0,
) -> bytes:
    """Synthesizes a single dialogue line with v9.0 character emotion + studio mastering (<0.9s) and returns WAV bytes."""
    import io
    import tempfile

    text = _prepare_expressive_tts_text(raw_text, target_lang, continues_next=False)
    if not text:
        raise ValueError("Câu thoại đang trống.")
    resolved_voice = _resolve_voice_for_target(voice_id, target_lang, gender if gender in ("female", "male") else None)
    rate_str, pitch_str, vol_str, _, emo_gain = _compute_segment_prosody(
        text=text,
        seg_idx=0,
        energy_ratio=1.0,
        base_rate=base_speech_rate,
        emotion_style="auto_expressive",
        char_pitch_offset_hz=0,
        emotion_override=emotion_override,
    )
    cache_sig = f"v5|preview|{resolved_voice}|{gender}|{emotion_override}|{rate_str}|{pitch_str}|{vol_str}|{emo_gain:.2f}|{text}"
    cache_key = hashlib.sha1(cache_sig.encode("utf-8")).hexdigest()
    cached_wav = TTS_CACHE_DIR / f"{cache_key}.wav"
    if cached_wav.exists() and cached_wav.stat().st_size > 256:
        return cached_wav.read_bytes()

    with tempfile.TemporaryDirectory(prefix="novacut_line_prev_") as td:
        td_p = Path(td)
        mp3_p = td_p / "line.mp3"
        wav_p = td_p / "line.wav"
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                r_try = rate_str if attempt < 2 else "+0%"
                p_try = pitch_str if attempt < 2 else "+0Hz"
                v_try = vol_str if attempt < 2 else "+0%"
                ev_voice, ev_rate, ev_pitch = resolve_edge_voice_preset(resolved_voice, r_try, p_try)
                comm = edge_tts.Communicate(text=text, voice=ev_voice, rate=ev_rate, pitch=ev_pitch, volume=v_try)
                await comm.save(str(mp3_p))
                if mp3_p.exists() and mp3_p.stat().st_size > 100:
                    last_err = None
                    break
            except Exception as exc:
                last_err = exc
                await asyncio.sleep(0.35 * (attempt + 1))
        if last_err is not None or not mp3_p.exists():
            raise RuntimeError(f"Không thể kết nối giọng đọc thử: {last_err}")
        raw_audio = await asyncio.to_thread(_decode_mp3_to_mono_44k, mp3_p, wav_p)
        trimmed = _trim_silence(raw_audio)
        mastered = await asyncio.to_thread(_master_voice_audio, trimmed, emo_gain)
        buf = io.BytesIO()
        sf.write(buf, mastered, SAMPLE_RATE, format="WAV", subtype="PCM_16")
        wav_bytes = buf.getvalue()
        await asyncio.to_thread(_cache_wav, cached_wav, wav_bytes)
        return wav_bytes


async def build_dubbed_audio(
    source_video: Path,
    segments: list[SegmentItem],
    options: JobOptions,
    job_dir: Path,
    has_orig_audio: bool = True,
    video_duration: float = 0.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    out_wav_name: str = "mixed_dub.wav",
    tts_subdir_name: str = "tts_clips",
) -> Path:
    tts_dir = job_dir / tts_subdir_name
    tts_dir.mkdir(parents=True, exist_ok=True)

    orig_wav = job_dir / "orig_44k.wav"
    if has_orig_audio and not orig_wav.exists():
        await asyncio.to_thread(extract_audio_wav, source_video, orig_wav, SAMPLE_RATE, 2)

    base_voice = _resolve_voice_for_target(options.voice_id, options.target_lang)
    options.voice_id = base_voice
    sem = asyncio.Semaphore(6 if options.tts_engine in ("gemini_tts", "openai_tts") else 24)
    total = max(1, len(segments))
    completed_count = 0

    # Resolve optional Cloud Acting TTS credentials from inline options or AI Hub
    gem_creds = oa_creds = None
    if options.tts_engine == "gemini_tts":
        gem_creds = resolve_active_llm_credentials(
            "gemini", inline_api_key=options.api_key if options.translation_engine == "gemini" else None
        )
    elif options.tts_engine == "openai_tts":
        use_inline = options.translation_engine == "openai"
        oa_creds = resolve_active_llm_credentials(
            "openai", inline_api_key=options.api_key if use_inline else None,
            inline_base_url=options.api_base_url if use_inline else None,
        )
    gemini_key = gem_creds["api_key"] if gem_creds else ""
    openai_key = oa_creds["api_key"] if oa_creds else ""
    openai_base = oa_creds["base_url"] if oa_creds else "https://api.openai.com/v1"

    def _analyze_speakers_and_energy() -> tuple[dict[int, str], dict[int, str], dict[int, float], dict[int, int]]:
        voices_out: dict[int, str] = {}
        genders_out: dict[int, str] = {}
        rms_map: dict[int, float] = {}
        f0_map: dict[int, float] = {}
        has_wav = has_orig_audio and orig_wav.exists()
        f_pitch = sf.SoundFile(str(orig_wav), "r") if has_wav else None
        try:
            for idx, seg in enumerate(segments):
                chosen_gender: Optional[str] = seg.speaker_gender
                seg_rms = 0.05
                if f_pitch is not None:
                    s0 = max(0, min(len(f_pitch), int(seg.start * SAMPLE_RATE)))
                    s1 = max(s0, min(len(f_pitch), int(min(seg.end, seg.start + 4.5) * SAMPLE_RATE)))
                    if s1 - s0 > int(0.15 * SAMPLE_RATE):
                        f_pitch.seek(s0)
                        sl = f_pitch.read(s1 - s0, dtype="float32", always_2d=True)
                        mono_sl = np.mean(sl, axis=1)
                        seg_rms = float(np.sqrt(np.mean(mono_sl * mono_sl))) + 1e-6
                        est_f0 = _estimate_segment_f0_hz(mono_sl, SAMPLE_RATE, 0.0, (s1 - s0) / SAMPLE_RATE)
                        if est_f0 is not None:
                            f0_map[seg.id] = est_f0
                            if options.voice_mode == "auto_gender" and chosen_gender not in ("female", "male"):
                                chosen_gender = "male" if est_f0 < 168.0 else "female"

                if chosen_gender not in ("female", "male"):
                    if options.voice_mode == "alternating":
                        chosen_gender = "female" if idx % 2 == 0 else "male"
                    else:
                        v_meta = next((v for v in SUPPORTED_VOICES if v["id"] == base_voice), None)
                        chosen_gender = v_meta["gender"] if v_meta else "female"
                seg.speaker_gender = chosen_gender  # type: ignore[assignment]
                genders_out[seg.id] = chosen_gender
                rms_map[seg.id] = seg_rms
                if getattr(seg, "voice_override", None):
                    voice_for_seg = str(seg.voice_override)
                else:
                    voice_for_seg = (
                        _resolve_voice_for_target(base_voice, options.target_lang, chosen_gender)
                        if options.voice_mode in ("auto_gender", "alternating")
                        else _resolve_voice_for_target(base_voice, options.target_lang)
                    )
                voices_out[seg.id] = voice_for_seg
        finally:
            if f_pitch is not None:
                f_pitch.close()

        med_rms = float(np.median(list(rms_map.values()))) if rms_map else 0.05
        med_rms = max(1e-4, med_rms)
        energy_ratios = {sid: float(r / med_rms) for sid, r in rms_map.items()}

        # Compute per-character subtle timbre pitch offset (±4Hz) relative to same-gender median F0!
        gender_med_f0: dict[str, float] = {}
        for g_key in ("female", "male"):
            vals = [f0_map[s.id] for s in segments if genders_out.get(s.id) == g_key and s.id in f0_map]
            gender_med_f0[g_key] = float(np.median(vals)) if vals else (215.0 if g_key == "female" else 130.0)
        pitch_offsets: dict[int, int] = {}
        for seg in segments:
            if seg.id in f0_map:
                ref_f0 = gender_med_f0.get(genders_out.get(seg.id, "female"), 180.0)
                rel_ratio = (f0_map[seg.id] - ref_f0) / max(30.0, ref_f0)
                pitch_offsets[seg.id] = max(-4, min(4, int(round(rel_ratio * 14.0))))
            else:
                pitch_offsets[seg.id] = 0

        return voices_out, genders_out, energy_ratios, pitch_offsets

    seg_voices, seg_genders, seg_energies, seg_pitch_offsets = await asyncio.to_thread(_analyze_speakers_and_energy)
    wav_map: dict[int, Optional[Path]] = {}

    async def _wrapped(idx: int, seg: SegmentItem) -> None:
        nonlocal completed_count
        v_id = seg_voices[seg.id]
        gen = seg_genders[seg.id]
        en_r = seg_energies.get(seg.id, 1.0)
        p_off = seg_pitch_offsets.get(seg.id, 0)
        continues_next = False
        if idx + 1 < len(segments):
            nxt = segments[idx + 1]
            if (nxt.start - seg.end) <= 0.38 and seg_genders.get(nxt.id) == gen:
                continues_next = True
        seg_id, wpath = await _synthesize_one_tts(
            seg=seg,
            seg_idx=idx,
            tts_dir=tts_dir,
            voice_id=v_id,
            gender=gen,
            target_lang=options.target_lang,
            energy_ratio=en_r,
            options=options,
            gemini_key=gemini_key,
            openai_key=openai_key,
            openai_base=openai_base,
            sem=sem,
            char_pitch_offset_hz=p_off,
            continues_next=continues_next,
        )
        wav_map[seg_id] = wpath
        completed_count += 1
        if progress_cb:
            pct = min(82, int(completed_count * 80 / total))
            progress_cb(pct, f"🎙️ Đang thu âm giọng AI rõ chữ ({options.target_lang.upper()} • {completed_count}/{total} câu)...")

    tasks = [asyncio.create_task(_wrapped(i, s)) for i, s in enumerate(segments)]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    missing = [
        str(i + 1) for i, seg in enumerate(segments)
        if not wav_map.get(seg.id)
        and _prepare_expressive_tts_text(seg.extra_translations.get(options.target_lang) or seg.vi_text or "", options.target_lang)
    ]
    if missing:
        raise RuntimeError(f"Chưa thu được {len(missing)} câu lồng tiếng (câu {', '.join(missing[:5])}). Kiểm tra kết nối và thử lại.")

    if progress_cb:
        msg = (
            "Đang tách lọc giọng gốc giữ nhạc nền & trộn luồng âm thanh ấm phòng thu..."
            if options.vocal_isolation
            else "Đang căn nhịp tự nhiên & trộn âm thanh rõ chữ (Studio Streaming Mixer)..."
        )
        progress_cb(85, msg)

    def _mix_streaming() -> Path:
        n_segs = len(segments)
        # Pre-pass: estimate stretch speeds and parallelize CPU time-stretching across 6 worker threads!
        est_cursor = 0.0
        stretch_jobs: list[tuple[Path, Path, float]] = []
        for i, seg in enumerate(segments):
            wpath = wav_map.get(seg.id)
            if not wpath or not wpath.exists():
                continue
            t_st = max(seg.start, est_cursor)
            o_dur = max(0.40, seg.end - seg.start)
            t_dur = sf.info(str(wpath)).frames / float(SAMPLE_RATE)
            if t_dur <= 0.02:
                continue
            if i + 1 < n_segs:
                nxt_b = max(t_st + 0.40, segments[i + 1].start - 0.045)
                al_dur = min(nxt_b - t_st, o_dur + 2.35)
            else:
                end_b = max(video_duration, seg.end + 1.80)
                al_dur = min(max(0.5, end_b - t_st), o_dur + 2.35)
            al_dur = max(0.35, al_dur)
            spd = 1.0
            if t_dur > al_dur * 1.04:
                spd = min(options.max_auto_speed, t_dur / al_dur)
                if spd > 1.04:
                    st_path = tts_dir / f"seg_{seg.id:04d}_stretch_{int(round(spd * 100))}.wav"
                    stretch_jobs.append((wpath, st_path, spd))
            est_cursor = t_st + (t_dur / max(1.0, spd)) + 0.055

        if stretch_jobs:
            with ThreadPoolExecutor(max_workers=min(6, len(stretch_jobs))) as st_pool:
                list(st_pool.map(lambda job_args: _time_stretch_wav(job_args[0], job_args[1], job_args[2]), stretch_jobs))

        placed_meta: list[tuple[int, int, Path]] = []
        cursor_sec = 0.0

        for i, seg in enumerate(segments):
            wpath = wav_map.get(seg.id)
            if not wpath or not wpath.exists():
                seg.dub_start = seg.start
                seg.dub_end = seg.end
                seg.speed_factor = 1.0
                continue

            target_start = max(seg.start, cursor_sec)
            orig_dur = max(0.40, seg.end - seg.start)

            w_info = sf.info(str(wpath))
            tts_dur = w_info.frames / float(SAMPLE_RATE)
            if tts_dur <= 0.02:
                continue

            if i + 1 < n_segs:
                next_boundary = max(target_start + 0.40, segments[i + 1].start - 0.045)
                allowed_dur = min(next_boundary - target_start, orig_dur + 2.35)
            else:
                end_bound = max(video_duration, seg.end + 1.80)
                allowed_dur = min(max(0.5, end_bound - target_start), orig_dur + 2.35)

            allowed_dur = max(0.35, allowed_dur)
            final_clip_path = wpath
            speed = 1.0
            if tts_dur > allowed_dur * 1.04:
                speed = min(options.max_auto_speed, tts_dur / allowed_dur)
                if speed > 1.04:
                    stretched_path = tts_dir / f"seg_{seg.id:04d}_stretch_{int(round(speed * 100))}.wav"
                    if not stretched_path.exists():
                        _time_stretch_wav(wpath, stretched_path, speed)
                    final_clip_path = stretched_path

            final_frames = sf.info(str(final_clip_path)).frames
            actual_dur = final_frames / float(SAMPLE_RATE)
            s_idx = int(round(target_start * SAMPLE_RATE))
            e_idx = s_idx + final_frames

            seg.dub_start = round(target_start, 3)
            seg.dub_end = round(target_start + actual_dur, 3)
            seg.speed_factor = round(speed, 2)
            cursor_sec = target_start + actual_dur + 0.055
            placed_meta.append((s_idx, e_idx, final_clip_path))

        orig_total_frames = (
            sf.info(str(orig_wav)).frames
            if (has_orig_audio and orig_wav.exists())
            else int(max(1.0, video_duration) * SAMPLE_RATE)
        )
        max_end_sample = orig_total_frames
        if placed_meta:
            max_end_sample = max(max_end_sample, max(e for _, e, _ in placed_meta) + int(0.1 * SAMPLE_RATE))

        merged_intervals: list[list[int]] = []
        bridge_samples = int(0.55 * SAMPLE_RATE)
        lead_samples = int(0.10 * SAMPLE_RATE)
        tail_samples = int(0.18 * SAMPLE_RATE)
        for s_idx, e_idx, _ in placed_meta:
            ds = max(0, s_idx - lead_samples)
            de = min(max_end_sample, e_idx + tail_samples)
            if merged_intervals and ds - merged_intervals[-1][1] <= bridge_samples:
                merged_intervals[-1][1] = max(merged_intervals[-1][1], de)
            else:
                merged_intervals.append([ds, de])

        # Measure global loudness of original background audio for adaptive anti-masking ducking!
        orig_global_rms = 0.08
        if has_orig_audio and orig_wav.exists():
            try:
                with sf.SoundFile(str(orig_wav), "r") as sf_probe:
                    probe_frames = min(len(sf_probe), 25 * SAMPLE_RATE)
                    if len(sf_probe) > probe_frames * 2:
                        sf_probe.seek(len(sf_probe) // 4)
                    p_sl = sf_probe.read(probe_frames, dtype="float32", always_2d=True)
                    if p_sl.size:
                        orig_global_rms = max(0.02, float(np.sqrt(np.mean(p_sl * p_sl))))
            except Exception:
                pass

        zero_orig_ost = options.yt_reup_mode in ("shield_keep_sync", "full_fair_use_review")
        anti_cid = bool(options.anti_copyright_shield or zero_orig_ost)
        eff_vocal_iso = bool(options.vocal_isolation or anti_cid)
        if zero_orig_ost:
            idle_vol = 0.0 if options.yt_bgm_mood == "mute_bgm" else 0.24
            duck_vol = 0.0 if options.yt_bgm_mood == "mute_bgm" else 0.10
        else:
            idle_vol = min(float(options.orig_idle_volume), 0.52) if anti_cid else float(options.orig_idle_volume)
            # Adaptive anti-masking: scale duck_vol down on super-loud mastered MVs/YouTube tracks (rms > 0.14)
            loudness_scale = min(1.0, 0.12 / max(0.06, orig_global_rms))
            if anti_cid:
                duck_vol = min(0.14, float(options.orig_duck_volume) * loudness_scale)
            elif eff_vocal_iso:
                duck_vol = min(0.28, max(float(options.orig_duck_volume), 0.22) * loudness_scale)
            else:
                duck_vol = float(options.orig_duck_volume) * loudness_scale
        vi_gain = float(options.dub_volume) * (1.16 if zero_orig_ost else 1.12)

        out_wav = job_dir / out_wav_name
        block_frames = 60 * SAMPLE_RATE
        fade_ramp = int(0.12 * SAMPLE_RATE)

        bg_source_wav: Optional[Path] = None
        if zero_orig_ost:
            if options.yt_bgm_mood != "mute_bgm":
                ai_bgm_wav = job_dir / f"unique_ai_bgm_{options.yt_bgm_mood}.wav"
                req_dur = max_end_sample / float(SAMPLE_RATE) + 1.0
                if not ai_bgm_wav.exists() or sf.info(str(ai_bgm_wav)).frames < max_end_sample - SAMPLE_RATE:
                    generate_unique_cinema_bgm_wav(
                        ai_bgm_wav,
                        duration_sec=req_dur,
                        mood=options.yt_bgm_mood,
                        seed_hint=f"{job_dir.name}_{options.target_lang}",
                    )
                bg_source_wav = ai_bgm_wav
        elif has_orig_audio and orig_wav.exists():
            bg_source_wav = orig_wav

        bg_total_frames = sf.info(str(bg_source_wav)).frames if (bg_source_wav and bg_source_wav.exists()) else 0
        in_sf = sf.SoundFile(str(bg_source_wav), "r") if (bg_source_wav and bg_source_wav.exists()) else None
        clip_cursor_idx = 0
        n_placed = len(placed_meta)
        total_min_est = max(1, int(round(max_end_sample / float(60 * SAMPLE_RATE))))
        block_no = 0
        try:
            with sf.SoundFile(str(out_wav), "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16") as out_sf:
                pos = 0
                while pos < max_end_sample:
                    block_no += 1
                    cur_len = min(block_frames, max_end_sample - pos)
                    b_end = pos + cur_len

                    if in_sf is not None and pos < bg_total_frames:
                        raw_b = in_sf.read(min(cur_len, bg_total_frames - pos), dtype="float32", always_2d=True)
                        if raw_b.shape[1] == 1:
                            raw_b = np.repeat(raw_b, 2, axis=1)
                        elif raw_b.shape[1] > 2:
                            raw_b = raw_b[:, :2]
                        if raw_b.shape[0] < cur_len:
                            raw_b = np.vstack([raw_b, np.zeros((cur_len - raw_b.shape[0], 2), dtype=np.float32)])
                    else:
                        raw_b = np.zeros((cur_len, 2), dtype=np.float32)

                    gain_b = np.full(cur_len, idle_vol, dtype=np.float32)
                    speech_carve_mask = np.zeros(cur_len, dtype=np.float32)
                    has_speech_in_block = False
                    for ds, de in merged_intervals:
                        if de <= pos or ds >= b_end:
                            continue
                        has_speech_in_block = True
                        ls = max(0, ds - pos)
                        le = min(cur_len, de - pos)
                        gain_b[ls:le] = duck_vol
                        speech_carve_mask[ls:le] = 1.0
                        if ds >= pos and ls + fade_ramp <= cur_len:
                            gain_b[ls : ls + fade_ramp] = np.linspace(idle_vol, duck_vol, fade_ramp, dtype=np.float32)
                            speech_carve_mask[ls : ls + fade_ramp] = np.linspace(0.0, 1.0, fade_ramp, dtype=np.float32)
                        if de <= b_end and le - fade_ramp >= 0:
                            gain_b[le - fade_ramp : le] = np.linspace(duck_vol, idle_vol, fade_ramp, dtype=np.float32)
                            speech_carve_mask[le - fade_ramp : le] = np.linspace(1.0, 0.0, fade_ramp, dtype=np.float32)

                    if zero_orig_ost:
                        # `raw_b` is ALREADY 100% pure unique AI-synthesized cinema BGM (0% original vocals/OST)!
                        bg_b = raw_b * gain_b[:, None]
                    elif eff_vocal_iso and np.any(raw_b):
                        bg_b = suppress_center_vocals_stereo(raw_b, SAMPLE_RATE) * gain_b[:, None]
                    elif has_speech_in_block and np.any(raw_b):
                        carved_b = suppress_center_vocals_stereo(raw_b, SAMPLE_RATE)
                        m2 = speech_carve_mask[:, None]
                        blended_orig = raw_b * (1.0 - m2) + carved_b * m2
                        bg_b = blended_orig * gain_b[:, None]
                    else:
                        bg_b = raw_b * gain_b[:, None]

                    # Audio Content-ID Shield on residual original BGM/SFX stem ONLY (skip when already using pure AI BGM!)
                    if anti_cid and not zero_orig_ost and np.any(bg_b):
                        if pb_time_stretch is not None and cur_len >= 2048:
                            try:
                                shifted = pb_time_stretch(
                                    bg_b.T.astype(np.float32),
                                    SAMPLE_RATE,
                                    stretch_factor=1.0,
                                    pitch_shift_in_semitones=0.35,
                                    high_quality=False,
                                ).T
                                if shifted.shape[0] >= cur_len:
                                    bg_b = shifted[:cur_len]
                                else:
                                    bg_b = np.vstack([shifted, np.zeros((cur_len - shifted.shape[0], 2), dtype=np.float32)])
                            except Exception:
                                pass
                        # 0.9ms Stereo Haas phase micro-shift breaks L/R mono-sum acoustic correlation
                        haas_delay = 39
                        if cur_len > haas_delay * 2:
                            bg_b[haas_delay:, 1] = bg_b[:-haas_delay, 1] * 0.96 - bg_b[haas_delay:, 0] * 0.04

                    dub_b = np.zeros(cur_len, dtype=np.float32)
                    while clip_cursor_idx < n_placed and placed_meta[clip_cursor_idx][1] <= pos:
                        clip_cursor_idx += 1
                    for p_i in range(clip_cursor_idx, n_placed):
                        cs, ce, cpath = placed_meta[p_i]
                        if cs >= b_end:
                            break
                        if ce <= pos:
                            continue
                        clip_arr, _ = sf.read(str(cpath), dtype="float32")
                        if clip_arr.ndim > 1:
                            clip_arr = clip_arr[:, 0]
                        fl = min(int(0.015 * SAMPLE_RATE), clip_arr.size // 4)
                        if fl > 2:
                            fc_arr = np.linspace(0.0, 1.0, fl, dtype=np.float32)
                            clip_arr[:fl] *= fc_arr
                            clip_arr[-fl:] *= fc_arr[::-1]

                        ov_s = max(pos, cs)
                        ov_e = min(b_end, ce)
                        if ov_e > ov_s:
                            dub_b[ov_s - pos : ov_e - pos] += clip_arr[ov_s - cs : ov_e - cs]

                    mixed_raw = bg_b + dub_b[:, None] * vi_gain
                    # Soft studio limiter preventing hard digital clipping distortion at 0 dBFS
                    peak_m = float(np.max(np.abs(mixed_raw))) if mixed_raw.size else 0.0
                    if peak_m > 0.95:
                        mixed_b = (np.tanh(mixed_raw * (1.02 / peak_m)) * 0.94).astype(np.float32)
                    else:
                        mixed_b = np.clip(mixed_raw, -0.96, 0.96).astype(np.float32)
                    out_sf.write(mixed_b)
                    pos = b_end
                    if progress_cb and total_min_est > 1:
                        mix_pct = min(99, 85 + int(block_no * 14 / total_min_est))
                        progress_cb(
                            mix_pct,
                            f"🎚️ Đang tách giọng gốc & trộn âm phòng thu ({min(block_no, total_min_est)}/{total_min_est} phút)...",
                        )
        finally:
            if in_sf is not None:
                in_sf.close()

        return out_wav

    mixed_wav = await asyncio.to_thread(_mix_streaming)
    return mixed_wav
