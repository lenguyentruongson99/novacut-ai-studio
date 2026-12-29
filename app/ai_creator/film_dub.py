"""Narrate and caption one normalized 30 fps Muse clip at a time."""
from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import sys
import tempfile
import textwrap
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

from ..config import ensure_ffmpeg
from .muse_pool import QueueError

RATE = 48_000
TIMED_SCENE_SECONDS = 5
GERMAN_VOICES = {"female": "de-DE-KatjaNeural", "male": "de-DE-ConradNeural"}
EDGE_VOICES = ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural", *GERMAN_VOICES.values())
TOO_LONG = "Lời đọc quá dài so với cảnh. Chọn không lồng tiếng để ghép lại."
NO_SYSTEM = "Không đọc được giọng Linh trên máy. Hãy cài giọng tiếng Việt hoặc chọn giọng khác."
Cue = tuple[float, float, str]


async def _run(*args: str, cwd: Path, timeout: int = 90) -> bytes:
    # Fixed names inside cwd keep output folder paths out of FFmpeg filter expressions.
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode:
        raise RuntimeError("Lỗi xử lý âm thanh hoặc hình ảnh.")
    return output


async def _speech(text: str, voice: str, destination: Path, ffmpeg: str) -> None:
    if voice == "piper":
        from .local_voice import synthesize_piper

        await synthesize_piper(text, destination)
    elif voice == "vieneu":
        from .local_voice import synthesize_vieneu

        await synthesize_vieneu(text, destination)
    elif voice == "system":
        if sys.platform != "darwin" or not Path("/usr/bin/say").is_file():
            raise QueueError(NO_SYSTEM)
        # Read UTF-8 text from a file, never pass a script as command-line options.
        # Strip macOS speech directives such as [[rate ...]] from untrusted text.
        scratch = destination.parent
        (scratch / "line.txt").write_text(text.replace("[[", "［［"), encoding="utf-8")
        await _run("/usr/bin/say", "-v", "Linh", "-f", "line.txt", "-o", "line.aiff", cwd=scratch)
        await _run(ffmpeg, "-nostdin", "-v", "error", "-i", "line.aiff", "-ac", "1",
                   "-ar", str(RATE), "-c:a", "pcm_s16le", str(destination), cwd=scratch)
    elif voice in EDGE_VOICES:
        from ..tts_studio import synthesize_phrase

        lang = voice.split("-", 1)[0]
        await asyncio.wait_for(synthesize_phrase(0, text, voice, lang, 0, 0, destination, ffmpeg), timeout=120)
    else:
        raise QueueError("Hãy chọn lại giọng đọc tiếng Việt.")


def _read_voice(path: Path) -> tuple[np.ndarray, int]:
    # Some macOS installations list voices that cannot be used. A 0-frame AIFF
    # still returns exit status 0. Also reject entirely silent provider output.
    with sf.SoundFile(path) as stream:
        rate = stream.samplerate
        if not rate // 40 <= stream.frames <= 180 * rate or not 8000 <= rate <= 96000 or stream.channels not in (1, 2):
            raise ValueError("Bản thu không hợp lệ.")
        samples = stream.read(dtype="float32", always_2d=True).mean(axis=1)
    peak = np.max(np.abs(samples))
    if not np.isfinite(peak) or peak < 0.001:
        raise ValueError("Bản thu chỉ có im lặng.")
    samples *= 0.76 / peak
    audible = np.abs(samples) > 0.002
    first = max(0, int(np.argmax(audible)) - rate // 60)
    last = min(len(samples), len(samples) - int(np.argmax(audible[::-1])) + rate // 50)
    return samples[first:last], rate


async def _record(text: str, voice: str, folder: Path, ffmpeg: str) -> tuple[np.ndarray, int]:
    try:
        wav = folder / "voice.wav"
        await _speech(text, voice, wav, ffmpeg)
        return await asyncio.to_thread(_read_voice, wav)
    except QueueError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, KeyError):
        if voice == "system":
            raise QueueError(NO_SYSTEM) from None
        if voice == "vieneu":
            raise QueueError("Không đọc được giọng VieNeu. Hãy kiểm tra mô hình trên máy.") from None
        if voice == "piper":
            raise QueueError("Không đọc được giọng Piper. Hãy kiểm tra mô hình tiếng Việt trên máy.") from None
        if voice in GERMAN_VOICES.values():
            raise QueueError("Không tạo được giọng tiếng Đức. Kiểm tra kết nối Microsoft Edge rồi ghép lại.") from None
        raise QueueError("Không tạo được giọng tiếng Việt. Kiểm tra kết nối hoặc chọn giọng khác.") from None


async def check_system_voice() -> None:
    with tempfile.TemporaryDirectory(prefix="novacut-linh-") as folder:
        await _record("Xin chào.", "system", Path(folder), ensure_ffmpeg()[0])


async def _fit_voice(text: str, voice: str, folder: Path, ffmpeg: str, limit: int) -> np.ndarray:
    samples, rate = await _record(text, voice, folder, ffmpeg)
    if rate == RATE and len(samples) <= limit:
        return samples
    # atempo may differ from the expected duration by several milliseconds. Fit
    # from the original recording, then measure the result before mixing.
    speed = len(samples) * RATE / (limit * rate)
    speed = 1.0 if speed <= 1 else speed * 1.025
    await asyncio.to_thread(sf.write, str(folder / "raw.wav"), np.pad(samples, (0, rate // 30)), rate)
    for attempt in range(2):
        if speed > 2.4:
            break
        # Keep each atempo <= 2 to avoid FFmpeg skipping samples.
        tempo = f"atempo={math.sqrt(speed):.8f},atempo={math.sqrt(speed):.8f}," if speed > 1 else ""
        fitted = folder / f"fit{attempt}.wav"
        await _run(ffmpeg, "-nostdin", "-v", "error", "-i", "raw.wav",
                   "-af", f"{tempo}aresample={RATE}", str(fitted), cwd=folder)
        samples, _ = await asyncio.to_thread(_read_voice, fitted)
        if len(samples) <= limit:
            return samples
        speed *= 1.04 * len(samples) / limit
    if voice in GERMAN_VOICES.values():
        raise QueueError("Câu thoại tiếng Đức quá dài. Hãy rút ngắn lời thoại hoặc tăng thời lượng cảnh.")
    raise QueueError(TOO_LONG)


def _place_turn(samples: np.ndarray, total: int) -> np.ndarray:
    """Leave room to react and read. Retain every syllable at its fitted tempo."""
    if not 0 < len(samples) <= total:
        raise QueueError("Độ dài lời thoại không khớp thời lượng cảnh.")
    # Give short utterances a beat before speaking, and longer ones a quick pickup.
    lead = min(round(.8 * RATE), round(.38 * (total - len(samples))))
    turn = np.pad(samples, (lead, 0))
    # A hard start or stop from TTS can otherwise click, even between silent gaps.
    edge = min(len(samples) // 2, RATE // 160)
    if edge:
        ramp = np.sin(np.linspace(0, np.pi / 2, edge, dtype=np.float32)) ** 2
        turn[lead:lead + edge] *= ramp
        turn[-edge:] *= ramp[::-1]
    return turn


def _cues(text: str, seconds: float, voice: np.ndarray | None) -> list[Cue]:
    """Align short phrases to pauses in the final, time-fitted narration."""
    # Balance short paragraphs across cues rather than flashing a one-word tail.
    count = max(1, math.ceil(len(text) / 44))
    width = min(44, math.ceil(len(text) / count) + 3)
    lines = textwrap.wrap(text, width=width, break_on_hyphens=False, break_long_words=False)
    if len(lines) < 2 or seconds < len(lines) * 0.1:
        return [(0.0, seconds, text)]
    weights = [len(line.split()) + 0.3 * len(re.findall(r"[!?.,;:]", line)) for line in lines]
    ends = np.cumsum(weights) * (seconds / sum(weights))
    if voice is not None:
        block = RATE // 100
        energy = np.abs(voice[:len(voice) // block * block]).reshape(-1, block).mean(axis=1)
        for i, end in enumerate(ends[:-1]):
            radius = min(0.24, (end - (ends[i - 1] if i else 0)) / 3, (ends[i + 1] - end) / 3)
            lo, hi = int((end - radius) * 100), int((end + radius) * 100)
            if hi > lo:
                # Prefer silence near the estimated boundary over remote quiet vowels.
                score = energy[lo:hi] + 0.0004 * np.abs(np.arange(lo, hi) - end * 100)
                ends[i] = (lo + np.argmin(score)) / 100
    ends[-1] = seconds
    return [(float(ends[i - 1]) if i else 0.0, float(ends[i]), line) for i, line in enumerate(lines)]


def _write_dialogue(path: Path, width: int, height: int, cue: Cue) -> None:
    """Anchor both languages on either side of the same divider even when wrapping."""
    from ..frame_designer import ass_font_name
    from ..video_narrator import _escape_ass, _fmt_ass_ts

    scale = 720 / min(width, height)
    w, h = round(width*scale), round(height*scale)
    x, y = w // 2, round(h * .834)
    start, end, text = cue
    lines = text.split("\n", 1)
    font = ass_font_name()
    script = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "ScaledBorderAndShadow: yes", "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    events = ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for line, name, align, offset, color, cap in (
        (lines[0], "DE", 2, -5, "&H0069D4FF", 56),
        (lines[1], "VI", 8, 5, "&H00FFFFFF", 44),
    ):
        size = min(cap, max(26, int(w * 3.25 / max(1, len(line)))))
        script.append(f"Style: {name},{font},{size},{color},&H00FFFFFF,&H001E1813,&H77000000,"
                      f"-1,0,0,0,100,100,0,0,1,2.4,1,{align},{w//16},{w//16},0,1")
        events.append(f"Dialogue: 0,{_fmt_ass_ts(start)},{_fmt_ass_ts(end)},{name},,0,0,0,,"
                      rf"{{\pos({x},{y + offset})}}" + _escape_ass(line))
    path.write_text("\n".join(script + events) + "\n", encoding="utf-8")


async def _caption_filter(source: Path, scratch: Path, ffprobe: str, cues: list[Cue]) -> str:
    from ..video_narrator import (
        MAC_UNICODE_FONT_FILE,
        VideoNarrateRequest,
        _write_narrator_ass,
    )

    raw = await _run(ffprobe, "-v", "error", "-f", "mov", "-select_streams", "v:0",
                     "-show_entries", "stream=width,height", "-of", "json", str(source), cwd=scratch)
    stream = json.loads(raw)["streams"][0]
    # Keep literal text out of ASS override tags and line-break directives.
    safe_text = str.maketrans({"\\": "＼", "{": "｛", "}": "｝"})
    safe = [(start, end, line.translate(safe_text)) for start, end, line in cues]
    if "\n" in safe[0][2]:
        _write_dialogue(scratch / "captions.ass", stream["width"], stream["height"], safe[0])
    else:
        style = VideoNarrateRequest(script_text=" ".join(c[2] for c in safe), sub_theme="classic_white")
        _write_narrator_ass(safe, scratch / "captions.ass", stream["width"], stream["height"], style)
    if MAC_UNICODE_FONT_FILE.is_file():
        (scratch / "fonts").mkdir()
        font = scratch / "fonts" / "Arial Unicode.ttf"
        try:
            font.symlink_to(MAC_UNICODE_FONT_FILE)
        except (OSError, NotImplementedError):
            shutil.copyfile(MAC_UNICODE_FONT_FILE, font)
        return "ass=captions.ass:fontsdir=fonts"
    return "ass=captions.ass"


def _mix_voice(scratch: Path, speech: np.ndarray, total: int, *, mute_original: bool) -> None:
    """Mix exact stereo sample counts independently of FFmpeg's video scheduler."""
    bed = np.zeros((total, 2), dtype=np.float32)
    end = len(speech)
    if not mute_original:
        with sf.SoundFile(scratch / "bed.wav") as stream:
            stream.read(out=bed, fill_value=0)
        bed[:end] *= 0.18
        release = min(total - end, round(0.16 * RATE))
        if release:
            bed[end:end + release] *= np.linspace(0.18, 1, release, dtype=np.float32)[:, None]
    bed[:end] += speech[:, None]
    np.clip(bed, -1, 1, out=bed)
    sf.write(scratch / "mixed.wav", bed, RATE, subtype="PCM_16")


def _line(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(value.replace("\x00", "").split()))


def _german_dialogue(line: object) -> tuple[str, str, str]:
    """The saved script provides the role, never an arbitrary voice ID."""
    if (not isinstance(line, dict) or not isinstance(line.get("speaker"), str)
            or line["speaker"] not in GERMAN_VOICES):
        raise QueueError("Thiếu vai nam hoặc nữ trong hội thoại tiếng Đức.")
    if not all(isinstance(line.get(key), str) for key in ("narration", "translation")):
        raise QueueError("Thiếu lời thoại hoặc bản dịch Đức – Việt.")
    german, vietnamese = _line(line["narration"]), _line(line["translation"])
    if not german or not vietnamese:
        raise QueueError("Thiếu lời thoại hoặc bản dịch Đức – Việt.")
    return german, vietnamese, GERMAN_VOICES[line["speaker"]]


async def dub_clip(source: Path, target: Path, text: str | dict, voice: str, subtitles: bool,
                   seconds: float, work: Path, *, opening: bool = False, use_source_voice: bool = False,
                   timed: bool = False) -> list[Cue]:
    """Return scene-relative captions. Only publish a fully mixed, frame-aligned MOV."""
    source, target = source.resolve(), target.absolute()
    german = voice == "de-dialogue"
    if german:
        text, translation, voice = _german_dialogue(text)
        if use_source_voice:
            # The local renderer already synced this speech with the mouth poses.
            voice = "none"
    elif isinstance(text, str):
        text = _line(text)
    else:
        raise QueueError("Lời dẫn không phù hợp với chế độ lồng tiếng đã chọn.")
    if not 0 < seconds <= 120 or source == target:
        raise QueueError("Thời lượng hoặc đường dẫn cảnh không hợp lệ.")
    try:
        with tempfile.TemporaryDirectory(dir=work.resolve(), prefix=".dub-") as temp:
            scratch = Path(temp)
            result = scratch / "out.mov"
            if not text or (voice == "none" and not subtitles):
                await asyncio.to_thread(shutil.copyfile, source, result)
                result.replace(target)
                return []
            ffmpeg, ffprobe = ensure_ffmpeg()
            samples = None
            total = round(seconds * RATE)
            speaking_time = min(seconds, 3.0) if opening and not german and not timed else seconds
            inputs = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
                      "-protocol_whitelist", "file", "-f", "mov", "-i", str(source)]
            audio = ["-map", "0:a:0", "-c:a", "copy"]
            if voice != "none":
                limit = total - RATE // 2 if timed else round(speaking_time * RATE)
                samples = await _fit_voice(text, voice, scratch, ffmpeg, limit)
                if timed:
                    samples = _place_turn(samples, total)
                # FFmpeg 8 can stall when a short voice ends before the video in
                # an amix/apad graph. Finish the audio before encoding the picture.
                if not german:
                    await _run(*inputs, "-map", "0:a:0", "-vn", "-t", f"{seconds:.8f}",
                               "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", "bed.wav", cwd=scratch)
                await asyncio.to_thread(_mix_voice, scratch, samples, total, mute_original=german)
                inputs += ["-i", "mixed.wav"]
                audio = ["-map", "1:a:0", "-c:a", "copy"]
            cues = []
            video = ["-map", "0:v:0", "-c:v", "copy"]
            if subtitles:
                elapsed = len(samples) / RATE if samples is not None else speaking_time
                if german:
                    # Keep the whole translation paired with its utterance in both
                    # the SRT and ASS. Never send the Vietnamese line to TTS.
                    plain = str.maketrans({"\\": "＼", "{": "｛", "}": "｝", "<": "＜", ">": "＞"})
                    cues = [(0., seconds if timed else elapsed, f"{text}\n{translation}".translate(plain))]
                else:
                    cues = _cues(text, elapsed, samples)
                burn = await _caption_filter(source, scratch, ffprobe, cues)
                video = ["-map", "0:v:0", "-vf", burn, "-c:v", "libx264", "-threads", "4",
                         "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-bf", "0"]
            await _run(*inputs, *video, *audio, "-map_metadata", "-1", "-movie_timescale", str(RATE),
                       str(result), cwd=scratch, timeout=600)
            result.replace(target)
            return cues
    except QueueError:
        raise
    except TimeoutError:
        raise QueueError("Quá thời gian xử lý cảnh lồng tiếng. Hãy kiểm tra FFmpeg rồi ghép lại.") from None
    except OSError:
        raise QueueError("Không lưu được cảnh lồng tiếng. Hãy kiểm tra dung lượng và quyền ghi.") from None
    except (RuntimeError, TypeError, ValueError, IndexError, KeyError, ImportError):
        raise QueueError("Không ghép được giọng hoặc phụ đề. Hãy kiểm tra FFmpeg và bộ lọc ASS.") from None
