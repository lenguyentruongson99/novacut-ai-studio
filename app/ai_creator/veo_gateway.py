"""Google Cloud Veo 3.1 via a fixed, regional REST endpoint and inline MP4 output."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import httpx
from PIL import Image

from .muse_gateway import MuseError, _retry_after, _validate_mp4

VEO_MODELS = ("veo-3.1-fast-generate-001", "veo-3.1-generate-001")
_ENDPOINT = "https://us-central1-aiplatform.googleapis.com/v1/"
_MAX_IMAGE_BYTES = 20 * 1024 * 1024
# Inline JSON also holds the base64 representation. Bound memory per 720p clip.
MAX_VIDEO_BYTES = 64 * 1024 * 1024
_JSON_OVERHEAD = 64 * 1024


class AmbiguousSubmission(MuseError):
    """A billable request may have been accepted. Do not automatically resubmit."""

    def __init__(self):
        super().__init__("Chưa xác định được Google Cloud đã nhận cảnh hay chưa. "
                         "Kiểm tra dự án trước khi gửi lại để tránh tính phí hai lần.")


def normalize_project(project: str) -> str:
    value = project.strip() if isinstance(project, str) else ""
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", value):
        raise MuseError("Nhập ID dự án Google Cloud dài 6–30 ký tự, gồm chữ thường, số và dấu gạch ngang.",
                        status=400)
    return value


def is_veo(base: str) -> bool:
    return isinstance(base, str) and base.startswith("veo:")


def _validate_token(token: str) -> str:
    token = token.strip() if isinstance(token, str) else ""
    if (token.startswith("AIza")
            or not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,8192}={0,2}", token)):
        raise MuseError("Veo cần mã truy cập OAuth 2.0 của Google Cloud. Không dùng khóa Gemini API.", status=401)
    return token


def _gcloud_token() -> str:
    # Skip relative PATH entries, including cmd.exe's implicit current directory.
    windows = sys.platform == "win32"
    names = ("gcloud.cmd", "gcloud.exe") if windows else ("gcloud",)
    roots = [Path(p) for p in os.get_exec_path() if p and Path(p).is_absolute()]
    if windows:
        roots += [Path(os.environ[key]) / "Google/Cloud SDK/google-cloud-sdk/bin"
                  for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)") if os.environ.get(key)]
    else:
        roots += [Path.home() / "google-cloud-sdk/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    for root in roots:
        if not root.is_absolute() or root.resolve() == Path.cwd().resolve():
            continue
        for name in names:
            command = root / name
            if not command.is_file() or not os.access(command, os.X_OK):
                continue
            # Only fixed arguments are passed, even for the Windows .cmd shim.
            if windows and re.search(r'[%!&|^<>"]', str(command)):
                continue
            try:
                result = subprocess.run(
                    [str(command), "auth", "print-access-token", "--quiet"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    cwd=root, timeout=30, check=True, shell=False,
                )
                return _validate_token(result.stdout.decode("ascii").strip())
            except (OSError, UnicodeError, subprocess.SubprocessError):
                raise MuseError("Không lấy được mã Google Cloud. Đăng nhập lại bằng gcloud auth login.",
                                status=401) from None
    raise MuseError("Chưa tìm thấy Google Cloud CLI. Cài gcloud và đăng nhập hoặc nhập mã OAuth 2.0.",
                    status=401)


def _image(path: Path) -> dict:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_IMAGE_BYTES:
            raise ValueError
        with path.open("rb") as file:
            data = file.read(_MAX_IMAGE_BYTES + 1)
        if len(data) > _MAX_IMAGE_BYTES:
            raise ValueError
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as im:
                mime = Image.MIME[im.format]
                im.verify()
            # JPEG verify() alone does not decode a truncated entropy stream.
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as im:
                im.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise MuseError("Ảnh đầu cảnh Veo phải là JPEG hoặc PNG hợp lệ, tối đa 20 MB.", status=400) from None
    return {"bytesBase64Encoded": base64.b64encode(data).decode("ascii"), "mimeType": mime}


def _check_status(response: httpx.Response, submit: bool) -> None:
    status = response.status_code
    if status in (200, 201, 202):
        return
    if submit and (not 400 <= status < 500 or status in (408, 499)):
        raise AmbiguousSubmission()
    message = {
        400: "Veo từ chối dữ liệu. Kiểm tra mô tả, ảnh đầu cảnh, thời lượng và tỷ lệ.",
        401: "Mã Google Cloud đã hết hạn hoặc không hợp lệ. Hãy đăng nhập lại.",
        403: "Kiểm tra quyền truy cập Veo, thanh toán và API aiplatform của dự án Google Cloud.",
        404: "Không tìm thấy mô hình hoặc tác vụ Veo ở dự án này.",
        429: "Dự án Google Cloud đã đạt giới hạn yêu cầu Veo. Hãy chờ rồi thử lại.",
    }.get(status, f"Google Cloud trả về HTTP {status}.")
    raise MuseError(message, status=status, retryable=not submit and (status in (408, 429) or status >= 500),
                    retry_after=_retry_after(response.headers.get("Retry-After", "")))


async def _read_json(response: httpx.Response, limit: int) -> dict:
    length = response.headers.get("Content-Length")
    if length and (len(length) > 12 or not length.isdecimal() or int(length) > limit):
        raise ValueError
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError
    data = bytearray()
    async for chunk in response.aiter_bytes(64 * 1024):
        if len(data) + len(chunk) > limit:
            raise ValueError
        data.extend(chunk)
    if length and int(length) != len(data):
        raise ValueError
    result = await asyncio.to_thread(json.loads, data)
    if not isinstance(result, dict):
        raise ValueError
    return result


class VeoGateway:
    def __init__(self, project: str, token: str = "", *, transport=None):
        self.project = normalize_project(project)
        self.base_url = "veo:" + self.project
        self._prefix = f"projects/{self.project}/locations/us-central1/publishers/google/models/"
        self._token = _validate_token(token) if token != "" else ""
        self._cli = not self._token
        self._renew_at = 0.
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(
            headers={"Accept-Encoding": "identity"}, transport=transport, follow_redirects=False,
            trust_env=False, timeout=httpx.Timeout(120, connect=15),
        )

    async def __aenter__(self):
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self._client.__aexit__(*args)

    async def _credential(self) -> str:
        async with self._lock:
            if self._cli and time.monotonic() >= self._renew_at:
                self._token = await asyncio.to_thread(_gcloud_token)
                self._renew_at = time.monotonic() + 45 * 60
            return self._token

    async def check(self) -> list[str]:
        """Check local config only. No generation, quota probe or permission guarantee."""
        await self._credential()
        return list(VEO_MODELS)

    async def _post(self, model: str, body: dict, *, submit: bool) -> dict:
        method = "predictLongRunning" if submit else "fetchPredictOperation"
        url = f"{_ENDPOINT}{self._prefix}{model}:{method}"
        limit = _JSON_OVERHEAD if submit else _JSON_OVERHEAD + ((MAX_VIDEO_BYTES + 2) // 3) * 4
        for attempt in range(2):
            token = await self._credential()
            try:
                async with self._client.stream("POST", url, json=body,
                                               headers={"Authorization": f"Bearer {token}"}) as response:
                    # An explicit 401 rejected this request before it was billed.
                    if self._cli and response.status_code == 401 and attempt == 0:
                        if token == self._token:
                            self._renew_at = 0.
                        continue
                    _check_status(response, submit)
                    return await _read_json(response, limit)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                raise MuseError("Không kết nối được tới Google Cloud.", retryable=not submit) from None
            except (httpx.HTTPError, OSError, ValueError, RecursionError):
                if submit:
                    raise AmbiguousSubmission() from None
                raise MuseError("Không đọc được trạng thái Veo. Hãy kiểm tra lại tác vụ.",
                                retryable=True) from None

    def _operation_model(self, name: str) -> str | None:
        if not isinstance(name, str) or not name.startswith(self._prefix):
            return None
        model, separator, operation = name[len(self._prefix):].partition("/operations/")
        if separator and model in VEO_MODELS and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", operation):
            return model
        return None

    async def submit(self, *, prompt: str, model: str, duration: int, ratio: str,
                     idempotency_key: str, init_image_path: Path | None = None) -> dict:
        # Google does not document a Veo idempotency key. The queue checkpoints
        # uncertain submissions and never treats a retry as free.
        if model not in VEO_MODELS or not isinstance(prompt, str) or not prompt.strip():
            raise MuseError("Chọn mô hình Veo 3.1 và nhập mô tả cảnh.", status=400)
        if type(duration) is not int or duration not in (4, 6, 8) or ratio not in ("9:16", "16:9"):
            raise MuseError("Mỗi cảnh Veo cần 4, 6 hoặc 8 giây, tỷ lệ 9:16 hoặc 16:9.", status=400)
        instance = {"prompt": prompt}
        if init_image_path is not None:
            instance["image"] = await asyncio.to_thread(_image, Path(init_image_path))
        result = await self._post(model, {
            "instances": [instance],
            "parameters": {"durationSeconds": duration, "aspectRatio": ratio,
                           "generateAudio": False, "resolution": "720p", "sampleCount": 1},
        }, submit=True)
        name = result.get("name")
        if self._operation_model(name) != model:
            raise AmbiguousSubmission()
        return {"id": name, "status": "running"}

    async def poll(self, task_id: str) -> dict:
        model = self._operation_model(task_id)
        if not model:
            raise MuseError("Mã tác vụ không thuộc dự án Veo đã chọn.")
        result = await self._post(model, {"operationName": task_id}, submit=False)
        if result.get("name") != task_id or not isinstance(result.get("done", False), bool):
            raise MuseError("Google Cloud trả về sai mã hoặc trạng thái tác vụ.")
        if "error" in result:
            return {"id": task_id, "status": "failed", "error": "Google Cloud không hoàn tất cảnh Veo."}
        if not result.get("done"):
            return {"id": task_id, "status": "running"}
        response = result.get("response")
        if not isinstance(response, dict):
            raise MuseError("Không đọc được kết quả Veo.")
        if response.get("raiMediaFilteredCount"):
            return {"id": task_id, "status": "failed", "error": "Google Cloud đã lọc cảnh theo chính sách nội dung."}
        videos = response.get("videos")
        if not isinstance(videos, list) or len(videos) != 1 or not isinstance(videos[0], dict):
            raise MuseError("Kết quả Veo không chứa video.")
        return {"id": task_id, "status": "succeeded", "mimeType": videos[0].get("mimeType"),
                "bytesBase64Encoded": videos[0].get("bytesBase64Encoded")}

    @staticmethod
    def media_path(task: dict) -> None:
        return None  # Keep only the operation name, never persist video bytes in SQLite.

    async def download(self, task: dict, target: Path) -> None:
        # No storageUri was sent. Refuse URLs, including Google Cloud Storage paths.
        data = task.get("bytesBase64Encoded")
        if (task.get("mimeType") != "video/mp4" or not isinstance(data, str) or not data
                or len(data) > ((MAX_VIDEO_BYTES + 2) // 3) * 4):
            raise MuseError("Veo không trả về video MP4 hợp lệ hoặc tệp quá lớn.")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False)
            path = Path(temp.name)
            try:
                with temp:
                    size = 0
                    step = 256 * 1024
                    for offset in range(0, len(data), step):
                        block = data[offset:offset + step]
                        if offset + step < len(data) and "=" in block:
                            raise ValueError
                        raw = base64.b64decode(block, validate=True)
                        size += len(raw)
                        if size > MAX_VIDEO_BYTES:
                            raise ValueError
                        temp.write(raw)
                        await asyncio.sleep(0)
                await asyncio.to_thread(_validate_mp4, path, size)
                path.replace(target)
            finally:
                path.unlink(missing_ok=True)
        except (MuseError, ValueError):
            raise MuseError("Dữ liệu MP4 từ Veo không hợp lệ hoặc bị thiếu.") from None
        except OSError:
            raise MuseError("Không thể lưu video Veo. Kiểm tra ổ đĩa và quyền ghi.", status=507) from None
