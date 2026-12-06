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
    re.compile(r"字幕由.*提供"),
    re.compile(r"Amara\.org", re.IGNORECASE),
    re.compile(r"请不吝点赞.*订阅"),
    re.compile(r"明镜与点点"),
    re.compile(r"^[\s\.,!?;:，。！？；：、…—\-~]+$"),
]

SPLIT_PUNCT = set("，。！？；,.!?;:")


def get_whisper_model(model_name: str) -> WhisperModel:
    with _MODEL_LOCK:
        if model_name not in _MODEL_CACHE:
            cpu_threads = max(4, min(8, os.cpu_count() or 4))
            _MODEL_CACHE[model_name] = WhisperModel(
                model_name,
                device="cpu",
                compute_type="int8",
                cpu_threads=cpu_threads,
                download_root=str(MODELS_DIR),
            )
        return _MODEL_CACHE[model_name]


def _is_hallucination(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    for pat in HALLUCINATION_PATTERNS:
        if pat.search(t):
            return True
    return False


def _split_words_into_chunks(words: list, max_dur: float = 6.8, max_chars: int = 38) -> list[dict]:
    """Split long Whisper segments cleanly at punctuation or natural speech pauses."""
    chunks: list[dict] = []
    cur_words: list = []

    def flush() -> None:
        if not cur_words:
            return
        text = "".join(w.word for w in cur_words).strip()
        start = float(cur_words[0].start)
        end = float(cur_words[-1].end)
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

        # Ideal split at punctuation or clear speech pause (>0.38s) once segment has enough substance
        if (ends_punct or next_gap >= 0.38) and (cur_dur >= 2.2 or len(cur_text) >= 14):
            flush()
        elif cur_dur >= max_dur or len(cur_text) >= max_chars:
            flush()

    flush()
    return chunks


def transcribe_audio(
    wav_16k_path: Path,
    total_duration: float,
    model_name: str = "small",
    source_lang: str = "zh",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[list[SegmentItem], str]:
    if progress_cb:
        progress_cb(2, f"Đang khởi tạo mô hình Whisper ({model_name})...")

    model = get_whisper_model(model_name)
    lang_arg = None if source_lang == "auto" else source_lang

    # Pass float32 16kHz mono waveform directly to avoid PyAV container version mismatches
    audio_waveform, _ = sf.read(str(wav_16k_path), dtype="float32")
    if audio_waveform.ndim > 1:
        audio_waveform = np.mean(audio_waveform, axis=1, dtype=np.float32)

    segments_gen, info = model.transcribe(
        audio_waveform,
        language=lang_arg,
        beam_size=5,
        vad_filter=True,
        vad_parameters={
            "min_silence_duration_ms": 380,
            "speech_pad_ms": 180,
        },
        word_timestamps=True,
        condition_on_previous_text=False,
    )

    detected_lang = getattr(info, "language", None) or (source_lang if source_lang != "auto" else "zh")
    is_cjk = detected_lang in ("zh", "ja", "ko")
    max_chars = 36 if is_cjk else 85

    raw_chunks: list[dict] = []
    for seg in segments_gen:
        text = (seg.text or "").strip()
        if _is_hallucination(text):
            continue

        if seg.words and ((seg.end - seg.start) > 6.8 or len(text) > max_chars):
            raw_chunks.extend(
                _split_words_into_chunks(list(seg.words), max_dur=6.5, max_chars=max_chars)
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
            progress_cb(pct, f"Đang nhận diện giọng nói ({pct}%)...")

    # Merge ultra-tiny adjacent fragments (<0.7s) if close together (<0.25s gap)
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
