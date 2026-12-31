"""What If video, audio, storyboards and interchange files share one frame clock."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import subprocess
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from ..config import ensure_ffmpeg
from . import listening_render, local_voice, whatif_3d
from .listening_cover import _display_font
from .muse_pool import QueueError
from .whatif_script import Hero
from . import whatif_type as typography
from .whatif_cover import create_cover as _cover, create_set
from .whatif_type import chunks as _chunks, wrap as _wrap

RATE = listening_render.RATE
BALL = (.24, .56, .772, .912)
INK = "#081329"
GOLD = "#FFE02D"


class MediaError(ValueError):
    """A message safe to show in the editor."""


def _pcm(source, ffmpeg):
    try:
        # No playlists, URL protocols or external tracks in a local recording.
        raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                              "-format_whitelist", "wav,mp3,mov,aac,flac,ogg", "-i", str(source),
                              "-map", "0:a:0", "-vn", "-t", "181", "-ar", str(RATE), "-ac", "1",
                              "-f", "f32le", "pipe:1"], timeout=75, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, check=True).stdout
        data = np.frombuffer(raw, dtype="<f4")
        if not len(data) or not np.isfinite(data).all() or np.abs(data).max() < .001:
            raise MediaError("Bản thu không có âm thanh.")
        return data * (.83 / np.abs(data).max())
    except (subprocess.SubprocessError, OSError):
        raise MediaError("Không đọc được âm thanh. Dùng WAV, MP3, M4A, AAC, FLAC hoặc OGG.") from None


def decode(source, destination):
    samples = _pcm(source, ensure_ffmpeg()[0])
    seconds = len(samples) / RATE
    if not 1 <= seconds <= 180:
        raise MediaError("Thời lượng bản thu phải từ 1 đến 180 giây.")
    temp = source.with_suffix(".wav")
    sf.write(temp, samples, RATE, subtype="PCM_16")
    temp.replace(destination)
    return seconds


async def _voices(req, story, work, root, ffmpeg, progress, cancel):
    if req["kind"] == "test" or req.get("narration") or req["voice"] == "silent":
        return []
    lines = [{"speaker": req["voice"], "text": s["text"]} for s in story["shots"]]
    def report(n, total, note):
        progress(2 + 15 * n / total, note)
    try:
        if req["voice"] == "piper":
            paths = []
            settings = await asyncio.to_thread(local_voice._piper_settings)
            if not settings:
                raise MediaError("Chưa cài giọng Piper tiếng Việt.")
            model = settings[1]
            version = f"piper-v1|{RATE}|{model}|{model.stat().st_mtime_ns}|"
            folder = root / "voices-piper"
            folder.mkdir(exist_ok=True)
            for i, line in enumerate(lines):
                report(i, len(lines), f"Thu giọng Piper · {i+1}/{len(lines)}")
                key = hashlib.sha256((version + line["text"]).encode()).hexdigest()
                path = folder / (key + ".wav")
                if not await asyncio.to_thread(listening_render._valid_voice, path):
                    raw = work / "piper.wav"
                    await listening_render._watch(local_voice.synthesize_piper(line["text"], raw), cancel)
                    samples = await asyncio.to_thread(_pcm, raw, ffmpeg)
                    sf.write(raw, samples, RATE, subtype="PCM_16")
                    raw.replace(path)
                paths.append(path)
            return paths
        return await listening_render.prepare_voices({"lines": lines}, story["language"], "C1", root,
                                                      report, cancel, natural=True, expressive=False, whatif=True)
    except (listening_render.ListeningError, QueueError) as exc:
        raise MediaError(str(exc)) from None


def _fx(track, shot, rng):
    """Damped material impacts and filtered air noise keyed to the 3D contacts."""
    action = shot["action"]
    def hit(t, freq, level, length=.22):
        start = round(t * len(track))
        dest = track[start:start + round(length * RATE)]
        a = np.arange(len(dest)) / RATE
        noise = rng.standard_normal(len(a))
        decay = np.exp(-a * 6 / length)
        body = np.sin(2 * math.pi * freq * a * (1 + .32 * decay))
        dest += level * decay * (body + .26 * noise * np.exp(-180*a)) * (1-np.exp(-1300*a))
    def clap(t, level):
        start = round(t * len(track))
        dest = track[start:start + round(.15 * RATE)]
        a = np.arange(len(dest)) / RATE
        noise = rng.standard_normal(len(dest))
        tap = np.diff(noise, prepend=0) * .27 + np.sin(2*math.pi*860*a)*.22
        envelope = sum(np.exp(-np.maximum(0.,a-delay)*55)*(a>=delay)*amp
                       for delay,amp in ((0.,1.),(.009,.66),(.023,.48),(.057,.28)))
        dest += level * envelope * tap
    if action == "float" and shot["place"]=="room" and shot["camera"]=="medium":
        clap(.14, .78)
    if action == "float" and shot["place"]=="plaza" and shot["strength"]>=.5:
        for t in np.arange(.06,.92,.22*RATE/len(track)):
            clap(t, .38)
            clap(t+.032, .3)
    if action == "ball":
        for i, t in enumerate(BALL):
            hit(t, 106, .59 * .71**i)
    elif action == "magnet":
        for t in (.51, .60, .69, .78, .87):
            hit(t, rng.uniform(1800, 3100), .21, .105)
    elif action == "jump":
        if shot["place"]=="plaza" and shot["strength"]<.35:
            clap(.48, .76)
        hit(.78, 82, .54)
    elif action in ("freeze", "surprise"):
        for i in range(7):
            hit(.43 + .017*i, rng.uniform(450, 3700), .16, .12)
    if action in ("float", "grow", "shrink", "spin", "jump", "magnet"):
        start = int(.1 * len(track))
        dest = track[start:min(int(.76*len(track)), start+RATE)]
        air = np.convolve(rng.standard_normal(len(dest)), np.ones(20)/20, mode="same")
        dest += .35 * air * np.hanning(len(dest))


def _mix(shots, fps, paths, recorded, effects, dest):
    """Return actual shot lengths and sample-accurate speech spans for subtitles."""
    tick = RATE // fps
    target = np.cumsum([0.] + [s["seconds"] for s in shots])
    audio = None
    if recorded:
        audio, rate = sf.read(recorded, dtype="float32")
        if rate != RATE or audio.ndim != 1 or not RATE <= len(audio) <= 180*RATE:
            raise MediaError("Bản thu đã thay đổi. Hãy tải lại tệp gốc.")
        target *= math.ceil(len(audio) / tick) / target[-1]
        if np.min(np.diff(target)) < 2:
            raise MediaError("Bản thu quá ngắn. Hãy giảm số cảnh hoặc dùng bản thu dài hơn.")
    else:
        target *= fps
    counts = np.diff(np.rint(target)).astype(int).tolist()
    takes = []
    for i, path in enumerate(paths):
        sample, rate = sf.read(path, dtype="float32")
        if rate != RATE or sample.ndim != 1:
            raise MediaError("Bản thu không hợp lệ. Hãy thử thu lại.")
        takes.append(sample)
        counts[i] = max(counts[i], math.ceil((len(sample) + RATE*.24) / tick))
        if sum(counts) > 180 * fps:
            raise MediaError("Tổng thời lượng vượt 180 giây sau khi thu. Rút ngắn lời đọc hoặc tách phim.")
    mix = np.zeros(sum(counts)*tick, dtype=np.float32)
    if recorded:
        mix[:len(audio)] = audio
    rng = np.random.default_rng(560)
    spans = []
    cursor = 0
    for i, (shot, n) in enumerate(zip(shots, counts)):
        track = mix[cursor:cursor+n*tick]
        start, end = 0, len(track)
        if takes:
            start = round(.08*RATE)
            end = start + len(takes[i])
            track[start:end] = takes[i]
        if effects:
            fx = np.zeros_like(track)
            _fx(fx, shot, rng)
            # Duck transients beneath the narrator, with a short lead and release.
            if takes or recorded:
                pts = [0, start, end, min(end+.1*RATE, len(track))]
                fx *= np.interp(np.arange(len(track)), pts, [.5, .23, .23, .5])
            track += fx
        spans.append((cursor // tick + start // tick, cursor // tick + math.ceil(end/tick)))
        cursor += len(track)
    mix *= min(1., .96 / max(.001, float(np.max(np.abs(mix)))))
    sf.write(dest, mix, RATE, subtype="PCM_16")
    return counts, spans


def _stamp(frame, fps):
    seconds, ms = divmod(round(frame * 1000 / fps), 1000)
    return f"00:{seconds//60:02}:{seconds%60:02},{ms:03}"


def _overlay(text, width, height, brand=False):
    base = min(width, height)
    size = max(10, round(base * (.034 if brand else .077)))
    limit = int(width * (.68 if brand else .87))
    font, lines = _wrap(text if brand else text.upper(), limit, height*(.18 if brand else .33), size)
    if not brand and len(lines) >= 2 and not typography.is_thai(text):
        words = text.upper().split()
        candidates = [(" ".join(words[:i])," ".join(words[i:])) for i in range(1, len(words))]
        for top, bottom in sorted(candidates,key=lambda pair:abs(len(pair[0])-len(pair[1]))-10*pair[0].endswith((".","!","?",","))):
            if bottom[0] not in "?!.,:;…»" and max(font.getlength(top),font.getlength(bottom)) <= limit:
                lines = [top,bottom]
                break
    stroke = max(1, round(font.size*.095))
    step = typography.line_step(font, lines)
    layer = Image.new("RGBA", (limit + 4*stroke, len(lines)*step+4*stroke))
    draw = ImageDraw.Draw(layer)
    for i, line in enumerate(lines):
        left, top, right, bottom = font.getbbox(line)
        x = 2*stroke if brand else (layer.width-right-left)//2
        y = 2*stroke+i*step+(step-top-bottom)//2
        draw.text((x,y), line, font=font, fill="white", stroke_width=stroke, stroke_fill=INK)
        if not brand and i == len(lines)-1:
            last = line if typography.is_thai(line) else line.split()[-1]
            if last in (".","?","!",":",";","…") and len(line.split())>=2:
                last = " ".join(line.split()[-2:])
            dx = font.getlength(line) - font.getlength(last)
            draw.text((x+dx,y), last, font=font, fill=GOLD, stroke_width=stroke, stroke_fill=INK)
    return layer


def _boards(story, dest, width, height, progress):
    shots = story["shots"]
    cols = min(len(shots), 4 if width<height else 3)
    gap = 12
    size = (cols*(width+gap)+gap, math.ceil(len(shots)/cols)*(height+gap)+gap)
    page = Image.new("RGB", size, INK)
    draw = ImageDraw.Draw(page)
    elapsed = 0.
    for i, shot in enumerate(shots):
        progress(i*96/len(shots), f"Dựng bảng phân cảnh · {i+1}/{len(shots)}")
        x, y = gap + i%cols*(width+gap), gap + i//cols*(height+gap)
        rgb = whatif_3d.render_frame(shot,.54,elapsed + .54*shot["seconds"],story["hero"],width,height)
        page.paste(Image.fromarray(rgb), (x,y))
        draw.rounded_rectangle((x+9,y+9,x+56,y+41), radius=7, fill=INK)
        draw.text((x+32,y+25),f"{i+1:02}",anchor="mm",font=_display_font(19,"vi"),fill=GOLD)
        elapsed += shot["seconds"]
    page.save(dest, quality=93, subsampling=0)


def _encode(story, counts, cues, width, height, fps, work, ffmpeg, filename, brand, progress):
    command = [ffmpeg, "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s:v", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", "-i", str(work/"WhatIf.wav"),
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-c:a", "aac",
               "-b:a", "128k", "-ar", "48000", str(work/filename)]
    logo = _overlay(brand,width,height,True) if brand else None
    captions = iter(cues)
    cue = next(captions, None)
    layer = None
    frame = 0
    total = sum(counts)
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for i, (shot, n) in enumerate(zip(story["shots"], counts)):
            for j in range(n):
                progress(18 + 73 * frame/total, f"Dựng cảnh {i+1}/{len(counts)} · {frame+1}/{total} hình")
                rgb = whatif_3d.render_frame(shot,j/(n-1),frame/fps,story["hero"],width,height)
                if rgb.shape != (height, width, 3) or rgb.dtype != np.uint8:
                    raise MediaError("Kích thước khung hình 3D không hợp lệ.")
                if cue and frame == cue[1]:
                    cue, layer = next(captions, None), None
                if cue and frame == cue[0]:
                    layer = _overlay(cue[2],width,height)
                if logo or layer:
                    page = Image.fromarray(rgb)
                    if logo:
                        page.paste(logo,(round(width*.045), round(height*.055)),logo)
                    if layer:
                        page.paste(layer,((width-layer.width)//2,round(height*.78-layer.height/2)),layer)
                    data = page.tobytes()
                else:
                    data = rgb.tobytes()
                proc.stdin.write(data)
                frame += 1
        proc.stdin.close()
        if proc.wait(timeout=90):
            raise MediaError("FFmpeg không thể mã hóa MP4.")
    except (BrokenPipeError, subprocess.TimeoutExpired):
        raise MediaError("FFmpeg bị gián đoạn khi xuất phim. Kiểm tra dung lượng ổ đĩa.") from None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if not proc.stdin.closed:
            proc.stdin.close()


def _render(req, story, paths, recording, work, ffmpeg, progress, cancel):
    kind = req["kind"]
    full = kind == "render"
    fps = 24 if full else 12
    short = int(req["quality"][:-1]) if full else 288
    long = short*16//9
    width, height = {"9:16": (short,long), "16:9": (long,short), "1:1": (short,short)}[req["ratio"]]
    raw = work/"WhatIf.json"
    raw.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
    if kind == "covers":
        return create_set(story, req["brand"], work, progress)
    if kind == "boards":
        _boards(story, work/"WhatIf-boards.jpg", width, height, progress)
        return ["WhatIf-boards.jpg", raw.name], {}
    counts, spans = _mix(story["shots"], fps, paths, recording, req["effects"] or kind=="test", work/"WhatIf.wav")
    cues = [cue for s, (a,b) in zip(story["shots"], spans) for cue in _chunks(s["text"], a, b)]
    timed = [dict(s, seconds=n/fps) for s,n in zip(story["shots"], counts)]
    actual = dict(story, shots=timed)
    name = "WhatIf.mp4" if full else f"WhatIf-{kind}.mp4"
    meta = dict(width=width, height=height, fps=fps, duration=sum(counts)/fps, frames=sum(counts),
                timings=[n/fps for n in counts])
    burn = req["captions"] and kind != "test"
    _encode(actual, counts, cues if burn else [], width, height, fps, work, ffmpeg, name, req["brand"], progress)
    if not full:
        return [name], meta
    progress(92, "Tạo ảnh bìa và phụ đề…")
    names = [name, "WhatIf.jpg", "WhatIf.wav", "WhatIf.srt", raw.name]
    _cover(actual, req["brand"], work/"WhatIf.jpg")
    subtitles = "".join(f"{i}\n{_stamp(start,fps)} --> {_stamp(end,fps)}\n{text}\n\n"
                        for i, (start,end,text) in enumerate(cues,1))
    (work/"WhatIf.srt").write_text(subtitles, encoding="utf-8")
    if req["glb"]:
        progress(94, "Xuất hoạt cảnh GLB…")
        whatif_3d.export_glb(work/"WhatIf.glb", timed, story["hero"], width/height, cancel)
        names.append("WhatIf.glb")
    progress(97, "Đóng gói dự án…")
    with zipfile.ZipFile(work/"WhatIf.zip", "x") as archive:
        for file in names:
            progress(97,"Đóng gói dự án…")
            archive.write(work/file,file)
        archive.writestr("timing.json", json.dumps(meta, indent=2))
    return names + ["WhatIf.zip"], meta


async def create(req, work: Path, root: Path, progress, cancel):
    progress(1, "Đang chuẩn bị mô hình 3D…")
    story = req["story"]
    if req["kind"] == "test":
        story = dict(language="vi", title="Bóng nảy", hero=(story or {}).get("hero",Hero().model_dump()),
                     shots=[dict(action="ball",place="plaza",emotion="wow",camera="wide",
                                 strength=.95,seconds=5,text="Bóng nảy")])
    paths, recording, ffmpeg = [], None, None
    if req["kind"] not in ("boards", "covers"):
        ffmpeg = (await asyncio.to_thread(ensure_ffmpeg))[0]
        if req.get("narration") and req["kind"] != "test":
            recording = root / "recordings" / (req["narration"] + ".wav")
        else:
            paths = await _voices(req, story, work, root, ffmpeg, progress, cancel)
    progress(2, "Dựng khung hình…")
    try:
        return await asyncio.to_thread(_render, req, story, paths, recording, work, ffmpeg, progress, cancel)
    except ValueError as exc:
        if type(exc) is ValueError and str(exc).startswith(("Một cụm chữ", "Tiêu đề ảnh bìa")):
            raise MediaError(str(exc)) from None
        raise
