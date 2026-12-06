from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Optional

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .config import ensure_ffmpeg
from .schemas import AspectRatioType


def target_dimensions(aspect_ratio: AspectRatioType) -> tuple[int, int]:
    return (1280, 720) if aspect_ratio == "16:9" else (720, 1280)


def ffmpeg_has_videotoolbox() -> bool:
    ffmpeg, _ = ensure_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-encoders"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return " h264_videotoolbox " in proc.stdout


def extract_last_frame(video_path: Path, out_png: Path) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-sseof",
            "-0.15",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(out_png),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if not out_png.exists():
        subprocess.run(
            [ffmpeg, "-y", "-i", str(video_path), "-frames:v", "1", str(out_png)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
    return out_png


def _fit_cover(img: Image.Image, width: int, height: int) -> Image.Image:
    img = img.convert("RGB")
    src_w, src_h = img.size
    scale = max(width / max(1, src_w), height / max(1, src_h))
    nw, nh = int(round(src_w * scale)), int(round(src_h * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - width) // 2)
    top = max(0, (nh - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _fallback_cinematic_artwork(out_path: Path, width: int, height: int, seed: int) -> Path:
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    c1 = np.array([18, 28, 58], dtype=np.float32)
    c2 = np.array([115, 38, 92], dtype=np.float32)
    c3 = np.array([16, 132, 168], dtype=np.float32)
    rgb = c1 * (1 - y)[:, :, None] + c2 * (y * (1 - x))[:, :, None] + c3 * (y * x)[:, :, None]
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img, "RGBA")
    for _ in range(32):
        bx = int(rng.integers(0, width))
        by = int(rng.integers(0, height))
        rad = int(rng.integers(24, 140))
        col = (int(rng.integers(140, 255)), int(rng.integers(110, 230)), 255, int(rng.integers(20, 65)))
        draw.ellipse((bx - rad, by - rad, bx + rad, by + rad), fill=col)
    img = img.filter(ImageFilter.GaussianBlur(radius=8))
    img.save(out_path, quality=92)
    return out_path


def _compact_flux_prompt(prompt: str) -> str:
    """Condense verbose multi-clause Veo3 continuity prompt into a crisp <290-char Flux prompt so CDN URLs never time out."""
    import re as _re

    t = _re.sub(r"\[IMMUTABLE CHARACTER DNA:\s*", "", prompt)
    t = _re.sub(r"\[IMMUTABLE STYLE & LENS:\s*", "", t)
    t = t.replace("]", ", ")
    t = _re.sub(r"SEAMLESS CONTINUATION FROM PREVIOUS SHOT\s*\([^)]*\)\s*->\s*", "", t)
    t = _re.sub(r"->\s*ENDING POSE FOR NEXT SHOT\s*\([^)]*\)", "", t)
    t = t.replace("ACTION:", "")
    t = _re.sub(r"seed:\d+", "", t)
    t = " ".join(t.split())
    return (t[:285].rsplit(" ", 1)[0] if len(t) > 285 else t) + ", 8k RAW photorealistic DSLR"


_PROVIDER_COUNTER = 0
_PROVIDER_LOCK = threading.Lock()
_SCHNELL_LOCK = threading.Lock()
_HYPER_LOCK = threading.Lock()
_POLLINATIONS_LOCK = threading.Lock()


def _try_gradio_flux_schnell(clean_prompt: str, req_w: int, req_h: int, seed: int, headers: dict) -> Optional[Image.Image]:
    """Official Black Forest Labs FLUX.1-schnell public ZeroGPU Space (serialized per space to prevent concurrent rejection)."""
    if not _SCHNELL_LOCK.acquire(blocking=False):
        return None
    try:
        base = "https://black-forest-labs-flux-1-schnell.hf.space"
        safe_seed = max(0, int(seed) % 2147483647)
        with httpx.Client(timeout=28.0, follow_redirects=True, headers=headers) as c:
            r = c.post(
                f"{base}/gradio_api/call/infer",
                json={"data": [clean_prompt, safe_seed, False, req_w, req_h, 4]},
            )
            if r.status_code != 200:
                return None
            ev_id = r.json().get("event_id")
            if not ev_id:
                return None
            img_url = ""
            with c.stream("GET", f"{base}/gradio_api/call/infer/{ev_id}") as s:
                last_ev = ""
                for line in s.iter_lines():
                    if line.startswith("event:"):
                        last_ev = line.split(":", 1)[1].strip()
                    elif line.startswith("data:") and last_ev == "complete":
                        arr = json.loads(line[5:].strip())
                        if arr and isinstance(arr[0], dict):
                            img_url = arr[0].get("url") or f"{base}/gradio_api/file={arr[0].get('path', '')}"
                        break
                    elif last_ev == "error":
                        return None
            if img_url:
                ir = c.get(img_url)
                if ir.status_code == 200 and len(ir.content) > 4000:
                    return Image.open(io.BytesIO(ir.content)).convert("RGB")
        return None
    finally:
        _SCHNELL_LOCK.release()


def _try_gradio_hyper_flux(clean_prompt: str, req_w: int, req_h: int, seed: int, headers: dict) -> Optional[Image.Image]:
    """ByteDance Hyper-FLUX 8-Steps Space (serialized per space)."""
    if not _HYPER_LOCK.acquire(blocking=False):
        return None
    try:
        base = "https://bytedance-hyper-flux-8steps-lora.hf.space"
        safe_seed = max(0, int(seed) % 2147483647)
        with httpx.Client(timeout=28.0, follow_redirects=True, headers=headers) as c:
            r = c.post(
                f"{base}/call/process_image",
                json={"data": [req_h, req_w, 8, 3.5, clean_prompt, safe_seed]},
            )
            if r.status_code != 200:
                return None
            ev_id = r.json().get("event_id")
            if not ev_id:
                return None
            file_path = ""
            raw_url = ""
            with c.stream("GET", f"{base}/call/process_image/{ev_id}") as s:
                last_ev = ""
                for line in s.iter_lines():
                    if line.startswith("event:"):
                        last_ev = line.split(":", 1)[1].strip()
                    elif line.startswith("data:") and last_ev == "complete":
                        arr = json.loads(line[5:].strip())
                        if arr and isinstance(arr[0], dict):
                            file_path = arr[0].get("path") or ""
                            raw_url = arr[0].get("url") or ""
                        break
                    elif last_ev == "error":
                        return None
            for candidate in ([f"{base}/file={file_path}"] if file_path else []) + ([raw_url] if raw_url else []):
                if not candidate:
                    continue
                ir = c.get(candidate)
                if ir.status_code == 200 and len(ir.content) > 4000:
                    return Image.open(io.BytesIO(ir.content)).convert("RGB")
        return None
    finally:
        _HYPER_LOCK.release()


def _try_pollinations_flux(clean_prompt: str, req_w: int, req_h: int, seed: int, headers: dict) -> Optional[Image.Image]:
    import re as _re

    with _POLLINATIONS_LOCK:
        encoded = urllib.parse.quote(clean_prompt, safe="")
        with httpx.Client(timeout=22.0, follow_redirects=True, headers=headers) as client:
            for model_name in ("flux", "turbo"):
                url = (
                    f"https://image.pollinations.ai/prompt/{encoded}"
                    f"?width={req_w}&height={req_h}&seed={seed}&model={model_name}&nologo=true"
                )
                resp = client.get(url)
                if resp.status_code == 200 and len(resp.content) > 4000:
                    return Image.open(io.BytesIO(resp.content)).convert("RGB")
                if resp.status_code == 402 and model_name == "turbo":
                    m = _re.search(r"Retry after (\d+)s", resp.text)
                    wait_s = min(35, int(m.group(1)) + 1) if m else 12
                    time.sleep(wait_s)
                    resp2 = client.get(url)
                    if resp2.status_code == 200 and len(resp2.content) > 4000:
                        return Image.open(io.BytesIO(resp2.content)).convert("RGB")
    return None


def fetch_photorealistic_image(
    prompt: str,
    out_path: Path,
    width: int,
    height: int,
    seed: int = 42,
) -> Path:
    """Multi-provider 100% free photorealistic FLUX engine (FLUX.1-schnell, Hyper-FLUX & Pollinations Flux/Turbo)."""
    global _PROVIDER_COUNTER
    clean_prompt = _compact_flux_prompt(prompt)
    req_w = 1024 if width >= height else 768
    req_h = 576 if width >= height else 1344

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }

    with _PROVIDER_LOCK:
        idx = _PROVIDER_COUNTER
        _PROVIDER_COUNTER += 1

    providers = (
        [_try_gradio_flux_schnell, _try_gradio_hyper_flux, _try_pollinations_flux]
        if idx % 2 == 0
        else [_try_gradio_hyper_flux, _try_gradio_flux_schnell, _try_pollinations_flux]
    )

    for prov in providers:
        try:
            img = prov(clean_prompt, req_w, req_h, seed, headers)
            if img is not None:
                fitted = _fit_cover(img, width, height)
                fitted.save(out_path, format="JPEG", quality=93)
                return out_path
        except Exception:
            continue

    return _fallback_cinematic_artwork(out_path, width, height, seed)


def render_cinematic_motion_clip(
    image_path: Path,
    out_mp4: Path,
    duration: float,
    camera_motion: str,
    width: int,
    height: int,
    fps: int = 24,
) -> Path:
    """Render silky-smooth sub-pixel affine camera choreography without FFmpeg zoompan integer jitter."""
    ffmpeg, _ = ensure_ffmpeg()
    base_img = _fit_cover(Image.open(image_path), int(width * 1.18), int(height * 1.18))
    bw, bh = base_img.size
    total_frames = max(24, int(round(duration * fps)))

    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        enc,
        "-pix_fmt",
        "yuv420p",
        "-tag:v",
        "avc1",
    ]
    if enc == "h264_videotoolbox":
        cmd += ["-q:v", "70"]
    else:
        cmd += ["-preset", "veryfast", "-crf", "19"]
    cmd.append(str(out_mp4))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    for f_idx in range(total_frames):
        # Smooth cosine ease-in-out progress u in [0, 1]
        t_norm = f_idx / max(1, total_frames - 1)
        u = 0.5 - 0.5 * math.cos(math.pi * t_norm)

        if camera_motion == "zoom_in":
            scale = 1.0 - 0.12 * u
            cx, cy = bw * 0.5, bh * 0.48
        elif camera_motion == "zoom_out":
            scale = 0.88 + 0.12 * u
            cx, cy = bw * 0.5, bh * 0.48
        elif camera_motion == "pan_right":
            scale = 0.90
            cx = bw * (0.45 + 0.10 * u)
            cy = bh * 0.50
        elif camera_motion == "pan_left":
            scale = 0.90
            cx = bw * (0.55 - 0.10 * u)
            cy = bh * 0.50
        else:  # drift_up
            scale = 0.91
            cx = bw * 0.50
            cy = bh * (0.54 - 0.08 * u)

        crop_w = width * scale
        crop_h = height * scale
        x0 = cx - crop_w * 0.5
        y0 = cy - crop_h * 0.5
        ax = crop_w / width
        by = crop_h / height

        frame = base_img.transform(
            (width, height),
            Image.Transform.AFFINE,
            (ax, 0.0, x0, 0.0, by, y0),
            resample=Image.Resampling.BICUBIC,
        )
        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f"Lỗi xuất cảnh chuyển động: {err[-300:]}")
    return out_mp4


async def generate_veo3_clip(
    prompt: str,
    out_mp4: Path,
    api_key: str,
    veo_model: str = "veo-3.0-generate-preview",
    aspect_ratio: AspectRatioType = "16:9",
    init_image_path: Optional[Path] = None,
) -> Path:
    """Official Google Gemini Veo 3 / Veo 3.1 API with optional first-frame chaining for seamless continuity."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Chưa nhập Gemini API Key để gọi mô hình Google Veo 3.")

    base = "https://generativelanguage.googleapis.com/v1beta"
    instance: dict = {"prompt": prompt}
    if init_image_path and init_image_path.exists():
        b64 = base64.b64encode(init_image_path.read_bytes()).decode("ascii")
        mime = "image/png" if init_image_path.suffix.lower() == ".png" else "image/jpeg"
        instance["image"] = {"bytesBase64Encoded": b64, "mimeType": mime}

    payload = {
        "instances": [instance],
        "parameters": {
            "aspectRatio": aspect_ratio,
            "sampleCount": 1,
        },
    }

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.post(
            f"{base}/models/{veo_model}:predictLongRunning",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Veo 3 API từ chối yêu cầu ({resp.status_code}): {resp.text[:350]}")

        op_name = resp.json().get("name")
        if not op_name:
            raise RuntimeError("Veo 3 không trả về mã tiến trình predictLongRunning.")

        for _ in range(90):  # Up to ~9 minutes max wait
            await asyncio.sleep(6.0)
            poll = await client.get(
                f"{base}/{op_name}",
                headers={"x-goog-api-key": key},
            )
            if poll.status_code != 200:
                continue
            pdata = poll.json()
            if pdata.get("done"):
                if "error" in pdata:
                    raise RuntimeError(f"Lỗi Veo 3: {pdata['error']}")
                samples = (
                    pdata.get("response", {})
                    .get("generateVideoResponse", {})
                    .get("generatedSamples", [])
                )
                if not samples:
                    raise RuntimeError("Veo 3 hoàn tất nhưng không trả về mẫu video.")
                video_uri = samples[0].get("video", {}).get("uri")
                if not video_uri:
                    raise RuntimeError("Không tìm thấy URI tải video Veo 3.")
                dl = await client.get(video_uri, headers={"x-goog-api-key": key})
                dl.raise_for_status()
                out_mp4.write_bytes(dl.content)
                return out_mp4

    raise TimeoutError("Quá thời gian chờ Google Veo 3 tạo video.")


async def generate_muse_cloud_clip(
    prompt: str,
    out_mp4: Path,
    provider: str,
    api_key: str,
    endpoint: Optional[str] = None,
    ref_image_path: Optional[Path] = None,
    driving_video_url: Optional[str] = None,
) -> Path:
    """Connect to Muse (MusePose / MuseV / MuseTalk) or Kling/Wan I2V hosted on Fal.ai or Replicate."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Chưa nhập API Key (Fal.ai hoặc Replicate) cho chế độ Muse Cloud.")

    img_data_uri: Optional[str] = None
    if ref_image_path and ref_image_path.exists():
        mime = "image/png" if ref_image_path.suffix.lower() == ".png" else "image/jpeg"
        b64 = base64.b64encode(ref_image_path.read_bytes()).decode("ascii")
        img_data_uri = f"data:{mime};base64,{b64}"

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        if provider == "fal":
            ep = (endpoint or "fal-ai/wan-i2v").strip().strip("/")
            body: dict = {"prompt": prompt}
            if img_data_uri:
                body["image_url"] = img_data_uri
            if driving_video_url:
                body["video_url"] = driving_video_url

            sub = await client.post(
                f"https://queue.fal.run/{ep}",
                headers={"Authorization": f"Key {key}", "Content-Type": "application/json"},
                json=body,
            )
            if sub.status_code not in (200, 201, 202):
                raise RuntimeError(f"Fal/Muse API lỗi ({sub.status_code}): {sub.text[:300]}")
            sjson = sub.json()
            status_url = sjson.get("status_url")
            response_url = sjson.get("response_url")

            for _ in range(90):
                await asyncio.sleep(5.0)
                st = await client.get(status_url, headers={"Authorization": f"Key {key}"})
                st_data = st.json()
                if st_data.get("status") == "COMPLETED":
                    res = await client.get(response_url, headers={"Authorization": f"Key {key}"})
                    rjson = res.json()
                    vurl = (rjson.get("video") or {}).get("url") or rjson.get("video_url")
                    if not vurl:
                        raise RuntimeError(f"Không tìm thấy URL video từ Muse/Fal: {rjson}")
                    vbytes = (await client.get(vurl)).content
                    out_mp4.write_bytes(vbytes)
                    return out_mp4
                if st_data.get("status") in ("FAILED", "CANCELLED"):
                    raise RuntimeError(f"Muse/Fal báo lỗi: {st_data}")
        else:
            # Replicate API
            ep = (endpoint or "wavespeedai/wan-2.1-i2v-480p").strip()
            inp: dict = {"prompt": prompt}
            if img_data_uri:
                inp["image"] = img_data_uri
            if driving_video_url:
                inp["video"] = driving_video_url

            sub = await client.post(
                f"https://api.replicate.com/v1/models/{ep}/predictions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"input": inp},
            )
            if sub.status_code not in (200, 201):
                raise RuntimeError(f"Replicate Muse API lỗi ({sub.status_code}): {sub.text[:300]}")
            get_url = sub.json()["urls"]["get"]
            for _ in range(90):
                await asyncio.sleep(5.0)
                st = await client.get(get_url, headers={"Authorization": f"Bearer {key}"})
                sdata = st.json()
                if sdata.get("status") == "succeeded":
                    output = sdata.get("output")
                    vurl = output[0] if isinstance(output, list) else output
                    vbytes = (await client.get(vurl)).content
                    out_mp4.write_bytes(vbytes)
                    return out_mp4
                if sdata.get("status") in ("failed", "canceled"):
                    raise RuntimeError(f"Replicate Muse thất bại: {sdata.get('error')}")

    raise TimeoutError("Quá thời gian chờ Muse Cloud tạo video.")
