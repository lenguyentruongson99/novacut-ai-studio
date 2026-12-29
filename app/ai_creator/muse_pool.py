"""Durable local queue shared by Muse, Google Cloud Veo and local animation."""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
import hashlib
import json
import logging
import shutil
import sqlite3
import time
import tempfile
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .film_continuity import last_frame
from .muse_gateway import MAX_VIDEO_BYTES, MuseError, MuseGateway, normalize_base_url
from .veo_config import english_prompt
from .veo_gateway import AmbiguousSubmission, VeoGateway, is_veo

logger = logging.getLogger(__name__)
API_PREFIX = "/api/creator/muse"
LOCAL_SOURCE = "local:animation"
MIN_FREE_BYTES = 1024**3
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
Gateway = MuseGateway | VeoGateway


def renderer_for(base: str) -> str:
    if base.startswith("web:"):
        return "web"
    if base == LOCAL_SOURCE:
        return "local"
    return "veo3" if is_veo(base) else "muse"


class BatchOptions(BaseModel):
    prompts: list[Prompt] = Field(min_length=1, max_length=1000)
    target_seconds: int | None = Field(default=None, strict=True)
    copies: int = Field(default=1, ge=1, le=1000, strict=True)
    model: str = Field(default="muse-video", min_length=1, max_length=256)
    duration: int = Field(default=8, ge=1, le=60, strict=True)
    ratio: Literal["9:16", "16:9", "1:1", "4:3", "3:4"] = "9:16"
    concurrency: int = Field(default=4, ge=1, le=100, strict=True)

    @model_validator(mode="after")
    def check_total(self):
        if len(self.prompts) * self.copies > 1000:
            raise ValueError("Mỗi lô chỉ được tạo tối đa 1.000 video.")
        return self


class QueueError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _target(batch: dict, index: int) -> Path:
    if batch["base_url"].startswith("web:"):
        return Path(batch["output_dir"]) / f"scene_{index:04d}.mp4"
    prefix = {"local": "Deutsch", "muse": "Muse", "veo3": "Veo"}[renderer_for(batch["base_url"])]
    return Path(batch["output_dir"]) / f"{prefix}_{batch['id']}_{index:04d}.mp4"


def _check_space(folder: Path) -> None:
    if not folder.is_dir() or shutil.disk_usage(folder).free < MIN_FREE_BYTES + MAX_VIDEO_BYTES:
        raise MuseError("Kiểm tra thư mục xuất. Cần 1 GiB dự phòng và 512 MiB để tải video tiếp theo.", status=507)


class MuseQueue:
    """One dispatcher on NovaCut's event loop. All DB mutations between awaits are atomic."""

    def __init__(self, db_path: Path, *, poll_seconds: float = 10):
        db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY, created_at REAL, base_url TEXT, model TEXT,
                duration INTEGER, ratio TEXT, concurrency INTEGER, output_dir TEXT,
                status TEXT, message TEXT DEFAULT '', retry_at REAL DEFAULT 0, target_seconds INTEGER
            );
            CREATE TABLE IF NOT EXISTS items (
                batch_id TEXT, idx INTEGER, prompt TEXT, status TEXT DEFAULT 'queued',
                task_id TEXT, account TEXT, error TEXT DEFAULT '', attempt INTEGER DEFAULT 1,
                rerender INTEGER DEFAULT 0, media_path TEXT, partial INTEGER DEFAULT 0,
                PRIMARY KEY (batch_id, idx)
            );
        """)
        with self.db:
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(batches)")}
            if "target_seconds" not in columns:
                self.db.execute("ALTER TABLE batches ADD COLUMN target_seconds INTEGER")
            # Unlike Muse, a Veo submission has no idempotency key. An interrupted
            # POST without an operation ID requires explicit retry, even on reboot.
            self.db.execute("""
                UPDATE items SET status='failed', error=?
                WHERE status IN ('running','queued') AND rerender=1 AND task_id IS NULL
                AND batch_id IN (SELECT id FROM batches WHERE base_url LIKE 'veo:%')
            """, (str(AmbiguousSubmission()),))
            self._resolve_dependencies()
            self.db.execute("UPDATE items SET status='queued' WHERE status='running'")
            self.db.execute("""
                UPDATE batches SET status='paused', message='NovaCut đã khởi động lại. Bấm Tiếp tục để kiểm tra các tác vụ cũ.'
                WHERE status='running'
            """)
            self.db.execute("""
                UPDATE batches SET status='completed', message=''
                WHERE status='paused' AND NOT EXISTS
                    (SELECT 1 FROM items WHERE batch_id=batches.id AND status='queued')
            """)
        self.poll_seconds = poll_seconds
        self.runner: asyncio.Task | None = None
        self._starting = asyncio.Lock()
        self._downloads = asyncio.Condition()
        self._downloading = 0
        self._paused = False
        self._backoff = 0.0
        self._consecutive_failures = 0

    @property
    def busy(self) -> bool:
        return self._starting.locked() or (self.runner is not None and not self.runner.done())

    async def close(self) -> None:
        if self.runner and not self.runner.done():
            self.runner.cancel()
            await asyncio.gather(self.runner, return_exceptions=True)
        self.db.close()

    def _batch(self, batch_id: str) -> dict:
        batch = self.db.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if batch is None:
            raise QueueError("Không tìm thấy lô Muse.", 404)
        return dict(batch)

    def gateway_url(self, batch_id: str) -> str:
        return self._batch(batch_id)["base_url"]

    def summaries(self, batch_id: str | None = None) -> list[dict]:
        where = "WHERE b.id=?" if batch_id is not None else ""
        rows = self.db.execute(f"""
            SELECT b.*, COUNT(*) AS total, COUNT(DISTINCT i.account) AS accounts_used,
                SUM(i.status='queued') AS queued, SUM(i.status='running') AS running,
                SUM(i.status='succeeded') AS succeeded, SUM(i.status='partial') AS partial,
                SUM(i.status='failed') AS failed
            FROM batches b JOIN items i ON b.id=i.batch_id {where}
            GROUP BY b.id ORDER BY b.created_at DESC
        """, (batch_id,) if where else ())
        return [dict(row, renderer=renderer_for(row["base_url"])) for row in rows]

    def detail(self, batch_id: str) -> dict:
        summaries = self.summaries(batch_id)
        if not summaries:
            raise QueueError("Không tìm thấy lô Muse.", 404)
        rows = self.db.execute("""
            SELECT idx AS 'index', substr(prompt, 1, 180) AS prompt, status, task_id, error
            FROM items WHERE batch_id=? ORDER BY idx
        """, (batch_id,))
        items = []
        for row in rows:
            url = None
            if row["status"] in ("succeeded", "partial"):
                url = f"{API_PREFIX}/batches/{batch_id}/media/{row['index']}"
            items.append({**row, "url": url})
        return {**summaries[0], "items": items}

    def media(self, batch_id: str, index: int) -> Path:
        path = _target(self._batch(batch_id), index)
        done = self.db.execute("""
            SELECT 1 FROM items WHERE batch_id=? AND idx=? AND status IN ('succeeded','partial')
        """, (batch_id, index)).fetchone()
        if not done or path.is_symlink() or not path.is_file():
            raise QueueError("Video chưa sẵn sàng hoặc đã được di chuyển.", 404)
        return path

    def _create(self, opts: BatchOptions, base_url: str, folder: Path,
                on_create: Callable[[str], None] | None = None) -> str:
        if opts.target_seconds is not None and (
            opts.target_seconds not in (30, 60, 120, 180) or len(opts.prompts) * 5 != opts.target_seconds
            or opts.copies != 1 or opts.concurrency != 1
        ):
            raise QueueError("Số cảnh hoặc thời lượng của phim liền mạch không phù hợp.", 400)
        request_id = getattr(opts, "request_id", None) if is_veo(base_url) else None
        batch_id = request_id or uuid.uuid4().hex[:16]
        with self.db:
            self.db.execute("""
                INSERT INTO batches (id, created_at, base_url, model, duration, ratio,
                    concurrency, output_dir, target_seconds, status) VALUES (?,?,?,?,?,?,?,?,?,'running')
            """, (batch_id, time.time(), base_url, opts.model, opts.duration, opts.ratio,
                  opts.concurrency, str(folder.resolve()), opts.target_seconds))
            self.db.executemany("INSERT INTO items (batch_id, idx, prompt) VALUES (?,?,?)", (
                (batch_id, idx, prompt) for idx, prompt in enumerate(
                    (p for p in opts.prompts for _ in range(opts.copies)), start=1
                )
            ))
            if on_create is not None:
                # Link the owning film in this transaction, before any paid request.
                on_create(batch_id)
        return batch_id

    def _restart(self, batch_id: str, retry: bool, include_partial: bool = False) -> None:
        with self.db:
            if retry:
                partials = 0
                if include_partial:
                    # Incomplete shots need a fresh render only on explicit film retry.
                    partials = self.db.execute("""
                        UPDATE items SET status='queued', error='', attempt=attempt+1, rerender=0,
                            task_id=NULL, media_path=NULL, partial=0, account=NULL
                        WHERE batch_id=? AND (status='partial' OR (status='failed' AND partial=1))
                    """, (batch_id,)).rowcount
                # Failed downloads and uncertain POSTs reuse the task ID or the
                # original idempotency key. Only terminal failures get a new key.
                updated = self.db.execute("""
                    UPDATE items SET status='queued', error='', attempt=attempt+rerender,
                        task_id=CASE WHEN rerender THEN NULL ELSE task_id END, rerender=0
                    WHERE batch_id=? AND status='failed'
                """, (batch_id,))
                if not updated.rowcount and not partials:
                    raise QueueError("Không có video lỗi để thử lại.")
            self.db.execute("UPDATE batches SET status='running', message='' WHERE id=?", (batch_id,))

    async def preflight(self, factory: Callable[[], Gateway] | None, model: str, folder: Path,
                        base_url: str | None = None) -> str:
        """Check the output folder and gateway without reserving a batch or rendering."""
        _check_space(folder)
        if factory is None:
            if model != "novacut-2d" or base_url not in (None, LOCAL_SOURCE):
                raise QueueError("Không thể đổi cách dựng của lô đang chạy.")
            return LOCAL_SOURCE
        if base_url == LOCAL_SOURCE:
            raise QueueError("Phim 2D trên máy không sử dụng Muse.")
        async with factory() as gateway:
            if base_url is not None:
                expected = base_url if is_veo(base_url) else normalize_base_url(base_url)
                if gateway.base_url != expected:
                    raise QueueError("Địa chỉ Gateway hoặc dự án đã thay đổi.")
            if self.db.execute(
                "SELECT 1 FROM batches WHERE base_url=? AND retry_at>?", (gateway.base_url, time.time())
            ).fetchone():
                raise QueueError("Gateway đang giới hạn yêu cầu. Vui lòng chờ hết thời gian tạm nghỉ.", 429)
            if model not in await gateway.check():
                raise QueueError("Gateway chưa cấp quyền dùng mô hình video này. Hãy kiểm tra lại kết nối.", 400)
            return gateway.base_url

    async def start(self, factory: Callable[[], Gateway] | None, *, options: BatchOptions | None = None,
                    folder: Path | None = None, batch_id: str | None = None, retry: bool = False,
                    include_partial: bool = False, on_create: Callable[[str], None] | None = None) -> dict:
        if self.busy:
            raise QueueError("Vẫn còn lô Muse đang xử lý. Hãy chờ các video đang chạy kết thúc.")
        async with self._starting:
            expected_url = None
            if batch_id is not None:
                batch = self._batch(batch_id)
                if batch["status"] != ("completed" if retry else "paused"):
                    raise QueueError("Trạng thái lô hoặc địa chỉ Gateway không phù hợp.")
                folder = Path(batch["output_dir"])
                model = batch["model"]
                expected_url = batch["base_url"]
            else:
                assert options is not None and folder is not None
                model = options.model
            base_url = await self.preflight(factory, model, folder, expected_url)
            if batch_id is None:
                batch_id = self._create(options, base_url, folder, on_create)
            else:
                self._restart(batch_id, retry, include_partial or bool(batch["target_seconds"]))
            self._consecutive_failures = 0
            self._paused = False
            self._backoff = 0
            self.runner = asyncio.create_task(self._run(factory, self._batch(batch_id)))
            return self.detail(batch_id)

    def pause(self, batch_id: str, message: str = "Đã ngừng gửi mới. Các video đã gửi vẫn được xử lý.") -> None:
        if self._batch(batch_id)["status"] != "running":
            raise QueueError("Lô Muse này không chạy.")
        self._paused = True
        with self.db:
            self.db.execute("UPDATE batches SET status='paused', message=? WHERE id=?", (message, batch_id))

    def _update(self, batch_id: str, idx: int, **fields) -> None:
        setters = ", ".join(f"{name}=?" for name in fields)
        with self.db:
            self.db.execute(f"UPDATE items SET {setters} WHERE batch_id=? AND idx=?",
                            (*fields.values(), batch_id, idx))

    def _resolve_dependencies(self, bid: str | None = None):
        # A power loss can occur between a terminal error and blocking its
        # dependents. Never continue past an uncertain payment or partial shot.
        self.db.execute("""
            UPDATE items AS next SET status='failed', error='Chờ cảnh trước hoàn tất trước khi nối tiếp.'
            WHERE (? IS NULL OR next.batch_id=?) AND next.status='queued' AND next.task_id IS NULL
              AND next.batch_id IN (SELECT id FROM batches WHERE target_seconds IS NOT NULL)
              AND EXISTS (SELECT 1 FROM items AS prior WHERE prior.batch_id=next.batch_id
                          AND prior.idx<next.idx AND prior.status IN ('failed','partial'))
        """, (bid, bid))

    def _block_dependents(self, bid: str, idx: int):
        # No separate paid prompts may run without the preceding frame. Explicit
        # retry requeues the failed scene and only the remaining unsent scenes.
        with self.db:
            self.db.execute("""
                UPDATE items SET status='failed', error=?
                WHERE batch_id=? AND idx>? AND status='queued' AND task_id IS NULL
            """, (f"Chờ cảnh {idx} hoàn tất trước khi nối tiếp.", bid, idx))

    async def _run(self, factory: Callable[[], Gateway] | None, batch: dict) -> None:
        bid = batch["id"]
        pending = deque(row[0] for row in self.db.execute("""
            SELECT idx FROM items WHERE batch_id=? AND status='queued' ORDER BY task_id IS NULL, idx
        """, (bid,)))

        async def worker():
            while pending and not self._paused:
                if self._backoff > time.time():
                    await asyncio.sleep(min(2, self._backoff - time.time()))
                    continue
                idx = pending.popleft()
                item = self.db.execute("SELECT * FROM items WHERE batch_id=? AND idx=?", (bid, idx)).fetchone()
                self._update(bid, idx, status="running", error="")
                try:
                    if batch["base_url"] == LOCAL_SOURCE:
                        from .german_animation import render_scene
                        target = _target(batch, idx)
                        _check_space(target.parent)
                        await render_scene(json.loads(item["prompt"]), target, batch["ratio"], batch["duration"])
                        self._update(bid, idx, status="succeeded")
                    else:
                        await self._process(gateway, batch, item)
                        if batch["target_seconds"] and self.db.execute(
                            "SELECT partial FROM items WHERE batch_id=? AND idx=?", (bid, idx)
                        ).fetchone()[0]:
                            self._block_dependents(bid, idx)
                            return
                except QueueError as exc:
                    self._update(bid, idx, status="queued", error=str(exc))
                    if not self._paused:
                        self.pause(bid, f"Cảnh {idx} · {exc}")
                    return
                except MuseError as exc:
                    if exc.retryable or exc.status in (401, 403, 507) or (is_veo(batch["base_url"]) and exc.status == 429):
                        self._update(bid, idx, status="queued", error=str(exc))
                        if not self._paused:
                            self.pause(bid, f"Tạm dừng. {exc}")
                        return
                    self._update(bid, idx, status="failed", error=str(exc))
                    if batch["target_seconds"]:
                        self._block_dependents(bid, idx)
                        return
                    self._consecutive_failures += 1
                    if self._consecutive_failures >= 5 and not self._paused:
                        self.pause(bid, "Tạm dừng sau 5 lỗi liên tiếp. Kiểm tra Gateway trước khi tiếp tục.")
                except Exception as exc:  # noqa: BLE001 - isolate worker errors without logging private payloads
                    logger.error("Muse %s/%s: %s", bid, idx, type(exc).__name__)
                    self._update(bid, idx, status="queued")
                    if not self._paused:
                        self.pause(bid, "Lỗi dựng hoạt hình 2D. Hãy kiểm tra FFmpeg và dung lượng lưu trữ."
                                   if batch["base_url"] == LOCAL_SOURCE else
                                   "Có lỗi khi xử lý lô. Kiểm tra dung lượng và kết nối Gateway.")
                    return
                else:
                    self._consecutive_failures = 0

        try:
            async with (factory() if factory else nullcontext()) as gateway:
                workers = [asyncio.create_task(worker()) for _ in range(min(len(pending), batch["concurrency"]))]
                try:
                    await asyncio.gather(*workers)
                finally:
                    for task in workers:
                        task.cancel()
                    await asyncio.gather(*workers, return_exceptions=True)
        finally:
            with self.db:
                if is_veo(batch["base_url"]):
                    self.db.execute("""
                        UPDATE items SET status='failed', error=?
                        WHERE batch_id=? AND status IN ('running','queued') AND rerender=1 AND task_id IS NULL
                    """, (str(AmbiguousSubmission()), bid))
                if batch["target_seconds"]:
                    self._resolve_dependencies(bid)
                self.db.execute("UPDATE items SET status='queued' WHERE batch_id=? AND status='running'", (bid,))
                if not self.db.execute("SELECT 1 FROM items WHERE batch_id=? AND status='queued'", (bid,)).fetchone():
                    self.db.execute("UPDATE batches SET status='completed', message='' WHERE id=?", (bid,))
                elif not self._paused:
                    self.db.execute("UPDATE batches SET status='paused', message='Đã dừng xử lý.' WHERE id=?", (bid,))

    async def _request(self, bid: str, operation, *args, submitting: bool = False, **kwargs):
        for attempt in range(4):
            while self._backoff > time.time():
                if self._paused:
                    raise MuseError("Tạm dừng trong khi chờ Gateway.", retryable=True)
                await asyncio.sleep(min(2, self._backoff - time.time()))
            if submitting and self._paused:
                raise MuseError("Đã ngừng gửi mới.", retryable=True)
            try:
                return await operation(*args, **kwargs)
            except MuseError as exc:
                if not exc.retryable:
                    raise
                wait = max(exc.retry_after, 2 ** (attempt + 1))
                if exc.status == 429 or exc.retry_after:
                    until = time.time() + wait
                    with self.db:
                        self.db.execute("UPDATE batches SET retry_at=max(retry_at, ?) WHERE id=?", (until, bid))
                    self._backoff = max(self._backoff, until)
                if attempt == 3 or wait > 120:
                    raise
                if self._backoff <= time.time():
                    await asyncio.sleep(wait)

    async def _download(self, gateway: Gateway, bid: str, result: dict, target: Path) -> None:
        # Allow at most four transfers and reserve enough space for all in-flight files.
        async with self._downloads:
            while self._downloading:
                required = MIN_FREE_BYTES + (self._downloading + 1) * MAX_VIDEO_BYTES
                if self._downloading < 4 and shutil.disk_usage(target.parent).free >= required:
                    break
                await self._downloads.wait()
            _check_space(target.parent)
            self._downloading += 1
        try:
            await self._request(bid, gateway.download, result, target)
        finally:
            async with self._downloads:
                self._downloading -= 1
                self._downloads.notify_all()

    async def _process(self, gateway: Gateway, batch: dict, item: sqlite3.Row) -> None:
        if not batch["target_seconds"] or item["idx"] == 1 or item["task_id"] or item["media_path"]:
            return await self._render(gateway, batch, item)
        with tempfile.TemporaryDirectory(prefix=".next-", dir=batch["output_dir"]) as temp:
            reference = Path(temp) / "first.jpg"
            try:
                previous = self.media(batch["id"], item["idx"] - 1)
                await last_frame(previous, reference)
            except (OSError, TimeoutError, ValueError, QueueError):
                raise QueueError(f"Chưa trích được khung cuối cảnh {item['idx'] - 1}. Kiểm tra video đã lưu.") from None
            await self._render(gateway, batch, item, init_image_path=reference)

    async def _render(self, gateway: Gateway, batch: dict, item: sqlite3.Row, **reference) -> None:
        bid, idx = batch["id"], item["idx"]
        target = _target(batch, idx)
        task_id = item["task_id"]
        if item["media_path"]:
            # The gateway only retains 500 finished task records. A saved relative media
            # path lets us retry a download even after the corresponding task has expired.
            # On a rerender the old partial may still exist until download()
            # atomically replaces it. Never trust that file as the new result.
            if item["attempt"] > 1 or not target.is_file():
                await self._download(gateway, bid, {"url": item["media_path"]}, target)
            self._update(bid, idx, status="partial" if item["partial"] else "succeeded")
            return
        if task_id:
            result = await self._request(bid, gateway.poll, task_id)
        elif is_veo(batch["base_url"]):
            _check_space(target.parent)
            prompt = await english_prompt(item["prompt"])
            if self._paused:
                raise MuseError("Đã ngừng gửi mới.", retryable=True)
            # Persist the payment boundary before submitting. Never automatically
            # repeat a POST on timeout or if the application closes mid-request.
            self._update(bid, idx, rerender=1)
            try:
                result = await gateway.submit(
                    prompt=prompt, model=batch["model"], duration=batch["duration"], ratio=batch["ratio"],
                    idempotency_key=f"novacut-{bid}-{idx}-{item['attempt']}", **reference,
                )
            except AmbiguousSubmission:
                raise
            except MuseError:
                self._update(bid, idx, rerender=0)
                raise
            task_id = result["id"]
            self._update(bid, idx, task_id=task_id, rerender=0)
        else:
            _check_space(target.parent)
            result = await self._request(
                bid, gateway.submit, submitting=True, prompt=item["prompt"], model=batch["model"],
                duration=batch["duration"], ratio=batch["ratio"],
                idempotency_key=f"novacut-{bid}-{idx}-{item['attempt']}", **reference,
            )
            task_id = result["id"]
            self._update(bid, idx, task_id=task_id)

        deadline = time.monotonic() + 3600
        while result["status"] == "running":
            if time.monotonic() >= deadline:
                raise MuseError("Tác vụ vẫn đang chạy sau một giờ. Tiếp tục để kiểm tra lại.", retryable=True)
            await asyncio.sleep(self.poll_seconds)
            result = await self._request(bid, gateway.poll, task_id)

        if result["status"] in ("failed", "cancelled"):
            self._update(bid, idx, rerender=1)
            if is_veo(batch["base_url"]):
                raise MuseError(result.get("error") or "Google Cloud không hoàn tất cảnh Veo.")
            raise MuseError("Muse đã hủy tác vụ." if result["status"] == "cancelled"
                            else "Muse báo lỗi. Xem mã tác vụ trên Gateway.")
        account = result.get("account_id")
        # Store only a batch-scoped pseudonym for the distinct-account counter.
        fingerprint = hashlib.sha256(f"{bid}:{account}".encode()).hexdigest() if account else None
        self._update(bid, idx, media_path=gateway.media_path(result),
                     partial=bool(result.get("partial")), account=fingerprint)
        await self._download(gateway, bid, result, target)
        self._update(bid, idx, status="partial" if result.get("partial") else "succeeded")
