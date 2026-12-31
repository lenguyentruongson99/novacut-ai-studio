"""Language-aware 16:9 key art for the What If studio.

The six illustrated backgrounds ship without words. All lettering stays
editable, including when a viewer supplies a title in another language.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import get_args
import math
import unicodedata

from PIL import Image, ImageDraw, ImageOps

from . import whatif_3d, whatif_type as typography
from .whatif_script import Hero, Language, _PLOTS

LANGS = get_args(Language)
CATALOG = {p.beats[0].action: dict(zip(LANGS, p.titles)) for p in _PLOTS}
ART = Path(__file__).with_name("whatif_art")
WIDTH, HEIGHT = 1280, 720
INK = "#0B1028"
LABELS = {
    "vi": ("NẾU NHƯ…", "#FF435E", "#FFE236"),
    "de": ("WAS WÄRE, WENN…", "#FF5345", "#FFD737"),
    "en": ("WHAT IF…", "#FF3D78", "#50F6E8"),
    "th": ("ถ้าเกิดว่า…", "#FF4969", "#FFDD39"),
    "es": ("¿Y SI…?", "#FB423A", "#FFE12C"),
    "fr": ("ET SI…", "#2977FF", "#74FAFF"),
}
# Deliberate breaks for the 36 translated titles. Only apply when all of
# the words still match the actual title, including punctuation and accents.
_BREAKS = {
    "float": ("Vỗ tay|là bay!", "Klatschen|und|abheben!", "One clap|and you|fly!",
              "ตบมือ|แล้วบิน!", "¡Aplaude|y vuela!", "Tape des|mains|et vole !"),
    "magnet": ("Nam châm|tìm|chìa khóa", "Magnet|auf|Schlüsselsuche", "The|magnetic|key hunt",
               "แม่เหล็ก|หากุญแจ", "¡Soy un|imán!", "Un aimant|humain !"),
    "shrink": ("Chuyến đi|dài nhất|phòng", "Die längste|Reise durchs|Zimmer", "The great|rug|expedition",
               "จิ๋วเท่า|นิ้วโป้ง!", "¡Diminuto!", "Tout|petit !"),
    "grow": ("Cao thêm|sau mỗi|lời khen", "Ein|Kompliment|zu viel", "One|compliment|too many",
             "ยิ่งชม|ยิ่งสูง!", "¡No paro|de crecer!", "Je grandis|trop !"),
    "freeze": ("Thêm|năm phút|nữa", "Nur noch|fünf|Minuten", "Just five|more|minutes",
               "ขออีก|ห้านาที", "Cinco|minutos|más", "Encore|cinq|minutes"),
    "jump": ("Cú nhảy|đón|xe buýt", "Mit einem|Sprung|zum Bus", "One leap|to the|bus stop",
             "โดดไป|ขึ้นรถ!", "¡De un|salto|al bus!", "Un bond|vers|le bus !"),
}
# The hand, shoe or hair silhouette starts at different positions per scene.
_LIMIT = dict(float=505, freeze=512, grow=563, jump=497, magnet=437, shrink=570)


def key_shot(story):
    shots = story["shots"]
    return next((i for i, s in enumerate(shots) if s["action"] in _BREAKS),
                next((i for i,s in enumerate(shots) if s["action"] not in ("normal","surprise")),0))


def variants(story):
    """Only use a catalogue translation for a known title and matching story."""
    lang = story["language"]
    titles = {lang: story["title"]}
    action = story["shots"][key_shot(story)]["action"]
    standard = CATALOG.get(action, {})
    if story.get("titles") is not None:
        titles.update(story["titles"])
        titles[lang] = story["title"]
    elif standard.get(lang) == story["title"]:
        titles.update(standard)
    return titles


def _background(story):
    hero = story["hero"]
    i = key_shot(story)
    shot = story["shots"][i]
    action = shot["action"]
    default = Hero()
    if action in _BREAKS and all(hero[k].lower() == getattr(default,k).lower()
                                 for k in ("shirt","hair","skin")):
        path = ART / (action+".png")
        if path.is_file():
            with Image.open(path) as image:
                return ImageOps.fit(image.convert("RGB"),(WIDTH,HEIGHT),Image.Resampling.LANCZOS), _LIMIT[action]
    # For custom colours or movements, stage a new high resolution portrait
    # so the artwork still depicts the actual character.
    focus = dict(shot, camera="medium" if action in ("ball","jump","grow","magnet") else "close")
    t = .54 if action != "ball" else .42
    seconds = sum(s["seconds"] for s in story["shots"][:i]) + t*shot["seconds"]
    rgb = whatif_3d.render_frame(focus,t,seconds,hero,960,HEIGHT)
    page = Image.new("RGB",(WIDTH, HEIGHT),INK)
    fill = ImageDraw.Draw(page)
    for y in range(HEIGHT):
        fill.line((0,y,WIDTH,y),fill=(12+int(23*y/HEIGHT),24+int(15*y/HEIGHT),59+int(40*y/HEIGHT)))
    matte = Image.new("L",(960,1))
    matte.putdata([round(255*min(1,x/360)**1.6) for x in range(960)])
    page.paste(Image.fromarray(rgb),(320,0),matte.resize((960,HEIGHT)))
    return page, 550


def _lines(title, lang, action, limit):
    if action in _BREAKS:
        rows = _BREAKS[action][LANGS.index(lang)].upper().split("|")
        if ("".join(rows) if lang=="th" else " ".join(rows)) == title:
            return rows
    _, lines = typography.wrap(title,limit,385,139)
    return lines


@lru_cache(maxsize=128)
def _face(size,thai):
    return typography.font(size,"th" if thai else "vi")


def _fit(text, w, h):
    thai = typography.is_thai(text)
    # Measure ink, not code points. HarfBuzz positions stacked Thai vowels.
    base = _face(96,thai)
    l,t,r,b = base.getbbox(text)
    size = min(222,max(4,math.floor(96*min(w/max(1,r-l),h/max(1,b-t)))))
    while size>3:
        face = _face(size,thai)
        box = face.getbbox(text)
        if box[2]-box[0]<=w and box[3]-box[1]<=h:
            return face,box
        size-=1
    raise ValueError("Tiêu đề ảnh bìa quá dài. Hãy chọn một câu ngắn hơn.")


def _lettering(title,lang,action,limit):
    label, badge, color = LABELS[lang]
    title = unicodedata.normalize("NFC",title).upper()
    rows = _lines(title,lang,action,limit)
    # Balance the title block while allowing the most important word to pop.
    gap = 17 if len(rows) < 4 else 10
    line_height = min(172, (384-(len(rows)-1)*gap)//len(rows))
    specs = []
    for i,line in enumerate(rows):
        short = line.lower() in ("und","the","auf","vers","and","nữa","rug","đón","tìm","fünf","cinq","ein","one")
        target = int(line_height*(.69 if short and len(rows)>2 else 1))
        face, box = _fit(line,limit, target)
        specs.append((line,face,box))
    block_h = sum(b-t for _,_,(_,t,_,b) in specs) + gap*(len(specs)-1)
    pad = 36
    layer = Image.new("RGBA",(limit+pad*2,HEIGHT),(0,0,0,0))
    draw = ImageDraw.Draw(layer)
    x = pad
    y = 368 - block_h//2 + 27
    face, (l,t,r,b) = _fit(label, min(351,limit-50),36 if lang=="th" else 30)
    top = y - 95
    band = (x,top,x+r-l+40,top+61)
    draw.rounded_rectangle((x,top+5,band[2],top+66),radius=13,fill=INK)
    draw.rounded_rectangle(band,radius=13,fill=badge)
    draw.text((x+20-l,top+(61-b+t)//2-t),label,font=face,fill="white")
    for i,(line,face,(l,t,r,b)) in enumerate(specs):
        stroke = min(11,max(2,round(face.size*.061)))
        ink = color if i==len(specs)-1 else "#FFFEFA"
        # An offset ink edge keeps the lettering readable at feed size.
        draw.text((x-l+2,y-t+max(4,stroke)),line,font=face,fill=INK,
                  stroke_width=stroke+1,stroke_fill=INK)
        draw.text((x-l,y-t),line,font=face,fill=ink,stroke_width=stroke,stroke_fill=INK)
        y += b-t+gap
    return layer.rotate(3.8,resample=Image.Resampling.BICUBIC,expand=False)


def create_cover(story,brand,dest,*,background=None):
    base, limit = background or _background(story)
    page = base.copy()
    action = story["shots"][key_shot(story)]["action"]
    overlay = _lettering(story["title"], story["language"], action, limit)
    page.paste(overlay,(18,0),overlay)
    if brand:
        draw = ImageDraw.Draw(page)
        face,(l,t,r,b) = _fit(brand, min(510,limit),30)
        draw.text((52-l,655-t),brand,font=face,fill="white",stroke_width=3,stroke_fill=INK)
    page.save(dest,format="JPEG",quality=95,subsampling=0,optimize=True)


def create_set(story,brand,work,progress):
    from zipfile import ZipFile
    bg = _background(story)
    names = []
    items = variants(story)
    for i,(lang,title) in enumerate(items.items()):
        progress(5+90*i/len(items),f"Dựng ảnh bìa {lang.upper()} · {i+1}/{len(items)}")
        name = f"WhatIf-{lang}.jpg"
        create_cover(dict(story,title=title,language=lang),brand,work/name,background=bg)
        names.append(name)
    with ZipFile(work/"WhatIf-covers.zip","x") as bundle:
        for name in names:
            bundle.write(work/name,name)
    return names+["WhatIf-covers.zip"],{}

