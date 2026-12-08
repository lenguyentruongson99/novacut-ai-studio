from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

MAC_UNICODE_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Impact.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def _load_font(size_px: int, prefer_condensed: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if not prefer_condensed
        else [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Impact.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=max(12, int(size_px)))
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (245, 208, 51)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except Exception:
            return fallback
    return fallback


_HIGHLIGHT_TOKEN_RE = re.compile(r"\[([^\[\]]+)\]|(?<!\*)\*([^\*]+)\*(?!\*)")


def parse_two_color_spans(raw_text: str, auto_highlight: bool = True) -> list[tuple[str, bool]]:
    """
    Parses 2-color title syntax:
    - Words wrapped in `[Từ nhấn]` or `*Từ nhấn*` render in Accent Color (e.g. Gold `#F5D033`).
    - If no brackets/asterisks are present and `auto_highlight=True`:
      1) `Prefix: Main Title (Suffix)` -> highlights `Main Title` in Accent Color!
      2) Multi-word sentence (>=5 words) -> highlights 2 central keywords in Accent Color!
    """
    txt = re.sub(r"\s+", " ", (raw_text or "").strip())
    if not txt:
        return []

    if _HIGHLIGHT_TOKEN_RE.search(txt):
        spans: list[tuple[str, bool]] = []
        pos = 0
        for m in _HIGHLIGHT_TOKEN_RE.finditer(txt):
            if m.start() > pos:
                spans.append((txt[pos : m.start()], False))
            hi = m.group(1) if m.group(1) is not None else m.group(2)
            if hi:
                spans.append((hi, True))
            pos = m.end()
        if pos < len(txt):
            spans.append((txt[pos:], False))
        return [sp for sp in spans if sp[0]]

    if not auto_highlight:
        return [(txt, False)]

    # Auto-rule 1: "Review Phim: Hoàng Hậu Tái Hôn (Bản Full)"
    if ":" in txt:
        left, right = txt.split(":", 1)
        right_str = right.strip()
        if right_str:
            paren_m = re.match(r"^(.+?)(\s*[\(\[\{].*[\)\]\}]\s*)$", right_str)
            if paren_m:
                return [
                    (f"{left}: ", False),
                    (paren_m.group(1).strip(), True),
                    (paren_m.group(2), False),
                ]
            return [(f"{left}: ", False), (right_str, True)]

    # Auto-rule 2: 5+ words -> highlight 2 middle pivot words (Drama Review style!)
    words = txt.split(" ")
    if len(words) >= 5:
        mid = len(words) // 2
        i0 = max(1, mid - 1)
        i1 = min(len(words) - 1, i0 + 2)
        pre = " ".join(words[:i0])
        hi = " ".join(words[i0:i1])
        post = " ".join(words[i1:])
        out: list[tuple[str, bool]] = []
        if pre:
            out.append((pre + " ", False))
        if hi:
            out.append((hi, True))
        if post:
            out.append((" " + post, False))
        return out

    return [(txt, False)]


def _draw_two_color_single_line(
    dr: ImageDraw.ImageDraw,
    raw_text: str,
    box_x0: int,
    box_x1: int,
    center_y: int,
    max_font_px: int,
    min_font_px: int = 20,
    base_rgba: tuple[int, int, int, int] = (255, 255, 255, 255),
    accent_rgba: tuple[int, int, int, int] = (245, 208, 51, 255),
    stroke_px: int = 0,
    stroke_rgba: tuple[int, int, int, int] = (0, 0, 0, 255),
    auto_highlight: bool = True,
    align: str = "center",
) -> None:
    spans = parse_two_color_spans(raw_text, auto_highlight=auto_highlight)
    if not spans:
        return

    avail_w = max(80, box_x1 - box_x0)
    chosen_fnt = _load_font(min_font_px)
    total_w = 0.0
    for f_px in range(max_font_px, min_font_px - 1, -2):
        fnt = _load_font(f_px)
        w_sum = sum(float(dr.textlength(seg_t, font=fnt)) for seg_t, _ in spans)
        if w_sum <= avail_w or f_px == min_font_px:
            chosen_fnt = fnt
            total_w = w_sum
            break

    full_plain = "".join(s for s, _ in spans)
    bbox = dr.textbbox((0, 0), full_plain, font=chosen_fnt, stroke_width=stroke_px)
    th = bbox[3] - bbox[1]
    y_draw = int(round(center_y - th / 2.0 - bbox[1]))

    if align == "left":
        cur_x = float(box_x0)
    elif align == "right":
        cur_x = float(box_x1) - total_w
    else:
        cur_x = float(box_x0) + (avail_w - total_w) / 2.0

    for seg_t, is_acc in spans:
        col = accent_rgba if is_acc else base_rgba
        if stroke_px > 0:
            # Subtle drop shadow underneath thick stroke for crisp readability on blurred video!
            dr.text(
                (int(round(cur_x)) + 2, y_draw + 3),
                seg_t,
                font=chosen_fnt,
                fill=(0, 0, 0, 165),
                stroke_width=stroke_px,
                stroke_fill=(0, 0, 0, 165),
            )
        dr.text(
            (int(round(cur_x)), y_draw),
            seg_t,
            font=chosen_fnt,
            fill=col,
            stroke_width=stroke_px,
            stroke_fill=stroke_rgba if stroke_px > 0 else None,
        )
        cur_x += float(dr.textlength(seg_t, font=chosen_fnt))


def _split_headline_two_lines(raw_text: str, max_chars_per_line: int = 24) -> list[str]:
    clean = re.sub(r"\s+", " ", (raw_text or "").strip())
    if not clean:
        return []
    # Strip highlight markers purely for length check
    plain = _HIGHLIGHT_TOKEN_RE.sub(lambda m: m.group(1) or m.group(2) or "", clean)
    if len(plain) <= max_chars_per_line or " " not in clean:
        return [clean]

    # Split near middle space without breaking inside `[...]`
    best_pos = -1
    mid = len(clean) / 2.0
    best_dist = 1e9
    depth = 0
    for idx, ch in enumerate(clean):
        if ch == "[":
            depth += 1
        elif ch == "]" and depth > 0:
            depth -= 1
        elif ch == " " and depth == 0:
            dist = abs(idx - mid)
            if dist < best_dist:
                best_dist = dist
                best_pos = idx

    if best_pos <= 0:
        return [clean]
    return [clean[:best_pos].strip(), clean[best_pos + 1 :].strip()]


def _draw_two_color_block(
    dr: ImageDraw.ImageDraw,
    raw_text: str,
    box_x0: int,
    box_x1: int,
    center_y: int,
    max_font_px: int,
    min_font_px: int = 22,
    max_chars_line: int = 26,
    base_rgba: tuple[int, int, int, int] = (255, 255, 255, 255),
    accent_rgba: tuple[int, int, int, int] = (245, 208, 51, 255),
    stroke_px: int = 4,
    auto_highlight: bool = True,
    align: str = "center",
) -> None:
    lines = _split_headline_two_lines(raw_text, max_chars_per_line=max_chars_line)
    if not lines:
        return
    if len(lines) == 1:
        _draw_two_color_single_line(
            dr,
            lines[0],
            box_x0,
            box_x1,
            center_y,
            max_font_px,
            min_font_px,
            base_rgba=base_rgba,
            accent_rgba=accent_rgba,
            stroke_px=stroke_px,
            auto_highlight=auto_highlight,
            align=align,
        )
        return

    line_gap = int(round(max_font_px * 1.18))
    has_explicit_hi = bool(_HIGHLIGHT_TOKEN_RE.search(raw_text))
    _draw_two_color_single_line(
        dr,
        lines[0],
        box_x0,
        box_x1,
        center_y - line_gap // 2,
        int(round(max_font_px * 0.92)),
        min_font_px,
        base_rgba=base_rgba,
        accent_rgba=accent_rgba,
        stroke_px=stroke_px,
        auto_highlight=has_explicit_hi,
        align=align,
    )
    _draw_two_color_single_line(
        dr,
        lines[1],
        box_x0,
        box_x1,
        center_y + line_gap // 2,
        int(round(max_font_px * 0.92)),
        min_font_px,
        base_rgba=base_rgba,
        accent_rgba=accent_rgba,
        stroke_px=stroke_px,
        auto_highlight=True if not has_explicit_hi else has_explicit_hi,
        align=align,
    )


def _draw_skewed_pill(
    dr: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    font_px: int,
    skew_px: int = 12,
    fill_rgba: tuple[int, int, int, int] = (238, 238, 244, 246),
    text_rgba: tuple[int, int, int, int] = (20, 20, 26, 255),
) -> None:
    t = text.strip()
    if not t:
        return
    fnt = _load_font(font_px)
    bbox = dr.textbbox((0, 0), t, font=fnt)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x = int(round(font_px * 0.65))
    pad_y = int(round(font_px * 0.34))
    pw = tw + pad_x * 2
    ph = th + pad_y * 2

    # Drop shadow
    sh_pts = [
        (x + skew_px + 3, y + 4),
        (x + pw + skew_px + 3, y + 4),
        (x + pw + 3, y + ph + 4),
        (x + 3, y + ph + 4),
    ]
    dr.polygon(sh_pts, fill=(0, 0, 0, 115))

    pts = [
        (x + skew_px, y),
        (x + pw + skew_px, y),
        (x + pw, y + ph),
        (x, y + ph),
    ]
    dr.polygon(pts, fill=fill_rgba)
    tx = x + pad_x + skew_px // 2
    ty = y + pad_y - bbox[1]
    dr.text((tx, ty), t, font=fnt, fill=text_rgba)


def _render_fb_meme_doodle_backdrop(
    w: int,
    h: int,
    top_h: int,
    bot_h: int,
    bar_rgb: tuple[int, int, int],
) -> Image.Image:
    """
    Renders the Facebook Reels (`Sơ hở là hài` style) top & bottom solid color meme bars
    with subtle darker comic/cartoon vector doodle line-art!
    """
    img = Image.new("RGB", (w, h), (0, 0, 0))
    dr = ImageDraw.Draw(img, "RGBA")

    dr.rectangle((0, 0, w, top_h), fill=bar_rgb)
    dr.rectangle((0, h - bot_h, w, h), fill=bar_rgb)

    # Subtle darker line-art color (~26% darker than bar_rgb)
    d_col = (
        max(0, int(bar_rgb[0] * 0.72)),
        max(0, int(bar_rgb[1] * 0.68)),
        max(0, int(bar_rgb[2] * 0.68)),
        185,
    )
    lw = max(3, int(round(w * 0.0035)))

    # Top-right starburst + playful cat-ear silhouette
    cx_star, cy_star = int(w * 0.77), int(top_h * 0.20)
    r_in, r_out = int(w * 0.018), int(w * 0.042)
    for k in range(12):
        ang = k * math.pi / 6.0
        p0 = (cx_star + int(math.cos(ang) * r_in), cy_star + int(math.sin(ang) * r_in))
        p1 = (cx_star + int(math.cos(ang) * r_out), cy_star + int(math.sin(ang) * r_out))
        dr.line([p0, p1], fill=d_col, width=lw)

    # Cat-ear comic character outline peeking on top-right
    cat_x0, cat_x1 = int(w * 0.69), int(w * 0.85)
    cat_y0, cat_y1 = int(top_h * 0.34), top_h + 6
    dr.polygon(
        [
            (cat_x0, cat_y1),
            (cat_x0 + int(w * 0.018), cat_y0),
            (cat_x0 + int(w * 0.055), cat_y0 + int(top_h * 0.14)),
            (cat_x1 - int(w * 0.055), cat_y0 + int(top_h * 0.14)),
            (cat_x1 - int(w * 0.018), cat_y0),
            (cat_x1, cat_y1),
        ],
        outline=d_col,
        width=lw,
    )

    # Top-left playful comic bubble / sprout doodle
    bx0, by0 = int(w * 0.31), int(top_h * 0.36)
    bw_d, bh_d = int(w * 0.11), int(top_h * 0.42)
    dr.ellipse((bx0, by0, bx0 + bw_d, by0 + bh_d), outline=d_col, width=lw)
    dr.arc((bx0 + bw_d // 4, by0 + bh_d // 4, bx0 + bw_d // 2, by0 + bh_d // 2), 200, 340, fill=d_col, width=lw)

    # Bottom bar cheeky meme cartoon face & ears silhouette (inspired by viral FB comedy reels)
    by_top = h - bot_h
    fx0, fy0 = int(w * 0.42), by_top + int(bot_h * 0.09)
    fw_d, fh_d = int(w * 0.25), int(bot_h * 0.66)
    dr.ellipse((fx0, fy0, fx0 + fw_d, fy0 + fh_d), outline=d_col, width=lw + 1)
    # Wavy comic bangs
    for k in range(4):
        ax0 = fx0 + int(fw_d * (0.14 + k * 0.18))
        dr.arc((ax0, fy0 + int(fh_d * 0.02), ax0 + int(fw_d * 0.20), fy0 + int(fh_d * 0.20)), 0, 180, fill=d_col, width=lw)
    # Mischievous eyes & wide meme grin
    ey = fy0 + int(fh_d * 0.36)
    dr.line([(fx0 + int(fw_d * 0.22), ey), (fx0 + int(fw_d * 0.40), ey + 4)], fill=d_col, width=lw)
    dr.line([(fx0 + int(fw_d * 0.60), ey + 4), (fx0 + int(fw_d * 0.78), ey)], fill=d_col, width=lw)
    dr.arc(
        (fx0 + int(fw_d * 0.20), fy0 + int(fh_d * 0.38), fx0 + int(fw_d * 0.80), fy0 + int(fh_d * 0.80)),
        15,
        165,
        fill=d_col,
        width=lw + 1,
    )

    # Bottom-left comic dog/fox ear silhouette
    dx0, dy0 = int(w * 0.08), by_top + int(bot_h * 0.26)
    dr.polygon(
        [
            (dx0, h),
            (dx0 + int(w * 0.03), dy0),
            (dx0 + int(w * 0.10), dy0 + int(bot_h * 0.16)),
            (dx0 + int(w * 0.19), dy0 + int(bot_h * 0.14)),
            (dx0 + int(w * 0.24), dy0 - int(bot_h * 0.02)),
            (dx0 + int(w * 0.27), h),
        ],
        outline=d_col,
        width=lw,
    )
    return img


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
        tl = np.clip(1.0 - np.sqrt(xx**2 + yy**2) * 1.4, 0.0, 1.0) ** 2
        br = np.clip(1.0 - np.sqrt((1.0 - xx) ** 2 + (1.0 - yy) ** 2) * 1.4, 0.0, 1.0) ** 2
        rgb[:, :, 1] += tl * 42.0
        rgb[:, :, 2] += tl * 68.0 + br * 48.0
        rgb[:, :, 0] += br * 72.0

    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
    dr = ImageDraw.Draw(img, "RGBA")

    if style == "yt_news_studio":
        step = max(36, w // 36)
        for gx in range(0, w, step):
            dr.line([(gx, 0), (gx, h)], fill=(120, 180, 255, 13), width=1)
        for gy in range(0, h, step):
            dr.line([(0, gy), (w, gy)], fill=(120, 180, 255, 13), width=1)
        bar_h = max(6, int(h * 0.007))
        dr.rectangle((0, 0, w, bar_h), fill=(56, 189, 248, 210))
        dr.rectangle((0, h - bar_h, w, h), fill=(244, 63, 94, 210))
    elif style == "yt_cinema_gold":
        m = max(18, int(min(w, h) * 0.022))
        L = max(32, int(min(w, h) * 0.055))
        col = (245, 198, 92, 115)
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


def _build_viral_social_preset_plan(
    work_dir: Path,
    src_w: int,
    src_h: int,
    preset: str,
    output_res: str,
    frame_top_text: str,
    frame_bottom_text: str,
    frame_badge_text: str,
    frame_bar_color: str,
    frame_accent_color: str,
) -> FrameLayoutPlan:
    acc_r, acc_g, acc_b = _hex_to_rgb(frame_accent_color, (245, 208, 51))
    accent_rgba = (acc_r, acc_g, acc_b, 255)
    white_rgba = (255, 255, 255, 255)

    # 1. YOUTUBE REVIEW PHIM 2-COLOR BLACK LETTERBOX FRAME (`Drama Review 1` - 16:9)
    if preset == "yt_review_2color":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "16:9", output_res if output_res != "auto" else "1080p")
        bar_h = max(64, int(round(out_h * 0.095)) // 2 * 2)
        side_m = max(12, int(round(out_w * 0.015)) // 2 * 2)
        vid_w = out_w - 2 * side_m
        vid_h = out_h - 2 * bar_h
        vx, vy = side_m, bar_h

        bg = Image.new("RGB", (out_w, out_h), (0, 0, 0))
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        # Solid pure-black top & bottom bars over any minor video bleed
        dr.rectangle((0, 0, out_w, vy), fill=(0, 0, 0, 255))
        dr.rectangle((0, vy + vid_h, out_w, out_h), fill=(0, 0, 0, 255))

        if frame_top_text.strip():
            _draw_two_color_single_line(
                dr,
                frame_top_text.strip(),
                int(out_w * 0.03),
                int(out_w * 0.97),
                vy // 2,
                max_font_px=max(26, int(round(bar_h * 0.45))),
                min_font_px=20,
                base_rgba=white_rgba,
                accent_rgba=accent_rgba,
                stroke_px=0,
                auto_highlight=True,
            )

        if frame_bottom_text.strip():
            _draw_two_color_single_line(
                dr,
                frame_bottom_text.strip(),
                int(out_w * 0.03),
                int(out_w * 0.97),
                vy + vid_h + bar_h // 2,
                max_font_px=max(24, int(round(bar_h * 0.43))),
                min_font_px=18,
                base_rgba=white_rgba,
                accent_rgba=accent_rgba,
                stroke_px=0,
                auto_highlight=True,
            )

        if frame_badge_text.strip():
            wm_fnt = _load_font(max(20, int(round(out_h * 0.030))))
            btxt = frame_badge_text.strip()
            bb = dr.textbbox((0, 0), btxt, font=wm_fnt)
            tw = bb[2] - bb[0]
            dr.text(
                (vx + vid_w - tw - int(out_w * 0.018), vy + int(out_h * 0.022)),
                btxt,
                font=wm_fnt,
                fill=(235, 238, 245, 148),
                stroke_width=1,
                stroke_fill=(0, 0, 0, 110),
            )

        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        fit = "crop_fill" if src_w >= src_h else "contain_frame"
        return FrameLayoutPlan(
            needs_framing=True,
            is_motion_bg=False,
            fit_mode=fit,
            out_w=out_w,
            out_h=out_h,
            vid_x=vx,
            vid_y=vy,
            vid_w=vid_w,
            vid_h=vid_h,
            corner_radius=0,
            backdrop_png=backdrop_path,
            overlay_png=overlay_path,
            mask_png=None,
        )

    # 1B. YOUTUBE CINEMA GOLD LUXURY FRAME (16:9 - Deep Navy/Charcoal + Double Gold Lines)
    if preset == "yt_cinema_gold":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "16:9", output_res if output_res != "auto" else "1080p")
        bar_h = max(72, int(round(out_h * 0.105)) // 2 * 2)
        side_m = max(24, int(round(out_w * 0.025)) // 2 * 2)
        vid_w = out_w - 2 * side_m
        vid_h = out_h - 2 * bar_h
        vx, vy = side_m, bar_h

        bg = _render_studio_gradient_backdrop(out_w, out_h, "yt_cinema_gold")
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        gold_hi = (acc_r, acc_g, acc_b, 245)
        dr.rectangle((vx - 3, vy - 3, vx + vid_w + 2, vy + vid_h + 2), outline=gold_hi, width=3)
        dr.rectangle((vx - 9, vy - 9, vx + vid_w + 8, vy + vid_h + 8), outline=(acc_r, acc_g, acc_b, 105), width=1)
        if frame_top_text.strip():
            _draw_two_color_single_line(
                dr, frame_top_text.strip(), int(out_w * 0.04), int(out_w * 0.96), vy // 2,
                max_font_px=max(26, int(round(bar_h * 0.44))), min_font_px=20,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=2, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_single_line(
                dr, frame_bottom_text.strip(), int(out_w * 0.04), int(out_w * 0.96), vy + vid_h + bar_h // 2,
                max_font_px=max(24, int(round(bar_h * 0.40))), min_font_px=18,
                base_rgba=(236, 232, 220, 255), accent_rgba=accent_rgba, stroke_px=1, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), vx + 16, vy + 14,
                font_px=max(18, int(round(out_h * 0.024))), fill_rgba=gold_hi, text_rgba=(18, 16, 12, 255),
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill" if src_w >= src_h else "contain_frame",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 1C. YOUTUBE BREAKING NEWS / DRAMA CRIMSON RED HEADER (16:9)
    if preset == "yt_breaking_red":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "16:9", output_res if output_res != "auto" else "1080p")
        bar_h = max(72, int(round(out_h * 0.105)) // 2 * 2)
        side_m = max(12, int(round(out_w * 0.012)) // 2 * 2)
        vid_w = out_w - 2 * side_m
        vid_h = out_h - 2 * bar_h
        vx, vy = side_m, bar_h

        bar_rgb = _hex_to_rgb(frame_bar_color, (185, 28, 28))
        bg = Image.new("RGB", (out_w, out_h), (14, 16, 22))
        bdr = ImageDraw.Draw(bg)
        bdr.rectangle((0, 0, out_w, vy), fill=bar_rgb)
        bdr.rectangle((0, vy - 5, out_w, vy), fill=(acc_r, acc_g, acc_b))
        bdr.rectangle((0, vy + vid_h, out_w, out_h), fill=(18, 22, 32))
        bdr.rectangle((0, vy + vid_h, out_w, vy + vid_h + 4), fill=bar_rgb)
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        if frame_top_text.strip():
            _draw_two_color_single_line(
                dr, frame_top_text.strip().upper(), int(out_w * 0.03), int(out_w * 0.97), vy // 2,
                max_font_px=max(26, int(round(bar_h * 0.46))), min_font_px=20,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=2, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_single_line(
                dr, frame_bottom_text.strip(), int(out_w * 0.03), int(out_w * 0.97), vy + vid_h + bar_h // 2,
                max_font_px=max(24, int(round(bar_h * 0.42))), min_font_px=18,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=0, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), vx + 18, vy + 16,
                font_px=max(20, int(round(out_h * 0.025))), fill_rgba=(*bar_rgb, 242), text_rgba=white_rgba,
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill" if src_w >= src_h else "contain_frame",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 1D. YOUTUBE NEON CYBERPUNK GAMING / TECH REVIEW FRAME (16:9)
    if preset == "yt_neon_cyber":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "16:9", output_res if output_res != "auto" else "1080p")
        bar_h = max(72, int(round(out_h * 0.105)) // 2 * 2)
        side_m = max(24, int(round(out_w * 0.025)) // 2 * 2)
        vid_w = out_w - 2 * side_m
        vid_h = out_h - 2 * bar_h
        vx, vy = side_m, bar_h

        bg = _render_studio_gradient_backdrop(out_w, out_h, "yt_cyber_neon")
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        dr.rectangle((vx - 3, vy - 3, vx + vid_w + 2, vy + vid_h + 2), outline=(34, 211, 238, 245), width=3)
        dr.rectangle((vx - 8, vy - 8, vx + vid_w + 7, vy + vid_h + 7), outline=(232, 121, 249, 140), width=2)
        neon_acc = (34, 211, 238, 255) if frame_accent_color.upper() == "#F5D033" else accent_rgba
        if frame_top_text.strip():
            _draw_two_color_single_line(
                dr, frame_top_text.strip(), int(out_w * 0.04), int(out_w * 0.96), vy // 2,
                max_font_px=max(26, int(round(bar_h * 0.45))), min_font_px=20,
                base_rgba=white_rgba, accent_rgba=neon_acc, stroke_px=2, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_single_line(
                dr, frame_bottom_text.strip(), int(out_w * 0.04), int(out_w * 0.96), vy + vid_h + bar_h // 2,
                max_font_px=max(24, int(round(bar_h * 0.40))), min_font_px=18,
                base_rgba=(226, 232, 240, 255), accent_rgba=(244, 114, 182, 255), stroke_px=1, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), vx + 16, vy + 14,
                font_px=max(18, int(round(out_h * 0.024))), fill_rgba=(15, 23, 42, 225), text_rgba=(34, 211, 238, 255),
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill" if src_w >= src_h else "contain_frame",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 2B. FACEBOOK / TIKTOK CLEAN WHITE VIRAL QUOTE MEME FRAME (9:16)
    if preset == "fb_white_clean":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "9:16", output_res if output_res != "auto" else "1080p")
        top_h = max(130, int(round(out_h * 0.21)) // 2 * 2)
        bot_h = max(120, int(round(out_h * 0.19)) // 2 * 2)
        vid_w = out_w
        vid_h = out_h - top_h - bot_h
        vx, vy = 0, top_h

        bg = Image.new("RGB", (out_w, out_h), (250, 250, 252))
        bdr = ImageDraw.Draw(bg)
        bdr.rectangle((0, vy, out_w, vy + vid_h), fill=(0, 0, 0))
        bdr.rectangle((0, vy - 4, out_w, vy), fill=(226, 232, 240))
        bdr.rectangle((0, vy + vid_h, out_w, vy + vid_h + 4), fill=(226, 232, 240))
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        bar_rgb = _hex_to_rgb(frame_bar_color, (220, 38, 38))
        hi_col = (*bar_rgb, 255)
        dark_ink = (18, 22, 32, 255)
        if frame_top_text.strip():
            _draw_two_color_block(
                dr, frame_top_text.strip(), int(out_w * 0.06), int(out_w * 0.94), int(top_h * 0.60),
                max_font_px=max(32, int(round(out_w * 0.052))), min_font_px=24, max_chars_line=23,
                base_rgba=dark_ink, accent_rgba=hi_col, stroke_px=0, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_block(
                dr, frame_bottom_text.strip(), int(out_w * 0.06), int(out_w * 0.94), vy + vid_h + int(bot_h * 0.36),
                max_font_px=max(26, int(round(out_w * 0.042))), min_font_px=20, max_chars_line=26,
                base_rgba=(51, 65, 85, 255), accent_rgba=hi_col, stroke_px=0, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), int(out_w * 0.04), vy + 18,
                font_px=max(22, int(round(out_w * 0.030))), fill_rgba=(18, 22, 32, 220), text_rgba=white_rgba,
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 2C. FACEBOOK / SHORTS LUXURY NAVY & GOLD QUOTE FRAME (9:16)
    if preset == "fb_navy_gold":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "9:16", output_res if output_res != "auto" else "1080p")
        top_h = max(130, int(round(out_h * 0.21)) // 2 * 2)
        bot_h = max(120, int(round(out_h * 0.19)) // 2 * 2)
        vid_w = out_w
        vid_h = out_h - top_h - bot_h
        vx, vy = 0, top_h

        bg = Image.new("RGB", (out_w, out_h), (12, 24, 48))
        bdr = ImageDraw.Draw(bg)
        bdr.rectangle((0, vy, out_w, vy + vid_h), fill=(0, 0, 0))
        bdr.rectangle((0, vy - 5, out_w, vy), fill=(acc_r, acc_g, acc_b))
        bdr.rectangle((0, vy + vid_h, out_w, vy + vid_h + 5), fill=(acc_r, acc_g, acc_b))
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        if frame_top_text.strip():
            _draw_two_color_block(
                dr, frame_top_text.strip().upper(), int(out_w * 0.05), int(out_w * 0.95), int(top_h * 0.60),
                max_font_px=max(32, int(round(out_w * 0.050))), min_font_px=24, max_chars_line=23,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=2, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_block(
                dr, frame_bottom_text.strip(), int(out_w * 0.05), int(out_w * 0.95), vy + vid_h + int(bot_h * 0.36),
                max_font_px=max(26, int(round(out_w * 0.042))), min_font_px=20, max_chars_line=26,
                base_rgba=(226, 232, 240, 255), accent_rgba=accent_rgba, stroke_px=1, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), int(out_w * 0.04), vy + 18,
                font_px=max(22, int(round(out_w * 0.030))), fill_rgba=(acc_r, acc_g, acc_b, 242), text_rgba=(12, 24, 48, 255),
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 2D. FACEBOOK FEED 4:5 (1080x1350) 2-COLOR VIRAL FRAME
    if preset == "fb_feed_4_5":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "4:5", output_res if output_res != "auto" else "1080p")
        top_h = max(110, int(round(out_h * 0.165)) // 2 * 2)
        bot_h = max(96, int(round(out_h * 0.145)) // 2 * 2)
        vid_w = out_w
        vid_h = out_h - top_h - bot_h
        vx, vy = 0, top_h

        bar_rgb = _hex_to_rgb(frame_bar_color, (15, 23, 42))
        bg = Image.new("RGB", (out_w, out_h), bar_rgb)
        bdr = ImageDraw.Draw(bg)
        bdr.rectangle((0, vy, out_w, vy + vid_h), fill=(0, 0, 0))
        bdr.rectangle((0, vy - 4, out_w, vy), fill=(acc_r, acc_g, acc_b))
        bdr.rectangle((0, vy + vid_h, out_w, vy + vid_h + 4), fill=(acc_r, acc_g, acc_b))
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        if frame_top_text.strip():
            _draw_two_color_block(
                dr, frame_top_text.strip().upper(), int(out_w * 0.04), int(out_w * 0.96), top_h // 2,
                max_font_px=max(30, int(round(out_w * 0.048))), min_font_px=22, max_chars_line=25,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=2, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_block(
                dr, frame_bottom_text.strip(), int(out_w * 0.04), int(out_w * 0.96), vy + vid_h + bot_h // 2,
                max_font_px=max(26, int(round(out_w * 0.040))), min_font_px=20, max_chars_line=28,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=1, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), int(out_w * 0.03), vy + 16,
                font_px=max(20, int(round(out_w * 0.028))), fill_rgba=(15, 23, 42, 225), text_rgba=accent_rgba,
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 2E. TIKTOK / REELS MATTE BLACK LUXURY CINEMA FRAME (9:16)
    if preset == "tiktok_luxury_dark":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "9:16", output_res if output_res != "auto" else "1080p")
        top_h = max(130, int(round(out_h * 0.21)) // 2 * 2)
        bot_h = max(120, int(round(out_h * 0.20)) // 2 * 2)
        side_m = max(16, int(round(out_w * 0.022)) // 2 * 2)
        vid_w = out_w - 2 * side_m
        vid_h = out_h - top_h - bot_h
        vx, vy = side_m, top_h

        bg = Image.new("RGB", (out_w, out_h), (6, 7, 10))
        backdrop_path = work_dir / "frame_backdrop.png"
        bg.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)
        dr.rectangle((vx - 2, vy - 2, vx + vid_w + 1, vy + vid_h + 1), outline=(acc_r, acc_g, acc_b, 215), width=2)
        if frame_top_text.strip():
            _draw_two_color_block(
                dr, frame_top_text.strip(), int(out_w * 0.06), int(out_w * 0.94), int(top_h * 0.62),
                max_font_px=max(32, int(round(out_w * 0.050))), min_font_px=24, max_chars_line=23,
                base_rgba=white_rgba, accent_rgba=accent_rgba, stroke_px=0, auto_highlight=True,
            )
        if frame_bottom_text.strip():
            _draw_two_color_block(
                dr, frame_bottom_text.strip(), int(out_w * 0.06), int(out_w * 0.94), vy + vid_h + int(bot_h * 0.34),
                max_font_px=max(26, int(round(out_w * 0.042))), min_font_px=20, max_chars_line=26,
                base_rgba=(226, 232, 240, 255), accent_rgba=accent_rgba, stroke_px=0, auto_highlight=True,
            )
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr, frame_badge_text.strip().upper(), vx + 14, vy + 14,
                font_px=max(20, int(round(out_w * 0.028))), fill_rgba=(18, 20, 28, 220), text_rgba=accent_rgba,
            )
        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True, is_motion_bg=False, fit_mode="crop_fill" if src_w < src_h else "contain_frame",
            out_w=out_w, out_h=out_h, vid_x=vx, vid_y=vy, vid_w=vid_w, vid_h=vid_h,
            corner_radius=0, backdrop_png=backdrop_path, overlay_png=overlay_path, mask_png=None,
        )

    # 2. FACEBOOK REELS DOODLE / MEME COLOR BARS (`Sơ hở là hài` - 9:16)
    if preset == "fb_reels_meme":
        out_w, out_h = compute_canvas_dimensions(src_w, src_h, "9:16", output_res if output_res != "auto" else "1080p")
        top_h = max(120, int(round(out_h * 0.20)) // 2 * 2)
        bot_h = max(120, int(round(out_h * 0.20)) // 2 * 2)
        vid_w = out_w
        vid_h = out_h - top_h - bot_h
        vx, vy = 0, top_h

        bar_rgb = _hex_to_rgb(frame_bar_color, (201, 51, 51))
        bg_img = _render_fb_meme_doodle_backdrop(out_w, out_h, top_h, bot_h, bar_rgb)
        backdrop_path = work_dir / "frame_backdrop.png"
        bg_img.save(backdrop_path, quality=95)

        deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(deco)

        if frame_top_text.strip():
            # Bold uppercase thick-black-stroked headline in lower 62% of top bar (safe below FB mute button!)
            has_hi = bool(_HIGHLIGHT_TOKEN_RE.search(frame_top_text))
            _draw_two_color_block(
                dr,
                frame_top_text.strip().upper(),
                int(out_w * 0.05),
                int(out_w * 0.95),
                int(top_h * 0.64),
                max_font_px=max(32, int(round(out_w * 0.052))),
                min_font_px=24,
                max_chars_line=23,
                base_rgba=white_rgba,
                accent_rgba=accent_rgba,
                stroke_px=max(4, int(round(out_w * 0.0055))),
                auto_highlight=has_hi,
            )

        if frame_bottom_text.strip():
            has_hi_b = bool(_HIGHLIGHT_TOKEN_RE.search(frame_bottom_text))
            _draw_two_color_block(
                dr,
                frame_bottom_text.strip().upper(),
                int(out_w * 0.05),
                int(out_w * 0.95),
                vy + vid_h + int(bot_h * 0.34),
                max_font_px=max(26, int(round(out_w * 0.042))),
                min_font_px=20,
                max_chars_line=25,
                base_rgba=white_rgba,
                accent_rgba=accent_rgba,
                stroke_px=max(3, int(round(out_w * 0.0045))),
                auto_highlight=has_hi_b,
            )

        if frame_badge_text.strip():
            # Mid-left dark translucent `#SƠ HỞ LÀ HÀI` hashtag pill inside video frame
            btxt = frame_badge_text.strip().upper()
            f_px = max(24, int(round(out_w * 0.039)))
            bfnt = _load_font(f_px)
            bb = dr.textbbox((0, 0), btxt, font=bfnt)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            pad_x, pad_y = int(f_px * 0.55), int(f_px * 0.36)
            px0 = int(out_w * 0.014)
            py0 = vy + int(vid_h * 0.50)
            px1 = px0 + tw + pad_x * 2
            py1 = py0 + th + pad_y * 2
            dr.rounded_rectangle((px0, py0, px1, py1), radius=int((py1 - py0) * 0.28), fill=(12, 12, 18, 178))
            pill_txt_col = (
                min(255, int(bar_rgb[0] * 1.12)),
                min(255, max(78, int(bar_rgb[1] * 1.35))),
                min(255, max(78, int(bar_rgb[2] * 1.35))),
                245,
            )
            dr.text((px0 + pad_x, py0 + pad_y - bb[1]), btxt, font=bfnt, fill=pill_txt_col)

        overlay_path = work_dir / "frame_overlay.png"
        deco.save(overlay_path)
        return FrameLayoutPlan(
            needs_framing=True,
            is_motion_bg=False,
            fit_mode="crop_fill",
            out_w=out_w,
            out_h=out_h,
            vid_x=vx,
            vid_y=vy,
            vid_w=vid_w,
            vid_h=vid_h,
            corner_radius=0,
            backdrop_png=backdrop_path,
            overlay_png=overlay_path,
            mask_png=None,
        )

    # 3. TIKTOK NEWS / TRENDING 9:16 TEMPLATES (`60giay.com` / `Hà Nội News` / `EyePlus Trending`)
    out_w, out_h = compute_canvas_dimensions(src_w, src_h, "9:16", output_res if output_res != "auto" else "1080p")
    deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))

    if preset == "tiktok_hanoinews":
        # Heavy blurred top ~27% & bottom ~27%, sharp 16:9 / 4:3 center clip
        vid_w = out_w
        raw_fit_h = int(round(src_h * (out_w / max(1, src_w))))
        vid_h = max(int(out_h * 0.34), min(int(out_h * 0.50), (raw_fit_h // 2) * 2))
        vx = 0
        vy = ((out_h - vid_h) // 4) * 2
    elif preset == "tiktok_trending_glow":
        inset_m = max(18, int(round(out_w * 0.032)) // 2 * 2)
        vid_w = out_w - 2 * inset_m
        raw_fit_h = int(round(src_h * (vid_w / max(1, src_w))))
        vid_h = max(int(out_h * 0.36), min(int(out_h * 0.56), (raw_fit_h // 2) * 2))
        vx = inset_m
        vy = ((out_h - vid_h) // 4) * 2
    else:  # tiktok_news_60s
        vid_w = out_w
        raw_fit_h = int(round(src_h * (out_w / max(1, src_w))))
        vid_h = max(int(out_h * 0.42), min(int(out_h * 0.58), (raw_fit_h // 2) * 2))
        vx = 0
        vy = max(int(out_h * 0.19) // 2 * 2, ((out_h - vid_h) // 4) * 2 - int(out_h * 0.015) // 2 * 2)

    # Soft top & bottom 3D drop shadow around center video inset (punched clean inside video rect!)
    sh_layer = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    ImageDraw.Draw(sh_layer).rectangle((vx - 4, vy - 6, vx + vid_w + 4, vy + vid_h + 10), fill=(0, 0, 0, 210))
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(max(14, int(out_w * 0.022))))
    punch = Image.new("L", (out_w, out_h), 255)
    ImageDraw.Draw(punch).rectangle((vx, vy, vx + vid_w - 1, vy + vid_h - 1), fill=0)
    r_c, g_c, b_c, a_c = sh_layer.split()
    a_c = Image.composite(a_c, Image.new("L", (out_w, out_h), 0), punch)
    deco = Image.alpha_composite(deco, Image.merge("RGBA", (r_c, g_c, b_c, a_c)))
    dr = ImageDraw.Draw(deco)

    if preset == "tiktok_trending_glow":
        # Glowing Neon Outer Frame (`EyePlus Trending` style)
        glow_rgb = _hex_to_rgb(frame_accent_color, (255, 122, 0))
        glow_im = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        g_dr = ImageDraw.Draw(glow_im)
        pad_b = max(12, int(round(out_w * 0.013)))
        g_dr.rounded_rectangle(
            (pad_b, pad_b, out_w - pad_b, out_h - pad_b),
            radius=16,
            outline=(*glow_rgb, 235),
            width=max(4, int(round(out_w * 0.0045))),
        )
        glow_im = glow_im.filter(ImageFilter.GaussianBlur(8))
        deco = Image.alpha_composite(deco, glow_im)
        dr = ImageDraw.Draw(deco)
        dr.rounded_rectangle(
            (pad_b, pad_b, out_w - pad_b, out_h - pad_b),
            radius=16,
            outline=(*glow_rgb, 250),
            width=max(2, int(round(out_w * 0.0025))),
        )
        # 3 diagonal accent slash bars on mid-left edge
        sl_x = pad_b + int(out_w * 0.015)
        sl_y = vy - int(out_h * 0.045)
        for k in range(3):
            ox = sl_x + k * int(out_w * 0.016)
            dr.polygon(
                [(ox + 8, sl_y), (ox + 16, sl_y), (ox + 6, sl_y + 26), (ox - 2, sl_y + 26)],
                fill=(*glow_rgb, 240),
            )

        if frame_badge_text.strip():
            btxt = frame_badge_text.strip().upper()
            f_px = max(22, int(round(out_w * 0.030)))
            bfnt = _load_font(f_px)
            bb = dr.textbbox((0, 0), btxt, font=bfnt)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            pw_pill = tw + int(f_px * 1.35)
            ph_pill = th + int(f_px * 0.72)
            px0 = out_w - vx - pw_pill - int(out_w * 0.01)
            py0 = max(pad_b + int(out_h * 0.045), sl_y - 6)
            px1 = px0 + pw_pill
            py1 = py0 + ph_pill
            dr.rounded_rectangle(
                (px0, py0, px1, py1),
                radius=(py1 - py0) // 2,
                fill=(18, 12, 10, 225),
                outline=(*glow_rgb, 248),
                width=2,
            )
            dr.text((px0 + int(f_px * 0.68), py0 + int(f_px * 0.36) - bb[1]), btxt, font=bfnt, fill=white_rgba)
    elif preset == "tiktok_hanoinews":
        # Top-right stacked 2-color channel badge (`HÀ NỘI | NEWS`) + skewed date pill
        if frame_badge_text.strip():
            raw_b = frame_badge_text.strip()
            if "|" in raw_b:
                brand_part, date_part = [p.strip() for p in raw_b.split("|", 1)]
            else:
                brand_part, date_part = "", raw_b
            if brand_part:
                b_words = brand_part.upper().split()
                l1 = " ".join(b_words[:-1]) if len(b_words) >= 2 else brand_part.upper()
                l2 = b_words[-1] if len(b_words) >= 2 else ""
                f1 = _load_font(max(24, int(round(out_w * 0.034))))
                f2 = _load_font(max(30, int(round(out_w * 0.045))))
                rx = out_w - int(out_w * 0.045)
                ry = int(out_h * 0.055)
                bb1 = dr.textbbox((0, 0), l1, font=f1, stroke_width=3)
                dr.text(
                    (rx - (bb1[2] - bb1[0]), ry),
                    l1,
                    font=f1,
                    fill=white_rgba,
                    stroke_width=3,
                    stroke_fill=(0, 0, 0, 235),
                )
                if l2:
                    bb2 = dr.textbbox((0, 0), l2, font=f2, stroke_width=4)
                    dr.text(
                        (rx - (bb2[2] - bb2[0]), ry + (bb1[3] - bb1[1]) + 4),
                        l2,
                        font=f2,
                        fill=accent_rgba,
                        stroke_width=4,
                        stroke_fill=(0, 0, 0, 240),
                    )
            if date_part:
                _draw_skewed_pill(
                    dr,
                    date_part.upper(),
                    x=int(out_w * 0.035),
                    y=vy + vid_h - int(out_h * 0.042),
                    font_px=max(20, int(round(out_w * 0.027))),
                    skew_px=11,
                )
    else:  # tiktok_news_60s
        if frame_badge_text.strip():
            _draw_skewed_pill(
                dr,
                frame_badge_text.strip().upper(),
                x=int(out_w * 0.032),
                y=vy + vid_h - int(out_h * 0.024),
                font_px=max(20, int(round(out_w * 0.028))),
                skew_px=12,
            )

    # Top Text (`frame_top_text`) in blurred header band above inner video
    if frame_top_text.strip():
        is_left_attr = preset in ("tiktok_news_60s", "tiktok_hanoinews") and len(frame_top_text.strip()) <= 36
        top_cy = vy - int(out_h * (0.048 if is_left_attr else (0.095 if preset == "tiktok_trending_glow" else 0.072)))
        _draw_two_color_block(
            dr,
            frame_top_text.strip().upper() if is_left_attr else frame_top_text.strip(),
            int(out_w * 0.045),
            int(out_w * (0.72 if (preset == "tiktok_hanoinews" and "|" in frame_badge_text) else 0.955)),
            top_cy,
            max_font_px=max(26, int(round(out_w * (0.035 if is_left_attr else 0.044)))),
            min_font_px=20,
            max_chars_line=25,
            base_rgba=white_rgba,
            accent_rgba=accent_rgba,
            stroke_px=max(3, int(round(out_w * 0.0042))),
            auto_highlight=True,
            align="left" if is_left_attr else "center",
        )

    # Bottom Headline (`frame_bottom_text`) in blurred lower band
    if frame_bottom_text.strip():
        bot_zone_top = vy + vid_h + int(out_h * 0.055)
        bot_cy = min(int(out_h * 0.87), bot_zone_top + int(out_h * 0.055))
        _draw_two_color_block(
            dr,
            frame_bottom_text.strip(),
            int(out_w * 0.045),
            int(out_w * 0.955),
            bot_cy,
            max_font_px=max(28, int(round(out_w * 0.044))),
            min_font_px=21,
            max_chars_line=25,
            base_rgba=white_rgba,
            accent_rgba=accent_rgba,
            stroke_px=max(4, int(round(out_w * 0.0045))),
            auto_highlight=True,
            align="center",
        )

    overlay_path = work_dir / "frame_overlay.png"
    deco.save(overlay_path)
    return FrameLayoutPlan(
        needs_framing=True,
        is_motion_bg=True,
        fit_mode="crop_fill",
        out_w=out_w,
        out_h=out_h,
        vid_x=vx,
        vid_y=vy,
        vid_w=vid_w,
        vid_h=vid_h,
        corner_radius=12 if preset == "tiktok_trending_glow" else 0,
        backdrop_png=None,
        overlay_png=overlay_path,
        mask_png=None,
    )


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
    viral_frame_preset: str = "none",
    frame_badge_text: str = "",
    frame_bar_color: str = "#C93333",
    frame_accent_color: str = "#F5D033",
) -> FrameLayoutPlan:
    if viral_frame_preset and viral_frame_preset != "none":
        return _build_viral_social_preset_plan(
            work_dir=work_dir,
            src_w=src_w,
            src_h=src_h,
            preset=viral_frame_preset,
            output_res=output_res,
            frame_top_text=frame_top_text,
            frame_bottom_text=frame_bottom_text,
            frame_badge_text=frame_badge_text,
            frame_bar_color=frame_bar_color,
            frame_accent_color=frame_accent_color,
        )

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
        vid_w = max(64, min(out_w, int(round(out_w * inset_factor)) // 2 * 2))
        vid_h = max(64, min(out_h, int(round(out_h * inset_factor)) // 2 * 2))
    else:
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

    has_visible_margin = (vid_w < out_w - 12) or (vid_h < out_h - 12)
    rad = max(0, min(int(min(vid_w, vid_h) * 0.12), int(corner_radius)))

    motion_styles = {"ambient_blur", "yt_modern_glass", "split_3panel"}
    is_motion = (frame_style in motion_styles) and (custom_bg_image is None)

    backdrop_path: Optional[Path] = None
    overlay_path: Optional[Path] = None
    mask_path: Optional[Path] = None

    if rad > 0:
        mask_im = Image.new("L", (vid_w, vid_h), 0)
        ImageDraw.Draw(mask_im).rounded_rectangle((0, 0, vid_w - 1, vid_h - 1), radius=rad, fill=255)
        mask_path = work_dir / "frame_rmask.png"
        mask_im.save(mask_path)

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

    deco = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    if is_motion and has_visible_margin:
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

    acc_r, acc_g, acc_b = _hex_to_rgb(frame_accent_color, (245, 208, 51))
    accent_rgba = (acc_r, acc_g, acc_b, 255)

    # 5. 2-Color Rich Text Top Header & Bottom Strip neatly centered in surrounding margins!
    if frame_top_text.strip():
        top_space = vy
        f_sz = max(22, min(int(out_h * 0.038), max(24, int(top_space * 0.48))))
        cy_t = max(f_sz // 2 + 16, vy // 2) if vy >= f_sz + 18 else int(out_h * 0.052)
        _draw_two_color_single_line(
            dr,
            frame_top_text.strip(),
            int(out_w * 0.04),
            int(out_w * 0.96),
            cy_t,
            max_font_px=f_sz,
            min_font_px=18,
            base_rgba=(255, 255, 255, 255),
            accent_rgba=accent_rgba,
            stroke_px=3,
            auto_highlight=True,
        )

    if frame_bottom_text.strip():
        bot_space = out_h - (vy + vid_h)
        f_sz = max(20, min(int(out_h * 0.034), max(22, int(bot_space * 0.44))))
        cy_b = (vy + vid_h + bot_space // 2) if bot_space >= f_sz + 14 else int(out_h * 0.945)
        _draw_two_color_single_line(
            dr,
            frame_bottom_text.strip(),
            int(out_w * 0.04),
            int(out_w * 0.96),
            cy_b,
            max_font_px=f_sz,
            min_font_px=18,
            base_rgba=(255, 255, 255, 255),
            accent_rgba=accent_rgba,
            stroke_px=3,
            auto_highlight=True,
        )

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
