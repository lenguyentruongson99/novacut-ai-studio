from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Callable, Optional

from faster_whisper import WhisperModel
import numpy as np
import soundfile as sf

from .config import MODELS_DIR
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
    re.compile(r" để không bỏ lỡ những video hấp dẫn", re.IGNORECASE),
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
    # Detect extreme single-word or 2-word repetition loops (e.g. "cảm ơn cảm ơn cảm ơn cảm ơn...")
    tokens = t.lower().split()
    if len(tokens) >= 8 and len(set(tokens)) <= 2:
        return True
    return False


def _enhance_vocal_band_16k(waveform: np.ndarray, sr: int = 16000) -> np.ndarray:
    """
    Suppress heavy EDM/Remix sub-bass kick drums (<185 Hz) and hi-hats (>3950 Hz)
    while boosting human vocal/speech formants (220 Hz – 3400 Hz) so Whisper & VAD hear singing/dialogue over loud music!
    """
    if waveform.size < sr // 2:
        return waveform
    spec = np.fft.rfft(waveform.astype(np.float32))
    freqs = np.fft.rfftfreq(waveform.size, d=1.0 / sr)

    gain = np.ones_like(freqs, dtype=np.float32)
    gain[freqs < 120.0] = 0.04
    low_slope = (freqs >= 120.0) & (freqs < 210.0)
    gain[low_slope] = 0.04 + 0.96 * ((freqs[low_slope] - 120.0) / 90.0)

    presence = (freqs >= 280.0) & (freqs <= 3400.0)
    gain[presence] = 1.45

    high_cut = freqs > 4100.0
    gain[high_cut] = 0.15

    filtered = np.fft.irfft(spec * gain, n=waveform.size).astype(np.float32)
    peak = float(np.percentile(np.abs(filtered), 99.2)) if filtered.size else 0.0
    if peak > 1e-4:
        filtered = np.clip(filtered * (0.85 / peak), -1.0, 1.0)
    return filtered


def _split_words_into_chunks(words: list, max_dur: float = 6.8, max_chars: int = 38) -> list[dict]:
    """Split long Whisper segments cleanly at punctuation or natural speech pauses."""
    chunks: list[dict] = []
    cur_words: list = []

    def flush() -> None:
        if not cur_words:
            return
        text = _clean_spoken_text("".join(w.word for w in cur_words))
        start = max(0.0, float(cur_words[0].start) - 0.04)
        end = float(cur_words[-1].end) + 0.08
        if text and not _is_hallucination(text) and end > start:
            chunks.append({"start": round(start, 3), "end": round(end, 3), "text": text})
        cur_words.clear()

    for idx, w in enumerate(words):
        cur_words.append(w)
        cur_text = "".join(x.word for x in cur_words).strip()
        cur_dur = float(w.end) - float(cur_words[0].start)

        next_gap = 0.0
        if idx + 1 < len(words):
            next_gap = float(words[idx + 1].start) - float(w.end)

        ends_punct = bool(cur_text and cur_text[-1] in SPLIT_PUNCT)

        if (ends_punct or next_gap >= 0.38) and (cur_dur >= 2.0 or len(cur_text) >= 14):
            flush()
        elif cur_dur >= max_dur or len(cur_text) >= max_chars:
            flush()

    flush()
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
        if comp_ratio > 2.60 or (no_speech > 0.76 and avg_lp < -0.92):
            continue

        words_list = [w for w in (seg.words or []) if getattr(w, "word", "").strip()]
        if words_list and ((seg.end - seg.start) > 5.4 or len(text) > max_chars):
            raw_chunks.extend(_split_words_into_chunks(words_list, max_dur=5.2, max_chars=max_chars))
        elif words_list:
            # Snap start/end directly to actual spoken word timestamps (±40ms lip-sync!)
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
            progress_cb(pct, f"Đang nhận diện lời thoại ({pct}%)...")

    return raw_chunks


def transcribe_audio(
    wav_16k_path: Path,
    total_duration: float,
    model_name: str = "small",
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[list[SegmentItem], str]:
    if progress_cb:
        progress_cb(2, f"Đang khởi tạo mô hình Whisper ({model_name})...")

    model = get_whisper_model(model_name)
    whisper_lang_map = {
        "zh-TW": "zh",
        "fil": "tl",
        "yue": "yue" if "v3" in model_name else "zh",
    }
    lang_arg = None if source_lang == "auto" else whisper_lang_map.get(source_lang, source_lang)

    # Stream-chunked reading for ultra-long 10GB+ movies (>25 min) so RAM stays <80MB!
    info_sf = sf.info(str(wav_16k_path))
    sr = int(info_sf.samplerate or 16000)
    total_frames = int(info_sf.frames)
    window_sec = 600  # 10-minute streaming windows
    window_frames = window_sec * sr

    if total_frames > int(1500 * sr):  # > 25 minutes -> streaming chunked mode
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
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.28,
                        "min_speech_duration_ms": 200,
                        "min_silence_duration_ms": 340,
                        "speech_pad_ms": 240,
                    },
                    word_timestamps=True,
                    condition_on_previous_text=False,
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

        # Pass 1: High-accuracy beam_size=5 + Tuned Silero VAD + Word-level Lip-Sync Timestamps
        segments_gen, info = model.transcribe(
            audio_waveform,
            language=lang_arg,
            beam_size=5,
            best_of=5,
            temperature=(0.0, 0.2, 0.4),
            vad_filter=True,
            vad_parameters={
                "threshold": 0.30,
                "min_speech_duration_ms": 200,
                "min_silence_duration_ms": 340,
                "speech_pad_ms": 240,
            },
            no_speech_threshold=0.62,
            log_prob_threshold=-1.0,
            word_timestamps=True,
            condition_on_previous_text=False,
        )

        detected_lang = getattr(info, "language", None) or (source_lang if source_lang != "auto" else "vi")
        raw_chunks = _collect_segments(segments_gen, detected_lang, total_duration, progress_cb)
        covered_sec = sum(max(0.0, c["end"] - c["start"]) for c in raw_chunks)

        # Pass 2: Automatic Vocal-Band Recovery when video has loud Remix/EDM/Music/SFX that masked VAD!
        if total_duration >= 10.0 and (len(raw_chunks) <= 2 or covered_sec < total_duration * 0.28):
            if progress_cb:
                progress_cb(35, "Phát hiện nhạc nền lớn / ca khúc — Đang lọc dải tần giọng hát để bắt phụ đề chuẩn...")
            vocal_wave = _enhance_vocal_band_16k(audio_waveform, 16000)

            seg_gen2, info2 = model.transcribe(
                vocal_wave,
                language=lang_arg,
                beam_size=5,
                best_of=5,
                temperature=(0.0, 0.2, 0.4),
                vad_filter=True,
                vad_parameters={
                    "threshold": 0.16,
                    "min_speech_duration_ms": 180,
                    "min_silence_duration_ms": 220,
                    "speech_pad_ms": 300,
                },
                no_speech_threshold=0.68,
                log_prob_threshold=-1.05,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            det2 = getattr(info2, "language", None) or detected_lang
            chunks2 = _collect_segments(seg_gen2, det2, total_duration, progress_cb)
            cov2 = sum(max(0.0, c["end"] - c["start"]) for c in chunks2)

            if len(chunks2) > len(raw_chunks) or cov2 > covered_sec * 1.25:
                raw_chunks = chunks2
                covered_sec = cov2
                detected_lang = det2

            # Pass 3: Ultra-dense non-VAD fallback if music beat still suppressed Silero VAD
            if len(raw_chunks) <= 1:
                seg_gen3, info3 = model.transcribe(
                    vocal_wave,
                    language=lang_arg,
                    beam_size=2,
                    vad_filter=False,
                    no_speech_threshold=0.58,
                    log_prob_threshold=-0.95,
                    compression_ratio_threshold=2.4,
                    hallucination_silence_threshold=1.8,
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

    # Strictly enforce non-overlapping timestamps so two subtitles never stack or jump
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
