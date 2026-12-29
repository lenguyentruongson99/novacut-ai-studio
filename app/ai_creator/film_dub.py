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
EDGE_VOICES = ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural")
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

        await asyncio.wait_for(synthesize_phrase(0, text, voice, "vi", 0, 0, destination, ffmpeg), timeout=120)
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
    raise QueueError(TOO_LONG)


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


def _mix_voice(scratch: Path, speech: np.ndarray, total: int) -> None:
    """Mix exact stereo sample counts independently of FFmpeg's video scheduler."""
    bed = np.zeros((total, 2), dtype=np.float32)
    with sf.SoundFile(scratch / "bed.wav") as stream:
        stream.read(out=bed, fill_value=0)
    end = len(speech)
    bed[:end] *= 0.18
    bed[:end] += speech[:, None]
    release = min(total - end, round(0.16 * RATE))
    if release:
        bed[end:end + release] *= np.linspace(0.18, 1, release, dtype=np.float32)[:, None]
    np.clip(bed, -1, 1, out=bed)
    sf.write(scratch / "mixed.wav", bed, RATE, subtype="PCM_16")


async def dub_clip(source: Path, target: Path, text: str, voice: str, subtitles: bool,
                   seconds: float, work: Path, *, opening: bool = False) -> list[Cue]:
    """Return scene-relative captions. Only publish a fully mixed, frame-aligned MOV."""
    source, target = source.resolve(), target.absolute()
    text = unicodedata.normalize("NFC", " ".join(text.replace("\x00", "").split()))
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
            speaking_time = min(seconds, 3.0) if opening else seconds
            inputs = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
                      "-protocol_whitelist", "file", "-f", "mov", "-i", str(source)]
            audio = ["-map", "0:a:0", "-c:a", "copy"]
            if voice != "none":
                samples = await _fit_voice(text, voice, scratch, ffmpeg, round(speaking_time * RATE))
                # FFmpeg 8 can stall when a short voice ends before the video in
                # an amix/apad graph. Finish the audio before encoding the picture.
                await _run(*inputs, "-map", "0:a:0", "-vn", "-t", f"{seconds:.8f}",
                           "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", "bed.wav", cwd=scratch)
                await asyncio.to_thread(_mix_voice, scratch, samples, total)
                inputs += ["-i", "mixed.wav"]
                audio = ["-map", "1:a:0", "-c:a", "copy"]
            cues = []
            video = ["-map", "0:v:0", "-c:v", "copy"]
            if subtitles:
                cues = _cues(text, len(samples) / RATE if samples is not None else speaking_time, samples)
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
