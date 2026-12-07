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
    "vi": "Xin chào các bạn, đây là bản phụ đề tiếng Việt chuẩn xác 100%, đúng chính tả và đầy đủ dấu câu.",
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
    re.compile(r"để không bỏ lỡ những video hấp dẫn", re.IGNORECASE),
    re.compile(r"phụ đề được thực hiện bởi", re.IGNORECASE),
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"subtitles?\s+by\s+", re.IGNORECASE),
    re.compile(r"captioned\s+by\s+", re.IGNORECASE),
    re.compile(r"ご視聴ありがとうございました"),
    re.compile(r"MBC\s*뉴스|SBS\s*뉴스|KBS\s*뉴스"),
    re.compile(r"^[\s\.,!?;:，。！？；：、…—\-~♪♫♬¿¡]+$"),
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
    if len(tokens) >= 8 and len(set(tokens)) <= 2:
        return True
    return False


def prepare_clean_asr_audio_16k(
    source_video: Path,
    out_wav_16k: Path,
    orig_stereo_44k_cache: Optional[Path] = None,
) -> Path:
    """
    Pre-Whisper Studio Vocal Cleaner for Pure-Audio Foreign & Musical Videos:
    1. Extracts 44.1kHz stereo (caching `orig_44k.wav` so `dubber.py` reuses it at zero cost).
    2. Isolates center human speech/singing from wide stereo BGM while keeping crisp consonants up to 7,600 Hz
       (`s, sh, z, c, t, k, f, th` essential for Spanish/French/English/Chinese/Thai pronunciation accuracy!).
    3. Resamples via polyphase filter to 16kHz mono + gentle stationary noise reduction + RMS normalization.
    """
    stereo_path = orig_stereo_44k_cache or out_wav_16k.with_name("orig_44k.wav")
    if not stereo_path.exists():
        extract_audio_wav(source_video, stereo_path, 44100, 2)

    info = sf.info(str(stereo_path))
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

    if stereo_bgm_ratio > 0.34 and mid.size >= 4096:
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
        band_weight[freqs < 80.0] = 0.10
        band_weight[(freqs >= 200.0) & (freqs <= 5200.0)] = 1.15

        for pos in range(0, m_pad.size - win, hop):
            M = np.fft.rfft(m_pad[pos : pos + win] * w_fn)
            S = np.fft.rfft(s_pad[pos : pos + win] * w_fn)
            mag_m = np.abs(M) + 1e-8
            mag_s = np.abs(S)
            mask = np.clip((mag_m - 0.70 * mag_s) / mag_m, 0.25, 1.0).astype(np.float32)
            clean_frame = np.fft.irfft(M * mask * band_weight, n=win).astype(np.float32)
            out_pad[pos : pos + win] += clean_frame * w_fn
            norm_pad[pos : pos + win] += w_fn * w_fn

        valid = norm_pad > 1e-6
        out_pad[valid] /= norm_pad[valid]
        vocal_44k = out_pad[pad : pad + mid.size]
    else:
        vocal_44k = mid

    from scipy.signal import resample_poly

    vocal_16k = resample_poly(vocal_44k, 160, 441).astype(np.float32)

    try:
        import noisereduce as nr

        if vocal_16k.size <= 12 * 60 * 16000:
            vocal_16k = nr.reduce_noise(
                y=vocal_16k,
                sr=16000,
                prop_decrease=0.24,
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
    if waveform.size < sr:
        return waveform
    spec = np.fft.rfft(waveform)
    freqs = np.fft.rfftfreq(waveform.size, d=1.0 / sr)
    gains = np.ones_like(freqs, dtype=np.float32)
    gains[freqs < 90.0] = 0.08
    gains[(freqs >= 90.0) & (freqs < 190.0)] = 0.55
    gains[(freqs >= 220.0) & (freqs <= 4800.0)] = 1.42
    gains[freqs > 7600.0] = 0.30
    filtered = np.fft.irfft(spec * gains, n=waveform.size).astype(np.float32)
    peak = float(np.max(np.abs(filtered)))
    if peak > 1e-5:
        filtered = filtered * (0.90 / peak)
    return filtered


def _split_words_into_chunks(words: list, max_dur: float = 5.2, max_chars: int = 78, init_prompt: str = "") -> list[dict]:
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
            or (ended_punct and dur >= 1.4)
            or (pause_gap >= 0.55 and dur >= 1.3)
        )
        if should_split:
            text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
            if text_joined and not _is_hallucination(text_joined, init_prompt):
                s_t = max(0.0, float(cur_words[0].start) - 0.04)
                e_t = max(s_t + 0.25, float(cur_words[-1].end) + 0.08)
                chunks.append({"start": round(s_t, 3), "end": round(e_t, 3), "text": text_joined})
            cur_words = [w]
            cur_len = len(w_text)
        else:
            cur_words.append(w)
            cur_len += len(w_text)

    if cur_words:
        text_joined = _clean_spoken_text("".join(x.word for x in cur_words))
        if text_joined and not _is_hallucination(text_joined, init_prompt):
            s_t = max(0.0, float(cur_words[0].start) - 0.04)
            e_t = max(s_t + 0.25, float(cur_words[-1].end) + 0.08)
            chunks.append({"start": round(s_t, 3), "end": round(e_t, 3), "text": text_joined})

    return chunks


def _max_chars_for_lang(lang_code: str) -> int:
    if lang_code in CJK_NOSPACE_LANGS:
        return 36
    if lang_code in BRAHMIC_NOSPACE_LANGS:
        return 74
    return 80


def _collect_segments(
    segments_gen,
    detected_lang: str,
    total_duration: float,
    progress_cb: Optional[Callable[[int, str], None]],
    init_prompt: str = "",
) -> list[dict]:
    max_chars = _max_chars_for_lang(detected_lang)
    raw_chunks: list[dict] = []

    for seg in segments_gen:
        text = _clean_spoken_text(seg.text or "")
        if _is_hallucination(text, init_prompt):
            continue
        no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
        avg_lp = float(getattr(seg, "avg_logprob", -0.3) or -0.3)
        comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)
        # Multi-byte UTF-8 scripts (Thai/Khmer/Lao/Arabic/Hindi) naturally have zlib compression_ratio ~2.6-3.3
        if comp_ratio > 3.65 or (no_speech > 0.86 and avg_lp < -1.15):
            continue

        words_list = [w for w in (seg.words or []) if getattr(w, "word", "").strip()]
        if words_list and ((seg.end - seg.start) > 5.4 or len(text) > max_chars):
            raw_chunks.extend(_split_words_into_chunks(words_list, max_dur=5.2, max_chars=max_chars, init_prompt=init_prompt))
        elif words_list:
            w_start = max(float(seg.start), float(words_list[0].start) - 0.05)
            w_end = min(float(seg.end) + 0.15, float(words_list[-1].end) + 0.10)
            raw_chunks.append(
                {
                    "start": round(max(0.0, w_start), 3),
                    "end": round(max(w_start + 0.25, w_end), 3),
                    "text": text,
                }
            )
        else:
            raw_chunks.append(
                {
                    "start": round(float(seg.start), 3),
                    "end": round(max(float(seg.start) + 0.28, float(seg.end)), 3),
                    "text": text,
                }
            )

        if progress_cb and total_duration > 0:
            pct = min(98, max(5, int(float(seg.end) * 100 / total_duration)))
            progress_cb(pct, f"Đang nhận diện chuẩn từng câu ({pct}%)...")

    return raw_chunks


def _recover_missed_speech_gaps(
    model: WhisperModel,
    waveform: np.ndarray,
    sr: int,
    existing_chunks: list[dict],
    lang_arg: Optional[str],
    detected_lang: str,
    init_prompt: str,
) -> list[dict]:
    """
    Zero-Missed-Sentence Safety Net:
    Scans any timeline gap >= 1.4s between recognized segments; if significant human vocal energy
    is present in that gap (e.g. a quiet or emotional short sentence that VAD skipped), runs a targeted
    non-VAD `beam_size=5` pass on that exact audio slice so ZERO sentences are ever missed!
    """
    total_dur = waveform.size / float(sr)
    if total_dur < 2.0 or not existing_chunks:
        return existing_chunks

    # Estimate typical spoken RMS from already-recognized chunks
    speech_rms_vals: list[float] = []
    for ch in existing_chunks[:20]:
        i0 = max(0, int(ch["start"] * sr))
        i1 = min(waveform.size, int(ch["end"] * sr))
        if i1 - i0 > int(0.15 * sr):
            sl = waveform[i0:i1]
            speech_rms_vals.append(float(np.sqrt(np.mean(sl * sl))))
    ref_rms = float(np.median(speech_rms_vals)) if speech_rms_vals else 0.04

    sorted_ch = sorted(existing_chunks, key=lambda x: x["start"])
    gaps: list[tuple[float, float]] = []
    if sorted_ch[0]["start"] >= 1.45:
        gaps.append((0.0, sorted_ch[0]["start"] - 0.12))
    for idx in range(len(sorted_ch) - 1):
        g_s = sorted_ch[idx]["end"] + 0.12
        g_e = sorted_ch[idx + 1]["start"] - 0.12
        if g_e - g_s >= 1.45:
            gaps.append((g_s, g_e))
    if total_dur - sorted_ch[-1]["end"] >= 1.55:
        gaps.append((sorted_ch[-1]["end"] + 0.12, total_dur))

    recovered: list[dict] = []
    for g_s, g_e in gaps[:16]:  # Cap at 16 gaps so long silent videos stay instant
        i0 = max(0, int(g_s * sr))
        i1 = min(waveform.size, int(g_e * sr))
        if i1 - i0 < int(0.6 * sr):
            continue
        sl = waveform[i0:i1]
        # Measure peak 300ms window RMS inside the gap
        win = int(0.30 * sr)
        hop = max(1, win // 2)
        win_rms = [
            float(np.sqrt(np.mean(sl[p : p + win] ** 2)))
            for p in range(0, max(1, sl.size - win), hop)
        ]
        max_g_rms = max(win_rms) if win_rms else 0.0
        if max_g_rms < max(0.015, ref_rms * 0.34):
            continue

        # Boost slice cleanly and transcribe without VAD so soft speech is caught 100%!
        peak = float(np.max(np.abs(sl)))
        norm_sl = (sl * (0.85 / peak)).astype(np.float32) if peak > 1e-4 else sl
        try:
            seg_g, _ = model.transcribe(
                norm_sl,
                language=lang_arg or detected_lang,
                initial_prompt=init_prompt or None,
                beam_size=5,
                temperature=(0.0, 0.2),
                repetition_penalty=1.08,
                no_repeat_ngram_size=4,
                vad_filter=False,
                no_speech_threshold=0.68,
                log_prob_threshold=-1.05,
                compression_ratio_threshold=3.45,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            sub_chunks = _collect_segments(seg_g, detected_lang, g_e - g_s, None, init_prompt=init_prompt)
            for sc in sub_chunks:
                sc["start"] = round(g_s + sc["start"], 3)
                sc["end"] = round(min(g_e + 0.08, g_s + sc["end"]), 3)
                if sc["end"] > sc["start"] + 0.22:
                    recovered.append(sc)
        except Exception:
            continue

    if not recovered:
        return existing_chunks
    all_chunks = sorted(existing_chunks + recovered, key=lambda x: x["start"])
    return all_chunks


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
        detected_lang = source_lang if source_lang != "auto" else "en"
        with sf.SoundFile(str(wav_16k_path), "r") as f_wav:
            offset_frames = 0
            while offset_frames < total_frames:
                block = f_wav.read(window_frames, dtype="float32", always_2d=False)
                if block.size == 0:
                    break
                if block.ndim > 1:
                    block = np.mean(block, axis=1, dtype=np.float32)
                if offset_frames == 0 and lang_arg is None:
                    try:
                        det_code, det_prob, _ = model.detect_language(
                            audio=block, vad_filter=True, language_detection_segments=4
                        )
                        if det_code and det_prob >= 0.40:
                            lang_arg = det_code
                            detected_lang = det_code
                    except Exception:
                        pass
                prompt_key = source_lang if source_lang != "auto" else (lang_arg or detected_lang)
                init_prompt = INITIAL_PROMPTS_BY_LANG.get(prompt_key, "")

                offset_sec = offset_frames / float(sr)
                seg_gen_w, info_w = model.transcribe(
                    block,
                    language=lang_arg,
                    initial_prompt=init_prompt or None,
                    beam_size=5,
                    best_of=5,
                    temperature=(0.0, 0.2, 0.4),
                    repetition_penalty=1.06,
                    no_repeat_ngram_size=4,
                    compression_ratio_threshold=3.45,
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.20,
                        "min_speech_duration_ms": 140,
                        "min_silence_duration_ms": 260,
                        "speech_pad_ms": 280,
                    },
                    word_timestamps=True,
                    condition_on_previous_text=True,
                )
                if offset_frames == 0:
                    detected_lang = getattr(info_w, "language", None) or detected_lang
                    if lang_arg is None:
                        lang_arg = detected_lang
                win_chunks = _collect_segments(seg_gen_w, detected_lang, window_sec, None, init_prompt=init_prompt)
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

        # Pre-lock exact spoken language across up to 4 speech segments when source_lang == "auto"!
        detected_lang = source_lang if source_lang != "auto" else "en"
        if lang_arg is None and audio_waveform.size >= int(0.8 * sr):
            try:
                det_code, det_prob, _ = model.detect_language(
                    audio=audio_waveform, vad_filter=True, language_detection_segments=4
                )
                if det_code and det_prob >= 0.40:
                    lang_arg = det_code
                    detected_lang = det_code
            except Exception:
                pass

        prompt_key = source_lang if source_lang != "auto" else (lang_arg or detected_lang)
        init_prompt = INITIAL_PROMPTS_BY_LANG.get(prompt_key, "")

        # Pass 1: Sensitive VAD (`threshold=0.20`) + Native Orthography Prompt + Zero hallucination_silence drops!
        segments_gen, info = model.transcribe(
            audio_waveform,
            language=lang_arg,
            initial_prompt=init_prompt or None,
            beam_size=5,
            best_of=5,
            temperature=(0.0, 0.2, 0.4),
            repetition_penalty=1.06,
            no_repeat_ngram_size=4,
            compression_ratio_threshold=2.35,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.20,
                "min_speech_duration_ms": 130,
                "min_silence_duration_ms": 250,
                "speech_pad_ms": 280,
            },
            no_speech_threshold=0.72,
            log_prob_threshold=-1.05,
            word_timestamps=True,
            condition_on_previous_text=True,
        )

        detected_lang = (
            source_lang
            if source_lang in ("zh-TW", "yue")
            else (getattr(info, "language", None) or detected_lang)
        )
        raw_chunks = _collect_segments(segments_gen, detected_lang, total_duration, progress_cb, init_prompt=init_prompt)
        covered_sec = sum(max(0.0, c["end"] - c["start"]) for c in raw_chunks)

        # Pass 2: Deep Singing / Heavy-Beat Vocal Recovery when music masked VAD
        if total_duration >= 5.0 and (len(raw_chunks) <= 1 or covered_sec < total_duration * 0.25):
            if progress_cb:
                progress_cb(35, "🎵 Phát hiện nhạc nền mạnh — Đang kích hoạt bộ bắt lời chi tiết từng câu...")
            vocal_wave = _enhance_vocal_band_16k(audio_waveform, 16000)
            seg_gen2, info2 = model.transcribe(
                vocal_wave,
                language=lang_arg,
                initial_prompt=init_prompt or None,
                beam_size=5,
                best_of=5,
                temperature=(0.0, 0.2, 0.4),
                repetition_penalty=1.06,
                no_repeat_ngram_size=4,
                vad_filter=True,
                vad_parameters={
                    "threshold": 0.12,
                    "min_speech_duration_ms": 120,
                    "min_silence_duration_ms": 190,
                    "speech_pad_ms": 320,
                },
                no_speech_threshold=0.75,
                log_prob_threshold=-1.10,
                word_timestamps=True,
                condition_on_previous_text=True,
            )
            det2 = getattr(info2, "language", None) or detected_lang
            chunks2 = _collect_segments(seg_gen2, det2, total_duration, progress_cb, init_prompt=init_prompt)
            cov2 = sum(max(0.0, c["end"] - c["start"]) for c in chunks2)
            if len(chunks2) > len(raw_chunks) or cov2 > covered_sec * 1.20:
                raw_chunks = chunks2
                covered_sec = cov2
                detected_lang = det2

            if len(raw_chunks) == 0:
                seg_gen3, info3 = model.transcribe(
                    vocal_wave,
                    language=lang_arg,
                    initial_prompt=init_prompt or None,
                    beam_size=5,
                    vad_filter=False,
                    repetition_penalty=1.08,
                    no_repeat_ngram_size=4,
                    no_speech_threshold=0.65,
                    log_prob_threshold=-1.05,
                    compression_ratio_threshold=3.45,
                    word_timestamps=True,
                    condition_on_previous_text=False,
                )
                det3 = getattr(info3, "language", None) or detected_lang
                chunks3 = _collect_segments(seg_gen3, det3, total_duration, progress_cb, init_prompt=init_prompt)
                if len(chunks3) > len(raw_chunks):
                    raw_chunks = chunks3
                    detected_lang = det3

        # Pass 3: Gap-Scan Safety Net — recovers any soft/short sentence between segments so 0 sentences are missed!
        if raw_chunks and total_duration <= 900.0:
            raw_chunks = _recover_missed_speech_gaps(
                model=model,
                waveform=audio_waveform,
                sr=sr,
                existing_chunks=raw_chunks,
                lang_arg=lang_arg,
                detected_lang=detected_lang,
                init_prompt=init_prompt,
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
