from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import re
from typing import Callable, Optional
import warnings

warnings.filterwarnings("ignore", category=SyntaxWarning)

from deep_translator import GoogleTranslator, MyMemoryTranslator
import httpx
import translators as ts

from .config import TARGET_LANG_MAP
from .schemas import JobOptions, SegmentItem


MYMEMORY_SRC_MAP = {
    "zh": "zh-CN",
    "auto": "en-US",
    "en": "en-US",
    "ja": "ja-JP",
    "ko": "ko-KR",
    "th": "th-TH",
    "es": "es-ES",
    "fr": "fr-FR",
    "de": "de-DE",
    "ru": "ru-RU",
    "id": "id-ID",
    "pt": "pt-BR",
    "hi": "hi-IN",
    "ar": "ar-SA",
    "vi": "vi-VN",
}


def _engine_lang_code(engine: str, lang: str, is_source: bool = False) -> str:
    if not lang or lang == "auto":
        return "auto"
    if lang == "zh":
        if engine == "alibaba":
            return "zh"
        if engine == "bing":
            return "zh-Hans"
        if engine == "sogou":
            return "zh-CHS"
        if engine == "google":
            return "zh-CN"
    return lang


def _build_system_prompt(target_lang: str) -> str:
    t_info = TARGET_LANG_MAP.get(target_lang, TARGET_LANG_MAP["vi"])
    lang_label = t_info["native_name"]
    return f"""You are an expert audiovisual translator and dubbing script adapter for Bilibili / global videos.
Translate all subtitle lines naturally into {lang_label} (language code: {target_lang}).
Mandatory rules:
1. Use natural, conversational spoken phrasing suitable for voiceover dubbing and subtitles in {lang_label}.
2. Keep each translated line concise so its spoken duration matches the original speaker's timing.
3. Accurately adapt internet slang, idioms, gaming/anime/tech terms into natural {lang_label}.
4. Preserve exact item count and `id` values. Return ONLY valid JSON: [{{"id": 1, "tr": "..."}}, ...]"""


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _translate_single_free(text: str, target_lang: str, source_lang: str = "auto") -> str:
    clean = text.replace("\n", " ").strip()
    if not clean:
        return ""
    if source_lang == target_lang:
        return clean

    for engine in ("alibaba", "bing", "sogou"):
        try:
            from_code = _engine_lang_code(engine, source_lang, is_source=True)
            to_code = _engine_lang_code(engine, target_lang)
            out = ts.translate_text(
                clean,
                translator=engine,
                from_language=from_code,
                to_language=to_code,
            )
            if out and out.strip() and out.strip() != clean:
                return _clean_text(out)
        except Exception:
            continue

    try:
        g_from = _engine_lang_code("google", source_lang, is_source=True)
        g_to = _engine_lang_code("google", target_lang)
        out = GoogleTranslator(source=g_from, target=g_to).translate(clean)
        if out and out.strip() and out.strip() != clean:
            return _clean_text(out)
    except Exception:
        pass

    try:
        mm_src = MYMEMORY_SRC_MAP.get(source_lang, "zh-CN")
        mm_tgt = TARGET_LANG_MAP.get(target_lang, TARGET_LANG_MAP["vi"])["mm_code"]
        if mm_src != mm_tgt:
            out = MyMemoryTranslator(source=mm_src, target=mm_tgt).translate(clean)
            if out and out.strip():
                return _clean_text(out)
    except Exception:
        pass

    return clean


def _translate_texts_free(
    texts: list[str],
    target_lang: str,
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    lang_label: str = "",
) -> list[str]:
    if not texts:
        return []
    if source_lang == target_lang:
        return [_clean_text(t) for t in texts]

    results: list[str] = [""] * len(texts)
    batch_size = 16
    total = len(texts)

    for start_idx in range(0, total, batch_size):
        batch = [t.replace("\n", " ").strip() for t in texts[start_idx : start_idx + batch_size]]
        joined = "\n".join(batch)
        translated_lines: Optional[list[str]] = None

        for batch_engine in ("alibaba", "sogou", "bing"):
            try:
                from_code = _engine_lang_code(batch_engine, source_lang, is_source=True)
                to_code = _engine_lang_code(batch_engine, target_lang)
                raw_out = ts.translate_text(
                    joined,
                    translator=batch_engine,
                    from_language=from_code,
                    to_language=to_code,
                )
                if raw_out:
                    lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
                    if len(lines) == len(batch):
                        translated_lines = lines
                        break
            except Exception:
                continue

        if translated_lines is None:
            try:
                g_from = _engine_lang_code("google", source_lang, is_source=True)
                g_to = _engine_lang_code("google", target_lang)
                raw_out = GoogleTranslator(source=g_from, target=g_to).translate(joined)
                if raw_out:
                    lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
                    if len(lines) == len(batch):
                        translated_lines = lines
            except Exception:
                translated_lines = None

        if translated_lines is None:
            with ThreadPoolExecutor(max_workers=4) as pool:
                translated_lines = list(
                    pool.map(lambda line: _translate_single_free(line, target_lang, source_lang), batch)
                )

        for offset, tr in enumerate(translated_lines):
            results[start_idx + offset] = _clean_text(tr)

        if progress_cb:
            done = min(total, start_idx + len(batch))
            pct = int(done * 100 / total)
            progress_cb(pct, f"Đang dịch sang {lang_label or target_lang} ({done}/{total} câu)...")

    return results


def _extract_json_array(raw_text: str) -> list[dict]:
    raw_text = raw_text.strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
    parsed = json.loads(raw_text)
    if isinstance(parsed, dict):
        for v in parsed.values():
            if isinstance(v, list):
                return v
    if isinstance(parsed, list):
        return parsed
    raise ValueError("Phản hồi JSON từ AI không đúng định dạng danh sách.")


def _translate_texts_llm(
    texts: list[str],
    target_lang: str,
    options: JobOptions,
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    lang_label: str = "",
) -> list[str]:
    api_key = (options.api_key or "").strip()
    if not api_key:
        raise ValueError(f"Bạn đã chọn {options.translation_engine.upper()} API nhưng chưa nhập API Key.")

    sys_prompt = _build_system_prompt(target_lang)
    results: list[str] = [""] * len(texts)
    batch_size = 35
    total = max(1, len(texts))

    with httpx.Client(timeout=60.0) as client:
        for start_idx in range(0, len(texts), batch_size):
            batch = texts[start_idx : start_idx + batch_size]
            payload_items = [{"id": i + 1, "text": txt} for i, txt in enumerate(batch)]
            user_prompt = (
                f"Style: {options.translation_style}\n"
                f"Target language: {lang_label or target_lang}\n"
                f"Items:\n{json.dumps(payload_items, ensure_ascii=False)}"
            )

            if options.translation_engine == "gemini":
                model = (options.api_model or "gemini-2.5-flash").strip()
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                resp = client.post(
                    url,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json={
                        "systemInstruction": {"parts": [{"text": sys_prompt}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "temperature": 0.3,
                            "responseMimeType": "application/json",
                        },
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Lỗi Gemini API ({resp.status_code}): {resp.text[:300]}")
                text_out = (
                    resp.json()
                    .get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "[]")
                )
            else:
                base_url = (options.api_base_url or "https://api.openai.com/v1").strip().rstrip("/")
                model = (options.api_model or "gpt-4o-mini").strip()
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "temperature": 0.3,
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Lỗi OpenAI API ({resp.status_code}): {resp.text[:300]}")
                text_out = resp.json()["choices"][0]["message"]["content"]

            arr = _extract_json_array(text_out)
            tr_map = {
                int(item["id"]): str(item.get("tr") or item.get("vi") or "").strip()
                for item in arr
                if "id" in item
            }

            for offset, orig_txt in enumerate(batch):
                results[start_idx + offset] = _clean_text(
                    tr_map.get(offset + 1) or _translate_single_free(orig_txt, target_lang, source_lang)
                )

            if progress_cb:
                done = min(total, start_idx + len(batch))
                pct = int(done * 100 / total)
                progress_cb(pct, f"AI đang dịch sang {lang_label or target_lang} ({done}/{total} câu)...")

    return results


def translate_segments(
    segments: list[SegmentItem],
    options: JobOptions,
    detected_source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> list[SegmentItem]:
    if not segments:
        return segments

    src_lang = detected_source_lang if options.source_lang == "auto" else options.source_lang
    src_lang = (src_lang or "auto").split()[0].strip()

    orig_texts = [s.orig_text for s in segments]
    primary_lang = options.target_lang or "vi"
    primary_label = TARGET_LANG_MAP.get(primary_lang, TARGET_LANG_MAP["vi"])["name"]

    if options.translation_engine in ("gemini", "openai"):
        primary_trs = _translate_texts_llm(orig_texts, primary_lang, options, src_lang, progress_cb, primary_label)
    else:
        primary_trs = _translate_texts_free(orig_texts, primary_lang, src_lang, progress_cb, primary_label)

    for seg, tr in zip(segments, primary_trs):
        seg.vi_text = tr
        seg.extra_translations[primary_lang] = tr

    # Translate any requested extra multi-language subtitle tracks (e.g. English, Thai, Spanish...)
    extra_langs = [
        lg for lg in dict.fromkeys(options.extra_sub_langs)
        if lg in TARGET_LANG_MAP and lg != primary_lang
    ]
    for extra_lg in extra_langs:
        extra_label = TARGET_LANG_MAP[extra_lg]["name"]
        if options.translation_engine in ("gemini", "openai"):
            extra_trs = _translate_texts_llm(orig_texts, extra_lg, options, src_lang, progress_cb, extra_label)
        else:
            extra_trs = _translate_texts_free(orig_texts, extra_lg, src_lang, progress_cb, extra_label)
        for seg, tr in zip(segments, extra_trs):
            seg.extra_translations[extra_lg] = tr

    return segments
