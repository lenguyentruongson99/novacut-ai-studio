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
        if engine in ("google", "gtx"):
            return "zh-CN"
        if engine == "bing":
            return "zh-Hans"
        if engine == "sogou":
            return "zh-CHS"
        return "zh"
    return lang


def _parse_glossary_pairs(raw_glossary: str) -> list[tuple[str, str]]:
    """
    Parses optional user glossary rules like:
    'Solar System=Hệ Mặt Trời, Milky Way=Dải Ngân Hà; MC -> người dẫn'
    """
    pairs: list[tuple[str, str]] = []
    if not raw_glossary or not raw_glossary.strip():
        return pairs
    for token in re.split(r"[,;\n]+", raw_glossary):
        token = token.strip()
        if not token:
            continue
        for sep in ("=", "->", ":"):
            if sep in token:
                k, v = token.split(sep, 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    pairs.append((k, v))
                break
    return pairs


VI_BUILTIN_SYNONYMS: dict[str, list[str]] = {
    "i": ["tôi", "ta"],
    "me": ["tôi", "ta"],
    "you": ["bạn", "cậu", "ngươi"],
    "we": ["chúng tôi", "chúng ta"],
    "us": ["chúng tôi", "chúng ta"],
    "我": ["tôi", "con", "ta"],
    "你": ["bạn", "con", "ngươi", "cậu"],
    "我们": ["chúng tôi", "chúng ta"],
    "师父": ["sư phụ", "thầy", "tôn sư"],
    "师兄": ["sư huynh", "đàn anh"],
    "宗门": ["môn phái", "tông môn", "tông phái", "giáo phái"],
    "掌门": ["chưởng môn", "thủ lĩnh", "trưởng môn", "môn chủ", "chủ môn", "thủ môn"],
    "修炼": ["tu luyện", "luyện tập", "tu hành"],
    "solar system": ["hệ mặt trời", "thái dương hệ"],
    "milky way": ["dải ngân hà", "ngân hà"],
    "black hole": ["hố đen", "lỗ đen"],
}


def _source_contains_term(orig_line: str, src_term: str) -> bool:
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", src_term):
        if len(src_term) == 1 and src_term in ("我", "你", "他", "她", "它"):
            return bool(re.search(rf"{re.escape(src_term)}(?!们)", orig_line))
        return src_term in orig_line
    if len(src_term) >= 2:
        return bool(re.search(rf"(?<!\w){re.escape(src_term)}(?!\w)", orig_line, flags=re.IGNORECASE))
    if len(src_term) == 1 and src_term.isalpha():
        return bool(re.search(rf"(?<!\w){re.escape(src_term)}(?!\w)", orig_line))
    return False


def _build_glossary_candidates(
    glossary_pairs: list[tuple[str, str]],
    target_lang: str,
    source_lang: str = "auto",
) -> list[tuple[str, str, list[str]]]:
    """
    For each `(src_term, dst_term)`, resolves all default MT renderings of `src_term`
    (combining built-in synonyms + live 1-shot MT probing) so we can align `tr_line` cleanly
    WITHOUT ever corrupting the natural source sentence sent to the Neural MT!
    """
    if not glossary_pairs:
        return []
    enriched: list[tuple[str, str, list[str]]] = []
    for src_t, dst_t in sorted(glossary_pairs, key=lambda x: len(x[0]), reverse=True):
        cands: list[str] = [src_t, dst_t]
        if target_lang == "vi":
            cands.extend(VI_BUILTIN_SYNONYMS.get(src_t.lower(), []))
        if len(src_t) >= 2:
            try:
                probed = _translate_single_free(src_t, target_lang, source_lang).strip(" .,!?;:")
                if probed and len(probed) >= 2:
                    cands.append(probed)
            except Exception:
                pass
        # Deduplicate longest first
        uniq: list[str] = []
        seen: set[str] = set()
        for c in sorted(cands, key=len, reverse=True):
            cl = c.strip().lower()
            if cl and cl not in seen:
                seen.add(cl)
                uniq.append(c.strip())
        enriched.append((src_t, dst_t, uniq))
    return enriched


def _polish_subtitle_text(
    text: str,
    target_lang: str,
    glossary_pairs: list[tuple[str, str]],
    orig_line: str = "",
    enriched_glossary: Optional[list[tuple[str, str, list[str]]]] = None,
) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return ""
    # Strip any residual anchor brackets if an engine echoed them partially
    t = re.sub(r"^\s*[\[⟦\(]?\s*#?\d+\s*[\]⟧\)]\s*[:.\-]?\s*", "", t).strip()
    # Fix awkward spaces before punctuation produced by MT engines
    t = re.sub(r"\s+([,.;:!?…])", r"\1", t)
    t = re.sub(r"([,.;:!?])([^\s\d.,!?\"'”’)])", r"\1 \2", t)
    t = re.sub(r"\s+", " ", t).strip()

    # Source-gated glossary alignment: only triggers on lines whose `orig_line` contained `src_term`
    rules = enriched_glossary if enriched_glossary is not None else [
        (s, d, [s, d] + (VI_BUILTIN_SYNONYMS.get(s.lower(), []) if target_lang == "vi" else []))
        for s, d in sorted(glossary_pairs, key=lambda x: len(x[0]), reverse=True)
    ]
    for src_term, dst_term, candidates in rules:
        if orig_line and not _source_contains_term(orig_line, src_term):
            continue
        for cand in candidates:
            if cand == dst_term:
                # Normalize casing of dst_term if present in lowercase
                t = re.sub(rf"(?<!\w){re.escape(cand)}(?!\w)", dst_term, t, flags=re.IGNORECASE)
                continue
            if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", cand):
                if cand in t:
                    t = t.replace(cand, dst_term)
                    break
            elif cand.lower() == "tôi":
                new_t = re.sub(r"(?<!\w)(?<!chúng )tôi(?!\w)", dst_term, t, flags=re.IGNORECASE)
                if new_t != t:
                    t = new_t
                    break
            elif cand.lower() == "bạn" and dst_term.lower().startswith("các "):
                new_t = re.sub(r"(?<!\w)(?<!các )(?<!kết )(?<!tình )bạn(?!\s*bè\b)(?!\w)", dst_term, t, flags=re.IGNORECASE)
                if new_t != t:
                    t = new_t
                    break
            elif len(cand) >= 2:
                new_t = re.sub(rf"(?<!\w){re.escape(cand)}(?!\w)", dst_term, t, flags=re.IGNORECASE)
                if new_t != t:
                    t = new_t
                    break

    # Capitalize first alphabetic character for Latin/Cyrillic subtitle scripts
    if target_lang in ("vi", "en", "es", "fr", "de", "ru", "id", "pt") and t:
        for i, ch in enumerate(t):
            if ch.isalpha():
                t = t[:i] + ch.upper() + t[i + 1 :]
                break
    return t


def _build_system_prompt(target_lang: str, custom_glossary: str = "") -> str:
    t_info = TARGET_LANG_MAP.get(target_lang, TARGET_LANG_MAP["vi"])
    lang_label = t_info["native_name"]
    glossary_note = (
        f"\nMandatory glossary / pronoun rules from user: {custom_glossary.strip()}"
        if (custom_glossary or "").strip()
        else ""
    )
    return f"""You are a master cinema subtitle translator and voiceover script localization director.
Translate all subtitle lines with 100% contextual accuracy into natural, idiomatic {lang_label} (code: {target_lang}).
Mandatory rules:
1. Translate the MEANING in full context across consecutive lines — NEVER translate stiffly word-by-word.
2. Keep pronouns (e.g. anh/em, tôi/bạn, chúng ta, mình/các bạn) consistent across the entire conversation.
3. Keep each line concise and natural for spoken dubbing and crisp on-screen subtitles so timing matches the speaker.
4. Accurately localize idioms, technical/science terms, anime/gaming/film nuances.{glossary_note}
5. Preserve exact item count and `id` values. Return ONLY valid JSON: [{{"id": 1, "tr": "..."}}, ...]"""


def _extract_anchored_lines(full_translated: str, expected_count: int) -> Optional[list[str]]:
    parsed: dict[int, str] = {}
    matches = list(re.finditer(r"⟦\s*(\d+)\s*⟧", full_translated))
    if len(matches) == expected_count:
        for idx, m in enumerate(matches):
            num = int(m.group(1))
            seg_start = m.end()
            seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(full_translated)
            parsed[num] = full_translated[seg_start:seg_end].strip()
        if all(parsed.get(i + 1) for i in range(expected_count)):
            return [parsed[i + 1] for i in range(expected_count)]

    raw_lines = [re.sub(r"^⟦\s*\d+\s*⟧\s*", "", ln).strip() for ln in full_translated.splitlines() if ln.strip()]
    if len(raw_lines) == expected_count:
        return raw_lines
    return None


def _translate_bing_context_batch(
    batch: list[str],
    target_lang: str,
    source_lang: str = "auto",
) -> Optional[list[str]]:
    """
    Uses Microsoft Bing Neural MT on a 14-line `⟦1⟧..⟦14⟧` block so consecutive sentences
    share full narrative & Sino-Vietnamese / pronoun context with 0% line misalignment.
    """
    if not batch:
        return []
    from_code = _engine_lang_code("bing", source_lang, is_source=True)
    to_code = _engine_lang_code("bing", target_lang)
    joined_query = "\n".join(f"⟦{i + 1}⟧ {line}" for i, line in enumerate(batch))
    full_translated = ts.translate_text(
        joined_query,
        translator="bing",
        from_language=from_code,
        to_language=to_code,
    )
    if not full_translated or not str(full_translated).strip():
        return None
    return _extract_anchored_lines(str(full_translated), len(batch))


def _translate_google_gtx_context_batch(
    batch: list[str],
    target_lang: str,
    source_lang: str = "auto",
) -> Optional[list[str]]:
    """
    Uses Google's Neural MT (`client=gtx`) on a context-grouped block of lines
    anchored with `⟦1⟧`, `⟦2⟧`... when available without IP rate-limiting.
    """
    if not batch:
        return []
    sl = _engine_lang_code("gtx", source_lang, is_source=True)
    tl = _engine_lang_code("gtx", target_lang)
    joined_query = "\n".join(f"⟦{i + 1}⟧ {line}" for i, line in enumerate(batch))

    with httpx.Client(timeout=12.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = client.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": sl,
                "tl": tl,
                "dt": "t",
                "q": joined_query,
            },
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            return None
        full_translated = "".join(str(part[0]) for part in data[0] if part and part[0] is not None)

    return _extract_anchored_lines(full_translated, len(batch))


def _translate_sogou_context_batch(
    batch: list[str],
    target_lang: str,
    source_lang: str = "auto",
) -> Optional[list[str]]:
    if not batch:
        return []
    from_code = _engine_lang_code("sogou", source_lang, is_source=True)
    to_code = _engine_lang_code("sogou", target_lang)
    joined_query = "\n".join(f"⟦{i + 1}⟧ {line}" for i, line in enumerate(batch))
    full_translated = ts.translate_text(
        joined_query,
        translator="sogou",
        from_language=from_code,
        to_language=to_code,
    )
    if not full_translated or not str(full_translated).strip():
        return None
    return _extract_anchored_lines(str(full_translated), len(batch))


def _translate_single_free(text: str, target_lang: str, source_lang: str = "auto") -> str:
    clean = text.replace("\n", " ").strip()
    if not clean:
        return ""
    if source_lang == target_lang:
        return clean

    # 1. Microsoft Bing & Sogou Neural MT (fast, zero rate-limit, top Sino-Vietnamese & English context)
    for engine in ("bing", "sogou"):
        try:
            from_code = _engine_lang_code(engine, source_lang, is_source=True)
            to_code = _engine_lang_code(engine, target_lang)
            out = ts.translate_text(
                clean,
                translator=engine,
                from_language=from_code,
                to_language=to_code,
            )
            if out and out.strip():
                return out.strip()
        except Exception:
            continue

    # 2. Google GTX single-line neural MT
    try:
        gtx_res = _translate_google_gtx_context_batch([clean], target_lang, source_lang)
        if gtx_res and gtx_res[0].strip():
            return gtx_res[0].strip()
    except Exception:
        pass

    # 3. GoogleTranslator / Alibaba / MyMemory fallbacks
    try:
        g_from = _engine_lang_code("google", source_lang, is_source=True)
        g_to = _engine_lang_code("google", target_lang)
        out = GoogleTranslator(source=g_from, target=g_to).translate(clean)
        if out and out.strip():
            return out.strip()
    except Exception:
        pass

    try:
        from_code = _engine_lang_code("alibaba", source_lang, is_source=True)
        to_code = _engine_lang_code("alibaba", target_lang)
        out = ts.translate_text(clean, translator="alibaba", from_language=from_code, to_language=to_code)
        if out and out.strip():
            return out.strip()
    except Exception:
        pass

    # 4. MyMemory last-resort fallback
    try:
        mm_src = MYMEMORY_SRC_MAP.get(source_lang, "en-US")
        mm_tgt = TARGET_LANG_MAP.get(target_lang, TARGET_LANG_MAP["vi"])["mm_code"]
        if mm_src != mm_tgt:
            out = MyMemoryTranslator(source=mm_src, target=mm_tgt).translate(clean)
            if out and out.strip():
                return out.strip()
    except Exception:
        pass

    return clean


def _translate_texts_free(
    texts: list[str],
    target_lang: str,
    source_lang: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    lang_label: str = "",
    glossary_pairs: Optional[list[tuple[str, str]]] = None,
) -> list[str]:
    if not texts:
        return []
    gpairs = glossary_pairs or []
    if source_lang == target_lang:
        return [_polish_subtitle_text(t, target_lang, gpairs) for t in texts]

    enriched = _build_glossary_candidates(gpairs, target_lang, source_lang)
    results: list[str] = [""] * len(texts)
    batch_size = 14
    total = len(texts)

    for start_idx in range(0, total, batch_size):
        batch = [t.replace("\n", " ").strip() for t in texts[start_idx : start_idx + batch_size]]
        translated_lines: Optional[list[str]] = None

        # Multi-line Context Cascade (`⟦1⟧..⟦14⟧` anchored on pure untouched source sentences!)
        for batch_fn in (
            _translate_bing_context_batch,
            _translate_google_gtx_context_batch,
            _translate_sogou_context_batch,
        ):
            try:
                translated_lines = batch_fn(batch, target_lang, source_lang)
                if translated_lines and len(translated_lines) == len(batch):
                    break
                translated_lines = None
            except Exception:
                translated_lines = None

        # Parallel per-line fallback so not a single subtitle line is ever dropped
        if translated_lines is None:
            with ThreadPoolExecutor(max_workers=4) as pool:
                translated_lines = list(
                    pool.map(lambda ln: _translate_single_free(ln, target_lang, source_lang), batch)
                )

        for offset, tr in enumerate(translated_lines):
            results[start_idx + offset] = _polish_subtitle_text(
                tr,
                target_lang,
                gpairs,
                orig_line=batch[offset],
                enriched_glossary=enriched,
            )

        if progress_cb:
            done = min(total, start_idx + len(batch))
            pct = int(done * 100 / total)
            progress_cb(pct, f"Đang dịch chuẩn ngữ cảnh sang {lang_label or target_lang} ({done}/{total} câu)...")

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
    glossary_pairs: Optional[list[tuple[str, str]]] = None,
) -> list[str]:
    api_key = (options.api_key or "").strip()
    if not api_key:
        raise ValueError(f"Bạn đã chọn {options.translation_engine.upper()} API nhưng chưa nhập API Key.")

    gpairs = glossary_pairs or []
    sys_prompt = _build_system_prompt(target_lang, options.custom_glossary)
    results: list[str] = [""] * len(texts)
    batch_size = 32
    total = max(1, len(texts))
    prev_context_tail: list[str] = []

    with httpx.Client(timeout=65.0) as client:
        for start_idx in range(0, len(texts), batch_size):
            batch = texts[start_idx : start_idx + batch_size]
            payload_items = [{"id": i + 1, "text": txt} for i, txt in enumerate(batch)]
            ctx_block = (
                "Previous translated lines (for pronoun & story continuity only, do NOT include in output):\n"
                + "\n".join(prev_context_tail[-4:])
                + "\n\n"
                if prev_context_tail
                else ""
            )
            user_prompt = (
                f"Style: {options.translation_style}\n"
                f"Target language: {lang_label or target_lang}\n"
                f"{ctx_block}"
                f"Items to translate:\n{json.dumps(payload_items, ensure_ascii=False)}"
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
                            "temperature": 0.2,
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
                        "temperature": 0.2,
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

            prev_context_tail = []
            for offset, orig_txt in enumerate(batch):
                raw_tr = tr_map.get(offset + 1) or _translate_single_free(orig_txt, target_lang, source_lang)
                polished = _polish_subtitle_text(raw_tr, target_lang, gpairs)
                results[start_idx + offset] = polished
                prev_context_tail.append(f"{orig_txt} => {polished}")

            if progress_cb:
                done = min(total, start_idx + len(batch))
                pct = int(done * 100 / total)
                progress_cb(pct, f"AI đang dịch chuẩn ngữ cảnh sang {lang_label or target_lang} ({done}/{total} câu)...")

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
    gpairs = _parse_glossary_pairs(options.custom_glossary)

    orig_texts = [s.orig_text for s in segments]
    primary_lang = options.target_lang or "vi"
    primary_label = TARGET_LANG_MAP.get(primary_lang, TARGET_LANG_MAP["vi"])["name"]

    if options.translation_engine in ("gemini", "openai"):
        primary_trs = _translate_texts_llm(orig_texts, primary_lang, options, src_lang, progress_cb, primary_label, gpairs)
    else:
        primary_trs = _translate_texts_free(orig_texts, primary_lang, src_lang, progress_cb, primary_label, gpairs)

    for seg, tr in zip(segments, primary_trs):
        seg.vi_text = tr
        seg.extra_translations[primary_lang] = tr

    extra_langs = [
        lg for lg in dict.fromkeys(options.extra_sub_langs)
        if lg in TARGET_LANG_MAP and lg != primary_lang
    ]
    for extra_lg in extra_langs:
        extra_label = TARGET_LANG_MAP[extra_lg]["name"]
        if options.translation_engine in ("gemini", "openai"):
            extra_trs = _translate_texts_llm(orig_texts, extra_lg, options, src_lang, progress_cb, extra_label, gpairs)
        else:
            extra_trs = _translate_texts_free(orig_texts, extra_lg, src_lang, progress_cb, extra_label, gpairs)
        for seg, tr in zip(segments, extra_trs):
            seg.extra_translations[extra_lg] = tr

    return segments
