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
    return (1920, 1080) if aspect_ratio == "16:9" else (1080, 1920)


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
    hf_token: Optional[str] = None,
) -> Path:
    """Multi-provider 100% free photorealistic FLUX engine (FLUX.1-schnell, Hyper-FLUX & Pollinations Flux/Turbo)."""
    global _PROVIDER_COUNTER
    clean_prompt = _compact_flux_prompt(prompt)
    req_w = 1024 if width >= height else 768
    req_h = 576 if width >= height else 1344

    headers = _gradio_headers(hf_token)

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


def _resolve_hf_token(explicit_token: Optional[str] = None) -> str:
    import os

    if explicit_token and explicit_token.strip():
        return explicit_token.strip()
    try:
        from ..ai_hub import load_ai_connections

        cfg = load_ai_connections()
        if getattr(cfg, "hf_token", "").strip():
            return cfg.hf_token.strip()
    except Exception:
        pass
    env_tok = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    cache_tok = Path.home() / ".cache" / "huggingface" / "token"
    if cache_tok.exists():
        try:
            return cache_tok.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return ""


def _resolve_fal_key(explicit_key: Optional[str] = None) -> str:
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    try:
        from ..ai_hub import load_ai_connections

        cfg = load_ai_connections()
        if getattr(cfg, "fal_api_key", "").strip():
            return cfg.fal_api_key.strip()
    except Exception:
        pass
    return ""


def _gradio_headers(hf_token: Optional[str] = None) -> dict[str, str]:
    hdrs = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }
    tok = _resolve_hf_token(hf_token)
    if tok:
        hdrs["Authorization"] = f"Bearer {tok}"
    return hdrs


def _extract_gradio_media_url(base_url: str, api_prefix: str, item: object) -> str:
    if isinstance(item, str):
        return item if item.startswith("http") else f"{base_url}{api_prefix}/file={item}"
    if isinstance(item, dict):
        inner = item.get("video") if isinstance(item.get("video"), dict) else item
        if isinstance(inner, dict):
            u = inner.get("url")
            if isinstance(u, str) and u.startswith("http"):
                return u
            p = inner.get("path")
            if isinstance(p, str) and p:
                return f"{base_url}{api_prefix}/file={p}"
        v_str = item.get("video")
        if isinstance(v_str, str) and v_str:
            return v_str if v_str.startswith("http") else f"{base_url}{api_prefix}/file={v_str}"
    return ""


def _try_idm_vton_space(
    base_url: str,
    model_img_path: Path,
    garment_img_path: Path,
    garment_desc: str,
    seed: int,
    headers: dict[str, str],
) -> Optional[Image.Image]:
    with httpx.Client(timeout=110.0, follow_redirects=True, headers=headers) as c:
        api_pre = "/gradio_api" if c.get(f"{base_url}/gradio_api/info", timeout=8.0).status_code == 200 else ""
        with model_img_path.open("rb") as f1, garment_img_path.open("rb") as f2:
            r1 = c.post(f"{base_url}{api_pre}/upload", files={"files": ("model.jpg", f1, "image/jpeg")})
            r2 = c.post(f"{base_url}{api_pre}/upload", files={"files": ("garment.jpg", f2, "image/jpeg")})
        if r1.status_code != 200 or r2.status_code != 200:
            return None
        u1, u2 = r1.json()[0], r2.json()[0]
        fd1 = {"path": u1, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        fd2 = {"path": u2, "orig_name": "garment.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        editor_val = {"background": fd1, "layers": [], "composite": None}
        cr = c.post(
            f"{base_url}{api_pre}/call/tryon",
            json={"data": [editor_val, fd2, garment_desc or "fashion clothing item", True, False, 30, int(seed) % 2147483647]},
        )
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        out_url = ""
        with c.stream("GET", f"{base_url}{api_pre}/call/tryon/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        out_url = _extract_gradio_media_url(base_url, api_pre, arr[0])
                    break
                elif last_ev == "error":
                    return None
        if out_url:
            ir = c.get(out_url)
            if ir.status_code == 200 and len(ir.content) > 4000:
                return Image.open(io.BytesIO(ir.content)).convert("RGB")
    return None


def _try_qwen_outfit_swap_space(
    model_img_path: Path,
    garment_img_path: Path,
    garment_desc: str,
    garment_category: str,
    seed: int,
    headers: dict[str, str],
) -> Optional[Image.Image]:
    base = "https://hugging-apps-qwen-image-outfit-swap.hf.space"
    extra_rule = (
        "Replace only the upper top garment, keep exact face, hair, lower bottoms, pose and background unchanged."
        if garment_category == "upper_body"
        else "Replace only the lower skirt/pants garment, keep exact face, hair, upper top, pose and background unchanged."
        if garment_category == "lower_body"
        else "Dress the person in this exact full outfit/dress while keeping exact face, hair, skin, pose and room background unchanged."
    )
    with httpx.Client(timeout=110.0, follow_redirects=True, headers=headers) as c:
        with model_img_path.open("rb") as f1, garment_img_path.open("rb") as f2:
            r1 = c.post(f"{base}/gradio_api/upload", files={"files": ("model.jpg", f1, "image/jpeg")})
            r2 = c.post(f"{base}/gradio_api/upload", files={"files": ("garment.jpg", f2, "image/jpeg")})
        if r1.status_code != 200 or r2.status_code != 200:
            return None
        u1, u2 = r1.json()[0], r2.json()[0]
        fd1 = {"path": u1, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        fd2 = {"path": u2, "orig_name": "garment.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        cr = c.post(
            f"{base}/gradio_api/call/swap",
            json={"data": [fd1, fd2, garment_desc or "trendy fashion outfit", "the person", extra_rule, 1.2, 20, int(seed) % 2147483647, False]},
        )
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        out_url = ""
        with c.stream("GET", f"{base}/gradio_api/call/swap/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        out_url = _extract_gradio_media_url(base, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    return None
        if out_url:
            ir = c.get(out_url)
            if ir.status_code == 200 and len(ir.content) > 4000:
                return Image.open(io.BytesIO(ir.content)).convert("RGB")
    return None


def _try_leffa_vton_space(
    model_img_path: Path,
    garment_img_path: Path,
    garment_category: str,
    seed: int,
    headers: dict[str, str],
) -> Optional[Image.Image]:
    base = "https://franciszzj-leffa.hf.space"
    vt_cat = garment_category if garment_category in ("upper_body", "lower_body", "dresses") else "upper_body"
    vt_model = "viton_hd" if vt_cat == "upper_body" else "dress_code"
    with httpx.Client(timeout=110.0, follow_redirects=True, headers=headers) as c:
        with model_img_path.open("rb") as f1, garment_img_path.open("rb") as f2:
            r1 = c.post(f"{base}/gradio_api/upload", files={"files": ("model.jpg", f1, "image/jpeg")})
            r2 = c.post(f"{base}/gradio_api/upload", files={"files": ("garment.jpg", f2, "image/jpeg")})
        if r1.status_code != 200 or r2.status_code != 200:
            return None
        u1, u2 = r1.json()[0], r2.json()[0]
        fd1 = {"path": u1, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        fd2 = {"path": u2, "orig_name": "garment.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        cr = c.post(
            f"{base}/gradio_api/call/leffa_predict_vt",
            json={"data": [fd1, fd2, "False", 24, 2.5, int(seed) % 2147483647, vt_model, vt_cat, "False"]},
        )
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        out_url = ""
        with c.stream("GET", f"{base}/gradio_api/call/leffa_predict_vt/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        out_url = _extract_gradio_media_url(base, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    return None
        if out_url:
            ir = c.get(out_url)
            if ir.status_code == 200 and len(ir.content) > 4000:
                return Image.open(io.BytesIO(ir.content)).convert("RGB")
    return None


def apply_virtual_tryon_garment(
    model_img_path: Path,
    garment_img_path: Path,
    out_path: Path,
    width: int,
    height: int,
    garment_category: str = "dresses",
    garment_desc: str = "",
    seed: int = 2026,
    hf_token: Optional[str] = None,
    fal_api_key: Optional[str] = None,
) -> tuple[Path, str]:
    """
    Dresses a photorealistic 9:16 human model in the shop's REAL uploaded clothing image!
    Cascades automatically across Fal Kling/Kolors VTON (if key present), IDM-VTON (Nymbo/Yisol),
    Qwen-Outfit-Swap, and Leffa VTON.
    """
    headers = _gradio_headers(hf_token)
    fal_key = _resolve_fal_key(fal_api_key)

    # 1. Optional Fal.ai Kling/Kolors Cloud VTON if seller configured a Fal key
    if fal_key:
        try:
            m_b64 = base64.b64encode(model_img_path.read_bytes()).decode("ascii")
            g_b64 = base64.b64encode(garment_img_path.read_bytes()).decode("ascii")
            with httpx.Client(timeout=120.0, follow_redirects=True) as fc:
                sub = fc.post(
                    "https://queue.fal.run/fal-ai/kling/v1-5/kolors-virtual-try-on",
                    headers={"Authorization": f"Key {fal_key}", "Content-Type": "application/json"},
                    json={
                        "human_image_url": f"data:image/jpeg;base64,{m_b64}",
                        "garment_image_url": f"data:image/jpeg;base64,{g_b64}",
                    },
                )
                if sub.status_code in (200, 201, 202):
                    sj = sub.json()
                    st_u, res_u = sj.get("status_url"), sj.get("response_url")
                    for _ in range(45):
                        time.sleep(3.0)
                        st = fc.get(st_u, headers={"Authorization": f"Key {fal_key}"}).json()
                        if st.get("status") == "COMPLETED":
                            rj = fc.get(res_u, headers={"Authorization": f"Key {fal_key}"}).json()
                            iu = (rj.get("image") or {}).get("url")
                            if iu:
                                im = Image.open(io.BytesIO(fc.get(iu).content)).convert("RGB")
                                _fit_cover(im, width, height).save(out_path, format="JPEG", quality=94)
                                return out_path, "Kling Kolors Virtual Try-On (Fal Cloud)"
                        elif st.get("status") in ("FAILED", "CANCELLED"):
                            break
        except Exception:
            pass

    # 2. Free ZeroGPU Multi-Space Virtual Try-On Cascade
    if garment_category == "upper_body":
        attempts = [
            ("IDM-VTON (Nymbo ZeroGPU)", lambda: _try_idm_vton_space("https://nymbo-virtual-try-on.hf.space", model_img_path, garment_img_path, garment_desc, seed, headers)),
            ("IDM-VTON (Yisol ZeroGPU)", lambda: _try_idm_vton_space("https://yisol-idm-vton.hf.space", model_img_path, garment_img_path, garment_desc, seed, headers)),
            ("Qwen Outfit Swap ZeroGPU", lambda: _try_qwen_outfit_swap_space(model_img_path, garment_img_path, garment_desc, garment_category, seed, headers)),
            ("Leffa Virtual Try-On ZeroGPU", lambda: _try_leffa_vton_space(model_img_path, garment_img_path, garment_category, seed, headers)),
        ]
    else:
        attempts = [
            ("Qwen Outfit Swap ZeroGPU", lambda: _try_qwen_outfit_swap_space(model_img_path, garment_img_path, garment_desc, garment_category, seed, headers)),
            ("IDM-VTON (Nymbo ZeroGPU)", lambda: _try_idm_vton_space("https://nymbo-virtual-try-on.hf.space", model_img_path, garment_img_path, garment_desc, seed, headers)),
            ("Leffa DressCode ZeroGPU", lambda: _try_leffa_vton_space(model_img_path, garment_img_path, garment_category, seed, headers)),
            ("IDM-VTON (Yisol ZeroGPU)", lambda: _try_idm_vton_space("https://yisol-idm-vton.hf.space", model_img_path, garment_img_path, garment_desc, seed, headers)),
        ]

    for label, fn in attempts:
        try:
            im = fn()
            if im is not None:
                _fit_cover(im, width, height).save(out_path, format="JPEG", quality=94)
                return out_path, label
        except Exception:
            continue

    raise RuntimeError(
        "Các máy chủ GPU Mặc Thử Đồ miễn phí đang quá tải lượt ẩn danh trong phút này. "
        "Bạn có thể dán miễn phí HuggingFace Token (hf_...) vào ô Token GPU bên dưới để mở x10 hạn mức miễn phí ngay lập tức!"
    )


def _try_wan22_faster_space(
    base_url: str,
    image_path: Path,
    prompt: str,
    duration_sec: float,
    seed: int,
    headers: dict[str, str],
    preview_schema: bool = False,
) -> Optional[bytes]:
    neg_zh = (
        "色调艳丽, 过曝, 静态, 细节模糊不清, 字幕, 风格, 作品, 画作, 画面, 静止, 整体发灰, 最差质量, 低质量, "
        "JPEG压缩残留, 丑陋的, 残缺的, 多余的手指, 画得不好的手部, 画得不好的脸部, 畸形的, 毁容的, 形态畸形的肢体, "
        "手指融合, 静止不动的画面, 杂乱的背景, 三条腿, 背景人很多, 倒着走"
    )
    safe_dur = max(2.5, min(5.0, round(float(duration_sec), 1)))
    safe_seed = max(0, int(seed) % 2147483647)
    with httpx.Client(timeout=150.0, follow_redirects=True, headers=headers) as c:
        with image_path.open("rb") as f:
            up = c.post(f"{base_url}/gradio_api/upload", files={"files": ("model.jpg", f, "image/jpeg")})
        if up.status_code != 200:
            return None
        u_path = up.json()[0]
        fd = {"path": u_path, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        if preview_schema:
            payload_data = [
                fd, None, prompt, 6, neg_zh, safe_dur, 1.0, 1.0, safe_seed, False,
                85, "UniPCMultistep", 5.0, "16", True, False, False,
            ]
        else:
            payload_data = [fd, prompt, 6, neg_zh, safe_dur, 1.0, 1.0, safe_seed, False]
        cr = c.post(f"{base_url}/gradio_api/call/generate_video", json={"data": payload_data})
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        vid_url = ""
        with c.stream("GET", f"{base_url}/gradio_api/call/generate_video/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        vid_url = _extract_gradio_media_url(base_url, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    return None
        if vid_url:
            vr = c.get(vid_url)
            if vr.status_code == 200 and len(vr.content) > 15000:
                return vr.content
    return None


def _try_wan21_fast_space(
    image_path: Path,
    prompt: str,
    duration_sec: float,
    seed: int,
    headers: dict[str, str],
) -> Optional[bytes]:
    base = "https://multimodalart-wan2-1-fast.hf.space"
    neg_en = (
        "overexposed, static, blurred details, subtitles, watermark, text, worst quality, low quality, "
        "extra fingers, deformed hands, distorted face, misshapen limbs, camera shake, messy background"
    )
    safe_dur = max(2.0, min(4.0, round(float(duration_sec), 1)))
    with httpx.Client(timeout=150.0, follow_redirects=True, headers=headers) as c:
        with image_path.open("rb") as f:
            up = c.post(f"{base}/gradio_api/upload", files={"files": ("model.jpg", f, "image/jpeg")})
        if up.status_code != 200:
            return None
        u_path = up.json()[0]
        fd = {"path": u_path, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        cr = c.post(
            f"{base}/gradio_api/call/generate_video",
            json={"data": [fd, prompt, 832, 480, neg_en, safe_dur, 1.0, 4, int(seed) % 2147483647, False]},
        )
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        vid_url = ""
        with c.stream("GET", f"{base}/gradio_api/call/generate_video/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        vid_url = _extract_gradio_media_url(base, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    return None
        if vid_url:
            vr = c.get(vid_url)
            if vr.status_code == 200 and len(vr.content) > 15000:
                return vr.content
    return None


def _try_ltx_distilled_space(
    image_path: Path,
    prompt: str,
    duration_sec: float,
    seed: int,
    headers: dict[str, str],
) -> Optional[bytes]:
    base = "https://lightricks-ltx-video-distilled.hf.space"
    with httpx.Client(timeout=140.0, follow_redirects=True, headers=headers) as c:
        with image_path.open("rb") as f:
            up = c.post(f"{base}/gradio_api/upload", files={"files": ("model.jpg", f, "image/jpeg")})
        if up.status_code != 200:
            return None
        u_path = up.json()[0]
        fd = {"path": u_path, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        cr = c.post(
            f"{base}/gradio_api/call/image_to_video",
            json={
                "data": [
                    prompt,
                    "worst quality, inconsistent motion, blurry, jittery, distorted hands, camera pan",
                    fd,
                    None,
                    704,
                    416,
                    "image-to-video",
                    max(2.0, min(4.5, round(float(duration_sec), 1))),
                    9,
                    int(seed) % 2147483647,
                    False,
                    1.0,
                    True,
                ]
            },
        )
        if cr.status_code != 200:
            return None
        ev_id = cr.json().get("event_id")
        if not ev_id:
            return None
        vid_url = ""
        with c.stream("GET", f"{base}/gradio_api/call/image_to_video/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        vid_url = _extract_gradio_media_url(base, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    return None
        if vid_url:
            vr = c.get(vid_url)
            if vr.status_code == 200 and len(vr.content) > 15000:
                return vr.content
    return None


def generate_wan_realistic_dance_clip(
    init_image_path: Path,
    prompt: str,
    out_mp4: Path,
    duration_sec: float = 4.0,
    seed: int = 2026,
    hf_token: Optional[str] = None,
) -> tuple[Path, str]:
    """
    Generates a REAL photorealistic 3D-consistent human dance video clip (moving arms, hands, hips,
    hair, smile, and clothing fabric folds on a 100% locked static camera) via free ZeroGPU Wan 2.2 / Wan 2.1 / LTX-Video!
    """
    headers = _gradio_headers(hf_token)
    providers = [
        ("Wan 2.2 14B AOTI Faster", lambda: _try_wan22_faster_space("https://zerogpu-aoti-wan2-2-fp8da-aoti-faster.hf.space", init_image_path, prompt, duration_sec, seed, headers, False)),
        ("Wan 2.2 14B Preview", lambda: _try_wan22_faster_space("https://r3gm-wan2-2-fp8da-aoti-preview.hf.space", init_image_path, prompt, duration_sec, seed, headers, True)),
        ("Wan 2.2 14B Preview-2", lambda: _try_wan22_faster_space("https://r3gm-wan2-2-fp8da-aoti-preview2.hf.space", init_image_path, prompt, duration_sec, seed, headers, True)),
        ("Wan 2.1 Fast I2V", lambda: _try_wan21_fast_space(init_image_path, prompt, duration_sec, seed, headers)),
        ("LTX-Video Distilled I2V", lambda: _try_ltx_distilled_space(init_image_path, prompt, duration_sec, seed, headers)),
    ]
    for name, fn in providers:
        try:
            vbytes = fn()
            if vbytes:
                out_mp4.write_bytes(vbytes)
                return out_mp4, name
        except Exception:
            continue
    raise RuntimeError("ZeroGPU_Dance_Quota_Reached")


def generate_viggle_remake_dance_clip(
    driving_video_path: Path,
    model_image_path: Path,
    prompt: str,
    out_mp4: Path,
    seed: int = 2026,
    hf_token: Optional[str] = None,
) -> tuple[Path, str]:
    """
    Clones 1:1 exact human dance choreography from a reference TikTok dance video onto the dressed
    fashion model via Viggle Remake ZeroGPU (`Viggle/viggle-remake`).
    """
    base = "https://viggle-viggle-remake.hf.space"
    headers = _gradio_headers(hf_token)
    with httpx.Client(timeout=180.0, follow_redirects=True, headers=headers) as c:
        with driving_video_path.open("rb") as fv, model_image_path.open("rb") as fi:
            rv = c.post(f"{base}/gradio_api/upload", files={"files": ("dance_ref.mp4", fv, "video/mp4")})
            ri = c.post(f"{base}/gradio_api/upload", files={"files": ("model.jpg", fi, "image/jpeg")})
        if rv.status_code != 200 or ri.status_code != 200:
            raise RuntimeError("Viggle_Upload_Failed")
        uv, ui = rv.json()[0], ri.json()[0]
        vid_fd = {
            "video": {"path": uv, "orig_name": "dance_ref.mp4", "mime_type": "video/mp4", "meta": {"_type": "gradio.FileData"}},
            "subtitles": None,
        }
        img_fd = {"path": ui, "orig_name": "model.jpg", "mime_type": "image/jpeg", "meta": {"_type": "gradio.FileData"}}
        refs = [{"image": img_fd, "caption": "the fashion model"}]
        cr = c.post(
            f"{base}/gradio_api/call/remake",
            json={"data": ["swap", vid_fd, prompt or "Swap the dancer with @1 keeping exact dance motion and outfit.", refs, "", int(seed) % 2147483647]},
        )
        if cr.status_code != 200:
            raise RuntimeError("Viggle_Call_Failed")
        ev_id = cr.json().get("event_id")
        if not ev_id:
            raise RuntimeError("Viggle_No_Event")
        vid_url = ""
        with c.stream("GET", f"{base}/gradio_api/call/remake/{ev_id}") as s:
            last_ev = ""
            for line in s.iter_lines():
                if line.startswith("event:"):
                    last_ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and last_ev == "complete":
                    arr = json.loads(line[5:].strip())
                    if arr:
                        vid_url = _extract_gradio_media_url(base, "/gradio_api", arr[0])
                    break
                elif last_ev == "error":
                    raise RuntimeError("Viggle_Quota_Or_Error")
        if vid_url:
            vr = c.get(vid_url)
            if vr.status_code == 200 and len(vr.content) > 15000:
                out_mp4.write_bytes(vr.content)
                return out_mp4, "Viggle Motion-Clone 1:1"
    raise RuntimeError("Viggle_Empty_Output")
