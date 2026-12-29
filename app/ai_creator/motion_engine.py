"""Animate a keyframe with Kling or Wan, or with explicitly selected paid Veo 3.1."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .veo_gateway import VEO_MODELS
from .video_engines import (
    _resolve_fal_key,
    _resolve_hf_token,
    generate_muse_cloud_clip,
    generate_veo3_clip,
    generate_wan_realistic_dance_clip,
)


def motion_capabilities(hf_token: Optional[str] = None, fal_key: Optional[str] = None) -> dict:
    """Credentials available to automatic selection. Veo always requires explicit consent."""
    return {
        "hf_token": bool(_resolve_hf_token(hf_token)),
        "fal_key": bool(_resolve_fal_key(fal_key)),
    }


async def animate_real_human_clip(
    image_path: Path,
    motion_prompt: str,
    out_mp4: Path,
    duration_sec: float = 5.0,
    seed: int = 2026,
    hf_token: Optional[str] = None,
    fal_key: Optional[str] = None,
    *,
    preferred: str = "auto",
    aspect_ratio: str = "9:16",
    veo_project: str = "",
    veo_token: str = "",
    veo_model: str = VEO_MODELS[0],
) -> tuple[Path, str]:
    """
    Returns (out_mp4, engine_name). Raises RuntimeError("NO_REAL_MOTION_ENGINE") if every engine failed.
    preferred: "auto" | "kling" | "veo3" | "wan"
    """
    import asyncio

    if preferred == "veo3":
        await generate_veo3_clip(
            prompt=motion_prompt,
            out_mp4=out_mp4,
            veo_project=veo_project,
            veo_token=veo_token,
            veo_model=veo_model,
            aspect_ratio=aspect_ratio,
            init_image_path=image_path,
            duration=6,
        )
        return out_mp4, "Google Veo 3.1"

    fal = _resolve_fal_key(fal_key)
    errors: list[str] = []

    async def _kling() -> str:
        await generate_muse_cloud_clip(
            prompt=motion_prompt,
            out_mp4=out_mp4,
            provider="fal",
            api_key=fal,
            endpoint="fal-ai/kling-video/v1.6/standard/image-to-video",
            ref_image_path=image_path,
        )
        return "Kling AI 1.6 (Fal.ai)"

    async def _wan() -> str:
        _, name = await asyncio.to_thread(
            generate_wan_realistic_dance_clip,
            image_path,
            motion_prompt,
            out_mp4,
            max(3.0, min(5.0, duration_sec)),
            seed,
            hf_token,
        )
        return name

    order: list[tuple[str, object]] = []
    if preferred == "wan":
        order = [("wan", _wan), ("kling", _kling)]
    else:  # auto / kling: paid keys first because they are the only ones guaranteed to move every time
        order = [("kling", _kling), ("wan", _wan)]

    for tag, fn in order:
        if tag == "kling" and not fal:
            continue
        try:
            name = await fn()  # type: ignore[operator]
            if out_mp4.exists() and out_mp4.stat().st_size > 15_000:
                return out_mp4, name
        except Exception as exc:  # pragma: no cover - network dependent
            errors.append(f"{tag}: {str(exc)[:80]}")
            continue
    raise RuntimeError("NO_REAL_MOTION_ENGINE | " + " ; ".join(errors))


NO_MOTION_WARNING = (
    "ℹ️ Đang chạy trên máy (MoveNet 17-Khớp Xương & Đa Góc 60fps: tay, bàn tay, eo/hông và chân cử động trực tiếp trên máy mà không cần chờ hàng đợi GPU miễn phí). "
    "Nếu muốn mở thêm Cloud Video 3D (Wan 2.2 14B / Kling), bạn có thể dán mã HuggingFace miễn phí (hf_...) hoặc khóa Fal.ai ở thanh Token phía trên."
)
