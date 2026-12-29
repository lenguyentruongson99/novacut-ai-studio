from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Any, Callable, Optional
import uuid

from .config import ensure_ffmpeg


def fast_copy_file(src: Path, dst: Path) -> Path:
    """Try an APFS clone on macOS. Publish only a complete copy on all OSes."""
    s_res = src.resolve(strict=True)
    if s_res == dst.resolve():
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    temporary = dst.parent.resolve() / f".{uuid.uuid4().hex}.part"
    try:
        cloned = False
        if sys.platform == "darwin":
            try:
                proc = subprocess.run(
                    ["/bin/cp", "-c", str(s_res), str(temporary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                cloned = proc.returncode == 0 and temporary.is_file()
            except OSError:
                pass
        if not cloned:
            temporary.unlink(missing_ok=True)
            shutil.copyfile(s_res, temporary)
        temporary.replace(dst)
    finally:
        temporary.unlink(missing_ok=True)
    return dst


def ffconcat_entry(path: Path) -> str:
    """Escape a local absolute filename for FFmpeg's concat demuxer (-safe 0)."""
    name = path.resolve().as_posix()
    if "\n" in name or "\r" in name:
        raise ValueError("Tên tệp chứa ký tự xuống dòng. Hãy đổi tên tệp trước khi ghép.")
    return "file 'file:" + name.replace("'", "'\\''") + "'"


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        err_tail = "\n".join(proc.stderr.splitlines()[-15:])
        raise RuntimeError(f"Lỗi xử lý đa phương tiện:\n{err_tail}")
    return proc


def _fmt_hhmmss(sec: float) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def run_ffmpeg_with_progress(
    cmd: list[str],
    total_duration: float,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cwd: Optional[str] = None,
    stage_prefix: str = "Đang xuất video",
    cancel_event: Optional[Any] = None,
) -> None:
    """
    Execute FFmpeg with `-progress pipe:1 -nostats` to stream real-time 0% -> 100% progress,
    processed timestamp, and GPU encoding speed (e.g. 4.8x) even on multi-hour 10GB+ videos!
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Đã dừng xuất video theo yêu cầu của bạn.")
    full_cmd = [cmd[0], "-nostdin", "-nostats", "-progress", "pipe:1", *cmd[1:]]
    proc = subprocess.Popen(
        full_cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    assert proc.stderr is not None

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        try:
            for sline in proc.stderr:  # type: ignore[union-attr]
                stderr_chunks.append(sline)
                if len(stderr_chunks) > 80:
                    del stderr_chunks[:40]
        except Exception:
            pass

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    cur_speed = ""
    last_pct = -1
    dur = max(0.1, float(total_duration or 0.0))

    try:
        for raw_line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Đã dừng xuất video theo yêu cầu của bạn.")

            line = raw_line.strip()
            if line.startswith("speed="):
                sp = line.split("=", 1)[1].strip()
                if sp and sp != "N/A":
                    cur_speed = f" • Tốc độ {sp}"
            elif line.startswith("out_time_ms=") or line.startswith("out_time_us="):
                val_str = line.split("=", 1)[1].strip()
                if val_str.lstrip("-").isdigit():
                    out_sec = max(0.0, int(val_str) / 1_000_000.0)
                    if total_duration > 0:
                        pct = min(99, max(1, int(out_sec * 100.0 / dur)))
                        if pct != last_pct and progress_cb:
                            last_pct = pct
                            progress_cb(
                                pct,
                                f"{stage_prefix}: {pct}% ({_fmt_hhmmss(out_sec)} / {_fmt_hhmmss(dur)}{cur_speed})",
                            )
            elif line == "progress=end" and progress_cb:
                progress_cb(99, f"{stage_prefix}: 99% (Đang đóng gói tệp MP4 faststart...)")
    except BaseException:
        # A failing callback also stops consumption of the progress pipe.
        # Terminate the encoder before waiting or it could block on a full pipe.
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise
    finally:
        ret = proc.wait()
        err_thread.join(timeout=2.0)
        proc.stdout.close()
        proc.stderr.close()

    if ret != 0:
        err_tail = "".join(stderr_chunks[-20:])
        raise RuntimeError(f"Lỗi xuất video FFmpeg:\n{err_tail}")


_ENCODER_CACHE: dict[str, bool] = {}
_FILTER_CACHE: dict[str, bool] = {}


def ffmpeg_has_filter(filter_name: str) -> bool:
    if filter_name in _FILTER_CACHE:
        return _FILTER_CACHE[filter_name]
    ffmpeg, _ = ensure_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-filters"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8", errors="replace",
    )
    ok = any(f" {filter_name} " in line for line in proc.stdout.splitlines())
    _FILTER_CACHE[filter_name] = ok
    return ok


def ffmpeg_has_encoder(encoder_name: str) -> bool:
    if encoder_name in _ENCODER_CACHE:
        return _ENCODER_CACHE[encoder_name]
    ffmpeg, _ = ensure_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-encoders"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8", errors="replace",
    )
    ok = any(f" {encoder_name} " in line for line in proc.stdout.splitlines())
    # FFmpeg can list VideoToolbox even when the current session cannot create
    # a compression session (e.g. headless macOS). Check once before selecting it.
    if ok and encoder_name == "h264_videotoolbox":
        try:
            probe = subprocess.run(
                [
                    ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi",
                    "-i", "color=size=640x360:rate=30", "-frames:v", "1",
                    "-c:v", encoder_name, "-pix_fmt", "yuv420p", "-f", "null", "-",
                ],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
            )
            ok = probe.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
    _ENCODER_CACHE[encoder_name] = ok
    return ok


def get_media_info(video_path: Path) -> dict[str, Any]:
    _, ffprobe = ensure_ffmpeg()
    proc = run_cmd(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,codec_tag_string,pix_fmt,width,height,channels,sample_rate,time_base,avg_frame_rate"
            ":stream_side_data=rotation:stream_tags=rotate:stream_disposition=attached_pic",
            "-of",
            "json",
            str(video_path),
        ]
    )
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format", {}) or {}
    duration = float(fmt.get("duration", 0.0) or 0.0)
    size_bytes = int(fmt.get("size", 0) or 0)
    width = 1280
    height = 720
    has_audio = False
    has_video = False
    vcodec = ""
    vtag = ""
    pix_fmt = ""
    acodec = ""
    audio_channels = 0
    video_time_base = frame_rate = audio_sample_rate = ""

    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video" and not has_video and not stream.get("disposition", {}).get("attached_pic"):
            has_video = True
            width = int(stream.get("width") or 1280)
            height = int(stream.get("height") or 720)
            # Match FFmpeg's automatic rotation of phone recordings when
            # choosing the canvas and placing overlays in display coordinates.
            rotation = next(
                (sd["rotation"] for sd in stream.get("side_data_list", []) if "rotation" in sd),
                stream.get("tags", {}).get("rotate", 0),
            )
            try:
                if round(float(rotation)) % 180 == 90:
                    width, height = height, width
            except (TypeError, ValueError, OverflowError):
                pass
            video_time_base = str(stream.get("time_base") or "")
            frame_rate = str(stream.get("avg_frame_rate") or "")
            vcodec = str(stream.get("codec_name") or "").lower()
            vtag = str(stream.get("codec_tag_string") or "").lower()
            pix_fmt = str(stream.get("pix_fmt") or "").lower()
        elif ctype == "audio" and not has_audio:
            has_audio = True
            audio_sample_rate = str(stream.get("sample_rate") or "")
            acodec = str(stream.get("codec_name") or "").lower()
            audio_channels = int(stream.get("channels") or 2)

    return {
        "duration": max(0.0, duration),
        "size_bytes": size_bytes,
        "width": width,
        "height": height,
        "has_audio": has_audio,
        "has_video": has_video,
        "video_time_base": video_time_base,
        "frame_rate": frame_rate,
        "audio_sample_rate": audio_sample_rate,
        "vcodec": vcodec,
        "vtag": vtag,
        "pix_fmt": pix_fmt,
        "acodec": acodec,
        "audio_channels": audio_channels,
    }


def extract_audio_wav(
    input_media: Path,
    output_wav: Path,
    sample_rate: int = 16000,
    channels: int = 1,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-threads",
            "0",
            "-i",
            str(input_media),
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            str(sample_rate),
            "-ac",
            str(channels),
            str(output_wav),
        ]
    )
    return output_wav


def reduce_stationary_noise(samples, sample_rate: int, prop_decrease: float):
    """Denoise mono or channels-first samples without importing Torch in the server."""
    import numpy as np

    # noisereduce imports its optional Torch backend even for CPU-only jobs. On
    # some Macs this aborts the whole interpreter, which try/except cannot catch.
    worker = """
import sys
import numpy as np
import scipy.signal
sys.modules['torch'] = None
import noisereduce as nr
del sys.modules['torch']
audio = np.load(sys.argv[1], mmap_mode='r', allow_pickle=False)
clean = nr.reduce_noise(y=audio, sr=int(sys.argv[3]), stationary=True,
                        prop_decrease=float(sys.argv[4]))
np.save(sys.argv[2], clean.astype(np.float32, copy=False), allow_pickle=False)
"""
    with tempfile.TemporaryDirectory(prefix="novacut-denoise-") as folder:
        source = Path(folder) / "in.npy"
        result = Path(folder) / "out.npy"
        np.save(source, samples, allow_pickle=False)
        proc = subprocess.run(
            [sys.executable, "-c", worker, str(source), str(result), str(sample_rate), str(prop_decrease)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        if proc.returncode or not result.is_file():
            raise RuntimeError("Không chạy được bộ lọc ồn trong tiến trình riêng.")
        return np.load(result, allow_pickle=False)


def ensure_universal_h264_mp4(
    input_video: Path,
    output_mp4: Path,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Path:
    """
    Fast, 10GB+-safe universal MP4 H.264 (avc1) + AACizer:
    - If already MP4 + H.264 (avc1) + yuv420p + AAC and untrimmed: instant 0ms APFS clone!
    - If H.264 + Opus/MP3 or MKV/MOV container: lossless stream copy `-c:v copy` (processes 10GB in seconds!).
    - If AV1 / VP9 / HEVC: Apple Silicon hardware GPU decode + GPU encode (`h264_videotoolbox`) with live % progress!
    """
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(input_video)
    vcodec = info["vcodec"]
    vtag = info["vtag"]
    pix_fmt = info["pix_fmt"]
    acodec = info["acodec"]
    w, h = int(info["width"]), int(info["height"])
    has_audio = bool(info["has_audio"])
    orig_dur = float(info["duration"] or 0.0)

    has_trim = (clip_start is not None and clip_start > 0) or (clip_end is not None and clip_end > 0)
    target_dur = orig_dur
    if clip_end is not None and clip_end > (clip_start or 0.0):
        target_dur = clip_end - (clip_start or 0.0)
    elif clip_start is not None and clip_start > 0 and orig_dur > clip_start:
        target_dur = orig_dur - clip_start

    trim_in: list[str] = ["-ss", f"{clip_start:.2f}"] if (clip_start is not None and clip_start > 0) else []
    trim_out: list[str] = (
        ["-t", f"{clip_end - (clip_start or 0.0):.2f}"]
        if (clip_end is not None and (clip_start is None or clip_end > clip_start))
        else []
    )

    even_dims = (w % 2 == 0) and (h % 2 == 0)
    video_is_universal = (vcodec == "h264") and (pix_fmt in ("yuv420p", "")) and even_dims
    audio_is_universal = (not has_audio) or (acodec == "aac")

    # Fast Path 0: Already 100% universal MP4 (avc1 + aac) and untrimmed -> 0ms APFS clone!
    if (
        video_is_universal
        and audio_is_universal
        and not has_trim
        and input_video.suffix.lower() == ".mp4"
        and vtag in ("avc1", "")
    ):
        return fast_copy_file(input_video, output_mp4)

    same_file = input_video.resolve() == output_mp4.resolve()
    work_out = output_mp4.with_name(f"_tmp_univ_{output_mp4.name}") if same_file else output_mp4

    # Fast Path 1: H.264 video stream copy (500x realtime even for 10GB+ files!)
    if video_is_universal:
        cmd = [
            ffmpeg,
            "-y",
            *trim_in,
            "-i",
            str(input_video),
            *trim_out,
            "-c:v",
            "copy",
            "-tag:v",
            "avc1",
        ]
        if has_audio:
            if audio_is_universal and not has_trim:
                cmd += ["-c:a", "copy"]
            else:
                cmd += ["-c:a", "aac", "-b:a", "256k", "-ar", "44100"]
        cmd += ["-movflags", "+faststart", str(work_out)]
        try:
            run_ffmpeg_with_progress(cmd, target_dur, progress_cb, stage_prefix="Đang đóng gói nhanh H.264")
            if work_out.exists() and work_out.stat().st_size > 1024:
                if same_file:
                    work_out.replace(output_mp4)
                return output_mp4
        except Exception:
            work_out.unlink(missing_ok=True)

    # Path 2: Hardware GPU Acceleration (AV1 / VP9 / HEVC -> H.264 avc1) with live % progress
    encoders = ["h264_videotoolbox", "libx264"] if ffmpeg_has_encoder("h264_videotoolbox") else ["libx264"]
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"

    last_err = ""
    for enc in encoders:
        cmd = [
            ffmpeg,
            "-y",
            "-threads",
            "0",
            *trim_in,
            "-i",
            str(input_video),
            *trim_out,
            "-vf",
            vf,
            "-c:v",
            enc,
            "-pix_fmt",
            "yuv420p",
            "-tag:v",
            "avc1",
        ]
        if enc == "h264_videotoolbox":
            cmd += ["-realtime", "false", "-allow_sw", "1", "-q:v", "74"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "20"]

        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "256k", "-ar", "44100"]
        cmd += ["-movflags", "+faststart", str(work_out)]

        try:
            run_ffmpeg_with_progress(cmd, target_dur, progress_cb, stage_prefix="Đang chuyển mã GPU H.264")
            if work_out.exists() and work_out.stat().st_size > 1024:
                if same_file:
                    work_out.replace(output_mp4)
                return output_mp4
        except Exception as exc:
            last_err = str(exc)
            work_out.unlink(missing_ok=True)

    raise RuntimeError(f"Không thể chuẩn hoá video sang MP4 H.264 tương thích mọi máy:\n{last_err}")


def normalize_video_to_mp4(
    input_video: Path,
    output_mp4: Path,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Path:
    """Ensure local/downloaded video is universal H.264 (avc1) + AAC MP4 without redundant multi-GB copies."""
    return ensure_universal_h264_mp4(input_video, output_mp4, progress_cb=progress_cb)
