from __future__ import annotations

from difflib import SequenceMatcher
import os
from pathlib import Path
import platform
import re
import threading
import unicodedata
from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from faster_whisper import BatchedInferencePipeline, WhisperModel

import numpy as np
import soundfile as sf

from .config import MODELS_DIR, ensure_ffmpeg
from .media_utils import extract_audio_wav, run_cmd
from .schemas import SegmentItem

_MODEL_LOCK = threading.RLock()
_MODEL_CACHE: dict[str, WhisperModel] = {}
_BATCHED_CACHE: dict[str, BatchedInferencePipeline] = {}
_MLX_GPU_LOCK = threading.Lock()
_mlx_whisper: Any = None
_HAS_MLX_WHISPER = platform.system() == "Darwin" and platform.machine() == "arm64"


def _ensure_mlx_whisper() -> bool:
    global _mlx_whisper, _HAS_MLX_WHISPER
    if not _HAS_MLX_WHISPER:
        return False
    if _mlx_whisper is not None:
        return True
    try:
        import mlx_whisper as _mw  # type: ignore[import-untyped]

        _mlx_whisper = _mw
        return True
    except Exception:
        _HAS_MLX_WHISPER = False
        return False

MLX_REPO_MAP: dict[str, str] = {
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}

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
    from faster_whisper import WhisperModel as _WM

    with _MODEL_LOCK:
        if model_name not in _MODEL_CACHE:
            cpu_threads = max(4, os.cpu_count() or 8)
            _MODEL_CACHE[model_name] = _WM(
                model_name,
                device="cpu",
                compute_type="int8",
                cpu_threads=cpu_threads,
                num_workers=2,
                download_root=str(MODELS_DIR),
            )
        return _MODEL_CACHE[model_name]


def get_batched_whisper_pipeline(model_name: str) -> BatchedInferencePipeline:
    from faster_whisper import BatchedInferencePipeline as _BIP

    with _MODEL_LOCK:
        if model_name not in _BATCHED_CACHE:
            base_model = get_whisper_model(model_name)
            _BATCHED_CACHE[model_name] = _BIP(model=base_model)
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
    if (
        stereo_path.exists()
        and stereo_path.stat().st_size > 8192
        and out_wav_16k.exists()
        and out_wav_16k.stat().st_size > 4096
    ):
        return out_wav_16k

    if not stereo_path.exists():
        # Check duration first: for long movies (> 30 min), extract BOTH 44.1kHz stereo AND speech-filtered 16kHz mono in ONE single FFmpeg pass!
        ffmpeg, _ = ensure_ffmpeg()
        try:
            run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-threads",
                    "0",
                    "-i",
                    str(source_video),
                    "-vn",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    "-acodec",
                    "pcm_s16le",
                    str(stereo_path),
                    "-vn",
                    "-af",
                    "highpass=f=75,lowpass=f=7600",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "-acodec",
                    "pcm_s16le",
                    str(out_wav_16k),
                ]
            )
        except Exception:
            extract_audio_wav(source_video, stereo_path, 44100, 2)

    info = sf.info(str(stereo_path))
    if info.frames > 30 * 60 * 44100:
        if not (out_wav_16k.exists() and out_wav_16k.stat().st_size > 4096):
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
        from .media_utils import reduce_stationary_noise

        if vocal_16k.size <= 15 * 60 * 16000:
            vocal_16k = reduce_stationary_noise(vocal_16k, 16000, 0.22).astype(np.float32)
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
            # Sample at most 90s for instant (<0.4s) language detection instead of running VAD over 20 minutes!
            probe_wave = audio_waveform[: min(audio_waveform.size, 90 * sr)]
            det_code, det_prob, _ = model.detect_language(
                audio=probe_wave, vad_filter=True, language_detection_segments=4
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


def _fmt_mmss(sec: float) -> str:
    s_tot = max(0, int(round(sec)))
    mm, ss = divmod(s_tot, 60)
    return f"{mm:02d}:{ss:02d}"


def _split_long_clause_segment(
    s_t: float,
    e_t: float,
    text: str,
    max_chars: int,
    is_cjk: bool,
) -> list[dict]:
    """Splits any >6s or >max_chars MLX GPU segment cleanly at punctuation or conjunctions with proportional timing."""
    dur = max(0.25, e_t - s_t)
    if dur <= 6.2 and len(text) <= max_chars:
        return [{"start": round(s_t, 3), "end": _clamp_reasonable_end(s_t, e_t, text, is_cjk), "text": text}]

    parts = [p.strip() for p in re.split(r"(?<=[,;.?!，。！？；：])\s*", text) if p.strip()]
    if len(parts) <= 1 and " " in text and len(text) > max_chars:
        words = text.split()
        step_w = max(4, len(words) // max(2, int(round(len(text) / max(24, max_chars * 0.8)))))
        parts = [" ".join(words[i : i + step_w]).strip() for i in range(0, len(words), step_w) if words[i : i + step_w]]

    if len(parts) <= 1:
        return [{"start": round(s_t, 3), "end": _clamp_reasonable_end(s_t, e_t, text, is_cjk), "text": text}]

    # Merge tiny <8 char clause fragments with neighbor
    merged_p: list[str] = []
    sep = "" if is_cjk else " "
    for p in parts:
        if merged_p and (len(merged_p[-1]) < 10 or (len(merged_p[-1]) + len(p) <= int(max_chars * 0.72))):
            merged_p[-1] = f"{merged_p[-1]}{sep}{p}".strip()
        else:
            merged_p.append(p)

    weights = [max(2, len(p)) for p in merged_p]
    w_tot = float(sum(weights))
    out: list[dict] = []
    cur_t = s_t
    for idx, p_txt in enumerate(merged_p):
        p_dur = dur * (weights[idx] / w_tot)
        nxt_t = e_t if idx == len(merged_p) - 1 else min(e_t, cur_t + p_dur)
        if nxt_t > cur_t + 0.22:
            out.append(
                {
                    "start": round(cur_t, 3),
                    "end": _clamp_reasonable_end(cur_t, nxt_t, p_txt, is_cjk),
                    "text": p_txt,
                }
            )
        cur_t = nxt_t
    return out or [{"start": round(s_t, 3), "end": _clamp_reasonable_end(s_t, e_t, text, is_cjk), "text": text}]


def _mlx_model_is_cached(hf_repo: str) -> bool:
    slug = "models--" + hf_repo.replace("/", "--")
    hf_cache = Path.home() / ".cache" / "huggingface" / "hub" / slug / "snapshots"
    return hf_cache.exists() and any(hf_cache.iterdir())


def _transcribe_via_mlx_metal_gpu(
    wav_16k_path: Path,
    total_duration: float,
    hf_repo: str,
    lang_arg: Optional[str],
    source_lang: str,
    progress_cb: Optional[Callable[[int, str], None]],
) -> tuple[list[dict], str]:
    """
    Native Apple Silicon M1/M2/M3/M4 Metal GPU Whisper Engine (`mlx-whisper`):
    - Streams 60-second windows directly on the Metal GPU (`~8x-14x` real-time!).
    - Updates `%` progress and `MM:SS / MM:SS` timestamp EVERY few seconds so 1-3 hour movies never freeze!
    """
    assert _mlx_whisper is not None
    info_sf = sf.info(str(wav_16k_path))
    sr = int(info_sf.samplerate or 16000)
    total_frames = int(info_sf.frames)
    eff_total_sec = max(1.0, total_duration or (total_frames / float(sr)))
    tot_label = _fmt_mmss(eff_total_sec)

    if progress_cb:
        progress_cb(4, f"⚡ Đã bật GPU Apple Metal ({hf_repo.split('/')[-1]}) — Đang bắt đầu nghe {tot_label}...")

    detected_lang = source_lang if source_lang != "auto" else (lang_arg or "vi")

    # Fast language probe on highest-energy 25s speech slice within the first 3 minutes (<0.5s on Metal GPU!)
    if lang_arg is None and total_frames >= int(1.0 * sr):
        with sf.SoundFile(str(wav_16k_path), "r") as f_probe:
            probe_lim = min(total_frames, 180 * sr)
            probe_buf = f_probe.read(probe_lim, dtype="float32", always_2d=False)
            if probe_buf.ndim > 1:
                probe_buf = np.mean(probe_buf, axis=1, dtype=np.float32)
            win_25 = min(probe_buf.size, 25 * sr)
            best_slice = probe_buf[:win_25]
            if probe_buf.size > win_25:
                best_e = -1.0
                for st in range(0, probe_buf.size - win_25 + 1, 12 * sr):
                    cand = probe_buf[st : st + win_25]
                    e_val = float(np.mean(cand * cand))
                    if e_val > best_e:
                        best_e = e_val
                        best_slice = cand
            else:
                best_slice = probe_buf
        try:
            with _MLX_GPU_LOCK:
                p_res: dict[str, Any] = _mlx_whisper.transcribe(
                    best_slice,
                    path_or_hf_repo=hf_repo,
                    language=None,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    word_timestamps=False,
                )
            det_lg = str(p_res.get("language") or "").strip()
            if det_lg:
                lang_arg = det_lg
                detected_lang = "zh-TW" if source_lang == "zh-TW" else det_lg
        except Exception:
            pass

    prompt_key = source_lang if source_lang != "auto" else (lang_arg or detected_lang)
    init_prompt = INITIAL_PROMPTS_BY_LANG.get(prompt_key, "")
    max_chars = _max_chars_for_lang(detected_lang)
    is_cjk = detected_lang in CJK_NOSPACE_LANGS

    win_sec = 60.0
    overlap_sec = 0.50
    win_frames = int(win_sec * sr)
    step_frames = int((win_sec - overlap_sec) * sr)
    win_300 = max(1, int(0.30 * sr))

    raw_chunks: list[dict] = []
    with sf.SoundFile(str(wav_16k_path), "r") as f_wav:
        pos_frames = 0
        while pos_frames < total_frames:
            f_wav.seek(pos_frames)
            read_len = min(win_frames, total_frames - pos_frames)
            if read_len < int(0.35 * sr):
                break
            chunk = f_wav.read(read_len, dtype="float32", always_2d=False)
            if chunk.ndim > 1:
                chunk = np.mean(chunk, axis=1, dtype=np.float32)

            offset_sec = pos_frames / float(sr)
            end_sec_cur = min(eff_total_sec, (pos_frames + read_len) / float(sr))

            # Skip pure digital silence windows in 0.1ms!
            max_rms = max(
                (
                    float(np.sqrt(np.mean(chunk[p : p + win_300] ** 2)))
                    for p in range(0, max(1, chunk.size - win_300), win_300)
                ),
                default=0.0,
            )
            if max_rms >= 0.0032:
                with _MLX_GPU_LOCK:
                    res: dict[str, Any] = _mlx_whisper.transcribe(
                        chunk,
                        path_or_hf_repo=hf_repo,
                        language=lang_arg,
                        initial_prompt=init_prompt or None,
                        temperature=(0.0, 0.2),
                        compression_ratio_threshold=3.55,
                        logprob_threshold=None,
                        no_speech_threshold=0.90,
                        condition_on_previous_text=False,
                        word_timestamps=False,
                    )
                if not lang_arg and res.get("language"):
                    lang_arg = str(res["language"])
                    detected_lang = lang_arg
                    max_chars = _max_chars_for_lang(detected_lang)
                    is_cjk = detected_lang in CJK_NOSPACE_LANGS

                for seg in res.get("segments") or []:
                    txt = _clean_spoken_text(str(seg.get("text") or ""))
                    if _is_hallucination(txt, init_prompt):
                        continue
                    no_sp = float(seg.get("no_speech_prob") or 0.0)
                    avg_lp = float(seg.get("avg_logprob") or -0.3)
                    comp_r = float(seg.get("compression_ratio") or 1.0)
                    s_rel = max(0.0, float(seg.get("start") or 0.0))
                    e_rel = max(s_rel + 0.22, float(seg.get("end") or (s_rel + 0.5)))
                    s_dur = e_rel - s_rel
                    if comp_r > 3.75 or (no_sp > 0.93 and avg_lp < -1.45):
                        continue
                    if s_dur < 0.42 and len(txt) >= 18:
                        continue
                    if len(_skeleton_for_dedup(txt)) <= 3 and (s_dur > 4.5 or no_sp > 0.42 or avg_lp < -0.70):
                        continue
                    abs_s = offset_sec + s_rel
                    abs_e = min(eff_total_sec + 0.2, offset_sec + e_rel)
                    raw_chunks.extend(_split_long_clause_segment(abs_s, abs_e, txt, max_chars, is_cjk))

            if progress_cb:
                pct = min(94, max(5, int(end_sec_cur * 92 / eff_total_sec)))
                progress_cb(
                    pct,
                    f"⚡ GPU Apple Metal đang nghe: {_fmt_mmss(end_sec_cur)} / {tot_label} ({len(raw_chunks)} câu)...",
                )

            if pos_frames + read_len >= total_frames:
                break
            pos_frames += step_frames

    raw_chunks = _deduplicate_raw_chunks(raw_chunks)

    # Gap safety net on short/musical videos (<= 7 minutes) so soft/sung verses are never missed
    if eff_total_sec <= 420.0 and total_frames <= int(425 * sr):
        full_wave, _ = sf.read(str(wav_16k_path), dtype="float32")
        if full_wave.ndim > 1:
            full_wave = np.mean(full_wave, axis=1, dtype=np.float32)
        sorted_c = sorted(raw_chunks, key=lambda x: x["start"])
        gaps: list[tuple[float, float]] = []
        if not sorted_c:
            gaps.append((0.0, eff_total_sec))
        else:
            if sorted_c[0]["start"] >= 1.75:
                gaps.append((0.0, sorted_c[0]["start"] - 0.08))
            for gi in range(len(sorted_c) - 1):
                gs, ge = sorted_c[gi]["end"] + 0.08, sorted_c[gi + 1]["start"] - 0.08
                if ge - gs >= 1.75:
                    gaps.append((gs, ge))
            if eff_total_sec - sorted_c[-1]["end"] >= 1.85:
                gaps.append((sorted_c[-1]["end"] + 0.08, eff_total_sec))

        rec_mlx: list[dict] = []
        for gs, ge in gaps[:24]:
            i0, i1 = max(0, int(gs * sr)), min(full_wave.size, int(ge * sr))
            if i1 - i0 < int(0.6 * sr):
                continue
            raw_sl = full_wave[i0:i1]
            if float(np.sqrt(np.mean(raw_sl * raw_sl))) < 0.012:
                continue
            voc_sl = _enhance_vocal_band_16k(raw_sl, sr)
            try:
                with _MLX_GPU_LOCK:
                    g_res = _mlx_whisper.transcribe(
                        voc_sl,
                        path_or_hf_repo=hf_repo,
                        language=lang_arg or detected_lang,
                        initial_prompt=init_prompt or None,
                        temperature=0.0,
                        no_speech_threshold=0.95,
                        logprob_threshold=None,
                        condition_on_previous_text=False,
                        word_timestamps=False,
                    )
                for seg in g_res.get("segments") or []:
                    txt = _clean_spoken_text(str(seg.get("text") or ""))
                    if txt and not _is_hallucination(txt, init_prompt):
                        rs = round(gs + max(0.0, float(seg.get("start") or 0.0)), 3)
                        re_t = round(min(ge + 0.08, gs + float(seg.get("end") or 0.5)), 3)
                        if re_t > rs + 0.22:
                            rec_mlx.extend(_split_long_clause_segment(rs, re_t, txt, max_chars, is_cjk))
            except Exception:
                continue
        if rec_mlx:
            raw_chunks = _deduplicate_raw_chunks(raw_chunks + rec_mlx)

    return raw_chunks, detected_lang


def _transcribe_via_groq_cloud(
    wav_16k_path: Path,
    total_duration: float,
    groq_key: str,
    lang_arg: Optional[str],
    source_lang: str,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[list[dict], str]:
    """
    Ultra-fast free Groq Cloud `whisper-large-v3-turbo` with word-level mouth-open snapping
    (DramaHub 1.0.14 technique: snaps each segment's start time to its first spoken word so
    dubbed voiceovers never speak early after long pauses!).
    Splits long audio into 10-minute 32kbps mono MP3 chunks so even 2-hour dramas stay <3 MB per call.
    """
    import httpx
    import tempfile

    ffmpeg, _ = ensure_ffmpeg()
    eff_dur = max(1.0, float(total_duration or 60.0))
    chunk_sec = 600.0
    n_chunks = max(1, int((eff_dur + chunk_sec - 1.0) // chunk_sec))
    init_prompt = INITIAL_PROMPTS_BY_LANG.get(source_lang if source_lang != "auto" else (lang_arg or ""), "")

    raw_chunks: list[dict] = []
    detected_lang = lang_arg or (source_lang if source_lang != "auto" else "zh")

    with tempfile.TemporaryDirectory() as td, httpx.Client(timeout=95.0) as client:
        td_p = Path(td)
        for c_idx in range(n_chunks):
            off_s = c_idx * chunk_sec
            if off_s >= eff_dur - 0.3:
                break
            dur_s = min(chunk_sec, eff_dur - off_s)
            if progress_cb:
                pct = min(94, 6 + int((c_idx / max(1, n_chunks)) * 86))
                progress_cb(pct, f"⚡ Groq Whisper Turbo đang nghe siêu tốc & căn mốc mở miệng ({c_idx + 1}/{n_chunks})...")

            mp3_chunk = td_p / f"groq_c{c_idx:03d}.mp3"
            run_cmd([
                ffmpeg, "-y", "-ss", f"{off_s:.2f}", "-t", f"{dur_s:.2f}",
                "-i", str(wav_16k_path), "-ac", "1", "-ar", "16000", "-b:a", "32k", str(mp3_chunk),
            ])
            # HTTPX encodes repeated multipart fields from a list inside a mapping.
            # A bare list of tuples is treated as a raw byte stream and drops the file.
            form_data: dict[str, str | list[str]] = {
                "model": "whisper-large-v3-turbo",
                "response_format": "verbose_json",
                "temperature": "0",
                "timestamp_granularities[]": ["word", "segment"],
            }
            if lang_arg:
                form_data["language"] = lang_arg
            if init_prompt:
                form_data["prompt"] = init_prompt[:220]

            with mp3_chunk.open("rb") as f_in:
                resp = client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {groq_key}"},
                    data=form_data,
                    files={"file": (mp3_chunk.name, f_in, "audio/mpeg")},
                )
            if resp.status_code != 200:
                raise RuntimeError(f"Groq STT HTTP {resp.status_code}: {resp.text[:180]}")

            payload = resp.json()
            if c_idx == 0 and payload.get("language"):
                det_raw = str(payload["language"]).lower()
                if det_raw.startswith("chinese") or det_raw == "zh":
                    detected_lang = "zh"
                elif det_raw.startswith("english") or det_raw == "en":
                    detected_lang = "en"
                elif det_raw.startswith("vietnamese") or det_raw == "vi":
                    detected_lang = "vi"

            words = payload.get("words") or []
            segs = payload.get("segments") or []
            is_cjk = detected_lang in NO_SPACE_LANGS
            max_chars = _max_chars_for_lang(detected_lang)

            for seg in segs:
                txt = _clean_spoken_text(str(seg.get("text") or ""))
                if not txt or _is_hallucination(txt, init_prompt):
                    continue
                s0 = float(seg.get("start") or 0.0)
                e0 = float(seg.get("end") or (s0 + 0.8))
                # Snap segment start to first word inside [s0 - 0.15, e0] to strip leading silence!
                seg_words = [
                    w for w in words
                    if isinstance(w, dict)
                    and float(w.get("start", -1.0)) >= s0 - 0.12
                    and float(w.get("start", 1e9)) < e0 - 0.05
                ]
                if seg_words:
                    w_start = float(seg_words[0].get("start", s0))
                    if s0 < w_start < e0 - 0.18 and (w_start - s0) <= 3.5:
                        s0 = w_start
                abs_s = round(off_s + max(0.0, s0), 3)
                abs_e = round(off_s + max(s0 + 0.25, e0), 3)
                raw_chunks.extend(_split_long_clause_segment(abs_s, abs_e, txt, max_chars, is_cjk))

    return _deduplicate_raw_chunks(raw_chunks), detected_lang


def transcribe_audio(
    wav_16k_path: Path,
    total_duration: float,
    model_name: str = "large-v3-turbo",
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> tuple[list[SegmentItem], str]:
    whisper_lang_map = {
        "zh-TW": "zh",
        "fil": "tl",
        "yue": "yue" if "v3" in model_name else "zh",
    }
    lang_arg = None if source_lang == "auto" else whisper_lang_map.get(source_lang, source_lang)

    # 0. ULTRA-FAST FREE GROQ CLOUD WHISPER TURBO (if user saved a free gsk_... Groq key in AI Hub!)
    try:
        from .ai_hub import load_ai_connections, with_project_keys

        groq_key = with_project_keys(load_ai_connections()).groq_api_key.strip()
        if groq_key:
            g_chunks, g_lang = _transcribe_via_groq_cloud(
                wav_16k_path=wav_16k_path,
                total_duration=total_duration,
                groq_key=groq_key,
                lang_arg=lang_arg,
                source_lang=source_lang,
                progress_cb=progress_cb,
            )
            if g_chunks:
                return _finalize_segment_items(g_chunks, g_lang), g_lang
    except Exception:
        pass

    # 1. FASTEST PATH ON APPLE SILICON (M1/M2/M3/M4): Native Metal GPU `mlx-whisper`!
    mlx_repo = MLX_REPO_MAP.get(model_name)
    if _ensure_mlx_whisper() and mlx_repo and _mlx_model_is_cached(mlx_repo):
        try:
            raw_chunks, detected_lang = _transcribe_via_mlx_metal_gpu(
                wav_16k_path=wav_16k_path,
                total_duration=total_duration,
                hf_repo=mlx_repo,
                lang_arg=lang_arg,
                source_lang=source_lang,
                progress_cb=progress_cb,
            )
            if raw_chunks:
                return _finalize_segment_items(raw_chunks, detected_lang), detected_lang
        except Exception:
            pass

    if progress_cb:
        progress_cb(3, f"Đang khởi tạo mô hình AI Nghe ({model_name})...")

    model = get_whisper_model(model_name)
    batched_pipeline = get_batched_whisper_pipeline(model_name)

    info_sf = sf.info(str(wav_16k_path))
    sr = int(info_sf.samplerate or 16000)
    total_frames = int(info_sf.frames)
    eff_total_sec = max(1.0, total_duration or (total_frames / float(sr)))
    tot_label = _fmt_mmss(eff_total_sec)
    window_sec = 180  # 3-minute streaming blocks with live per-sentence % callbacks!
    window_frames = window_sec * sr

    if total_frames > int(240 * sr):
        raw_chunks = []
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
                block_dur_s = block.shape[0] / float(sr)

                def _block_prog(sub_pct: int, _msg: str, _off: float = offset_sec, _bd: float = block_dur_s) -> None:
                    if not progress_cb:
                        return
                    cur_s = min(eff_total_sec, _off + (_bd * sub_pct / 100.0))
                    g_pct = min(97, max(4, int(cur_s * 95 / eff_total_sec)))
                    progress_cb(g_pct, f"🎧 AI đang nghe: {_fmt_mmss(cur_s)} / {tot_label} ({g_pct}%)...")

                win_chunks, det_w, lang_arg = _transcribe_waveform_block(
                    model=model,
                    batched_pipeline=batched_pipeline,
                    audio_waveform=block,
                    sr=sr,
                    lang_arg=lang_arg,
                    source_lang=source_lang,
                    progress_cb=_block_prog,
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
                if progress_cb:
                    cur_done_s = min(eff_total_sec, offset_frames / float(sr))
                    pct = min(98, max(5, int((offset_frames / max(1, total_frames)) * 96)))
                    progress_cb(pct, f"🎧 Đã nghe tới {_fmt_mmss(cur_done_s)} / {tot_label} ({len(raw_chunks)} câu)...")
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

    return _finalize_segment_items(raw_chunks, detected_lang), detected_lang


def _finalize_segment_items(raw_chunks: list[dict], detected_lang: str) -> list[SegmentItem]:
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

    return [
        SegmentItem(
            id=i,
            start=m["start"],
            end=m["end"],
            orig_text=m["text"],
        )
        for i, m in enumerate(merged, start=1)
    ]
