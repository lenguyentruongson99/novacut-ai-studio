from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Callable, Optional
import unicodedata

from .config import SUBTITLE_THEME_MAP, TARGET_LANG_MAP, ensure_ffmpeg
from .frame_designer import FrameLayoutPlan, build_frame_layout_and_assets
from .media_utils import ffmpeg_has_encoder, get_media_info, run_ffmpeg_with_progress
from .schemas import JobOptions, SegmentItem, SubtitleTrackInfo
from .yt_reup_studio import build_yt_anti_content_id_vfilter, generate_unique_cinema_bgm_wav

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Bold.ttf"
MAC_FALLBACK_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


def _fmt_srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    ms = int(round((seconds - int(seconds)) * 1000))
    total_s = int(seconds)
    if ms >= 1000:
        ms -= 1000
        total_s += 1
    h = total_s // 3600
    m = (total_s % 3600) // 60
    s = total_s % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_vtt_time(seconds: float) -> str:
    return _fmt_srt_time(seconds).replace(",", ".")


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    return _fmt_ass_cs(cs_total)


def _fmt_ass_cs(cs_total: int) -> str:
    cs_total = max(0, int(cs_total))
    total_s, cs = divmod(cs_total, 100)
    h = total_s // 3600
    m = (total_s % 3600) // 60
    s = total_s % 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def hex_to_ass_bgr(hex_color: str, fallback: str = "&H00C83DFF") -> str:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            return f"&H00{b:02X}{g:02X}{r:02X}"
        except Exception:
            return fallback
    return fallback


def _seg_times(seg: SegmentItem, use_dub_timing: bool) -> tuple[float, float]:
    if use_dub_timing and seg.dub_start is not None and seg.dub_end is not None:
        return seg.dub_start, max(seg.dub_start + 0.32, seg.dub_end)
    return seg.start, max(seg.start + 0.35, seg.end)


def _compute_clean_timings(segments: list[SegmentItem], use_dub_timing: bool) -> list[tuple[float, float]]:
    """
    Guarantees zero overlapping subtitle intervals and comfortable reading time (>=0.65s when
    the gap before the next line permits) so subtitles never collide or jump vertically!
    """
    raw = [_seg_times(seg, use_dub_timing) for seg in segments]
    clean: list[tuple[float, float]] = []
    n = len(raw)
    for i, (s, e) in enumerate(raw):
        s = max(0.0, s)
        if clean and s < clean[-1][1] + 0.02:
            s = clean[-1][1] + 0.02
        min_read = 0.65
        e = max(s + 0.25, e)
        if e - s < min_read:
            e = s + min_read
        if i + 1 < n:
            nxt_s = raw[i + 1][0]
            if e > nxt_s - 0.03:
                e = max(s + 0.20, nxt_s - 0.03)
        clean.append((round(s, 3), round(e, 3)))
    return clean


MULTILINGUAL_BREAK_WORDS = {
    # Vietnamese
    "nhưng", "vì", "để", "mà", "khi", "và", "hoặc", "nên", "trong", "với", "của", "trên", "dưới", "tại", "bởi", "nếu", "thì",
    # English
    "and", "but", "or", "because", "when", "while", "where", "that", "which", "with", "from", "into", "across", "before", "after",
    # Spanish / Portuguese / French / Italian
    "pero", "porque", "cuando", "donde", "para", "como", "mas", "mais", "parce", "quand", "avec", "dans", "perché", "quando",
    # German / Dutch / Russian / Indonesian / Malay
    "aber", "weil", "wenn", "oder", "maar", "omdat", "но", "что", "когда", "потому", "dan", "tapi", "tetapi", "karena", "kerana", "untuk",
}

NOSPACE_SCRIPT_RE = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")
THAI_SCRIPT_RE = re.compile(r"[\u0e00-\u0e7f]")
CJK_OR_COMPLEX_RE = re.compile(r"[\u0600-\u06ff\u0900-\u097f\u0e80-\u0eff\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_THAI_LEADING_VOWELS = set("เแโใไ")
_THAI_FOLLOW_VOWELS = set("ะาำๆฯ")
_THAI_BOUND_ABOVE = {"\u0e31", "\u0e47"}  # ั and ็ MUST stay attached to their following coda consonant!
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff\ufffd\r]+")


def _clean_subtitle_display_text(text: str) -> str:
    """Normalizes Unicode to NFC, unescapes HTML entities, and strips invisible/broken characters."""
    t = html.unescape(text or "")
    t = _ZERO_WIDTH_RE.sub("", t)
    t = unicodedata.normalize("NFC", t)
    t = " ".join(t.replace("\n", " ").split()).strip()
    # Strip stray lone trailing comma produced by OCR/MT splits
    if t.endswith(",") and not t.endswith(",,"):
        t = t[:-1].rstrip()
    return t


def _select_ass_font_for_lang(lang_code: str, sample_text: str = "") -> str:
    """
    Chooses the exact native macOS font with 100% glyph & combining-mark coverage for the target language:
    - Thai (`th`) -> `Thonburi` (native Apple Thai font — zero broken/shifted tone marks!)
    - CJK / Khmer / Lao / Hindi / Arabic -> `Arial Unicode MS`
    - Vietnamese & Latin -> `Arial` (`Arial Bold.ttf`)
    """
    lg = (lang_code or "").lower()
    if lg == "th" or THAI_SCRIPT_RE.search(sample_text or ""):
        if (MAC_UNICODE_FONT_DIR / "Thonburi.ttc").exists():
            return "Thonburi"
        if MAC_FALLBACK_FONT_FILE.exists():
            return "Arial Unicode MS"
    if lg in ("zh", "ja", "ko", "km", "lo", "hi", "ar") or CJK_OR_COMPLEX_RE.search(sample_text or ""):
        if MAC_FALLBACK_FONT_FILE.exists():
            return "Arial Unicode MS"
    if MAC_UNICODE_FONT_FILE.exists():
        return "Arial"
    if MAC_FALLBACK_FONT_FILE.exists():
        return "Arial Unicode MS"
    return "Arial"


def _is_safe_nospace_break(t: str, pos: int) -> bool:
    """Returns False if breaking at `pos` would split a Unicode combining cluster or Thai syllable vowel."""
    if pos <= 1 or pos >= len(t):
        return False
    prev_ch = t[pos - 1]
    next_ch = t[pos]
    # NEVER start line 2 with a combining mark (Mn/Mc/Me — e.g. Thai ิ, ี, ึ, ื, ุ, ู, ่, ้, ๊, ๋, ์ or Vietnamese combining accents!)
    if unicodedata.category(next_ch) in ("Mn", "Mc", "Me"):
        return False
    # NEVER detach Thai following vowels (`ะ, า, ำ, ๆ`) from their base consonant
    if next_ch in _THAI_FOLLOW_VOWELS:
        return False
    # NEVER break right after a Thai leading vowel (`เ, แ, โ, ใ, ไ`) which belongs to the following consonant
    if prev_ch in _THAI_LEADING_VOWELS:
        return False
    # NEVER break right after `ั` or `็` (e.g. `หลับ` must NEVER split into `หลั\Nบ`!)
    if prev_ch in _THAI_BOUND_ABOVE:
        return False
    return True


def _balance_subtitle_lines(text: str, max_line_chars: int = 42) -> str:
    t = _clean_subtitle_display_text(text)
    if not t:
        return ""

    is_nospace = len(NOSPACE_SCRIPT_RE.findall(t)) >= max(3, len(t) // 3)
    if is_nospace:
        eff_max = max(18, int(round(max_line_chars * (0.85 if THAI_SCRIPT_RE.search(t) else 0.58))))
        if len(t) <= eff_max:
            return t
        mid = len(t) / 2.0
        best_pos = -1
        best_sc = 1e9
        cjk_punct = set("，、；：。！？…— ")
        for pos in range(4, len(t) - 3):
            if not _is_safe_nospace_break(t, pos):
                continue
            dist = abs(pos - mid)
            bonus = 0.0
            if t[pos - 1] in cjk_punct or t[pos] == " ":
                bonus = -9.0
            elif t[pos] in _THAI_LEADING_VOWELS:
                bonus = -5.5
            if dist + bonus < best_sc:
                best_sc = dist + bonus
                best_pos = pos
        if best_pos <= 0:
            return t
        return f"{t[:best_pos].strip()}\n{t[best_pos:].strip()}"

    if len(t) <= max_line_chars or " " not in t:
        return t

    words = t.split(" ")
    if len(words) <= 3:
        return t

    mid_char = len(t) / 2.0
    best_idx = len(words) // 2
    best_score = 1e9
    cur_len = 0
    for idx in range(1, len(words)):
        cur_len += len(words[idx - 1]) + (1 if idx > 1 else 0)
        dist = abs(cur_len - mid_char)
        prev_w = words[idx - 1]
        next_w_low = words[idx].lower().strip(",.;:!?\"'")
        bonus = 0.0
        if prev_w.endswith((",", ";", ":", "—", "-", "،", "।")):
            bonus = -8.5
        elif next_w_low in MULTILINGUAL_BREAK_WORDS:
            bonus = -4.0
        score = dist + bonus
        if score < best_score:
            best_score = score
            best_idx = idx

    line1 = " ".join(words[:best_idx]).strip()
    line2 = " ".join(words[best_idx:]).strip()
    return f"{line1}\n{line2}"


def _write_single_srt_and_vtt(
    segments: list[SegmentItem],
    texts: list[str],
    srt_path: Path,
    vtt_path: Path,
    use_dub_timing: bool,
    max_line_chars: int = 42,
) -> None:
    srt_blocks: list[str] = []
    vtt_blocks: list[str] = ["WEBVTT\n"]
    timings = _compute_clean_timings(segments, use_dub_timing)

    for idx, ((s, e), seg, txt) in enumerate(zip(timings, segments, texts), start=1):
        clean_txt = _balance_subtitle_lines((txt or seg.orig_text).strip(), max_line_chars=max_line_chars)
        srt_blocks.append(f"{idx}\n{_fmt_srt_time(s)} --> {_fmt_srt_time(e)}\n{clean_txt}\n")
        vtt_blocks.append(f"{idx}\n{_fmt_vtt_time(s)} --> {_fmt_vtt_time(e)}\n{clean_txt}\n")

    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt_blocks), encoding="utf-8")


def write_all_subtitle_tracks(
    job_id: str,
    segments: list[SegmentItem],
    job_dir: Path,
    options: JobOptions,
    use_dub_timing: bool = False,
    cache_bust: int = 0,
) -> list[SubtitleTrackInfo]:
    primary_lang = options.target_lang or "vi"
    primary_texts = [(s.vi_text or s.orig_text).strip() for s in segments]
    orig_texts = [s.orig_text.strip() for s in segments]

    prim_srt = job_dir / f"subtitles_{primary_lang}.srt"
    prim_vtt = job_dir / f"subtitles_{primary_lang}.vtt"
    _write_single_srt_and_vtt(segments, primary_texts, prim_srt, prim_vtt, use_dub_timing)

    legacy_main_srt = job_dir / "subtitles_vi.srt"
    if prim_srt != legacy_main_srt:
        legacy_main_srt.write_text(prim_srt.read_text(encoding="utf-8"), encoding="utf-8")

    bi_lines: list[str] = []
    timings = _compute_clean_timings(segments, use_dub_timing)
    for idx, ((s, e), seg) in enumerate(zip(timings, segments), start=1):
        main_txt = (seg.vi_text or seg.orig_text).strip()
        orig_txt = seg.orig_text.strip()
        bi_lines.append(f"{idx}\n{_fmt_srt_time(s)} --> {_fmt_srt_time(e)}\n{main_txt}\n{orig_txt}\n")
    (job_dir / "subtitles_bilingual.srt").write_text("\n".join(bi_lines), encoding="utf-8")

    orig_srt = job_dir / "subtitles_orig.srt"
    orig_vtt = job_dir / "subtitles_orig.vtt"
    _write_single_srt_and_vtt(segments, orig_texts, orig_srt, orig_vtt, use_dub_timing)

    q = f"?v={cache_bust}" if cache_bust else ""
    tracks: list[SubtitleTrackInfo] = [
        SubtitleTrackInfo(
            lang=primary_lang,
            label=TARGET_LANG_MAP.get(primary_lang, {"name": primary_lang})["name"],
            srt_url=f"/api/jobs/{job_id}/media/subtitles_{primary_lang}.srt{q}",
            vtt_url=f"/api/jobs/{job_id}/media/subtitles_{primary_lang}.vtt{q}",
        )
    ]

    for extra_lg in dict.fromkeys(options.extra_sub_langs):
        if extra_lg not in TARGET_LANG_MAP or extra_lg == primary_lang:
            continue
        extra_texts = [
            (s.extra_translations.get(extra_lg) or s.vi_text or s.orig_text).strip()
            for s in segments
        ]
        ex_srt = job_dir / f"subtitles_{extra_lg}.srt"
        ex_vtt = job_dir / f"subtitles_{extra_lg}.vtt"
        _write_single_srt_and_vtt(segments, extra_texts, ex_srt, ex_vtt, use_dub_timing)
        tracks.append(
            SubtitleTrackInfo(
                lang=extra_lg,
                label=TARGET_LANG_MAP[extra_lg]["name"],
                srt_url=f"/api/jobs/{job_id}/media/subtitles_{extra_lg}.srt{q}",
                vtt_url=f"/api/jobs/{job_id}/media/subtitles_{extra_lg}.vtt{q}",
            )
        )

    tracks.append(
        SubtitleTrackInfo(
            lang="orig",
            label="📝 Ngôn ngữ gốc (Original)",
            srt_url=f"/api/jobs/{job_id}/media/subtitles_orig.srt{q}",
            vtt_url=f"/api/jobs/{job_id}/media/subtitles_orig.vtt{q}",
        )
    )
    return tracks


def _escape_ass(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", r"\N")
    )


def _tokenize_line_for_karaoke(line_str: str) -> tuple[list[str], str]:
    """Splits a single line into spoken word tokens (supports both space-separated & CJK/Thai scripts!)."""
    s = line_str.strip()
    if not s:
        return [], " "
    if " " in s:
        return [w for w in s.split(" ") if w], " "
    # No-space script (Chinese/Japanese/Thai): group into 2-3 char rhythmic chunks
    step = 3 if bool(re.search(r"[\u0e00-\u0eff]", s)) else 2
    tokens = [s[i : i + step] for i in range(0, len(s), step)]
    return tokens, ""


def build_karaoke_word_pop_ass_events(
    start_sec: float,
    end_sec: float,
    raw_text: str,
    style_name: str,
    base_ass_bgr: str = "&H00FFFFFF",
    highlight_ass_bgr: str = "&H00C83DFF",
    is_portrait: bool = True,
    mode: str = "karaoke_word_pop",
    uppercase: bool = False,
    layer: int = 4,
) -> list[str]:
    r"""
    Builds viral Facebook Reels / TikTok / CapCut Running Captions ("Chữ chạy nhảy màu từng từ"):
    - Splits long sentences into punchy 4-6 word 1-2 line cards (e.g. `ĐÃ BẬT / NGAY CHẾ ĐỘ [GÀ]`).
    - In `karaoke_word_pop`: ONLY the currently spoken word turns Hot Pink / Gold / Cyan and pops 107%
      while neighboring words stay crisp White with thick Black outline!
    - In `karaoke_sweep`: Progressive `\kf` karaoke fill across words!
    """
    txt = " ".join((raw_text or "").replace("\n", " ").split()).strip()
    if not txt:
        return []
    if uppercase:
        txt = txt.upper()

    is_nospace = len(NOSPACE_SCRIPT_RE.findall(txt)) >= max(3, len(txt) // 3) and " " not in txt
    cards: list[str] = []
    if is_nospace:
        chunk_sz = 12 if is_portrait else 20
        for p in range(0, len(txt), chunk_sz):
            sub_c = txt[p : p + chunk_sz].strip()
            if sub_c:
                cards.append(sub_c)
    else:
        words_all = txt.split(" ")
        max_w_per_card = 6 if is_portrait else 9
        if len(words_all) <= max_w_per_card + 1:
            cards = [txt]
        else:
            for p in range(0, len(words_all), max_w_per_card):
                rem = len(words_all) - p
                if rem <= max_w_per_card + 1:
                    cards.append(" ".join(words_all[p:]))
                    break
                cards.append(" ".join(words_all[p : p + max_w_per_card]))

    total_cs = max(12, int(round(end_sec * 100)) - int(round(start_sec * 100)))
    base_cs = max(0, int(round(start_sec * 100)))
    card_weights = [max(2, len(c)) for c in cards]
    w_sum_cards = sum(card_weights)

    out_events: list[str] = []
    cur_card_cs = base_cs
    max_line_ch = 18 if is_portrait else 34

    for c_idx, card_txt in enumerate(cards):
        if c_idx == len(cards) - 1:
            next_card_cs = base_cs + total_cs
        else:
            alloc = max(8, int(round(total_cs * card_weights[c_idx] / max(1, w_sum_cards))))
            next_card_cs = min(base_cs + total_cs - (len(cards) - 1 - c_idx) * 4, cur_card_cs + alloc)
        if next_card_cs <= cur_card_cs:
            next_card_cs = cur_card_cs + 4

        wrapped = _balance_subtitle_lines(card_txt, max_line_chars=max_line_ch)
        lines = [ln for ln in wrapped.split("\n") if ln.strip()]
        line_tokens: list[tuple[list[str], str]] = [_tokenize_line_for_karaoke(ln) for ln in lines]
        flat_tokens: list[tuple[int, int, str]] = []
        for l_i, (toks, _) in enumerate(line_tokens):
            for t_i, tok in enumerate(toks):
                flat_tokens.append((l_i, t_i, tok))

        if not flat_tokens:
            cur_card_cs = next_card_cs
            continue

        card_dur_cs = max(len(flat_tokens), next_card_cs - cur_card_cs)

        if mode == "karaoke_sweep":
            tok_weights = [max(1, len(tk)) for _, _, tk in flat_tokens]
            tw_sum = sum(tok_weights)
            k_parts_by_line: list[list[str]] = [[] for _ in line_tokens]
            rem_cs = card_dur_cs
            for idx_f, (l_i, _, tok) in enumerate(flat_tokens):
                if idx_f == len(flat_tokens) - 1:
                    k_cs = max(1, rem_cs)
                else:
                    k_cs = max(1, int(round(card_dur_cs * tok_weights[idx_f] / max(1, tw_sum))))
                    rem_cs -= k_cs
                k_parts_by_line[l_i].append(f"{{\\kf{k_cs}}}{_escape_ass(tok)}")
            joined_lines = [
                line_tokens[l_i][1].join(k_parts_by_line[l_i]) for l_i in range(len(line_tokens))
            ]
            sweep_prefix = f"{{\\1c{highlight_ass_bgr}&\\2c{base_ass_bgr}&}}"
            out_events.append(
                f"Dialogue: {layer},{_fmt_ass_cs(cur_card_cs)},{_fmt_ass_cs(next_card_cs)},{style_name},,0,0,0,,{sweep_prefix}{'\\N'.join(joined_lines)}"
            )
            cur_card_cs = next_card_cs
            continue

        # Default viral mode: `karaoke_word_pop` (Exact FB Reels `Sơ hở là hài` single-active-word color pop!)
        tok_weights = [max(2, len(tk)) for _, _, tk in flat_tokens]
        tw_sum = sum(tok_weights)
        w_cursor_cs = cur_card_cs

        for active_idx in range(len(flat_tokens)):
            if active_idx == len(flat_tokens) - 1:
                w_end_cs = next_card_cs
            else:
                w_alloc = max(2, int(round(card_dur_cs * tok_weights[active_idx] / max(1, tw_sum))))
                w_end_cs = min(next_card_cs - (len(flat_tokens) - 1 - active_idx), w_cursor_cs + w_alloc)
            if w_end_cs <= w_cursor_cs:
                w_end_cs = w_cursor_cs + 1

            rendered_lines: list[str] = []
            flat_pos = 0
            for l_i, (toks, sep) in enumerate(line_tokens):
                rendered_toks: list[str] = []
                for tok in toks:
                    esc_tok = _escape_ass(tok)
                    if flat_pos == active_idx:
                        rendered_toks.append(
                            f"{{\\c{highlight_ass_bgr}&\\fscx107\\fscy107}}{esc_tok}{{\\fscx100\\fscy100\\c{base_ass_bgr}&}}"
                        )
                    else:
                        rendered_toks.append(esc_tok)
                    flat_pos += 1
                rendered_lines.append(sep.join(rendered_toks))

            full_card_ass = f"{{\\c{base_ass_bgr}&}}" + "\\N".join(rendered_lines)
            out_events.append(
                f"Dialogue: {layer},{_fmt_ass_cs(w_cursor_cs)},{_fmt_ass_cs(w_end_cs)},{style_name},,0,0,0,,{full_card_ass}"
            )
            w_cursor_cs = w_end_cs

        cur_card_cs = next_card_cs

    return out_events


def build_scrolling_marquee_ass_events(
    ticker_text: str,
    play_x: int,
    y_pos: int,
    total_duration: float,
    style_name: str = "MarqueeSub",
) -> list[str]:
    clean = " ".join((ticker_text or "").replace("\n", " ").split()).strip()
    if not clean:
        return []
    repeated = f"🔥 {clean}   •   {clean} 🔥"
    esc = _escape_ass(repeated)
    est_px_w = max(420, int(len(repeated) * 19))
    cycle_sec = max(11.0, min(22.0, (play_x + est_px_w) / 135.0))
    end_limit = max(15.0, min(7200.0, total_duration + 2.0))
    events: list[str] = []
    t = 0.0
    while t < end_limit:
        t1 = min(end_limit + 4.0, t + cycle_sec)
        x_start = play_x + 40
        x_end = -est_px_w
        events.append(
            f"Dialogue: 5,{_fmt_ass_time(t)},{_fmt_ass_time(t1)},{style_name},,0,0,0,,"
            f"{{\\an4\\move({x_start},{y_pos},{x_end},{y_pos})}}{esc}"
        )
        t += cycle_sec * 0.88
    return events


def effective_output_resolution(options: JobOptions, orig_w: int, orig_h: int) -> tuple[int, int]:
    rw, rh = (orig_h, orig_w) if options.rotate_deg in (90, 270) else (orig_w, orig_h)
    if options.viral_frame_preset in ("yt_review_2color", "yt_cinema_gold", "yt_breaking_red", "yt_neon_cyber", "dethitiengduc_yt"):
        return 1920, 1080
    if options.viral_frame_preset == "fb_feed_4_5":
        return 1080, 1350
    if options.viral_frame_preset in (
        "dethitiengduc_tiktok",
        "dethitiengduc_cream",
        "dethitiengduc_festive",
        "fb_reels_meme",
        "fb_white_clean",
        "fb_navy_gold",
        "tiktok_news_60s",
        "tiktok_hanoinews",
        "tiktok_trending_glow",
        "tiktok_luxury_dark",
    ):
        return 1080, 1920

    aspect_map = {
        "9:16_blur": (1080, 1920),
        "9:16_crop": (1080, 1920),
        "9:16_stretch": (1080, 1920),
        "16:9_blur": (1920, 1080),
        "16:9_yt_inset": (1920, 1080),
        "1:1_blur": (1080, 1080),
        "4:5_blur": (1080, 1350),
        "2:3_blur": (1080, 1620),
        "4:3_blur": (1440, 1080),
        "21:9_blur": (1920, 822),
    }
    return aspect_map.get(options.target_aspect, (rw, rh))


def write_styled_ass(
    segments: list[SegmentItem],
    job_dir: Path,
    options: JobOptions,
    video_width: int,
    video_height: int,
    use_dub_timing: bool = False,
    total_duration: float = 3600.0,
    ass_filename: str = "subtitles.ass",
    sub_lang: Optional[str] = None,
) -> Path:
    out_w, out_h = effective_output_resolution(options, video_width, video_height)
    is_portrait = out_h > out_w
    short_side = min(max(1, out_w), max(1, out_h))
    scale = 720.0 / short_side
    play_x = int(round(out_w * scale))
    play_y = int(round(out_h * scale))

    theme = SUBTITLE_THEME_MAP.get(options.sub_theme) or SUBTITLE_THEME_MAP["classic_white"]
    anim_mode = options.sub_animation_mode
    if anim_mode == "auto_theme":
        if theme.get("karaoke_pop") or options.viral_frame_preset == "fb_reels_meme":
            anim_mode = "karaoke_word_pop"
        else:
            anim_mode = "static_clean"

    is_karaoke = anim_mode in ("karaoke_word_pop", "karaoke_sweep")
    use_upper = bool(
        options.sub_uppercase
        or options.viral_frame_preset == "fb_reels_meme"
        or options.sub_theme == "fb_karaoke_pink"
    )

    vi_font_px = int(round(options.sub_font_size * (1.88 if (is_portrait and is_karaoke) else (1.78 if is_portrait else 1.95))))
    orig_font_px = max(20, int(round(vi_font_px * 0.68)))

    if options.viral_frame_preset in ("fb_reels_meme", "fb_white_clean", "fb_navy_gold", "tiktok_luxury_dark", "dethitiengduc_cream", "dethitiengduc_festive"):
        # Sit cleanly inside lower center of video right above the 20% bottom bar!
        margin_v = int(play_y * (0.235 if options.sub_position == "bottom" else 0.30))
    elif options.viral_frame_preset == "fb_feed_4_5":
        margin_v = int(play_y * (0.18 if options.sub_position == "bottom" else 0.24))
    elif options.viral_frame_preset in ("yt_review_2color", "yt_cinema_gold", "yt_breaking_red", "yt_neon_cyber", "dethitiengduc_yt"):
        # Sit cleanly inside the 16:9 video above the 10% bottom title bar!
        margin_v = int(play_y * (0.125 if options.sub_position == "bottom" else 0.19))
    elif options.viral_frame_preset in ("tiktok_news_60s", "tiktok_hanoinews", "tiktok_trending_glow", "dethitiengduc_tiktok"):
        margin_v = int(play_y * (0.315 if options.frame_bottom_text.strip() else 0.165))
    elif options.target_aspect == "9:16_blur" and video_width > video_height:
        margin_v = int(play_y * 0.21)
    elif is_portrait:
        margin_v = int(play_y * 0.12) if options.sub_position == "bottom" else int(play_y * 0.18)
    else:
        margin_v = 44 if options.sub_position == "bottom" else int(play_y * 0.16)

    margin_lr = int(play_x * 0.06)
    max_line_chars = 26 if is_portrait else 44
    eff_lg_font = sub_lang or options.target_lang or "vi"
    sample_sub_txt = " ".join(
        ((s.extra_translations.get(eff_lg_font) or s.vi_text or s.orig_text) for s in segments[:12])
    )
    font_name = _select_ass_font_for_lang(eff_lg_font, sample_sub_txt)

    outline_w = 4.2 if is_karaoke else 3.2
    shadow_w = 1.8 if is_karaoke else 1.5
    hi_bgr = str(theme.get("highlight") or hex_to_ass_bgr(options.sub_highlight_color, "&H00C83DFF"))
    if options.sub_highlight_color and not theme.get("karaoke_pop"):
        hi_bgr = hex_to_ass_bgr(options.sub_highlight_color, hi_bgr)
    base_bgr = "&H00FFFFFF" if is_karaoke else str(theme["primary"])

    ticker_y = int(play_y * (0.93 if options.viral_frame_preset != "yt_review_2color" else 0.87))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: {play_y}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: MainSub,{font_name},{vi_font_px},{base_bgr},{base_bgr},{theme["outline"]},{theme["back"]},-1,0,0,0,100,100,0,0,{theme["border_style"]},{outline_w:.1f},{shadow_w:.1f},2,{margin_lr},{margin_lr},{margin_v},1
Style: Watermark,{font_name},26,&H50FFFFFF,&H50FFFFFF,&H70000000,&H00000000,-1,0,0,0,100,100,0,0,1,1.6,0.8,9,28,28,26,1
Style: MarqueeSub,{font_name},27,&H0026EAFF,&H00FFFFFF,&H00101010,&HB40A0E17,-1,0,0,0,100,100,0,0,3,6.0,0.0,4,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    wm = (options.watermark_text or "").strip()
    if wm:
        end_wm = max(total_duration + 10.0, 3600.0)
        events.append(f"Dialogue: 2,0:00:00.00,{_fmt_ass_time(end_wm)},Watermark,,0,0,0,,{_escape_ass(wm)}")

    if (options.scrolling_ticker_text or "").strip():
        events.extend(
            build_scrolling_marquee_ass_events(
                options.scrolling_ticker_text,
                play_x=play_x,
                y_pos=ticker_y,
                total_duration=total_duration,
                style_name="MarqueeSub",
            )
        )

    if options.output_mode in ("sub_only", "dub_and_sub") or (options.output_mode == "frame_only" and bool(segments)):
        timings = _compute_clean_timings(segments, use_dub_timing)
        eff_lg = sub_lang or options.target_lang or "vi"
        for (s, e), seg in zip(timings, segments):
            raw_main = _clean_subtitle_display_text(seg.extra_translations.get(eff_lg) or seg.vi_text or seg.orig_text)
            if not raw_main:
                continue

            if is_karaoke and not options.bilingual_sub:
                events.extend(
                    build_karaoke_word_pop_ass_events(
                        start_sec=s,
                        end_sec=e,
                        raw_text=raw_main,
                        style_name="MainSub",
                        base_ass_bgr=base_bgr,
                        highlight_ass_bgr=hi_bgr,
                        is_portrait=is_portrait,
                        mode=anim_mode,
                        uppercase=use_upper,
                        layer=3,
                    )
                )
                continue

            disp_raw = raw_main.upper() if use_upper else raw_main
            wrapped_main = _balance_subtitle_lines(disp_raw, max_line_chars=max_line_chars)
            main_txt = _escape_ass(wrapped_main)

            if options.bilingual_sub and seg.orig_text.strip():
                orig_wrapped = _balance_subtitle_lines(seg.orig_text.strip(), max_line_chars=max_line_chars + 8)
                orig_txt = _escape_ass(orig_wrapped)
                line_text = f"{main_txt}\\N{{\\fs{orig_font_px}\\b0\\c&H00D8E2EC&}}{orig_txt}"
            else:
                line_text = main_txt

            events.append(
                f"Dialogue: 0,{_fmt_ass_time(s)},{_fmt_ass_time(e)},MainSub,,0,0,0,,{line_text}"
            )

    ass_path = job_dir / ass_filename
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def _needs_video_filter(options: JobOptions) -> bool:
    has_logo = bool(options.logo_path and Path(options.logo_path).exists())
    return any(
        [
            options.output_mode in ("sub_only", "dub_and_sub", "frame_only"),
            options.blur_original_sub,
            options.target_aspect != "original",
            options.viral_frame_preset != "none",
            bool((options.frame_top_text or "").strip()),
            bool((options.frame_bottom_text or "").strip()),
            bool((options.scrolling_ticker_text or "").strip()),
            options.anti_copyright_shield,
            options.yt_reup_mode != "off",
            options.blur_corner_logo != "none",
            bool((options.watermark_text or "").strip()),
            options.mirror_flip,
            options.vertical_flip,
            options.rotate_deg != 0,
            has_logo,
            options.color_boost,
        ]
    )


def _build_video_filter_complex(
    options: JobOptions,
    ass_file: Optional[Path],
    logo_input_idx: Optional[int] = None,
    ref_w: int = 1280,
    frame_plan: Optional[FrameLayoutPlan] = None,
    backdrop_input_idx: Optional[int] = None,
    overlay_input_idx: Optional[int] = None,
) -> str:
    chain: list[str] = []
    cur = "[0:v]"

    # 1. Rotate & Flip STRICTLY on raw video [0:v] FIRST — subtitles, frames & logos NEVER flip or rotate upside-down!
    if options.rotate_deg == 90:
        chain.append(f"{cur}transpose=1[vrot]")
        cur = "[vrot]"
    elif options.rotate_deg == 180:
        chain.append(f"{cur}transpose=1,transpose=1[vrot]")
        cur = "[vrot]"
    elif options.rotate_deg == 270:
        chain.append(f"{cur}transpose=2[vrot]")
        cur = "[vrot]"

    if options.mirror_flip:
        chain.append(f"{cur}hflip[vflip]")
        cur = "[vflip]"

    if options.vertical_flip:
        chain.append(f"{cur}vflip[vvflip]")
        cur = "[vvflip]"

    # 1B. Optional Studio / Network Corner Logo Blur (e.g. Netflix / iQIYI / Tencent / CCTV corner bugs)
    if options.blur_corner_logo in ("top_right", "both_top"):
        chain.append(
            f"{cur}split[vcr_m][vcr_s];"
            f"[vcr_s]crop=trunc(iw*0.21/2)*2:trunc(ih*0.12/2)*2:trunc(iw*0.77):trunc(ih*0.02),boxblur=16:3[vcr_b];"
            f"[vcr_m][vcr_b]overlay=trunc(W*0.77):trunc(H*0.02)[vc_tr]"
        )
        cur = "[vc_tr]"
    if options.blur_corner_logo in ("top_left", "both_top"):
        chain.append(
            f"{cur}split[vcl_m][vcl_s];"
            f"[vcl_s]crop=trunc(iw*0.21/2)*2:trunc(ih*0.12/2)*2:trunc(iw*0.02):trunc(ih*0.02),boxblur=16:3[vcl_b];"
            f"[vcl_m][vcl_b]overlay=trunc(W*0.02):trunc(H*0.02)[vc_tl]"
        )
        cur = "[vc_tl]"

    # 2. Multi-Layer Visual Anti-Copyright Shield / 3.8s Rhythmic Camera Pan Content-ID Breaker
    if options.yt_reup_mode in ("shield_keep_sync", "full_fair_use_review"):
        chain.append(build_yt_anti_content_id_vfilter(cur, "[vshield]"))
        cur = "[vshield]"
    elif options.anti_copyright_shield:
        chain.append(
            f"{cur}crop=trunc(iw*0.96/2)*2:trunc(ih*0.96/2)*2:trunc(iw*0.02):trunc(ih*0.02),"
            f"eq=brightness=0.008:contrast=1.038:saturation=1.065,"
            f"hue=h=2.2,unsharp=3:3:0.32:3:3:0.0[vshield]"
        )
        cur = "[vshield]"
    elif options.color_boost:
        chain.append(f"{cur}eq=saturation=1.14:contrast=1.05:brightness=0.01[vcol]")
        cur = "[vcol]"

    # 3. Optional frosted blur over original hardcoded bottom subtitle region
    if options.blur_original_sub:
        h_frac = max(0.08, min(0.30, options.blur_sub_height_pct / 100.0))
        y_frac = max(0.65, 0.97 - h_frac)
        chain.append(
            f"{cur}split[vmain][vsubsrc];"
            f"[vsubsrc]crop=iw:ih*{h_frac:.3f}:0:ih*{y_frac:.3f},boxblur=16:3[vsubblur];"
            f"[vmain][vsubblur]overlay=0:H*{y_frac:.3f}[vdehard]"
        )
        cur = "[vdehard]"

    # 4A. Viral Social Frame Templates (12 YouTube / FB / TikTok Styles)
    scale_flags = "fast_bilinear" if (options.fast_frame_only_no_sub or options.output_mode == "frame_only") else "lanczos"
    if frame_plan is not None and frame_plan.needs_framing:
        if frame_plan.fit_mode == "crop_fill":
            fg_scale = (
                f"scale={frame_plan.vid_w}:{frame_plan.vid_h}:force_original_aspect_ratio=increase:flags={scale_flags},"
                f"crop={frame_plan.vid_w}:{frame_plan.vid_h},setsar=1"
            )
        else:
            fg_scale = (
                f"scale={frame_plan.vid_w}:{frame_plan.vid_h}:force_original_aspect_ratio=decrease:flags={scale_flags},"
                f"pad={frame_plan.vid_w}:{frame_plan.vid_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
            )

        if frame_plan.is_motion_bg:
            bg_w = max(64, (frame_plan.out_w // 12) // 2 * 2)
            bg_h = max(64, (frame_plan.out_h // 12) // 2 * 2)
            bg_eq = (
                "eq=brightness=-0.22:saturation=1.18"
                if options.viral_frame_preset == "tiktok_trending_glow"
                else "eq=brightness=-0.12:saturation=1.18"
            )
            chain.append(
                f"{cur}split=2[vfbg0][vffg0];"
                f"[vfbg0]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},"
                f"boxblur=6:2,scale={frame_plan.out_w}:{frame_plan.out_h}:flags=bilinear,{bg_eq}[vfbg];"
                f"[vffg0]{fg_scale}[vffg];"
                f"[vfbg][vffg]overlay={frame_plan.vid_x}:{frame_plan.vid_y}:shortest=1:format=auto[vfcomp]"
            )
            cur = "[vfcomp]"
        elif backdrop_input_idx is not None:
            chain.append(
                f"[{backdrop_input_idx}:v]loop=-1:size=1:start=0[vfbg];"
                f"{cur}{fg_scale}[vffg];"
                f"[vfbg][vffg]overlay={frame_plan.vid_x}:{frame_plan.vid_y}:shortest=1:format=auto[vfcomp]"
            )
            cur = "[vfcomp]"

        if overlay_input_idx is not None:
            chain.append(f"{cur}[{overlay_input_idx}:v]overlay=0:0:eof_action=repeat:format=auto[vfdeco]")
            cur = "[vfdeco]"
    else:
        # 4B. Standard Multi-Aspect Ratio Conversion
        aspect_dims = {
            "9:16_blur": (1080, 1920),
            "16:9_blur": (1920, 1080),
            "1:1_blur": (1080, 1080),
            "4:5_blur": (1080, 1350),
            "2:3_blur": (1080, 1620),
            "4:3_blur": (1440, 1080),
            "21:9_blur": (1920, 822),
        }
        if options.target_aspect == "9:16_crop":
            chain.append(f"{cur}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[vreframe]")
            cur = "[vreframe]"
        elif options.target_aspect == "9:16_stretch":
            chain.append(f"{cur}scale=1080:1920,setsar=1[vreframe]")
            cur = "[vreframe]"
        elif options.target_aspect == "16:9_yt_inset":
            tw, th, vw, vh = 1920, 1080, 1536, 864
            chain.append(
                f"{cur}split[vbg0][vfg0];"
                f"[vbg0]scale=160:90:force_original_aspect_ratio=increase,crop=160:90,boxblur=6:2,"
                f"scale={tw}:{th}:flags=bilinear,eq=brightness=-0.16:saturation=1.22,"
                f"drawbox=x={(tw - vw)//2 + 8}:y={(th - vh)//2 + 10}:w={vw}:h={vh}:color=0x000000@0.55:t=fill[vbg];"
                f"[vfg0]scale={vw}:{vh}:force_original_aspect_ratio=decrease,"
                f"pad={vw}:{vh}:(ow-iw)/2:(oh-ih)/2:black,"
                f"drawbox=x=0:y=0:w=iw:h=ih:color=0xfacc5c@0.92:t=3[vfg];"
                f"[vbg][vfg]overlay=(W-w)/2:(H-h)/2[vreframe]"
            )
            cur = "[vreframe]"
        elif options.target_aspect in aspect_dims:
            tw, th = aspect_dims[options.target_aspect]
            bg_w, bg_h = max(64, (tw // 12) // 2 * 2), max(64, (th // 12) // 2 * 2)
            chain.append(
                f"{cur}split[vbg0][vfg0];"
                f"[vbg0]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},boxblur=4:2,"
                f"scale={tw}:{th}:flags=bilinear,eq=brightness=-0.10[vbg];"
                f"[vfg0]scale={tw}:{th}:force_original_aspect_ratio=decrease[vfg];"
                f"[vbg][vfg]overlay=(W-w)/2:(H-h)/2[vreframe]"
            )
            cur = "[vreframe]"

    # 5. Optional Image Logo Watermark Overlay (supports free drag-and-drop custom_xy or 5 preset corners!)
    if logo_input_idx is not None:
        lw = max(32, int(round(ref_w * options.logo_scale_pct / 100.0)))
        if options.logo_position == "custom_xy":
            lx = max(0.0, min(0.98, float(options.logo_x)))
            ly = max(0.0, min(0.98, float(options.logo_y)))
            ov_xy = f"min(W-w\\,max(0\\,W*{lx:.4f})):min(H-h\\,max(0\\,H*{ly:.4f}))"
        else:
            pos_map = {
                "top_right": "W-w-28:28",
                "top_left": "28:28",
                "bottom_right": "W-w-28:H-h-36",
                "bottom_left": "28:H-h-36",
                "center": "(W-w)/2:(H-h)/2",
            }
            ov_xy = pos_map.get(options.logo_position, "W-w-28:28")
        chain.append(
            f"[{logo_input_idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={options.logo_opacity:.2f}[vlogo];"
            f"{cur}[vlogo]overlay={ov_xy}:format=auto,format=yuv420p[vwmarked]"
        )
        cur = "[vwmarked]"

    # 6. Subtitles, Karaoke Running Captions, Marquee & Watermark via ASS (ALWAYS LAST -> NEVER FLIPPED/ROTATED!)
    has_ass_content = ass_file is not None and (
        options.output_mode in ("sub_only", "dub_and_sub")
        or (options.output_mode == "frame_only" and ass_file is not None)
        or bool((options.watermark_text or "").strip())
        or bool((options.scrolling_ticker_text or "").strip())
    )
    if has_ass_content and ass_file is not None:
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_DIR.exists()
            else f"ass={ass_file.name}"
        )
        chain.append(f"{cur}{ass_expr},scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p[vout]")
        cur = "[vout]"
    else:
        chain.append(f"{cur}scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p[vout]")

    return ";".join(chain)


def render_final_video(
    source_video: Path,
    job_dir: Path,
    options: JobOptions,
    dubbed_wav: Optional[Path],
    ass_file: Optional[Path],
    total_duration: float = 0.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    output_filename: str = "output.mp4",
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    job_dir = job_dir.resolve()
    source_video = source_video.resolve()
    if dubbed_wav is not None:
        dubbed_wav = dubbed_wav.resolve()
    output_mp4 = job_dir / output_filename

    use_dub_audio = options.output_mode in ("dub_only", "dub_and_sub") and dubbed_wav is not None
    mute_all_audio = False
    # In sub_only or frame_only mode with YouTube Reup / Fair-Use mode active, replace copyrighted movie OST with Unique AI Cinema BGM!
    if not use_dub_audio and options.yt_reup_mode in ("shield_keep_sync", "full_fair_use_review"):
        if options.yt_bgm_mood != "mute_bgm":
            sub_bgm_wav = job_dir / f"unique_subonly_bgm_{options.yt_bgm_mood}.wav"
            eff_d = max(3.0, total_duration or float(get_media_info(source_video).get("duration") or 10.0))
            if not sub_bgm_wav.exists():
                generate_unique_cinema_bgm_wav(sub_bgm_wav, eff_d + 1.0, mood=options.yt_bgm_mood, seed_hint=job_dir.name)
            dubbed_wav = sub_bgm_wav.resolve()
            use_dub_audio = True
        else:
            mute_all_audio = True
    needs_vf = _needs_video_filter(options)

    if use_dub_audio and not needs_vf:
        cmd = [
            ffmpeg,
            "-y",
            "-threads",
            "0",
            "-i",
            str(source_video),
            "-i",
            str(dubbed_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map_metadata",
            "-1",
            "-c:v",
            "copy",
            "-tag:v",
            "avc1",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
        try:
            run_ffmpeg_with_progress(
                cmd, total_duration, progress_cb, cwd=str(job_dir), stage_prefix="Đang ghép siêu tốc MP4"
            )
            if output_mp4.exists() and output_mp4.stat().st_size > 1024:
                return output_mp4
        except Exception:
            output_mp4.unlink(missing_ok=True)

    encoders_to_try = ["libx264"]
    if ffmpeg_has_encoder("h264_videotoolbox"):
        encoders_to_try = ["h264_videotoolbox", "libx264"]

    info_src = get_media_info(source_video)
    raw_w = int(info_src.get("width") or 1280)
    raw_h = int(info_src.get("height") or 720)
    post_rot_w, post_rot_h = (raw_h, raw_w) if options.rotate_deg in (90, 270) else (raw_w, raw_h)

    frame_plan: Optional[FrameLayoutPlan] = None
    if (
        options.viral_frame_preset != "none"
        or bool((options.frame_top_text or "").strip())
        or bool((options.frame_bottom_text or "").strip())
    ):
        eff_aspect = "original"
        if options.target_aspect.startswith("9:16"):
            eff_aspect = "9:16"
        elif options.target_aspect.startswith("16:9"):
            eff_aspect = "16:9"
        elif options.target_aspect == "1:1_blur":
            eff_aspect = "1:1"
        frame_plan = build_frame_layout_and_assets(
            work_dir=job_dir,
            src_w=post_rot_w,
            src_h=post_rot_h,
            aspect_mode=eff_aspect,
            aspect_fit_mode="contain_frame",
            output_res="1080p",
            frame_style="ambient_blur",
            frame_top_text=options.frame_top_text,
            frame_bottom_text=options.frame_bottom_text,
            viral_frame_preset=options.viral_frame_preset,
            frame_badge_text=options.frame_badge_text,
            frame_bar_color=options.frame_bar_color,
            frame_accent_color=options.frame_accent_color,
            frame_text_color=options.frame_text_color,
            frame_border_color=options.frame_border_color,
            frame_font_family=options.frame_font_family,
            frame_bg_style=options.frame_bg_style,
            frame_bar_size_pct=options.frame_bar_size_pct,
            frame_font_scale_pct=options.frame_font_scale_pct,
            frame_stroke_px=options.frame_stroke_px,
            frame_border_px=options.frame_border_px,
        )

    out_w, _ = effective_output_resolution(options, raw_w, raw_h)
    ref_w = frame_plan.out_w if (frame_plan and frame_plan.needs_framing) else out_w

    next_idx = 1
    if use_dub_audio and dubbed_wav is not None:
        next_idx += 1

    has_logo_img = bool(options.logo_path and Path(options.logo_path).exists())
    logo_idx: Optional[int] = None
    if has_logo_img:
        logo_idx = next_idx
        next_idx += 1

    backdrop_idx: Optional[int] = None
    overlay_idx: Optional[int] = None
    if frame_plan is not None and frame_plan.needs_framing:
        if not frame_plan.is_motion_bg and frame_plan.backdrop_png is not None:
            backdrop_idx = next_idx
            next_idx += 1
        if frame_plan.overlay_png is not None:
            overlay_idx = next_idx
            next_idx += 1

    fc = _build_video_filter_complex(
        options,
        ass_file,
        logo_input_idx=logo_idx,
        ref_w=ref_w,
        frame_plan=frame_plan,
        backdrop_input_idx=backdrop_idx,
        overlay_input_idx=overlay_idx,
    )

    # Audio Content-ID Shield when keeping original audio (sub_only + anti_copyright_shield)
    orig_audio_af: list[str] = []
    if not use_dub_audio and options.anti_copyright_shield and bool(info_src.get("has_audio")):
        orig_audio_af = ["-af", "asetrate=44100*1.021,aresample=44100,atempo=0.97943,extrastereo=m=1.14,loudnorm=I=-15:TP=-1.5:LRA=11"]

    last_err = ""
    for enc in encoders_to_try:
        cmd = [ffmpeg, "-y", "-threads", "0"]
        if enc == "h264_videotoolbox":
            cmd += ["-hwaccel", "videotoolbox"]
        cmd += ["-i", str(source_video)]
        if use_dub_audio and dubbed_wav is not None:
            cmd += ["-i", str(dubbed_wav)]
        if has_logo_img:
            cmd += ["-i", str(Path(options.logo_path).resolve())]
        if backdrop_idx is not None and frame_plan is not None and frame_plan.backdrop_png is not None:
            cmd += ["-i", str(frame_plan.backdrop_png)]
        if overlay_idx is not None and frame_plan is not None and frame_plan.overlay_png is not None:
            cmd += ["-i", str(frame_plan.overlay_png)]

        can_copy_audio = False
        if use_dub_audio and dubbed_wav is not None:
            cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "1:a:0"]
            can_copy_audio = dubbed_wav.suffix.lower() in (".m4a", ".aac", ".mp4")
        elif mute_all_audio:
            cmd += ["-filter_complex", fc, "-map", "[vout]", "-an"]
        else:
            cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "0:a?", *orig_audio_af]
            can_copy_audio = not bool(orig_audio_af)

        cmd += ["-map_metadata", "-1", "-map_chapters", "-1", "-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox":
            q_val = "68" if (options.fast_frame_only_no_sub or options.output_mode == "frame_only") else "72"
            cmd += ["-realtime", "false", "-allow_sw", "1", "-q:v", q_val]
        else:
            cmd += ["-preset", "veryfast", "-crf", "20"]

        if not mute_all_audio:
            if can_copy_audio:
                cmd += ["-c:a", "copy"]
            else:
                cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd += ["-movflags", "+faststart", str(output_mp4)]

        try:
            run_ffmpeg_with_progress(
                cmd, total_duration, progress_cb, cwd=str(job_dir), stage_prefix="Đang xuất video GPU"
            )
            if output_mp4.exists() and output_mp4.stat().st_size > 1024:
                return output_mp4
        except Exception as exc:
            last_err = str(exc)
            output_mp4.unlink(missing_ok=True)

    raise RuntimeError(f"Không thể xuất tệp video đầu ra:\n{last_err}")
