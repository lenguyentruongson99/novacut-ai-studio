"""What If display faces, adaptive wrapping and frame-aligned subtitle phrases.

Kanit ExtraBold comes unmodified from google/fonts/ofl/kanit (Kanit-OFL.txt).
Kanit includes both Thai and Latin. Never render the marks in a separate face.
"""
from __future__ import annotations

from functools import lru_cache
import math
import os
from pathlib import Path
import re
import threading
import unicodedata

from PIL import Image, ImageFont, features

from .listening_cover import _display_font

_THAI = re.compile("[\u0e00-\u0e7f]")
_KANIT = Path(__file__).with_name("Kanit-ExtraBold.ttf")
_LOCAL = threading.local()


def is_thai(text):
    return _THAI.search(text) is not None


@lru_cache(maxsize=1)
def _font_data():
    return _KANIT.read_bytes()


@lru_cache(maxsize=384)
def _glyph(index, size):
    # The glyph slot is mutable. A render and an independent thumbnail request
    # must not share a FreeType face even when reading the same font file.
    import freetype
    import numpy as np

    if not hasattr(_LOCAL, "face"):
        _LOCAL.face = freetype.Face.from_bytes(_font_data())
    face = _LOCAL.face
    face.set_pixel_sizes(0, size)
    face.load_glyph(index, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
    bitmap = face.glyph.bitmap
    alpha = np.asarray(bitmap.buffer, dtype=np.uint8).reshape(bitmap.rows, bitmap.pitch)
    return face.glyph.bitmap_left, face.glyph.bitmap_top, alpha[:, :bitmap.width]


@lru_cache(maxsize=512)
def _shape(text, size):
    import uharfbuzz as hb

    if not hasattr(_LOCAL, "hbface"):
        _LOCAL.hbface = hb.Face(_font_data())
    hbfont = hb.Font(_LOCAL.hbface)
    hbfont.scale = (size * 64, size * 64)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    if is_thai(text):
        # Even a sentence starting with a Latin character needs Thai GSUB
        # and mark positioning for sara am, tall consonants and stacked marks.
        buf.script = "Thai"
        buf.language = "th"
    hb.shape(hbfont, buf)
    pen, glyphs = 0, []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions or []):
        glyphs.append((info.codepoint, round((pen + pos.x_offset) / 64), -round(pos.y_offset / 64)))
        pen += pos.x_advance
    return pen / 64, glyphs


class _ShapedKanit(ImageFont.FreeTypeFont):
    """Pillow font adapter for builds lacking libraqm, including macOS wheels."""

    def getlength(self, text, *args, **kwargs):
        return _shape(text, self.size)[0]

    def _layout(self, text, stroke_width, anchor):
        advance, glyphs = _shape(text, self.size)
        tiles = []
        left, right, top, bottom = 0, round(advance), 0, 0
        for index, x, y in glyphs:
            dx, dy, pixels = _glyph(index, self.size)
            if not pixels.size:
                continue
            x += dx
            y -= dy
            tiles.append((x, y, pixels))
            left = min(left, x)
            right = max(right, x + pixels.shape[1])
            top = min(top, y)
            bottom = max(bottom, y + pixels.shape[0])
        h, v = anchor or "la"
        ascent, descent = self.getmetrics()
        dx = {"l": 0, "m": -round(advance / 2), "r": -round(advance)}[h]
        dy = {"a": ascent, "s": 0, "m": (ascent - descent) // 2, "d": -descent,
              "t": -top, "b": -bottom}[v]
        r = math.ceil(stroke_width)
        box = (left + dx - r, top + dy - r, right + dx + r, bottom + dy + r)
        return box, (r - left, r - top), tiles

    def getbbox(self, text, mode="", direction=None, features=None, language=None,
                stroke_width=0, anchor=None, **kwargs):
        return self._layout(text, stroke_width, anchor)[0]

    def getmask2(self, text, mode="", direction=None, features=None, language=None,
                 stroke_width=0, anchor=None, *args, **kwargs):
        import numpy as np

        (l, t, r, b), (dx, dy), tiles = self._layout(text, stroke_width, anchor)
        mask = np.zeros((b-t, r-l), dtype=np.uint8)
        for x, y, pixels in tiles:
            h, w = pixels.shape
            target = mask[y+dy:y+dy+h, x+dx:x+dx+w]
            np.maximum(target, pixels, out=target)
        if stroke_width and tiles:
            import cv2
            d = math.ceil(stroke_width) * 2 + 1
            mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))
        return Image.fromarray(mask).im, (l, t)


@lru_cache(maxsize=32)
def _thai_font(size):
    if features.check("raqm"):
        return ImageFont.truetype(str(_KANIT), size, layout_engine=ImageFont.Layout.RAQM)
    return _ShapedKanit(str(_KANIT), size)


def font(size, lang="vi", text=""):
    """Use Kanit when Thai is requested or occurs within a mixed-script line."""
    size = max(1, round(size))
    if lang == "th" or is_thai(text):
        return _thai_font(size)
    return _display_font(size, lang)


@lru_cache(maxsize=256)
def _units(text):
    """Break at dictionary boundaries only, retaining original spacing."""
    if not is_thai(text):
        # French spaces before ! ? : and ; stay with the preceding word.
        parts = []
        for token in re.findall(r"\s*\S+", text):
            if parts and (token.lstrip()[0] in ".,!?;:%…)]}”’»" or
                          parts[-1][-1] in "¿¡«“‘[("):
                parts[-1] += token
            else:
                parts.append(token)
        return tuple(parts)
    # Only the dictionary shipped in the wheel is used. Avoid creating a
    # user-wide corpus directory or requesting an internet connection.
    if "PYTHAINLP_READ_MODE" not in os.environ:
        os.environ.setdefault("PYTHAINLP_READ_ONLY", "1")
    os.environ.setdefault("PYTHAINLP_OFFLINE", "1")
    from pythainlp.tokenize import word_tokenize
    pieces = []
    space = ""
    for run in re.findall(r"[\u0e00-\u0e7f]+|[^\u0e00-\u0e7f\s]+|\s+", text):
        if run.isspace():
            space += run
            continue
        parts = word_tokenize(run, engine="newmm-safe") if is_thai(run) else [run]
        if "".join(parts) != run:
            parts = [run]
        for part in parts:
            if not part:
                continue
            attached = (unicodedata.category(part[0]).startswith("M")
                        or part[0] in "ๆฯะาำ.,!?;:%…)]}”’"
                        or (pieces and pieces[-1][-1] in "(“‘[¿¡เแโใไ"))
            if pieces and attached:
                pieces[-1] += space + part
            else:
                pieces.append(space + part)
            space = ""
    return tuple(pieces)


def _score(units, index, target):
    left = "".join(units[:index]).strip()
    penalty = 14 if index == len(units) - 1 else 0
    if left.endswith((".", ",", "?", "!", ":", "…")):
        penalty -= 12
    elif is_thai(left) and units[index].startswith(" "):
        penalty -= 6
    return abs(len(left) - target) + penalty


def chunks(text, start, end):
    """Split long spoken phrases without dropping words or rounding off frames."""
    words = _units(text.strip())
    phrases = []
    while len("".join(words).strip()) > 33:
        target = min(27, len("".join(words).strip()) * .5)
        cuts = []
        for i in range(1, len(words)):
            if len("".join(words[:i]).strip()) > 33:
                break
            cuts.append(i)
        cut = min(cuts, key=lambda i: _score(words, i, target)) if cuts else 1
        phrases.append("".join(words[:cut]).strip())
        words = words[cut:]
    if words:
        phrases.append("".join(words).strip())
    if len(phrases) > end - start:
        return [(start, end, text)]
    total = sum(map(len, phrases))
    cues, cursor, weight = [], start, 0
    for i, phrase in enumerate(phrases):
        weight += len(phrase)
        boundary = round(start + (end - start) * weight / total)
        boundary = max(cursor + 1, min(boundary, end - (len(phrases) - i - 1)))
        cues.append((cursor, boundary, phrase))
        cursor = boundary
    return cues


def line_step(face, lines):
    """Keep stacked vowels, tone marks and descenders clear of adjacent rows."""
    if not any(is_thai(line) for line in lines):
        return math.ceil(face.size * 1.32)
    boxes = [face.getbbox(line) for line in lines]
    tallest = max(box[3] - box[1] for box in boxes)
    return math.ceil(max(face.size * 1.45, tallest + face.size * .18))


def wrap(text, width, height, size):
    """Fit whole words and their marks within the available pixel area."""
    text = text.strip()
    words = _units(text)
    size = round(size)
    while size >= 5:
        face = font(size, text=text)
        lines = []
        for word in words:
            if lines and face.getlength(lines[-1] + word) <= width:
                lines[-1] += word
            else:
                lines.append(word.strip())
        if (len(lines) * size * 1.32 <= height
                and all(face.getlength(s) <= width for s in lines)):
            if len(lines) == 2 and is_thai(text):
                options = sorted(range(1, len(words)), key=lambda i: _score(words, i, len(text) * .5))
                for i in options:
                    candidate = ["".join(words[:i]).strip(), "".join(words[i:]).strip()]
                    if max(map(face.getlength, candidate)) <= width:
                        lines = candidate
                        break
            boxes = [face.getbbox(line) for line in lines]
            if (len(lines) * line_step(face, lines) <= height and
                    all(b[2] - b[0] <= width for b in boxes)):
                return face, lines
        size -= max(1, size // 12)
    raise ValueError("Một cụm chữ quá dài. Hãy thêm khoảng trắng hoặc rút gọn.")
