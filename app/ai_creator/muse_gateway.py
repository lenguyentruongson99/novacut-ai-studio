"""Async client for lynbyte/muse-gateway. Account selection stays in the gateway."""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import re
import tempfile
import time
from contextlib import asynccontextmanager
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

MAX_VIDEO_BYTES = 512 * 1024 * 1024
_MAX_JSON_BYTES = 2 * 1024 * 1024
_TASK_ID = re.compile(r"[A-Za-z0-9_-]{1,200}")


class MuseError(Exception):
    """Safe to show in NovaCut. Never include upstream bodies, URLs or headers."""

    def __init__(
        self, message: str, *, retryable: bool = False, status: int | None = None,
        retry_after: float = 0,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after


def _parse_url(value: str) -> httpx.URL:
    try:
        if "\\" in value or "#" in value:
            raise ValueError
        url = httpx.URL(value)
        if not url.host or "%" in url.host or url.userinfo:
            raise ValueError
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError
    except (httpx.InvalidURL, ValueError, TypeError):
        raise MuseError("Địa chỉ Muse Gateway không hợp lệ.") from None
    return url


def normalize_base_url(value: str) -> str:
    # Reject credentials and query/fragment delimiters before any URL normalization.
    value = value.strip() if isinstance(value, str) else ""
    if not re.fullmatch(r"https?://[^/?#@\s]+(?:/v1)?/?", value, flags=re.IGNORECASE):
        raise MuseError("Nhập URL gốc của Muse Gateway hoặc URL kết thúc bằng /v1.")
    url = _parse_url(value)
    try:
        local = ipaddress.ip_address(url.host).is_loopback
    except ValueError:
        local = url.host == "localhost"
    if url.scheme != "https" and not (url.scheme == "http" and local):
        raise MuseError("Dùng HTTPS cho Muse Gateway từ xa. HTTP chỉ dùng được trên máy này.")
    if url.path.rstrip("/") not in ("", "/v1"):
        raise MuseError("Nhập URL gốc của Muse Gateway hoặc URL kết thúc bằng /v1.")
    return str(url.copy_with(path="/v1"))


def _retry_after(value: str) -> float:
    try:
        if value.isdecimal():
            return float(int(value))
        return max(0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if status in (200, 201, 202):
        return
    message = {
        400: "Muse Gateway từ chối dữ liệu gửi lên.",
        401: "Thiếu hoặc sai khóa API Muse Gateway.",
        403: "Khóa API không có quyền truy cập mô hình hoặc tài nguyên này.",
        404: "Không tìm thấy tác vụ hoặc tài nguyên. Hãy kiểm tra URL và khóa API.",
        429: "Muse Gateway đang giới hạn số yêu cầu.",
    }.get(status, f"Muse Gateway trả về HTTP {status}.")
    raise MuseError(
        message, status=status, retryable=status in (408, 429) or status >= 500,
        retry_after=_retry_after(response.headers.get("Retry-After", "")),
    )


def _validate_mp4(path: Path, size: int) -> None:
    """Check top-level ISO BMFF box boundaries without reading video data into RAM."""
    found = set()
    with path.open("rb") as video:
        offset = 0
        while offset + 8 <= size:
            video.seek(offset)
            length = int.from_bytes(video.read(4), "big")
            kind = video.read(4)
            header = 8
            if length == 1:
                length = int.from_bytes(video.read(8), "big")
                header = 16
            elif length == 0:
                length = size - offset
            if length < header or offset + length > size:
                break
            if length > header and kind in (b"ftyp", b"moov", b"mdat"):
                found.add(kind)
            offset += length
    if offset != size or len(found) != 3:
        raise MuseError("Video Muse tải về bị thiếu dữ liệu hoặc sai định dạng MP4.")


class MuseGateway:
    def __init__(self, base_url: str, api_key: str = "", *, transport=None):
        self.base_url = normalize_base_url(base_url)
        key = api_key.strip()
        if key and not re.fullmatch(r"[!-~]+", key):
            raise MuseError("Khóa API Muse Gateway không hợp lệ.")
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {key}"} if key else {},
            transport=transport, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(60, connect=10),
        )

    async def __aenter__(self):
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self._client.__aexit__(*args)

    @asynccontextmanager
    async def _request(self, method: str, url: str, **kwargs):
        try:
            async with self._client.stream(method, url, **kwargs) as response:
                _check_status(response)
                yield response
        except httpx.InvalidURL:
            raise MuseError("Địa chỉ Muse Gateway không hợp lệ.") from None
        except httpx.HTTPError:
            raise MuseError("Kết nối đến Muse Gateway bị gián đoạn.", retryable=True) from None

    async def _json(self, method: str, path: str, **kwargs) -> dict:
        async with self._request(method, self.base_url + path, **kwargs) as response:
            body = bytearray()
            async for chunk in response.aiter_bytes(64 * 1024):
                if len(body) + len(chunk) > _MAX_JSON_BYTES:
                    raise MuseError("Phản hồi JSON từ Muse Gateway vượt quá 2 MiB.")
                body.extend(chunk)
            try:
                payload = json.loads(body)
            except (ValueError, RecursionError):
                raise MuseError("Muse Gateway không trả về JSON hợp lệ.") from None
            if not isinstance(payload, dict):
                raise MuseError("Phản hồi Muse Gateway không hợp lệ.")
            return payload

    async def check(self) -> list[str]:
        data = (await self._json("GET", "/models")).get("data")
        if not isinstance(data, list):
            raise MuseError("Không đọc được danh sách mô hình Muse Gateway.")
        return [
            model["id"] for model in data
            if isinstance(model, dict) and isinstance(model.get("id"), str)
            and model["id"] and (model.get("kind") == "video" or model["id"] == "muse-video")
        ]

    @staticmethod
    def _task(data: dict) -> dict:
        task_id = data.get("id")
        if not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id):
            raise MuseError("Muse Gateway không trả về mã tác vụ hợp lệ.")
        if data.get("status") not in ("running", "succeeded", "failed", "cancelled"):
            raise MuseError("Trạng thái tác vụ Muse không hợp lệ.")
        return data

    async def submit(
        self, *, prompt: str, model: str, duration: int, ratio: str, idempotency_key: str,
        init_image_path: Path | None = None,
    ) -> dict:
        payload = {
            "model": model, "prompt": prompt, "duration": duration, "ratio": ratio,
            "idempotency_key": idempotency_key,
        }
        if init_image_path is not None:
            data = await asyncio.to_thread(init_image_path.read_bytes)
            payload["images"] = ["data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")]
        return self._task(await self._json("POST", "/tasks", json=payload))

    async def poll(self, task_id: str) -> dict:
        if not _TASK_ID.fullmatch(task_id):
            raise MuseError("Mã tác vụ Muse không hợp lệ.")
        task = self._task(await self._json("GET", f"/tasks/{task_id}"))
        if task["id"] != task_id:
            raise MuseError("Muse Gateway trả về sai mã tác vụ.")
        return task

    def _media_url(self, task: dict) -> str:
        value = task.get("url")
        if not value and isinstance(task.get("media"), list):
            value = next((
                m.get("url") for m in task["media"]
                if isinstance(m, dict) and m.get("kind") == "video" and m.get("url")
            ), None)
        if not isinstance(value, str):
            raise MuseError("Tác vụ Muse thiếu đường dẫn video.")
        base = httpx.URL(self.base_url)
        if value.startswith("/api/media/"):
            value = self.base_url.removesuffix("/v1") + value
        url = _parse_url(value)
        # The client carries a bearer token. Never follow a task to another origin or API.
        if (url.scheme, url.netloc) != (base.scheme, base.netloc) or not re.fullmatch(
            r"/api/media/[A-Za-z0-9_-][A-Za-z0-9_.-]*", url.path
        ):
            raise MuseError("Video phải nằm trong /api/media/ của Muse Gateway đã kết nối.")
        return str(url)

    def media_path(self, task: dict) -> str | None:
        """Return a safe checkpoint for a completed task. Never persist signed queries."""
        url = self._media_url(task)
        return None if "?" in url else httpx.URL(url).path

    async def download(self, task: dict, target: Path) -> None:
        url = self._media_url(task)
        try:
            async with self._request("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                length = response.headers.get("Content-Length")
                if length and (not length.isdecimal() or len(length) > 12 or int(length) > MAX_VIDEO_BYTES):
                    raise MuseError("Kích thước video không hợp lệ hoặc vượt quá 512 MiB.")
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False)
                path = Path(temp.name)
                try:
                    with temp:
                        size = 0
                        async for chunk in response.aiter_bytes(256 * 1024):
                            size += len(chunk)
                            if size > MAX_VIDEO_BYTES:
                                raise MuseError("Video Muse vượt quá 512 MiB.")
                            await asyncio.to_thread(temp.write, chunk)
                    if length and size != int(length):
                        raise MuseError("Video Muse tải chưa đủ dữ liệu.", retryable=True)
                    await asyncio.to_thread(_validate_mp4, path, size)
                    path.replace(target)
                finally:
                    path.unlink(missing_ok=True)
        except OSError:
            raise MuseError(
                "Không lưu được video Muse. Kiểm tra bộ nhớ trống và quyền ghi.", status=507,
            ) from None
