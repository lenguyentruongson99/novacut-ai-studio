from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Literal, Optional
import uuid

from pydantic import BaseModel, Field
import yt_dlp

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .media_utils import ensure_universal_h264_mp4, ffmpeg_has_encoder, get_media_info
from .storage_manager import save_to_output_folder

LIVE_DIR = WORKSPACE_DIR / "livestreams"
LIVE_DIR.mkdir(parents=True, exist_ok=True)
LIVE_ACCOUNTS_FILE = WORKSPACE_DIR / "live_accounts.json"
MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"

CookieSourceType = Literal["none", "chrome", "safari", "brave", "edge", "firefox"]


class SavedLiveAccount(BaseModel):
    account_id: str = ""
    nickname: str = "Kênh Mới"
    platform: Literal["youtube", "facebook", "tiktok", "telegram", "custom"] = "youtube"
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
    if not acc.server_url and acc.platform in ("youtube", "facebook", "telegram"):
        if acc.platform == "youtube":
            acc.server_url = "rtmp://a.rtmp.youtube.com/live2"
        elif acc.platform == "facebook":
            acc.server_url = "rtmps://live-api-s.facebook.com:443/rtmp"
        else:
            acc.server_url = "rtmps://dc4-1.rtmp.t.me/s"
    replaced = False
    for idx, it in enumerate(items):
        if it.account_id == acc.account_id:
            items[idx] = acc
            replaced = True
            break
    if not replaced:
        items.append(acc)
    LIVE_ACCOUNTS_FILE.write_text(
        json.dumps([x.model_dump() for x in items], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return items


def delete_live_account(account_id: str) -> list[SavedLiveAccount]:
    items = [x for x in load_live_accounts() if x.account_id != account_id]
    LIVE_ACCOUNTS_FILE.write_text(
        json.dumps([x.model_dump() for x in items], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return items


class ProbeLiveSourceRequest(BaseModel):
    url: str
    cookies_browser: CookieSourceType = "none"


class LiveSourceInfo(BaseModel):
    url: str
    platform: str = "Web Live"
    title: str = "Luồng Phát Trực Tiếp"
    streamer: str = ""
    is_live: bool = True
    thumbnail: str = ""
    resolution_hint: str = "HD"
    has_audio: bool = True
    video_stream_url: str = ""
    audio_stream_url: str = ""
    http_headers: dict[str, str] = Field(default_factory=dict)
    protocol: str = ""


class LiveDestination(BaseModel):
    nickname: str = ""
    platform: Literal["youtube", "facebook", "tiktok", "telegram", "custom", "test_local"] = "youtube"
    server_url: str = ""
    stream_key: str = ""
    enabled: bool = True


class StartLiveRequest(BaseModel):
    title: str = "Phát Trực Tiếp 24/7"
    source_mode: Literal["playlist_files", "live_url_relay"] = "playlist_files"

    # Mode 1: Local / Vault video playlist
    video_paths: list[str] = Field(default_factory=list)

    # Mode 2: Capture & Restream another person's ongoing livestream (FB / TikTok / YT / Bilibili / Twitch / Web)
    source_live_url: str = ""
    cookies_browser: CookieSourceType = "none"

    destinations: list[LiveDestination]
    loop_forever: bool = True
    auto_reconnect: bool = True
    resolution: Literal["1080p", "720p", "9:16_1080p", "9:16_720p"] = "720p"
    aspect_fill_mode: Literal["blur_pad", "black_pad", "crop_center"] = "blur_pad"
    bitrate_kbps: int = Field(default=3200, ge=1000, le=9000)
    fps: int = Field(default=30, ge=24, le=60)

    # Real-Time On-The-Fly Rebrand / Anti-Duplicate Transform Controls
    mirror_flip: bool = False
    blur_source_logo: Literal["none", "top_left", "top_right", "bottom_right", "both_top"] = "none"
    live_color_preset: Literal["none", "vivid", "warm_film", "cool_cinema", "bw_classic"] = "none"
    overlay_live_badge: str = ""
    bottom_banner_text: str = ""
    live_logo_path: str = ""
    live_logo_pos: Literal["top_right", "top_left", "bottom_right", "bottom_left"] = "top_right"
    audio_vol: float = Field(default=1.0, ge=0.0, le=2.5)
    record_copy: bool = False


class LiveSessionStatus(BaseModel):
    stream_id: str
    title: str
    source_mode: str = "playlist_files"
    source_label: str = ""
    status: Literal["starting", "live", "reconnecting", "stopped", "failed"]
    started_at: float
    uptime_seconds: int = 0
    video_count: int = 0
    active_platforms: list[str] = Field(default_factory=list)
    current_fps: str = ""
    current_bitrate: str = ""
    reconnect_count: int = 0
    monitor_url: Optional[str] = None
    recorded_mp4_path: Optional[str] = None
    recent_logs: list[str] = Field(default_factory=list)
    error: Optional[str] = None


DEFAULT_INGEST_URLS = {
    "youtube": "rtmp://a.rtmp.youtube.com/live2",
    "facebook": "rtmps://live-api-s.facebook.com:443/rtmp",
    "telegram": "rtmps://dc4-1.rtmp.t.me/s",
    "tiktok": "",
    "custom": "",
}


def _detect_live_platform_label(url: str) -> str:
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube Live"
    if "tiktok.com" in u:
        return "TikTok Live"
    if "facebook.com" in u or "fb.watch" in u or "fb.gg" in u:
        return "Facebook Live"
    if "bilibili.com" in u or "b23.tv" in u:
        return "Bilibili Live"
    if "twitch.tv" in u:
        return "Twitch Live"
    if "kick.com" in u:
        return "Kick Live"
    if "douyin.com" in u:
        return "Douyin Live"
    if u.startswith(("rtmp://", "rtmps://")):
        return "RTMP Ingest"
    if ".m3u8" in u or ".flv" in u:
        return "Direct HLS/FLV"
    return "Web Livestream"


def _scrape_tiktok_or_web_live_fallback(url: str) -> Optional[LiveSourceInfo]:
    """
    Fallback resolver using curl_cffi Chrome TLS impersonation for TikTok Live rooms
    and custom livestream web pages embedding .m3u8 / .flv URLs.
    """
    try:
        from curl_cffi import requests as creq
    except Exception:
        return None

    headers = {
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": url,
    }
    resp = creq.get(url, impersonate="chrome", headers=headers, timeout=15, allow_redirects=True)
    html = resp.text or ""
    final_url = str(resp.url or url)
    plat = _detect_live_platform_label(final_url)

    title_m = re.search(r"<title[^>]*>([^<]+)</title>", html, re.IGNORECASE)
    page_title = title_m.group(1).strip() if title_m else f"Luồng {plat}"

    # 1. TikTok Live Room ID -> Webcast API / Embedded flv_pull_url / hls_pull_url
    if "tiktok.com" in final_url.lower():
        hls_m = re.search(r'"hls_pull_url"\s*:\s*"([^"]+)"', html)
        flv_m = re.search(r'"(?:FULL_HD1|HD1|SD2|SD1)"\s*:\s*"(https?:[^"]+\.flv[^"]*)"', html)
        raw_stream = ""
        if hls_m:
            raw_stream = hls_m.group(1).encode("utf-8").decode("unicode_escape")
        elif flv_m:
            raw_stream = flv_m.group(1).encode("utf-8").decode("unicode_escape")
        else:
            room_m = re.search(r'"roomId"\s*:\s*"(\d+)"', html) or re.search(r"room_id=(\d+)", html)
            if room_m:
                rid = room_m.group(1)
                api_u = f"https://webcast.tiktok.com/webcast/room/info/?aid=1988&room_id={rid}"
                r_api = creq.get(api_u, impersonate="chrome", timeout=12).json()
                surl = (r_api.get("data") or {}).get("stream_url") or {}
                raw_stream = (
                    surl.get("hls_pull_url")
                    or (surl.get("flv_pull_url") or {}).get("FULL_HD1")
                    or (surl.get("flv_pull_url") or {}).get("HD1")
                    or (surl.get("flv_pull_url") or {}).get("SD1")
                    or ""
                )
        if raw_stream:
            return LiveSourceInfo(
                url=url,
                platform="TikTok Live",
                title=page_title.replace(" | TikTok", ""),
                is_live=True,
                video_stream_url=raw_stream,
                http_headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"},
                protocol="m3u8" if ".m3u8" in raw_stream else "flv",
            )

    # 2. Generic .m3u8 / .flv stream embedded in HTML
    stream_m = re.search(r'(https?://[^\s"\'<>\\]+?\.(?:m3u8|flv)(?:\?[^\s"\'<>\\]*)?)', html)
    if stream_m:
        s_url = stream_m.group(1).replace("\\u0026", "&").replace("\\/", "/")
        return LiveSourceInfo(
            url=url,
            platform=plat,
            title=page_title[:90],
            is_live=True,
            video_stream_url=s_url,
            http_headers={"User-Agent": "Mozilla/5.0", "Referer": final_url},
            protocol="m3u8" if ".m3u8" in s_url else "flv",
        )
    return None


def probe_live_source(url: str, cookies_browser: CookieSourceType = "none", max_height: int = 1080) -> LiveSourceInfo:
    """
    Resolves any ongoing livestream (or premiere/VOD) URL on YouTube, Facebook, TikTok,
    Bilibili, Twitch, Kick, Douyin, or direct HLS/FLV/RTMP into real playable stream URLs + headers.
    """
    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("Vui lòng dán đường dẫn Livestream đang phát (Facebook, TikTok, YouTube, Web...).")

    # Layer 1: Direct RTMP / HLS / FLV / UDP stream URL
    lower = clean_url.lower()
    if lower.startswith(("rtmp://", "rtmps://", "udp://", "srt://")) or re.search(r"\.(m3u8|flv)(\?|$)", lower):
        return LiveSourceInfo(
            url=clean_url,
            platform=_detect_live_platform_label(clean_url),
            title=f"Luồng Trực Tiếp ({clean_url.split('/')[-1][:40]})",
            is_live=True,
            resolution_hint="Direct Stream",
            video_stream_url=clean_url,
            protocol="m3u8" if ".m3u8" in lower else "direct",
        )

    # Layer 2: yt-dlp with Chrome TLS Impersonation + Optional Browser Cookies
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": (
            f"best[height<={max_height}][acodec!=none][vcodec!=none]/"
            f"bestvideo[height<={max_height}]+bestaudio/"
            f"best[height<={max_height}]/best"
        ),
    }
    if cookies_browser and cookies_browser != "none":
        ydl_opts["cookiesfrombrowser"] = (cookies_browser,)

    # Enable Chrome TLS impersonation for TikTok / Facebook / Kick / Cloudflare sites (skip for YouTube which prefers native client)
    if "youtube.com" not in lower and "youtu.be" not in lower:
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget

            ydl_opts["impersonate"] = ImpersonateTarget.from_str("chrome")
        except Exception:
            pass

    last_err = ""
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(clean_url, download=False)
            if info and "entries" in info and info["entries"]:
                info = info["entries"][0]

            if info:
                rf = info.get("requested_formats") or []
                v_url = ""
                a_url = ""
                hdrs: dict[str, str] = {}
                proto = str(info.get("protocol") or "")

                if len(rf) >= 2:
                    v_url = rf[0].get("url") or ""
                    a_url = rf[1].get("url") or ""
                    hdrs = dict(rf[0].get("http_headers") or info.get("http_headers") or {})
                    proto = str(rf[0].get("protocol") or proto)
                elif len(rf) == 1:
                    v_url = rf[0].get("url") or ""
                    hdrs = dict(rf[0].get("http_headers") or info.get("http_headers") or {})
                    proto = str(rf[0].get("protocol") or proto)
                elif info.get("url"):
                    v_url = str(info["url"])
                    hdrs = dict(info.get("http_headers") or {})

                if not v_url:
                    # Fallback scan in formats list
                    fmts = [f for f in (info.get("formats") or []) if f.get("url") and f.get("vcodec") != "none"]
                    if fmts:
                        best_f = fmts[-1]
                        v_url = best_f["url"]
                        hdrs = dict(best_f.get("http_headers") or info.get("http_headers") or {})
                        proto = str(best_f.get("protocol") or "")

                if v_url:
                    h = info.get("height") or (rf[0].get("height") if rf else None)
                    is_live_flag = bool(info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"))
                    has_aud = bool(a_url) or (info.get("acodec") not in (None, "none"))
                    return LiveSourceInfo(
                        url=clean_url,
                        platform=_detect_live_platform_label(clean_url),
                        title=str(info.get("title") or "Livestream Đang Phát"),
                        streamer=str(info.get("uploader") or info.get("channel") or info.get("creator") or ""),
                        is_live=is_live_flag,
                        thumbnail=str(info.get("thumbnail") or ""),
                        resolution_hint=f"{h}p" if h else "HD Live",
                        has_audio=has_aud,
                        video_stream_url=v_url,
                        audio_stream_url=a_url,
                        http_headers={str(k): str(v) for k, v in hdrs.items()},
                        protocol=proto,
                    )
    except Exception as exc:
        last_err = str(exc)

    # Layer 2B: Open-Source Streamlink Engine (github.com/streamlink/streamlink)
    try:
        import streamlink

        sl_session = streamlink.Streamlink()
        sl_session.set_option("http-headers", {"User-Agent": "Mozilla/5.0"})
        streams = sl_session.streams(clean_url)
        if streams:
            chosen_key = "best"
            for cand_k in ("1080p", "1080p60", "720p", "720p60", "best"):
                if cand_k in streams and (max_height >= 1080 or "1080" not in cand_k):
                    chosen_key = cand_k
                    break
            st_obj = streams.get(chosen_key) or next(iter(streams.values()))
            st_url = getattr(st_obj, "url", "") or (st_obj.to_url() if hasattr(st_obj, "to_url") else "")
            if st_url:
                sl_hdrs = dict(sl_session.http.headers or {})
                return LiveSourceInfo(
                    url=clean_url,
                    platform=f"{_detect_live_platform_label(clean_url)} (Streamlink)",
                    title=f"Luồng Trực Tiếp ({chosen_key})",
                    is_live=True,
                    resolution_hint=chosen_key,
                    has_audio=True,
                    video_stream_url=str(st_url),
                    http_headers={str(k): str(v) for k, v in sl_hdrs.items()},
                    protocol="m3u8" if ".m3u8" in str(st_url) else "http",
                )
    except Exception:
        pass

    # Layer 3: TikTok Live Webcast & Generic Web HTML Scraper Fallback
    scraped = _scrape_tiktok_or_web_live_fallback(clean_url)
    if scraped and scraped.video_stream_url:
        return scraped

    hint = ""
    if any(k in lower for k in ("facebook.com", "fb.watch", "tiktok.com")) and cookies_browser == "none":
        hint = " (Mẹo: Với Live Facebook cá nhân/nhóm hoặc TikTok giới hạn đăng nhập, hãy chọn mục 'Cookie Trình duyệt = Chrome / Safari' ngay bên cạnh rồi thử lại!)"
    raise ValueError(f"Không lấy được luồng Livestream từ link này: {last_err or 'Phiên live đã kết thúc hoặc bị khoá.'}{hint}")


def resolve_rtmp_target(dest: LiveDestination) -> str:
    if dest.platform == "test_local":
        return "udp://127.0.0.1:19999?pkt_size=1316"
    key = (dest.stream_key or "").strip()
    if key.startswith(("rtmp://", "rtmps://", "udp://", "tcp://")):
        return key
    base = (dest.server_url or DEFAULT_INGEST_URLS.get(dest.platform, "")).strip().rstrip("/")
    key = key.lstrip("/")
    if not base:
        raise ValueError(
            f"Thiếu RTMP Server URL cho nick/nền tảng {dest.nickname or dest.platform} (TikTok cần dán cả Server URL + Stream Key)."
        )
    if not key:
        if base.startswith(("rtmp://", "rtmps://", "udp://", "tcp://", "flv:")):
            return base
        raise ValueError(f"Thiếu Mã Khoá Luồng (Stream Key) cho nick {dest.nickname or dest.platform}.")
    return f"{base}/{key}"


class CreateFacebookLiveRequest(BaseModel):
    page_id: str = ""
    page_access_token: str = ""
    title: str = "Đang Phát Trực Tiếp"
    description: str = ""


async def create_facebook_page_live_video(req: CreateFacebookLiveRequest) -> dict[str, object]:
    """
    Uses official Meta Graph API (`POST /{page_id}/live_videos`) to automatically open a public
    LIVE_NOW broadcast on a Facebook Fanpage and retrieve its RTMPS stream URL + Stream Key!
    """
    import httpx
    from .auto_publisher import load_social_accounts

    acc = load_social_accounts()
    pid = (req.page_id or acc.facebook_page_id).strip()
    tok = (req.page_access_token or acc.facebook_page_access_token).strip()
    if not pid or not tok:
        raise ValueError("Hãy nhập Facebook Page ID và Page Access Token (hoặc dùng Cách 1 lấy mã Stream Key trực tiếp trên trình duyệt!).")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"https://graph.facebook.com/v21.0/{pid}/live_videos",
            data={
                "status": "LIVE_NOW",
                "title": req.title[:120],
                "description": req.description[:500],
                "access_token": tok,
            },
        )
        data = resp.json()
        if resp.status_code not in (200, 201) or "secure_stream_url" not in data:
            err_msg = ((data.get("error") or {}).get("message")) or resp.text[:240]
            raise RuntimeError(f"Facebook Graph API từ chối tạo Live: {err_msg}")

        full_rtmps = str(data["secure_stream_url"])
        live_id = str(data.get("id") or "")
        if "/rtmp/" in full_rtmps:
            srv, skey = full_rtmps.split("/rtmp/", 1)
            srv = f"{srv}/rtmp"
        else:
            srv, skey = "rtmps://live-api-s.facebook.com:443/rtmp", full_rtmps

        saved_list = save_live_account(
            SavedLiveAccount(
                nickname=f"Fanpage Auto-Live ({pid[:8]})",
                platform="facebook",
                server_url=srv,
                stream_key=skey,
                enabled=True,
            )
        )
        return {
            "live_video_id": live_id,
            "server_url": srv,
            "stream_key": skey,
            "accounts": [x.model_dump() for x in saved_list],
        }


def _target_size(res_code: str) -> tuple[int, int]:
    if res_code == "1080p":
        return 1920, 1080
    if res_code == "9:16_1080p":
        return 1080, 1920
    if res_code == "9:16_720p":
        return 720, 1280
    return 1280, 720


def _escape_ass(t: str) -> str:
    cleaned = t.replace("🔴", "●").replace("✨", "★").replace("🔥", "★")
    return cleaned.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _write_live_overlay_ass(ass_path: Path, w: int, h: int, badge_text: str, banner_text: str) -> Optional[Path]:
    if not badge_text.strip() and not banner_text.strip():
        return None
    font_name = "Arial Unicode MS" if MAC_UNICODE_FONT_FILE.exists() else "Arial"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: LiveBadge,{font_name},{max(22, int(h * 0.032))},&H00FFFFFF,&H00FFFFFF,&H00121212,&HB40000CC,-1,0,0,0,100,100,0,0,3,9.0,0.0,7,28,28,26,1
Style: LiveBanner,{font_name},{max(24, int(h * 0.035))},&H0028EAFF,&H00FFFFFF,&H00101010,&HC8101420,-1,0,0,0,100,100,0,0,3,10.0,0.0,2,30,30,{int(h * 0.055)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if badge_text.strip():
        ev.append(f"Dialogue: 2,0:00:00.00,99:59:59.00,LiveBadge,,0,0,0,,  {_escape_ass(badge_text.strip())}  ")
    if banner_text.strip():
        ev.append(f"Dialogue: 3,0:00:00.00,99:59:59.00,LiveBanner,,0,0,0,,  {_escape_ass(banner_text.strip())}  ")
    ass_path.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
    return ass_path


def _http_input_flags(stream_url: str, headers: dict[str, str], is_live: bool) -> list[str]:
    args: list[str] = ["-fflags", "+genpts+discardcorrupt"]
    if not is_live:
        args = ["-re", *args]
    if stream_url.startswith(("http://", "https://")):
        ua = headers.get("User-Agent") or "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        args += [
            "-user_agent",
            ua,
            "-reconnect",
            "1",
            "-reconnect_streamed",
            "1",
            "-reconnect_delay_max",
            "5",
            "-rw_timeout",
            "15000000",
        ]
        extra_hdr_lines = []
        for k in ("Referer", "Origin", "Cookie", "Authorization"):
            if headers.get(k):
                extra_hdr_lines.append(f"{k}: {headers[k]}")
        if extra_hdr_lines:
            args += ["-headers", "\r\n".join(extra_hdr_lines) + "\r\n"]
        if ".m3u8" in stream_url.lower() and is_live:
            args += ["-live_start_index", "-2"]
    return args


def _build_live_filter_complex(
    req: StartLiveRequest,
    w: int,
    h: int,
    has_separate_audio: bool,
    has_source_audio: bool,
    logo_input_idx: Optional[int],
    ass_file: Optional[Path],
) -> tuple[str, str, str]:
    """
    Builds ultra-fast real-time filter_complex supporting:
    - Blurred-background 9:16 <-> 16:9 reframe (or crop_center / black_pad)
    - Source streamer watermark/ID blur (top_left, top_right, bottom_right, both_top)
    - Anti-duplicate Mirror Flip & Color Grading
    - Custom Brand Logo overlay + Unicode ASS Live Badge/Banner
    - Live Monitor Preview Frame splitter ([vjpg] @ 0.5 fps)
    """
    fc: list[str] = []
    v_cur = "[0:v:0]"

    # 1. Optional Blur over original streamer's logo / TikTok ID BEFORE framing/mirroring
    blur_boxes: list[tuple[str, str, str, str, str, str]] = []
    if req.blur_source_logo in ("top_left", "both_top"):
        blur_boxes.append(("iw*0.02", "ih*0.02", "iw*0.28", "ih*0.12", "W*0.02", "H*0.02"))
    if req.blur_source_logo in ("top_right", "both_top"):
        blur_boxes.append(("iw*0.70", "ih*0.02", "iw*0.28", "ih*0.12", "W*0.70", "H*0.02"))
    if req.blur_source_logo == "bottom_right":
        blur_boxes.append(("iw*0.70", "ih*0.84", "iw*0.28", "ih*0.13", "W*0.70", "H*0.84"))

    for idx, (bx, by, bw, bh, ox, oy) in enumerate(blur_boxes):
        fc.append(
            f"{v_cur}split=2[vb_base{idx}][vb_src{idx}];"
            f"[vb_src{idx}]crop={bw}:{bh}:{bx}:{by},boxblur=16:2[vb_patch{idx}];"
            f"[vb_base{idx}][vb_patch{idx}]overlay={ox}:{oy}[vb_out{idx}]"
        )
        v_cur = f"[vb_out{idx}]"

    # 2. Mirror Flip (Anti-Duplicate)
    if req.mirror_flip:
        fc.append(f"{v_cur}hflip[vmir]")
        v_cur = "[vmir]"

    # 3. Aspect Framing (Fast Broadcast Blur-Pad vs Crop-Center vs Black-Pad)
    if req.aspect_fill_mode == "crop_center":
        fc.append(f"{v_cur}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[vfrm]")
    elif req.aspect_fill_mode == "black_pad":
        fc.append(f"{v_cur}scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black[vfrm]")
    else:
        # Ultra-fast downscale-blur-upscale background fill (<1% CPU at 30fps!)
        bg_w, bg_h = max(64, (w // 12) // 2 * 2), max(64, (h // 12) // 2 * 2)
        fc.append(
            f"{v_cur}split=2[v_a][v_b];"
            f"[v_a]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},"
            f"boxblur=4:2,scale={w}:{h}:flags=bilinear,eq=brightness=-0.08[v_bg];"
            f"[v_b]scale={w}:{h}:force_original_aspect_ratio=decrease[v_fg];"
            f"[v_bg][v_fg]overlay=(W-w)/2:(H-h)/2[vfrm]"
        )
    v_cur = "[vfrm]"

    # 4. Live Color Preset
    color_map = {
        "vivid": "eq=saturation=1.22:contrast=1.06:brightness=0.01",
        "warm_film": "eq=saturation=1.10:contrast=1.04,colorbalance=rs=0.07:gs=0.02:bs=-0.06",
        "cool_cinema": "eq=saturation=1.10:contrast=1.06,colorbalance=rs=-0.05:bs=0.08",
        "bw_classic": "hue=s=0,eq=contrast=1.10",
    }
    if req.live_color_preset in color_map:
        fc.append(f"{v_cur}{color_map[req.live_color_preset]}[vcol]")
        v_cur = "[vcol]"

    # 5. Optional Brand Logo Overlay
    if logo_input_idx is not None:
        lw = max(48, int(w * 0.16))
        pos_expr = {
            "top_left": "24:24",
            "top_right": "W-w-24:24",
            "bottom_left": "24:H-h-36",
            "bottom_right": "W-w-24:H-h-36",
        }.get(req.live_logo_pos, "W-w-24:24")
        fc.append(
            f"[{logo_input_idx}:v]scale={lw}:-1,format=rgba[vlg];"
            f"{v_cur}[vlg]overlay={pos_expr}:eof_action=repeat:format=auto[vwm]"
        )
        v_cur = "[vwm]"

    # 6. Optional Live Badge & Bottom Banner via Unicode ASS
    if ass_file is not None:
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_FILE.exists()
            else f"ass={ass_file.name}"
        )
        fc.append(f"{v_cur}{ass_expr}[vass]")
        v_cur = "[vass]"

    # 7. Normalize FPS + Pixel Format & Split for Live Web Monitor Preview
    fc.append(
        f"{v_cur}fps={req.fps},format=yuv420p,split=2[vmain][vmon];"
        f"[vmon]fps=0.5,scale=480:-2[vjpg]"
    )

    # 8. Audio Path (handles split audio stream, mute/silent source, or volume gain cleanly)
    a_src = "[1:a:0]" if has_separate_audio else "[0:a:0]"
    if not has_source_audio or req.audio_vol <= 0.001:
        fc.append("anullsrc=channel_layout=stereo:sample_rate=44100[amain]")
    else:
        fc.append(f"{a_src}aresample=async=1:first_pts=0,volume={req.audio_vol:.2f}[amain]")

    return ";".join(fc), "[vmain]", "[amain]"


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

    async def start_stream(self, req: StartLiveRequest) -> LiveSessionStatus:
        enabled_dests = [d for d in req.destinations if d.enabled]
        if not enabled_dests:
            raise ValueError("Hãy tích chọn ít nhất 1 Nick phát trực tiếp (hoặc bấm nút Test Thử Luồng Live Trên Máy).")

        targets = [((d.nickname or d.platform), resolve_rtmp_target(d)) for d in enabled_dests]

        stream_id = f"live-{int(time.time())}-{uuid.uuid4().hex[:4]}"
        sdir = LIVE_DIR / stream_id
        sdir.mkdir(parents=True, exist_ok=True)

        playlist_file: Optional[Path] = None
        initial_live_info: Optional[LiveSourceInfo] = None
        playlist_has_audio = True

        if req.source_mode == "live_url_relay":
            max_h = 1080 if "1080" in req.resolution else 720
            initial_live_info = await asyncio.to_thread(
                probe_live_source, req.source_live_url, req.cookies_browser, max_h
            )
            src_label = f"📡 Tiếp sóng {initial_live_info.platform}: {initial_live_info.title[:55]}"
            vid_count = 1
            if req.title in ("Phát Trực Tiếp 24/7", ""):
                req.title = f"Tiếp sóng: {initial_live_info.title[:48]}"
        else:
            valid_videos: list[Path] = []
            for vp in req.video_paths:
                p = Path(vp).expanduser().resolve()
                if p.exists() and p.is_file():
                    valid_videos.append(p)
            if not valid_videos:
                raise ValueError("Không tìm thấy tệp video hợp lệ nào để phát trực tiếp.")

            first_info = await asyncio.to_thread(get_media_info, valid_videos[0])
            playlist_has_audio = bool(first_info.get("has_audio", True))

            concat_lines = []
            for vp in valid_videos:
                esc = str(vp).replace("'", "'\\''")
                concat_lines.append(f"file '{esc}'")
            playlist_file = sdir / "playlist.txt"
            playlist_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
            src_label = f"🎞️ Playlist {len(valid_videos)} video có sẵn"
            vid_count = len(valid_videos)

        status = LiveSessionStatus(
            stream_id=stream_id,
            title=req.title,
            source_mode=req.source_mode,
            source_label=src_label,
            status="starting",
            started_at=time.time(),
            video_count=vid_count,
            active_platforms=[p.upper() for p, _ in targets],
            monitor_url=f"/api/live/{stream_id}/monitor.jpg",
            recent_logs=[f"Khởi tạo {src_label} → Phát sang: {', '.join(p.upper() for p, _ in targets)}"],
        )
        self.sessions[stream_id] = status
        self._procs[stream_id] = []
        self._stop_flags[stream_id] = False

        asyncio.create_task(self._supervise(stream_id, sdir, playlist_file, playlist_has_audio, initial_live_info, targets, req))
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
            s.recent_logs = (s.recent_logs + ["⏹️ Đã dừng phát trực tiếp theo yêu cầu người dùng."])[-12:]
        return s

    async def _supervise(
        self,
        stream_id: str,
        sdir: Path,
        playlist_file: Optional[Path],
        playlist_has_audio: bool,
        initial_live_info: Optional[LiveSourceInfo],
        targets: list[tuple[str, str]],
        req: StartLiveRequest,
    ) -> None:
        ffmpeg, _ = ensure_ffmpeg()
        session = self.sessions[stream_id]
        w, h = _target_size(req.resolution)
        gop = req.fps * 2
        ass_file = _write_live_overlay_ass(sdir / "live_overlay.ass", w, h, req.overlay_live_badge, req.bottom_banner_text)
        monitor_jpg = sdir / "monitor.jpg"
        rec_ts = sdir / "recorded_live.ts"

        logo_path: Optional[Path] = None
        if req.live_logo_path.strip():
            cand = Path(req.live_logo_path.strip()).expanduser().resolve()
            if cand.exists():
                logo_path = cand

        use_hw = ffmpeg_has_encoder("h264_videotoolbox")
        cycle = 0

        while not self._stop_flags.get(stream_id, False):
            cycle += 1
            try:
                input_args: list[str] = []
                next_idx = 0
                has_sep_audio = False
                has_src_audio = playlist_has_audio

                if req.source_mode == "live_url_relay":
                    # Refresh live manifest URL on reconnect cycles so rotated CDN tokens never break 24/7 relay!
                    if cycle == 1 and initial_live_info is not None:
                        linfo = initial_live_info
                    else:
                        max_h = 1080 if "1080" in req.resolution else 720
                        linfo = await asyncio.to_thread(
                            probe_live_source, req.source_live_url, req.cookies_browser, max_h
                        )
                    has_src_audio = linfo.has_audio
                    session.recent_logs = (
                        session.recent_logs + [f"🔗 Đã bắt sóng nguồn {linfo.platform}: {linfo.title[:50]} ({linfo.resolution_hint})"]
                    )[-12:]

                    input_args += _http_input_flags(linfo.video_stream_url, linfo.http_headers, linfo.is_live)
                    input_args += ["-i", linfo.video_stream_url]
                    next_idx = 1

                    if linfo.audio_stream_url:
                        input_args += _http_input_flags(linfo.audio_stream_url, linfo.http_headers, linfo.is_live)
                        input_args += ["-i", linfo.audio_stream_url]
                        has_sep_audio = True
                        next_idx = 2
                else:
                    assert playlist_file is not None
                    loop_args = ["-stream_loop", "-1"] if req.loop_forever else []
                    input_args += ["-re", *loop_args, "-f", "concat", "-safe", "0", "-i", str(playlist_file)]
                    next_idx = 1

                logo_idx: Optional[int] = None
                if logo_path is not None:
                    logo_idx = next_idx
                    input_args += ["-i", str(logo_path)]
                    next_idx += 1

                fc_str, v_map, a_map = _build_live_filter_complex(
                    req, w, h, has_sep_audio, has_src_audio, logo_idx, ass_file
                )

                # Build single-encode multi-destination FFmpeg tee string!
                tee_branches: list[str] = []
                for _, rtmp_url in targets:
                    fmt = "mpegts" if rtmp_url.startswith("udp://") else "flv"
                    # Escape special tee characters in URL if any (':' is preserved in rtmp:// when not inside options)
                    esc_url = rtmp_url.replace("|", "\\|")
                    tee_branches.append(f"[f={fmt}:onfail=ignore]{esc_url}")

                if req.record_copy:
                    tee_branches.append(f"[f=mpegts:onfail=ignore]{rec_ts}")

                v_enc_args = [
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
                ]

                cmd = [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    *input_args,
                    "-filter_complex",
                    fc_str,
                    "-map",
                    v_map,
                    "-map",
                    a_map,
                    *v_enc_args,
                    "-flags",
                    "+global_header",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    "-f",
                    "tee",
                    "|".join(tee_branches),
                    "-map",
                    "[vjpg]",
                    "-update",
                    "1",
                    "-q:v",
                    "5",
                    str(monitor_jpg),
                ]

                p = subprocess.Popen(
                    cmd,
                    cwd=str(sdir),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                self._procs[stream_id] = [p]
                session.status = "live"

                def _read_telemetry() -> int:
                    assert p.stderr is not None
                    for line in p.stderr:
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
                        elif "Non-monotonous" not in ln and "Last message repeated" not in ln:
                            session.recent_logs = (session.recent_logs + [ln])[-12:]
                    return p.wait()

                ret_code = await asyncio.to_thread(_read_telemetry)
                try:
                    p.terminate()
                except Exception:
                    pass

                if self._stop_flags.get(stream_id, False):
                    session.status = "stopped"
                    break

                if req.source_mode == "playlist_files" and not req.loop_forever and ret_code == 0:
                    session.status = "stopped"
                    session.recent_logs = (session.recent_logs + ["✅ Đã phát hết danh sách video."])[-12:]
                    break

                if req.auto_reconnect:
                    session.reconnect_count += 1
                    session.status = "reconnecting"
                    session.recent_logs = (
                        session.recent_logs
                        + [f"⚠️ Luồng gián đoạn (mã {ret_code}), đang tự lấy lại sóng & nối lại lần #{session.reconnect_count} sau 3s..."]
                    )[-12:]
                    await asyncio.sleep(3.0)
                else:
                    session.status = "failed"
                    session.error = f"Luồng phát kết thúc với mã {ret_code}. Kiểm tra lại link nguồn hoặc Stream Key."
                    break
            except Exception as exc:
                if self._stop_flags.get(stream_id, False):
                    session.status = "stopped"
                    break
                if req.auto_reconnect and session.reconnect_count < 8:
                    session.reconnect_count += 1
                    session.status = "reconnecting"
                    session.recent_logs = (
                        session.recent_logs + [f"⚠️ Đang thử nối lại nguồn Live ({exc})..."]
                    )[-12:]
                    await asyncio.sleep(4.0)
                    continue
                session.status = "failed"
                session.error = str(exc)
                break

        # If record_copy was enabled and recorded_live.ts has data, convert/mux cleanly into Output_Files!
        if req.record_copy and rec_ts.exists() and rec_ts.stat().st_size > 32768:
            try:
                mp4_tmp = sdir / "recorded_live.mp4"
                await asyncio.to_thread(ensure_universal_h264_mp4, rec_ts, mp4_tmp)
                saved = await asyncio.to_thread(save_to_output_folder, mp4_tmp, "downloads", f"BanGhiLive_{req.title[:40]}")
                session.recorded_mp4_path = str(saved)
                session.recent_logs = (session.recent_logs + [f"💾 Đã lưu bản ghi Live MP4 vào kho: {saved.name}"])[-12:]
            except Exception:
                pass


livestream_manager = LiveStreamManager()
