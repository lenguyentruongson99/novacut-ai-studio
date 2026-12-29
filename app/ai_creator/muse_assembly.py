"""Assemble a complete single-take Muse batch in prompt order on this machine."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import shutil
import tempfile
import uuid
from contextlib import nullcontext
from pathlib import Path

from ..config import ensure_ffmpeg
from ..storage_manager import SUBFOLDER_MAP, get_output_root
from .muse_pool import API_PREFIX, LOCAL_SOURCE, MIN_FREE_BYTES, MuseQueue, QueueError
from .veo_gateway import is_veo

log = logging.getLogger(__name__)


async def _run(*args: str, timeout: int) -> bytes:
    # Wait for exactly one child. On shutdown, reap it before removing its scratch directory.
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout)
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
    if proc.returncode:
        raise ValueError("Không đọc hoặc xuất được video.")
    return stdout


async def _streams(ffprobe: str, source: Path) -> tuple[dict, dict | None, dict]:
    raw = await _run(
        ffprobe, "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
        "-show_entries", "stream=codec_type,width,height,duration,nb_frames:stream_disposition=attached_pic:format=duration",
        "-of", "json", str(source), timeout=30,
    )
    info = json.loads(raw)
    streams = info["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video or not video.get("width") or not video.get("height"):
        raise ValueError("Thiếu luồng hình.")
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    return video, audio, info["format"]


async def _probe(ffprobe: str, source: Path) -> tuple[int, int, float, bool]:
    video, audio, container = await _streams(ffprobe, source)
    duration = float(video.get("duration") or container["duration"])
    return video["width"], video["height"], duration, audio is not None


def _canvas(ratio: str, width: int, height: int) -> tuple[int, int]:
    # Use an even canvas with the requested aspect ratio and preserve the whole shot.
    x, y = map(int, ratio.split(":"))
    unit = max(1, min(max(width, height), 1920) // (2 * max(x, y)))
    return 2 * x * unit, 2 * y * unit


def _timestamp(seconds: float) -> str:
    minutes, ms = divmod(round(seconds * 1000), 60_000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{ms // 1000:02},{ms % 1000:03}"


async def _normalize(ffmpeg: str, src: Path, dst: Path, size: tuple[int, int],
                     duration: float, has_audio: bool, *, target: int | None = None,
                     audio_seconds: float | None = None) -> float:
    # 30 fps gives exactly 1,600 samples/frame. Keep PCM until the final mux so AAC
    # encoder delay and padding cannot accumulate at hundreds of clip boundaries.
    width, height = size
    seconds = target if target is not None else max(1, round(duration * 30)) / 30
    length = f"{seconds:.8f}"
    audio = [] if has_audio else ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={length}"]
    retime_audio = False
    vf = "setpts=PTS-STARTPTS"
    af = "asetpts=PTS-STARTPTS,aresample=48000"
    if target is not None:
        # Retain both ends of each take. A 6 s Veo shot plays at 1.2x rather
        # than losing its final second. A finer timebase avoids 24 fps rounding.
        vf = f"settb=AVTB,setpts=(PTS-STARTPTS)*{target}/{duration:.8f}"
        if has_audio:
            # If narration outlasts the picture, fit the entire recording too.
            speed = max(duration, audio_seconds or 0.) / target
            if abs(speed - 1.) > .001:
                retime_audio = True
                steps = max(1, math.ceil(abs(math.log2(speed))))
                af += f",atempo={speed**(1/steps):.10f}" * steps
        samples = 48_000 * target
        af += (f",apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB,"
               f"afade=t=in:ss=0:ns=720,afade=t=out:ss={samples-720}:ns=720")
    else:
        af += f",apad=whole_dur={length}"
    vf += (f",scale={width}:{height}:force_original_aspect_ratio=decrease,"
           f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30")
    if target is not None:
        # fps may round down by one or two frames. Never insert black frames.
        vf += f",tpad=stop_mode=clone:stop_duration=0.5,trim=end_frame={30*target}"
    source = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
              "-protocol_whitelist", "file", "-f", "mov", "-i", str(src)]
    audio_opts = ["-af", af, "-ac", "2", "-c:a", "pcm_s16le"]
    # FFmpeg 8 can stall when atempo and setpts consume the same demuxer at
    # different rates. Finish the bounded PCM track first, then copy it as-is.
    with (tempfile.TemporaryDirectory(prefix=".retime-", dir=dst.parent) if retime_audio else nullcontext()) as tmp:
        if retime_audio:
            wav = str(Path(tmp) / "audio.wav")
            await _run(*source, "-vn", "-map", "0:a:0", "-map_metadata", "-1",
                       *audio_opts, "-t", length, wav, timeout=90)
            audio = ["-f", "wav", "-i", wav]
            audio_opts = ["-c:a", "copy"]
        await _run(
            *source, *audio, "-map", "0:V:0", "-map", "1:a:0" if audio else "0:a:0", "-map_metadata", "-1",
            "-vf", vf, *(["-r", "30"] if target is not None else []), *audio_opts, "-t", length,
            "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-bf", "0", "-movie_timescale", "48000", str(dst), timeout=600,
        )
    return seconds


class MuseAssembly:
    """One local export at a time. Plain Muse batches have no narration track."""

    def __init__(self, queue: MuseQueue):
        self.queue = queue
        self.db = queue.db
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS muse_assemblies (
                batch_id TEXT PRIMARY KEY, copies INTEGER NOT NULL, total INTEGER NOT NULL,
                output TEXT, error TEXT
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS film_tracks (
                run_id TEXT PRIMARY KEY, batch_id TEXT UNIQUE, voice TEXT NOT NULL,
                subtitles INTEGER NOT NULL, overview TEXT, narrations TEXT, srt TEXT
            )
        """)
        self.task: asyncio.Task | None = None
        self.batch_id = ""
        self.progress = 0
        self.message = ""

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    async def close(self):
        if self.running:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def register(self, batch: dict, copies: int):
        # Auto films register their export in the same transaction as all the items.
        with nullcontext() if self.db.in_transaction else self.db:
            self.db.execute("INSERT INTO muse_assemblies(batch_id, copies, total) VALUES (?,?,?)",
                            (batch["id"], copies, batch["total"]))

    def _metadata(self, bid: str):
        return self.db.execute("SELECT * FROM muse_assemblies WHERE batch_id=?", (bid,)).fetchone()

    @staticmethod
    def _saved(record) -> Path | None:
        if record and record["output"]:
            path = Path(record["output"])
            if not path.is_symlink() and path.is_file() and path.stat().st_size:
                return path
        return None

    def media(self, bid: str) -> Path:
        output = self._saved(self._metadata(bid))
        if not output:
            raise QueueError("Không tìm thấy bản phim đã ghép.", 404)
        return output

    def subtitle_file(self, bid: str) -> Path | None:
        row = self.db.execute("SELECT srt FROM film_tracks WHERE batch_id=?", (bid,)).fetchone()
        if row and row["srt"]:
            path = self.media(bid).with_suffix(".srt")
            if str(path) == row["srt"] and not path.is_symlink() and path.is_file() and path.stat().st_size:
                return path
        return None

    def detail(self, batch: dict) -> dict:
        record = self._metadata(batch["id"])
        return {**batch, "copies": record["copies"] if record else None,
                "assembly": self._status(batch["id"], record)}

    def status(self, bid: str) -> dict:
        self.queue.gateway_url(bid)  # Validate the local batch ID, no call to Muse.
        return self._status(bid, self._metadata(bid))

    def _status(self, bid: str, record) -> dict:
        result = {"status": "idle", "message": "", "progress": 0, "url": None, "saved_path": None}
        if self.running and self.batch_id == bid:
            result.update(status="running", message=self.message, progress=self.progress)
        elif path := self._saved(record):
            result.update(status="completed", message="Đã ghép phim và lưu vào Kho tệp.", progress=100,
                          saved_path=str(path), url=f"{API_PREFIX}/batches/{bid}/assembled.mp4")
            if self.subtitle_file(bid):
                result["srt_url"] = f"{API_PREFIX}/batches/{bid}/assembled.srt"
        elif not record:
            result.update(message="Lô cũ thiếu thông tin số bản mỗi cảnh. Hãy ghép thủ công ở phần Cắt ghép.")
        elif record["copies"] != 1:
            result.update(message="Để ghép tự động, hãy tạo một bản cho mỗi cảnh.")
        elif record["output"] or record["error"]:
            result.update(status="failed", message=record["error"] or "Tệp phim đã chuyển hoặc bị xóa. Có thể ghép lại.")
        return result

    def start(self, bid: str) -> dict:
        batch = self.queue.detail(bid)
        record = self._metadata(bid)
        current = self._status(bid, record)
        if current["status"] in ("running", "completed"):
            return current  # Double click or refresh should never start a second export.
        if not record or record["copies"] != 1:
            raise QueueError(current["message"])
        if self.running:
            raise QueueError("Đang ghép một lô khác. Hãy chờ ghép xong.")
        if batch["status"] != "completed" or batch["succeeded"] != record["total"] or batch["total"] != record["total"]:
            raise QueueError("Cần đủ tất cả cảnh thành công trước khi ghép phim.")
        paths = []
        for index, item in enumerate(batch["items"], 1):
            if item["index"] != index or item["status"] != "succeeded":
                raise QueueError(f"Thiếu cảnh {index}. Hãy kiểm tra lô.")
            try:
                paths.append(self.queue.media(bid, index))
            except QueueError:
                raise QueueError(f"Không tìm thấy cảnh {index}. Hãy khôi phục tệp trước khi ghép.") from None
        self.batch_id = bid
        self.progress = 0
        self.message = "Đang chuẩn bị ghép phim…"
        self.task = asyncio.create_task(self._assemble(bid, paths, batch["ratio"]))
        return self._status(bid, record)

    async def _assemble(self, bid: str, paths: list[Path], ratio: str):
        error = ""
        output = None
        srt = None
        try:
            target_seconds = self.queue.summaries(bid)[0].get("target_seconds")
            timed = target_seconds is not None
            if timed:
                from .film_dub import TIMED_SCENE_SECONDS

                if len(paths) * TIMED_SCENE_SECONDS != target_seconds:
                    raise QueueError("Số cảnh không khớp thời lượng phim đã chọn. Mỗi cảnh cần đúng 5 giây.")
            track = self.db.execute("SELECT * FROM film_tracks WHERE batch_id=?", (bid,)).fetchone()
            narration = []
            hook = ""
            dialogue = bool(track and track["voice"] == "de-dialogue")
            local_audio = dialogue and self.queue.gateway_url(bid) == LOCAL_SOURCE
            if track and (track["voice"] != "none" or track["subtitles"]):
                narration = json.loads(track["narrations"] or "[]")
                if not isinstance(narration, list) or len(narration) != len(paths):
                    raise QueueError("Lời dẫn không khớp số cảnh. Hãy kiểm tra lại kịch bản.")
                if not dialogue:
                    if not all(isinstance(line, str) for line in narration):
                        raise QueueError("Lời dẫn không phù hợp với chế độ lồng tiếng đã chọn.")
                    hook = json.loads(track["overview"] or "{}").get("hook")
                from .film_dub import dub_clip

            folder = get_output_root() / SUBFOLDER_MAP["edited"]
            ffmpeg, ffprobe = ensure_ffmpeg()
            with tempfile.TemporaryDirectory(prefix=".muse-", dir=folder) as scratch:
                work = Path(scratch)
                lines = []
                cues = []
                total_seconds = 0.0
                size = None
                for index, source in enumerate(paths, 1):
                    self.message = f"Đang xử lý cảnh {index}/{len(paths)}…"
                    if shutil.disk_usage(work).free < MIN_FREE_BYTES:
                        raise QueueError("Sắp hết dung lượng. Hãy dọn ổ đĩa trước khi ghép lại.")
                    try:
                        if source.is_symlink() or not source.is_file():
                            raise ValueError("Thiếu tệp.")
                        timing = {}
                        if timed:
                            video_stream, soundtrack, container = await _streams(ffprobe, source)
                            width, height = video_stream["width"], video_stream["height"]
                            duration = float(video_stream.get("duration") or container["duration"])
                            if duration < 2.5:
                                raise QueueError(f"Cảnh {index} quá ngắn. Hãy chọn video dài ít nhất 2,5 giây.")
                            audio = soundtrack is not None
                            timing["target"] = TIMED_SCENE_SECONDS
                            if soundtrack and (not dialogue or local_audio):
                                audio_seconds = float(soundtrack.get("duration") or duration)
                                if not 0 < audio_seconds <= 120:
                                    raise QueueError(f"Thời lượng âm thanh cảnh {index} không hợp lệ.")
                                timing["audio_seconds"] = audio_seconds
                        else:
                            width, height, duration, audio = await _probe(ffprobe, source)
                        if not 0 < duration <= 120:
                            raise ValueError("Thời lượng không hợp lệ.")
                        size = size or _canvas(ratio, width, height)
                        clip = work / f"clip_{index:04}.mov"
                        if local_audio and not audio:
                            raise QueueError(f"Cảnh {index} thiếu giọng tiếng Đức đã đồng bộ với hình.")
                        seconds = await _normalize(ffmpeg, source, clip, size, duration,
                                                   audio and (not dialogue or local_audio), **timing)
                        if narration and (dialogue or narration[index - 1].strip()):
                            action = "Lồng tiếng" if track["voice"] != "none" else "Căn phụ đề"
                            if local_audio:
                                action = "Ghép phụ đề Đức – Việt cho"
                            elif dialogue:
                                action = "Lồng tiếng Đức và ghép phụ đề Đức – Việt cho"
                            self.message = f"{action} cảnh {index}/{len(paths)}…"
                            dubbed = work / f"mix_{index:04}.mov"
                            try:
                                relative = await dub_clip(clip, dubbed, narration[index - 1], track["voice"],
                                                          bool(track["subtitles"]), seconds, work,
                                                          opening=not dialogue and index == 1 and narration[0] == hook,
                                                          use_source_voice=local_audio, timed=timed)
                            except QueueError as exc:
                                raise QueueError(f"Cảnh {index} · {exc}") from None
                            # Use the actual 30 fps timeline, not the requested Muse duration.
                            for start, end, text in relative:
                                if not 0 <= start < end <= seconds + 0.001:
                                    raise QueueError(f"Mốc phụ đề vượt quá thời lượng cảnh {index}.")
                                a, b = _timestamp(total_seconds + start), _timestamp(total_seconds + min(seconds, end))
                                cues.append(f"{len(cues) + 1}\n{a} --> {b}\n{text.strip()}\n\n")
                            dubbed.replace(clip)
                        total_seconds += seconds
                        # Rounding MOV container duration to milliseconds per clip
                        # could otherwise shift later shots by several frames.
                        lines.append(f"file {clip.name}\nduration {seconds:.8f}\n")
                    except (ValueError, KeyError, TimeoutError) as exc:
                        raise QueueError(f"Không xử lý được cảnh {index}. Hãy kiểm tra video và ổ đĩa.") from exc
                    self.progress = 90 * index // len(paths)

                self.message = "Đang ghép hình và âm thanh…"
                self.progress = 92
                manifest = work / "scenes.txt"
                manifest.write_text("".join(lines), encoding="utf-8")
                film = work / "film.mp4"
                await _run(
                    ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", "concat", "-safe", "1", "-i", str(manifest),
                    "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags",
                    "+faststart", str(film), timeout=max(120, int(total_seconds * 2)),
                )
                self.progress = 98
                self.message = "Đang kiểm tra hình, âm thanh và thời lượng…"
                if timed:
                    video, audio, container = await _streams(ffprobe, film)
                    if (not audio or (video["width"], video["height"]) != size
                            or int(video.get("nb_frames", 0)) != 30 * target_seconds
                            or any(abs(float(stream["duration"]) - target_seconds) > .001
                                   for stream in (video, audio, container))):
                        raise QueueError("Hình hoặc tiếng chưa khớp thời lượng phim đã chọn. Hãy kiểm tra các cảnh.")
                else:
                    w, h, elapsed, audio = await _probe(ffprobe, film)
                    if (w, h) != size or not audio or abs(elapsed - total_seconds) > 0.1:
                        raise QueueError("Thời lượng hoặc luồng phim chưa khớp. Hãy kiểm tra lại các cảnh.")
                base = self.queue.gateway_url(bid)
                if base.startswith("web:") or is_veo(base):
                    prefix = ("Web_" if base.startswith("web:") else "Veo_") + ("Deutsch" if dialogue else "phim")
                else:
                    prefix = "Deutsch" if dialogue else "Muse_phim"
                dest = folder / f"{prefix}_{bid}_{uuid.uuid4().hex[:8]}.mp4"
                if cues:
                    sidecar = work / "film.srt"
                    # Keep cue separators identical in downloaded SRT files on all platforms.
                    sidecar.write_text("".join(cues), encoding="utf-8", newline="\n")
                    sidecar.replace(dest.with_suffix(".srt"))
                try:
                    film.replace(dest)
                except OSError:
                    if cues:
                        dest.with_suffix(".srt").unlink(missing_ok=True)
                    raise
                if cues:
                    srt = str(dest.with_suffix(".srt"))
                output = str(dest)
        except QueueError as exc:
            error = str(exc)
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            log.warning("Muse assembly %s: %s", bid, type(exc).__name__)
            error = "Ghép phim thất bại. Hãy kiểm tra FFmpeg, dung lượng ổ đĩa và thử lại."
        with self.db:
            self.db.execute("UPDATE muse_assemblies SET output=?, error=? WHERE batch_id=?", (output, error, bid))
            self.db.execute("UPDATE film_tracks SET srt=? WHERE batch_id=?", (srt, bid))
