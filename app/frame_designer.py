from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

MAC_UNICODE_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def _load_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in MAC_UNICODE_FONTS:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=max(12, size_px))
            except Exception:
                continue
    return ImageFont.load_default()


@dataclass
class FrameLayoutPlan:
    needs_framing: bool
    is_motion_bg: bool
    fit_mode: str
    out_w: int
    out_h: int
    vid_x: int
    vid_y: int
    vid_w: int
    vid_h: int
    corner_radius: int
    backdrop_png: Optional[Path] = None
    overlay_png: Optional[Path] = None
    mask_png: Optional[Path] = None


ASPECT_RATIOS_WH: dict[str, tuple[int, int]] = {
    "16:9": (16, 9),
    "16:9_blur": (16, 9),
    "fb_watch_16_9": (16, 9),
    "9:16": (9, 16),
    "9:16_blur": (9, 16),
    "tiktok_9_16": (9, 16),
    "fb_reels_9_16": (9, 16),
    "1:1": (1, 1),
    "1:1_blur": (1, 1),
    "fb_square_1_1": (1, 1),
    "4:5": (4, 5),
    "fb_feed_4_5": (4, 5),
    "2:3": (2, 3),
    "fb_ad_2_3": (2, 3),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "21:9": (21, 9),
}

RES_SHORT_SIDE: dict[str, int] = {
    "720p": 720,
    "1080p": 1080,
    "1440p": 1440,
    "2160p": 2160,
}


def compute_canvas_dimensions(
    in_w: int,
    in_h: int,
    aspect_mode: str,
    output_res: str = "auto",
    custom_w: int = 1920,
    custom_h: int = 1080,
) -> tuple[int, int]:
    """
    Computes exact even output dimensions (out_w, out_h) for any aspect ratio & resolution tier.
    """
    in_w = max(64, in_w // 2 * 2)
    in_h = max(64, in_h // 2 * 2)

    if aspect_mode == "custom":
        cw = max(256, min(3840, int(custom_w) // 2 * 2))
        ch = max(256, min(3840, int(custom_h) // 2 * 2))
        return cw, ch

    if aspect_mode == "original":
        if output_res == "auto" or output_res not in RES_SHORT_SIDE:
            return in_w, in_h
        target_short = RES_SHORT_SIDE[output_res]
        cur_short = min(in_w, in_h)
        scale = target_short / max(1, cur_short)
        ow = max(256, min(3840, int(round(in_w * scale)) // 2 * 2))
        oh = max(256, min(3840, int(round(in_h * scale)) // 2 * 2))
        return ow, oh

    ar_w, ar_h = ASPECT_RATIOS_WH.get(aspect_mode, (16, 9))
    target_short = RES_SHORT_SIDE.get(output_res, 1080)

    if aspect_mode == "21:9":
        # Ultrawide CinemaScope: 2560x1080 at 1080p, 1920x822 at 720p, 3840x1644 at 2160p
        if output_res == "720p":
            return 1920, 822
        if output_res == "2160p":
            return 3840, 1644
        return 2560, 1080

    if ar_w >= ar_h:
        oh = target_short
        ow = int(round(oh * ar_w / ar_h))
    else:
        ow = target_short
        oh = int(round(ow * ar_h / ar_w))

    # Clamp within 4K hardware encoder limits while preserving aspect
    if ow > 3840:
        oh = int(round(oh * (3840.0 / ow)))
        ow = 3840
    if oh > 3840:
        ow = int(round(ow * (3840.0 / oh)))
        oh = 3840

    return max(256, ow // 2 * 2), max(256, oh // 2 * 2)


def _render_studio_gradient_backdrop(w: int, h: int, style: str) -> Image.Image:
    """
    Vectorized NumPy 1080p/4K smooth luxury studio backdrop generator (<25ms, zero banding).
    """
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    rad = np.sqrt((xx - 0.5) ** 2 * 1.15 + (yy - 0.48) ** 2 * 1.15)
    glow = np.clip(1.0 - rad * 1.28, 0.0, 1.0) ** 1.6

    palettes = {
        "yt_cinema_gold": ((14, 17, 26), (34, 28, 22), (82, 62, 28)),
        "yt_news_studio": ((10, 18, 36), (16, 36, 68), (28, 78, 138)),
        "yt_cyber_neon": ((12, 10, 28), (28, 14, 52), (18, 86, 122)),
        "yt_warm_lounge": ((24, 16, 14), (48, 31, 24), (96, 62, 40)),
        "solid_dark": ((14, 16, 20), (18, 20, 26), (28, 32, 40)),
    }
    c_edge, c_diag, c_spot = palettes.get(style, palettes["yt_cinema_gold"])
    diag = 0.55 * xx + 0.45 * yy

    rgb = np.zeros((h, w, 3), dtype=np.float32)
    for ch in range(3):
        base = c_edge[ch] * (1.0 - diag) + c_diag[ch] * diag
        rgb[:, :, ch] = base + (c_spot[ch] - base) * glow * 0.72

    if style == "yt_cyber_neon":
        # Dual neon corner wash (cyan top-left + magenta bottom-right)
        tl = np.clip(1.0 - np.sqrt(xx**2 + yy**2) * 1.4, 0.0, 1.0) ** 2
        br = np.clip(1.0 - np.sqrt((1.0 - xx) ** 2 + (1.0 - yy) ** 2) * 1.4, 0.0, 1.0) ** 2
        rgb[:, :, 1] += tl * 42.0
        rgb[:, :, 2] += tl * 68.0 + br * 48.0
        rgb[:, :, 0] += br * 72.0

    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
    dr = ImageDraw.Draw(img, "RGBA")

    # Subtle architectural studio accents so the surrounding margin looks custom-designed!
    if style == "yt_news_studio":
        step = max(36, w // 36)
        for gx in range(0, w, step):
            dr.line([(gx, 0), (gx, h)], fill=(120, 180, 255, 13), width=1)
        for gy in range(0, h, step):
            dr.line([(0, gy), (w, gy)], fill=(120, 180, 255, 13), width=1)
        # Top & bottom broadcast accent bars
        bar_h = max(6, int(h * 0.007))
        dr.rectangle((0, 0, w, bar_h), fill=(56, 189, 248, 210))
        dr.rectangle((0, h - bar_h, w, h), fill=(244, 63, 94, 210))
    elif style == "yt_cinema_gold":
        m = max(18, int(min(w, h) * 0.022))
        L = max(32, int(min(w, h) * 0.055))
        col = (245, 198, 92, 115)
        # 4 luxury theater corner brackets
        for cx, cy, sx, sy in [(m, m, 1, 1), (w - m, m, -1, 1), (m, h - m, 1, -1), (w - m, h - m, -1, -1)]:
            dr.line([(cx, cy), (cx + sx * L, cy)], fill=col, width=2)
            dr.line([(cx, cy), (cx, cy + sy * L)], fill=col, width=2)
    elif style == "yt_warm_lounge":
        m = max(20, int(min(w, h) * 0.025))
        dr.rounded_rectangle((m, m, w - m, h - m), radius=20, outline=(235, 195, 145, 48), width=2)

    return img


BORDER_COLORS: dict[str, tuple[tuple[int, int, int, int], tuple[int, int, int, int]]] = {
    "gold": ((250, 204, 92, 240), (255, 255, 255, 65)),
    "white_glass": ((255, 255, 255, 215), (255, 255, 255, 55)),
    "neon_cyan": ((34, 211, 238, 245), (232, 121, 249, 125)),
    "rose_pink": ((251, 113, 133, 240), (255, 228, 230, 75)),
    "silver": ((203, 213, 225, 220), (100, 116, 139, 70)),
}


def build_frame_layout_and_assets(
    work_dir: Path,
    src_w: int,
    src_h: int,
    aspect_mode: str = "original",
    aspect_fit_mode: str = "contain_frame",
    output_res: str = "auto",
    custom_w: int = 1920,
    custom_h: int = 1080,
    video_scale_pct: int = 100,
    video_pos_mode: str = "center",
    frame_style: str = "ambient_blur",
    corner_radius: int = 0,
    border_style: str = "gold",
    shadow_strength: int = 75,
    frame_top_text: str = "",
    frame_bottom_text: str = "",
    custom_bg_image: Optional[Path] = None,
) -> FrameLayoutPlan:
    out_w, out_h = compute_canvas_dimensions(src_w, src_h, aspect_mode, output_res, custom_w, custom_h)

    same_aspect = abs((src_w / max(1, src_h)) - (out_w / max(1, out_h))) < 0.015
    is_full_fill = aspect_fit_mode in ("stretch_exact", "crop_fill")

    if (
        (same_aspect or is_full_fill)
        and video_scale_pct >= 99
        and corner_radius <= 0
        and not frame_top_text.strip()
        and not frame_bottom_text.strip()
        and custom_bg_image is None
    ):
        return FrameLayoutPlan(
            needs_framing=(out_w != src_w or out_h != src_h or not same_aspect),
            is_motion_bg=False,
            fit_mode=aspect_fit_mode,
            out_w=out_w,
            out_h=out_h,
            vid_x=0,
            vid_y=0,
            vid_w=out_w,
            vid_h=out_h,
            corner_radius=0,
        )

    inset_factor = max(0.42, min(1.0, video_scale_pct / 100.0))
    if (frame_top_text.strip() or frame_bottom_text.strip()) and inset_factor > 0.86 and (same_aspect or is_full_fill):
        inset_factor = 0.84

    if is_full_fill:
        # When stretch_exact or crop_fill is chosen WITH inset < 100%, the inner card itself has the exact target aspect!
        vid_w = max(64, min(out_w, int(round(out_w * inset_factor)) // 2 * 2))
        vid_h = max(64, min(out_h, int(round(out_h * inset_factor)) // 2 * 2))
    else:
        # Fit source aspect inside (out_w, out_h) — automatically shrinks even 4K/8K oversized videos cleanly inside target frame!
        fit_scale = min(out_w / max(1, src_w), out_h / max(1, src_h))
        vid_w = max(64, min(out_w, int(round(src_w * fit_scale * inset_factor)) // 2 * 2))
        vid_h = max(64, min(out_h, int(round(src_h * fit_scale * inset_factor)) // 2 * 2))

    rem_x = max(0, out_w - vid_w)
    rem_y = max(0, out_h - vid_h)

    if video_pos_mode == "top_bias":
        vx, vy = rem_x // 2, int(rem_y * 0.28)
    elif video_pos_mode == "bottom_bias":
        vx, vy = rem_x // 2, int(rem_y * 0.72)
    elif video_pos_mode == "left_focus":
        vx, vy = int(rem_x * 0.20), rem_y // 2
    elif video_pos_mode == "right_focus":
        vx, vy = int(rem_x * 0.80), rem_y // 2
    else:
        vx, vy = rem_x // 2, rem_y // 2

    vx = max(0, min(out_w - vid_w, (vx // 2) * 2))
    vy = max(0, min(out_h - vid_h, (vy // 2) * 2))

    # Auto-polish defaults when video has visible surround border (< 98% or aspect mismatch)
    has_visible_margin = (vid_w < out_w - 12) or (vid_h < out_h - 12)
    rad = max(0, min(int(min(vid_w, vid_h) * 0.12), int(corner_radius)))

    motion_styles = {"ambient_blur", "yt_modern_glass", "split_3panel"}
    is_motion = (frame_style in motion_styles) and (custom_bg_image is None)

    backdrop_path: Optional[Path] = None
    overlay_path: Optional[Path] = None
    mask_path: Optional[Path] = None

    # 1. Rounded Corner Mask (vw x vh) when corner_radius > 0
    if rad > 0:
        mask_im = Image.new("L", (vid_w, vid_h), 0)
        ImageDraw.Draw(mask_im).rounded_rectangle((0, 0, vid_w - 1, vid_h - 1), radius=rad, fill=255)
        mask_path = work_dir / "frame_rmask.png"
        mask_im.save(mask_path)

    # 2. Build 3D Drop Shadow layer (RGBA out_w x out_h)
    shadow_rgba = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    if has_visible_margin and shadow_strength > 0:
        alpha_sh = int(min(235, max(40, shadow_strength * 2.35)))
        blur_r = max(10, int(min(out_w, out_h) * 0.022))
        y_off = max(4, blur_r // 3)
        ImageDraw.Draw(shadow_rgba).rounded_rectangle(
            (vx - 2, vy + y_off, vx + vid_w + 2, vy + vid_h + y_off + 4),
            radius=rad + 2,
            fill=(0, 0, 0, alpha_sh),
        )
        shadow_rgba = shadow_rgba.filter(ImageFilter.GaussianBlur(blur_r))

    # 3. Static Backdrop Plate (when not motion background)
    if not is_motion:
        if custom_bg_image is not None and custom_bg_image.exists():
            raw_bg = Image.open(custom_bg_image).convert("RGB")
            bg_ratio = max(out_w / max(1, raw_bg.width), out_h / max(1, raw_bg.height))
            sw, sh = max(out_w, int(raw_bg.width * bg_ratio)), max(out_h, int(raw_bg.height * bg_ratio))
            resized = raw_bg.resize((sw, sh), Image.Resampling.LANCZOS)
            lx, ly = (sw - out_w) // 2, (sh - out_h) // 2
            bg_img = resized.crop((lx, ly, lx + out_w, ly + out_h))
        else:
            bg_img = _render_studio_gradient_backdrop(out_w, out_h, frame_style)

        bg_rgba = bg_img.convert("RGBA")
        bg_rgba = Image.alpha_composite(bg_rgba, shadow_rgba)
        backdrop_path = work_dir / "frame_backdrop.png"
        bg_rgba.convert("RGB").save(backdrop_path, quality=95)

    # 4. Foreground Decorator Overlay (Border + Motion Shadow + Top/Bottom Margin Text)
    deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    if is_motion and has_visible_margin:
        # Add subtle outer edge vignette + 3D shadow (punched clean inside video rect!)
        deco = Image.alpha_composite(deco, shadow_rgba)
        punch = Image.new("L", (out_w, out_h), 255)
        ImageDraw.Draw(punch).rounded_rectangle((vx, vy, vx + vid_w - 1, vy + vid_h - 1), radius=rad, fill=0)
        r_c, g_c, b_c, a_c = deco.split()
        a_c = Image.composite(a_c, Image.new("L", (out_w, out_h), 0), punch)
        deco = Image.merge("RGBA", (r_c, g_c, b_c, a_c))

    dr = ImageDraw.Draw(deco)
    if has_visible_margin and border_style != "none" and border_style in BORDER_COLORS:
        c_main, c_outer = BORDER_COLORS[border_style]
        bw_px = max(2, int(round(min(out_w, out_h) * 0.0032)))
        dr.rounded_rectangle(
            (vx - 1, vy - 1, vx + vid_w, vy + vid_h),
            radius=rad + 1,
            outline=c_main,
            width=bw_px,
        )
        gap = bw_px + max(3, bw_px)
        dr.rounded_rectangle(
            (vx - gap, vy - gap, vx + vid_w + gap - 1, vy + vid_h + gap - 1),
            radius=rad + gap,
            outline=c_outer,
            width=max(1, bw_px // 2),
        )

    # 5. Styled Top Header Pill & Bottom Channel Strip neatly centered in the surrounding margins!
    if frame_top_text.strip():
        top_space = vy
        f_sz = max(20, min(int(out_h * 0.036), max(22, int(top_space * 0.48))))
        fnt = _load_font(f_sz)
        txt = frame_top_text.strip()
        bbox = dr.textbbox((0, 0), txt, font=fnt)
        tw_t, th_t = bbox[2] - bbox[0], bbox[3] - bbox[1]
        cy_t = max(th_t // 2 + 12, vy // 2) if vy >= th_t + 16 else int(out_h * 0.045)
        pad_x, pad_y = int(f_sz * 0.85), int(f_sz * 0.36)
        rx0, ry0 = (out_w - tw_t) // 2 - pad_x, cy_t - th_t // 2 - pad_y
        rx1, ry1 = (out_w + tw_t) // 2 + pad_x, cy_t + th_t // 2 + pad_y
        dr.rounded_rectangle((rx0, ry0, rx1, ry1), radius=(ry1 - ry0) // 2, fill=(12, 18, 32, 210), outline=(250, 204, 92, 190), width=2)
        dr.text(((out_w - tw_t) // 2, cy_t - th_t // 2 - bbox[1]), txt, font=fnt, fill=(255, 248, 225, 255))

    if frame_bottom_text.strip():
        bot_space = out_h - (vy + vid_h)
        f_sz = max(18, min(int(out_h * 0.030), max(20, int(bot_space * 0.44))))
        fnt_b = _load_font(f_sz)
        txt_b = frame_bottom_text.strip()
        bbox_b = dr.textbbox((0, 0), txt_b, font=fnt_b)
        tw_b, th_b = bbox_b[2] - bbox_b[0], bbox_b[3] - bbox_b[1]
        cy_b = (vy + vid_h + bot_space // 2) if bot_space >= th_b + 14 else int(out_h * 0.945)
        pad_x, pad_y = int(f_sz * 0.80), int(f_sz * 0.32)
        rx0, ry0 = (out_w - tw_b) // 2 - pad_x, cy_b - th_b // 2 - pad_y
        rx1, ry1 = (out_w + tw_b) // 2 + pad_x, cy_b + th_b // 2 + pad_y
        dr.rounded_rectangle((rx0, ry0, rx1, ry1), radius=(ry1 - ry0) // 2, fill=(15, 23, 42, 205), outline=(255, 255, 255, 95), width=1)
        dr.text(((out_w - tw_b) // 2, cy_b - th_b // 2 - bbox_b[1]), txt_b, font=fnt_b, fill=(226, 232, 240, 255))

    if has_visible_margin or frame_top_text.strip() or frame_bottom_text.strip():
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)

    return FrameLayoutPlan(
        needs_framing=True,
        is_motion_bg=is_motion,
        fit_mode=aspect_fit_mode,
        out_w=out_w,
        out_h=out_h,
        vid_x=vx,
        vid_y=vy,
        vid_w=vid_w,
        vid_h=vid_h,
        corner_radius=rad,
        backdrop_png=backdrop_path,
        overlay_png=overlay_path,
        mask_png=mask_path,
    )
