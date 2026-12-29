"""Local image tools. Requests can select a checked model, never a URL or command."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from dotenv import dotenv_values
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image, ImageOps

from ..config import BASE_DIR
from ..storage_manager import SUBFOLDER_MAP, save_to_output_folder

router = APIRouter(prefix="/api/creator/github", tags=["Công cụ ảnh trên máy"])
COMFY = "http://127.0.0.1:8188"
IOPAINT = "http://127.0.0.1:8089"
INPUT_BYTES = 20 * 1024**2
INPUT_PIXELS = 16_000_000
OUTPUT_PIXELS = 40_000_000
SIZES = {"9:16": (432, 768), "16:9": (768, 432), "1:1": (512, 512)}
LABELS = {"comfyui": "ComfyUI", "iopaint": "IOPaint", "upscayl": "Upscayl"}
_UPSCAYL_HELP = "Cài Upscayl kèm mô hình upscayl-standard-4x hoặc kiểm tra đường dẫn trong .env."
_rendering = asyncio.Lock()


def _upscayl_paths() -> tuple[Path, Path, str] | None:
    # A stale app path or a malformed user setting should not hide unrelated tools.
    try:
        return _find_upscayl()
    except (OSError, RuntimeError, ValueError):
        return None


def _find_upscayl() -> tuple[Path, Path, str] | None:
    cfg = dotenv_values(BASE_DIR / ".env", interpolate=False)
    binary = os.getenv("NOVACUT_UPSCAYL_BIN") or cfg.get("NOVACUT_UPSCAYL_BIN")
    models = os.getenv("NOVACUT_UPSCAYL_MODELS") or cfg.get("NOVACUT_UPSCAYL_MODELS")
    if binary:
        candidates = [Path(binary).expanduser()]
    else:
        candidates = [
            base / "Upscayl.app/Contents/Resources/bin/upscayl-bin"
            for base in (Path("/Applications"), Path.home() / "Applications")
        ]
        if executable := shutil.which("upscayl-bin"):
            candidates.append(Path(executable))
    for exe in candidates:
        if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
            continue
        directory = Path(models).expanduser() if models else exe.parent.parent / "models"
        for name in ("upscayl-standard-4x", "realesrgan-x4plus"):
            if directory.is_absolute() and all((directory / (name + ext)).is_file() for ext in (".param", ".bin")):
                return exe, directory, name
    if not binary and not models:
        from .upscayl_install import verified_paths
        return verified_paths(BASE_DIR)
    return None


def _client(url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=url, trust_env=False, follow_redirects=False, timeout=httpx.Timeout(10, connect=2))


async def _request(client, path, *, payload=None, params=None, image=False, timeout=10):
    """Bound local replies too. Never echo service tracebacks, prompts, or image data."""
    budget = 80 * 1024**2 if image else 4 * 1024**2
    async with client.stream("POST" if payload is not None else "GET", path, json=payload, params=params,
                             timeout=timeout, headers={"Accept-Encoding": "identity"}) as res:
        res.raise_for_status()
        data = bytearray()
        async for block in res.aiter_bytes(65536):
            if len(data) + len(block) > budget:
                raise HTTPException(502, "Kết quả từ công cụ ảnh vượt quá kích thước hỗ trợ.")
            data.extend(block)
    if image:
        return bytes(data)
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError("Invalid local API response")
    return result


async def _models(client) -> list[str]:
    info = await _request(client, "/object_info/CheckpointLoaderSimple", timeout=3)
    entry = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"]
    # The classic combo widget embeds its choices in element 0. Newer
    # versions can expose them via ["COMBO", {"options": [...]}].
    choices = entry[1]["options"] if entry[0] == "COMBO" else entry[0]
    if not isinstance(choices, list):
        raise TypeError("Invalid ComfyUI models")
    return sorted(model for model in choices if isinstance(model, str) and len(model) <= 512
                  and model.lower().endswith(".safetensors") and not re.search(r"[:\x00-\x1f]", model)
                  and not {"", ".", ".."}.intersection(re.split(r"[/\\]", model)))


async def _check_iopaint(client):
    config = await _request(client, "/api/v1/server-config", timeout=3)
    if not isinstance(config.get("modelInfos"), list):
        raise TypeError("Not an IOPaint server")


def _metal_available() -> bool:
    if sys.platform != "darwin":
        return True  # Vulkan is not backed by Metal on other systems.
    import ctypes
    try:
        metal = ctypes.CDLL("/System/Library/Frameworks/Metal.framework/Metal")
        metal.MTLCreateSystemDefaultDevice.restype = ctypes.c_void_p
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        release = objc.objc_release
        release.argtypes = [ctypes.c_void_p]
        release.restype = None
        device = metal.MTLCreateSystemDefaultDevice()
        if device:
            release(device)
        return bool(device)
    except (OSError, AttributeError):
        return False


async def _detect(tool: str) -> dict:
    if tool == "upscayl":
        paths = await asyncio.to_thread(_upscayl_paths)
        if paths and not await asyncio.to_thread(_metal_available):
            return {"ready": False, "installed": True,
                    "message": "Đã cài Upscayl. Phiên này chưa truy cập được GPU Metal. Mở NovaCut trực tiếp trên Mac rồi kiểm tra lại."}
        return {"ready": bool(paths), "message": paths[2] if paths else _UPSCAYL_HELP}
    server = COMFY if tool == "comfyui" else IOPAINT
    extra = {"checkpoints": []} if tool == "comfyui" else {}
    try:
        async with _client(server) as client:
            if tool == "iopaint":
                await _check_iopaint(client)
                return {"ready": True, "message": "Đã kết nối IOPaint."}
            models = await _models(client)
            return {"ready": bool(models), "online": True, "checkpoints": models, "message": (
                "Chọn checkpoint SD 1.5 hoặc SDXL." if models else "Thêm tệp .safetensors vào models/checkpoints của ComfyUI."
            )}
    except (httpx.HTTPError, HTTPException, ValueError, IndexError, KeyError, TypeError):
        return {"ready": False, **extra, "message": f"Chưa kết nối được {LABELS[tool]} tại {server}."}


@router.get("/images/options")
async def image_options() -> dict:
    return dict(zip(LABELS, await asyncio.gather(*(_detect(name) for name in LABELS)), strict=True))


def _workflow(prompt: str, model: str, size: tuple[int, int]) -> dict:
    """A fixed, single-image graph using only the built-in ComfyUI nodes."""
    return {
        "3": {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0],
            "seed": secrets.randbits(48), "steps": 20, "cfg": 7, "sampler_name": "euler",
            "scheduler": "normal", "denoise": 1,
        }},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": model}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": size[0], "height": size[1], "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 1], "text": prompt}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 1], "text": "blurry, low quality"}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "NovaCut", "images": ["8", 0]}},
    }


async def _generate(prompt: str, checkpoint: str, size: tuple[int, int]) -> bytes:
    if not prompt.strip() or not checkpoint:
        raise HTTPException(422, "Nhập mô tả ảnh và chọn checkpoint của ComfyUI.")
    async with _client(COMFY) as client:
        if checkpoint not in await _models(client):
            raise HTTPException(422, "Không tìm thấy checkpoint. Hãy cập nhật danh sách mô hình.")
        reply = await _request(client, "/prompt", payload={"prompt": _workflow(prompt.strip(), checkpoint, size)})
        pid = reply["prompt_id"]
        if not isinstance(pid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", pid):
            raise ValueError("Invalid prompt id")
        async with asyncio.timeout(600):
            while True:
                history = await _request(client, f"/history/{pid}")
                if pid in history:
                    item = history[pid]
                    if item.get("status", {}).get("status_str") == "error":
                        raise HTTPException(502, "ComfyUI gặp lỗi. Kiểm tra mô hình và bộ nhớ trên máy.")
                    result = item["outputs"]["9"]["images"][0]
                    filename = result["filename"]
                    if (result["type"] != "output" or result.get("subfolder") or not isinstance(filename, str)
                            or not re.fullmatch(r"NovaCut[\w-]*\.png", filename)):
                        raise ValueError("Invalid output filename")
                    return await _request(client, "/view", params={"filename": filename, "type": "output"}, image=True)
                await asyncio.sleep(1)


def _decode(data: bytes, *, output=False) -> Image.Image:
    code = 502 if output else 422
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as im:
            if im.width * im.height > (OUTPUT_PIXELS if output else INPUT_PIXELS) or getattr(im, "is_animated", False):
                raise HTTPException(code, "Chỉ hỗ trợ ảnh tĩnh, đầu vào tối đa 16 MP và đầu ra tối đa 40 MP.")
            clean = ImageOps.exif_transpose(im).convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
            clean.info.clear()
            return clean
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError) as exc:
        raise HTTPException(code, "Không đọc được ảnh. Hãy dùng PNG, JPEG hoặc WebP.") from exc


async def _upload(upload: UploadFile | None) -> Image.Image:
    if not upload:
        raise HTTPException(422, "Hãy chọn đủ tệp ảnh cần xử lý.")
    raw = await upload.read(INPUT_BYTES + 1)
    if len(raw) > INPUT_BYTES:
        raise HTTPException(413, "Mỗi ảnh chỉ được tối đa 20 MiB.")
    return await asyncio.to_thread(_decode, raw)


def _inpaint_body(image: Image.Image, mask: Image.Image) -> dict[str, str]:
    if mask.size != image.size:
        raise HTTPException(422, "Kích thước mặt nạ phải khớp với ảnh gốc.")
    if mask.mode == "RGBA":
        black = Image.new("RGB", image.size)
        black.paste(mask, mask=mask.getchannel("A"))
        mask = black
    binary = mask.convert("L").point(lambda p: 255 if p > 127 else 0)
    if binary.getextrema() != (0, 255):
        raise HTTPException(422, "Tô trắng phần muốn xóa và giữ nền đen cho phần còn lại.")

    def encoded(im):
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    return {"image": encoded(image), "mask": encoded(binary)}


async def _upscale(image: Image.Image, scale: int) -> bytes:
    paths = await asyncio.to_thread(_upscayl_paths)
    if not paths:
        raise HTTPException(503, _UPSCAYL_HELP)
    exe, models, name = paths
    with tempfile.TemporaryDirectory(prefix="novacut-upscayl-") as work:
        source, output = Path(work) / "input.png", Path(work) / "output.png"
        await asyncio.to_thread(image.save, source)
        proc = await asyncio.create_subprocess_exec(
            str(exe), "-i", str(source), "-o", str(output), "-s", str(scale), "-m", str(models), "-n", name,
            "-f", "png", cwd=work, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), timeout=300)
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        if (proc.returncode or output.is_symlink() or not output.is_file()
                or output.stat().st_size > 160 * 1024**2):
            raise HTTPException(502, "Upscayl không xuất được ảnh. Kiểm tra mô hình và GPU Vulkan.")
        return await asyncio.to_thread(output.read_bytes)


def _publish(tool: str, data: bytes, size: tuple[int, int]) -> dict:
    image = _decode(data, output=True)
    if image.size != size:
        raise HTTPException(502, "Kích thước ảnh trả về không khớp yêu cầu.")
    with tempfile.TemporaryDirectory(prefix="novacut-image-") as work:
        output = Path(work) / "image.png"
        image.save(output)
        saved = save_to_output_folder(output, "ai_created", f"{LABELS[tool]}_{secrets.token_hex(6)}")
    rel = quote(f"{SUBFOLDER_MAP['ai_created']}/{saved.name}")
    url = f"/api/storage/stream?rel={rel}"
    return {"url": url, "download_url": url + "&download=true", "saved_path": str(saved),
            "width": image.width, "height": image.height}


@router.post("/images/{tool}")
async def process_image(
    tool: Literal["comfyui", "iopaint", "upscayl"],
    image: Annotated[UploadFile | None, File()] = None,
    mask: Annotated[UploadFile | None, File()] = None,
    prompt: Annotated[str, Form(max_length=4000)] = "",
    checkpoint: Annotated[str, Form(max_length=512)] = "",
    ratio: Annotated[str, Form()] = "9:16",
    scale: Annotated[int, Form()] = 2,
):
    if _rendering.locked():
        raise HTTPException(409, "Đang xử lý một ảnh khác. Hãy chờ hoàn tất.")
    async with _rendering:
        try:
            if tool == "comfyui":
                if ratio not in SIZES:
                    raise HTTPException(422, "Chọn tỉ lệ 9:16, 16:9 hoặc 1:1.")
                size = SIZES[ratio]
                data = await _generate(prompt, checkpoint, size)
            elif tool == "iopaint":
                source, brush = await _upload(image), await _upload(mask)
                size = source.size
                payload = await asyncio.to_thread(_inpaint_body, source, brush)
                async with _client(IOPAINT) as client:
                    await _check_iopaint(client)
                    data = await _request(client, "/api/v1/inpaint", payload=payload, image=True, timeout=300)
            else:
                source = await _upload(image)
                if scale not in (2, 4):
                    raise HTTPException(422, "Chọn phóng to 2 hoặc 4 lần.")
                size = source.width * scale, source.height * scale
                if size[0] * size[1] > OUTPUT_PIXELS:
                    raise HTTPException(422, "Ảnh sau phóng to vượt 40 MP. Giảm tỉ lệ hoặc chọn ảnh nhỏ hơn.")
                data = await _upscale(source, scale)
            return await asyncio.to_thread(_publish, tool, data, size)
        except (httpx.TimeoutException, TimeoutError):
            raise HTTPException(504, f"{LABELS[tool]} hết thời gian chờ. Kiểm tra tiến độ trên máy.") from None
        except httpx.ConnectError:
            raise HTTPException(503, f"Chưa kết nối được {LABELS[tool]}. Hãy khởi động công cụ và thử lại.") from None
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError, AttributeError):
            raise HTTPException(502, f"{LABELS[tool]} chưa trả về ảnh hợp lệ. Kiểm tra phiên bản và mô hình.") from None
        except OSError:
            raise HTTPException(507, "Không xử lý được tệp ảnh. Kiểm tra quyền truy cập và dung lượng ổ đĩa.") from None
