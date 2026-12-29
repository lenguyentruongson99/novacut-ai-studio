from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import shutil
import time
import uuid
from typing import Optional

import edge_tts
import httpx
from pydantic import BaseModel

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .downloader import download_universal_media, extract_url
from .media_utils import get_media_info, run_cmd
from .storage_manager import get_storage_disk_stats, list_vault_files, save_to_output_folder

TG_CONFIG_FILE = WORKSPACE_DIR / "telegram_config.json"
TG_WORK_DIR = WORKSPACE_DIR / "telegram_tmp"
TG_WORK_DIR.mkdir(parents=True, exist_ok=True)


class TelegramConfig(BaseModel):
    bot_token: str = ""
    default_chat_id: str = ""
    allowed_user_ids: str = ""
    remote_bot_enabled: bool = False
    auto_compress_over_50mb: bool = True
    cta_button_text: str = ""
    cta_button_url: str = ""
    notify_on_complete: bool = False

    def allowed_ids(self) -> set[str]:
        ids = {v for v in re.split(r"[,;\s]+", self.allowed_user_ids.strip()) if v}
        return ids if all(re.fullmatch(r"[1-9][0-9]*", v) for v in ids) else set()


class TelegramSendMediaRequest(BaseModel):
    file_path: str
    caption: str = ""
    chat_id: str = ""
    button_text: str = ""
    button_url: str = ""


class TelegramTestMessageRequest(BaseModel):
    bot_token: str = ""
    chat_id: str = ""
    message: str = "✅ Kết nối thành công từ NovaCut AI Studio!"


def load_telegram_config() -> TelegramConfig:
    if TG_CONFIG_FILE.exists():
        try:
            return TelegramConfig.model_validate_json(TG_CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return TelegramConfig()


def save_telegram_config(cfg: TelegramConfig) -> TelegramConfig:
    TG_CONFIG_FILE.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return cfg


def _tg_api_url(token: str, method: str) -> str:
    clean_tok = token.strip()
    if not clean_tok:
        raise ValueError("Chưa nhập Telegram Bot Token (tạo qua @BotFather trên Telegram).")
    return f"https://api.telegram.org/bot{clean_tok}/{method}"


async def verify_telegram_bot(bot_token: str) -> dict[str, object]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(_tg_api_url(bot_token, "getMe"))
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Bot Token không hợp lệ: {data.get('description') or resp.text[:200]}")
        res = data["result"]
        return {
            "bot_id": res.get("id"),
            "username": f"@{res.get('username')}" if res.get("username") else "",
            "name": res.get("first_name") or "Telegram Bot",
        }


async def discover_telegram_chats(bot_token: str) -> list[dict[str, object]]:
    """
    Calls getUpdates to automatically discover private chats, groups, supergroups,
    and channels that recently messaged or added the bot — saving the user from manually hunting -100... IDs.
    """
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(_tg_api_url(bot_token, "getUpdates"), params={"limit": 40})
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Lỗi dò tìm Chat ID: {data.get('description') or resp.text[:200]}")

        seen: dict[str, dict[str, object]] = {}
        for upd in data.get("result") or []:
            for key in ("message", "channel_post", "edited_message", "my_chat_member"):
                obj = upd.get(key)
                if not obj:
                    continue
                chat = obj.get("chat") or {}
                cid = str(chat.get("id") or "")
                if not cid:
                    continue
                title = (
                    chat.get("title")
                    or " ".join(x for x in [chat.get("first_name"), chat.get("last_name")] if x)
                    or chat.get("username")
                    or cid
                )
                uname = f"@{chat['username']}" if chat.get("username") else ""
                seen[cid] = {
                    "chat_id": cid,
                    "title": title,
                    "username": uname,
                    "type": chat.get("type") or "chat",
                }
        return list(seen.values())


def _compress_video_under_48mb(src_video: Path) -> Path:
    """
    Standard Telegram Bot API caps direct uploads at 50 MB.
    Automatically calculates safe bitrate and transcodes >48.5 MB videos into crisp <47 MB H.264 MP4!
    """
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(src_video)
    dur = max(1.0, float(info.get("duration") or 30.0))
    # Target ~45 MB total = 45 * 8192 kilobits
    total_kbps = int((45.0 * 8192.0) / dur)
    audio_kbps = 96 if total_kbps < 450 else 128
    video_kbps = max(220, min(4500, total_kbps - audio_kbps))

    out_p = TG_WORK_DIR / f"tgslim_{uuid.uuid4().hex}.mp4"
    run_cmd([
        ffmpeg, "-y", "-threads", "0",
        "-i", str(src_video),
        "-vf", "scale='min(1280,iw)':-2:flags=lanczos,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast",
        "-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 1.25)}k", "-bufsize", f"{video_kbps * 2}k",
        "-tag:v", "avc1",
        "-c:a", "aac", "-b:a", f"{audio_kbps}k",
        "-movflags", "+faststart",
        str(out_p),
    ])
    return out_p


async def send_text_to_telegram(
    text: str,
    chat_id: str = "",
    bot_token: str = "",
) -> dict[str, object]:
    cfg = load_telegram_config()
    tok = (bot_token or cfg.bot_token).strip()
    cid = (chat_id or cfg.default_chat_id).strip()
    if not tok or not cid:
        raise ValueError("Chưa cấu hình Telegram Bot Token hoặc Chat ID / @TenKenh.")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            _tg_api_url(tok, "sendMessage"),
            json={
                "chat_id": cid,
                "text": text[:4050],
                "disable_web_page_preview": False,
            },
        )
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram từ chối gửi tin ({resp.status_code}): {data.get('description') or resp.text[:220]}")
        msg_id = (data.get("result") or {}).get("message_id")
        return {"ok": True, "chat_id": cid, "message_id": msg_id}


async def send_media_to_telegram(
    file_path: Path | str,
    caption: str = "",
    chat_id: str = "",
    bot_token: str = "",
    button_text: str = "",
    button_url: str = "",
) -> str:
    cfg = load_telegram_config()
    tok = (bot_token or cfg.bot_token).strip()
    cid = (chat_id or cfg.default_chat_id).strip()
    if not tok:
        raise ValueError("Chưa cấu hình Telegram Bot Token (lấy từ @BotFather).")
    if not cid:
        raise ValueError("Chưa nhập Telegram Chat ID hoặc @TenKenh nhan bài.")

    src = Path(file_path).expanduser().resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp cần gửi lên Telegram: {src}")

    ext = src.suffix.lower()
    upload_path = src
    temp_slim: Optional[Path] = None

    try:
        size_mb = src.stat().st_size / (1024 * 1024)
        if ext in {".mp4", ".mov", ".mkv", ".webm"} and size_mb > 48.5 and cfg.auto_compress_over_50mb:
            temp_slim = await asyncio.to_thread(_compress_video_under_48mb, src)
            upload_path = temp_slim

        btn_txt = (button_text or cfg.cta_button_text).strip()
        btn_lnk = (button_url or cfg.cta_button_url).strip()
        reply_markup_str = ""
        if btn_txt and btn_lnk.startswith(("http://", "https://", "tg://")):
            reply_markup_str = json.dumps({"inline_keyboard": [[{"text": btn_txt[:48], "url": btn_lnk}]]})

        if ext in {".mp4", ".mov", ".mkv", ".webm"}:
            method, field_name, mime = "sendVideo", "video", "video/mp4"
        elif ext in {".mp3", ".wav", ".m4a"}:
            method, field_name, mime = "sendAudio", "audio", "audio/mpeg"
        elif ext in {".jpg", ".jpeg", ".png", ".webp"}:
            method, field_name, mime = "sendPhoto", "photo", "image/jpeg"
        elif ext == ".gif":
            method, field_name, mime = "sendAnimation", "animation", "image/gif"
        else:
            method, field_name, mime = "sendDocument", "document", "application/octet-stream"

        form_data: dict[str, str] = {"chat_id": cid}
        if caption.strip():
            form_data["caption"] = caption.strip()[:1020]
        if method == "sendVideo":
            form_data["supports_streaming"] = "true"
        if reply_markup_str:
            form_data["reply_markup"] = reply_markup_str

        async with httpx.AsyncClient(timeout=240.0) as client:
            with upload_path.open("rb") as f_in:
                resp = await client.post(
                    _tg_api_url(tok, method),
                    data=form_data,
                    files={field_name: (upload_path.name, f_in, mime)},
                )
            data = resp.json()
            if not data.get("ok"):
                raise RuntimeError(f"Telegram API ({resp.status_code}): {data.get('description') or resp.text[:240]}")
            msg_id = (data.get("result") or {}).get("message_id", "")
            return f"✅ Đã đăng lên Telegram ({cid}, msg #{msg_id})"
    finally:
        if temp_slim and temp_slim.exists():
            temp_slim.unlink(missing_ok=True)


# ==============================================================================
# 2-WAY REMOTE CONTROL TELEGRAM BOT DAEMON (CONTROL MAC STUDIO FROM PHONE!)
# ==============================================================================
class TelegramRemoteDaemon:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_update_id = 0
        self._token = ""
        self._vault_views: dict[str, list[dict]] = {}
        self.recent_logs: list[str] = []
        self.bot_username: str = ""

    def _log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.recent_logs.append(f"[{stamp}] {msg}")
        if len(self.recent_logs) > 40:
            del self.recent_logs[:15]

    def status(self) -> dict[str, object]:
        cfg = load_telegram_config()
        return {
            "running": self._running and self._task is not None and not self._task.done(),
            "bot_username": self.bot_username,
            "configured": bool(cfg.bot_token.strip()),
            "default_chat_id": cfg.default_chat_id,
            "recent_logs": self.recent_logs[-18:],
        }

    def sync_from_config(self) -> None:
        cfg = load_telegram_config()
        token = cfg.bot_token.strip()
        if token != self._token:
            self.stop()
            self.bot_username = ""
            self._last_update_id = 0
            self._token = token
        if cfg.remote_bot_enabled and token and cfg.allowed_ids():
            self.start()
        else:
            self.stop()
            if cfg.remote_bot_enabled and not cfg.allowed_ids():
                self._log("Hãy thêm ID người dùng Telegram được phép trước khi bật điều khiển từ xa.")

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())

    def stop(self) -> None:
        self._vault_views.clear()
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None

    def _is_authorized(self, user_id: str, chat_id: str, cfg: TelegramConfig) -> bool:
        # A destination/group ID is not a user's identity. Never open access by default.
        return user_id in cfg.allowed_ids()

    async def _poll_loop(self) -> None:
        self._log("🤖 Đã bật Bot điều khiển từ xa 2 chiều trên Telegram.")
        while self._running:
            cfg = load_telegram_config()
            tok = cfg.bot_token.strip()
            if not tok or not cfg.remote_bot_enabled:
                self._running = False
                break

            try:
                if not self.bot_username:
                    me = await verify_telegram_bot(tok)
                    self.bot_username = str(me.get("username") or me.get("name") or "")
                    self._log(f"Kết nối thành công tới Bot {self.bot_username}")

                async with httpx.AsyncClient(timeout=32.0) as client:
                    resp = await client.get(
                        _tg_api_url(tok, "getUpdates"),
                        params={"offset": self._last_update_id + 1, "timeout": 20},
                    )
                    data = resp.json()
                    if not data.get("ok"):
                        self._log(f"⚠️ Telegram báo lỗi: {data.get('description')}")
                        await asyncio.sleep(6.0)
                        continue

                    # Settings may have changed during the long poll.
                    cfg = load_telegram_config()
                    if not cfg.remote_bot_enabled or tok != cfg.bot_token.strip():
                        break
                    for upd in data.get("result") or []:
                        self._last_update_id = max(self._last_update_id, int(upd["update_id"]))
                        msg = upd.get("message") or upd.get("channel_post")
                        if not msg:
                            continue
                        chat_id = str((msg.get("chat") or {}).get("id") or "")
                        user_id = str((msg.get("from") or {}).get("id") or "")
                        text = str(msg.get("text") or "").strip()
                        if not chat_id or not text:
                            continue
                        if not self._is_authorized(user_id, chat_id, cfg):
                            self._log(f"Chặn lệnh từ ID lạ: {user_id}")
                            continue
                        asyncio.create_task(self._handle_command(tok, chat_id, text))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._log(f"Đang thử nối lại ({exc})...")
                await asyncio.sleep(5.0)

        self._log("⏹️ Đã tạm dừng Bot nhận lệnh từ xa.")

    async def _handle_command(self, tok: str, chat_id: str, text: str) -> None:
        self._log(f"📩 Nhận lệnh từ {chat_id}: {text[:65]}")
        try:
            low = text.lower()
            if low in ("/start", "/help", "menu"):
                help_txt = (
                    "🎬 NovaCut AI Studio — Điều Khiển Từ Xa Qua Điện Thoại:\n\n"
                    "1️⃣ Dán trực tiếp bất kỳ Link YouTube / TikTok / Facebook / Bilibili vào đây → NovaCut tự tải chuẩn H.264 không logo & gửi trả file .MP4 ngay cho bạn!\n"
                    "2️⃣ /tts <nội dung> → Thu âm giọng đọc AI Tiếng Việt & gửi trả file .MP3\n"
                    "3️⃣ /kho → Xem 10 tệp mới nhất trong Kho tệp\n"
                    "4️⃣ /gui_1, /gui_2... → Lấy tệp tương ứng từ máy tính gửi thẳng sang điện thoại!"
                )
                await send_text_to_telegram(help_txt, chat_id=chat_id, bot_token=tok)
                return

            if low.startswith("/kho") or low.startswith("/status"):
                stats = await asyncio.to_thread(get_storage_disk_stats)
                files = await asyncio.to_thread(list_vault_files)
                top = files[:10]
                self._vault_views[chat_id] = top
                lines = [f"📂 Kho tệp ({stats['vault_mb']} MB):"]
                for i, f in enumerate(top, start=1):
                    lines.append(f"{i}. {f['name']} ({f['size_mb']} MB) → Bấm /gui_{i}")
                if not top:
                    lines.append("(Kho đang trống)")
                await send_text_to_telegram("\n".join(lines), chat_id=chat_id, bot_token=tok)
                return

            m_send = re.match(r"^/(?:gui_|send\s+)(\d+)$", low)
            if m_send:
                idx = int(m_send.group(1)) - 1
                files = self._vault_views.get(chat_id, [])
                if not 0 <= idx < len(files):
                    await send_text_to_telegram("Hãy dùng /kho rồi chọn số thứ tự trong danh sách.", chat_id=chat_id, bot_token=tok)
                    return
                target = files[idx]
                source = Path(target["abs_path"])
                if source.is_symlink() or not source.is_file() or source.stat().st_mtime != target["mtime"]:
                    await send_text_to_telegram("Tệp đã thay đổi. Hãy xem lại /kho.", chat_id=chat_id, bot_token=tok)
                    return
                await send_text_to_telegram(f"📤 Đang gửi tệp: {target['name']}...", chat_id=chat_id, bot_token=tok)
                await send_media_to_telegram(target["abs_path"], caption=f"📂 {target['name']}", chat_id=chat_id, bot_token=tok)
                self._log(f"✓ Đã gửi {target['name']} sang Telegram {chat_id}")
                return

            if low.startswith("/tts "):
                script = text[5:].strip()
                if not script:
                    await send_text_to_telegram("Hãy nhập nội dung sau /tts, ví dụ: /tts Xin chào các bạn", chat_id=chat_id, bot_token=tok)
                    return
                await send_text_to_telegram("🎙️ Đang thu âm giọng AI Tiếng Việt...", chat_id=chat_id, bot_token=tok)
                tmp_mp3 = TG_WORK_DIR / f"tg_tts_{uuid.uuid4().hex}.mp3"
                comm = edge_tts.Communicate(script, voice="vi-VN-HoaiMyNeural")
                await comm.save(str(tmp_mp3))
                saved = await asyncio.to_thread(save_to_output_folder, tmp_mp3, "tts", f"Telegram_TTS_{script[:22]}")
                tmp_mp3.unlink(missing_ok=True)
                await send_media_to_telegram(saved, caption=f"🎙️ {script[:180]}", chat_id=chat_id, bot_token=tok)
                self._log(f"✓ Đã thu & gửi TTS ({saved.name})")
                return

            # URL Auto-Download & Reply Video!
            if "http://" in low or "https://" in low:
                url = extract_url(text)
                await send_text_to_telegram(f"⏳ Đang tải video Full HD không logo từ link:\n{url}", chat_id=chat_id, bot_token=tok)
                dl_dir = TG_WORK_DIR / f"dl_{int(time.time() * 1000)}"
                dl_dir.mkdir(parents=True, exist_ok=True)
                try:
                    res = await asyncio.to_thread(download_universal_media, url, dl_dir, "1080p", "none", "", "", None)
                    saved = await asyncio.to_thread(save_to_output_folder, res["file_path"], "downloads", res["title"])
                    await send_media_to_telegram(
                        saved,
                        caption=f"✅ {res['title']}\n📂 Đã lưu vào máy ({res['file_size_mb']} MB)",
                        chat_id=chat_id,
                        bot_token=tok,
                    )
                    self._log(f"✓ Đã tải & trả video qua Telegram: {saved.name}")
                finally:
                    shutil.rmtree(dl_dir, ignore_errors=True)
                return

            await send_text_to_telegram(
                "💡 Gửi bất kỳ Link Video nào để tải về, hoặc gõ /help để xem bảng lệnh điều khiển!",
                chat_id=chat_id,
                bot_token=tok,
            )
        except Exception as exc:
            self._log(f"❌ Lỗi xử lý lệnh Telegram: {exc}")
            try:
                await send_text_to_telegram(f"❌ Lỗi: {exc}", chat_id=chat_id, bot_token=tok)
            except Exception:
                pass


telegram_daemon = TelegramRemoteDaemon()
