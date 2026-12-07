from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

from .config import SUBTITLE_THEME_MAP, TARGET_LANG_MAP, ensure_ffmpeg
from .media_utils import ffmpeg_has_encoder, get_media_info, run_ffmpeg_with_progress
from .schemas import JobOptions, SegmentItem, SubtitleTrackInfo

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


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
    seconds = max(0.0, seconds)
    cs = int(round((seconds - int(seconds)) * 100))
    total_s = int(seconds)
    if cs >= 100:
        cs -= 100
        total_s += 1
    h = total_s // 3600
    m = (total_s % 3600) // 60
    s = total_s % 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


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


def _balance_subtitle_lines(text: str, max_line_chars: int = 42) -> str:
    """
    Cinema / Netflix balanced 2-line wrapper across ALL 26 languages & writing systems:
    - Space-separated scripts (Latin, Cyrillic, Arabic, Devanagari, Hangul): splits near visual midpoint
      at punctuation or natural conjunctions.
    - No-space scripts (Chinese, Japanese, Thai, Khmer, Lao, Myanmar): scales visual character width
      and splits cleanly at `，、；：。！？` or near character midpoint.
    """
    t = " ".join((text or "").replace("\n", " ").split()).strip()
    if not t:
        return ""

    is_nospace = len(NOSPACE_SCRIPT_RE.findall(t)) >= max(3, len(t) // 3)
    if is_nospace and " " not in t:
        eff_max = max(14, int(round(max_line_chars * 0.58)))
        if len(t) <= eff_max:
            return t
        mid = len(t) / 2.0
        best_pos = len(t) // 2
        best_sc = 1e9
        cjk_punct = set("，、；：。！？…—")
        for pos in range(4, len(t) - 3):
            dist = abs(pos - mid)
            bonus = -5.5 if t[pos - 1] in cjk_punct else 0.0
            if dist + bonus < best_sc:
                best_sc = dist + bonus
                best_pos = pos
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


def effective_output_resolution(options: JobOptions, orig_w: int, orig_h: int) -> tuple[int, int]:
    rw, rh = (orig_h, orig_w) if options.rotate_deg in (90, 270) else (orig_w, orig_h)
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

    vi_font_px = int(round(options.sub_font_size * (1.78 if is_portrait else 1.95)))
    orig_font_px = max(20, int(round(vi_font_px * 0.68)))

    if options.target_aspect == "9:16_blur" and video_width > video_height:
        margin_v = int(play_y * 0.21)
    elif is_portrait:
        margin_v = int(play_y * 0.12) if options.sub_position == "bottom" else int(play_y * 0.18)
    else:
        margin_v = 44 if options.sub_position == "bottom" else int(play_y * 0.16)

    margin_lr = int(play_x * 0.06)
    max_line_chars = 27 if is_portrait else 44
    font_name = "Arial Unicode MS" if MAC_UNICODE_FONT_FILE.exists() else "Arial"
    theme = SUBTITLE_THEME_MAP.get(options.sub_theme) or SUBTITLE_THEME_MAP["classic_white"]

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: {play_y}
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: MainSub,{font_name},{vi_font_px},{theme["primary"]},&H0000FFFF,{theme["outline"]},{theme["back"]},-1,0,0,0,100,100,0,0,{theme["border_style"]},3.2,1.5,2,{margin_lr},{margin_lr},{margin_v},1
Style: Watermark,{font_name},26,&H50FFFFFF,&H50FFFFFF,&H70000000,&H00000000,-1,0,0,0,100,100,0,0,1,1.6,0.8,9,28,28,26,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    wm = (options.watermark_text or "").strip()
    if wm:
        end_wm = max(total_duration + 10.0, 3600.0)
        events.append(f"Dialogue: 2,0:00:00.00,{_fmt_ass_time(end_wm)},Watermark,,0,0,0,,{_escape_ass(wm)}")

    if options.output_mode in ("sub_only", "dub_and_sub"):
        timings = _compute_clean_timings(segments, use_dub_timing)
        eff_lg = sub_lang or options.target_lang or "vi"
        for (s, e), seg in zip(timings, segments):
            raw_main = (seg.extra_translations.get(eff_lg) or seg.vi_text or seg.orig_text).strip()
            if not raw_main:
                continue
            wrapped_main = _balance_subtitle_lines(raw_main, max_line_chars=max_line_chars)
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
            options.output_mode in ("sub_only", "dub_and_sub"),
            options.blur_original_sub,
            options.target_aspect != "original",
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
) -> str:
    chain: list[str] = []
    cur = "[0:v]"

    # 1. Optional Rotate & Flip (BEFORE any logo/text/subtitle so logos & subtitles stay upright!)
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

    # 2. Optional color enhancement
    if options.color_boost:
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

    # 4. Optional multi-aspect ratio & YouTube shrunk-frame conversion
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

    # 4B. Optional Image Logo Watermark Overlay
    if logo_input_idx is not None:
        lw = max(32, int(round(ref_w * options.logo_scale_pct / 100.0)))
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

    # 5. Subtitles & Watermark via ASS + guaranteed even dimensions for universal H.264 playback
    if ass_file is not None and (
        options.output_mode in ("sub_only", "dub_and_sub") or bool((options.watermark_text or "").strip())
    ):
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_FILE.exists()
            else f"ass={ass_file.name}"
        )
        chain.append(f"{cur}{ass_expr},scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1[vout]")
        cur = "[vout]"
    else:
        chain.append(f"{cur}scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1[vout]")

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
    ref_w = int(info_src.get("height" if options.rotate_deg in (90, 270) else "width") or 1280)
    if options.target_aspect.startswith("9:16") or options.target_aspect in ("1:1_blur", "4:5_blur", "2:3_blur"):
        ref_w = 1080
    elif options.target_aspect.startswith("16:9") or options.target_aspect == "21:9_blur":
        ref_w = 1920

    has_logo_img = bool(options.logo_path and Path(options.logo_path).exists())
    logo_idx: Optional[int] = None
    if has_logo_img:
        logo_idx = 2 if (use_dub_audio and dubbed_wav is not None) else 1

    fc = _build_video_filter_complex(options, ass_file, logo_input_idx=logo_idx, ref_w=ref_w)

    last_err = ""
    for enc in encoders_to_try:
        cmd = [ffmpeg, "-y", "-threads", "0", "-i", str(source_video)]
        if use_dub_audio and dubbed_wav is not None:
            cmd += ["-i", str(dubbed_wav)]
        if has_logo_img:
            cmd += ["-i", str(Path(options.logo_path).resolve())]
        if use_dub_audio and dubbed_wav is not None:
            cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "1:a:0"]
        else:
            cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "0:a?"]

        cmd += ["-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox":
            cmd += ["-realtime", "false", "-allow_sw", "1", "-q:v", "70"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "20"]

        cmd += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output_mp4)]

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
