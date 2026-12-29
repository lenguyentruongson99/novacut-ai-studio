"""Local, revisioned storyboards. Each accepted AI portion is a resumable checkpoint."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..ai_hub import resolve_active_llm_credentials
from ..config import WORKSPACE_DIR
from .film_plan import FilmBrief, FilmNotes, Shot, build_prompt, film_notes, plan_chunk, validate_german_shot
from .german_local import LocalLessonError

router = APIRouter(prefix="/api/creator/plans", tags=["Kịch bản"])
PLAN_DB = WORKSPACE_DIR / "film_plans.sqlite3"
Provider = Literal["local", "gemini", "openai", "deepseek", "groq", "ollama"]
CHUNK = 8
_writing: set[str] = set()
_lock = threading.Lock()


class CreatePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brief: FilmBrief
    provider: Provider = "local"
    continue_from: str | None = None
    source_revision: int | None = None


class Revision(BaseModel):
    revision: int = Field(ge=1)


class ChangeShot(Revision):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    index: int = Field(ge=1, le=1000)
    action: str = Field(min_length=1, max_length=500)
    end: str = Field(min_length=1, max_length=500)
    camera: str = Field(min_length=1, max_length=180)
    narration: str = Field(max_length=360)
    translation: str | None = Field(default=None, max_length=360)


class Draft(FilmNotes):
    id: str
    revision: int = 1
    title: str
    brief: FilmBrief
    provider: Provider
    shots: list[Shot]
    continue_from: str | None = None


@contextmanager
def _db():
    PLAN_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(PLAN_DB, timeout=10)
    try:
        db.row_factory = sqlite3.Row
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS plans (
                id TEXT PRIMARY KEY, revision INTEGER, title TEXT, ready INTEGER,
                count INTEGER, updated REAL, body TEXT NOT NULL)""")
            yield db
    finally:
        db.close()


@contextmanager
def reserve_plan(plan_id: str):
    with _lock:
        if plan_id in _writing:
            raise HTTPException(409, "Kịch bản đang được cập nhật. Hãy chờ một lát.")
        _writing.add(plan_id)
    try:
        yield
    finally:
        with _lock:
            _writing.discard(plan_id)


@contextmanager
def _edit(plan_id: str, revision: int):
    with reserve_plan(plan_id):
        draft = get_plan(plan_id)
        if draft.revision != revision:
            raise HTTPException(409, "Kịch bản đã thay đổi. Mở lại bản đã lưu để tiếp tục.")
        yield draft


def _save(draft: Draft):
    with _db() as db:
        db.execute(
            "INSERT OR REPLACE INTO plans VALUES (?,?,?,?,?,?,?)",
            (
                draft.id,
                draft.revision,
                draft.title,
                len(draft.shots),
                draft.brief.count,
                time.time(),
                draft.model_dump_json(),
            ),
        )


def _advance(draft: Draft, previous: Shot | None):
    if draft.brief.german_level and (draft.brief.count < 2 or draft.brief.duration < 4):
        raise HTTPException(422, "Phim hội thoại cần ít nhất 2 cảnh và 4 giây mỗi cảnh.")
    credentials = None
    if draft.provider != "local":
        credentials = resolve_active_llm_credentials(draft.provider)
        if not credentials:
            raise HTTPException(400, "Hãy kết nối AI đã chọn trong Cài đặt AI hoặc chọn Viết trên máy.")
    offset = len(draft.shots)
    n = draft.brief.count - offset
    if n <= 0:
        raise HTTPException(409, "Kịch bản đã đủ cảnh.")
    size = min(CHUNK, n) if credentials else n
    try:
        brief = draft.brief
        if offset:
            # Keep the first portion's inferences across chunks and restarts,
            # without turning them into user-entered values on a later revision.
            brief = brief.model_copy(
                update={
                    "audience": draft.audience or brief.audience,
                    "purpose": draft.purpose or brief.purpose,
                }
            )
        result = plan_chunk(
            brief,
            offset,
            size,
            previous=previous,
            creds=credentials,
            history=draft.shots,
        )
        if len(result.shots) != size:
            raise ValueError("missing shots")
        if offset == 0:
            draft.title = result.title
            draft.audience, draft.purpose = result.audience, result.purpose
            draft.hook, draft.captions = result.hook, result.captions
            draft.brief = FilmBrief.model_validate(
                {
                    **draft.brief.model_dump(),
                    "character": draft.brief.character or result.character,
                    "setting": draft.brief.setting or result.setting,
                }
            )
        for idx, shot in enumerate(result.shots, offset + 1):
            if shot.index != idx or (previous and shot.start != previous.end):
                raise ValueError("invalid shot order or continuity")
            shot.prompt = build_prompt(draft.brief, shot)
            draft.shots.append(shot)
            previous = shot
    except LocalLessonError as exc:
        raise HTTPException(422, str(exc)) from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        if not credentials:
            raise HTTPException(
                422,
                "Chưa chia được ý tưởng. Hãy tăng số cảnh hoặc viết mỗi hành động ngắn gọn trên một dòng.",
            ) from exc
        raise HTTPException(
            502,
            f"AI chưa trả đủ nội dung hợp lệ từ cảnh {offset + 1}. Kiểm tra kết nối, mô hình và hạn mức rồi thử lại.",
        ) from None
    _save(draft)


@router.get("")
def history():
    with _db() as db:
        plans = [
            dict(row)
            for row in db.execute("SELECT id, revision, title, ready, count, updated FROM plans ORDER BY updated DESC")
        ]
    # Return names only. No API keys or prompts in this overview.
    providers = [p for p in ("gemini", "openai", "deepseek", "groq", "ollama") if resolve_active_llm_credentials(p)]
    return {"plans": plans, "providers": providers, "chunk": CHUNK}


@router.get("/{plan_id}")
def get_plan(plan_id: str) -> Draft:
    with _db() as db:
        row = db.execute("SELECT body FROM plans WHERE id=?", (plan_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Không tìm thấy kịch bản đã lưu.")
    try:
        return Draft.model_validate_json(row["body"])
    except ValidationError:
        raise HTTPException(409, "Không đọc được dữ liệu của kịch bản này.") from None


@router.post("")
def create_plan(req: CreatePlan) -> Draft:
    return begin_plan(req, uuid.uuid4().hex)


def begin_plan(req: CreatePlan, plan_id: str) -> Draft:
    previous = None
    brief = req.brief
    if req.continue_from:
        src = get_plan(req.continue_from)
        if src.revision != req.source_revision or len(src.shots) != src.brief.count:
            raise HTTPException(409, "Hãy mở bản đã hoàn tất mới nhất trước khi viết tập tiếp theo.")
        if src.brief.german_level != brief.german_level:
            raise HTTPException(422, "Tập tiếp theo cần giữ nguyên chế độ và trình độ của phim trước.")
        previous = src.shots[-1]
        brief = src.brief.model_copy(
            update=brief.model_dump(include={"idea", "count", "duration", "target_seconds", "audience", "purpose"})
        )
    draft = Draft(
        id=plan_id,
        title="",
        brief=brief,
        provider=req.provider,
        shots=[],
        continue_from=req.continue_from,
    )
    _advance(draft, previous)
    return draft


def advance_plan(draft: Draft):
    """Caller holds the plan reservation until this portion is saved."""
    draft.revision += 1
    _advance(draft, draft.shots[-1])


@router.post("/{plan_id}/next")
def next_portion(plan_id: str, req: Revision):
    with _edit(plan_id, req.revision) as draft:
        offset = len(draft.shots)
        advance_plan(draft)
        return {
            "revision": draft.revision,
            "shots": draft.shots[offset:],
            **draft.notes(),
        }


@router.patch("/{plan_id}")
def edit_shot(plan_id: str, req: ChangeShot):
    with _edit(plan_id, req.revision) as draft:
        i = req.index - 1
        if i >= len(draft.shots):
            raise HTTPException(404, "Chưa có cảnh này.")
        current = draft.shots[i]
        try:
            edited = Shot.model_validate(
                {
                    **current.model_dump(),
                    **req.model_dump(exclude={"revision", "index"}, exclude_none=True),
                }
            )
            if draft.brief.german_level:
                if edited.narration != current.narration and req.translation is None:
                    raise HTTPException(422, "Hãy gửi cả lời thoại tiếng Đức và phụ đề tiếng Việt.")
                validate_german_shot(draft.brief, edited)
            draft.shots[i] = edited
        except ValidationError:
            raise HTTPException(422, "Hãy kiểm tra lại mô tả, góc máy và lời dẫn của cảnh.") from None
        except ValueError:
            raise HTTPException(422, "Kiểm tra lời thoại Đức, bản dịch Việt và độ dài câu theo thời lượng cảnh.") from None
        changed = draft.shots[i : i + 2]
        if len(changed) == 2:
            changed[1].start = changed[0].end
        for shot in changed:
            shot.prompt = build_prompt(draft.brief, shot)
        if i == 0 and current.narration != changed[0].narration:
            updated = film_notes(draft.brief, edited=changed[0])
            draft.hook = edited.narration if draft.brief.german_level else updated.hook
            draft.captions = updated.captions
        draft.revision += 1
        _save(draft)
        return {"revision": draft.revision, "shots": changed, **draft.notes()}


@router.delete("/{plan_id}")
def remove_plan(plan_id: str, revision: int):
    with _edit(plan_id, revision), _db() as db:
        db.execute("DELETE FROM plans WHERE id=?", (plan_id,))
    return {"deleted": plan_id}
