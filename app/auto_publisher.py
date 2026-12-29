from __future__ import annotations

import asyncio
from datetime import datetime
import json
from pathlib import Path
import time
import uuid
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, Field

from .config import WORKSPACE_DIR

PUB_CONFIG_FILE = WORKSPACE_DIR / "publisher_accounts.json"
PUB_HISTORY_FILE = WORKSPACE_DIR / "publish_jobs.json"


class SocialAccountsConfig(BaseModel):
    # YouTube Data API v3 (OAuth2 Access Token OR Refresh Token auto-renewal)
    youtube_access_token: str = ""
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""

    # Facebook Page / Reels Graph API
    facebook_page_id: str = ""
    facebook_page_access_token: str = ""

    # TikTok Content Posting API v2
    tiktok_access_token: str = ""

    # Telegram Bot / Channel / Group Publisher
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Optional Automation Webhook (Make / n8n / Zapier / Telegram)
    webhook_url: str = ""


class PublishPostRequest(BaseModel):
    video_path: str
    title: str
    description: str = ""
    hashtags: str = "#viral #shorts #trending"
    platforms: list[Literal["youtube", "tiktok", "facebook", "telegram", "webhook"]]
    youtube_privacy: Literal["public", "unlisted", "private"] = "public"
    tiktok_privacy: Literal["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"] = "PUBLIC_TO_EVERYONE"
    schedule_iso: str = ""  # Empty = publish immediately; or YYYY-MM-DDTHH:MM


class PublishJobRecord(BaseModel):
    pub_id: str
    video_path: str
    title: str
    description: str = ""
    hashtags: str = "#viral #shorts #trending"
    youtube_privacy: Literal["public", "unlisted", "private"] = "public"
    tiktok_privacy: Literal["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"] = "PUBLIC_TO_EVERYONE"
    platforms: list[str]
    schedule_iso: str = ""
    status: Literal["scheduled", "uploading", "completed", "partial", "failed"]
    results: dict[str, str] = Field(default_factory=dict)
    created_at: float


def load_social_accounts() -> SocialAccountsConfig:
    if PUB_CONFIG_FILE.exists():
        try:
            return SocialAccountsConfig.model_validate_json(PUB_CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return SocialAccountsConfig()


def save_social_accounts(cfg: SocialAccountsConfig) -> SocialAccountsConfig:
    PUB_CONFIG_FILE.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return cfg


async def _get_youtube_bearer(acc: SocialAccountsConfig, client: httpx.AsyncClient) -> str:
    if acc.youtube_refresh_token and acc.youtube_client_id and acc.youtube_client_secret:
        resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": acc.youtube_client_id.strip(),
                "client_secret": acc.youtube_client_secret.strip(),
                "refresh_token": acc.youtube_refresh_token.strip(),
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code == 200 and resp.json().get("access_token"):
            return resp.json()["access_token"]
    if acc.youtube_access_token.strip():
        return acc.youtube_access_token.strip()
    raise ValueError("Chưa cấu hình YouTube OAuth2 Access Token / Refresh Token.")


async def upload_to_youtube(video_file: Path, req: PublishPostRequest, acc: SocialAccountsConfig) -> str:
    """Official YouTube Data API v3 Resumable Video Upload."""
    async with httpx.AsyncClient(timeout=180.0) as client:
        token = await _get_youtube_bearer(acc, client)
        full_desc = f"{req.description}\n\n{req.hashtags}".strip()
        tags = [t.lstrip("#") for t in req.hashtags.split() if t.startswith("#")][:15]

        metadata = {
            "snippet": {
                "title": req.title[:95],
                "description": full_desc[:4900],
                "tags": tags,
                "categoryId": "22",
            },
            "status": {
                "privacyStatus": req.youtube_privacy,
                "selfDeclaredMadeForKids": False,
            },
        }

        file_size = video_file.stat().st_size
        init_resp = await client.post(
            "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(file_size),
                "X-Upload-Content-Type": "video/mp4",
            },
            json=metadata,
        )
        if init_resp.status_code not in (200, 201):
            raise RuntimeError(f"YouTube API ({init_resp.status_code}): {init_resp.text[:250]}")

        upload_url = init_resp.headers.get("Location")
        if not upload_url:
            raise RuntimeError("YouTube không trả về URL tải lên Resumable.")

        async def chunks():
            with video_file.open("rb") as source:
                while chunk := await asyncio.to_thread(source.read, 1024 * 1024):
                    yield chunk

        up_resp = await client.put(
            upload_url,
            headers={"Content-Type": "video/mp4", "Content-Length": str(file_size)},
            content=chunks(),
        )
        if up_resp.status_code not in (200, 201):
            raise RuntimeError(f"Lỗi tải tệp lên YouTube ({up_resp.status_code}): {up_resp.text[:250]}")

        vid_id = up_resp.json().get("id", "")
        return f"✅ Đã đăng lên YouTube: https://youtu.be/{vid_id}"


async def upload_to_facebook(video_file: Path, req: PublishPostRequest, acc: SocialAccountsConfig) -> str:
    """Official Meta Facebook Page Video / Reels Graph API v21.0 Upload."""
    page_id = acc.facebook_page_id.strip()
    token = acc.facebook_page_access_token.strip()
    if not page_id or not token:
        raise ValueError("Chưa cấu hình Facebook Page ID và Page Access Token.")

    caption = f"{req.title}\n\n{req.description}\n{req.hashtags}".strip()
    async with httpx.AsyncClient(timeout=180.0) as client:
        # Meta 2026 AI-dubbed / AI-generated disclosure flag (graceful auto-retry if Page version doesn't accept it yet)
        for include_ai_flag in (True, False):
            post_data = {
                "access_token": token,
                "title": req.title[:120],
                "description": caption,
            }
            if include_ai_flag:
                post_data["is_ai_generated"] = "true"
            with video_file.open("rb") as f_in:
                resp = await client.post(
                    f"https://graph-video.facebook.com/v21.0/{page_id}/videos",
                    data=post_data,
                    files={"source": (video_file.name, f_in, "video/mp4")},
                )
            if resp.status_code in (200, 201):
                fb_id = resp.json().get("id", "")
                return f"✅ Đã đăng lên Facebook Page (ID: {fb_id})"
            if include_ai_flag and "is_ai_generated" in resp.text:
                continue
            raise RuntimeError(f"Facebook Graph API ({resp.status_code}): {resp.text[:250]}")
        raise RuntimeError("Không thể tải video lên Facebook Page.")


async def upload_to_tiktok(video_file: Path, req: PublishPostRequest, acc: SocialAccountsConfig) -> str:
    """Official TikTok Content Posting API v2 Direct Video Publish."""
    token = acc.tiktok_access_token.strip()
    if not token:
        raise ValueError("Chưa cấu hình TikTok Content Posting Access Token.")

    file_size = video_file.stat().st_size
    caption = f"{req.title} {req.hashtags}".strip()[:2100]
    # TikTok Content Posting API v2 requires chunk_size <= 64 MB (use 32 MB chunks for >64 MB files)
    max_chunk = 32 * 1024 * 1024
    if file_size <= 64 * 1024 * 1024:
        chunk_size = file_size
        total_chunks = 1
    else:
        chunk_size = max_chunk
        total_chunks = max(1, (file_size + chunk_size - 1) // chunk_size)

    async with httpx.AsyncClient(timeout=300.0) as client:
        init_resp = await client.post(
            "https://open.tiktokapis.com/v2/post/publish/video/init/",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "post_info": {
                    "title": caption,
                    "privacy_level": req.tiktok_privacy,
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": file_size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": total_chunks,
                },
            },
        )
        if init_resp.status_code != 200:
            raise RuntimeError(f"TikTok API ({init_resp.status_code}): {init_resp.text[:250]}")

        data = init_resp.json().get("data") or {}
        upload_url = data.get("upload_url")
        publish_id = data.get("publish_id", "")
        if not upload_url:
            raise RuntimeError(f"TikTok không trả về upload_url: {init_resp.text[:220]}")

        with video_file.open("rb") as vf:
            for c_idx in range(total_chunks):
                start_b = c_idx * chunk_size
                # TikTok v2 spec: final chunk absorbs remaining tail bytes if any, or exact range
                if c_idx == total_chunks - 1:
                    chunk_bytes = vf.read()
                else:
                    chunk_bytes = vf.read(chunk_size)
                end_b = start_b + len(chunk_bytes) - 1
                put_resp = await client.put(
                    upload_url,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Length": str(len(chunk_bytes)),
                        "Content-Range": f"bytes {start_b}-{end_b}/{file_size}",
                    },
                    content=chunk_bytes,
                )
                if put_resp.status_code not in (200, 201, 206):
                    raise RuntimeError(f"Lỗi tải video lên TikTok chunk {c_idx + 1}/{total_chunks} ({put_resp.status_code}): {put_resp.text[:220]}")

        return f"✅ Đã gửi xuất bản lên TikTok (Publish ID: {publish_id})"


async def trigger_webhook(video_file: Path, req: PublishPostRequest, acc: SocialAccountsConfig) -> str:
    wurl = acc.webhook_url.strip()
    if not wurl:
        raise ValueError("Chưa nhập URL Webhook tự động hoá.")
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(
            wurl,
            json={
                "title": req.title,
                "description": req.description,
                "hashtags": req.hashtags,
                "video_path": str(video_file),
                "platforms": req.platforms,
            },
        )
        resp.raise_for_status()
        return f"✅ Đã kích hoạt Webhook ({resp.status_code})"


class AutoPublisherManager:
    def __init__(self) -> None:
        self.jobs: dict[str, PublishJobRecord] = {}
        self._scheduler: asyncio.Task | None = None
        self._uploads: set[asyncio.Task] = set()
        self._load()

    def _load(self) -> None:
        if PUB_HISTORY_FILE.exists():
            try:
                arr = json.loads(PUB_HISTORY_FILE.read_text(encoding="utf-8"))
                for raw in arr:
                    try:
                        rec = PublishJobRecord.model_validate(raw)
                    except ValueError:
                        continue
                    if rec.status == "uploading":
                        rec.status = "failed"
                        rec.results["status"] = "Đăng bài bị gián đoạn. Kiểm tra kênh trước khi đăng lại."
                    self.jobs[rec.pub_id] = rec
            except Exception:
                pass

    def _save(self) -> None:
        arr = [j.model_dump() for j in self._history(40)]
        tmp = PUB_HISTORY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(arr, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(PUB_HISTORY_FILE)

    def _history(self, limit: int):
        jobs = sorted(self.jobs.values(), key=lambda x: x.created_at, reverse=True)
        return [j for i, j in enumerate(jobs) if i < limit or j.status in ("scheduled", "uploading")]

    def list_jobs(self) -> list[PublishJobRecord]:
        return self._history(30)

    def delete_job(self, pub_id: str) -> bool:
        if pub_id in self.jobs and self.jobs[pub_id].status == "uploading":
            return False
        removed = self.jobs.pop(pub_id, None) is not None
        if removed:
            self._save()
        return removed

    def clear_jobs(self) -> int:
        finished = [j.pub_id for j in self.jobs.values() if j.status not in ("scheduled", "uploading")]
        for pub_id in finished:
            del self.jobs[pub_id]
        self._save()
        return len(finished)

    def ensure_scheduler(self) -> None:
        if self._scheduler is None or self._scheduler.done():
            self._scheduler = asyncio.create_task(self._scheduler_loop())

    def _start_upload(self, job: PublishJobRecord, req: PublishPostRequest):
        job.status = "uploading"
        self._save()
        task = asyncio.create_task(self._execute_publish(job.pub_id, req))
        self._uploads.add(task)
        task.add_done_callback(self._uploads.discard)

    async def _scheduler_loop(self) -> None:
        while True:
            await asyncio.sleep(15.0)
            self._run_due(time.time())

    def _run_due(self, now: float) -> None:
        for job in list(self.jobs.values()):
            if job.status != "scheduled":
                continue
            try:
                if now < datetime.fromisoformat(job.schedule_iso).timestamp():
                    continue
                req = PublishPostRequest.model_validate(job.model_dump())
            except (ValueError, OverflowError, OSError):
                job.status = "failed"
                job.results["status"] = "Lịch đăng không hợp lệ."
                self._save()
            else:
                self._start_upload(job, req)

    def submit_post(self, req: PublishPostRequest) -> PublishJobRecord:
        vpath = Path(req.video_path).expanduser().resolve()
        if not vpath.is_file() or not vpath.stat().st_size:
            raise ValueError("Không tìm thấy tệp video hoặc tệp trống.")
        if not req.platforms:
            raise ValueError("Hãy chọn ít nhất 1 nền tảng cần đăng.")
        req = req.model_copy(update={"video_path": str(vpath), "platforms": list(dict.fromkeys(req.platforms))})
        is_future = bool(req.schedule_iso.strip())
        if is_future:
            try:
                due = datetime.fromisoformat(req.schedule_iso.strip()).timestamp()
            except (ValueError, OverflowError, OSError) as exc:
                raise ValueError("Thời gian hẹn đăng không hợp lệ.") from exc
            if due <= time.time():
                raise ValueError("Chọn thời gian trong tương lai hoặc bỏ trống để đăng ngay.")
        self.ensure_scheduler()

        pub_id = f"pub-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
        rec = PublishJobRecord(
            pub_id=pub_id,
            video_path=str(vpath),
            title=req.title,
            description=req.description,
            hashtags=req.hashtags,
            youtube_privacy=req.youtube_privacy,
            tiktok_privacy=req.tiktok_privacy,
            platforms=list(req.platforms),
            schedule_iso=req.schedule_iso.strip(),
            status="scheduled" if is_future else "uploading",
            created_at=time.time(),
        )
        self.jobs[pub_id] = rec
        if is_future:
            self._save()
        else:
            self._start_upload(rec, req)
        return rec

    async def _execute_publish(self, pub_id: str, req: PublishPostRequest) -> None:
        rec = self.jobs[pub_id]
        acc = load_social_accounts()
        vfile = Path(req.video_path)
        ok_count = 0

        for plat in req.platforms:
            try:
                if not vfile.is_file() or not vfile.stat().st_size:
                    raise ValueError("Không tìm thấy tệp video đã hẹn hoặc tệp trống.")
                if plat == "youtube":
                    msg = await upload_to_youtube(vfile, req, acc)
                elif plat == "facebook":
                    msg = await upload_to_facebook(vfile, req, acc)
                elif plat == "tiktok":
                    msg = await upload_to_tiktok(vfile, req, acc)
                elif plat == "telegram":
                    from .telegram_hub import load_telegram_config, send_media_to_telegram

                    tg_cfg = load_telegram_config()
                    tok = acc.telegram_bot_token.strip() or tg_cfg.bot_token.strip()
                    cid = acc.telegram_chat_id.strip() or tg_cfg.default_chat_id.strip()
                    cap = f"🎬 {req.title}\n\n{req.description}\n{req.hashtags}".strip()
                    msg = await send_media_to_telegram(vfile, caption=cap, chat_id=cid, bot_token=tok)
                else:
                    msg = await trigger_webhook(vfile, req, acc)
                rec.results[plat] = msg
                ok_count += 1
            except Exception as exc:
                rec.results[plat] = f"❌ {exc}"

        if ok_count == len(req.platforms):
            rec.status = "completed"
        elif ok_count > 0:
            rec.status = "partial"
        else:
            rec.status = "failed"
        self._save()


publisher_manager = AutoPublisherManager()
