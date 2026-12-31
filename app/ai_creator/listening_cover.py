"""Local title templates for NovaCut's illustrated listening series."""
from __future__ import annotations

import os
import sys
import unicodedata
from functools import lru_cache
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


def _classic_cover(image: Path, output: Path, lang: str, level: str, title: str):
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


PODCAST_TAGS = {
    "de": "Deutsch-Podcast", "vi": "Podcast luyện nghe", "en": "Listening Podcast",
    "es": "Podcast en español", "it": "Podcast in italiano", "pt": "Podcast em português",
    "fr": "Podcast en français", "ja": "日本語ポッドキャスト", "ko": "한국어 팟캐스트", "zh": "中文播客",
}


@lru_cache(maxsize=36)
def _display_font(size, lang, weight=900):
    if lang in CJK:
        return _font(size,lang,True)
    # Montserrat includes Vietnamese marks in the same face as the Latin titles.
    # The unmodified font and its OFL are distributed alongside this module.
    font = ImageFont.truetype(str(Path(__file__).with_name("Montserrat.ttf")), size)
    font.set_variation_by_axes([weight])
    return font


def _story_lines(title, lang):
    text = " ".join(unicodedata.normalize("NFC",title).upper().split())
    if not text:
        raise ValueError("Nhập tiêu đề ảnh bìa.")
    # A short hook reads best on a single line. For a longer title balance
    # both lines by rendered width, including marks and wide glyphs.
    units = list(text) if lang in CJK else text.split()
    joiner = "" if lang in CJK else " "
    def widths(f):
        return [f.getlength(s) for s in units], f.getlength(joiner)
    measure = _display_font(100,lang)
    total = measure.getlength(text)
    options = [[text]]
    if total > 1430 and len(units)>1:
        spans,space = widths(measure)
        target = sum(spans)+space*(len(units)-1)
        cuts = [(abs(sum(spans[:i])+space*(i-1)-(target-space)/2),i) for i in range(1,len(units))]
        i = min(cuts)[1]
        options.insert(0,[joiner.join(units[:i]).strip(),joiner.join(units[i:]).strip()])
    for rows in options:
        size = min(102 if len(rows)==1 else 72, int(86900/max(1, max(measure.getlength(s) for s in rows))))
        while size>=30:
            font = _display_font(size,lang)
            boxes = [font.getbbox(s) for s in rows]
            h = sum(b-t for l,t,r,b in boxes)
            if h <= (112 if len(rows)==1 else 135) and max(r-l for l,t,r,b in boxes)<=871:
                return font,rows,boxes
            size -= 1
    raise ValueError("Tiêu đề bìa quá dài. Đặt tiêu đề ngắn hơn để đọc rõ trên điện thoại.")


def _center(draw, xy, label, font, fill, stroke=0, edge=None):
    l,t,r,b = font.getbbox(label)
    draw.text((round(xy[0]-(l+r)/2), round(xy[1]-(t+b)/2)), label, font=font,
              fill=fill, stroke_width=stroke, stroke_fill=edge or fill)


def _badge(page, level):
    # Draw the circular badge at double resolution so the rings stay
    # smooth on the 1280px export, including when reduced to phone size.
    badge = Image.new("RGBA",(696,696))
    d = ImageDraw.Draw(badge)
    d.ellipse((46,52,654,660),fill=(46,28,26,72))
    d.ellipse((47,47,649,649),fill="#fffefa")
    for box,start,end,w in [((30,34,665,667),-138,178,6),((20,44,678,657),30,289,4),
                            ((39,13,665,680),155,402,4),((12,25,688,684),244,353,3)]:
        d.arc(box,start,end,fill=(255,255,255,246),width=w)
    size=370
    font = _display_font(size,"en")
    if font.getlength(level)>538:
        font=_display_font(int(size*538/font.getlength(level)),"en")
    _center(d,(348,354),level,font,"#ffd43d",14,"#fff1a4")
    _center(d,(348,348),level,font,"#ffac00",5,"#ffd538")
    small=badge.resize((348,348),Image.Resampling.LANCZOS)
    page.paste(small,(3,360),small)


def _language_chip(draw,lang):
    label=LABELS[lang]
    font=_display_font(40,lang,900)
    width=round(font.getlength(label))
    x=1259-107-width
    draw.rounded_rectangle((x,16,1259,92),radius=23,fill="#112750",outline="#fffdf3",width=3)
    _center(draw,(x+22+width/2,54),label,font,"#ffffff",1 if lang in CJK else 0)
    # Small original headphones mark; keep the language readable at a glance.
    draw.ellipse((1191,23,1252,84),fill="#ffcc36")
    draw.arc((1202,35,1240,74),180,360,fill="#102753",width=6)
    for left in (1202,1229):
        draw.rounded_rectangle((left,52,left+11,69),radius=4,fill="#102753")


def draw_cover(image: Path, output: Path, lang: str, level: str, title: str, *, style="story"):
    if style=="classic":
        return _classic_cover(image,output,lang,level,title)
    if style!="story":
        raise ValueError("Kiểu ảnh bìa chưa được hỗ trợ.")
    page=artwork(image)
    fade=Image.new("L",(1,720))
    fade.putdata([round(169*(max(0,y-355)/365)**1.02) for y in range(720)])
    page=Image.composite(Image.new("RGB",page.size,"#1b1123"),page,fade.resize(page.size))
    _badge(page,level)
    draw=ImageDraw.Draw(page)
    _language_chip(draw,lang)
    font,rows,boxes=_story_lines(title,lang)
    heights=[b-t for l,t,r,b in boxes]
    gap=max(11,round(font.size*.23))
    y=551-sum(heights)-gap*(len(rows)-1)
    for row,h in zip(rows,heights):
        center=round(y+h/2)
        outline=max(4,round(font.size*.081))
        _center(draw,(802,center+5),row,font,"#252237",outline+2)
        _center(draw,(802,center),row,font,"#fcfefa",outline)
        _center(draw,(802,center),row,font,"#00bade",2 if lang in CJK else 0)
        y+=h+gap
    _center(draw,(802,599),PODCAST_TAGS[lang],_display_font(48,lang,850),"#ffffff",3,"#3e3039")
    _center(draw,(802,660),"dethitiengduc.net",_display_font(34,"en",750),"#fff7e5",2,"#322331")
    page.save(output,"JPEG",quality=95,subsampling=0,optimize=True)
