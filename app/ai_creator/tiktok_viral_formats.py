"""
Viral Vietnamese TikTok Format & Conversion Overlay Engine (v10.0).

Modeled directly on live viral Vietnamese TikTok videos researched across two top-converting categories:
  1. TikTok Shop Fashion Dance & Outfit Transformation:
     - `beat_drop_transform` (@linh_linh2208 221.5K likes): Casual homewear pre-drop groove -> optical flash + bass-zoom beat-drop -> glam shop outfit walk-in & multi-pose 60fps dance!
     - `split_50_50_compare` (@milkcute1511): Simultaneous side-by-side 50/50 60fps moving comparison (Before vs After / Set 1 vs Set 2) with center seam debate pill!
     - `tryon_set1_set2_haul` (@dauiudau0603): Multi-outfit try-on haul with CapCut outlined bubble badges (`Set 1`, `Set 2`, `Set 3`) + 4-point star sparkles!
     - TikTok Shop conversion pills (@dieutrinh_1407 58.4K likes, @tieu_ny 70K likes): 2-line rounded white + bright-yellow pain-point & model height/weight/size badge (`Mẫu 1m60 - 47kg • Size S`), or viral `❌ / ✅` meme comparison pill.

  2. Vietnamese Daily Cooking & Lunchbox Vlogs:
     - `morning_5am_clock` (@lamdauhalong 270K likes & @trangthichvaobep): Dynamic advancing outlined morning clock (`05:15 sáng` -> `05:48 sáng`) + pink rounded series pill!
     - `reverse_hook_tasting` (@chou.iu 937.2K likes, 202K saves): 1.6s mouthwatering first-bite / finished-dish reverse-hook teaser at `0:00` before whip-cutting to Step 1 prep!
     - `bento_labels_d42` (@em.cm.i.lm 39% save ratio): `"15 phút có"` yellow highlighter pill + `"D42"` day counter + floating bento compartment dish callout tags!
     - `cottagecore_minivlog` (@vuoncotho 26.4K likes): Pastel-yellow dark-brown-outlined `"Mini vlog"` bubble title with 4-point white star sparkles `✦` & poetic subtitle!
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import ensure_ffmpeg
from .limb_kinematics import get_cached_human_rig, render_articulated_human_frame
from .video_engines import _fit_cover, ffmpeg_has_videotoolbox


def _clean_pil_text(txt: str) -> str:
    """Strips color emoji codepoints unsupported by TTF vector fonts so Pillow never renders tofu `□` boxes."""
    out = "".join(
        ch for ch in (txt or "")
        if ord(ch) < 0x2500 or ch in ("•", "—", "–", "“", "”", "’", "…")
    )
    return " ".join(out.split()).strip()


def _load_vn_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/Library/Fonts/Arial Unicode.ttf",
            "/System/Library/Fonts/HelveticaNeue.ttc",
        ]
        if bold
        else [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/Library/Fonts/Arial Unicode.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, max(16, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_four_point_sparkle(dr: ImageDraw.ImageDraw, cx: int, cy: int, r_outer: int, fill=(255, 255, 255, 248)) -> None:
    """Draws the crisp 4-point CapCut/TikTok star sparkle `✦` seen in @vuoncotho & @dauiudau0603."""
    r_in = max(2, int(r_outer * 0.24))
    pts = [
        (cx, cy - r_outer),
        (cx + r_in, cy - r_in),
        (cx + r_outer, cy),
        (cx + r_in, cy + r_in),
        (cx, cy + r_outer),
        (cx - r_in, cy + r_in),
        (cx - r_outer, cy),
        (cx - r_in, cy - r_in),
    ]
    dr.polygon(pts, fill=fill)


def _draw_outlined_text(
    dr: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
    stroke_w: int = 4,
) -> None:
    try:
        dr.text(xy, text, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=outline)
    except TypeError:
        x0, y0 = xy
        for ox in range(-stroke_w, stroke_w + 1, max(1, stroke_w // 2)):
            for oy in range(-stroke_w, stroke_w + 1, max(1, stroke_w // 2)):
                if ox or oy:
                    dr.text((x0 + ox, y0 + oy), text, font=font, fill=outline)
        dr.text(xy, text, font=font, fill=fill)


# ==============================================================================
# 1. TIKTOK SHOP FASHION CONVERSION OVERLAYS (RGBA PNG / NUMPY LAYER)
# ==============================================================================
def make_fashion_conversion_overlay_rgba(
    width: int,
    height: int,
    pill_style: str = "none",
    hook_text: str = "",
    size_badge_text: str = "",
    set_label: str = "",
) -> Optional[np.ndarray]:
    """
    Creates a crisp transparent RGBA overlay matching viral Vietnamese TikTok Shop clothing videos:
      - `pain_point_yellow`: 2-tier rounded White + Bright-Yellow pill (`Che bắp tay • Tôn eo` + `Mẫu 1m60 - 47kg • Size S`)
      - `meme_vs_check`: 2-row `Mẫu nhảy đu trend ❌` / `Mẫu nhảy bán quần áo xinh xỉu ✅`
      - `comic_set_sparkle`: Outlined CapCut pop bubble (`✨ Set 1` / `✨ Set 2`) with 4-point sparkles
    """
    style = (pill_style or "none").strip().lower()
    if style == "none" and not set_label:
        return None

    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)

    if style == "pain_point_yellow":
        line1 = _clean_pil_text(hook_text) or "Che bắp tay • Tôn vòng eo • Lên form cực xinh"
        line2 = _clean_pil_text(size_badge_text) or "Mẫu 1m60 - 47kg (Mặc Size S) • Sẵn giỏ hàng"
        f1 = _load_vn_font(int(width * 0.033), bold=True)
        f2 = _load_vn_font(int(width * 0.031), bold=True)

        b1 = dr.textbbox((0, 0), line1, font=f1)
        w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
        px1, py1 = int(width * 0.032), int(height * 0.008)
        x1_0 = max(20, (width - (w1 + px1 * 2)) // 2)
        y1_0 = int(height * 0.068)
        x1_1 = min(width - 20, x1_0 + w1 + px1 * 2)
        y1_1 = y1_0 + h1 + py1 * 2

        # Soft drop shadow + crisp white rounded top pill + vector sparkles
        dr.rounded_rectangle((x1_0 + 3, y1_0 + 5, x1_1 + 3, y1_1 + 5), radius=24, fill=(0, 0, 0, 110))
        dr.rounded_rectangle((x1_0, y1_0, x1_1, y1_1), radius=24, fill=(255, 255, 255, 246), outline=(244, 63, 94, 220), width=3)
        dr.text(((width - w1) // 2, y1_0 + py1 - b1[1]), line1, font=f1, fill=(17, 24, 39, 255))
        _draw_four_point_sparkle(dr, max(16, x1_0 - 16), (y1_0 + y1_1) // 2, 13, fill=(254, 240, 138, 250))
        _draw_four_point_sparkle(dr, min(width - 16, x1_1 + 16), (y1_0 + y1_1) // 2, 13, fill=(254, 240, 138, 250))

        # Bright yellow conversion badge pill tucked right below
        b2 = dr.textbbox((0, 0), line2, font=f2)
        w2, h2 = b2[2] - b2[0], b2[3] - b2[1]
        px2, py2 = int(width * 0.028), int(height * 0.007)
        x2_0 = max(24, (width - (w2 + px2 * 2)) // 2)
        y2_0 = y1_1 + 8
        x2_1 = min(width - 24, x2_0 + w2 + px2 * 2)
        y2_1 = y2_0 + h2 + py2 * 2
        dr.rounded_rectangle((x2_0 + 2, y2_0 + 4, x2_1 + 2, y2_1 + 4), radius=20, fill=(0, 0, 0, 115))
        dr.rounded_rectangle((x2_0, y2_0, x2_1, y2_1), radius=20, fill=(250, 204, 21, 248), outline=(17, 24, 39, 240), width=3)
        dr.text(((width - w2) // 2, y2_0 + py2 - b2[1]), line2, font=f2, fill=(17, 24, 39, 255))

    elif style == "meme_vs_check":
        r1 = "Mẫu nhảy đu trend"
        r2 = _clean_pil_text(hook_text) or "Mẫu nhảy bán quần áo xinh xỉu"
        f_m = _load_vn_font(int(width * 0.033), bold=True)
        for idx_r, (txt_r, bg_c, fg_c, bd_c, is_ok) in enumerate([
            (r1, (15, 23, 42, 228), (248, 250, 252, 248), (248, 113, 113, 220), False),
            (r2, (254, 240, 138, 248), (17, 24, 39, 255), (16, 185, 129, 245), True),
        ]):
            bb = dr.textbbox((0, 0), txt_r, font=f_m)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            icon_w = 36
            px, py = 24, 12
            tot_w = tw + icon_w + px * 2
            x0 = max(22, (width - tot_w) // 2)
            y0 = int(height * 0.068) + idx_r * (th + py * 2 + 10)
            y1 = y0 + th + py * 2
            dr.rounded_rectangle((x0, y0, x0 + tot_w, y1), radius=22, fill=bg_c, outline=bd_c, width=3)
            dr.text((x0 + px, y0 + py - bb[1]), txt_r, font=f_m, fill=fg_c)
            icx = x0 + px + tw + 20
            icy = (y0 + y1) // 2
            if is_ok:
                dr.ellipse((icx - 13, icy - 13, icx + 13, icy + 13), fill=(16, 185, 129, 255))
                dr.line([(icx - 6, icy), (icx - 1, icy + 5), (icx + 7, icy - 6)], fill=(255, 255, 255, 255), width=3)
            else:
                dr.ellipse((icx - 13, icy - 13, icx + 13, icy + 13), fill=(239, 68, 68, 255))
                dr.line([(icx - 5, icy - 5), (icx + 5, icy + 5)], fill=(255, 255, 255, 255), width=3)
                dr.line([(icx - 5, icy + 5), (icx + 5, icy - 5)], fill=(255, 255, 255, 255), width=3)

    if style == "comic_set_sparkle" or set_label:
        lbl = _clean_pil_text(set_label or hook_text) or "Set 1"
        f_s = _load_vn_font(int(width * 0.048), bold=True)
        bb = dr.textbbox((0, 0), lbl, font=f_s)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        cx = width // 2
        cy = int(height * 0.115)
        px, py = 34, 16
        dr.rounded_rectangle(
            (cx - tw // 2 - px + 4, cy - th // 2 - py + 5, cx + tw // 2 + px + 4, cy + th // 2 + py + 5),
            radius=32, fill=(24, 24, 27, 220),
        )
        dr.rounded_rectangle(
            (cx - tw // 2 - px, cy - th // 2 - py, cx + tw // 2 + px, cy + th // 2 + py),
            radius=32, fill=(254, 249, 195, 246), outline=(24, 24, 27, 255), width=4,
        )
        _draw_outlined_text(
            dr, (cx - tw // 2, cy - th // 2 - bb[1]), lbl, f_s,
            fill=(244, 63, 94, 255), outline=(255, 255, 255, 255), stroke_w=3,
        )
        _draw_four_point_sparkle(dr, cx - tw // 2 - px - 22, cy - 18, 18)
        _draw_four_point_sparkle(dr, cx + tw // 2 + px + 22, cy + 12, 16)
        _draw_four_point_sparkle(dr, cx + tw // 2 + px + 8, cy - 26, 11)

    return np.asarray(ov, dtype=np.uint8)


def _alpha_composite_rgba_over_rgb(rgb: np.ndarray, ov_rgba: Optional[np.ndarray]) -> np.ndarray:
    if ov_rgba is None:
        return rgb
    a16 = ov_rgba[:, :, 3:4].astype(np.uint16)
    return ((ov_rgba[:, :, :3].astype(np.uint16) * a16 + rgb.astype(np.uint16) * (255 - a16) + 127) // 255).astype(np.uint8)


# ==============================================================================
# 2. BEAT-DROP OUTFIT TRANSFORMATION & 50/50 SPLIT-SCREEN 60FPS RENDERERS
# ==============================================================================
def render_beat_drop_transformation_video(
    before_pose_path: Path,
    after_pose_paths: list[Path],
    music_wav: Path,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int = 60,
    bpm: float = 132.0,
    pill_style: str = "pain_point_yellow",
    hook_text: str = "",
    size_badge_text: str = "",
    shop_safe_audio: bool = True,
) -> Path:
    """
    Renders the iconic 220K-like Vietnamese TikTok Outfit Transformation (`Biến Hình Đập Nhịp Beat-Drop`):
      - Phase 1 (0 .. ~32% duration, snapped to beat): Casual everyday homewear (`before_pose_path`) swaying & clapping to build anticipation!
      - Beat-Drop Impact (`t_drop`): Optical white flash + bass-punch 1.13x zoom snap!
      - Phase 2 (`t_drop` .. end): Instant transformation into the Glam Shop Outfit (`after_pose_paths`), walking in & dancing across poses at 60fps with optional TikTok Shop conversion pill!
    """
    ffmpeg, ffprobe = ensure_ffmpeg()
    pr = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(music_wav)],
        capture_output=True, text=True,
    )
    try:
        total_dur = max(5.0, float((pr.stdout or "").strip()))
    except Exception:
        total_dur = 10.0

    beat_sec = 60.0 / max(85.0, min(175.0, bpm))
    # Snap beat drop cleanly onto 6th or 8th beat (~2.6s - 3.4s)
    drop_beats = 6 if total_dur <= 11.0 else 8
    t_drop = min(total_dur * 0.42, max(2.2, drop_beats * beat_sec))

    rig_before = get_cached_human_rig(before_pose_path, width, height)
    rigs_after = [r for r in (get_cached_human_rig(p, width, height) for p in after_pose_paths if p.exists()) if r is not None]
    if not rigs_after and rig_before is not None:
        rigs_after = [rig_before]

    ov_before = make_fashion_conversion_overlay_rgba(
        width, height, "comic_set_sparkle", hook_text="Ở nhà giản dị 🏠...", set_label="Trước khi lên đồ ⏳"
    )
    ov_after = make_fashion_conversion_overlay_rgba(
        width, height,
        pill_style if pill_style != "none" else "pain_point_yellow",
        hook_text=hook_text or "Biến hình lên đồ đi cháy phố ✨",
        size_badge_text=size_badge_text or "Mẫu 1m60 - 47kg (Mặc Size S) • Sẵn giỏ hàng 🛒",
    )

    raw_vis = out_mp4.with_name("trans_vis_only.mp4")
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    cmd = [
        ffmpeg, "-y", "-nostats", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
    ]
    cmd += ["-q:v", "74"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "18"]
    cmd.append(str(raw_vis))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    total_frames = max(30, int(round(total_dur * fps)))
    drop_frame = int(round(t_drop * fps))
    pose_hold_frames = max(30, int(round(beat_sec * 2.0 * fps)))

    fallback_before = np.asarray(_fit_cover(Image.open(before_pose_path), width, height), dtype=np.uint8)
    fallback_after = np.asarray(_fit_cover(Image.open(after_pose_paths[0]), width, height), dtype=np.uint8)

    for f_idx in range(total_frames):
        t_sec = f_idx / float(fps)
        cam_dx = (width * 0.0045) * math.sin(2.0 * math.pi * 0.85 * t_sec)
        cam_dy = (height * 0.0030) * math.cos(2.0 * math.pi * 0.92 * t_sec)

        if f_idx < drop_frame:
            if rig_before is not None:
                comp = render_articulated_human_frame(
                    rig_before, width, height, t_sec, bpm=bpm * 0.92, style="dance_uon_eo_mua_tay", cam_dx=cam_dx, cam_dy=cam_dy
                )
            else:
                comp = fallback_before.copy()
            # Pre-drop zoom anticipation in last 8 frames before beat drop
            rem = drop_frame - f_idx
            if rem <= 8:
                z = 1.0 + 0.06 * ((9 - rem) / 8.0)
                cw, ch = int(width / z), int(height / z)
                x0, y0 = (width - cw) // 2, (height - ch) // 2
                comp = cv2.resize(comp[y0:y0 + ch, x0:x0 + cw], (width, height), interpolation=cv2.INTER_LINEAR)
            comp = _alpha_composite_rgba_over_rgb(comp, ov_before)
        else:
            after_f = f_idx - drop_frame
            p_idx = (after_f // pose_hold_frames) % max(1, len(rigs_after))
            if rigs_after:
                comp = render_articulated_human_frame(
                    rigs_after[p_idx], width, height, t_sec, bpm=bpm, style="dance_soi_dong", cam_dx=cam_dx, cam_dy=cam_dy
                )
            else:
                comp = fallback_after.copy()

            # Beat-drop bass zoom punch + optical flash decay over first 7 frames!
            if after_f < 7:
                u_d = after_f / 7.0
                z = 1.0 + 0.11 * ((1.0 - u_d) ** 2)
                cw, ch = int(width / z), int(height / z)
                x0, y0 = (width - cw) // 2, (height - ch) // 2
                comp = cv2.resize(comp[y0:y0 + ch, x0:x0 + cw], (width, height), interpolation=cv2.INTER_LINEAR)
                flash = int(195 * ((1.0 - u_d) ** 2.2))
                if flash > 4:
                    comp = np.clip(comp.astype(np.uint16) + flash, 0, 255).astype(np.uint8)
            elif after_f % pose_hold_frames == 0:
                # Crisp 1-frame beat-whip shutter snap between glam poses
                M_w = np.float32([[1.0, 0.0, int(width * 0.011)], [0.0, 1.0, 0.0]])
                comp = cv2.addWeighted(comp, 0.65, cv2.warpAffine(comp, M_w, (width, height), borderMode=cv2.BORDER_REPLICATE), 0.35, 0.0)

            comp = _alpha_composite_rgba_over_rgb(comp, ov_after)

        proc.stdin.write(comp.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Lỗi xuất video biến hình Beat-Drop: {err[-240:]}")

    a_filter = (
        "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96"
        if shop_safe_audio
        else "aresample=44100"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(raw_vis), "-t", f"{total_dur:.3f}", "-i", str(music_wav),
            "-filter_complex", f"[1:a]{a_filter}[aout]",
            "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
        ],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    raw_vis.unlink(missing_ok=True)
    return out_mp4


def render_split_50_50_compare_video(
    left_pose_path: Path,
    right_pose_path: Path,
    music_wav: Path,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int = 60,
    bpm: float = 128.0,
    debate_title: str = "",
    size_badge_text: str = "",
    shop_safe_audio: bool = True,
) -> Path:
    """
    Renders the viral 50/50 Vertical Split-Screen Comparison (`@milkcute1511` style):
    Left half (Before / Set 1) vs Right half (After / Set 2), BOTH articulating live at 60fps
    with a crisp center seam divider and rounded debate pill straddling the center!
    """
    ffmpeg, ffprobe = ensure_ffmpeg()
    pr = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(music_wav)],
        capture_output=True, text=True,
    )
    try:
        total_dur = max(5.0, float((pr.stdout or "").strip()))
    except Exception:
        total_dur = 10.0

    half_w = width // 2
    rig_l = get_cached_human_rig(left_pose_path, width, height)
    rig_r = get_cached_human_rig(right_pose_path, width, height)

    # Pre-render static 50/50 split UI overlay (center seam + top Left/Right badges + center debate pill)
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    dr.line([(half_w, 0), (half_w, height)], fill=(255, 255, 255, 235), width=5)

    f_tag = _load_vn_font(int(width * 0.030), bold=True)
    for lx, lbl, bg_c in [
        (half_w // 2, "Ở nhà giản dị", (15, 23, 42, 215)),
        (half_w + half_w // 2, "Lên đồ Shop", (225, 29, 72, 235)),
    ]:
        bb = dr.textbbox((0, 0), lbl, font=f_tag)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        dr.rounded_rectangle((lx - tw // 2 - 18, int(height * 0.055), lx + tw // 2 + 18, int(height * 0.055) + th + 20), radius=18, fill=bg_c, outline=(255, 255, 255, 220), width=2)
        dr.text((lx - tw // 2, int(height * 0.055) + 10 - bb[1]), lbl, font=f_tag, fill=(255, 255, 255, 255))

    center_txt = _clean_pil_text(debate_title) or "Trước hay Sau hợp hơn mấy bà?"
    f_mid = _load_vn_font(int(width * 0.033), bold=True)
    bb_m = dr.textbbox((0, 0), center_txt, font=f_mid)
    mw, mh = bb_m[2] - bb_m[0], bb_m[3] - bb_m[1]
    my0 = int(height * 0.112)
    dr.rounded_rectangle(((width - mw) // 2 - 26, my0, (width + mw) // 2 + 26, my0 + mh + 24), radius=24, fill=(255, 255, 255, 248), outline=(236, 72, 153, 245), width=4)
    dr.text(((width - mw) // 2, my0 + 12 - bb_m[1]), center_txt, font=f_mid, fill=(17, 24, 39, 255))

    sb_clean = _clean_pil_text(size_badge_text)
    if sb_clean:
        f_sb = _load_vn_font(int(width * 0.028), bold=True)
        bb_s = dr.textbbox((0, 0), sb_clean, font=f_sb)
        sw, sh = bb_s[2] - bb_s[0], bb_s[3] - bb_s[1]
        sy0 = my0 + mh + 32
        dr.rounded_rectangle(((width - sw) // 2 - 20, sy0, (width + sw) // 2 + 20, sy0 + sh + 18), radius=18, fill=(250, 204, 21, 245), outline=(17, 24, 39, 240), width=3)
        dr.text(((width - sw) // 2, sy0 + 9 - bb_s[1]), sb_clean, font=f_sb, fill=(17, 24, 39, 255))

    ov_arr = np.asarray(ov, dtype=np.uint8)

    raw_vis = out_mp4.with_name("split50_vis_only.mp4")
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    cmd = [
        ffmpeg, "-y", "-nostats", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
    ]
    cmd += ["-q:v", "74"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "18"]
    cmd.append(str(raw_vis))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    total_frames = max(30, int(round(total_dur * fps)))
    fb_l = np.asarray(_fit_cover(Image.open(left_pose_path), width, height), dtype=np.uint8)
    fb_r = np.asarray(_fit_cover(Image.open(right_pose_path), width, height), dtype=np.uint8)
    x_crop0 = (width - half_w) // 2

    for f_idx in range(total_frames):
        t_sec = f_idx / float(fps)
        fr_l = render_articulated_human_frame(rig_l, width, height, t_sec, bpm=bpm, style="dance_uon_eo_mua_tay") if rig_l else fb_l
        fr_r = render_articulated_human_frame(rig_r, width, height, t_sec + 0.18, bpm=bpm, style="dance_soi_dong") if rig_r else fb_r

        comp = np.empty((height, width, 3), dtype=np.uint8)
        comp[:, :half_w] = fr_l[:, x_crop0:x_crop0 + half_w]
        comp[:, half_w:] = fr_r[:, x_crop0:x_crop0 + (width - half_w)]
        comp = _alpha_composite_rgba_over_rgb(comp, ov_arr)
        proc.stdin.write(comp.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Lỗi xuất video so kè 50/50: {err[-240:]}")

    a_filter = (
        "asetrate=44100*1.018,aresample=44100,atempo=0.9823,alimiter=limit=0.96"
        if shop_safe_audio
        else "aresample=44100"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(raw_vis), "-t", f"{total_dur:.3f}", "-i", str(music_wav),
            "-filter_complex", f"[1:a]{a_filter}[aout]",
            "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4),
        ],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    raw_vis.unlink(missing_ok=True)
    return out_mp4


# ==============================================================================
# 3. VIRAL TIKTOK COOKING VLOG OVERLAYS (5AM CLOCK, MINI VLOG, BENTO CALLOUTS)
# ==============================================================================
def make_cooking_tiktok_step_overlay_rgba(
    width: int,
    height: int,
    vlog_style: str,
    step_idx: int,
    total_steps: int,
    step_title_vi: str = "",
    dish_name_vi: str = "",
    is_overhead: bool = False,
    is_teaser_hook: bool = False,
) -> Optional[np.ndarray]:
    """
    Generates authentic per-step transparent RGBA overlays matching viral Vietnamese TikTok cooking vlogs:
      - `morning_5am_clock` (@lamdauhalong 270K likes & @trangthichvaobep): Advancing `05:15 sáng` -> `05:50 sáng` outlined clock + pink series pill
      - `cottagecore_minivlog` (@vuoncotho 26.4K likes): Pastel-yellow dark-brown-outlined `"Mini vlog"` bubble title + 4-point white sparkles `✦`
      - `bento_labels_d42` (@em.cm.i.lm 39% save ratio): `"⚡ 15 phút có"` yellow pill + `"D42"` counter + floating bento dish labels on overhead shots
      - `reverse_hook_tasting` (@chou.iu 937K likes): `"#1 Series Cơm Nhà"` recipe card on the 0:00 tasting teaser!
    """
    st = (vlog_style or "kim_anh_rec").strip().lower()
    if st == "kim_anh_rec" and not is_teaser_hook:
        return None

    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)

    if is_teaser_hook or (st == "reverse_hook_tasting" and step_idx == 0):
        f_big = _load_vn_font(int(width * 0.046), bold=True)
        f_sub = _load_vn_font(int(width * 0.032), bold=True)
        t1 = "#1 Series Cơm Nhà Đưa Cơm"
        t2 = (_clean_pil_text(dish_name_vi.split(",")[0]) if dish_name_vi else "Món ngon nóng hổi thơm nức mũi")[:42]
        b1 = dr.textbbox((0, 0), t1, font=f_big)
        w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
        y0 = int(height * 0.082)
        _draw_outlined_text(dr, ((width - w1) // 2, y0), t1, f_big, fill=(254, 240, 138, 255), outline=(24, 24, 27, 255), stroke_w=5)
        _draw_four_point_sparkle(dr, max(18, (width - w1) // 2 - 24), y0 + h1 // 2, 16)
        _draw_four_point_sparkle(dr, min(width - 18, (width + w1) // 2 + 24), y0 + h1 // 2, 16)
        b2 = dr.textbbox((0, 0), t2, font=f_sub)
        w2, h2 = b2[2] - b2[0], b2[3] - b2[1]
        dr.rounded_rectangle(((width - w2) // 2 - 22, y0 + h1 + 16, (width + w2) // 2 + 22, y0 + h1 + h2 + 38), radius=20, fill=(225, 29, 72, 236), outline=(255, 255, 255, 240), width=3)
        dr.text(((width - w2) // 2, y0 + h1 + 26 - b2[1]), t2, font=f_sub, fill=(255, 255, 255, 255))
        return np.asarray(ov, dtype=np.uint8)

    if st == "morning_5am_clock":
        # Clock advances realistically from 05:15 to 05:52 across cooking steps!
        mins = 15 + int(round((step_idx / max(1, total_steps - 1)) * 37))
        clk_txt = f"05 : {mins:02d} sáng"
        f_clk = _load_vn_font(int(width * 0.062), bold=True)
        bc = dr.textbbox((0, 0), clk_txt, font=f_clk)
        cw, ch = bc[2] - bc[0], bc[3] - bc[1]
        cy0 = int(height * 0.075)
        _draw_outlined_text(dr, ((width - cw) // 2, cy0), clk_txt, f_clk, fill=(255, 255, 255, 252), outline=(15, 23, 42, 250), stroke_w=5)

        if step_idx <= 1:
            pill_t = "Chuẩn bị cơm hộp cho chồng mang đi làm"
            f_p = _load_vn_font(int(width * 0.031), bold=True)
            bp = dr.textbbox((0, 0), pill_t, font=f_p)
            pw, ph = bp[2] - bp[0], bp[3] - bp[1]
            py0 = cy0 + ch + 18
            dr.rounded_rectangle(((width - pw) // 2 - 24, py0, (width + pw) // 2 + 24, py0 + ph + 22), radius=22, fill=(244, 63, 94, 238), outline=(255, 255, 255, 235), width=3)
            dr.text(((width - pw) // 2, py0 + 11 - bp[1]), pill_t, font=f_p, fill=(255, 255, 255, 255))
        return np.asarray(ov, dtype=np.uint8)

    if st == "cottagecore_minivlog":
        # Iconic @vuoncotho "Mini vlog" pastel-yellow bubble + dark-brown outline + 4-point white sparkles `✦` on opening scenes, subtle sparkle badge after
        if step_idx <= 1:
            f_mv = _load_vn_font(int(width * 0.088), bold=True)
            title_mv = "Mini vlog"
            bm = dr.textbbox((0, 0), title_mv, font=f_mv)
            mw, mh = bm[2] - bm[0], bm[3] - bm[1]
            mx0 = (width - mw) // 2
            my0 = int(height * 0.255)
            _draw_outlined_text(dr, (mx0, my0), title_mv, f_mv, fill=(253, 224, 71, 255), outline=(59, 31, 11, 255), stroke_w=8)
            _draw_four_point_sparkle(dr, mx0 - 34, my0 + 18, 24)
            _draw_four_point_sparkle(dr, mx0 + 44, my0 - 18, 17)
            _draw_four_point_sparkle(dr, mx0 + mw + 36, my0 + mh // 2, 26)
            _draw_four_point_sparkle(dr, mx0 + mw + 14, my0 + mh + 12, 13)

            sub_mv = f'"{step_title_vi or "Góc bếp nhỏ bình yên ngập nắng"}"'
            f_sm = _load_vn_font(int(width * 0.029), bold=True)
            bs = dr.textbbox((0, 0), sub_mv, font=f_sm)
            sw = bs[2] - bs[0]
            _draw_outlined_text(dr, ((width - sw) // 2, my0 + mh + 20), sub_mv, f_sm, fill=(255, 255, 255, 250), outline=(59, 31, 11, 240), stroke_w=3)
        else:
            f_sm = _load_vn_font(int(width * 0.030), bold=True)
            lbl = _clean_pil_text(step_title_vi)[:38]
            bs = dr.textbbox((0, 0), lbl, font=f_sm)
            sw, sh_s = bs[2] - bs[0], bs[3] - bs[1]
            sx0 = (width - sw) // 2
            sy0 = int(height * 0.075)
            _draw_outlined_text(dr, (sx0, sy0), lbl, f_sm, fill=(254, 249, 195, 245), outline=(59, 31, 11, 235), stroke_w=3)
            _draw_four_point_sparkle(dr, max(16, sx0 - 20), sy0 + sh_s // 2, 12)
        return np.asarray(ov, dtype=np.uint8)

    if st == "bento_labels_d42":
        f_top = _load_vn_font(int(width * 0.030), bold=True)
        # Top-left speed yellow highlighter pill + top-right D42 counter
        l_txt = "15 phút có cơm ngon"
        bl = dr.textbbox((0, 0), l_txt, font=f_top)
        lw, lh = bl[2] - bl[0], bl[3] - bl[1]
        dr.rounded_rectangle((34, int(height * 0.058), 34 + lw + 32, int(height * 0.058) + lh + 20), radius=18, fill=(250, 204, 21, 246), outline=(17, 24, 39, 245), width=3)
        dr.text((50, int(height * 0.058) + 10 - bl[1]), l_txt, font=f_top, fill=(17, 24, 39, 255))

        r_txt = "Ngày #42"
        br = dr.textbbox((0, 0), r_txt, font=f_top)
        rw, rh = br[2] - br[0], br[3] - br[1]
        rx0 = width - 34 - (rw + 32)
        dr.rounded_rectangle((rx0, int(height * 0.058), width - 34, int(height * 0.058) + rh + 20), radius=18, fill=(16, 185, 129, 238), outline=(255, 255, 255, 235), width=3)
        dr.text((rx0 + 16, int(height * 0.058) + 10 - br[1]), r_txt, font=f_top, fill=(255, 255, 255, 255))

        # Floating dish callout tags on overhead bento showcase!
        if is_overhead:
            parts = [p.strip() for p in (dish_name_vi or "").split(",") if p.strip()][:4]
            while len(parts) < 3:
                parts.extend(["Cơm trắng dẻo", "Gà áp chảo tiêu", "Canh ngọt thanh"])
            anchors = [
                (int(width * 0.24), int(height * 0.34)),
                (int(width * 0.72), int(height * 0.38)),
                (int(width * 0.26), int(height * 0.66)),
                (int(width * 0.72), int(height * 0.70)),
            ]
            f_call = _load_vn_font(int(width * 0.028), bold=True)
            for dish_lbl, (ax, ay) in zip(parts[:4], anchors):
                short_l = dish_lbl[:22]
                bd = dr.textbbox((0, 0), short_l, font=f_call)
                dw, dh = bd[2] - bd[0], bd[3] - bd[1]
                bx0 = max(24, min(width - dw - 48, ax - dw // 2 - 14))
                by0 = ay - dh // 2 - 9
                dr.rounded_rectangle((bx0, by0, bx0 + dw + 28, by0 + dh + 18), radius=16, fill=(255, 255, 255, 238), outline=(245, 158, 11, 240), width=3)
                dr.text((bx0 + 14, by0 + 9 - bd[1]), short_l, font=f_call, fill=(17, 24, 39, 255))
        return np.asarray(ov, dtype=np.uint8)

    return None
