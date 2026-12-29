"""Relay only a decoded final video frame to the next scene."""
from __future__ import annotations

import asyncio
from pathlib import Path

from ..config import ensure_ffmpeg


async def last_frame(source: Path, destination: Path) -> None:
    """Decode through EOF, so the reference is the last frame, not the last keyframe."""
    if source.is_symlink() or not source.is_file():
        raise ValueError("Thiếu video nguồn.")
    ffmpeg = (await asyncio.to_thread(ensure_ffmpeg))[0]
    process = await asyncio.create_subprocess_exec(
        ffmpeg, "-nostdin", "-v", "error", "-y", "-xerror",
        "-protocol_whitelist", "file", "-f", "mov", "-sseof", "-1", "-i", str(source),
        "-map", "0:V:0", "-an", "-map_metadata", "-1",
        "-vf", "scale=1920:1920:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1",
        "-update", "1", "-q:v", "2", "-f", "image2", str(destination),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        code = await asyncio.wait_for(process.wait(), 60)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if code or not destination.is_file() or not 0 < destination.stat().st_size <= 20 * 1024**2:
        raise ValueError("Không đọc được khung hình cuối.")
