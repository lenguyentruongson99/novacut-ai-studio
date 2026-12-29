"""Local title templates for NovaCut's illustrated listening series."""
from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw, ImageFont, UnidentifiedImageError

from ..frame_designer import load_system_font

LABELS = {
    "de": "DEUTSCH", "vi": "TIẾNG VIỆT", "en": "ENGLISH", "fr": "FRANÇAIS",
    "es": "ESPAÑOL", "it": "ITALIANO", "pt": "PORTUGUÊS", "ja": "日本語", "zh": "中文", "ko": "한국어",
}
TAGS = {
    "de": "Geschichten zum Hören", "vi": "Truyện luyện nghe", "en": "Listening stories",
    "fr": "Histoires à écouter", "es": "Historias para escuchar", "it": "Storie da ascoltare",
    "pt": "Histórias para ouvir", "ja": "物語で聞く練習", "zh": "故事听力练习", "ko": "이야기로 듣기 연습",
}
CJK = set(("zh", "ja", "ko"))


def artwork(path: Path, size=(1280, 720)):
    try:
        with Image.open(path, formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 24_000_000 or min(im.size) < 96 or getattr(im, "is_animated", False):
                raise ValueError("Chọn một ảnh tĩnh, cạnh ngắn từ 96 px, tối đa 24 megapixel.")
            return ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), size, method=Image.Resampling.LANCZOS)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("Ảnh không đọc được. Hãy dùng JPG, PNG hoặc WebP.") from exc


def _font(size, lang, heavy=False):
    if lang in CJK:
        if sys.platform == "darwin":
            names = {"ja":"ヒラギノ角ゴシック W8.ttc", "zh":"Hiragino Sans GB.ttc", "ko":"AppleSDGothicNeo.ttc"}
            choices = [Path("/System/Library/Fonts")/names[lang], Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf")]
        elif sys.platform == "win32":
            root = Path(os.environ.get("WINDIR", r"C:\Windows"))/"Fonts"
            choices = [root/n for n in {"zh":("msyhbd.ttc","msyh.ttc","simsun.ttc"),
                                          "ja":("YuGothB.ttc","meiryob.ttc","msgothic.ttc"),
                                          "ko":("malgunbd.ttf","malgun.ttf","gulim.ttc")}[lang]]
        else:
            choices = [Path("/usr/share/fonts")/folder/("NotoSansCJK-"+weight+".ttc")
                       for folder in ("opentype/noto","google-noto-cjk","noto-cjk") for weight in ("Bold","Regular")]
        for item in choices:
            if item.is_file():
                index = {"ko":1,"zh":2,"ja":0}[lang] if item.name.startswith("NotoSansCJK") else 0
                return ImageFont.truetype(str(item), size, index=index)
        raise ValueError("Thiếu phông chữ " + LABELS[lang] + ". Cài phông Noto Sans CJK hoặc gói ngôn ngữ tương ứng.")
    if heavy and sys.platform == "darwin":
        path = Path("/System/Library/Fonts/Supplemental/Arial Black.ttf")
        if path.is_file() and lang != "vi":
            return ImageFont.truetype(str(path),size)
    return load_system_font(size, bold=True, family="heavy_meme" if heavy and lang!="vi" else "modern_bold")


def _layout(text, lang, width):
    # Measure actual ink bounds including diacritics. Shrink and reflow instead
    # of truncating long words or chopping titles at an arbitrary byte boundary.
    text = " ".join(unicodedata.normalize("NFC", text).upper().split())
    if not text: raise ValueError("Nhập tiêu đề ảnh bìa.")
    units = list(text) if lang in CJK else text.split()
    sep = "" if lang in CJK else " "
    for size in range(120, 21, -2):
        font = _font(size, lang, True)
        lines = []
        line = ""
        for unit in units:
            candidate = (line + sep + unit).strip()
            if font.getlength(candidate) > width and line:
                lines.append(line)
                line = unit
            else:
                line = candidate
        lines.append(line)
        if len(lines)>6 or any(font.getlength(s)>width for s in lines):
            continue
        boxes = [font.getbbox(s) for s in lines]
        step = max(round(1.01*size),max(b-t for l,t,r,b in boxes)+round(.12*size))
        if (len(lines)-1)*step + boxes[-1][3]-boxes[0][1] <= 355:
            return font,lines,step
    raise ValueError("Tiêu đề quá dài để đọc rõ trên ảnh bìa. Hãy chia từ dài hoặc đặt tiêu đề ngắn hơn.")


def draw_cover(image: Path, output: Path, lang: str, level: str, title: str):
    page = artwork(image)
    # Keep the right side free for the subject. The opposite side carries
    # typography in the same position across all language editions.
    shade = Image.new("L",(1280,1))
    shade.putdata([round(228 * max(0,min(1,(820-x)/605))**.83) for x in range(1280)])
    page = Image.composite(Image.new("RGB",page.size,(6,16,34)), page, shade.resize(page.size))
    d = ImageDraw.Draw(page)
    gold,ink,white = "#FFD34A","#0D1930","#FFFDF5"
    d.rounded_rectangle((58,63,171,138),radius=15,fill=gold)
    d.text((114,99),level,font=_font(51,"en",True),fill=ink,anchor="mm")
    d.text((195,99),LABELS[lang],font=_font(36,lang,True),fill=white,anchor="lm",stroke_width=1)
    font,lines,step=_layout(title,lang,598)
    y = 358 - (len(lines)-1)*step/2
    for i,s in enumerate(lines):
        color=gold if i==len(lines)-1 else white
        l,t,r,b=font.getbbox(s)
        pos=(54-l,round(y-(t+b)/2))
        d.text((pos[0]+3,pos[1]+7),s,font=font,fill=ink,stroke_width=5,stroke_fill=ink)
        d.text(pos,s,font=font,fill=color,stroke_width=2 if lang=="vi" else 1,stroke_fill=color)
        y+=step
    d.line((63,580,151,580),fill=gold,width=5)
    for k,height in enumerate((13,27,18,41,25,36,11)):
        x=65+k*8
        d.rounded_rectangle((x,634-height//2,x+4,634+height//2),radius=2,fill=gold)
    d.text((141,632),TAGS[lang],font=_font(31,lang),anchor="lm",fill=white)
    page.save(output,"JPEG",quality=94,subsampling=0,optimize=True)
