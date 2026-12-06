from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from .config import ensure_ffmpeg


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        err_tail = "\n".join(proc.stderr.splitlines()[-15:])
        raise RuntimeError(f"Lỗi xử lý đa phương tiện:\n{err_tail}")
    return proc


def ffmpeg_has_filter(filter_name: str) -> bool:
    ffmpeg, _ = ensure_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-filters"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return any(f" {filter_name} " in line for line in proc.stdout.splitlines())


def ffmpeg_has_encoder(encoder_name: str) -> bool:
    ffmpeg, _ = ensure_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-encoders"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return any(f" {encoder_name} " in line for line in proc.stdout.splitlines())


def get_media_info(video_path: Path) -> dict[str, Any]:
    _, ffprobe = ensure_ffmpeg()
    proc = run_cmd(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,codec_tag_string,pix_fmt,width,height,channels",
            "-of",
            "json",
            str(video_path),
        ]
    )
    data = json.loads(proc.stdout or "{}")
    duration = float(data.get("format", {}).get("duration", 0.0) or 0.0)
    width = 1280
    height = 720
    has_audio = False
    has_video = False
    vcodec = ""
    vtag = ""
    pix_fmt = ""
    acodec = ""
    audio_channels = 0

    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video" and not has_video:
            has_video = True
            width = int(stream.get("width") or 1280)
            height = int(stream.get("height") or 720)
            vcodec = str(stream.get("codec_name") or "").lower()
            vtag = str(stream.get("codec_tag_string") or "").lower()
            pix_fmt = str(stream.get("pix_fmt") or "").lower()
        elif ctype == "audio" and not has_audio:
            has_audio = True
            acodec = str(stream.get("codec_name") or "").lower()
            audio_channels = int(stream.get("channels") or 2)

    if duration <= 0:
        duration = 0.0

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "has_audio": has_audio,
        "has_video": has_video,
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


def ensure_universal_h264_mp4(
    input_video: Path,
    output_mp4: Path,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> Path:
    """
    Guarantee universal playback on macOS QuickTime Player, Finder Spacebar, Safari/Chrome/Webview, iOS, and CapCut:
    - Video MUST be H.264 (avc1) + yuv420p + even width/height (converts AV1 / VP9 / VP8 / HEVC automatically via Apple GPU).
    - Audio MUST be AAC-LC (mp4a) stereo/mono 44.1kHz+.
    - Container MUST be MP4 with `+faststart` moov atom at the beginning.
    """
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(input_video)
    vcodec = info["vcodec"]
    pix_fmt = info["pix_fmt"]
    acodec = info["acodec"]
    w, h = int(info["width"]), int(info["height"])
    has_audio = bool(info["has_audio"])

    has_trim = (clip_start is not None and clip_start > 0) or (clip_end is not None and clip_end > 0)
    trim_in: list[str] = ["-ss", f"{clip_start:.2f}"] if (clip_start is not None and clip_start > 0) else []
    trim_out: list[str] = (
        ["-t", f"{clip_end - (clip_start or 0.0):.2f}"]
        if (clip_end is not None and (clip_start is None or clip_end > clip_start))
        else []
    )

    even_dims = (w % 2 == 0) and (h % 2 == 0)
    video_is_universal = (vcodec == "h264") and (pix_fmt in ("yuv420p", "")) and even_dims
    audio_is_universal = (not has_audio) or (acodec == "aac")

    same_file = input_video.resolve() == output_mp4.resolve()
    work_out = output_mp4.with_name(f"_tmp_univ_{output_mp4.name}") if same_file else output_mp4

    # Case 1: Already H.264 + yuv420p -> lossless copy video, transcode audio only if needed + faststart
    if video_is_universal and not has_trim:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(input_video),
            "-c:v",
            "copy",
            "-tag:v",
            "avc1",
        ]
        if has_audio:
            if audio_is_universal:
                cmd += ["-c:a", "copy"]
            else:
                cmd += ["-c:a", "aac", "-b:a", "256k", "-ar", "44100"]
        cmd += ["-movflags", "+faststart", str(work_out)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode == 0 and work_out.exists() and work_out.stat().st_size > 1024:
            if same_file:
                work_out.replace(output_mp4)
            return output_mp4

    # Case 2: AV1 / VP9 / HEVC / odd dimensions / trimmed -> ultra-fast Apple Silicon GPU H.264 (with libx264 fallback)
    encoders = ["h264_videotoolbox", "libx264"] if ffmpeg_has_encoder("h264_videotoolbox") else ["libx264"]
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"

    last_err = ""
    for enc in encoders:
        cmd = [
            ffmpeg,
            "-y",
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
            cmd += ["-q:v", "74"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "20"]

        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "256k", "-ar", "44100"]
        cmd += ["-movflags", "+faststart", str(work_out)]

        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode == 0 and work_out.exists() and work_out.stat().st_size > 1024:
            if same_file:
                work_out.replace(output_mp4)
            return output_mp4
        last_err = "\n".join(proc.stderr.splitlines()[-15:])

    raise RuntimeError(f"Không thể chuẩn hoá video sang MP4 H.264 tương thích mọi máy:\n{last_err}")


def normalize_video_to_mp4(input_video: Path, output_mp4: Path) -> Path:
    """Ensure local/downloaded video is universal H.264 (avc1) + AAC MP4."""
    return ensure_universal_h264_mp4(input_video, output_mp4)
