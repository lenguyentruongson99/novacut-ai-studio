from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import subprocess
import time
import uuid
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .config import WORKSPACE_DIR, ensure_ffmpeg

LIVE_DIR = WORKSPACE_DIR / "livestreams"
LIVE_DIR.mkdir(parents=True, exist_ok=True)
LIVE_ACCOUNTS_FILE = WORKSPACE_DIR / "live_accounts.json"


class SavedLiveAccount(BaseModel):
    account_id: str = ""
    nickname: str = "Kênh Mới"
    platform: Literal["youtube", "facebook", "tiktok", "custom"] = "youtube"
    server_url: str = ""
    stream_key: str = ""
    enabled: bool = True


def load_live_accounts() -> list[SavedLiveAccount]:
    if not LIVE_ACCOUNTS_FILE.exists():
        return []
    try:
        raw = json.loads(LIVE_ACCOUNTS_FILE.read_text(encoding="utf-8"))
        return [SavedLiveAccount.model_validate(x) for x in raw]
    except Exception:
        return []


def save_live_account(acc: SavedLiveAccount) -> list[SavedLiveAccount]:
    items = load_live_accounts()
    if not acc.account_id:
        acc.account_id = f"nick-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    if not acc.server_url and acc.platform in ("youtube", "facebook"):
        acc.server_url = "rtmp://a.rtmp.youtube.com/live2" if acc.platform == "youtube" else "rtmps://live-api-s.facebook.com:443/rtmp"
    replaced = False
    for idx, it in enumerate(items):
        if it.account_id == acc.account_id:
            items[idx] = acc
            replaced = True
            break
    if not replaced:
        items.append(acc)
    LIVE_ACCOUNTS_FILE.write_text(json.dumps([x.model_dump() for x in items], ensure_ascii=False, indent=2), encoding="utf-8")
    return items


def delete_live_account(account_id: str) -> list[SavedLiveAccount]:
    items = [x for x in load_live_accounts() if x.account_id != account_id]
    LIVE_ACCOUNTS_FILE.write_text(json.dumps([x.model_dump() for x in items], ensure_ascii=False, indent=2), encoding="utf-8")
    return items


class LiveDestination(BaseModel):
    nickname: str = ""
    platform: Literal["youtube", "facebook", "tiktok", "custom", "test_local"] = "youtube"
    server_url: str = ""
    stream_key: str = ""
    enabled: bool = True


class StartLiveRequest(BaseModel):
    title: str = "Phát Trực Tiếp 24/7 Liên Tục"
    video_paths: list[str]
    destinations: list[LiveDestination]
    loop_forever: bool = True
    auto_reconnect: bool = True
    resolution: Literal["1080p", "720p", "9:16_1080p", "9:16_720p"] = "720p"
    bitrate_kbps: int = Field(default=3200, ge=1000, le=9000)
    fps: int = Field(default=30, ge=24, le=60)
    overlay_live_badge: str = ""


class LiveSessionStatus(BaseModel):
    stream_id: str
    title: str
    status: Literal["starting", "live", "reconnecting", "stopped", "failed"]
    started_at: float
    uptime_seconds: int = 0
    video_count: int = 0
    active_platforms: list[str] = Field(default_factory=list)
    current_fps: str = ""
    current_bitrate: str = ""
    reconnect_count: int = 0
    recent_logs: list[str] = Field(default_factory=list)
    error: Optional[str] = None


DEFAULT_INGEST_URLS = {
    "youtube": "rtmp://a.rtmp.youtube.com/live2",
    "facebook": "rtmps://live-api-s.facebook.com:443/rtmp",
    "tiktok": "",
    "custom": "",
}


def resolve_rtmp_target(dest: LiveDestination) -> str:
    if dest.platform == "test_local":
        return "udp://127.0.0.1:19999?pkt_size=1316"
    base = (dest.server_url or DEFAULT_INGEST_URLS.get(dest.platform, "")).strip().rstrip("/")
    key = (dest.stream_key or "").strip().lstrip("/")
    if not base and key.startswith(("rtmp://", "rtmps://", "udp://", "tcp://")):
        return key
    if not base:
        raise ValueError(f"Thiếu RTMP Server URL cho nick/nền tảng {dest.nickname or dest.platform} (TikTok cần dán cả Server URL + Stream Key).")
    if not key:
        if base.startswith(("rtmp://", "rtmps://", "udp://", "tcp://", "flv:")):
            return base
        raise ValueError(f"Thiếu Mã Khoá Luồng (Stream Key) cho nick {dest.nickname or dest.platform}.")
    return f"{base}/{key}"


def _target_size(res_code: str) -> tuple[int, int]:
    if res_code == "1080p":
        return 1920, 1080
    if res_code == "9:16_1080p":
        return 1080, 1920
    if res_code == "9:16_720p":
        return 720, 1280
    return 1280, 720


class LiveStreamManager:
    def __init__(self) -> None:
        self.sessions: dict[str, LiveSessionStatus] = {}
        self._procs: dict[str, list[subprocess.Popen]] = {}
        self._stop_flags: dict[str, bool] = {}

    def list_sessions(self) -> list[LiveSessionStatus]:
        now = time.time()
        for s in self.sessions.values():
            if s.status in ("starting", "live", "reconnecting"):
                s.uptime_seconds = max(0, int(now - s.started_at))
        return sorted(self.sessions.values(), key=lambda x: x.started_at, reverse=True)[:15]

    def get_session(self, stream_id: str) -> Optional[LiveSessionStatus]:
        s = self.sessions.get(stream_id)
        if s and s.status in ("starting", "live", "reconnecting"):
            s.uptime_seconds = max(0, int(time.time() - s.started_at))
        return s

    def start_stream(self, req: StartLiveRequest) -> LiveSessionStatus:
        valid_videos: list[Path] = []
        for vp in req.video_paths:
            p = Path(vp).expanduser().resolve()
            if p.exists() and p.is_file():
                valid_videos.append(p)
        if not valid_videos:
            raise ValueError("Không tìm thấy tệp video hợp lệ nào để phát trực tiếp.")

        enabled_dests = [d for d in req.destinations if d.enabled]
        if not enabled_dests:
            raise ValueError("Hãy bật ít nhất 1 nền tảng phát trực tiếp (YouTube, Facebook, TikTok hoặc RTMP).")

        targets = [((d.nickname or d.platform), resolve_rtmp_target(d)) for d in enabled_dests]

        stream_id = f"live-{int(time.time())}-{uuid.uuid4().hex[:4]}"
        sdir = LIVE_DIR / stream_id
        sdir.mkdir(parents=True, exist_ok=True)

        # Build FFmpeg concat playlist (escaped single quotes)
        concat_lines = []
        for vp in valid_videos:
            esc = str(vp).replace("'", "'\\''")
            concat_lines.append(f"file '{esc}'")
        playlist_file = sdir / "playlist.txt"
        playlist_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        status = LiveSessionStatus(
            stream_id=stream_id,
            title=req.title,
            status="starting",
            started_at=time.time(),
            video_count=len(valid_videos),
            active_platforms=[p.upper() for p, _ in targets],
            recent_logs=[f"Khởi tạo luồng phát 24/7 gồm {len(valid_videos)} video → {', '.join(p.upper() for p, _ in targets)}"],
        )
        self.sessions[stream_id] = status
        self._procs[stream_id] = []
        self._stop_flags[stream_id] = False

        asyncio.create_task(self._supervise(stream_id, playlist_file, targets, req))
        return status

    def stop_stream(self, stream_id: str) -> Optional[LiveSessionStatus]:
        self._stop_flags[stream_id] = True
        for p in self._procs.get(stream_id, []):
            try:
                p.terminate()
            except Exception:
                pass
        s = self.sessions.get(stream_id)
        if s:
            s.status = "stopped"
            s.recent_logs.append("⏹️ Đã dừng phát trực tiếp theo yêu cầu người dùng.")
        return s

    async def _supervise(
        self,
        stream_id: str,
        playlist_file: Path,
        targets: list[tuple[str, str]],
        req: StartLiveRequest,
    ) -> None:
        ffmpeg, _ = ensure_ffmpeg()
        session = self.sessions[stream_id]
        w, h = _target_size(req.resolution)
        gop = req.fps * 2  # Strict 2-second keyframe interval for YouTube/FB/TikTok Live!

        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"fps={req.fps},format=yuv420p"
        )

        while not self._stop_flags.get(stream_id, False):
            procs: list[subprocess.Popen] = []
            try:
                for plat, rtmp_url in targets:
                    loop_args = ["-stream_loop", "-1"] if req.loop_forever else []
                    out_fmt = "mpegts" if rtmp_url.startswith("udp://") else "flv"
                    cmd = [
                        ffmpeg,
                        "-hide_banner",
                        "-re",
                        *loop_args,
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(playlist_file),
                        "-vf",
                        vf,
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-tune",
                        "zerolatency",
                        "-b:v",
                        f"{req.bitrate_kbps}k",
                        "-maxrate",
                        f"{req.bitrate_kbps}k",
                        "-bufsize",
                        f"{req.bitrate_kbps * 2}k",
                        "-g",
                        str(gop),
                        "-c:a",
                        "aac",
                        "-b:a",
                        "160k",
                        "-ar",
                        "44100",
                        "-ac",
                        "2",
                        "-f",
                        out_fmt,
                        rtmp_url,
                    ]
                    p = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                    procs.append(p)

                self._procs[stream_id] = procs
                session.status = "live"

                # Monitor primary FFmpeg stderr telemetry in background thread
                primary = procs[0]

                def _read_telemetry() -> int:
                    assert primary.stderr is not None
                    for line in primary.stderr:
                        if self._stop_flags.get(stream_id, False):
                            break
                        ln = line.strip()
                        if not ln:
                            continue
                        if "fps=" in ln and "bitrate=" in ln:
                            fps_m = re.search(r"fps=\s*([0-9\.]+)", ln)
                            br_m = re.search(r"bitrate=\s*([^\s]+)", ln)
                            if fps_m:
                                session.current_fps = f"{fps_m.group(1)} fps"
                            if br_m:
                                session.current_bitrate = br_m.group(1)
                        else:
                            session.recent_logs = (session.recent_logs + [ln])[-12:]
                    return primary.wait()

                ret_code = await asyncio.to_thread(_read_telemetry)
                for p in procs:
                    try:
                        p.terminate()
                    except Exception:
                        pass

                if self._stop_flags.get(stream_id, False):
                    session.status = "stopped"
                    break

                if not req.loop_forever and ret_code == 0:
                    session.status = "stopped"
                    session.recent_logs.append("✅ Đã phát hết danh sách video.")
                    break

                if req.auto_reconnect:
                    session.reconnect_count += 1
                    session.status = "reconnecting"
                    session.recent_logs = (
                        session.recent_logs
                        + [f"⚠️ Mất kết nối RTMP (mã {ret_code}), tự động kết nối lại lần #{session.reconnect_count} sau 4s..."]
                    )[-12:]
                    await asyncio.sleep(4.0)
                else:
                    session.status = "failed"
                    session.error = f"Luồng phát kết thúc với mã {ret_code}. Kiểm tra lại Stream Key / URL."
                    break
            except Exception as exc:
                session.status = "failed"
                session.error = str(exc)
                break


livestream_manager = LiveStreamManager()
