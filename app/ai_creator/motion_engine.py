"""
Unified REAL-MOTION engine for every AI human video (dance, cooking vlog, MC...).

Tries, in order, every engine that can actually make a real human move (arms, hands, hips,
hair, fabric, cooking actions) from a single real-human keyframe photo:

  1. Kling AI 1.6 Image-to-Video on Fal.ai          (if a Fal key is configured — paid, unlimited, most stable)
  2. Google Veo 3 Image-to-Video                      (if a Gemini key is configured — paid)
  3. Wan 2.2 14B / Wan 2.1 / LTX on HF ZeroGPU        (free; ~10x quota with a free hf_ token, small anonymous quota)

If none succeeds, the caller is told honestly (`is_real_motion=False`) so the UI can warn the user
instead of silently shipping a still photo.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .video_engines import (
    _resolve_fal_key,
    _resolve_hf_token,
    generate_muse_cloud_clip,
    generate_veo3_clip,
    generate_wan_realistic_dance_clip,
)


def _resolve_gemini_key(explicit: Optional[str]) -> str:
    if explicit and explicit.strip():
        return explicit.strip()
    try:
        from ..ai_hub import load_ai_connections

        cfg = load_ai_connections()
        return (getattr(cfg, "gemini_api_key", "") or "").strip()
    except Exception:
        return ""


def motion_capabilities(hf_token: Optional[str] = None, fal_key: Optional[str] = None, gemini_key: Optional[str] = None) -> dict:
    return {
        "hf_token": bool(_resolve_hf_token(hf_token)),
        "fal_key": bool(_resolve_fal_key(fal_key)),
        "gemini_key": bool(_resolve_gemini_key(gemini_key)),
    }


async def animate_real_human_clip(
    image_path: Path,
    motion_prompt: str,
    out_mp4: Path,
    duration_sec: float = 5.0,
    seed: int = 2026,
    hf_token: Optional[str] = None,
    fal_key: Optional[str] = None,
    gemini_key: Optional[str] = None,
    preferred: str = "auto",
    aspect_ratio: str = "9:16",
) -> tuple[Path, str]:
    """
    Returns (out_mp4, engine_name). Raises RuntimeError("NO_REAL_MOTION_ENGINE") if every engine failed.
    preferred: "auto" | "kling" | "veo3" | "wan"
    """
    import asyncio

    fal = _resolve_fal_key(fal_key)
    gem = _resolve_gemini_key(gemini_key)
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

    async def _veo() -> str:
        await generate_veo3_clip(
            prompt=motion_prompt,
            out_mp4=out_mp4,
            api_key=gem,
            aspect_ratio=aspect_ratio,  # type: ignore[arg-type]
            init_image_path=image_path,
        )
        return "Google Veo 3"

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
        order = [("wan", _wan), ("kling", _kling), ("veo3", _veo)]
    elif preferred == "veo3":
        order = [("veo3", _veo), ("kling", _kling), ("wan", _wan)]
    else:  # auto / kling: paid keys first because they are the only ones guaranteed to move every time
        order = [("kling", _kling), ("veo3", _veo), ("wan", _wan)]

    for tag, fn in order:
        if tag == "kling" and not fal:
            continue
        if tag == "veo3" and not gem:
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
    "⚠️ Các máy chủ GPU tạo chuyển động MIỄN PHÍ đã hết lượt cho máy bạn lúc này nên video đang dùng "
    "chuyển động máy quay nhẹ trên ảnh người thật (người chưa cử động tay/hông thật). "
    "Để LUÔN LUÔN có người thật múa tay, uốn eo, nấu ăn cử động thật: dán mã HuggingFace miễn phí (hf_...) "
    "hoặc khóa Fal.ai (Kling) / Gemini (Veo 3) vào ô Token GPU rồi tạo lại."
)
