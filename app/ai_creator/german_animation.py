"""Two original, articulated cartoon characters for the desktop dialogue renderer."""
from __future__ import annotations

import asyncio
import math
import tempfile
from pathlib import Path
from math import cos, sin, pi

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from ..config import ensure_ffmpeg
from ..frame_designer import load_system_font
from .film_dub import GERMAN_VOICES, RATE, TIMED_SCENE_SECONDS, _fit_voice, _place_turn
from .muse_pool import QueueError

FPS = 15
INK = "#233444"
PEARL = "#fff4d7"
GOLD = "#ffc35c"
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (900, 900),
         "4:3": (1024, 768), "3:4": (768, 1024)}
PLACES = {
    "cafe": "KAFFEEHAUS", "train": "HAUPTBAHNHOF", "job": "BÜRO", "market": "MARKT",
    "directions": "STADTMITTE", "rent": "WOHNUNG", "meet": "STADTPARK", "hotel": "HOTEL", "lost": "BERLIN",
}


class Pen:
    """Local coordinates, mirrored for the character facing left."""
    def __init__(self, draw, x=0, y=0, scale=1, direction=1, tilt=0):
        self.d, self.x, self.y = draw, x, y
        self.s, self.sign = scale, direction
        self.c, self.r = scale * cos(tilt), scale * sin(tilt)

    def point(self, x, y):
        return (round(self.x + self.sign * (x * self.c - y * self.r)), round(self.y + x * self.r + y * self.c))

    def oval(self, x, y, a, b, fill, line=None, w=2):
        x, y = self.point(x, y)
        a, b = round(self.s * a), round(self.s * b)
        self.d.ellipse((x-a, y-b, x+a, y+b), fill, line, max(1, round(self.s * w)))

    def path(self, color, *points, stroke=0):
        # A four-number entry is a quadratic control point and endpoint.
        coords = []
        for p in points:
            if len(p) == 2:
                x, y = p
                coords.append(self.point(x, y))
            else:
                a, b, u, v = p
                for i in range(1, 13):
                    t = i / 12
                    k = 1 - t
                    coords.append(self.point(k*k*x + 2*t*k*a + t*t*u, k*k*y + 2*t*k*b + t*t*v))
                x, y = u, v
        if stroke:
            self.d.line(coords, color, max(1, round(self.s*stroke)), joint="curve")
        else:
            self.d.polygon(coords, color)

    def limb(self, color, a, b, radius):
        self.path(color, a, b, stroke=2*radius)
        for p in (a, b):
            self.oval(*p, radius, radius, color)


def _face(p, woman, blink, mouth, brow):
    skin, shade, cheek, hair, shine = (
        ("#ffcca6", "#e48e72", "#f59880", "#693435", "#a74f37") if woman else
        ("#e59f74", "#b56752", "#d88566", "#203448", "#36536b")
    )
    if woman:
        p.oval(-69, -83, 51, 46, hair)
        p.oval(-74, -90, 41, 29, shine)
        p.path("#c96542", (-111,-89), (-88,-126,-58,-105), (-91,-106,-111,-89))
        p.oval(-59, -63, 44, 16, GOLD)
    p.oval(-5, -23, 90, 92, hair)
    p.path(shade, (-73,-36), (-62,-104,32,-87), (86,-77,81,0), (97,84,28,86),
           (-40,86,-63,50), (-75,12))
    p.path(skin, (-62,-40), (-48,-90,32,-85), (84,-72,80,-11), (82,21),
           (86,77,34,79), (-22,80,-48,42), (-66,5))
    p.oval(-66, 15, 20, 24, skin)
    p.path(shade, (-78,13), (-71,-2,-59,17), (-66,16,-65,24), stroke=4)
    if woman:
        p.path(hair, (-67,17), (-92,-90,-10,-99), (65,-116,85,-47), (46,-42,13,-75),
               (3,-33,-49,-23), (-54,6,-67,17))
        p.path(shine, (-78,-28), (-67,-94,13,-96), (-13,-52,-78,-28))
        p.path("#cb714b", (-59,-58), (-37,-85,-6,-86), stroke=5)
        p.path(shine, (15,-90), (62,-95,79,-56), (40,-65,15,-90))
        p.oval(-66,38,7,7,GOLD)
        p.oval(-66,49,5,8,PEARL)
    else:
        p.path(hair, (-65,11), (-91,-27,-74,-76), (-86,-99,-54,-100), (-33,-126,1,-113),
               (33,-137,65,-110), (104,-108,95,-78), (102,-46,64,-49),
               (23,-43,-12,-56), (-26,-38,-50,-36), (-54,6,-65,11))
        p.path(shine, (-49,-81), (-14,-122,55,-100), (88,-86,84,-78), (14,-87,-10,-76))
        p.path(shine, (-58,-42), (-80,-55,-67,-80), (-40,-64,-58,-42))
    for x, wide in ((-6, 1.), (57, .82)):
        p.oval(x-8, 30, 16*wide, 7, cheek)
        p.path(hair, (x-19*wide,-18-brow), (x,-29-brow,x+15*wide,-19-brow), stroke=5)
        if blink < .25:
            p.path(hair, (x-14,7), (x,14,x+13,6), stroke=3)
        else:
            p.oval(x, 5, 15*wide, 17*blink, "#fffaf0")
            p.oval(x+4, 5, 10*wide, 14*blink, hair)
            p.oval(x+5, 6, 7*wide, 10*blink, "#241f32")
            p.oval(x+8, 0, 3*wide, 3*blink, "#ffffff")
            p.path(hair, (x-15*wide,6), (x-6,-23*blink,x+14*wide,1), stroke=3)
        if not woman:
            p.oval(x, 7, 29*wide, 25, None, INK, 4)
            p.path(PEARL, (x-19*wide,-1), (x-14*wide,-8), stroke=2)
    if not woman:
        p.path(INK, (21,3), (27,-1,34,3), stroke=4)
        p.path(INK, (-35,2), (-63,-2), stroke=4)
    p.path(shade, (30,10), (34,19,42,22), (39,27,29,27), stroke=3)
    if mouth < .09:
        p.path("#81383a", (8,44), (25,57,48,43), stroke=4)
    else:
        m = 5 + mouth*17
        p.path("#632c3e", (8,41), (24,44,49,40), (44,42+m,29,42+m), (14,41+m,8,41))
        p.path("#fff9ed", (12,42), (31,45,46,41), (43,46,40,46), (18,49,12,42))
        if m > 11:
            p.path("#f47b81", (19,39+m), (28,30+m,39,39+m), (28,44+m,19,39+m))


def _actor(draw, x, y, scale, woman, active, t, mouth, phase, index, focus=None):
    sign = 1 if woman else -1
    tick = t + (0 if woman else .82)
    beat = sin(2*pi*phase)
    gesture = (sin(pi*phase)**2 * (.80 + .2*sin(6*pi*phase))) if active else 0
    # Timed turns come to the same listening pose at both ends. Breathing,
    # gaze and blinking run on the film clock, even after resuming a batch.
    emphasis = (1. if focus is None else focus) if active else 0.
    tilt = .032*sin(tick*3) + .055*beat*emphasis - .032*cos(tick*6)*(1-emphasis)
    sway = 6*sin(tick*2.4) + 9*gesture
    lift = 3*cos(tick*3.14) + 3*sin(tick*8)*(1-emphasis) + 5*beat*emphasis
    if focus is not None and not active:
        # A small acknowledging nod timed to the other person's last words.
        nod = sin(pi * min(1., max(0., (phase - .65) / .35))) ** 2
        tilt += .065 * nod
        lift += scale * 5 * nod
    p = Pen(draw, x+sign*sway*.4, y+lift*.4, scale, sign)
    jacket, dark, light, skin, shade = (
        ("#e76540", "#b13c36", "#ff9a5a", "#ffcca6", "#dc8165") if woman else
        ("#277e80", "#18515f", "#4bb4a7", "#e59f74", "#b56752")
    )
    # Back shoulder, shirt, cuff, collar, neck, then the face.
    p.limb(dark, (46,142), (77,228), 26)
    p.path(dark, (-104,370), (-88,146,-56,123), (-32,102,22,108), (71,112,77,177),
           (89,247), (94,370))
    p.path(jacket, (-97,370), (-85,146,-55,123), (-14,95,41,116), (70,132,75,173), (79,370))
    p.path(light, (-79,153), (-68,108,1,109), (-43,122,-79,153))
    p.path(PEARL, (-28,115), (8,105,38,113), (26,226), (20,235))
    p.path(skin, (-29,56), (22,57), (29,116), (16,146,-17,125), (-27,113))
    p.path(shade, (-28,58), (20,62), (26,100), (-9,100,-28,73))
    if woman:
        p.path("#f8b94c", (-46,101), (10,130,47,106), (48,134), (3,161,-48,123))
        p.path("#fdda79", (-42,104), (-22,119,30,118), (-9,131,-42,104))
        p.path("#f8b94c", (-22,132), (-5,146,-7,196), (6,184), (17,153,-3,136))
    else:
        p.path(light, (-44,102), (-27,99), (15,139), (-13,155))
        p.path(light, (28,100), (46,114), (48,145), (15,139))
        p.path(dark, (15,142), (20,335), stroke=3)
        for i in range(4):
            p.oval(27,166+38*i,3,3,PEARL)
    face = Pen(draw, x+sign*sway, y+lift, scale, sign, tilt)
    blink_clock = tick + (index*.35 if focus is None else .32*sin(tick*.84))
    blink = min(1., abs((blink_clock % 3.25) - 1.7) * 12)
    _face(face, woman, blink, mouth if active else 0., gesture*6)
    # Bend the arm at the elbow; the hand follows the forearm as it opens.
    shoulder = (-57,158)
    elbow = (-69+22*gesture, 236-17*gesture)
    angle = -.05 - (1.03 if index % 3 else .84)*gesture
    wrist = (elbow[0]+105*cos(angle), elbow[1]+105*sin(angle))
    p.limb(dark, shoulder, elbow, 27)
    p.limb(jacket, (-57,153), elbow, 22)
    p.limb(skin, elbow, wrist, 14)
    cuff = (elbow[0]+76*cos(angle), elbow[1]+76*sin(angle))
    p.limb(jacket, elbow, cuff, 20)
    p.limb(light, cuff, (cuff[0]+7*cos(angle),cuff[1]+7*sin(angle)), 20)
    hand = Pen(draw, *p.point(*wrist), scale, sign, angle*.72)
    hand.oval(12,0,21,14,skin)
    for n in range(4):
        hand.limb(skin, (16, n*5-8), (37-abs(n-1)*4,n*5-8 - (2-n)*gesture*4), 3.55)
    hand.limb(skin, (6,-6), (16-9*gesture,-23), 6)
    hand.path(shade, (20,3), (31,4), stroke=1)


def _backdrop(w, h, topic, level):
    outdoor = topic in ("meet", "directions", "lost", "train")
    floor = int(h*.72)
    im = Image.new("RGB", (w,h), "#284251")
    d = ImageDraw.Draw(im)
    # Sky and the silhouettes across the street.
    top, bottom = (122,195,201), (255,235,188)
    for y in range(floor):
        d.line((0,y,w,y),tuple(round(a+(b-a)*y/floor) for a,b in zip(top,bottom)))
    s = min(w/720,h/650)
    p = Pen(d, w/2, h*.25, s)
    p.oval(170,-20,112,112,"#fceab6")
    for i in (-1,1):
        x, y = w*.5+i*w*.32, h*.16+(i+1)*h*.05
        cloud = Pen(d,x,y,s)
        for xx, yy, r in ((0,0,31),(28,1,38),(60,11,22),(-23,10,20)):
            cloud.oval(xx,yy,r,r*.6,"#fff6d9")
    horizon = int(h*.35)
    for n in range(-6,7):
        a = Pen(d,w/2+n*139*s, horizon+(n**2%7)*12*s, s)
        a.path(("#e3a780","#edc699","#b3c8b3")[n%3],(-69,0),(69,0),(69,600),(-69,600))
        a.path(("#ab6660","#557682")[n%2],(-77,0),(-47,-36),(53,-36),(77,0))
        for col in (-46,-4,38):
            for row in (17,76,135,194):
                a.path("#678d93",(col,row),(col+21,row),(col+21,row+34),(col,row+34))
                a.path("#fbe5b8",(col-3,row+34),(col+24,row+34),stroke=5)
    if outdoor:
        p.path("#677d83",(-8,280),(-2,-72),(2,-72),(8,280))
        p.oval(0,9,22,22,"#657e86")
        p.path(PEARL,(-17,9),(16,9),stroke=4)
        p.path("#c25842",(0,-70),(0,-48),stroke=4)
    for sign in (-1,1):
        a = Pen(d,w*.5+sign*w*.49,h*.40,s,sign)
        a.limb("#965e42",(0,330),(-14,10),14)
        for i in range(10):
            x, y = 78*cos(i*2.4)-38, 84*sin(i*2.4)
            a.oval(x,y,83,75,("#4e9580","#70b481","#b3cb74")[i%3])
    if not outdoor:
        for x in (0,w*.21,w*.79,w):
            d.rectangle((x-10*s,0,x+10*s,floor),fill="#3a6c6b")
            d.line((x+11*s,0,x+11*s,floor),fill="#e1c796",width=round(4*s))
        d.rectangle((0,0,w,h*.105),fill="#254553")
        d.rectangle((0,h*.105,w,h*.125),fill="#cc7e54")
        for i in (-1,1):
            lamp = Pen(d, w*.5+i*w*.39,h*.19,s*.85)
            lamp.path(INK, (0,-200),(0,0),stroke=6)
            lamp.oval(0,14,22,22,"#fff7ca")
            lamp.path("#da5b3b",(-49,15),(-35,-24,-10,-20),(-8,-32),(8,-32),(10,-20),(42,-20,49,15))
            lamp.oval(0,15,49,6,"#ffc05a")
        if topic == "market":
            for i in range(13):
                dx = w/13
                d.rounded_rectangle((dx*i,-20,dx*(i+1),h*.18),dx*.38,
                                    fill="#fff2c9" if i%2 else "#d45446")
    sign_width = min(w*.55, s*(100+len(PLACES[topic])*20))
    sy = h*.115 if outdoor else h*.125
    d.rounded_rectangle((w*.5-sign_width/2,sy-28*s,w*.5+sign_width/2,sy+28*s),15*s,
                        fill="#214551",outline="#f3d495",width=round(4*s))
    d.text((w*.5,sy),PLACES[topic],fill=PEARL,font=load_system_font(round(26*s)),anchor="mm")
    # Small level tag, separate from the two lines of subtitles.
    d.rounded_rectangle((18*s,18*s,107*s,60*s),21*s,fill=GOLD)
    d.text((62*s,39*s),level,fill=INK,font=load_system_font(round(25*s)),anchor="mm")
    return im


def _foreground(d, w, h, topic, scale, t):
    y = round(h*.68)
    p = Pen(d, w/2, y+18*scale, scale)
    d.rectangle((0,y,w,h),fill="#273f4a")
    d.rectangle((0,y,w,y+40*scale),fill="#db9357")
    d.rectangle((0,y+38*scale,w,y+53*scale),fill="#935236")
    d.line((0,y+2,w,y+2),fill="#ffd691",width=5)
    d.line((0,h*.96,w,h*.96),fill="#34515a",width=3)
    p.oval(0,7,84,11,"#aa6646")
    if topic == "cafe":
        p.oval(0,2,74,11,PEARL)
        p.oval(39,-29,21,18,None,PEARL,9)
        p.path("#f3d7af",(-47,-48),(47,-48),(45,3,10,3),(-17,3),(-44,-3,-47,-48))
        p.path("#fff9e8",(-47,-48),(27,-48),(26,-7,-5,0),(-44,-3,-47,-48))
        p.oval(0,-48,48,11,PEARL)
        p.oval(0,-47,42,8,"#733728")
        p.oval(0,-47,27,5,"#be7847")
        for i in (-1,1):
            a = 9*sin(3*t+i)
            p.path("#fff6cf",(i*11,-62),(i*11+a,-75,i*11,-84),(i*11-a,-95,i*11,-107),stroke=3)
    elif topic == "market":
        for i in range(5):
            x, y = (i%3)*40-42+(18 if i>2 else 0), -30-(i//3)*34
            p.oval(x,y,23,23,"#d64e39" if i%2 else GOLD)
            p.oval(x+6,y-22,10,6,"#428260")
            p.oval(x-9,y-8,5,5,PEARL)
        p.path("#946041",(-77,-36),(77,-36),(62,4),(-62,4))
        for i in range(5):
            p.path("#ffce81",(-54+27*i,-32),(-48+24*i,0),stroke=13)
    elif topic == "hotel":
        p.oval(0,-27,48,38,GOLD)
        p.oval(0,-72,10,10,GOLD)
        p.oval(-16,-46,11,5,PEARL)
        p.limb(INK,(-55,-3),(55,-3),9)
    elif topic == "rent":
        p.oval(-30,-13,24,21,None,"#fff0c9",7)
        p.limb(GOLD,(-12,-14),(67,-14),8)
        for x in (47,65):
            p.limb(GOLD,(x,-10),(x,-2),6)
    elif topic in ("meet","job"):
        for i in range(7):
            a = i*pi/7
            p.oval(42*cos(a),-40-47*sin(a),12,32+8*cos(i),("#499174","#7ab67a")[i%2])
        p.path("#db623b",(-40,-42),(40,-42),(30,6),(-30,6))
        p.limb("#ff9866",(-40,-42),(40,-42),6)
    else:
        p.path("#faf1d5",(-63,-40),(38,-53),(74,-4),(-40,5))
        for j in range(3):
            p.path("#4e968d",(-46+j*8,-30+j*10),(18+j*10,-39+j*10),stroke=4)
        p.oval(32,-24,7,7,"#d95336")


def _frames(payload, size, audio):
    w,h = size
    topic = payload["topic"]
    base = _backdrop(w,h,topic,payload["level"])
    energy = np.sqrt(np.mean(np.square(audio.reshape(-1,RATE//FPS)),axis=1))
    loud = max(.025, float(np.quantile(energy, .92)))
    idx = payload["index"]
    who = 1 if payload["speaker"] == "female" else -1
    timed = payload.get("target_seconds") is not None
    if timed:
        spoken = np.flatnonzero(energy > loud * .04)
        first = max(0, int(spoken[0]) - 3) if len(spoken) else 0
        last = min(len(energy), int(spoken[-1]) + 7) if len(spoken) else len(energy)
    for i, amp in enumerate(energy):
        frame = base.copy()
        draw = ImageDraw.Draw(frame)
        time = i / FPS
        opening = min(1.,float(amp)/loud)**.67
        if timed:
            phase = min(1., max(0., (i - first) / (last - first)))
            focus = sin(pi/2 * min(1., time/.85, (TIMED_SCENE_SECONDS-time)/.85)) ** 2
            time += (idx - 1) * TIMED_SCENE_SECONDS
            scale = min(w/630,h/650) * (1 + .026*sin(time*pi/13)**2)
        else:
            focus = None
            phase = i / max(1,len(energy)-1)
            scale = min(w/630,h/650) * (1 + .03*sin(phase*pi/2)**2)
        for side in (1,-1):
            active = side == who
            if timed:
                weight = focus if active else -focus
                zoom = 1.005 + .04 * weight
                anchor = 207.5 + 6 * weight
            else:
                zoom = 1.07 if active else .94
                anchor = 216 if active else 199
            spread = min(w*.24,scale*175)
            x = w/2 - side*spread
            y = h*.68 - anchor*scale
            _actor(draw,x,y,scale*zoom,side==1,active,time,opening,phase,idx,focus)
        _foreground(draw,w,h,topic,scale,time)
        yield frame.tobytes()


async def render_scene(payload: dict, target: Path, ratio: str, duration: int):
    """Render one bounded scene. Publish only after FFmpeg has closed its MP4."""
    ffmpeg = (await asyncio.to_thread(ensure_ffmpeg))[0]
    voice = GERMAN_VOICES[payload["speaker"]]
    timed = payload.get("target_seconds") is not None
    if timed:
        duration = TIMED_SCENE_SECONDS
    w,h = SIZES[ratio]
    # Downsample drawn edges in the encoder. Never hold a full scene in memory.
    width, height = w*3//2, h*3//2
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".de-") as temp:
        scratch = Path(temp)
        try:
            samples = await _fit_voice(payload["narration"], voice, scratch, ffmpeg, (duration*RATE)-RATE//2)
        except TimeoutError:
            raise QueueError("Chưa kết nối được giọng Đức. Kiểm tra mạng rồi bấm Tiếp tục.") from None
        step = RATE//FPS
        frames = duration*FPS if timed else max(2*FPS, math.ceil((len(samples)+RATE//2)/step))
        audio = np.zeros(frames*step, dtype=np.float32)
        if timed:
            samples = _place_turn(samples, len(audio))
        start = 0 if timed else RATE//8
        audio[start:start+len(samples)] = samples
        await asyncio.to_thread(sf.write, scratch/"audio.wav", audio, RATE)
        movie = scratch/"scene.mp4"
        proc = await asyncio.create_subprocess_exec(
            ffmpeg, "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}", "-framerate", str(FPS), "-i", "pipe:0",
            "-i", str(scratch/"audio.wav"), "-vf", f"scale={w}:{h}:flags=lanczos,fps=30",
            "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "17",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(movie),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(max(90, duration*10)):
                sequence = _frames(payload, (width,height), audio)
                while (frame := await asyncio.to_thread(next, sequence, None)) is not None:
                    proc.stdin.write(frame)
                    await proc.stdin.drain()
                proc.stdin.close()
                if await proc.wait() or not movie.is_file() or not movie.stat().st_size:
                    raise QueueError("Không xuất được cảnh hoạt hình. Kiểm tra FFmpeg và dung lượng ổ đĩa.")
            movie.replace(target)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            raise QueueError("FFmpeg chưa dựng được cảnh. Hãy kiểm tra máy rồi bấm Tiếp tục.") from None
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
