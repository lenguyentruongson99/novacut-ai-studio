from __future__ import annotations

import os
from pathlib import Path
import re
import threading
from typing import Callable, Optional

from faster_whisper import WhisperModel
import numpy as np
import soundfile as sf

from .config import MODELS_DIR
from .media_utils import extract_audio_wav
from .schemas import SegmentItem

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, WhisperModel] = {}

HALLUCINATION_PATTERNS = [
    # Chinese Bilibili / YouTube training artifacts
    re.compile(r"字幕由.*提供"),
    re.compile(r"请不吝点赞.*订阅"),
    re.compile(r"明镜与点点"),
    re.compile(r"优优独播剧场"),
    re.compile(r"谢谢观看|感谢观看"),
    # Vietnamese YouTube subtitle spam hallucinations (famous Whisper bug on music/silence!)
    re.compile(r"ghiền\s*mì\s*gõ", re.IGNORECASE),
    re.compile(r"la\s*la\s*school", re.IGNORECASE),
    re.compile(r"hãy\s*subscribe\s*cho\s*kênh", re.IGNORECASE),
    re.compile(r"đừng\s*quên\s*đăng\s*ký\s*kênh", re.IGNORECASE),
    re.compile(r"để không bỏ lỡ những video hấp dẫn", re.IGNORECASE),
    re.compile(r"phụ đề được thực hiện bởi", re.IGNORECASE),
    re.compile(r"cảm ơn các bạn đã theo dõi", re.IGNORECASE),
    # Global English / Japanese / Korean / European Amara & YouTube hallucinations
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"subtitles?\s+by\s+", re.IGNORECASE),
    re.compile(r"captioned\s+by\s+", re.IGNORECASE),
    re.compile(r"thanks?\s+for\s+watching", re.IGNORECASE),
    re.compile(r"thank\s+you\s+for\s+watching", re.IGNORECASE),
    re.compile(r"please\s+like\s+and\s+subscribe", re.IGNORECASE),
    re.compile(r"ご視聴ありがとうございました"),
    re.compile(r"チャンネル登録"),
    re.compile(r"구독과\s*좋아요"),
    re.compile(r"MBC\s*뉴스|SBS\s*뉴스|KBS\s*뉴스"),
    re.compile(r"^[\s\.,!?;:，。！？；：、…—\-~♪♫♬]+$"),
]

SPLIT_PUNCT = set("，。！？；,.!?;:")
NOISE_TAG_RE = re.compile(
    r"(\[(?:music|applause|laughter|âm nhạc|vỗ tay|cười|nhạc)\]"
    r"|\((?:music|applause|laughter|음악|박수)\)"
    r"|[♪♫♬]+)",
    re.IGNORECASE,
)


def _clean_spoken_text(raw: str) -> str:
    txt = NOISE_TAG_RE.sub(" ", raw or "")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def get_whisper_model(model_name: str) -> WhisperModel:
    with _MODEL_LOCK:
        if model_name not in _MODEL_CACHE:
            cpu_threads = max(4, os.cpu_count() or 8)
            _MODEL_CACHE[model_name] = WhisperModel(
                model_name,
                device="cpu",
                compute_type="int8",
                cpu_threads=cpu_threads,
                num_workers=2,
                download_root=str(MODELS_DIR),
            )
        return _MODEL_CACHE[model_name]


def _is_hallucination(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    for pat in HALLUCINATION_PATTERNS:
        if pat.search(t):
            return True
    tokens = t.lower().split()
    if len(tokens) >= 7 and len(set(tokens)) <= 2:
        return True
    return False


def prepare_clean_asr_audio_16k(
    source_video: Path,
    out_wav_16k: Path,
    orig_stereo_44k_cache: Optional[Path] = None,
) -> Path:
    """
    Pre-Whisper Studio Vocal Cleaner for Pure-Audio & Musical Videos:
    1. Extracts 44.1kHz stereo (caching `orig_44k.wav` so `dubber.py` reuses it at zero cost!).
    2. Detects stereo background music / accompaniment (`side_energy / mid_energy > 0.12`) and
       attenuates stereo BGM via STFT Mid-Side vocal isolation while preserving 100% of crisp
       consonants up to 7,600 Hz (`s, sh, t, k, f, th` critical for accurate spelling!).
    3. Downsamples cleanly to 16kHz mono with gentle high-pass rumble removal (<85Hz) and RMS normalization.
    """
    stereo_path = orig_stereo_44k_cache or out_wav_16k.with_name("orig_44k.wav")
    if not stereo_path.exists():
        extract_audio_wav(source_video, stereo_path, 44100, 2)

    info = sf.info(str(stereo_path))
    # For very long movies (>35 min), use fast ffmpeg highpass+lowpass vocal clarity filter directly
    if info.frames > 35 * 60 * 44100:
        extract_audio_wav(source_video, out_wav_16k, 16000, 1)
        return out_wav_16k

    stereo, sr = sf.read(str(stereo_path), dtype="float32", always_2d=True)
    if stereo.shape[0] < 2048:
        extract_audio_wav(source_video, out_wav_16k, 16000, 1)
        return out_wav_16k

    left = stereo[:, 0]
    right = stereo[:, 1] if stereo.shape[1] > 1 else stereo[:, 0]
    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)

    mid_e = float(np.mean(mid * mid)) + 1e-9
    side_e = float(np.mean(side * side))
    stereo_bgm_ratio = side_e / mid_e

    # If stereo music/SFX is present, run STFT Center-Vocal Extraction preserving sibilants (90Hz - 7600Hz)
    if stereo_bgm_ratio > 0.10 and mid.size >= 4096:
        win = 2048
        hop = 512
        w_fn = np.hanning(win).astype(np.float32)
        pad = win
        m_pad = np.pad(mid, (pad, pad))
        s_pad = np.pad(side, (pad, pad))
        out_pad = np.zeros_like(m_pad)
        norm_pad = np.zeros_like(m_pad)
        freqs = np.fft.rfftfreq(win, d=1.0 / sr)
        band_weight = np.ones_like(freqs, dtype=np.float32)
        band_weight[freqs < 85.0] = 0.08
        band_weight[(freqs >= 220.0) & (freqs <= 4800.0)] = 1.18

        for pos in range(0, m_pad.size - win, hop):
            M = np.fft.rfft(m_pad[pos : pos + win] * w_fn)
            S = np.fft.rfft(s_pad[pos : pos + win] * w_fn)
            mag_m = np.abs(M) + 1e-8
            mag_s = np.abs(S)
            # Soft Wiener-style mask keeping center speech/singing while suppressing wide stereo music
            mask = np.clip((mag_m - 0.72 * mag_s) / mag_m, 0.22, 1.0).astype(np.float32)
            clean_frame = np.fft.irfft(M * mask * band_weight, n=win).astype(np.float32)
            out_pad[pos : pos + win] += clean_frame * w_fn
            norm_pad[pos : pos + win] += w_fn * w_fn

        valid = norm_pad > 1e-6
        out_pad[valid] /= norm_pad[valid]
        vocal_44k = out_pad[pad : pad + mid.size]
    else:
        vocal_44k = mid

    # Resample 44.1kHz -> 16kHz cleanly via scipy polyphase filter (preserves crisp 0-7.8kHz consonants!)
    from scipy.signal import resample_poly

    vocal_16k = resample_poly(vocal_44k, 160, 441).astype(np.float32)

    # Gentle stationary background hiss reduction if SNR allows
    try:
        import noisereduce as nr

        if vocal_16k.size <= 12 * 60 * 16000:
            vocal_16k = nr.reduce_noise(
                y=vocal_16k,
                sr=16000,
                prop_decrease=0.55,
                stationary=True,
            ).astype(np.float32)
    except Exception:
        pass

    peak = float(np.max(np.abs(vocal_16k))) if vocal_16k.size else 0.0
    if peak > 1e-4:
        vocal_16k = np.clip(vocal_16k * (0.88 / peak), -0.98, 0.98).astype(np.float32)

    sf.write(str(out_wav_16k), vocal_16k, 16000, subtype="PCM_16")
    return out_wav_16k


def _enhance_vocal_band_16k(waveform: np.ndarray, sr: int = 16000) -> np.ndarray:
    """
    Secondary deep harmonic vocal boost (95 Hz – 7400 Hz) for extreme EDM / heavy-bass songs!
    """
    if waveform.size < sr:
        return waveform
    spec = np.fft.rfft(waveform)
    freqs = np.fft.rfftfreq(waveform.size, d=1.0 / sr)
    gains = np.ones_like(freqs, dtype=np.float32)
    gains[freqs < 95.0] = 0.08
    gains[(freqs >= 95.0) & (freqs < 200.0)] = 0.55
    gains[(freqs >= 240.0) & (freqs <= 4600.0)] = 1.45
    gains[freqs > 7500.0] = 0.25
    filtered = np.fft.irfft(spec * gains, n=waveform.size).astype(np.float32)
    peak = float(np.max(np.abs(filtered)))
    if peak > 1e-5:
        filtered = filtered * (0.90 / peak)
    return filtered


def _split_words_into_chunks(words: list, max_dur: float = 5.2, max_chars: int = 78) -> list[dict]:
    chunks: list[dict] = []
    cur_words: list = []
    cur_len = 0

    for w in words:
        w_text = w.word or ""
        if not cur_words:
            cur_words.append(w)
            cur_len = len(w_text)
            continue

        dur = float(w.end) - float(cur_words[0].start)
        prev_txt = (cur_words[-1].word or "").strip()
        ended_punct = bool(prev_txt and prev_txt[-1] in SPLIT_PUNCT)
        pause_gap = float(w.start) - float(cur_words[-1].end)

        should_split = (
            dur >= max_dur
            or (cur_len + len(w_text)) >= max_chars
            or (ended_punct and dur >= 1.5)
            or (pause_gap >= 0.60 and dur >= 1.4)
        )
        if should_split:
            text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
            if text_joined and not _is_hallucination(text_joined):
                s_t = max(0.0, float(cur_words[0].start) - 0.04)
                e_t = max(s_t + 0.28, float(cur_words[-1].end) + 0.08)
                chunks.append({"start": round(s_t, 3), "end": round(e_t, 3), "text": text_joined})
            cur_words = [w]
            cur_len = len(w_text)
        else:
            cur_words.append(w)
            cur_len += len(w_text)

    if cur_words:
        text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
        if text_joined and not _is_hallucination(text_joined):
            s_t = max(0.0, float(cur_words[0].start) - 0.04)
            e_t = max(s_t + 0.28, float(cur_words[-1].end) + 0.08)
            chunks.append({"start": round(s_t, 3), "end": round(e_t, 3), "text": text_joined})

    return chunks


def _collect_segments(
    segments_gen,
    detected_lang: str,
    total_duration: float,
    progress_cb: Optional[Callable[[int, str], None]],
) -> list[dict]:
    is_cjk = detected_lang in ("zh", "ja", "ko")
    max_chars = 32 if is_cjk else 76
    raw_chunks: list[dict] = []

    for seg in segments_gen:
        text = _clean_spoken_text(seg.text or "")
        if _is_hallucination(text):
            continue
        no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
        avg_lp = float(getattr(seg, "avg_logprob", -0.3) or -0.3)
        comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)
        if comp_ratio > 2.55 or (no_speech > 0.78 and avg_lp < -0.95):
            continue

        words_list = [w for w in (seg.words or []) if getattr(w, "word", "").strip()]
        if words_list and ((seg.end - seg.start) > 5.4 or len(text) > max_chars):
            raw_chunks.extend(_split_words_into_chunks(words_list, max_dur=5.2, max_chars=max_chars))
        elif words_list:
            w_start = max(float(seg.start), float(words_list[0].start) - 0.05)
            w_end = min(float(seg.end) + 0.15, float(words_list[-1].end) + 0.10)
            raw_chunks.append(
                {
                    "start": round(max(0.0, w_start), 3),
                    "end": round(max(w_start + 0.28, w_end), 3),
                    "text": text,
                }
            )
        else:
            raw_chunks.append(
                {
                    "start": round(float(seg.start), 3),
                    "end": round(max(float(seg.start) + 0.3, float(seg.end)), 3),
                    "text": text,
                }
            )

        if progress_cb and total_duration > 0:
            pct = min(98, max(5, int(float(seg.end) * 100 / total_duration)))
            progress_cb(pct, f"Đang nhận diện chuẩn lời nói & lời hát ({pct}%)...")

    return raw_chunks


def transcribe_audio(
    wav_16k_path: Path,
    total_duration: float,
    model_name: str = "large-v3-turbo",
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[list[SegmentItem], str]:
    if progress_cb:
        progress_cb(2, f"Đang khởi tạo mô hình AI Nghe ({model_name})...")

    model = get_whisper_model(model_name)
    whisper_lang_map = {
        "zh-TW": "zh",
        "fil": "tl",
        "yue": "yue" if "v3" in model_name else "zh",
    }
    lang_arg = None if source_lang == "auto" else whisper_lang_map.get(source_lang, source_lang)

    info_sf = sf.info(str(wav_16k_path))
    sr = int(info_sf.samplerate or 16000)
    total_frames = int(info_sf.frames)
    window_sec = 600
    window_frames = window_sec * sr

    if total_frames > int(1500 * sr):
        raw_chunks: list[dict] = []
        detected_lang = source_lang if source_lang != "auto" else "vi"
        with sf.SoundFile(str(wav_16k_path), "r") as f_wav:
            offset_frames = 0
            while offset_frames < total_frames:
                block = f_wav.read(window_frames, dtype="float32", always_2d=False)
                if block.size == 0:
                    break
                if block.ndim > 1:
                    block = np.mean(block, axis=1, dtype=np.float32)
                offset_sec = offset_frames / float(sr)
                seg_gen_w, info_w = model.transcribe(
                    block,
                    language=lang_arg,
                    beam_size=5,
                    best_of=5,
                    temperature=(0.0, 0.2, 0.4),
                    repetition_penalty=1.08,
                    no_repeat_ngram_size=4,
                    compression_ratio_threshold=2.25,
                    hallucination_silence_threshold=1.3,
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.26,
                        "min_speech_duration_ms": 180,
                        "min_silence_duration_ms": 320,
                        "speech_pad_ms": 260,
                    },
                    word_timestamps=True,
                    condition_on_previous_text=True,
                )
                if offset_frames == 0:
                    detected_lang = getattr(info_w, "language", None) or detected_lang
                    if lang_arg is None:
                        lang_arg = detected_lang
                win_chunks = _collect_segments(seg_gen_w, detected_lang, window_sec, None)
                for wc in win_chunks:
                    wc["start"] = round(wc["start"] + offset_sec, 3)
                    wc["end"] = round(wc["end"] + offset_sec, 3)
                    raw_chunks.append(wc)
                offset_frames += block.shape[0]
                if progress_cb and total_duration > 0:
                    pct = min(98, max(5, int((offset_frames / max(1, total_frames)) * 100)))
                    progress_cb(pct, f"Đang nhận diện giọng nói video dài ({pct}%)...")
    else:
        audio_waveform, _ = sf.read(str(wav_16k_path), dtype="float32")
        if audio_waveform.ndim > 1:
            audio_waveform = np.mean(audio_waveform, axis=1, dtype=np.float32)

        # Pass 1: Context-aware beam_size=5 + anti-loop guards + clean isolated vocals!
        segments_gen, info = model.transcribe(
            audio_waveform,
            language=lang_arg,
            beam_size=5,
            best_of=5,
            temperature=(0.0, 0.2, 0.4),
            repetition_penalty=1.08,
            no_repeat_ngram_size=4,
            compression_ratio_threshold=2.25,
            hallucination_silence_threshold=1.3,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.26,
                "min_speech_duration_ms": 180,
                "min_silence_duration_ms": 300,
                "speech_pad_ms": 260,
            },
            no_speech_threshold=0.64,
            log_prob_threshold=-1.0,
            word_timestamps=True,
            condition_on_previous_text=True,
        )

        detected_lang = getattr(info, "language", None) or (source_lang if source_lang != "auto" else "vi")
        raw_chunks = _collect_segments(segments_gen, detected_lang, total_duration, progress_cb)
        covered_sec = sum(max(0.0, c["end"] - c["start"]) for c in raw_chunks)

        # Pass 2: Deep Singing / Heavy-Beat Vocal Recovery when VAD missed sung phrases!
        if total_duration >= 8.0 and (len(raw_chunks) <= 2 or covered_sec < total_duration * 0.28):
            if progress_cb:
                progress_cb(35, "🎵 Phát hiện bài hát / nhạc nền mạnh — Đang kích hoạt chế độ bắt lời ca khúc chuyên sâu...")
            vocal_wave = _enhance_vocal_band_16k(audio_waveform, 16000)

            seg_gen2, info2 = model.transcribe(
                vocal_wave,
                language=lang_arg,
                beam_size=5,
                best_of=5,
                temperature=(0.0, 0.2, 0.4),
                repetition_penalty=1.08,
                no_repeat_ngram_size=4,
                vad_filter=True,
                vad_parameters={
                    "threshold": 0.14,
                    "min_speech_duration_ms": 160,
                    "min_silence_duration_ms": 200,
                    "speech_pad_ms": 320,
                },
                no_speech_threshold=0.70,
                log_prob_threshold=-1.05,
                word_timestamps=True,
                condition_on_previous_text=True,
            )
            det2 = getattr(info2, "language", None) or detected_lang
            chunks2 = _collect_segments(seg_gen2, det2, total_duration, progress_cb)
            cov2 = sum(max(0.0, c["end"] - c["start"]) for c in chunks2)

            if len(chunks2) > len(raw_chunks) or cov2 > covered_sec * 1.22:
                raw_chunks = chunks2
                covered_sec = cov2
                detected_lang = det2

            if len(raw_chunks) <= 1:
                seg_gen3, info3 = model.transcribe(
                    vocal_wave,
                    language=lang_arg,
                    beam_size=3,
                    vad_filter=False,
                    repetition_penalty=1.1,
                    no_repeat_ngram_size=4,
                    no_speech_threshold=0.58,
                    log_prob_threshold=-0.95,
                    compression_ratio_threshold=2.3,
                    hallucination_silence_threshold=1.5,
                    word_timestamps=True,
                    condition_on_previous_text=False,
                )
                det3 = getattr(info3, "language", None) or detected_lang
                chunks3 = _collect_segments(seg_gen3, det3, total_duration, progress_cb)
                if len(chunks3) > len(raw_chunks):
                    raw_chunks = chunks3
                    detected_lang = det3

    is_cjk = detected_lang in ("zh", "ja", "ko")
    max_chars = 36 if is_cjk else 85

    merged: list[dict] = []
    for ch in raw_chunks:
        if (
            merged
            and (merged[-1]["end"] - merged[-1]["start"]) < 0.85
            and (ch["start"] - merged[-1]["end"]) < 0.25
            and len(merged[-1]["text"]) + len(ch["text"]) <= max_chars
        ):
            sep = "" if is_cjk else " "
            merged[-1]["end"] = ch["end"]
            merged[-1]["text"] = f"{merged[-1]['text']}{sep}{ch['text']}".strip()
        else:
            merged.append(ch)

    for idx in range(len(merged) - 1):
        if merged[idx]["end"] > merged[idx + 1]["start"] - 0.025:
            merged[idx]["end"] = round(max(merged[idx]["start"] + 0.20, merged[idx + 1]["start"] - 0.025), 3)

    items = [
        SegmentItem(
            id=i,
            start=m["start"],
            end=m["end"],
            orig_text=m["text"],
        )
        for i, m in enumerate(merged, start=1)
    ]
    return items, detected_lang
