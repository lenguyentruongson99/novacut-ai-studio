from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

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
            "format=duration:stream=codec_type,width,height",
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

    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video" and not has_video:
            has_video = True
            width = int(stream.get("width") or 1280)
            height = int(stream.get("height") or 720)
        elif ctype == "audio":
            has_audio = True

    if duration <= 0:
        # Fallback estimation if container header lacks format duration
        duration = 0.0

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "has_audio": has_audio,
        "has_video": has_video,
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


def normalize_video_to_mp4(input_video: Path, output_mp4: Path) -> Path:
    """Ensure local uploaded video is browser-streamable MP4 (fast remux if already H.264)."""
    if input_video.resolve() == output_mp4.resolve():
        return output_mp4
    ffmpeg, _ = ensure_ffmpeg()
    try:
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(input_video),
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(output_mp4),
            ]
        )
    except Exception:
        enc = "h264_videotoolbox" if ffmpeg_has_encoder("h264_videotoolbox") else "libx264"
        cmd = [ffmpeg, "-y", "-i", str(input_video), "-c:v", enc]
        if enc == "libx264":
            cmd += ["-preset", "veryfast", "-crf", "21"]
        else:
            cmd += ["-q:v", "65"]
        cmd += ["-c:a", "aac", "-movflags", "+faststart", str(output_mp4)]
        run_cmd(cmd)
    return output_mp4
