from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from .video_engines import _fit_cover

MAC_UNICODE_FONT_FILE = Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf")


def generate_viral_thumbnail(
    source_image: Path,
    out_jpg: Path,
    title_text: str,
    badge_text: str = "AI STUDIO HD",
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Create an eye-catching YouTube/TikTok cover thumbnail with gradient vignette and crisp Unicode typography."""
    base = _fit_cover(Image.open(source_image), width, height).convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")

    # Smooth dark gradient along bottom 42% for crisp title legibility
    grad_start = int(height * 0.56)
    for y in range(grad_start, height):
        frac = (y - grad_start) / max(1, height - grad_start)
        alpha = int(215 * (frac ** 1.35))
        draw.line([(0, y), (width, y)], fill=(8, 11, 20, alpha))

    font_big_sz = max(32, int(min(width, height) * 0.068))
    font_sm_sz = max(18, int(min(width, height) * 0.032))
    try:
        if MAC_UNICODE_FONT_FILE.exists():
            font_big = ImageFont.truetype(str(MAC_UNICODE_FONT_FILE), font_big_sz)
            font_sm = ImageFont.truetype(str(MAC_UNICODE_FONT_FILE), font_sm_sz)
        else:
            font_big = ImageFont.load_default()
            font_sm = ImageFont.load_default()
    except Exception:
        font_big = ImageFont.load_default()
        font_sm = ImageFont.load_default()

    # Top-left glowing badge
    bx, by = 36, 34
    draw.rounded_rectangle((bx, by, bx + len(badge_text) * (font_sm_sz // 2 + 4) + 28, by + font_sm_sz + 18), radius=10, fill=(244, 63, 142, 225))
    draw.text((bx + 14, by + 7), badge_text, font=font_sm, fill=(255, 255, 255, 255))

    # Wrap title cleanly into up to 2 lines
    clean_title = (title_text or "AI Video Studio").strip()
    words = clean_title.split()
    lines: list[str] = []
    cur: list[str] = []
    max_chars = 26 if width >= height else 18
    for w in words:
        if len(" ".join(cur + [w])) <= max_chars or not cur:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
            if len(lines) == 2:
                break
    if cur and len(lines) < 2:
        lines.append(" ".join(cur))

    y_text = height - 44 - len(lines) * (font_big_sz + 12)
    for line in lines:
        # Shadow + bright text
        draw.text((40, y_text + 3), line, font=font_big, fill=(0, 0, 0, 230))
        draw.text((38, y_text), line, font=font_big, fill=(255, 248, 220, 255))
        y_text += font_big_sz + 10

    final_rgb = Image.alpha_composite(base, overlay).convert("RGB")
    final_rgb.save(out_jpg, format="JPEG", quality=93)
    return out_jpg
