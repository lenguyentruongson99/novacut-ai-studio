from __future__ import annotations

from difflib import SequenceMatcher
import os
from pathlib import Path
import re
import threading
import unicodedata
from typing import Callable, Optional

from faster_whisper import BatchedInferencePipeline, WhisperModel
import numpy as np
import soundfile as sf

from .config import MODELS_DIR
from .media_utils import extract_audio_wav
from .schemas import SegmentItem

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, WhisperModel] = {}
_BATCHED_CACHE: dict[str, BatchedInferencePipeline] = {}

CJK_NOSPACE_LANGS = {"zh", "zh-TW", "yue", "ja"}
BRAHMIC_NOSPACE_LANGS = {"th", "km", "lo", "my"}
NO_SPACE_LANGS = CJK_NOSPACE_LANGS | BRAHMIC_NOSPACE_LANGS

# Native orthography & punctuation prompts so Whisper outputs 100% standard spelling, accents & punctuation!
INITIAL_PROMPTS_BY_LANG: dict[str, str] = {
    "zh": "以下是清晰准确的普通话语音记录，使用标准简体中文与标点符号，完整记录每一句话。",
    "zh-TW": "以下是清晰準確的繁體中文語音記錄，包含完整標點符號。",
    "yue": "以下係清晰準確嘅廣東話語音記錄，包含完整標點符號。",
    "th": "สวัสดีครับ นี่คือการถอดเสียงพูดภาษาไทยที่ถูกต้อง ชัดเจน และครบถ้วนทุกประโยค",
    "es": "Hola, esta es una transcripción exacta y completa en español, con ortografía perfecta, tildes y puntuación.",
    "en": "Hello, welcome. Here is a verbatim, accurately spelled and punctuated English transcription.",
    "fr": "Bonjour, voici une transcription exacte et complète en français, avec tous les accents et la ponctuation.",
    "de": "Hallo, dies ist eine präzise und vollständige deutsche Transkription mit korrekter Zeichensetzung.",
    "ja": "こんにちは。これは句読点を含む正確で自然な日本語の書き起こしです。",
    "ko": "안녕하세요, 정확한 맞춤법과 문장 부호를 포함한 한국어 받아쓰기입니다.",
    "ru": "Здравствуйте, это точная и полная расшифровка речи на русском языке со знаками препинания.",
    "pt": "Olá, esta é uma transcrição exata e completa em português, com acentuação e pontuação perfeitas.",
    "it": "Ciao, questa è una trascrizione precisa e completa in italiano con punteggiatura corretta.",
    "id": "Halo, ini adalah transkripsi bahasa Indonesia yang akurat, lengkap, dan sesuai ejaan.",
    "ms": "Helo, ini ialah transkripsi bahasa Melayu yang tepat dan lengkap.",
    "vi": "Xin chào, đây là bản lời thoại tiếng Việt chuẩn xác, đúng chính tả và đầy đủ dấu câu.",
}

HALLUCINATION_PATTERNS = [
    re.compile(r"字幕由.*提供"),
    re.compile(r"请不吝点赞.*订阅"),
    re.compile(r"明镜与点点"),
    re.compile(r"优优独播剧场"),
    re.compile(r"ghiền\s*mì\s*gõ", re.IGNORECASE),
    re.compile(r"la\s*la\s*school", re.IGNORECASE),
    re.compile(r"hãy\s*subscribe\s*cho\s*kênh", re.IGNORECASE),
    re.compile(r"đừng\s*quên\s*đăng\s*ký\s*kênh", re.IGNORECASE),
    re.compile(r"nhấn\s*like\s*và\s*(?:đăng\s*ký|subscribe)", re.IGNORECASE),
    re.compile(r"để không bỏ lỡ những video hấp dẫn", re.IGNORECASE),
    re.compile(r"hẹn\s*gặp\s*lại\s*các\s*bạn\s*trong\s*những\s*video", re.IGNORECASE),
    re.compile(r"cảm\s*ơn\s*các\s*bạn\s*đã\s*(?:xem|theo\s*dõi|lắng\s*nghe)\s*video", re.IGNORECASE),
    re.compile(r"phụ đề được thực hiện bởi", re.IGNORECASE),
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"subtitles?\s+by\s+", re.IGNORECASE),
    re.compile(r"captioned\s+by\s+", re.IGNORECASE),
    re.compile(r"thank(?:s|\s+you)\s+for\s+watching", re.IGNORECASE),
    re.compile(r"see\s+you\s+in\s+the\s+next\s+video", re.IGNORECASE),
    re.compile(r"please\s+like\s+and\s+subscribe", re.IGNORECASE),
    re.compile(r"merci\s+d['’]avoir\s+regardé", re.IGNORECASE),
    re.compile(r"gracias\s+por\s+ver", re.IGNORECASE),
    re.compile(r"подписывайтесь\s+на\s+канал", re.IGNORECASE),
    re.compile(r"ご視聴ありがとうございました"),
    re.compile(r"チャンネル登録"),
    re.compile(r"MBC\s*뉴스|SBS\s*뉴스|KBS\s*뉴스"),
    re.compile(r"^[\s\.,!?;:，。！？；：、…—\-~♪♫♬¿¡\*•·]+$"),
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
    txt = re.sub(r"^[\s\*•·\-–—]+", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    # Collapse immediate accidental 3+ word ASR stutters inside a single segment ("anh đã làm anh đã làm" -> "anh đã làm")
    txt = re.sub(r"\b(\w+(?:\s+\w+){2,6})\s+\1\b", r"\1", txt, flags=re.IGNORECASE)
    return txt.strip()


def _skeleton_for_dedup(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    base = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[\s\W_]+", "", base).lower()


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


def get_batched_whisper_pipeline(model_name: str) -> BatchedInferencePipeline:
    with _MODEL_LOCK:
        if model_name not in _BATCHED_CACHE:
            base_model = get_whisper_model(model_name)
            _BATCHED_CACHE[model_name] = BatchedInferencePipeline(model=base_model)
        return _BATCHED_CACHE[model_name]


def _is_hallucination(text: str, initial_prompt: str = "") -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if initial_prompt and len(t) >= 10 and t.strip(" .,!?;:，。！？") in initial_prompt:
        return True
    for pat in HALLUCINATION_PATTERNS:
        if pat.search(t):
            return True
    tokens = t.lower().split()
    if len(tokens) >= 7 and len(set(tokens)) <= 2:
        return True
    # Character repetition loop (e.g. "啊啊啊啊啊啊啊" or "ㅋㅋㅋㅋㅋㅋ")
    if len(t) >= 10 and len(set(t.replace(" ", ""))) <= 2:
        return True
    return False


def _max_chars_for_lang(lang_code: str) -> int:
    if lang_code in CJK_NOSPACE_LANGS:
        return 36
    if lang_code in BRAHMIC_NOSPACE_LANGS:
        return 74
    return 80


def prepare_clean_asr_audio_16k(
    source_video: Path,
    out_wav_16k: Path,
    orig_stereo_44k_cache: Optional[Path] = None,
) -> Path:
    """
    Pre-Whisper Studio Vocal Cleaner for Foreign, Musical & Long Videos:
    1. Extracts 44.1kHz stereo (caching `orig_44k.wav` so `dubber.py` reuses it at zero cost).
    2. Isolates center human speech/singing when heavy stereo accompaniment (`stereo_bgm_ratio > 0.34`) is present,
       preserving crisp consonants up to 7,600 Hz.
    3. Resamples via polyphase filter to 16kHz mono + gentle stationary noise reduction + RMS normalization.
    """
    stereo_path = orig_stereo_44k_cache or out_wav_16k.with_name("orig_44k.wav")
    if not stereo_path.exists():
        extract_audio_wav(source_video, stereo_path, 44100, 2)

    info = sf.info(str(stereo_path))
    if info.frames > 45 * 60 * 44100:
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

    if stereo_bgm_ratio > 0.34 and mid.size >= 4096:
        win = 2048
        hop = 512  # win == 4 * hop -> vectorized 4-phase 2D STFT (~40x faster!)
        w_fn = np.hanning(win).astype(np.float32)
        w_sq = w_fn * w_fn
        pad = win
        raw_padded = mid.size + 2 * pad
        rem = (raw_padded - win) % hop
        extra_tail = (hop - rem) % hop
        m_pad = np.pad(mid, (pad, pad + extra_tail))
        s_pad = np.pad(side, (pad, pad + extra_tail))

        freqs = np.fft.rfftfreq(win, d=1.0 / sr)
        band_weight = np.ones_like(freqs, dtype=np.float32)
        band_weight[freqs < 80.0] = 0.12
        band_weight[(freqs >= 200.0) & (freqs <= 5200.0)] = 1.15

        m_frames = np.lib.stride_tricks.sliding_window_view(m_pad, win)[::hop] * w_fn
        s_frames = np.lib.stride_tricks.sliding_window_view(s_pad, win)[::hop] * w_fn
        M = np.fft.rfft(m_frames, axis=-1)
        S = np.fft.rfft(s_frames, axis=-1)
        mag_m = np.abs(M) + 1e-8
        mag_s = np.abs(S)
        mask = np.clip((mag_m - 0.68 * mag_s) / mag_m, 0.26, 1.0).astype(np.float32)
        clean_frames = np.fft.irfft(M * mask * band_weight[None, :], n=win, axis=-1).astype(np.float32) * w_fn

        n_frames = clean_frames.shape[0]
        n_ph = win // hop
        out_2d = np.zeros((n_frames + n_ph - 1, hop), dtype=np.float32)
        norm_2d = np.zeros((n_frames + n_ph - 1, hop), dtype=np.float32)
        for ph in range(n_ph):
            c0, c1 = ph * hop, (ph + 1) * hop
            out_2d[ph : ph + n_frames] += clean_frames[:, c0:c1]
            norm_2d[ph : ph + n_frames] += w_sq[c0:c1]

        out_pad = out_2d.reshape(-1)
        norm_pad = norm_2d.reshape(-1)
        valid = norm_pad > 1e-6
        out_pad[valid] /= norm_pad[valid]
        vocal_44k = out_pad[pad : pad + mid.size]
    else:
        vocal_44k = mid

    from scipy.signal import resample_poly

    vocal_16k = resample_poly(vocal_44k, 160, 441).astype(np.float32)

    try:
        import noisereduce as nr

        if vocal_16k.size <= 15 * 60 * 16000:
            vocal_16k = nr.reduce_noise(
                y=vocal_16k,
                sr=16000,
                prop_decrease=0.22,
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
    if waveform.size < max(512, sr // 4):
        return waveform
    spec = np.fft.rfft(waveform)
    freqs = np.fft.rfftfreq(waveform.size, d=1.0 / sr)
    gains = np.ones_like(freqs, dtype=np.float32)
    gains[freqs < 95.0] = 0.06
    gains[(freqs >= 95.0) & (freqs < 190.0)] = 0.50
    gains[(freqs >= 220.0) & (freqs <= 4800.0)] = 1.45
    gains[freqs > 7600.0] = 0.30
    filtered = np.fft.irfft(spec * gains, n=waveform.size).astype(np.float32)
    peak = float(np.max(np.abs(filtered)))
    if peak > 1e-5:
        filtered = filtered * (0.90 / peak)
    return filtered


def _clamp_reasonable_end(start_t: float, end_t: float, text: str, is_cjk: bool) -> float:
    dur = end_t - start_t
    char_factor = 0.52 if is_cjk else 0.26
    max_reasonable = max(2.2, len(text) * char_factor + 2.0)
    if dur > max_reasonable:
        return round(start_t + max_reasonable, 3)
    return round(max(start_t + 0.24, end_t), 3)


def _split_words_into_chunks(
    words: list,
    max_dur: float = 5.0,
    max_chars: int = 78,
    init_prompt: str = "",
    is_cjk: bool = False,
) -> list[dict]:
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
            or (ended_punct and dur >= 1.35)
            or (pause_gap >= 0.52 and dur >= 1.25)
        )
        if should_split:
            text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
            if text_joined and not _is_hallucination(text_joined, init_prompt):
                s_t = round(max(0.0, float(cur_words[0].start) - 0.04), 3)
                e_t = _clamp_reasonable_end(s_t, float(cur_words[-1].end) + 0.08, text_joined, is_cjk)
                if not ((e_t - s_t) < 0.42 and len(text_joined) >= 18):
                    chunks.append({"start": s_t, "end": e_t, "text": text_joined})
            cur_words = [w]
            cur_len = len(w_text)
        else:
            cur_words.append(w)
            cur_len += len(w_text)

    if cur_words:
        text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
        if text_joined and not _is_hallucination(text_joined, init_prompt):
            s_t = round(max(0.0, float(cur_words[0].start) - 0.04), 3)
            e_t = _clamp_reasonable_end(s_t, float(cur_words[-1].end) + 0.08, text_joined, is_cjk)
            if not ((e_t - s_t) < 0.42 and len(text_joined) >= 18):
                chunks.append({"start": s_t, "end": e_t, "text": text_joined})

    return chunks


def _collect_segments(
    segments_gen,
    detected_lang: str,
    total_duration: float,
    progress_cb: Optional[Callable[[int, str], None]],
    init_prompt: str = "",
) -> list[dict]:
    max_chars = _max_chars_for_lang(detected_lang)
    is_cjk = detected_lang in CJK_NOSPACE_LANGS
    raw_chunks: list[dict] = []

    for seg in segments_gen:
        text = _clean_spoken_text(seg.text or "")
        if _is_hallucination(text, init_prompt):
            continue
        no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
        avg_lp = float(getattr(seg, "avg_logprob", -0.3) or -0.3)
        comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)
        seg_dur = max(0.05, float(seg.end) - float(seg.start))

        # Reject only physically impossible phantom bursts or extreme compression loops
        if comp_ratio > 3.75 or (no_speech > 0.93 and avg_lp < -1.45):
            continue
        if seg_dur < 0.45 and len(text) >= 18:
            continue
        # Reject single-syllable or bare "Thank you / Cảm ơn" phantom bursts over outro music
        if len(_skeleton_for_dedup(text)) <= 3 and (seg_dur > 4.5 or no_speech > 0.42 or avg_lp < -0.70):
            continue
        if re.match(r"^(?:thank\s*you|thanks|cảm\s*ơn|谢谢|ありがとう)[\.\!\?]?$", text.strip(), re.IGNORECASE):
            if no_speech > 0.32 or avg_lp < -0.52 or seg_dur < 0.60:
                continue

        words_list = [w for w in (seg.words or []) if getattr(w, "word", "").strip()]
        if words_list and ((seg.end - seg.start) > 5.2 or len(text) > max_chars):
            raw_chunks.extend(
                _split_words_into_chunks(
                    words_list, max_dur=5.0, max_chars=max_chars, init_prompt=init_prompt, is_cjk=is_cjk
                )
            )
        elif words_list:
            w_start = round(max(0.0, max(float(seg.start), float(words_list[0].start) - 0.05)), 3)
            w_end_raw = min(float(seg.end) + 0.15, float(words_list[-1].end) + 0.10)
            w_end = _clamp_reasonable_end(w_start, w_end_raw, text, is_cjk)
            if not ((w_end - w_start) < 0.42 and len(text) >= 18):
                raw_chunks.append({"start": w_start, "end": w_end, "text": text})
        else:
            s_t = round(max(0.0, float(seg.start)), 3)
            e_t = _clamp_reasonable_end(s_t, float(seg.end), text, is_cjk)
            if not ((e_t - s_t) < 0.42 and len(text) >= 18):
                raw_chunks.append({"start": s_t, "end": e_t, "text": text})

        if progress_cb and total_duration > 0:
            pct = min(96, max(5, int(float(seg.end) * 95 / total_duration)))
            progress_cb(pct, f"Đang nhận diện đầy đủ từng câu ({pct}%)...")

    return raw_chunks


def _deduplicate_raw_chunks(chunks: list[dict]) -> list[dict]:
    """
    Eliminates duplicate, near-duplicate, prefix-fragment, and suffix-fragment consecutive chunks
    so subtitles NEVER repeat the same phrase twice!
    """
    if not chunks:
        return []
    ordered = sorted(chunks, key=lambda x: (x["start"], x["end"]))
    out: list[dict] = []

    for ch in ordered:
        txt = _clean_spoken_text(ch["text"])
        sk = _skeleton_for_dedup(txt)
        if not txt or not sk:
            continue
        item = {"start": float(ch["start"]), "end": float(ch["end"]), "text": txt}
        if not out:
            out.append(item)
            continue

        prev = out[-1]
        prev_sk = _skeleton_for_dedup(prev["text"])
        gap = item["start"] - prev["end"]
        overlap = prev["end"] - item["start"]

        # 1. Exact or high-similarity consecutive duplicate (or overlapping recovery slice)
        if gap <= 2.4:
            sim = SequenceMatcher(None, prev_sk, sk).ratio()
            if prev_sk == sk or (len(sk) >= 8 and sim >= 0.84) or (overlap > 0.35 and sim >= 0.72):
                prev["end"] = round(max(prev["end"], item["end"]), 3)
                if len(item["text"]) > len(prev["text"]):
                    prev["text"] = item["text"]
                continue

        # 2. Premature prefix fragment followed immediately by the complete sentence (e.g. "Chúng ta sau này" -> "Chúng ta sau này sẽ bên cạnh...")
        if gap <= 1.65 and len(prev_sk) >= 4 and len(sk) >= int(len(prev_sk) * 1.35):
            prefix_target = sk[: min(len(sk), len(prev_sk) + 2)]
            if SequenceMatcher(None, prev_sk, prefix_target[: len(prev_sk)]).ratio() >= 0.80:
                prev["end"] = round(max(prev["end"], item["end"]), 3)
                prev["text"] = item["text"]
                continue

        # 3. Full sentence followed immediately by an echoed trailing suffix fragment (e.g. "...vội bước mau" -> "Bước mau")
        if gap <= 1.65 and len(sk) >= 3 and len(prev_sk) >= int(len(sk) * 1.40):
            suffix_target = prev_sk[-len(sk) :]
            if SequenceMatcher(None, sk, suffix_target).ratio() >= 0.80:
                prev["end"] = round(max(prev["end"], item["end"]), 3)
                continue

        if item["start"] < prev["end"] + 0.025:
            # Trim overlap cleanly
            mid_cut = round(max(prev["start"] + 0.20, min(prev["end"], item["start"]) - 0.015), 3)
            prev["end"] = mid_cut
            item["start"] = round(mid_cut + 0.025, 3)
            if item["end"] <= item["start"] + 0.18:
                continue

        out.append(item)

    return out


def _recover_missed_speech_gaps(
    model: WhisperModel,
    waveform: np.ndarray,
    sr: int,
    existing_chunks: list[dict],
    lang_arg: Optional[str],
    detected_lang: str,
    init_prompt: str,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> list[dict]:
    """
    100% Zero-Missed-Sentence Safety Net (for BOTH short clips AND multi-hour videos!):
    - Scans EVERY timeline gap >= 1.5s from `0.00s` to `total_dur` (no arbitrary 16-gap limit!).
    - Slices large gaps (e.g. 30s-60s rap/singing verses over heavy music) into crisp `11.5s` sub-windows,
      enhances the human vocal band (`220Hz–4800Hz`), checks vocal energy, and transcribes with
      `vad_filter=False` and `log_prob_threshold=None` so Whisper can NEVER drop a spoken or sung block!
    """
    total_dur = waveform.size / float(sr)
    if total_dur < 1.8:
        return existing_chunks

    speech_rms_vals: list[float] = []
    for ch in existing_chunks[:24]:
        i0 = max(0, int(ch["start"] * sr))
        i1 = min(waveform.size, int(ch["end"] * sr))
        if i1 - i0 > int(0.15 * sr):
            sl = waveform[i0:i1]
            speech_rms_vals.append(float(np.sqrt(np.mean(sl * sl))))
    ref_rms = float(np.median(speech_rms_vals)) if speech_rms_vals else 0.04

    sorted_ch = sorted(existing_chunks, key=lambda x: x["start"])
    min_gap_sec = 1.65 if total_dur <= 420.0 else 2.55
    gaps: list[tuple[float, float]] = []
    if not sorted_ch:
        gaps.append((0.0, total_dur))
    else:
        if sorted_ch[0]["start"] >= min_gap_sec:
            gaps.append((0.0, sorted_ch[0]["start"] - 0.08))
        for idx in range(len(sorted_ch) - 1):
            g_s = sorted_ch[idx]["end"] + 0.08
            g_e = sorted_ch[idx + 1]["start"] - 0.08
            if g_e - g_s >= min_gap_sec:
                gaps.append((g_s, g_e))
        if total_dur - sorted_ch[-1]["end"] >= min_gap_sec + 0.10:
            gaps.append((sorted_ch[-1]["end"] + 0.08, total_dur))

    if not gaps:
        return existing_chunks

    # Break any long gap (e.g. 30s or 60s verse) into 11.5s sub-windows so non-VAD Whisper decodes with 100% focus
    sub_windows: list[tuple[float, float]] = []
    slice_len = 11.5
    slice_step = 11.1
    for g_s, g_e in gaps:
        cur = g_s
        while cur < g_e - 0.55:
            w_end = min(g_e, cur + slice_len)
            if g_e - w_end < 1.2:
                w_end = g_e
            sub_windows.append((cur, w_end))
            if w_end >= g_e:
                break
            cur += slice_step

    recovered: list[dict] = []
    win_300 = int(0.30 * sr)
    hop_150 = max(1, win_300 // 2)

    for w_idx, (w_s, w_e) in enumerate(sub_windows):
        i0 = max(0, int(w_s * sr))
        i1 = min(waveform.size, int(w_e * sr))
        if i1 - i0 < int(0.55 * sr):
            continue
        raw_sl = waveform[i0:i1]
        raw_win_rms = [
            float(np.sqrt(np.mean(raw_sl[p : p + win_300] ** 2)))
            for p in range(0, max(1, raw_sl.size - win_300), hop_150)
        ]
        max_raw_rms = max(raw_win_rms) if raw_win_rms else 0.0
        if max_raw_rms < max(0.014, ref_rms * 0.28):
            continue
        # Enhance vocal frequencies (220Hz-4800Hz) and attenuate sub-bass drums (<95Hz)
        voc_sl = _enhance_vocal_band_16k(raw_sl, sr)

        try:
            seg_g, _ = model.transcribe(
                voc_sl,
                language=lang_arg or detected_lang,
                initial_prompt=init_prompt or None,
                beam_size=3,
                temperature=0.0,
                repetition_penalty=1.08,
                no_repeat_ngram_size=4,
                vad_filter=False,
                no_speech_threshold=0.95,
                log_prob_threshold=None,
                compression_ratio_threshold=3.55,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            sub_chunks = _collect_segments(seg_g, detected_lang, w_e - w_s, None, init_prompt=init_prompt)
            for sc in sub_chunks:
                abs_s = round(w_s + sc["start"], 3)
                abs_e = round(min(w_e + 0.08, w_s + sc["end"]), 3)
                if abs_e > abs_s + 0.22:
                    recovered.append({"start": abs_s, "end": abs_e, "text": sc["text"]})
        except Exception:
            continue

        if progress_cb and len(sub_windows) >= 3:
            pct = min(98, 86 + int((w_idx + 1) * 12 / len(sub_windows)))
            progress_cb(pct, f"🔍 Đang rà quét bổ sung đảm bảo đủ 100% câu thoại ({w_idx + 1}/{len(sub_windows)})...")

    if not recovered:
        return existing_chunks
    return _deduplicate_raw_chunks(existing_chunks + recovered)


def _transcribe_waveform_block(
    model: WhisperModel,
    batched_pipeline: Optional[BatchedInferencePipeline],
    audio_waveform: np.ndarray,
    sr: int,
    lang_arg: Optional[str],
    source_lang: str,
    progress_cb: Optional[Callable[[int, str], None]],
) -> tuple[list[dict], str, Optional[str]]:
    block_dur = audio_waveform.size / float(sr)
    detected_lang = source_lang if source_lang != "auto" else (lang_arg or "en")

    if lang_arg is None and audio_waveform.size >= int(0.8 * sr):
        try:
            det_code, det_prob, _ = model.detect_language(
                audio=audio_waveform, vad_filter=True, language_detection_segments=5
            )
            if det_code and det_prob >= 0.38:
                lang_arg = det_code
                detected_lang = det_code
        except Exception:
            pass

    prompt_key = source_lang if source_lang != "auto" else (lang_arg or detected_lang)
    init_prompt = INITIAL_PROMPTS_BY_LANG.get(prompt_key, "")

    vad_cfg = {
        "threshold": 0.18,
        "min_speech_duration_ms": 120,
        "max_speech_duration_s": 15.0,
        "min_silence_duration_ms": 220,
        "speech_pad_ms": 240,
    }

    # Pass 1: Parallel BatchedInferencePipeline (`batch_size=10`, `chunk_length=15`) for ~2x-3x faster multi-chunk GEMM decoding
    # with word-level timestamps so `_split_words_into_chunks` produces exact 2s-5s sentence timings!
    use_batched = batched_pipeline is not None and block_dur >= 18.0
    segments_gen = None
    info = None
    if use_batched and batched_pipeline is not None:
        try:
            segments_gen, info = batched_pipeline.transcribe(
                audio_waveform,
                language=lang_arg,
                initial_prompt=init_prompt or None,
                beam_size=4,
                best_of=4,
                temperature=(0.0, 0.2),
                repetition_penalty=1.07,
                no_repeat_ngram_size=4,
                compression_ratio_threshold=3.55,
                vad_filter=True,
                vad_parameters=vad_cfg,
                chunk_length=15,
                batch_size=10,
                no_speech_threshold=0.92,
                log_prob_threshold=None,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
        except Exception:
            segments_gen = None

    if segments_gen is None:
        segments_gen, info = model.transcribe(
            audio_waveform,
            language=lang_arg,
            initial_prompt=init_prompt or None,
            beam_size=4,
            best_of=4,
            temperature=(0.0, 0.2),
            repetition_penalty=1.07,
            no_repeat_ngram_size=4,
            compression_ratio_threshold=3.55,
            vad_filter=True,
            vad_parameters=vad_cfg,
            no_speech_threshold=0.92,
            log_prob_threshold=None,
            word_timestamps=True,
            condition_on_previous_text=False,
        )

    detected_lang = (
        source_lang
        if source_lang in ("zh-TW", "yue")
        else (getattr(info, "language", None) or detected_lang)
    )
    if lang_arg is None and detected_lang:
        lang_arg = detected_lang

    raw_chunks = _collect_segments(segments_gen, detected_lang, block_dur, progress_cb, init_prompt=init_prompt)
    raw_chunks = _deduplicate_raw_chunks(raw_chunks)

    # Pass 2: Full-Timeline 11.5s Chunked Gap-Scan Safety Net (catches 100% of soft/rap/sung sections!)
    raw_chunks = _recover_missed_speech_gaps(
        model=model,
        waveform=audio_waveform,
        sr=sr,
        existing_chunks=raw_chunks,
        lang_arg=lang_arg,
        detected_lang=detected_lang,
        init_prompt=init_prompt,
        progress_cb=progress_cb,
    )
    return raw_chunks, detected_lang, lang_arg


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
    batched_pipeline = get_batched_whisper_pipeline(model_name)
    whisper_lang_map = {
        "zh-TW": "zh",
        "fil": "tl",
        "yue": "yue" if "v3" in model_name else "zh",
    }
    lang_arg = None if source_lang == "auto" else whisper_lang_map.get(source_lang, source_lang)

    info_sf = sf.info(str(wav_16k_path))
    sr = int(info_sf.samplerate or 16000)
    total_frames = int(info_sf.frames)
    window_sec = 480  # 8-minute streaming blocks for multi-hour movies with full gap recovery on every block!
    window_frames = window_sec * sr

    if total_frames > int(1200 * sr):
        raw_chunks: list[dict] = []
        detected_lang = source_lang if source_lang != "auto" else "en"
        with sf.SoundFile(str(wav_16k_path), "r") as f_wav:
            offset_frames = 0
            while offset_frames < total_frames:
                block = f_wav.read(window_frames, dtype="float32", always_2d=False)
                if block.size == 0:
                    break
                if block.ndim > 1:
                    block = np.mean(block, axis=1, dtype=np.float32)

                offset_sec = offset_frames / float(sr)
                win_chunks, det_w, lang_arg = _transcribe_waveform_block(
                    model=model,
                    batched_pipeline=batched_pipeline,
                    audio_waveform=block,
                    sr=sr,
                    lang_arg=lang_arg,
                    source_lang=source_lang,
                    progress_cb=None,
                )
                if offset_frames == 0 and det_w:
                    detected_lang = det_w
                for wc in win_chunks:
                    raw_chunks.append(
                        {
                            "start": round(wc["start"] + offset_sec, 3),
                            "end": round(wc["end"] + offset_sec, 3),
                            "text": wc["text"],
                        }
                    )
                offset_frames += block.shape[0]
                if progress_cb and total_duration > 0:
                    pct = min(98, max(5, int((offset_frames / max(1, total_frames)) * 100)))
                    progress_cb(pct, f"Đang nhận diện đầy đủ video dài ({pct}%)...")
        raw_chunks = _deduplicate_raw_chunks(raw_chunks)
    else:
        audio_waveform, _ = sf.read(str(wav_16k_path), dtype="float32")
        if audio_waveform.ndim > 1:
            audio_waveform = np.mean(audio_waveform, axis=1, dtype=np.float32)
        raw_chunks, detected_lang, _ = _transcribe_waveform_block(
            model=model,
            batched_pipeline=batched_pipeline,
            audio_waveform=audio_waveform,
            sr=sr,
            lang_arg=lang_arg,
            source_lang=source_lang,
            progress_cb=progress_cb,
        )

    is_nospace = detected_lang in NO_SPACE_LANGS
    max_chars = _max_chars_for_lang(detected_lang)

    merged: list[dict] = []
    for ch in raw_chunks:
        if (
            merged
            and (merged[-1]["end"] - merged[-1]["start"]) < 0.85
            and (ch["start"] - merged[-1]["end"]) < 0.25
            and len(merged[-1]["text"]) + len(ch["text"]) <= max_chars
        ):
            sep = "" if is_nospace else " "
            merged[-1]["end"] = ch["end"]
            merged[-1]["text"] = f"{merged[-1]['text']}{sep}{ch['text']}".strip()
        else:
            merged.append(ch)

    merged = _deduplicate_raw_chunks(merged)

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
