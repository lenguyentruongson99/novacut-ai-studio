"""Illustrated language lessons with cached Edge or local Vietnamese speech."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import unicodedata
from collections import Counter
from contextlib import asynccontextmanager, nullcontext
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..config import ensure_ffmpeg
from ..frame_designer import load_system_font
from .local_voice import PODCAST_PRESETS as _VI_PRESETS
from .muse_assembly import _run, _streams, _timestamp

RATE = 24_000
FPS = 25
TICK = RATE // FPS
VOICES = {
    "de": ("de-DE-KatjaNeural", "de-DE-ConradNeural"),
    "vi": ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"),
    "en": ("en-US-AvaNeural", "en-US-AndrewNeural"),
    "fr": ("fr-FR-DeniseNeural", "fr-FR-HenriNeural"),
    "es": ("es-ES-ElviraNeural", "es-ES-AlvaroNeural"),
    "it": ("it-IT-ElsaNeural", "it-IT-DiegoNeural"),
    "pt": ("pt-BR-FranciscaNeural", "pt-BR-AntonioNeural"),
    "ja": ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural"),
    "ko": ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural"),
    "zh": ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"),
}
# Keep the podcast catalogue and its many cached lessons unchanged. The
# What If narrator picker uses the current Edge short names, female first.
WHATIF_VOICES = {
    "vi": VOICES["vi"],
    "de": ("de-DE-TanjaNeural", "de-DE-ChristophNeural"),
    "en": VOICES["en"],
    "th": ("th-TH-PremwadeeNeural", "th-TH-NiwatNeural"),
    "es": VOICES["es"],
    "fr": ("fr-FR-YvetteNeural", "fr-FR-YvesNeural"),
}
SPEED = {"A1": "-14%", "A2": "-9%", "B1": "-5%", "B2": "-2%", "C1": "+0%"}
NATURAL_SPEED = {"A1": "-6%", "A2": "-3%", "B1": "+0%", "B2": "+0%", "C1": "+0%"}
NAMES = {"de": "Deutsch", "vi": "Tiếng Việt", "en": "English", "es": "Español", "it": "Italiano",
         "fr": "Français", "pt": "Português", "ko": "한국어", "zh": "中文", "ja": "日本語"}
PRACTICE = {"de": "Nachsprechen", "vi": "Nhắc lại", "en": "Your turn", "fr": "À vous",
            "es": "Tu turno", "it": "Ripeti", "pt": "Sua vez", "ja": "繰り返しましょう", "ko": "따라 말하기", "zh": "跟读"}


class ListeningError(ValueError):
    """Safe to present to the lesson author."""


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    return unicodedata.normalize("NFC", " ".join(value.replace("\x00", "").split()))


def _check(cancel):
    if cancel():
        raise asyncio.CancelledError


async def _watch(awaitable, cancel):
    task = asyncio.ensure_future(awaitable)
    try:
        while not task.done():
            _check(cancel)
            await asyncio.wait([task], timeout=.25)
        return await task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _valid_voice(path):
    if not path.is_file() or path.is_symlink():
        return False
    try:
        with sf.SoundFile(path) as stream:
            if stream.samplerate != RATE or stream.channels != 1 or not RATE // 20 <= stream.frames <= 90 * RATE:
                return False
            return path.stat().st_size == stream.frames * 2 + 44 and np.max(np.abs(stream.read(dtype="float32"))) > .01
    except (RuntimeError, OSError, ValueError):
        return False


def _save_turn(raw, wav, *, natural=True):
    samples = np.frombuffer(raw, dtype="<f4")
    if not RATE // 20 <= len(samples) < 90 * RATE or not np.isfinite(samples).all():
        raise ValueError("invalid recording")
    peak = float(np.max(np.abs(samples)))
    if peak < .001:
        raise ValueError("silent recording")
    audible = np.flatnonzero(np.abs(samples) > peak * .003)
    samples = samples[max(0, audible[0] - RATE // 25):audible[-1] + RATE // (12 if natural else 15)]
    if len(samples) < RATE // 20:
        raise ValueError("empty recording")
    # Match the two voices by active speech level, leaving headroom for AAC.
    if natural:
        # Gate quiet 20 ms windows for loudness matching only. Keep breaths,
        # fricatives and sentence tails in the signal, with no syllable AGC.
        block = RATE // 50
        windows = samples[:len(samples) // block * block].reshape(-1, block)
        energy = np.mean(windows * windows, axis=1)
        active = energy[energy > np.max(energy) * .005]
        if not len(active):
            raise ValueError("empty recording")
        rms = np.sqrt(np.mean(active))
        normalized = samples * min(.86 / peak, .135 / rms)
    else:
        rms = np.sqrt(np.mean(np.square(samples[np.abs(samples) > .035 * peak])))
        normalized = samples * min(.82 / peak, .17 / rms)
    edge = RATE // 160
    ramp = np.sin(np.linspace(0, np.pi / 2, edge)) ** 2
    normalized[:edge] *= ramp
    normalized[-edge:] *= ramp[::-1]
    sf.write(wav, normalized, RATE, subtype="PCM_16")


async def _speak(text: str, voice: str, speed: str, path: Path, ffmpeg: str):
    import edge_tts

    with tempfile.TemporaryDirectory(prefix=".voice-", dir=path.parent) as tmp:
        raw = Path(tmp) / "turn.mp3"
        wav = Path(tmp) / "turn.wav"
        await edge_tts.Communicate(text=text, voice=voice, rate=speed).save(str(raw))
        pcm = await _run(ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                         "-f", "mp3", "-i", str(raw), "-vn", "-t", "90", "-ac", "1",
                         "-ar", str(RATE), "-f", "f32le", "pipe:1", timeout=45)
        _save_turn(pcm, wav)
        wav.replace(path)


# Run in the managed VieNeu environment. Load the model just once for a long
# episode and force cached files even on Hub versions that probe the network
# before applying HF_HUB_OFFLINE. Only plain UTF-8 text travels through stdin.
_TURBO = """
import json, os, sys
from functools import partial
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
import huggingface_hub as hub
hub.hf_hub_download = partial(hub.hf_hub_download, local_files_only=True)
hub.snapshot_download = partial(hub.snapshot_download, local_files_only=True)
from vieneu import Vieneu
engine = Vieneu(mode="v3turbo", device="cpu", threads=3)
for line in sys.stdin.buffer:
    text, candidates = json.loads(line)
    if candidates:
        available = {voice_id for _, voice_id in engine.list_preset_voices()}
        voice = next(name for name in candidates if name in available)
        samples = engine.infer(text, voice=voice, temperature=.74)
    else:
        samples = engine.infer(text)
    engine.save(samples, "turbo.wav")
    print("\\nNOVACUT_WAV_READY", flush=True)
"""
_PIPER_ERROR = "Chưa đọc được giọng nữ. Cài Piper và giọng tiếng Việt VAIS1000 trong mục công cụ trên máy."
_TURBO_ERROR = ("Chưa đọc được giọng trên máy. Mở Công cụ GitHub → VieNeu-TTS → Cài Turbo cho Podcast. "
                "Nếu muốn dùng Edge qua Internet, bỏ chọn Đọc tiếng Việt trên máy.")


@asynccontextmanager
async def _turbo_session(python, work):
    proc = await asyncio.create_subprocess_exec(
        str(python), "-I", "-B", "-u", "-c", _TURBO, cwd=work, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )

    async def infer(text, candidates):
        proc.stdin.write((json.dumps([text, candidates], ensure_ascii=False) + "\n").encode("utf-8"))
        await proc.stdin.drain()
        while data := await proc.stdout.readline():
            if data.strip() == b"NOVACUT_WAV_READY":
                return
        raise ListeningError(_TURBO_ERROR)

    try:
        yield infer
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def _local_dialogue(jobs, duplicates, level, folder, ffmpeg, progress, cancel, natural):
    from . import local_voice
    from .muse_pool import QueueError

    missing = []
    count = sum(duplicates.values())
    done = 0
    for path, (index, text, voice) in jobs.items():
        _check(cancel)
        if await asyncio.to_thread(_valid_voice, path):
            done += duplicates[path]
        else:
            missing.append((index, text, voice == VOICES["vi"][0], path))
    progress(done, count, "Đã kiểm tra giọng đọc trên máy")
    if not missing:
        return
    piper = python = None
    if not natural and any(row[2] for row in missing):
        piper = local_voice._piper_settings()
        if not piper:
            raise ListeningError(_PIPER_ERROR)
    if natural or any(not row[2] for row in missing):
        python = local_voice.podcast_python()
        if not python:
            raise ListeningError(_TURBO_ERROR)
    with tempfile.TemporaryDirectory(prefix=".voice-", dir=folder) as tmp:
        work = Path(tmp)
        error = _TURBO_ERROR
        try:
            async with _turbo_session(python, work) if python else nullcontext() as infer:
                for index, text, female, path in missing:
                    _check(cancel)
                    use_piper = female and not natural
                    error = _PIPER_ERROR if use_piper else _TURBO_ERROR
                    raw = work / ("female.wav" if use_piper else "turbo.wav")
                    raw.unlink(missing_ok=True)
                    if use_piper:
                        command, model = piper
                        await local_voice._voice_command(
                            [*command, "-m", str(model), "-f", "voice.wav", "--length-scale", "1.32",
                             "--noise-scale", ".45", "--noise-w-scale", ".30"], text, raw, error, 90)
                    else:
                        presets = _VI_PRESETS["female" if female else "male"] if natural else ()
                        await asyncio.wait_for(infer(text, presets), 180)
                    tempo = (1 + int(NATURAL_SPEED[level][:-1]) / 100 if natural
                             else (.85 if female else .81) * (100 + int(SPEED[level][:-1])) / 95)
                    # Native playback is clearer than a speed filter set to 1.
                    filters = [] if tempo == 1 else [
                        "-af", f"adelay=120:all=1,apad=pad_dur=0.18,atempo={tempo:.6f}"]
                    pcm = await _run(
                        ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                        "-f", "wav", "-i", str(raw), *filters,
                        "-t", "90", "-ar", str(RATE), "-ac", "1", "-f", "f32le", "pipe:1", timeout=45)
                    wav = work / "turn.wav"
                    _save_turn(pcm, wav, natural=natural)
                    wav.replace(path)
                    done += duplicates[path]
                    progress(done, count, f"Đã thu giọng trên máy cho lượt {index}")
        except (OSError, ValueError, QueueError, TimeoutError):
            raise ListeningError(error) from None


async def prepare_voices(episode: dict, lang: str, level: str, dest: Path,
                         progress=lambda done, total, note: None, cancel=lambda: False,
                         *, local_vi: bool = False, natural: bool = True, expressive: bool = False,
                         whatif: bool = False) -> list[Path]:
    """Pre-render dialogue independently of the artwork. Unchanged lines share a cache key."""
    _check(cancel)
    lines = episode.get("lines")
    voices = WHATIF_VOICES if whatif else VOICES
    if whatif and (expressive or local_vi):
        raise ListeningError("Chọn giọng kể trực tuyến hoặc dùng bản thu trong What If 3D.")
    if lang not in voices or level not in SPEED or not isinstance(lines, list) or not lines:
        raise ListeningError("Kiểm tra ngôn ngữ, trình độ và lời thoại của bài nghe.")
    speed = (NATURAL_SPEED if natural else SPEED)[level]
    local = local_vi and lang == "vi" and not expressive
    if expressive:
        from . import listening_director as director
    folder = Path(dest) / ("voices-expressive" if expressive else "voices-vi-local" if local else "voices")
    folder.mkdir(parents=True, exist_ok=True)
    paths, jobs, directions = [], {}, {}
    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict) or line.get("speaker") not in ("female", "male") or not _text(line.get("text")):
            raise ListeningError(f"Lượt {index} thiếu người nói hoặc nội dung.")
        text = _text(line["text"])
        role = line["speaker"]
        voice = voices[lang][role == "male"]
        if expressive:
            voice = director.VOICES[role]
            instruction = director.direction(lines, index-1, lang, level)
            identity = json.dumps(["director-v1", director.MODEL, lang, level, voice, text, instruction])
        elif natural:
            if lang == "vi" and not whatif:
                # Keep source text, on-screen spelling and subtitle files intact.
                text = re.sub(r"\bJonas\b", "Yô nas", text, flags=re.I)
                text = re.sub(r"\bMara\b", "Ma ra", text, flags=re.I)
            model = _VI_PRESETS[role] if local else voice
            identity = json.dumps(["conversation-v1", model, lang, speed, text])
        else:
            # Retain the existing practice recordings, even after upgrading.
            identity = f"v1|{voice}|{speed}|{text}"
        key = hashlib.sha256(identity.encode()).hexdigest()
        path = folder / (key + ".wav")
        paths.append(path)
        jobs.setdefault(path, (index, text, voice))
        if expressive:
            directions[path] = instruction
    duplicates = Counter(paths)
    ffmpeg = (await asyncio.to_thread(ensure_ffmpeg))[0]
    if local:
        await _watch(_local_dialogue(jobs, duplicates, level, folder, ffmpeg, progress, cancel, natural), cancel)
        return paths
    if expressive:
        # One explicit paid request per missing line. Never silently retry a
        # chargeable request or send the script to a different service.
        done = 0
        for path, (index, text, voice) in jobs.items():
            _check(cancel)
            if not await asyncio.to_thread(_valid_voice, path):
                progress(done, len(lines), f"Đang thu giọng biểu cảm cho lượt {index}")
                try:
                    with tempfile.TemporaryDirectory(prefix=".voice-", dir=folder) as tmp:
                        wav = Path(tmp) / "expressive.wav"
                        await _watch(director.record(text, voice, directions[path], wav, ffmpeg), cancel)
                        if not await asyncio.to_thread(_valid_voice, wav):
                            raise ListeningError("Bản thu không có âm thanh hợp lệ.")
                        wav.replace(path)
                except ListeningError as exc:
                    raise ListeningError(f"Lượt {index}. {exc}") from None
                except Exception:
                    raise ListeningError(f"Chưa thu được giọng biểu cảm cho lượt {index}. "
                                         "Kiểm tra tài khoản và kết nối trước khi thử lại.") from None
            done += duplicates[path]
            progress(done, len(lines), "Đã có giọng biểu cảm")
        return paths
    pending = iter(jobs.items())
    lock = asyncio.Lock()
    done, limited = 0, False
    progress(0, len(lines), "Đang chuẩn bị giọng đọc…")

    async def worker():
        nonlocal done, limited
        for path, (index, text, voice) in pending:
            _check(cancel)
            cached = await asyncio.to_thread(_valid_voice, path)
            if not cached:
                for attempt in range(3):
                    try:
                        async with lock if limited else nullcontext():
                            # What If shots have at most 200 characters. Recover
                            # from a stalled stream sooner than for long lessons.
                            timeout = (16, 22, 30)[attempt] if whatif else 90
                            await asyncio.wait_for(_speak(text, voice, speed, path, ffmpeg), timeout)
                        break
                    except OSError as exc:
                        if exc.errno in (13, 28, 30):
                            raise ListeningError("Không lưu được giọng đọc. Kiểm tra ổ đĩa và quyền ghi.") from None
                    except Exception:
                        pass
                    if attempt == 2:
                        if whatif:
                            raise ListeningError(f"Edge chưa đọc được cảnh {index}. Thử dựng lại để dùng "
                                                 "các câu đã lưu hoặc chọn Bản thu của tôi.") from None
                        raise ListeningError(f"Không tạo được giọng đọc lượt {index}. Kiểm tra kết nối Edge rồi "
                                             "tiếp tục để dùng lại các câu đã thu.") from None
                    limited = True
                    if whatif:
                        progress(done, len(lines), f"Đang thử lại giọng kể cảnh {index} · {attempt+2}/3")
                    await asyncio.sleep(1.5 * 2**attempt)
            done += duplicates[path]
            if whatif:
                progress(done, len(lines), f"Đã có giọng kể {done}/{len(lines)} cảnh")
            else:
                progress(done, len(lines), "Đã có giọng đọc" if cached else "Đang thu lời thoại")

    tasks = [asyncio.create_task(worker()) for _ in range(min(len(jobs), 2 if whatif else 3))]
    try:
        await _watch(asyncio.gather(*tasks), cancel)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return paths


def _turn_pause(lines, idx):
    """Silence ticks in addition to each recording's own breath and decay."""
    if idx == len(lines)-1 or lines[idx].get("chapter") != lines[idx+1].get("chapter"):
        return 13
    line = lines[idx]
    if line["speaker"] == lines[idx+1]["speaker"]:
        return 3
    text = line["text"].rstrip()
    if text.endswith(("…", "...")):
        return 8
    return 4 if text.endswith(("?", "？", "!", "！")) else 5


async def render_preview(episode, lang, level, dest, progress, cancel, *, voice_cache,
                         local_vi=False, natural=True, expressive=False):
    """Audition up to four actual turns. The movie reuses these exact WAVs."""
    _check(cancel)
    if not isinstance(episode.get("lines"), list) or not 1 <= len(episode["lines"]) <= 4:
        raise ListeningError("Chọn từ một đến bốn lượt thoại để nghe thử.")
    lines = episode["lines"]
    steps = len(lines)+1
    paths = await prepare_voices(episode, lang, level, voice_cache or dest,
                                 lambda n, _, note: progress(n, steps, note), cancel,
                                 local_vi=local_vi, natural=natural, expressive=expressive)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".preview-", dir=dest) as tmp:
        output = Path(tmp) / "preview.wav"
        if natural:
            # A voice-fit plan never calls FFmpeg for tempo changes.
            schedule = await _timeline(paths, lines, 0, Path(tmp), None, cancel, fit_voice=True)
        with sf.SoundFile(output, "w", samplerate=RATE, channels=1, subtype="PCM_16") as track:
            for idx, path in enumerate(paths):
                _check(cancel)
                samples, rate = await asyncio.to_thread(sf.read, path, dtype="int16")
                if rate != RATE:
                    raise ListeningError("Bản thu nghe thử không đúng tần số.")
                if natural:
                    _, _, _, start, lead, _, end = schedule[idx]
                    tail = (end-start-lead)*TICK - len(samples)
                else:
                    lead, tail = 5, 11*TICK
                _silence(track, lead*TICK)
                track.write(samples)
                _silence(track, tail)
        _check(cancel)
        output.replace(dest / "preview.wav")
    progress(steps, steps, "Đã tạo bản nghe thử.")


def _trim_dead_air(path, output):
    """Shorten only very quiet *internal* TTS gaps, leaving breaths and the cache intact."""
    samples, rate = sf.read(path, dtype="int16")
    # Require about 700 ms of uninterrupted digital silence. Retain a clear
    # sentence break on both sides of the cut. Never trim spoken word endings.
    on = np.flatnonzero(np.abs(samples.astype(np.int32)) > 24)
    cuts = np.flatnonzero(np.diff(on) > round(.70*rate))
    if not len(cuts):
        return path
    pieces, begin = [], 0
    for i in cuts:
        pieces.append(samples[begin:on[i]+rate//4])
        begin = on[i+1]-rate//4
    pieces.append(samples[begin:])
    sf.write(output, np.concatenate(pieces), rate, subtype="PCM_16")
    return output


async def _timeline(paths, lines, seconds, work, ffmpeg, cancel, *, natural=True, fit_voice=False):
    """Plan full utterances at 40 ms resolution, sharing spare time across natural pauses."""
    total = seconds * FPS
    chapter, chapters = 0, []
    for i, line in enumerate(lines):
        if not i or line.get("chapter") != lines[i-1].get("chapter"):
            chapter += 1
        chapters.append(chapter)
    pause = ([_turn_pause(lines, i) for i in range(len(lines))] if natural else
             [15 if i == len(lines)-1 or chapters[i] != chapters[i+1] else 8 for i in range(len(lines))])
    if natural:
        cleaned = {}
        for i, path in enumerate(paths):
            _check(cancel)
            if path not in cleaned:
                cleaned[path] = await asyncio.to_thread(_trim_dead_air, path, work / f"gap{i}.wav")
            paths[i] = cleaned[path]
    lengths = [math.ceil(sf.info(p).frames / TICK) for p in paths]
    required = sum(lengths) + sum(pause)
    if fit_voice:
        if not natural:
            raise ListeningError("Thời lượng theo giọng đọc chỉ dùng cho hội thoại tự nhiên.")
        if required > 5400*FPS:
            raise ListeningError("Bản đọc vượt 90 phút. Chia kịch bản thành hai tập ngắn hơn.")
        total = required
    # A few frames should not turn an almost complete second pass into long
    # silences after every line. Give up spare gap time before changing tempo.
    double = natural and 185*required <= 100*total < 200*required
    budget = total // 2 if double else total
    if natural and required > budget:
        reserve = [p - (9 if p == 13 else 2) for p in pause]
        capacity = sum(reserve)
        remove = min(capacity, required - budget)
        used = freed = 0
        for idx, ticks in enumerate(reserve):
            used += ticks
            cumulative = round(remove * used / capacity)
            pause[idx] -= cumulative - freed
            freed = cumulative
        required -= freed
    if required > budget:
        # Mild, pitch-preserving compression only. Retain the originals for
        # subsequent edits and remeasure atempo's actual output before placement.
        speed = (1.007 * sum(lengths) / max(1, budget - sum(pause) - .5*len(paths)) if natural
                 else 1.02 * sum(lengths) / max(1, budget - sum(pause) - len(paths)))
        if speed > 1.2:
            raise ListeningError(f"Lời thoại quá dài. Hãy rút ngắn bài hoặc chọn ít nhất {math.ceil(required/FPS)} giây.")
        faster = {}
        for i, path in enumerate(paths):
            _check(cancel)
            if path not in faster:
                wav = work / f"short{i}.wav"
                await _run(ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-af", f"atempo={speed:.8f}",
                           "-c:a", "pcm_s16le", str(wav), timeout=45)
                faster[path] = wav
            paths[i] = faster[path]
            lengths[i] = math.ceil(sf.info(paths[i]).frames / TICK)
        required = sum(lengths) + sum(pause)
        if required > budget:
            raise ListeningError("Lời thoại quá dài. Tăng thời lượng để nghe trọn các câu.")
    # If there is time for a complete replay, replay all chapters in sequence.
    # Otherwise the remaining time is a chance to repeat each line out loud.
    passes = min(3, max(1, total // (required + (0 if natural else 12 * len(paths)))))
    weights = [length + 30 for length in lengths]
    extra = total - passes * required
    # Reserve the initial reading at conversational pace. Additional time is
    # used for practice during replays, not dead air after each first exchange.
    fluent = natural and passes > 1
    weighted = sum(weights) * (passes - int(fluent))
    elapsed = weight = distributed = 0
    schedule = []
    for repeat in range(passes):
        for idx, length in enumerate(lengths):
            if repeat or not fluent:
                weight += weights[idx]
            cumulative = round(extra * weight / weighted)
            gap = pause[idx] + cumulative - distributed
            distributed = cumulative
            start = elapsed
            elapsed += length + gap
            lead = (min(3 if idx == 0 else 1, gap-1) if natural else min(9, gap // 3))
            if gap - lead > max(7*FPS, min(12*FPS, length + 2*FPS)):
                raise ListeningError(f"Kịch bản quá ngắn cho thời lượng đã chọn. Thêm lượt thoại hoặc chọn "
                                     f"khoảng {math.ceil(required / FPS)} giây để nghe một lượt.")
            schedule.append((idx, repeat, chapters[idx], start, lead, start + lead + length, elapsed))
    return schedule


@lru_cache(maxsize=96)
def _font(size, lang, bold=True):
    if lang not in ("ja", "ko", "zh"):
        return load_system_font(size, bold=bold)
    mac = Path("/System/Library/Fonts")
    win = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
    names = {"ja": ("meiryob.ttc", "meiryo.ttc", "msgothic.ttc"),
             "zh": ("msyhbd.ttc", "msyh.ttc", "simsun.ttc"),
             "ko": ("malgunbd.ttf", "malgun.ttf", "gulim.ttc")}[lang]
    for path in ([mac / ("AppleSDGothicNeo.ttc" if lang == "ko" else "Supplemental/Arial Unicode.ttf")]
                 + [win / name for name in names[int(not bold):]]
                 + [Path("/usr/share/fonts/opentype/noto") / f"NotoSansCJK-{style}.ttc"
                    for style in ("Bold", "Regular")]
                 + [Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")]):
        if path.is_file():
            try:
                index = {"ja": 0, "ko": 1, "zh": 2}[lang] if path.name.startswith("NotoSansCJK") else 0
                return ImageFont.truetype(str(path), size, index=index)
            except OSError:
                continue
    raise ListeningError("Thiếu phông chữ Đông Á. Cài Noto Sans CJK hoặc gói ngôn ngữ tương ứng của hệ điều hành.")


def _wrap(text, font, width, lang):
    words = list(text) if lang in ("ja", "zh") else text.split()
    space = "" if lang in ("ja", "zh") else " "
    result = []
    for word in words:
        if result and font.getlength(result[-1] + space + word) <= width:
            result[-1] += space + word
        else:
            result.append(word)
    if len(result) == 2 and space:
        # Balance a short last line without sacrificing the type size.
        for i in range(len(words) - 1, 0, -1):
            pair = [" ".join(words[:i]), " ".join(words[i:])]
            if max(map(font.getlength, pair)) < max(map(font.getlength, result)):
                result = pair
    return result


def _block(draw, text, lang, color, x, y, width, height, size, *, bold=True):
    if not text:
        return
    for px in range(size, 17, -2):
        font = _font(px, lang, bold)
        lines = _wrap(text, font, width, lang)
        if any(font.getlength(line) > width for line in lines):
            continue
        rows = "\n".join(lines)
        spacing = max(3, px // 7)
        a, b, c, d = draw.multiline_textbbox((0, 0), rows, font, spacing=spacing)
        if d-b <= height:
            draw.multiline_text((x-a, y-b+(height-d+b)//2), rows, color, font, spacing=spacing)
            return
    raise ListeningError("Có câu quá dài để hiển thị rõ. Hãy chia câu thành hai lượt thoại.")


def _background(image: Path):
    try:
        with Image.open(image) as original:
            if original.width * original.height > 48_000_000:
                raise ListeningError("Ảnh minh họa quá lớn. Hãy chọn ảnh dưới 48 megapixel.")
            scene = ImageOps.fit(ImageOps.exif_transpose(original).convert("RGB"), (1280, 720),
                                 method=Image.Resampling.LANCZOS)
    except (OSError, Image.DecompressionBombError):
        raise ListeningError("Không mở được ảnh minh họa cho bài nghe.") from None
    # Keep the faces on the upper right in the light. Darken only the two
    # reading areas, with smooth edges instead of a box over the picture.
    y, x = np.ogrid[:720, :1280]
    side = np.clip(1 - x / 620., 0, 1) ** 1.5
    lower = np.clip((y - 260) / 244., 0, 1)
    fade = .95 * (1 - (1 - side * .91) * (1 - lower ** 2 * (3 - 2 * lower)))
    mask = Image.fromarray(np.uint8(fade * 255))
    return Image.composite(Image.new("RGB", scene.size, "#07111e"), scene, mask)


def _slide(scene, episode, lang, second, level, slot, chapters, practice=False):
    idx, repeat, chapter, *_ = slot
    lines = episode["lines"]
    line = lines[idx]
    female = line["speaker"] == "female"
    name = _text((episode.get("speakers") or {}).get(line["speaker"]))
    name = name or VOICES[lang][not female].split("-")[-1].removesuffix("Neural")
    accent = "#ffd080" if female else "#80e5ce"
    paper = "#fffaf0"
    frame = scene.copy()
    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle((54, 43, 119, 78), 10, fill="#ffd080")
    draw.text((86, 61), level, "#112436", _font(22, "en"), anchor="mm")
    draw.text((136, 61), NAMES[lang].upper(), paper, _font(21, lang), anchor="lm")
    _block(draw, _text(episode.get("title")), lang, paper, 54, 89, 474, 81, 46)
    if second:
        _block(draw, _text(episode.get("subtitle")), second, "#e1eaf6", 54, 174, 460, 56, 27, bold=False)
    draw.text((54, 275), f"{chapter:02} / {chapters:02}", "#ffd080", _font(22, "en"), anchor="lm")
    _block(draw, _text(line.get("chapter")), lang, paper, 157, 247, 336, 57, 23)
    for j, h in enumerate((8, 20, 32, 18, 25, 11)):
        x = 56 + 7*j
        draw.rounded_rectangle((x, 418-h/2, x+3, 418+h/2), 2, fill=accent)
    _block(draw, name, lang, accent, 112, 397, 480, 40, 30)
    passes = episode.get("_passes", 1)
    if practice:
        draw.text((907 if passes > 1 else 1030, 418), PRACTICE[second or lang], accent,
                  _font(23, second or lang), anchor="rm")
    if passes > 1:
        draw.arc((958, 407, 979, 428), -75, 231, fill=accent, width=3)
        draw.polygon(((955, 407), (964, 410), (956, 417)), fill=accent)
        draw.text((993, 418), f"{repeat+1}/{passes}", accent, _font(23, "en"), anchor="lm")
    draw.text((1226, 418), f"{idx+1:02} / {len(lines):02}", paper, _font(23, "en"), anchor="rm")
    _block(draw, _text(line["text"]), lang, paper, 54, 450, 1172, 115 if second else 204, 47 if second else 55)
    if second:
        _block(draw, _text(line["translation"]), second, "#d0e2f1", 54, 576, 1172, 85, 35, bold=False)
    draw.rounded_rectangle((54, 682, 1226, 687), 2, fill="#385267")
    draw.rounded_rectangle((54, 682, 54 + max(6, round(1172*(idx+1)/len(lines))), 687), 2, fill=accent)
    return frame


def _silence(track, samples):
    zeros = np.zeros(min(RATE, samples), dtype=np.int16)
    while samples > 0:
        track.write(zeros[:samples])
        samples -= len(zeros)


def _compose(episode, lang, second, level, images, paths, schedule, work, progress, cancel):
    episode = {**episode, "_passes": schedule[-1][1]+1}
    lines = episode["lines"]
    chapters = schedule[-1][2]
    current = None
    subtitles, manifest = [], ["ffconcat version 1.0"]
    plain = str.maketrans({"\\": "＼", "{": "｛", "}": "｝", "<": "＜", ">": "＞"})
    with sf.SoundFile(work / "track.wav", "w", samplerate=RATE, channels=1, subtype="PCM_16") as track:
        for turn, slot in enumerate(schedule, 1):
            _check(cancel)
            idx, repeat, chapter, start, lead, finish, end = slot
            line = lines[idx]
            subtitles.append(f"{turn}\n{_timestamp(start/FPS)} --> {_timestamp(end/FPS)}\n"
                             + _text(line["text"]).translate(plain)
                             + ("\n" + _text(line["translation"]).translate(plain) if second else "") + "\n\n")
            speech, rate = sf.read(paths[idx], dtype="int16")
            remaining = (end-start-lead)*TICK - len(speech)
            if rate != RATE or remaining < 0:
                raise ListeningError(f"Giọng đọc lượt {idx+1} không khớp thời gian.")
            _silence(track, lead*TICK)
            track.write(speech)
            _silence(track, remaining)

            image = images[min(chapter-1, len(images)-1) if chapters > 1 else idx*len(images)//len(lines)]
            if image != current:
                background = _background(image)
                current = image
            # A prompt to repeat is shown only if there's a useful practice gap.
            spans = [(start, end, False)]
            if end - finish >= 42:
                spans = [(start, finish+3, False), (finish+3, end, True)]
            for left, right, practice in spans:
                filename = f"turn{turn:05}_{int(practice)}.jpg"
                slide = _slide(background, episode, lang, second, level, slot, chapters, practice)
                slide.save(work / filename, "JPEG", quality=94, subsampling=0)
                # In VFR mode the final image itself occupies one 25 Hz tick.
                last = turn == len(schedule) and right == end
                manifest += [f"file {filename}", f"duration {(right-left-int(last))/FPS:.6f}"]
                if last:
                    manifest.append(f"file {filename}")
            progress(turn, len(schedule))
    (work / "slides.txt").write_text("\n".join(manifest) + "\n", encoding="ascii", newline="\n")
    (work / "subtitles.srt").write_text("".join(subtitles), encoding="utf-8", newline="\n")


def _publish(work, dest):
    # Keep a previously finished episode intact if replacement fails on Windows.
    srt = dest / "subtitles.srt"
    backup = work / "previous.srt"
    if srt.is_file():
        srt.replace(backup)
    try:
        (work / "subtitles.srt").replace(srt)
        (work / "movie.mp4").replace(dest / "movie.mp4")
    except OSError:
        if backup.exists():
            backup.replace(srt)
        else:
            srt.unlink(missing_ok=True)
        raise


async def render_episode(episode: dict, lang: str, second: str, level: str, seconds: int,
                         images: list[Path], dest: Path, progress, cancel, *, voice_cache: Path | None = None,
                         local_vi: bool = False, natural: bool = True, expressive: bool = False,
                         fit_voice: bool = False) -> float:
    """Render the entire conversation, including breaks for shadowing, as H.264/AAC."""
    _check(cancel)
    if type(seconds) is not int or not 30 <= seconds <= 5400:
        raise ListeningError("Chọn thời lượng từ 30 giây đến 90 phút.")
    if second and (second not in VOICES or second == lang):
        raise ListeningError("Chọn ngôn ngữ dịch khác tiếng gốc hoặc tắt dòng dịch.")
    if not images or not all(Path(image).is_file() for image in images):
        raise ListeningError("Chưa tìm thấy ảnh minh họa cho bài nghe.")
    lines = episode.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ListeningError("Chưa có lời thoại cho bài nghe.")
    if fit_voice and not natural:
        raise ListeningError("Thời lượng theo giọng đọc chỉ dùng cho hội thoại tự nhiên.")
    if not fit_voice and seconds > len(lines) * 3 * (90+12):
        raise ListeningError("Kịch bản quá ngắn. Hãy thêm lượt thoại hoặc giảm thời lượng bài nghe.")
    if second and any(not isinstance(s, dict) or not _text(s.get("translation")) for s in lines):
        raise ListeningError("Còn thiếu bản dịch. Bổ sung phần dịch hoặc tắt dòng phụ đề thứ hai.")
    for language in (lang, second):
        if language in ("zh", "ko", "ja"):
            _font(23, language)  # Detect a missing font before contacting TTS.
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    steps = 2*len(lines) + 1
    paths = await prepare_voices(episode, lang, level, voice_cache or dest,
                                 lambda n, _, note: progress(n, steps, note), cancel,
                                 local_vi=local_vi, natural=natural, expressive=expressive)
    ffmpeg, probe = await asyncio.to_thread(ensure_ffmpeg)
    with tempfile.TemporaryDirectory(prefix=".episode-", dir=dest) as tmp:
        work = Path(tmp)
        schedule = await _watch(_timeline(paths, lines, seconds, work, ffmpeg, cancel,
                                          natural=natural, fit_voice=fit_voice), cancel)
        seconds = schedule[-1][-1] / FPS
        loop = asyncio.get_running_loop()

        def on_progress(done, count):
            if not cancel():
                progress(len(lines) + done*len(lines)//count, steps, f"Đang đặt phụ đề và lời thoại {done}/{count}")

        def update(done, count):
            loop.call_soon_threadsafe(on_progress, done, count)

        # Run cancellation checks on the event loop. Wait for the worker to
        # close its WAV before removing the scratch directory on Windows.
        stop = threading.Event()
        drawing = asyncio.create_task(asyncio.to_thread(
            _compose, episode, lang, second, level, images, paths, schedule, work, update, stop.is_set))
        try:
            while not drawing.done():
                _check(cancel)
                await asyncio.wait([drawing], timeout=.2)
            await drawing
        finally:
            stop.set()
            await asyncio.gather(drawing, return_exceptions=True)
        _check(cancel)
        progress(steps-1, steps, "Đang ghép hình và giọng đọc…")
        movie = work / "movie.mp4"
        # Encode only changes in the illustration and captions. Each H.264
        # frame holds until its next timestamp, even in a 90-minute episode.
        await _watch(_run(
            ffmpeg, "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
            "-protocol_whitelist", "file", "-f", "concat", "-safe", "1", "-i", str(work / "slides.txt"),
            "-i", str(work / "track.wav"), "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1",
            "-fps_mode", "vfr", "-vf", "setsar=1,format=yuv420p", "-c:v", "libx264", "-threads", "4",
            "-preset", "veryfast", "-crf", "17", "-bf", "0", "-g", "8", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-t", str(seconds),
            str(movie), timeout=max(120, seconds)), cancel)
        video, audio, container = await _streams(probe, movie)
        if (not audio or (video["width"], video["height"]) != (1280, 720)
                or any(abs(float(stream["duration"]) - seconds) > .005 for stream in (video, audio, container))):
            raise ListeningError("Thời lượng hình và âm thanh chưa khớp. Hãy xuất lại từ các lượt đã thu.")
        _check(cancel)
        _publish(work, dest)
    progress(steps, steps, "Đã xuất phim và phụ đề.")
    return seconds
