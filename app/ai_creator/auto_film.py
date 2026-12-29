"""A resumable idea → storyboard → Muse batch → local MP4 workflow."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from pathlib import Path

from fastapi import HTTPException

from ..config import ensure_ffmpeg
from . import film_api
from .local_voice import available_voices, prepare_piper, prepare_vieneu
from .muse_assembly import MuseAssembly
from .muse_gateway import MuseError
from .muse_pool import LOCAL_SOURCE, BatchOptions, MuseQueue, QueueError, renderer_for

log = logging.getLogger(__name__)
ACTIVE = {"checking", "planning", "rendering", "pausing", "assembling"}
INTERRUPTED = "NovaCut đã dừng. Bấm Tiếp tục để hoàn tất các bước còn lại."


class AutoFilm:
    """Only the active task holds a gateway factory (and hence the user's key)."""

    def __init__(self, queue: MuseQueue, assembly: MuseAssembly):
        self.queue = queue
        self.assembly = assembly
        self.db = queue.db
        self.task: asyncio.Task | None = None
        self.active_id = ""
        self.stopping = False
        with self.db:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS auto_films (
                    id TEXT PRIMARY KEY, updated REAL, status TEXT, message TEXT,
                    title TEXT, total INTEGER, planned INTEGER DEFAULT 0,
                    base_url TEXT, model TEXT, concurrency INTEGER,
                    plan_id TEXT UNIQUE, plan_data TEXT, batch_id TEXT UNIQUE,
                    duration INTEGER, ratio TEXT, target_seconds INTEGER
                )
            """)
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(auto_films)")}
            if "duration" not in columns:
                self.db.execute("ALTER TABLE auto_films ADD COLUMN duration INTEGER")
            if "ratio" not in columns:
                self.db.execute("ALTER TABLE auto_films ADD COLUMN ratio TEXT")
            if "target_seconds" not in columns:
                self.db.execute("ALTER TABLE auto_films ADD COLUMN target_seconds INTEGER")
            # A reboot never starts a paid request. Reconcile clips from the queue on resume.
            self.db.executemany("UPDATE auto_films SET status='paused', message=? WHERE status=?",
                                [(INTERRUPTED, state) for state in ACTIVE])

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    async def close(self):
        if self.running:
            self.stopping = True
            # An in-progress AI portion runs in a thread. Let it save its checkpoint
            # before releasing the reservation. Queue/assembly have their own shutdown.
            if self.queue.busy or self._row(self.active_id)["status"] not in ("planning", "pausing"):
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def _row(self, run_id):
        row = self.db.execute("SELECT * FROM auto_films WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise QueueError("Không tìm thấy phim tự động.", 404)
        return row

    def _save(self, run_id, **fields):
        fields["updated"] = time.time()
        setters = ", ".join(f"{key}=?" for key in fields)
        with self.db:
            self.db.execute(f"UPDATE auto_films SET {setters} WHERE id=?", (*fields.values(), run_id))

    def status(self, run_id: str | None = None) -> dict:
        recent = [dict(row) for row in self.db.execute("""
            SELECT id,title,status FROM auto_films
            WHERE status <> 'completed' OR id IN (SELECT id FROM auto_films ORDER BY updated DESC LIMIT 50)
            ORDER BY updated DESC
        """)]
        if not recent:
            if run_id is not None:
                raise QueueError("Không tìm thấy phim tự động.", 404)
            return {"status": "idle", "local_voices": available_voices()}
        row = self._row(run_id if run_id is not None else recent[0]["id"])
        result = {k: row[k] for k in ("id", "title", "total", "planned", "base_url", "batch_id", "status", "message")}
        result.update(renderer=renderer_for(row["base_url"]), model=row["model"],
                      duration=row["duration"], ratio=row["ratio"], target_seconds=row["target_seconds"])
        result.update(recent=recent, succeeded=0, failed=0, assembly=None,
                      plan_id=row["plan_id"] if row["planned"] else None)
        track = self.db.execute(
            "SELECT voice, subtitles, overview, narrations IS NOT NULL AS ready FROM film_tracks WHERE run_id=?",
            (row["id"],)
        ).fetchone()
        result.update(voice=track["voice"] if track else "none", subtitles=bool(track and track["subtitles"]),
                      audience="", purpose="", hook="", captions=[], local_voices=available_voices(),
                      can_change_tracks=bool(track and track["ready"] and track["voice"] != "de-dialogue"))
        if track and track["overview"]:
            result.update(json.loads(track["overview"]))
        retry = False
        if bid := row["batch_id"]:
            batch = self.queue.summaries(bid)[0]
            export = self.assembly.status(bid)
            errors = batch["failed"] + batch["partial"]
            result.update(succeeded=batch["succeeded"], failed=errors, assembly=export)
            retry = errors > 0 and batch["status"] == "completed"
            # An export can also have been completed or moved from the Muse tab.
            if export["status"] in ("completed", "running"):
                state = "completed" if export["status"] == "completed" else "assembling"
                result.update(status=state, message=export["message"])
            elif result["status"] == "completed":
                result.update(status="failed", message=export["message"])
        state = result["status"]
        stopped = state in ("paused", "failed")
        result.update(can_pause=state in ("checking", "planning", "rendering"),
                      can_resume=stopped and not retry, can_retry=stopped and retry)
        return result

    def require_idle(self):
        if self.running:
            raise QueueError("Đang tạo phim tự động. Hãy chờ hoặc tạm dừng trước khi chạy lô khác.")
        if self.queue.busy or self.assembly.running:
            raise QueueError("Muse Pool đang bận. Hãy chờ lô hoặc phim đang xử lý hoàn tất.")

    def start(self, req, base_url: str, factory, folder: Path) -> dict:
        run_id = req.request_id
        if self.db.execute("SELECT 1 FROM auto_films WHERE id=?", (run_id,)).fetchone():
            return self.status(run_id)
        self.require_idle()
        brief = req.plan.brief
        plan_id = uuid.uuid4().hex
        if req.plan_id:
            # Snapshot the saved revision before any asynchronous work. Later edits
            # and deletions of the source must never change a paid render.
            with film_api.reserve_plan(req.plan_id):
                draft = film_api.get_plan(req.plan_id)
                if (draft.revision != req.revision or len(draft.shots) != draft.brief.count
                        or draft.brief.german_level != brief.german_level
                        or draft.brief.target_seconds != brief.target_seconds
                        or draft.brief.count != brief.count or draft.brief.ratio != brief.ratio
                        or draft.brief.duration != brief.duration):
                    raise QueueError("Kịch bản đã thay đổi hoặc chưa viết xong. Hãy mở lại bản đã lưu.")
                brief = draft.brief
                film_api._save(draft.model_copy(update={"id": plan_id, "revision": 1}))
        local = base_url == LOCAL_SOURCE
        duration = 6 if brief.target_seconds and renderer_for(base_url) == "veo3" else brief.duration
        # Store only the validated plan, never the whole HTTP request with its keys.
        with self.db:
            self.db.execute("""
                INSERT INTO auto_films (id,updated,title,total,base_url,model,concurrency,plan_id,plan_data,duration,ratio,target_seconds,status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'checking')
            """, (run_id, time.time(), " ".join(brief.idea.split())[:80], brief.count, base_url,
                  "novacut-2d" if local else req.model, 1 if local or brief.target_seconds else req.concurrency,
                  plan_id, None if req.plan_id else req.plan.model_dump_json(), duration, brief.ratio, brief.target_seconds))
            self.db.execute("INSERT INTO film_tracks(run_id,voice,subtitles) VALUES (?,?,?)",
                            (run_id, req.voice, req.subtitles))
        return self._launch(run_id, factory, folder)

    def resume(self, run_id, factory, folder: Path, retry: bool, *, voice=None, subtitles=None) -> dict:
        self.require_idle()
        state = self.status(run_id)
        if not state["can_retry" if retry else "can_resume"]:
            raise QueueError("Trạng thái phim đã thay đổi. Hãy kiểm tra tiến độ trước khi tiếp tục.")
        if voice is not None or subtitles is not None:
            if state["voice"] == "de-dialogue":
                if voice not in (None, "de-dialogue") or subtitles is False:
                    raise QueueError("Phim tiếng Đức cần giữ hai giọng và phụ đề Đức – Việt.")
            elif voice == "de-dialogue":
                raise QueueError("Kịch bản này chưa có hội thoại song ngữ.")
            if state["succeeded"] != state["total"]:
                raise QueueError("Chỉ đổi cách lồng tiếng khi đã tải đủ cảnh.")
            with self.db:
                change = self.db.execute("""
                    UPDATE film_tracks SET voice=COALESCE(?,voice), subtitles=COALESCE(?,subtitles)
                    WHERE run_id=? AND narrations IS NOT NULL
                """, (voice, subtitles, run_id))
                if not change.rowcount and (voice not in (None, "none") or subtitles):
                    raise QueueError("Phim cũ chưa có lời dẫn đã lưu. Hãy giữ âm thanh gốc.")
        return self._launch(run_id, factory, folder, retry=retry)

    def follow_batch(self, bid: str):
        """A user may also resume an automatic film from the Muse Pool screen."""
        record = self.db.execute("SELECT id FROM auto_films WHERE batch_id=?", (bid,)).fetchone()
        if record:
            self._launch(record["id"], None, None, follow=True)

    def _launch(self, run_id, factory, folder, *, retry=False, follow=False):
        self.active_id = run_id
        self.stopping = False
        self._save(run_id, status="checking", message="Đang kiểm tra tiến độ và công cụ ghép phim…")
        self.task = asyncio.create_task(self._run(run_id, factory, folder, retry, follow))
        return self.status(run_id)

    def pause(self, run_id):
        if not self.running or self.active_id != run_id or not self.status(run_id)["can_pause"]:
            raise QueueError("Phim này hiện không thể tạm dừng.")
        self.stopping = True
        self._save(run_id, status="pausing", message="Đang chờ phần đã gửi hoàn tất…")
        bid = self._row(run_id)["batch_id"]
        if bid and self.queue.summaries(bid)[0]["status"] == "running":
            self.queue.pause(bid)
        return self.status(run_id)

    def _paused(self, run_id):
        if self.stopping:
            self._save(run_id, status="paused", message="Đã tạm dừng. Bấm Tiếp tục khi sẵn sàng.")
        return self.stopping

    @staticmethod
    def _load_plan(row):
        # The ID was reserved before the first AI call. Even a crash immediately
        # after the storyboard commit can recover it without repeating that call.
        try:
            return film_api.get_plan(row["plan_id"])
        except HTTPException as exc:
            if exc.status_code != 404 or not row["plan_data"]:
                raise
        return film_api.begin_plan(film_api.CreatePlan.model_validate_json(row["plan_data"]), row["plan_id"])

    async def _prepare(self, row, factory, folder):
        rid = row["id"]
        await self.queue.preflight(factory, row["model"], folder, row["base_url"])
        if self.stopping:
            return
        self._save(rid, status="planning", message="Đang viết các cảnh nối tiếp nhau…")
        with film_api.reserve_plan(row["plan_id"]):
            draft = await asyncio.to_thread(self._load_plan, row)
            while True:
                with self.db:
                    self.db.execute("UPDATE film_tracks SET overview=? WHERE run_id=?", (
                        draft.model_dump_json(include={"audience", "purpose", "hook", "captions"}), rid
                    ))
                self._save(rid, planned=len(draft.shots), title=draft.title, plan_data=None)
                if self.stopping:
                    return
                if len(draft.shots) == row["total"]:
                    break
                await asyncio.to_thread(film_api.advance_plan, draft)
            lines = [s.narration for s in draft.shots]
            prompts = [s.prompt for s in draft.shots]
            if draft.brief.german_level:
                from .german_local import topic_for
                try:
                    for shot in draft.shots:
                        film_api.validate_german_shot(draft.brief, shot)
                except ValueError:
                    raise QueueError("Kiểm tra lời thoại và phụ đề Đức – Việt trước khi dựng phim.") from None
                lines = [s.model_dump(include={"speaker", "narration", "translation"}) for s in draft.shots]
                if row["base_url"] == LOCAL_SOURCE:
                    topic = topic_for(draft.brief.idea) or topic_for(draft.brief.setting) or "meet"
                    prompts = [json.dumps(dict(line, topic=topic, index=i, level=draft.brief.german_level,
                                               target_seconds=draft.brief.target_seconds),
                                          ensure_ascii=False) for i, line in enumerate(lines, 1)]
            if draft.brief.target_seconds and renderer_for(row["base_url"]) == "veo3":
                prompts = [p.replace("Một cú máy liên tục 5 giây", "Một cú máy liên tục 6 giây", 1)
                           for p in prompts]
            options = BatchOptions(prompts=prompts, model=row["model"],
                                   duration=row["duration"] or draft.brief.duration, ratio=draft.brief.ratio,
                                   target_seconds=draft.brief.target_seconds,
                                   concurrency=row["concurrency"])

            def link(bid):
                # The queue creates all items, the link and export metadata atomically.
                self.db.execute("UPDATE auto_films SET batch_id=? WHERE id=?", (bid, rid))
                # Freeze the exact narration matching the paid shots. Later edits to
                # the storyboard must not change a delayed export or a resumed film.
                self.db.execute("UPDATE film_tracks SET batch_id=?, narrations=? WHERE run_id=?", (
                    bid, json.dumps(lines, ensure_ascii=False), rid
                ))
                self.assembly.register({"id": bid, "total": row["total"]}, 1)

            await self.queue.start(factory, options=options, folder=folder, on_create=link)

    async def _run(self, rid, factory, folder, retry, follow):
        try:
            if self._paused(rid):
                return
            row = self._row(rid)
            bid = row["batch_id"]
            if not follow:
                try:
                    await asyncio.to_thread(ensure_ffmpeg)
                except (OSError, RuntimeError):
                    raise QueueError("Chưa tìm thấy FFmpeg hoặc FFprobe. Hãy kiểm tra cài đặt rồi tiếp tục.") from None
                voice = self.status(rid)["voice"]
                if voice == "system":
                    from .film_dub import check_system_voice
                    await check_system_voice()
                elif voice == "vieneu":
                    self._save(rid, message="Đang chuẩn bị giọng VieNeu trên máy…")
                    await prepare_vieneu()
                elif voice == "piper":
                    self._save(rid, message="Đang kiểm tra giọng Piper trên máy…")
                    await prepare_piper()
                if self._paused(rid):
                    return
            if not bid:
                await self._prepare(row, factory, folder)
                bid = self._row(rid)["batch_id"]
                if not bid:
                    self._paused(rid)
                    return
            elif not follow:
                batch = self.queue.summaries(bid)[0]
                if batch["succeeded"] != batch["total"]:
                    await self.queue.start(factory, batch_id=bid, retry=retry, include_partial=retry)
            if self.queue.busy:
                if self.stopping:
                    if self.queue.summaries(bid)[0]["status"] == "running":
                        self.queue.pause(bid)
                else:
                    self._save(rid, status="rendering", message=(
                        "Đang tạo giọng Đức và dựng hoạt hình 2D trên máy…" if row["base_url"] == LOCAL_SOURCE
                        else "Veo 3.1 đang tạo và tải từng cảnh…" if renderer_for(row["base_url"]) == "veo3"
                        else "Muse đang tạo và tải từng cảnh…"))
                await asyncio.shield(self.queue.runner)
            if self._paused(rid):
                return
            batch = self.queue.summaries(bid)[0]
            if batch["status"] == "paused":
                self._save(rid, status="paused", message=batch["message"] or "Đã tạm dừng Muse.")
                return
            missing = row["total"] - batch["succeeded"]
            if missing:
                if batch["renderer"] == "veo3" and self.db.execute("""
                    SELECT 1 FROM items WHERE batch_id=? AND status='failed'
                    AND rerender=1 AND task_id IS NULL LIMIT 1
                """, (bid,)).fetchone():
                    raise QueueError("Google Cloud có thể đã nhận cảnh nhưng chưa trả mã tác vụ. "
                                     "Kiểm tra dự án trước khi thử lại để tránh tính phí hai lần.")
                raise QueueError(f"Còn {missing} cảnh lỗi hoặc chưa đủ. Hãy thử lại các cảnh này để ghép phim.")
            self._save(rid, status="assembling", message="Đang ghép phim theo thứ tự cảnh…")
            if self.assembly.start(bid)["status"] == "running":
                await asyncio.shield(self.assembly.task)
            export = self.assembly.status(bid)
            self._save(rid, status=export["status"], message=export["message"])
        except asyncio.CancelledError:
            self._save(rid, status="paused", message=INTERRUPTED)
            raise
        except (MuseError, QueueError, HTTPException) as exc:
            message = exc.detail if isinstance(exc, HTTPException) else str(exc)
            self._save(rid, status="failed", message=message)
        except Exception as exc:  # noqa: BLE001 - background tasks must end in a safe, resumable status
            log.error("Auto film %s: %s", rid, type(exc).__name__)
            self._save(rid, status="failed", message="Chưa hoàn tất phim. Kiểm tra ổ đĩa và thử tiếp tục.")
