from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from typing import Any, Callable, Optional

import soundfile as sf
import yt_dlp

from .config import JOBS_DIR, SUBTITLE_THEMES, SUBTITLE_THEME_MAP, WORKSPACE_DIR, ensure_ffmpeg
from .downloader import _headers_for_url, _parse_timecode_to_sec, extract_url
from .frame_designer import ass_font_name, build_frame_layout_and_assets
from .media_utils import ffmpeg_has_encoder, get_media_info, run_cmd, run_ffmpeg_with_progress
from .schemas import EditJobStatus, EraseRegion, LogoLayerItem, VideoEditOptions
from .storage_manager import find_finished_copy, save_to_output_folder
from .subtitles import (
    build_karaoke_word_pop_ass_events,
    build_scrolling_marquee_ass_events,
    hex_to_ass_bgr,
)
from .vocal_separator import _stft_separate_block
from .yt_reup_studio import build_yt_anti_content_id_vfilter, generate_unique_cinema_bgm_wav

EDITS_DIR = WORKSPACE_DIR / "edits"
EDITS_DIR.mkdir(parents=True, exist_ok=True)
LOGO_ASSETS_DIR = WORKSPACE_DIR / "logo_assets"
LOGO_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
SUB_LOCKS_DIR = WORKSPACE_DIR / "sub_locks"
SUB_LOCKS_DIR.mkdir(parents=True, exist_ok=True)
SUB_LOCK_REGISTRY = SUB_LOCKS_DIR / "registry.json"
_SUB_LOCK_MUTEX = threading.Lock()

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


def register_protected_subtitle_bundle(
    rendered_video_path: Path | str,
    clean_video_path: Path | str,
    srt_path: Optional[Path | str] = None,
    clean_audio_path: Optional[Path | str] = None,
    prior_transforms: Optional[list[dict[str, Any]]] = None,
) -> None:
    """
    Registers a clean unburned video + saved .SRT sidecar for `rendered_video_path` so if the user
    later rotates (90°/180°/270°) or mirrors/flips the video, subtitles are re-rendered 100% upright!
    """
    try:
        key = str(Path(rendered_video_path).expanduser().resolve())
        cv = str(Path(clean_video_path).expanduser().resolve())
        sp = str(Path(srt_path).expanduser().resolve()) if srt_path else ""
        ca = str(Path(clean_audio_path).expanduser().resolve()) if clean_audio_path else ""
    except Exception:
        return

    with _SUB_LOCK_MUTEX:
        reg: dict[str, Any] = {}
        if SUB_LOCK_REGISTRY.exists():
            try:
                reg = json.loads(SUB_LOCK_REGISTRY.read_text(encoding="utf-8"))
            except Exception:
                reg = {}
        reg[key] = {
            "clean_video": cv,
            "srt_path": sp,
            "clean_audio": ca,
            "prior_transforms": prior_transforms or [],
            "updated_at": int(time.time()),
        }
        # Keep registry bounded to latest 400 entries
        if len(reg) > 400:
            sorted_keys = sorted(reg.keys(), key=lambda k: reg[k].get("updated_at", 0), reverse=True)[:400]
            reg = {k: reg[k] for k in sorted_keys}
        SUB_LOCK_REGISTRY.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_protected_subtitle_bundle(input_video: Path) -> dict[str, Any]:
    """
    Finds any saved `.SRT` and clean unburned `source.mp4` (+ dubbed `.wav`) associated with `input_video`.
    """
    resolved_in = str(input_video.expanduser().resolve())

    # 1. Check explicit sub_locks registry first
    if SUB_LOCK_REGISTRY.exists():
        try:
            reg = json.loads(SUB_LOCK_REGISTRY.read_text(encoding="utf-8"))
            entry = reg.get(resolved_in)
            if entry:
                cv_p = Path(entry["clean_video"]) if entry.get("clean_video") else None
                srt_p = Path(entry["srt_path"]) if entry.get("srt_path") else None
                ca_p = Path(entry["clean_audio"]) if entry.get("clean_audio") else None
                if not (srt_p and srt_p.is_file()):
                    sib = input_video.with_suffix(".srt")
                    if sib.is_file():
                        srt_p = sib
                if (cv_p and cv_p.is_file()) or (srt_p and srt_p.is_file()):
                    return {
                        "clean_video": cv_p if (cv_p and cv_p.is_file()) else None,
                        "clean_audio": ca_p if (ca_p and ca_p.is_file()) else None,
                        "srt_path": srt_p if (srt_p and srt_p.is_file()) else None,
                        "srt_text": srt_p.read_text(encoding="utf-8") if (srt_p and srt_p.is_file()) else "",
                        "prior_transforms": entry.get("prior_transforms") or [],
                    }
        except Exception:
            pass

    # 2. Scan Translator Jobs (`workspace/jobs/*/job.json`) matching `saved_disk_path` or `output*.mp4`
    for jfile in sorted(JOBS_DIR.glob("*/job.json"), reverse=True)[:60]:
        try:
            jdir = jfile.parent
            data = json.loads(jfile.read_text(encoding="utf-8"))
            opts_d = data.get("options") or {}
            prim_lg = opts_d.get("target_lang") or "vi"
            matched_lg: Optional[str] = None

            saved_main = data.get("saved_disk_path") or ""
            if saved_main and str(Path(saved_main).expanduser().resolve()) == resolved_in:
                matched_lg = prim_lg
            if not matched_lg and resolved_in == str((jdir / "output.mp4").resolve()):
                matched_lg = prim_lg
            if not matched_lg:
                for lg_k, var_d in (data.get("dubbed_variants") or {}).items():
                    vp = var_d.get("saved_disk_path") or ""
                    if (vp and str(Path(vp).expanduser().resolve()) == resolved_in) or (
                        resolved_in == str((jdir / f"output_{lg_k}.mp4").resolve())
                    ):
                        matched_lg = lg_k
                        break

            if matched_lg:
                src_mp4 = jdir / "source.mp4"
                dub_wav = jdir / f"mixed_dub_{matched_lg}.wav"
                if not dub_wav.is_file():
                    dub_wav = jdir / "mixed_dub.wav"
                srt_f = jdir / f"subtitles_{matched_lg}.srt"
                if not srt_f.is_file():
                    srt_f = jdir / "subtitles_vi.srt"
                prior_tf = []
                if opts_d.get("rotate_deg") or opts_d.get("mirror_flip") or opts_d.get("vertical_flip"):
                    prior_tf.append(
                        {
                            "rotate": int(opts_d.get("rotate_deg") or 0),
                            "hflip": bool(opts_d.get("mirror_flip")),
                            "vflip": bool(opts_d.get("vertical_flip")),
                        }
                    )
                return {
                    "clean_video": src_mp4 if src_mp4.is_file() else None,
                    "clean_audio": dub_wav if dub_wav.is_file() else None,
                    "srt_path": srt_f if srt_f.is_file() else None,
                    "srt_text": srt_f.read_text(encoding="utf-8") if srt_f.is_file() else "",
                    "prior_transforms": prior_tf,
                }
        except Exception:
            continue

    # 3. Fallback: Check sibling `.srt` file in the same folder (`VideoName.srt` next to `VideoName.mp4`)
    sib_srt = input_video.with_suffix(".srt")
    if sib_srt.is_file():
        try:
            return {
                "clean_video": None,
                "clean_audio": None,
                "srt_path": sib_srt,
                "srt_text": sib_srt.read_text(encoding="utf-8"),
                "prior_transforms": [],
            }
        except Exception:
            pass

    return {
        "clean_video": None,
        "clean_audio": None,
        "srt_path": None,
        "srt_text": "",
        "prior_transforms": [],
    }


def _escape_ass(txt: str) -> str:
    return txt.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _download_bgm_from_url(raw_url: str, work_dir: Path) -> Path:
    url = extract_url(raw_url)
    ffmpeg_path, _ = ensure_ffmpeg()
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": str(work_dir / "dl_bgm.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "http_headers": _headers_for_url(url),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)
    cands = sorted(work_dir.glob("dl_bgm.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not cands:
        raise RuntimeError("Không tải được nhạc từ đường dẫn đã nhập.")
    return cands[0]


def _write_editor_overlay_ass(
    ass_path: Path,
    out_w: int,
    out_h: int,
    brand_text: str,
    top_hook_banner: str,
    bottom_ticker_text: str,
    custom_srt_text: str = "",
    sub_theme_id: str = "fb_karaoke_pink",
    sub_font_size: int = 24,
    sub_pos_pct: int = 14,
    expected_dur: float = 30.0,
    sub_animation_mode: str = "auto_theme",
    sub_highlight_color: str = "#FF3DC8",
    sub_uppercase: bool = False,
    scrolling_ticker_text: str = "",
    viral_frame_preset: str = "none",
) -> Optional[Path]:
    if not any(
        [
            brand_text.strip(),
            top_hook_banner.strip(),
            bottom_ticker_text.strip(),
            custom_srt_text.strip(),
            scrolling_ticker_text.strip(),
        ]
    ):
        return None

    is_portrait = out_h > out_w
    short_s = min(max(1, out_w), max(1, out_h))
    sc = 720.0 / short_s
    px, py = int(round(out_w * sc)), int(round(out_h * sc))
    font_name = "Arial" if (MAC_UNICODE_FONT_DIR / "Arial Bold.ttf").exists() else ass_font_name()
    theme = SUBTITLE_THEME_MAP.get(sub_theme_id) or SUBTITLE_THEMES[0]

    anim_mode = sub_animation_mode
    if anim_mode == "auto_theme":
        anim_mode = "karaoke_word_pop" if (theme.get("karaoke_pop") or viral_frame_preset == "fb_reels_meme") else "static_clean"
    is_karaoke = anim_mode in ("karaoke_word_pop", "karaoke_sweep")
    use_upper = bool(sub_uppercase or viral_frame_preset == "fb_reels_meme" or sub_theme_id == "fb_karaoke_pink")

    sub_px = int(round(sub_font_size * 1.92))
    eff_pos_pct = sub_pos_pct
    if viral_frame_preset == "fb_reels_meme" and sub_pos_pct < 22:
        eff_pos_pct = 24
    elif viral_frame_preset == "yt_review_2color" and sub_pos_pct < 12:
        eff_pos_pct = 13
    sub_mv = int(py * max(0.04, min(0.48, eff_pos_pct / 100.0)))
    sub_mlr = int(px * 0.06)

    outline_w = 4.2 if is_karaoke else 3.2
    base_bgr = "&H00FFFFFF" if is_karaoke else str(theme["primary"])
    hi_bgr = str(theme.get("highlight") or hex_to_ass_bgr(sub_highlight_color, "&H00C83DFF"))
    if sub_highlight_color and not theme.get("karaoke_pop"):
        hi_bgr = hex_to_ass_bgr(sub_highlight_color, hi_bgr)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {px}
PlayResY: {py}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BrandTag,{font_name},28,&H18FFFFFF,&H00FFFFFF,&H70000000,&H00000000,-1,0,0,0,100,100,0,0,1,2.0,1.0,9,30,30,28,1
Style: TopHook,{font_name},40,&H0038EBFF,&H00FFFFFF,&H00121212,&HC8101420,-1,0,0,0,100,100,0,0,3,12.0,0.0,8,35,35,42,1
Style: BotBanner,{font_name},28,&H00FFFFFF,&H00FFFFFF,&H00101010,&HB4101018,-1,0,0,0,100,100,0,0,3,8.0,0.0,2,25,25,22,1
Style: MarqueeSub,{font_name},27,&H0026EAFF,&H00FFFFFF,&H00101010,&HB40A0E17,-1,0,0,0,100,100,0,0,3,6.0,0.0,4,0,0,0,1
Style: CustomSub,{font_name},{sub_px},{base_bgr},{base_bgr},{theme["outline"]},{theme["back"]},-1,0,0,0,100,100,0,0,{theme["border_style"]},{outline_w:.1f},1.6,2,{sub_mlr},{sub_mlr},{sub_mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev: list[str] = []
    if brand_text.strip():
        ev.append(f"Dialogue: 2,0:00:00.00,9:59:59.00,BrandTag,,0,0,0,,{_escape_ass(brand_text.strip())}")
    if top_hook_banner.strip():
        ev.append(f"Dialogue: 3,0:00:00.00,9:59:59.00,TopHook,,0,0,0,,  {_escape_ass(top_hook_banner.strip())}  ")
    if bottom_ticker_text.strip():
        ev.append(f"Dialogue: 3,0:00:00.00,9:59:59.00,BotBanner,,0,0,0,,  {_escape_ass(bottom_ticker_text.strip())}  ")
    if scrolling_ticker_text.strip():
        ticker_y = int(py * (0.93 if viral_frame_preset != "yt_review_2color" else 0.87))
        ev.extend(
            build_scrolling_marquee_ass_events(
                scrolling_ticker_text,
                play_x=px,
                y_pos=ticker_y,
                total_duration=expected_dur,
                style_name="MarqueeSub",
            )
        )

    if custom_srt_text.strip():
        ev.extend(
            _parse_srt_or_plain_to_ass_events(
                custom_srt_text.strip(),
                expected_dur,
                is_karaoke=is_karaoke,
                anim_mode=anim_mode,
                base_bgr=base_bgr,
                hi_bgr=hi_bgr,
                is_portrait=is_portrait,
                uppercase=use_upper,
            )
        )

    ass_path.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
    return ass_path


def _fmt_ass_clock(sec: float) -> str:
    sec = max(0.0, sec)
    cs = int(round((sec - int(sec)) * 100))
    tot = int(sec)
    if cs >= 100:
        cs -= 100
        tot += 1
    h, rem = divmod(tot, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _parse_srt_ts_sec(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(parts[0])


def _parse_srt_or_plain_to_ass_events(
    raw_sub: str,
    total_dur: float,
    is_karaoke: bool = False,
    anim_mode: str = "karaoke_word_pop",
    base_bgr: str = "&H00FFFFFF",
    hi_bgr: str = "&H00C83DFF",
    is_portrait: bool = True,
    uppercase: bool = False,
) -> list[str]:
    events: list[str] = []
    parsed_cues: list[tuple[float, float, str]] = []

    if "-->" in raw_sub:
        blocks = re.split(r"\r?\n\s*\r?\n", raw_sub)
        for blk in blocks:
            lines = [l.strip() for l in blk.splitlines() if l.strip()]
            ts_line_idx = next((i for i, l in enumerate(lines) if "-->" in l), -1)
            if ts_line_idx >= 0 and ts_line_idx + 1 < len(lines):
                t_parts = lines[ts_line_idx].split("-->")
                try:
                    s0 = _parse_srt_ts_sec(t_parts[0])
                    s1 = _parse_srt_ts_sec(t_parts[1].split()[0])
                    raw_txt = "\n".join(lines[ts_line_idx + 1 :]).strip()
                    if s1 > s0 and raw_txt:
                        parsed_cues.append((s0, s1, raw_txt))
                except Exception:
                    continue

    if not parsed_cues:
        plain_lines = [l.strip() for l in raw_sub.splitlines() if l.strip()]
        if not plain_lines:
            return []
        slot = max(0.8, total_dur / len(plain_lines))
        for i, ln in enumerate(plain_lines):
            s0 = i * slot
            s1 = max(s0 + 0.3, min(total_dur, (i + 1) * slot - 0.05))
            parsed_cues.append((s0, s1, ln))

    for s0, s1, raw_txt in parsed_cues:
        if is_karaoke:
            events.extend(
                build_karaoke_word_pop_ass_events(
                    start_sec=s0,
                    end_sec=s1,
                    raw_text=raw_txt,
                    style_name="CustomSub",
                    base_ass_bgr=base_bgr,
                    highlight_ass_bgr=hi_bgr,
                    is_portrait=is_portrait,
                    mode=anim_mode,
                    uppercase=uppercase,
                    layer=4,
                )
            )
        else:
            disp = raw_txt.upper() if uppercase else raw_txt
            esc = "\\N".join(_escape_ass(x) for x in disp.splitlines())
            events.append(f"Dialogue: 4,{_fmt_ass_clock(s0)},{_fmt_ass_clock(s1)},CustomSub,,0,0,0,,{esc}")

    return events


def extract_snapshot_png(video_path: Path, timestamp_sec: float = 1.0) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    EDITS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_png = EDITS_DIR / f"snap_{uuid.uuid4().hex}.png"
    try:
        # At the end of a clip the player may report duration, one frame past
        # EOF. FFmpeg exits successfully but writes no image in that case.
        run_cmd([ffmpeg, "-y", "-ss", f"{max(0.0, timestamp_sec):.3f}", "-i", str(video_path),
                 "-frames:v", "1", str(tmp_png)])
        if not tmp_png.is_file():
            run_cmd([ffmpeg, "-y", "-sseof", "-1", "-i", str(video_path),
                     "-update", "1", str(tmp_png)])
        if not tmp_png.is_file():
            raise ValueError("Không tìm thấy khung hình để chụp.")
        return save_to_output_folder(tmp_png, "uploads", f"AnhChup_{video_path.stem}_{int(timestamp_sec)}s")
    finally:
        tmp_png.unlink(missing_ok=True)


def extract_video_mp3(video_path: Path) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    if not get_media_info(video_path)["has_audio"]:
        raise ValueError("Video này không có âm thanh để tách MP3.")
    EDITS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = EDITS_DIR / f"audio_{uuid.uuid4().hex}.mp3"
    try:
        run_cmd([ffmpeg, "-y", "-i", str(video_path), "-vn", "-c:a", "libmp3lame", "-b:a", "320k", str(tmp_mp3)])
        return save_to_output_folder(tmp_mp3, "tts", f"NhacTach_{video_path.stem}")
    finally:
        tmp_mp3.unlink(missing_ok=True)


def _clamp_box(reg: EraseRegion, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """Clamp region inside [2 .. frame_dim - 3] so FFmpeg delogo/crop never overflows."""
    x = int(round(reg.x * frame_w))
    y = int(round(reg.y * frame_h))
    w = int(round(reg.w * frame_w))
    h = int(round(reg.h * frame_h))

    x = max(2, min(max(4, frame_w - 8), x))
    y = max(2, min(max(4, frame_h - 8), y))
    w = max(4, min(max(4, frame_w - x - 3), w))
    h = max(4, min(max(4, frame_h - y - 3), h))
    return x, y, w, h


def _has_any_visual_change(opts: VideoEditOptions, has_logos: bool, has_bg_img: bool = False) -> bool:
    return any(
        [
            bool(opts.erase_regions),
            has_logos,
            has_bg_img,
            opts.crop_top_pct > 0,
            opts.crop_bottom_pct > 0,
            opts.rotate != 0,
            opts.mirror_flip,
            opts.vertical_flip,
            opts.aspect_mode != "original",
            opts.aspect_fit_mode != "contain_frame",
            opts.output_res != "auto",
            opts.video_scale_pct < 100,
            opts.corner_radius > 0,
            opts.strip_orig_vocals,
            opts.anti_copyright_shield,
            opts.yt_reup_mode != "off",
            opts.blur_corner_logo != "none",
            opts.viral_progress_bar,
            opts.viral_frame_preset != "none",
            bool(opts.frame_top_text.strip()),
            bool(opts.frame_bottom_text.strip()),
            bool(opts.frame_badge_text.strip()),
            bool(opts.scrolling_ticker_text.strip()),
            opts.color_preset != "none",
            abs(opts.brightness) > 0.01,
            abs(opts.contrast - 1.0) > 0.02,
            abs(opts.saturation - 1.0) > 0.02,
            opts.warmth != 0,
            opts.sharpness > 0,
            opts.vignette,
            opts.fade_in_out,
            abs(opts.free_angle) >= 0.2,
            abs(opts.speed - 1.0) > 0.02,
            bool(opts.brand_text.strip()),
            bool(opts.top_hook_banner.strip()),
            bool(opts.bottom_ticker_text.strip()),
            bool(opts.custom_srt_text.strip()),
        ]
    )


def process_video_edit(
    input_video: Path,
    work_dir: Path,
    opts: VideoEditOptions,
    logo_image: Optional[Path] = None,
    bgm_audio: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    bg_image: Optional[Path] = None,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()

    # Smart Subtitle Orientation Lock:
    # If `input_video` is a translated/edited video with a saved clean unburned `source.mp4` + `.SRT`,
    # and the user rotates/flips/reframes it, substitute the clean unburned video stream (+ dubbed audio)
    # so the video picture rotates/flips while subtitles stay 100% upright and NEVER backwards!
    sub_bundle = resolve_protected_subtitle_bundle(input_video) if opts.preserve_subtitles_on_transform else {}
    has_geom_or_frame_transform = any(
        [
            opts.rotate != 0,
            opts.mirror_flip,
            opts.vertical_flip,
            abs(opts.free_angle) >= 0.2,
            opts.viral_frame_preset != "none",
            bool(opts.custom_srt_text.strip()),
        ]
    )
    actual_video_input = input_video
    protected_audio_file: Optional[Path] = None
    prior_transforms: list[dict[str, Any]] = []
    effective_srt_text = opts.custom_srt_text.strip()

    if sub_bundle and has_geom_or_frame_transform:
        clean_v: Optional[Path] = sub_bundle.get("clean_video")
        clean_a: Optional[Path] = sub_bundle.get("clean_audio")
        saved_srt_txt: str = (sub_bundle.get("srt_text") or "").strip()
        if clean_v is not None and clean_v.is_file() and (saved_srt_txt or effective_srt_text):
            actual_video_input = clean_v
            protected_audio_file = clean_a if (clean_a and clean_a.is_file()) else input_video
            prior_transforms = list(sub_bundle.get("prior_transforms") or [])
            if not effective_srt_text and saved_srt_txt:
                effective_srt_text = saved_srt_txt
        elif not effective_srt_text and saved_srt_txt:
            effective_srt_text = saved_srt_txt

    # Offset SRT timestamps if user trimmed start (`t_start > 0`) when re-burning saved SRT!
    t_start_probe = _parse_timecode_to_sec(opts.trim_start)
    if (
        effective_srt_text
        and not opts.custom_srt_text.strip()
        and t_start_probe is not None
        and t_start_probe > 0.05
        and "-->" in effective_srt_text
    ):
        shifted_blocks: list[str] = []
        idx_shift = 1
        for blk in re.split(r"\r?\n\s*\r?\n", effective_srt_text):
            lns = [l.strip() for l in blk.splitlines() if l.strip()]
            ti = next((i for i, l in enumerate(lns) if "-->" in l), -1)
            if ti >= 0 and ti + 1 < len(lns):
                tp = lns[ti].split("-->")
                try:
                    ns0 = _parse_srt_ts_sec(tp[0]) - t_start_probe
                    ns1 = _parse_srt_ts_sec(tp[1].split()[0]) - t_start_probe
                    if ns1 > 0.15:
                        ns0 = max(0.0, ns0)
                        ms0 = int(round((ns0 - int(ns0)) * 1000))
                        ms1 = int(round((ns1 - int(ns1)) * 1000))
                        s0_i, s1_i = int(ns0), int(ns1)
                        t0_s = f"{s0_i//3600:02d}:{(s0_i%3600)//60:02d}:{s0_i%60:02d},{ms0%1000:03d}"
                        t1_s = f"{s1_i//3600:02d}:{(s1_i%3600)//60:02d}:{s1_i%60:02d},{ms1%1000:03d}"
                        shifted_blocks.append(f"{idx_shift}\n{t0_s} --> {t1_s}\n" + "\n".join(lns[ti + 1 :]))
                        idx_shift += 1
                except Exception:
                    continue
        effective_srt_text = "\n\n".join(shifted_blocks)

    if effective_srt_text:
        (work_dir / "active_subtitles.srt").write_text(effective_srt_text, encoding="utf-8")

    input_video = actual_video_input
    info = get_media_info(input_video)
    cur_w, cur_h = int(info["width"]), int(info["height"])
    if not info["has_video"]:
        raise ValueError("Tệp không có luồng video để chỉnh sửa.")
    has_orig_audio = bool(get_media_info(protected_audio_file)["has_audio"]
                          if protected_audio_file is not None else info["has_audio"])
    orig_dur = float(info["duration"] or 0.0)

    if bgm_audio is None and opts.bgm_url.strip():
        if progress_cb:
            progress_cb(6, "Đang tải nhạc nền mới từ đường dẫn bạn nhập...")
        bgm_audio = _download_bgm_from_url(opts.bgm_url.strip(), work_dir)

    t_start = t_start_probe or 0.0
    t_end = _parse_timecode_to_sec(opts.trim_end)
    if (opts.trim_start.strip() and t_start_probe is None) or (opts.trim_end.strip() and t_end is None):
        raise ValueError("Mốc cắt không hợp lệ. Nhập số giây hoặc giờ:phút:giây.")
    if not math.isfinite(t_start) or (t_end is not None and not math.isfinite(t_end)):
        raise ValueError("Mốc cắt phải là số hữu hạn.")
    if orig_dur > 0:
        t_end = min(t_end, orig_dur) if t_end is not None else orig_dur
    if t_end is not None and t_end <= t_start:
        raise ValueError("Mốc kết thúc phải sau mốc bắt đầu và nằm trong video.")
    trimmed_dur = t_end - t_start if t_end is not None else 0.0

    eff_speed = float(opts.speed)
    if opts.anti_copyright_shield and abs(eff_speed - 1.0) <= 0.015:
        eff_speed = 1.04  # Imperceptible 4% cadence shift breaks visual scene-cut timeline hash!

    expected_out_dur = trimmed_dur / eff_speed
    # Bind the input duration to the video, never the next input (music or logo).
    trim_args_in = ["-ss", f"{t_start:.3f}"] if t_start > 0 else []
    if opts.trim_end.strip():
        trim_args_in += ["-t", f"{trimmed_dur:.3f}"]

    # Collect all active logo layers (multi-logo canvas layers + optional legacy single logo upload)
    resolved_logos: list[LogoLayerItem] = []
    for lyr in opts.logo_layers[:8]:
        if lyr.logo_path and Path(lyr.logo_path).exists():
            resolved_logos.append(lyr)

    if logo_image and logo_image.exists() and not resolved_logos:
        lx, ly = opts.logo_x, opts.logo_y
        if opts.logo_position == "top_right":
            lx, ly = 0.82, 0.04
        elif opts.logo_position == "top_left":
            lx, ly = 0.03, 0.04
        elif opts.logo_position == "bottom_right":
            lx, ly = 0.82, 0.84
        elif opts.logo_position == "bottom_left":
            lx, ly = 0.03, 0.84
        elif opts.logo_position == "center":
            lx, ly = 0.42, 0.44
        elif opts.logo_position == "cover_region_1" and opts.erase_regions:
            lx, ly = opts.erase_regions[0].x, opts.erase_regions[0].y
        resolved_logos.append(
            LogoLayerItem(
                id="single",
                logo_path=str(logo_image),
                x=lx,
                y=ly,
                scale_pct=opts.logo_scale_pct,
                opacity=opts.logo_opacity,
            )
        )

    out_mp4 = work_dir / "edited.mp4"
    visual_needed = (
        _has_any_visual_change(opts, bool(resolved_logos), bool(bg_image and bg_image.exists()))
        or bool(effective_srt_text)
        or (protected_audio_file is not None)
    )
    video_already_h264 = (info["vcodec"] == "h264") and (cur_w % 2 == 0) and (cur_h % 2 == 0)

    # ULTRA-FAST LOSSLESS STREAM-COPY PATH FOR 10GB+ VIDEOS WHEN ONLY TRIMMING OR CHANGING/MUTING MUSIC!
    if not visual_needed and video_already_h264 and not trim_args_in:
        if opts.audio_mode == "mute":
            cmd_fast = [
                ffmpeg, "-y", "-threads", "0", *trim_args_in, "-i", str(input_video),
                "-c:v", "copy", "-tag:v", "avc1", "-an", "-movflags", "+faststart", str(out_mp4),
            ]
            run_ffmpeg_with_progress(cmd_fast, expected_out_dur, progress_cb, stage_prefix="Xuất siêu tốc 0 nén lại", cancel_event=cancel_event)
            return out_mp4
        if opts.audio_mode == "replace_music" and bgm_audio and bgm_audio.exists():
            bgm_ss = ["-ss", f"{opts.bgm_offset_sec:.2f}"] if opts.bgm_offset_sec > 0 else []
            cmd_fast = [
                ffmpeg, "-y", "-threads", "0",
                *trim_args_in, "-i", str(input_video),
                "-stream_loop", "-1", *bgm_ss, "-i", str(bgm_audio),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-tag:v", "avc1",
                "-af", f"volume={opts.bgm_vol:.2f}",
                "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out_mp4),
            ]
            run_ffmpeg_with_progress(cmd_fast, expected_out_dur, progress_cb, stage_prefix="Đổi nhạc siêu tốc (Giữ nguyên gốc H.264)", cancel_event=cancel_event)
            return out_mp4

    fc: list[str] = []
    v_cur = "[0:v]"
    step_i = 0

    def _next_v() -> str:
        nonlocal step_i
        step_i += 1
        return f"[v{step_i}]"

    # 0. Replay any prior clean-video geometric orientation before applying the user's new Rotate / Flip!
    for ptf in prior_transforms:
        p_rot = int(ptf.get("rotate") or 0)
        if p_rot == 90:
            vn = _next_v()
            fc.append(f"{v_cur}transpose=1{vn}")
            v_cur = vn
            cur_w, cur_h = cur_h, cur_w
        elif p_rot == 180:
            vn = _next_v()
            fc.append(f"{v_cur}transpose=1,transpose=1{vn}")
            v_cur = vn
        elif p_rot == 270:
            vn = _next_v()
            fc.append(f"{v_cur}transpose=2{vn}")
            v_cur = vn
            cur_w, cur_h = cur_h, cur_w
        if ptf.get("hflip"):
            vn = _next_v()
            fc.append(f"{v_cur}hflip{vn}")
            v_cur = vn
        if ptf.get("vflip"):
            vn = _next_v()
            fc.append(f"{v_cur}vflip{vn}")
            v_cur = vn

    # 1. Flip & Rotate FIRST strictly on raw video picture — Subtitles & Viral Frames rendered AFTER stay 100% upright!
    if opts.rotate == 90:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=1{vn}")
        v_cur = vn
        cur_w, cur_h = cur_h, cur_w
    elif opts.rotate == 180:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=1,transpose=1{vn}")
        v_cur = vn
    elif opts.rotate == 270:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=2{vn}")
        v_cur = vn
        cur_w, cur_h = cur_h, cur_w

    if opts.mirror_flip:
        vn = _next_v()
        fc.append(f"{v_cur}hflip{vn}")
        v_cur = vn

    if opts.vertical_flip:
        vn = _next_v()
        fc.append(f"{v_cur}vflip{vn}")
        v_cur = vn

    if abs(opts.free_angle) >= 0.2:
        rad = opts.free_angle * math.pi / 180.0
        zoom = 1.0 + abs(math.sin(2.0 * rad)) * 0.16
        zw = max(64, int(round(cur_w * zoom)) // 2 * 2)
        zh = max(64, int(round(cur_h * zoom)) // 2 * 2)
        vn = _next_v()
        fc.append(f"{v_cur}scale={zw}:{zh}:flags=lanczos,rotate={rad:.5f}:ow={cur_w}:oh={cur_h}:c=black@1:bilinear=1{vn}")
        v_cur = vn

    # 1B. Optional Studio / Network Corner Logo Blur + Multi-Layer Visual Anti-Copyright Shield
    if opts.blur_corner_logo in ("top_right", "both_top"):
        va_c, vb_c, vbl_c, vn = _next_v(), _next_v(), _next_v(), _next_v()
        fc.append(
            f"{v_cur}split{va_c}{vb_c};"
            f"{vb_c}crop=trunc(iw*0.21/2)*2:trunc(ih*0.12/2)*2:trunc(iw*0.77):trunc(ih*0.02),boxblur=16:3{vbl_c};"
            f"{va_c}{vbl_c}overlay=trunc(W*0.77):trunc(H*0.02){vn}"
        )
        v_cur = vn
    if opts.blur_corner_logo in ("top_left", "both_top"):
        va_c, vb_c, vbl_c, vn = _next_v(), _next_v(), _next_v(), _next_v()
        fc.append(
            f"{v_cur}split{va_c}{vb_c};"
            f"{vb_c}crop=trunc(iw*0.21/2)*2:trunc(ih*0.12/2)*2:trunc(iw*0.02):trunc(ih*0.02),boxblur=16:3{vbl_c};"
            f"{va_c}{vbl_c}overlay=trunc(W*0.02):trunc(H*0.02){vn}"
        )
        v_cur = vn

    if opts.yt_reup_mode in ("shield_keep_sync", "full_fair_use_review"):
        vn = _next_v()
        fc.append(build_yt_anti_content_id_vfilter(v_cur, vn))
        v_cur = vn
    elif opts.anti_copyright_shield:
        cw_s = max(64, int(cur_w * 0.96) // 2 * 2)
        ch_s = max(64, int(cur_h * 0.96) // 2 * 2)
        cx_s = max(0, (cur_w - cw_s) // 2)
        cy_s = max(0, (cur_h - ch_s) // 2)
        vn = _next_v()
        fc.append(f"{v_cur}crop={cw_s}:{ch_s}:{cx_s}:{cy_s},hue=h=2.2,unsharp=3:3:0.32:3:3:0.0{vn}")
        v_cur = vn
        cur_w, cur_h = cw_s, ch_s

    # 2. Custom Blur / Mosaic / Delogo / Solid Cover Regions (up to 15 regions!)
    for reg in opts.erase_regions[:15]:
        bx, by, bw, bh = _clamp_box(reg, cur_w, cur_h)
        if reg.mode == "delogo":
            vn = _next_v()
            fc.append(f"{v_cur}delogo=x={bx}:y={by}:w={bw}:h={bh}{vn}")
            v_cur = vn
        elif reg.mode == "mosaic":
            v_a, v_b, v_px, vn = _next_v(), _next_v(), _next_v(), _next_v()
            pw = max(4, bw // 14)
            ph = max(4, bh // 14)
            fc.append(
                f"{v_cur}split{v_a}{v_b};"
                f"{v_b}crop={bw}:{bh}:{bx}:{by},scale={pw}:{ph}:flags=neighbor,scale={bw}:{bh}:flags=neighbor{v_px};"
                f"{v_a}{v_px}overlay={bx}:{by}{vn}"
            )
            v_cur = vn
        elif reg.mode == "blur":
            v_a, v_b, v_bl, vn = _next_v(), _next_v(), _next_v(), _next_v()
            # YUV 4:2:0 chroma planes are half the width and height of luma.
            rad = min(int(reg.blur_strength), min(bw, bh) // 2)
            chroma_rad = min(rad, min(bw, bh) // 4)
            fc.append(
                f"{v_cur}split{v_a}{v_b};"
                f"{v_b}crop={bw}:{bh}:{bx}:{by},boxblur={rad}:2:{chroma_rad}:2{v_bl};"
                f"{v_a}{v_bl}overlay={bx}:{by}{vn}"
            )
            v_cur = vn
        else:  # solid_bar
            vn = _next_v()
            fc.append(f"{v_cur}drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=0x0f172a@0.95:t=fill{vn}")
            v_cur = vn

    # 3. Extra inputs (Multi-Logos + Optional BGM)
    extra_inputs: list[str] = []
    next_input_idx = 1
    logo_input_indices: list[tuple[int, LogoLayerItem]] = []

    for lyr in resolved_logos:
        logo_input_indices.append((next_input_idx, lyr))
        next_input_idx += 1
        extra_inputs += ["-i", lyr.logo_path]

    if bgm_audio is None and opts.yt_reup_mode in ("shield_keep_sync", "full_fair_use_review") and opts.audio_mode == "keep_orig" and protected_audio_file is None:
        if opts.yt_bgm_mood == "mute_bgm":
            opts.audio_mode = "mute"
        else:
            ai_ed_bgm = work_dir / f"ed_unique_bgm_{opts.yt_bgm_mood}.wav"
            generate_unique_cinema_bgm_wav(ai_ed_bgm, max(3.0, trimmed_dur + 1.0), mood=opts.yt_bgm_mood, seed_hint=work_dir.name)
            bgm_audio = ai_ed_bgm
            opts.audio_mode = "replace_music"
            opts.bgm_vol = 0.55

    bgm_input_idx: Optional[int] = None
    if bgm_audio and bgm_audio.exists() and opts.audio_mode in ("replace_music", "mix_music"):
        bgm_input_idx = next_input_idx
        next_input_idx += 1
        bgm_ss = ["-ss", f"{opts.bgm_offset_sec:.2f}"] if opts.bgm_offset_sec > 0 else []
        extra_inputs += ["-stream_loop", "-1", *bgm_ss, "-i", str(bgm_audio)]

    protected_audio_idx: Optional[int] = None
    if protected_audio_file is not None and protected_audio_file.exists():
        protected_audio_idx = next_input_idx
        next_input_idx += 1
        extra_inputs += [*trim_args_in, "-i", str(protected_audio_file)]

    # Optional: Strip Original Human Vocals while preserving background SFX/Music!
    stripped_orig_idx: Optional[int] = None
    audio_src_for_strip = protected_audio_file if (protected_audio_file and protected_audio_file.exists()) else input_video
    if opts.strip_orig_vocals and has_orig_audio and opts.audio_mode in ("keep_orig", "mix_music"):
        if progress_cb:
            progress_cb(8, "Đang tách xoá giọng nói gốc giữ lại nhạc nền / tiếng động...")
        raw_wav = work_dir / "orig_for_strip.wav"
        clean_wav = work_dir / "orig_vocal_stripped.wav"
        run_cmd([
            ffmpeg, "-y", "-threads", "0", *trim_args_in, "-i", str(audio_src_for_strip),
            "-vn", "-ar", "44100", "-ac", "2", "-acodec", "pcm_s16le", str(raw_wav),
        ])
        with sf.SoundFile(str(raw_wav), "r") as f_in, \
             sf.SoundFile(str(clean_wav), "w", samplerate=44100, channels=2, subtype="PCM_16") as f_out:
            while True:
                blk = f_in.read(44100 * 60, dtype="float32", always_2d=True)
                if blk.shape[0] == 0:
                    break
                bgm_blk, _ = _stft_separate_block(blk, 44100)
                f_out.write(bgm_blk)
        raw_wav.unlink(missing_ok=True)
        stripped_orig_idx = next_input_idx
        next_input_idx += 1
        extra_inputs += ["-i", str(clean_wav)]

    # 4. Pro Color Presets + Fine-Grained Sliders FIRST so Brand Logos keep their true brand colors!
    preset_filters = {
        "bw_classic": "hue=s=0,eq=contrast=1.08:brightness=0.01",
        "bw_noir": "hue=s=0,eq=contrast=1.32:brightness=-0.03",
        "sepia_vintage": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
        "vivid": "eq=saturation=1.26:contrast=1.08:brightness=0.01",
        "warm_film": "eq=saturation=1.12:contrast=1.05,colorbalance=rs=0.08:gs=0.02:bs=-0.07",
        "cool_cinema": "eq=saturation=1.12:contrast=1.08,colorbalance=rs=-0.06:bs=0.09",
        "pastel_kr": "eq=saturation=0.94:contrast=0.97:brightness=0.04,colorbalance=rh=0.04:bh=0.03",
        "cyberpunk": "eq=saturation=1.35:contrast=1.14,colorbalance=rm=0.08:bm=0.12:gm=-0.05",
        "retro_90s": "eq=saturation=0.82:contrast=0.94:gamma=1.08,colorbalance=rs=0.05:gs=0.04:bs=-0.04",
        "sharpen_hd": "unsharp=5:5:1.0:5:5:0.0",
        "moody_dark": "eq=saturation=0.88:contrast=1.16:brightness=-0.06",
    }
    if opts.color_preset in preset_filters:
        vn = _next_v()
        fc.append(f"{v_cur}{preset_filters[opts.color_preset]}{vn}")
        v_cur = vn

    if abs(opts.brightness) > 0.01 or abs(opts.contrast - 1.0) > 0.02 or abs(opts.saturation - 1.0) > 0.02:
        vn = _next_v()
        fc.append(
            f"{v_cur}eq=brightness={opts.brightness:.3f}:contrast={opts.contrast:.3f}:saturation={opts.saturation:.3f}{vn}"
        )
        v_cur = vn
    elif opts.anti_copyright_shield and opts.color_preset == "none":
        vn = _next_v()
        fc.append(f"{v_cur}eq=brightness=0.008:contrast=1.035:saturation=1.065{vn}")
        v_cur = vn

    if opts.warmth != 0:
        w_val = opts.warmth / 250.0  # [-0.20 .. +0.20]
        vn = _next_v()
        fc.append(f"{v_cur}colorbalance=rs={w_val:.3f}:gs={w_val * 0.25:.3f}:bs={-w_val:.3f}{vn}")
        v_cur = vn

    if opts.sharpness > 0:
        amt = round(opts.sharpness / 50.0, 2)
        vn = _next_v()
        fc.append(f"{v_cur}unsharp=5:5:{amt}:5:5:0.0{vn}")
        v_cur = vn

    if opts.vignette:
        vn = _next_v()
        fc.append(f"{v_cur}vignette=PI/4.5{vn}")
        v_cur = vn

    # 5. Overlay all draggable Logo / Image Layers in exact visual coordinate space (supports rotation & timed display!)
    for inp_idx, lyr in logo_input_indices:
        lw = max(24, int(round(cur_w * lyr.scale_pct / 100.0)))
        px = max(0, min(cur_w - 8, int(round(lyr.x * cur_w))))
        py = max(0, min(cur_h - 8, int(round(lyr.y * cur_h))))
        v_lg = _next_v()
        vn = _next_v()
        rot_part = ""
        if abs(int(lyr.rotate_deg)) >= 1:
            l_rad = float(lyr.rotate_deg) * math.pi / 180.0
            rot_part = f",rotate={l_rad:.5f}:c=none:ow='rotw({l_rad:.5f})':oh='roth({l_rad:.5f})'"
        enable_part = ""
        if lyr.end_sec > lyr.start_sec + 0.05:
            enable_part = f":enable='between(t,{lyr.start_sec:.2f},{lyr.end_sec:.2f})'"
        fc.append(
            f"[{inp_idx}:v]scale={lw}:-1,format=rgba,"
            f"colorchannelmixer=aa={lyr.opacity:.2f}{rot_part}{v_lg};"
            f"{v_cur}{v_lg}overlay={px}:{py}:format=auto{enable_part},format=yuv420p{vn}"
        )
        v_cur = vn

    # 6. Top / Bottom percentage crop
    if opts.crop_top_pct > 0 or opts.crop_bottom_pct > 0:
        keep_frac = max(0.40, 1.0 - (opts.crop_top_pct + opts.crop_bottom_pct) / 100.0)
        top_y = int(round(cur_h * opts.crop_top_pct / 100.0))
        new_h = max(64, int(round(cur_h * keep_frac)) // 2 * 2)
        vn = _next_v()
        fc.append(f"{v_cur}crop={cur_w}:{new_h}:0:{top_y}{vn}")
        v_cur = vn
        cur_h = new_h

    # 7. Multi-Aspect Ratio (TikTok/FB/YT), Auto-Squeeze Fit & YouTube Shrunk-Video Surround Frame Studio!
    plan = build_frame_layout_and_assets(
        work_dir=work_dir,
        src_w=cur_w,
        src_h=cur_h,
        aspect_mode=opts.aspect_mode,
        aspect_fit_mode=opts.aspect_fit_mode,
        output_res=opts.output_res,
        custom_w=opts.custom_width,
        custom_h=opts.custom_height,
        video_scale_pct=opts.video_scale_pct,
        video_pos_mode=opts.video_pos_mode,
        frame_style=opts.frame_style,
        corner_radius=opts.corner_radius,
        border_style=opts.border_style,
        shadow_strength=opts.shadow_strength,
        frame_top_text=opts.frame_top_text,
        frame_bottom_text=opts.frame_bottom_text,
        custom_bg_image=bg_image,
        viral_frame_preset=opts.viral_frame_preset,
        frame_badge_text=opts.frame_badge_text,
        frame_bar_color=opts.frame_bar_color,
        frame_accent_color=opts.frame_accent_color,
        frame_text_color=opts.frame_text_color,
        frame_border_color=opts.frame_border_color,
        frame_font_family=opts.frame_font_family,
        frame_bg_style=opts.frame_bg_style,
        frame_bar_size_pct=opts.frame_bar_size_pct,
        frame_font_scale_pct=opts.frame_font_scale_pct,
        frame_stroke_px=opts.frame_stroke_px,
        frame_border_px=opts.frame_border_px,
    )

    def _fit_scale_chain(in_lbl: str, tw: int, th: int) -> str:
        if plan.fit_mode == "crop_fill":
            return f"{in_lbl}scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,crop={tw}:{th},setsar=1"
        return f"{in_lbl}scale={tw}:{th}:flags=lanczos,setsar=1"

    if plan.needs_framing:
        if (
            plan.vid_w == plan.out_w
            and plan.vid_h == plan.out_h
            and plan.overlay_png is None
            and plan.mask_png is None
        ):
            vn = _next_v()
            fc.append(f"{_fit_scale_chain(v_cur, plan.out_w, plan.out_h)}{vn}")
            v_cur = vn
            cur_w, cur_h = plan.out_w, plan.out_h
        else:
            backdrop_idx: Optional[int] = None
            mask_idx: Optional[int] = None
            overlay_idx: Optional[int] = None

            if plan.backdrop_png is not None:
                backdrop_idx = next_input_idx
                next_input_idx += 1
                extra_inputs += ["-i", str(plan.backdrop_png)]
            if plan.mask_png is not None:
                mask_idx = next_input_idx
                next_input_idx += 1
                extra_inputs += ["-i", str(plan.mask_png)]
            if plan.overlay_png is not None:
                overlay_idx = next_input_idx
                next_input_idx += 1
                extra_inputs += ["-i", str(plan.overlay_png)]

            if plan.is_motion_bg:
                va, vb, vbg = _next_v(), _next_v(), _next_v()
                bg_w = max(64, (plan.out_w // 12) // 2 * 2)
                bg_h = max(64, (plan.out_h // 12) // 2 * 2)
                if opts.frame_style == "yt_modern_glass":
                    tint_eq = "eq=brightness=0.05:saturation=1.10:contrast=0.92"
                    blur_p = "6:2"
                elif opts.frame_style == "split_3panel":
                    bg_w = max(128, (plan.out_w // 6) // 2 * 2)
                    bg_h = max(128, (plan.out_h // 6) // 2 * 2)
                    tint_eq = "eq=brightness=-0.12:saturation=1.18"
                    blur_p = "3:1"
                else:
                    tint_eq = "eq=brightness=-0.16:saturation=1.26"
                    blur_p = "6:2"
                fc.append(
                    f"{v_cur}split=2{va}{vb};"
                    f"{va}scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},"
                    f"boxblur={blur_p},scale={plan.out_w}:{plan.out_h}:flags=bilinear,{tint_eq}{vbg}"
                )
                v_bg_lbl = vbg
                v_vid_in = vb
            else:
                assert backdrop_idx is not None
                vbg = _next_v()
                fc.append(f"[{backdrop_idx}:v]loop=-1:size=1:start=0{vbg}")
                v_bg_lbl = vbg
                v_vid_in = v_cur

            if mask_idx is not None:
                vfg0, vms, vfg = _next_v(), _next_v(), _next_v()
                fc.append(
                    f"{_fit_scale_chain(v_vid_in, plan.vid_w, plan.vid_h)},format=rgba{vfg0};"
                    f"[{mask_idx}:v]format=gray,loop=-1:size=1:start=0{vms};"
                    f"{vfg0}{vms}alphamerge{vfg}"
                )
            else:
                vfg = _next_v()
                fc.append(f"{_fit_scale_chain(v_vid_in, plan.vid_w, plan.vid_h)}{vfg}")

            vcomp = _next_v()
            fc.append(f"{v_bg_lbl}{vfg}overlay={plan.vid_x}:{plan.vid_y}:shortest=1:format=auto{vcomp}")
            v_cur = vcomp

            if overlay_idx is not None:
                vn = _next_v()
                fc.append(f"{v_cur}[{overlay_idx}:v]overlay=0:0:eof_action=repeat:format=auto{vn}")
                v_cur = vn

            cur_w, cur_h = plan.out_w, plan.out_h

    # 8. Brand Text, Top Hook Banner, Bottom Ticker, Marquee & Karaoke Running Subtitles via Unicode ASS
    ass_file = _write_editor_overlay_ass(
        work_dir / "edit_overlay.ass",
        cur_w,
        cur_h,
        opts.brand_text,
        opts.top_hook_banner,
        opts.bottom_ticker_text,
        effective_srt_text,
        opts.sub_theme,
        opts.sub_font_size,
        opts.sub_position_pct,
        trimmed_dur,
        sub_animation_mode=opts.sub_animation_mode,
        sub_highlight_color=opts.sub_highlight_color,
        sub_uppercase=opts.sub_uppercase,
        scrolling_ticker_text=opts.scrolling_ticker_text,
        viral_frame_preset=opts.viral_frame_preset,
    )
    if ass_file is not None:
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_FILE.exists()
            else f"ass={ass_file.name}"
        )
        vn = _next_v()
        fc.append(f"{v_cur}{ass_expr}{vn}")
        v_cur = vn

    # 9. Playback Speed, Viral Retention Progress Bar & Smooth Fade-In / Fade-Out
    if abs(eff_speed - 1.0) > 0.015:
        pts = 1.0 / eff_speed
        vn = _next_v()
        fc.append(f"{v_cur}setpts={pts:.5f}*PTS{vn}")
        v_cur = vn

    if opts.viral_progress_bar and expected_out_dur > 1.5:
        bar_h = max(6, int(round(cur_h * 0.0055)))
        vpbar, vn = _next_v(), _next_v()
        fc.append(
            f"color=c=0xfacc15@0.94:s={cur_w}x{bar_h}:d={expected_out_dur:.3f}{vpbar};"
            f"{v_cur}{vpbar}overlay=x='-W+W*t/{expected_out_dur:.3f}':y=H-{bar_h}:shortest=1{vn}"
        )
        v_cur = vn

    if opts.fade_in_out and expected_out_dur > 2.0:
        fd_dur = min(0.8, expected_out_dur * 0.15)
        fo_st = max(0.2, expected_out_dur - fd_dur)
        vn = _next_v()
        fc.append(f"{v_cur}fade=t=in:st=0:d={fd_dur:.2f},fade=t=out:st={fo_st:.2f}:d={fd_dur:.2f}{vn}")
        v_cur = vn

    fc.append(f"{v_cur}scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p[vfinal]")

    # 10. Audio Mixing / Vocal Removal / Anti-Copyright Shield / Loudnorm
    has_out_audio = False
    if stripped_orig_idx is not None:
        orig_a_lbl = f"[{stripped_orig_idx}:a]"
    elif protected_audio_idx is not None:
        orig_a_lbl = f"[{protected_audio_idx}:a]"
    else:
        orig_a_lbl = "[0:a]"
    anti_cid_af = ",asetrate=44100*1.021,aresample=44100,atempo=0.97943,extrastereo=m=1.14" if opts.anti_copyright_shield else ""
    a_tail = ",loudnorm=I=-15:TP=-1.5:LRA=11" if (opts.loudnorm or opts.anti_copyright_shield) else ""
    if opts.fade_in_out and expected_out_dur > 2.0:
        fd_d = min(0.8, expected_out_dur * 0.15)
        a_tail += f",afade=t=in:st=0:d={fd_d:.2f},afade=t=out:st={max(0.2, expected_out_dur - fd_d):.2f}:d={fd_d:.2f}"

    if opts.audio_mode == "mute":
        has_out_audio = False
    elif opts.audio_mode == "replace_music" and bgm_input_idx is not None:
        fc.append(f"[{bgm_input_idx}:a]volume={opts.bgm_vol:.2f}{a_tail}[afinal]")
        has_out_audio = True
    elif opts.audio_mode == "mix_music" and bgm_input_idx is not None and has_orig_audio:
        if abs(eff_speed - 1.0) > 0.015:
            fc.append(f"{orig_a_lbl}atempo={eff_speed:.4f}{anti_cid_af},volume={opts.orig_audio_vol:.2f}[ao]")
        else:
            fc.append(f"{orig_a_lbl}volume={opts.orig_audio_vol:.2f}{anti_cid_af}[ao]")
        fc.append(f"[{bgm_input_idx}:a]volume={opts.bgm_vol:.2f}[abgm]")
        fc.append(f"[ao][abgm]amix=inputs=2:duration=first:dropout_transition=2{a_tail}[afinal]")
        has_out_audio = True
    elif bgm_input_idx is not None and not has_orig_audio:
        fc.append(f"[{bgm_input_idx}:a]volume={opts.bgm_vol:.2f}{a_tail}[afinal]")
        has_out_audio = True
    elif has_orig_audio:
        if abs(eff_speed - 1.0) > 0.015:
            fc.append(f"{orig_a_lbl}atempo={eff_speed:.4f}{anti_cid_af},volume={opts.orig_audio_vol:.2f}{a_tail}[afinal]")
        else:
            fc.append(f"{orig_a_lbl}volume={opts.orig_audio_vol:.2f}{anti_cid_af}{a_tail}[afinal]")
        has_out_audio = True

    encoders = ["h264_videotoolbox", "libx264"] if ffmpeg_has_encoder("h264_videotoolbox") else ["libx264"]
    last_err = ""
    for enc in encoders:
        cmd = [
            ffmpeg,
            "-y",
            "-threads",
            "0",
            *trim_args_in,
            "-i",
            str(input_video),
            *extra_inputs,
            "-filter_complex",
            ";".join(fc),
            "-map",
            "[vfinal]",
            "-map_metadata",
            "-1",
        ]
        if has_out_audio:
            cmd += ["-map", "[afinal]", "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-an"]

        if expected_out_dur > 0:
            cmd += ["-t", f"{expected_out_dur:.3f}"]

        cmd += ["-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if enc == "h264_videotoolbox":
            cmd += ["-realtime", "false", "-allow_sw", "1", "-q:v", "72"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "19"]
        cmd += ["-movflags", "+faststart", str(out_mp4)]

        try:
            run_ffmpeg_with_progress(
                cmd,
                expected_out_dur,
                progress_cb,
                cwd=str(work_dir),
                stage_prefix="Đang xuất video đã Edit",
                cancel_event=cancel_event,
            )
            if out_mp4.exists() and out_mp4.stat().st_size > 1024:
                return out_mp4
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise
            last_err = str(exc)
            out_mp4.unlink(missing_ok=True)

    raise RuntimeError(f"Lỗi chỉnh sửa video:\n{last_err}")


class VideoEditorManager:
    def __init__(self) -> None:
        self.jobs: dict[str, EditJobStatus] = {}
        self.cancel_events: dict[str, threading.Event] = {}
        self._load_existing()

    def _save(self, job: EditJobStatus) -> None:
        wdir = EDITS_DIR / job.edit_id
        wdir.mkdir(parents=True, exist_ok=True)
        (wdir / "edit.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing(self) -> None:
        for d in sorted(EDITS_DIR.iterdir(), reverse=True)[:25]:
            if not d.is_dir() or d.name.startswith("prep_"):
                continue
            jf = d / "edit.json"
            if jf.exists():
                try:
                    j = EditJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                    if j.status in ("queued", "running"):
                        j.status = "failed"
                        j.error = "Tiến trình bị gián đoạn khi khởi động lại máy chủ."
                    self.jobs[j.edit_id] = j
                except Exception:
                    continue

    def get_job(self, edit_id: str) -> Optional[EditJobStatus]:
        return self.jobs.get(edit_id)

    def list_jobs(self) -> list[EditJobStatus]:
        return sorted(self.jobs.values(), key=lambda x: x.edit_id, reverse=True)[:25]

    def cancel_job(self, edit_id: str) -> Optional[EditJobStatus]:
        ev = self.cancel_events.get(edit_id)
        if ev:
            ev.set()
        job = self.jobs.get(edit_id)
        if job and job.status in ("queued", "running"):
            job.status = "canceled"
            job.message = "⏹️ Đã huỷ xuất video — bạn có thể chỉnh lại và xuất mới ngay!"
            self._save(job)
        return job

    def start_edit(
        self,
        source_video: Path,
        opts: VideoEditOptions,
        logo_path: Optional[Path] = None,
        bgm_path: Optional[Path] = None,
        bg_image_path: Optional[Path] = None,
    ) -> EditJobStatus:
        edit_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
        wdir = EDITS_DIR / edit_id
        wdir.mkdir(parents=True, exist_ok=True)

        cancel_ev = threading.Event()
        self.cancel_events[edit_id] = cancel_ev

        job = EditJobStatus(
            edit_id=edit_id,
            status="running",
            progress=2,
            message="Đang thiết kế khung viền và chuẩn bị xử lý video...",
            title=opts.title or source_video.stem,
            source_video_path=str(source_video),
        )
        self.jobs[edit_id] = job
        self._save(job)
        asyncio.create_task(self._run(edit_id, wdir, source_video, opts, logo_path, bgm_path, bg_image_path, cancel_ev))
        return job

    async def _run(
        self,
        edit_id: str,
        wdir: Path,
        source_video: Path,
        opts: VideoEditOptions,
        logo_path: Optional[Path],
        bgm_path: Optional[Path],
        bg_image_path: Optional[Path],
        cancel_ev: threading.Event,
    ) -> None:
        job = self.jobs[edit_id]

        def _prog(pct: int, msg: str) -> None:
            if job.status == "canceled":
                return
            job.progress = max(2, min(99, pct))
            job.message = msg
            self._save(job)

        try:
            out_mp4 = await asyncio.to_thread(
                process_video_edit, source_video, wdir, opts, logo_path, bgm_path, _prog, cancel_ev, bg_image_path
            )
            if cancel_ev.is_set():
                return
            saved_disk = await asyncio.to_thread(save_to_output_folder, out_mp4, "edited", job.title)
            if cancel_ev.is_set():
                return

            # Persist companion .SRT & clean-source orientation lock so future Rotate/Flip NEVER mirrors subtitles!
            active_srt = wdir / "active_subtitles.srt"
            saved_srt_disk: Optional[Path] = None
            if active_srt.is_file():
                try:
                    saved_srt_disk = await asyncio.to_thread(save_to_output_folder, active_srt, "edited", saved_disk.stem)
                except Exception:
                    saved_srt_disk = active_srt

                prev_b = await asyncio.to_thread(resolve_protected_subtitle_bundle, source_video)
                base_clean_v = prev_b.get("clean_video") or source_video
                base_clean_a = prev_b.get("clean_audio")
                tf_chain = list(prev_b.get("prior_transforms") or [])
                if opts.rotate != 0 or opts.mirror_flip or opts.vertical_flip:
                    tf_chain.append(
                        {
                            "rotate": int(opts.rotate),
                            "hflip": bool(opts.mirror_flip),
                            "vflip": bool(opts.vertical_flip),
                        }
                    )
                mirror = await asyncio.to_thread(find_finished_copy, saved_disk)
                for target in (saved_disk, mirror):
                    if target:
                        await asyncio.to_thread(
                            register_protected_subtitle_bundle, target, base_clean_v, saved_srt_disk, base_clean_a, tf_chain,
                        )

            if cancel_ev.is_set():
                return
            ts_q = int(time.time())
            job.output_url = f"/api/editor/{edit_id}/edited.mp4?v={ts_q}"
            job.download_url = f"/api/editor/{edit_id}/edited.mp4?download=true"
            job.saved_disk_path = str(saved_disk)
            job.status = "completed"
            job.progress = 100
            job.message = f"100% — Đã xuất xong & lưu vào thư mục: {saved_disk.name}"
            self._save(job)
        except Exception as exc:
            if cancel_ev.is_set() or job.status == "canceled":
                job.status = "canceled"
                job.message = "⏹️ Đã huỷ xuất video theo yêu cầu."
            else:
                job.status = "failed"
                job.error = str(exc)
                job.message = f"Lỗi: {exc}"
            self._save(job)
        finally:
            self.cancel_events.pop(edit_id, None)


editor_manager = VideoEditorManager()
