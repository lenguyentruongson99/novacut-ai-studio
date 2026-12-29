"""Explicit video exports using a local MoneyPrinterTurbo server or Remotion CLI."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

import aiofiles
import httpx
import tomllib
from dotenv import dotenv_values
from fastapi import HTTPException

from ..config import BASE_DIR, ensure_ffmpeg
from ..storage_manager import save_to_output_folder
from . import film_api, github_setup
from .muse_assembly import _probe
from .muse_gateway import MAX_VIDEO_BYTES
from .muse_pool import MIN_FREE_BYTES, QueueError

Progress = Callable[[int, str], None]
MPT = "http://127.0.0.1:8080"
VIDEOS = "/api/v1/videos"
TASKS = "/api/v1/tasks/{task_id}"
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960),
         "4:3": (960, 720), "3:4": (720, 960)}
ENTRY = Path(__file__).with_name("remotion") / "index.js"


async def _save_video(path: Path, name: str, ratio: str, progress: Progress, *, seconds: int | None = None) -> Path:
    progress(97, "Đang kiểm tra MP4…")
    if path.is_symlink() or not path.is_file():
        raise QueueError("Không tìm thấy tệp MP4 vừa xuất.")
    try:
        _, probe = ensure_ffmpeg()
        width, height, duration, _ = await _probe(probe, path)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, TimeoutError):
        raise QueueError("Không kiểm tra được video. Hãy kiểm tra FFprobe và tệp MP4 đầu ra.") from None
    w, h = SIZES[ratio]
    if not math.isfinite(duration) or duration <= 0 or width * h != height * w:
        raise QueueError("Video trả về sai tỉ lệ hoặc thời lượng không hợp lệ.")
    if seconds is not None and ((width, height) != (w, h) or abs(duration - seconds) > 0.1):
        raise QueueError("Video Remotion chưa đủ cảnh hoặc sai kích thước.")
    progress(99, "Đang lưu vào kho video đã chỉnh sửa…")
    return await asyncio.to_thread(save_to_output_folder, path, "edited", name, mirror_to_finished=False)


def check_moneyprinter_config(directory: Path) -> None:
    """MPT's global auto-upload setting cannot be overridden in POST /videos."""
    try:
        settings = tomllib.loads((directory / "config.toml").read_text(encoding="utf-8-sig"))
        if not isinstance(settings.get("app"), dict):
            raise TypeError
    except (OSError, ValueError, TypeError):
        raise QueueError("Hãy kiểm tra mục [app] trong config.toml của MoneyPrinterTurbo.") from None
    if settings["app"].get("upload_post_auto_upload", False) is not False:
        raise QueueError("Đặt upload_post_auto_upload = false trong config.toml rồi khởi động lại MoneyPrinterTurbo.")


def _moneyprinter_key() -> str:
    directory = github_setup.source_dir("moneyprinter")
    if not directory:
        raise QueueError("Đặt NOVACUT_MPT_DIR trong .env để kiểm tra tùy chọn tự đăng trước khi tạo video.")
    check_moneyprinter_config(directory)
    cfg = dotenv_values(BASE_DIR / ".env", interpolate=False)
    key = (os.getenv("NOVACUT_MONEYPRINTER_KEY") or cfg.get("NOVACUT_MONEYPRINTER_KEY") or "").strip()
    if key and not re.fullmatch(r"[!-~]{1,1024}", key):
        raise QueueError("Kiểm tra định dạng NOVACUT_MONEYPRINTER_KEY trong .env.")
    return key


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=MPT, trust_env=False, follow_redirects=False,
                             headers={"Accept-Encoding": "identity"}, timeout=httpx.Timeout(30, connect=2))


async def _json(client: httpx.AsyncClient, path: str, *, body: dict | None = None) -> dict:
    async with client.stream("GET" if body is None else "POST", path, json=body) as response:
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes(65536):
            if len(data) + len(chunk) > 4 * 1024**2:
                raise ValueError
            data.extend(chunk)
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError
    return result


async def _identify(client: httpx.AsyncClient) -> bool:
    # Check the service before providing either credentials or the user's idea.
    async with asyncio.timeout(3):
        schema = await _json(client, "/openapi.json")
    paths = schema["paths"]
    return (isinstance(paths, dict) and "post" in paths[VIDEOS] and "get" in paths[TASKS]
            and (schema["info"]["title"] == "MoneyPrinterTurbo" or "/api/v1/scripts" in paths))


async def moneyprinter_ready() -> bool:
    try:
        async with _client() as client:
            return await _identify(client)
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, RecursionError):
        return False


async def _task(client: httpx.AsyncClient, path: str, *, body: dict | None = None) -> dict:
    reply = await _json(client, path, body=body)
    data = reply.get("data")
    if reply.get("status") != 200 or not isinstance(data, dict):
        raise QueueError("MoneyPrinterTurbo từ chối yêu cầu. Hãy kiểm tra cấu hình dịch vụ.", 502)
    return data


async def _download(client: httpx.AsyncClient, task_id: str, videos: list, output: Path):
    # Never fetch a URL returned by a service. Only the requested task's final MP4 is eligible.
    path = f"/tasks/{task_id}/final-1.mp4"
    if not isinstance(videos, list) or not videos or videos[0] not in (path, MPT + path, "http://localhost:8080" + path):
        raise QueueError("MoneyPrinterTurbo trả về đường dẫn ngoài tác vụ. Kiểm tra endpoint trong config.toml.", 502)
    async with client.stream("GET", path) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise QueueError("MoneyPrinterTurbo chưa trả đủ video.", 502)
        size = 0
        async with aiofiles.open(output, "xb") as handle:
            async for chunk in response.aiter_bytes(256 * 1024):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise QueueError("Video MoneyPrinterTurbo vượt quá 512 MiB.", 413)
                await handle.write(chunk)


async def render_moneyprinter(idea: str, ratio: str, progress: Progress) -> Path:
    if not idea.strip() or ratio not in ("9:16", "16:9", "1:1"):
        raise QueueError("Hãy nhập ý tưởng và chọn tỉ lệ 9:16, 16:9 hoặc 1:1.", 422)
    try:
        progress(2, "Đang kiểm tra MoneyPrinterTurbo…")
        key = await asyncio.to_thread(_moneyprinter_key)
        async with _client() as client, asyncio.timeout(1800):
            if not await _identify(client):
                raise QueueError("Chưa nhận diện được MoneyPrinterTurbo ở cổng 8080.")
            if key:
                client.headers["x-api-key"] = key
            task = await _task(client, VIDEOS, body={
                "video_subject": idea.strip(), "video_count": 1, "video_aspect": ratio, "video_source": "pexels",
                "video_language": "vi-VN", "voice_name": "vi-VN-HoaiMyNeural-Female",
                "subtitle_enabled": True, "font_name": "BeVietnamPro-Bold.ttf",
                "bgm_type": "", "bgm_file": "", "bgm_volume": 0,
            })
            task_id = task["task_id"]
            if not isinstance(task_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", task_id):
                raise ValueError
            while True:
                task = await _task(client, TASKS.format(task_id=task_id))
                if task["task_id"] != task_id:
                    raise ValueError
                if task["state"] == 1:
                    break
                if task["state"] == -1:
                    raise QueueError("MoneyPrinterTurbo không tạo được video. Kiểm tra AI, Pexels và giọng đọc.")
                if task["state"] != 4:
                    raise ValueError
                progress(max(5, min(93, int(task.get("progress", 0)))), "MoneyPrinterTurbo đang dựng phim…")
                await asyncio.sleep(2)
            progress(95, "Đang nhận video từ MoneyPrinterTurbo…")
            with tempfile.TemporaryDirectory(prefix="novacut-mpt-") as work:
                output = Path(work) / "video.mp4"
                await _download(client, task_id, task["videos"], output)
                return await _save_video(output, f"MoneyPrinterTurbo_{task_id}", ratio, progress)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise QueueError("Kiểm tra NOVACUT_MONEYPRINTER_KEY trong .env rồi thử lại.") from None
        raise QueueError("MoneyPrinterTurbo từ chối yêu cầu. Hãy kiểm tra dịch vụ ở cổng 8080.", 502) from None
    except (TimeoutError, httpx.TimeoutException):
        raise QueueError("Hết thời gian chờ. Kiểm tra tác vụ trong MoneyPrinterTurbo trước khi thử lại.", 504) from None
    except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise QueueError("Không đọc được phản hồi từ MoneyPrinterTurbo ở cổng 8080.", 502) from None
    except (OSError, RuntimeError):
        raise QueueError("Kiểm tra thư mục MoneyPrinterTurbo và dung lượng ổ đĩa.") from None


def _runtime() -> Path:
    return BASE_DIR / ".runtime" / "github" / "remotion"


def remotion_ready() -> bool:
    modules = _runtime() / "node_modules"
    command = github_setup._remotion_command(_runtime())
    return bool(command and github_setup._tool("node") and ENTRY.is_file()
                and not any(path.is_symlink() for path in (modules, _runtime(), _runtime().parent))
                and Path(command[-1]).resolve().is_relative_to(modules.resolve())
                and all((modules / pkg / "package.json").is_file() for pkg in ("remotion", "react", "react-dom")))


async def _execute_remotion(work: Path, output: Path, seconds: int, progress: Progress):
    root = _runtime()
    command = github_setup._remotion_command(root)
    # Keep the entry below the isolated runtime so module resolution uses its own node_modules.
    entry = work / "index.js"
    shutil.copyfile(ENTRY, entry)
    node = github_setup._tool("node")
    if not node or not command:
        raise QueueError("Cần Node.js và Remotion để xuất phim.")
    env = github_setup._child_env()
    env["PATH"] = os.pathsep.join([str(Path(node).parent), github_setup._path()])
    proc = await asyncio.create_subprocess_exec(
        *command, "render", str(entry), "NovaCut", str(output), f"--props={work / 'props.json'}",
        "--codec=h264", "--concurrency=2", cwd=root, env=env, start_new_session=os.name == "posix",
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(max(300, seconds * 20)):
            last = 10
            while chunk := await proc.stdout.read(8192):
                for done, total in re.findall(rb"Rendered\s+(\d+)\s*/\s*(\d+)", chunk):
                    percent = min(95, 10 + 85 * int(done) // max(1, int(total)))
                    if percent > last:
                        progress(percent, "Remotion đang dựng chuyển động chữ…")
                        last = percent
                        if shutil.disk_usage(work).free < MIN_FREE_BYTES:
                            raise QueueError("Ổ đĩa sắp hết chỗ. Hãy dọn thêm dung lượng.", 507)
            if await proc.wait():
                raise QueueError("Remotion không xuất được phim. Kiểm tra Node.js và trình duyệt của Remotion.")
    finally:
        await github_setup._stop(proc)


async def render_remotion(plan_id: str, progress: Progress) -> Path:
    try:
        draft = await asyncio.to_thread(film_api.get_plan, plan_id)
        brief = draft.brief
        if len(draft.shots) != brief.count or any(shot.index != i for i, shot in enumerate(draft.shots, 1)):
            raise QueueError("Hoàn tất các cảnh trong kịch bản trước khi dựng bằng Remotion.")
        if not remotion_ready():
            raise QueueError("Hãy cài Remotion và Node.js trước khi dựng phim.")
        width, height = SIZES[brief.ratio]
        seconds = brief.count * brief.duration
        props = {
            "width": width, "height": height, "secondsPerShot": brief.duration,
            "title": draft.title, "shots": [
                {"title": shot.title, "text": shot.narration or shot.action} for shot in draft.shots
            ],
        }
        progress(5, f"Đang chuẩn bị {brief.count} cảnh chữ…")
        with tempfile.TemporaryDirectory(prefix="render-", dir=_runtime()) as scratch:
            work = Path(scratch)
            if shutil.disk_usage(work).free < MIN_FREE_BYTES:
                raise QueueError("Cần ít nhất 1 GiB trống để dựng phim.", 507)
            # Pass text as JSON props only, never as code, paths, CLI arguments or HTML.
            (work / "props.json").write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
            output = work / "video.mp4"
            progress(10, "Remotion đang dựng chuyển động chữ…")
            await _execute_remotion(work, output, seconds, progress)
            return await _save_video(output, f"Remotion_{draft.title[:48]}", brief.ratio, progress, seconds=seconds)
    except HTTPException as exc:
        raise QueueError("Không đọc được kịch bản đã lưu.", exc.status_code) from None
    except TimeoutError:
        raise QueueError("Remotion dựng quá lâu. Hãy thử lại với một kịch bản ngắn hơn.", 504) from None
    except (OSError, RuntimeError, ValueError):
        raise QueueError("Kiểm tra cài đặt Remotion và dung lượng ổ đĩa.") from None
