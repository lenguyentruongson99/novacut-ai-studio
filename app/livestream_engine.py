from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import time
from typing import Any, Literal, Optional
import urllib.parse
import uuid

from pydantic import BaseModel, Field
import yt_dlp

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .frame_designer import ass_font_name
from .media_utils import ensure_universal_h264_mp4, ffconcat_entry, ffmpeg_has_encoder, get_media_info
from .storage_manager import save_to_output_folder

LIVE_DIR = WORKSPACE_DIR / "livestreams"
LIVE_DIR.mkdir(parents=True, exist_ok=True)
LIVE_ACCOUNTS_FILE = WORKSPACE_DIR / "live_accounts.json"
LIVE_COOKIES_FILE = WORKSPACE_DIR / "live_cookies.txt"

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"

CookieSourceType = Literal[
    "none",
    "coccoc",
    "cookies_file",
    "chrome",
    "safari",
    "brave",
    "edge",
    "firefox",
]

DEFAULT_INGEST_URLS = {
    "youtube": "rtmp://a.rtmp.youtube.com/live2",
    "youtube_rtmps": "rtmps://a.rtmps.youtube.com:443/live2",
    "facebook": "rtmps://live-api-s.facebook.com:443/rtmp",
    "telegram": "rtmps://dc4-1.rtmp.t.me/s",
    "tiktok": "",
    "custom": "",
}


def _browser_dirs() -> dict[str, Path]:
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        roaming = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
        return {
            "coccoc": local / "CocCoc/Browser/User Data",
            "chrome": local / "Google/Chrome/User Data",
            "brave": local / "BraveSoftware/Brave-Browser/User Data",
            "edge": local / "Microsoft/Edge/User Data",
            "firefox": roaming / "Mozilla/Firefox/Profiles",
        }
    if sys.platform == "darwin":
        root = home / "Library/Application Support"
        return {
            "coccoc": root / "CocCoc/Browser",
            "safari": home / "Library/Cookies",
            "chrome": root / "Google/Chrome",
            "brave": root / "BraveSoftware/Brave-Browser",
            "edge": root / "Microsoft Edge",
            "firefox": root / "Firefox/Profiles",
        }
    root = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    return {
        "chrome": root / "google-chrome",
        "brave": root / "BraveSoftware/Brave-Browser",
        "edge": root / "microsoft-edge",
        "firefox": home / ".mozilla/firefox",
    }


def get_live_cookies_status() -> dict[str, Any]:
    has_file = LIVE_COOKIES_FILE.exists() and LIVE_COOKIES_FILE.stat().st_size > 24
    size_kb = round(LIVE_COOKIES_FILE.stat().st_size / 1024.0, 1) if has_file else 0.0
    browsers = [name for name, path in _browser_dirs().items() if path.is_dir()]
    return {
        "has_cookies_file": has_file,
        "cookies_file_kb": size_kb,
        "cookies_file_path": str(LIVE_COOKIES_FILE),
        "detected_browsers": browsers,
    }


def save_live_cookies_text(raw_text: str) -> dict[str, Any]:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        if LIVE_COOKIES_FILE.exists():
            LIVE_COOKIES_FILE.unlink(missing_ok=True)
        return get_live_cookies_status()
    if not cleaned.startswith("# Netscape HTTP Cookie File") and not cleaned.startswith("# HTTP Cookie File"):
        cleaned = "# Netscape HTTP Cookie File\n" + cleaned
    LIVE_COOKIES_FILE.write_text(cleaned + "\n", encoding="utf-8")
    return get_live_cookies_status()


def _apply_live_cookies_to_ydl(ydl_opts: dict[str, Any], cookies_browser: CookieSourceType) -> None:
    if not cookies_browser or cookies_browser == "none":
        return
    has_file = LIVE_COOKIES_FILE.exists() and LIVE_COOKIES_FILE.stat().st_size > 24
    if cookies_browser == "cookies_file":
        if has_file:
            ydl_opts["cookiefile"] = str(LIVE_COOKIES_FILE)
        return
    if cookies_browser == "coccoc":
        coccoc = _browser_dirs().get("coccoc")
        if coccoc and coccoc.is_dir():
            ydl_opts["cookiesfrombrowser"] = ("chrome", str(coccoc))
        elif has_file:
            ydl_opts["cookiefile"] = str(LIVE_COOKIES_FILE)
        return
    if cookies_browser == "chrome" and sys.platform == "darwin":
        browsers = _browser_dirs()
        if not browsers["chrome"].is_dir() and browsers["coccoc"].is_dir():
            ydl_opts["cookiesfrombrowser"] = ("chrome", str(browsers["coccoc"]))
            return
    ydl_opts["cookiesfrombrowser"] = (cookies_browser,)


def normalize_server_and_key(platform: str, server_url: str, stream_key: str) -> tuple[str, str]:
    """
    Normalizes common user copy-paste quirks across Facebook, YouTube, TikTok, and Telegram:
    - Upgrades deprecated plain port-80 Facebook RTMP to encrypted port-443 RTMPS (`rtmps://live-api-s.facebook.com:443/rtmp`).
    - Splits full combined RTMP/RTMPS URLs if pasted into either `stream_key` or `server_url`.
    - Strips trailing slashes and invisible whitespace/newlines.
    """
    plat = (platform or "custom").strip().lower()
    srv = re.sub(r"\s+", "", (server_url or "").strip()).rstrip("/")
    key = re.sub(r"\s+", "", (stream_key or "").strip())

    # If user pasted a full rtmp(s):// URL into stream_key
    if key.startswith(("rtmp://", "rtmps://", "udp://", "tcp://")):
        if not srv:
            if "/rtmp/" in key:
                base, tail = key.split("/rtmp/", 1)
                srv, key = f"{base}/rtmp", tail
            elif "/live2/" in key:
                base, tail = key.split("/live2/", 1)
                srv, key = f"{base}/live2", tail
            else:
                parts = key.rsplit("/", 1)
                if len(parts) == 2 and parts[0].count("/") >= 2:
                    srv, key = parts[0], parts[1]

    if not srv and plat in ("youtube", "facebook", "telegram"):
        srv = DEFAULT_INGEST_URLS[plat]

    # Meta deprecated unencrypted port-80 RTMP; auto-upgrade to RTMPS 443
    if plat == "facebook" or "live-api-s.facebook.com" in srv.lower() or "live-api.facebook.com" in srv.lower():
        if srv.lower().startswith("rtmp://"):
            srv = re.sub(r"^rtmp://", "rtmps://", srv, flags=re.IGNORECASE)
            srv = srv.replace(":80/", ":443/")
            if ":443" not in srv:
                srv = srv.replace("facebook.com/", "facebook.com:443/")
        if not srv:
            srv = DEFAULT_INGEST_URLS["facebook"]

    key = key.lstrip("/")
    return srv, key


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
    acc.server_url, acc.stream_key = normalize_server_and_key(acc.platform, acc.server_url, acc.stream_key)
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


class TestLiveDestinationRequest(BaseModel):
    nickname: str = ""
    platform: Literal["youtube", "facebook", "tiktok", "telegram", "custom"] = "facebook"
    server_url: str = ""
    stream_key: str = ""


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
    resolution: Literal["auto_per_platform", "1080p", "720p", "9:16_1080p", "9:16_720p"] = "auto_per_platform"
    encoder_mode: Literal["auto_hw", "x264_cpu"] = "auto_hw"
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
    destination_statuses: dict[str, str] = Field(default_factory=dict)
    encoder_used: str = ""
    aspect_summary: str = ""
    current_fps: str = ""
    current_bitrate: str = ""
    reconnect_count: int = 0
    monitor_url: Optional[str] = None
    recorded_mp4_path: Optional[str] = None
    recent_logs: list[str] = Field(default_factory=list)
    error: Optional[str] = None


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


def _preresolve_short_live_url(url: str) -> str:
    """Expands vt.tiktok.com, vm.tiktok.com, fb.watch, and facebook.com/share/... short links cleanly."""
    low = url.lower()
    if not any(k in low for k in ("vt.tiktok.com", "vm.tiktok.com", "fb.watch", "facebook.com/share/")):
        return url
    try:
        from curl_cffi import requests as creq

        resp = creq.get(
            url,
            impersonate="chrome",
            headers={"Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8"},
            timeout=10,
            allow_redirects=True,
        )
        if resp.url and str(resp.url).startswith("http"):
            return str(resp.url)
    except Exception:
        pass
    return url


def _extract_tiktok_stream_from_json_obj(obj: Any) -> tuple[str, str, Optional[int]]:
    """
    Walks TikTok SIGI_STATE / __UNIVERSAL_DATA_FOR_REHYDRATION__ JSON to find:
    (stream_url, streamer_name, room_status)
    where room_status == 2 means LIVE and 4 means OFFLINE.
    """
    found_url = ""
    streamer = ""
    room_status: Optional[int] = None

    def _walk(node: Any) -> None:
        nonlocal found_url, streamer, room_status
        if found_url and streamer:
            return
        if isinstance(node, dict):
            if "liveRoom" in node and isinstance(node["liveRoom"], dict):
                lr = node["liveRoom"]
                if isinstance(lr.get("status"), int):
                    room_status = lr["status"]
                sd = ((lr.get("streamData") or {}).get("pull_data") or {}).get("stream_data")
                if isinstance(sd, str) and sd.strip().startswith("{"):
                    try:
                        sd_obj = json.loads(sd)
                        d_map = sd_obj.get("data") or {}
                        for qk in ("origin", "uhd", "hd", "sd", "ld", "ao"):
                            main_q = (d_map.get(qk) or {}).get("main") or {}
                            cand = main_q.get("hls") or main_q.get("flv") or ""
                            if cand:
                                found_url = str(cand)
                                break
                    except Exception:
                        pass
                su = lr.get("streamUrl") or lr.get("stream_url") or {}
                if not found_url and isinstance(su, dict):
                    found_url = (
                        su.get("hls_pull_url")
                        or (su.get("flv_pull_url") or {}).get("FULL_HD1")
                        or (su.get("flv_pull_url") or {}).get("HD1")
                        or (su.get("flv_pull_url") or {}).get("SD1")
                        or ""
                    )
            if not streamer and isinstance(node.get("user"), dict):
                u = node["user"]
                streamer = str(u.get("nickname") or u.get("uniqueId") or "")
            for v in node.values():
                if isinstance(v, (dict, list)):
                    _walk(v)
        elif isinstance(node, list):
            for item in node[:30]:
                if isinstance(item, (dict, list)):
                    _walk(item)

    _walk(obj)
    return found_url, streamer, room_status


def _scrape_tiktok_or_web_live_fallback(url: str) -> Optional[LiveSourceInfo]:
    """
    Fallback resolver using curl_cffi Chrome TLS impersonation for TikTok Live rooms (2026 SIGI/Rehydration + Webcast API),
    public Facebook Live pages, and custom livestream web pages embedding .m3u8 / .flv URLs.
    """
    try:
        from curl_cffi import requests as creq
    except Exception:
        return None

    headers = {
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": url,
    }
    try:
        resp = creq.get(url, impersonate="chrome", headers=headers, timeout=15, allow_redirects=True)
    except Exception:
        return None
    html = resp.text or ""
    final_url = str(resp.url or url)
    plat = _detect_live_platform_label(final_url)

    title_m = re.search(r"<title[^>]*>([^<]+)</title>", html, re.IGNORECASE)
    page_title = title_m.group(1).strip() if title_m else f"Luồng {plat}"

    # 1. TikTok Live Room (Rehydration JSON / SIGI_STATE / Webcast API / Direct pull_url)
    if "tiktok.com" in final_url.lower():
        raw_stream = ""
        streamer_name = ""
        room_status: Optional[int] = None

        for script_id in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE"):
            sm = re.search(
                rf'<script[^>]+id="{script_id}"[^>]*>(\{{.*?\}})</script>',
                html,
                re.DOTALL,
            )
            if sm:
                try:
                    j_obj = json.loads(sm.group(1))
                    s_u, st_n, r_st = _extract_tiktok_stream_from_json_obj(j_obj)
                    if s_u:
                        raw_stream = s_u
                    if st_n:
                        streamer_name = st_n
                    if r_st is not None:
                        room_status = r_st
                except Exception:
                    pass

        if not raw_stream:
            hls_m = re.search(r'"hls_pull_url"\s*:\s*"([^"]+)"', html)
            flv_m = re.search(r'"(?:FULL_HD1|HD1|SD2|SD1)"\s*:\s*"(https?:[^"]+\.flv[^"]*)"', html)
            if hls_m:
                raw_stream = hls_m.group(1).encode("utf-8").decode("unicode_escape")
            elif flv_m:
                raw_stream = flv_m.group(1).encode("utf-8").decode("unicode_escape")
            else:
                room_m = re.search(r'"roomId"\s*:\s*"(\d+)"', html) or re.search(r"room_id=(\d+)", html)
                if room_m:
                    rid = room_m.group(1)
                    api_u = f"https://webcast.tiktok.com/webcast/room/info/?aid=1988&room_id={rid}"
                    try:
                        r_api = creq.get(api_u, impersonate="chrome", timeout=12).json()
                        data_obj = r_api.get("data") or {}
                        if isinstance(data_obj.get("status"), int):
                            room_status = data_obj["status"]
                        surl = data_obj.get("stream_url") or {}
                        raw_stream = (
                            surl.get("hls_pull_url")
                            or (surl.get("flv_pull_url") or {}).get("FULL_HD1")
                            or (surl.get("flv_pull_url") or {}).get("HD1")
                            or (surl.get("flv_pull_url") or {}).get("SD1")
                            or ""
                        )
                    except Exception:
                        pass

        if raw_stream:
            return LiveSourceInfo(
                url=url,
                platform="TikTok Live",
                title=page_title.replace(" | TikTok", ""),
                streamer=streamer_name,
                is_live=True,
                video_stream_url=raw_stream,
                http_headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"},
                protocol="m3u8" if ".m3u8" in raw_stream else "flv",
            )
        if room_status == 4:
            raise ValueError("Kênh TikTok này hiện đã kết thúc phiên phát trực tiếp (Offline).")

    # 2. Public Facebook Live / Watch HTML fallback (`playable_url_quality_hd` / `.m3u8`)
    if "facebook.com" in final_url.lower() or "fb.watch" in final_url.lower():
        for fb_key in ("playable_url_quality_hd", "hd_src_no_ratelimit", "hd_src", "playable_url", "sd_src"):
            fm = re.search(rf'"{fb_key}"\s*:\s*"(https?:[^"]+)"', html)
            if fm:
                fb_u = fm.group(1).replace("\\/", "/").encode("utf-8").decode("unicode_escape")
                return LiveSourceInfo(
                    url=url,
                    platform="Facebook Live",
                    title=page_title[:90],
                    is_live=".m3u8" in fb_u.lower() or "live" in final_url.lower(),
                    video_stream_url=fb_u,
                    http_headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.facebook.com/"},
                    protocol="m3u8" if ".m3u8" in fb_u.lower() else "https",
                )

    # 3. Generic .m3u8 / .flv stream embedded in HTML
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
    raw_input = (url or "").strip()
    if not raw_input:
        raise ValueError("Vui lòng dán đường dẫn Livestream đang phát (Facebook, TikTok, YouTube, Web...).")

    clean_url = _preresolve_short_live_url(raw_input)

    # Layer 1: Direct RTMP / HLS / FLV / UDP / SRT stream URL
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

    # Layer 2: yt-dlp with Chrome TLS Impersonation + Smart Cookie Fallback
    cookie_attempts: list[CookieSourceType] = [cookies_browser]
    if cookies_browser != "cookies_file" and LIVE_COOKIES_FILE.exists() and LIVE_COOKIES_FILE.stat().st_size > 24:
        cookie_attempts.append("cookies_file")
    if cookies_browser != "none":
        cookie_attempts.append("none")

    last_err = ""
    for c_mode in cookie_attempts:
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
        _apply_live_cookies_to_ydl(ydl_opts, c_mode)

        if "youtube.com" not in lower and "youtu.be" not in lower:
            try:
                from yt_dlp.networking.impersonate import ImpersonateTarget

                ydl_opts["impersonate"] = ImpersonateTarget.from_str("chrome")
            except Exception:
                pass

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
            continue

    # Layer 2B: Open-Source Streamlink Engine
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

    # Layer 3: TikTok Live 2026 Rehydration/Webcast & Facebook/Generic Web HTML Scraper Fallback
    scraped = _scrape_tiktok_or_web_live_fallback(clean_url)
    if scraped and scraped.video_stream_url:
        return scraped

    hint = ""
    if any(k in lower for k in ("facebook.com", "fb.watch", "tiktok.com")):
        hint = (
            " (Mẹo: Với Live Facebook cá nhân/nhóm kín hoặc TikTok giới hạn đăng nhập, hãy chọn Cookie = '🧭 Safari' "
            "hoặc nạp tệp '📄 cookies.txt' ngay bên dưới ô link rồi bấm Kiểm tra lại!)"
        )
    raise ValueError(f"Không lấy được luồng Livestream từ link này: {last_err or 'Phiên live đã kết thúc hoặc bị khoá.'}{hint}")


def resolve_rtmp_target(dest: LiveDestination) -> str:
    if dest.platform == "test_local":
        return "udp://127.0.0.1:19999?pkt_size=1316"
    srv, key = normalize_server_and_key(dest.platform, dest.server_url, dest.stream_key)
    if key.startswith(("rtmp://", "rtmps://", "udp://", "tcp://")):
        return key
    if not srv:
        raise ValueError(
            f"Thiếu RTMP Server URL cho nick/nền tảng {dest.nickname or dest.platform} "
            "(TikTok Live cần dán đủ cả 2 ô: Server URL dạng rtmp://push-... và Stream Key)."
        )
    if not key:
        if srv.startswith(("udp://", "tcp://", "srt://")):
            return srv
        if srv.startswith(("rtmp://", "rtmps://", "flv:")):
            # Only allow bare RTMP URL if it visibly carries a path key beyond /rtmp or /live2
            parsed = urllib.parse.urlparse(srv)
            segs = [s for s in (parsed.path or "").split("/") if s]
            if len(segs) >= 2:
                return srv
        raise ValueError(f"Thiếu Mã Khoá Luồng (Stream Key) cho nick {dest.nickname or dest.platform}.")
    return f"{srv}/{key}"


def _platform_key_rejection_hint(platform: str) -> str:
    if platform == "facebook":
        return (
            "Máy chủ Facebook Live (RTMPS 443) đã thông mạng nhưng từ chối Stream Key này. "
            "Hãy mở Facebook Live Producer → chọn 'Phần mềm phát trực tiếp' → bật 'Khóa luồng cố định' và copy lại đúng mã FB-..."
        )
    if platform == "youtube":
        return (
            "Máy chủ YouTube Live đã thông mạng nhưng từ chối Stream Key này. "
            "Hãy mở YouTube Studio → Phát trực tiếp (Go Live) để kích hoạt phòng phát và copy lại đúng Mã sự kiện trực tiếp."
        )
    if platform == "tiktok":
        return (
            "Máy chủ TikTok Live đã thông mạng nhưng từ chối Stream Key này. "
            "Lưu ý: Mã RTMP của TikTok tự đổi mới mỗi lần mở phiên — hãy bấm Tạo lại mã trong TikTok Live Producer / Live Studio rồi dán lại cả Server URL + Stream Key."
        )
    return "Máy chủ RTMP đã thông mạng nhưng từ chối Mã Khoá Luồng (Stream Key không đúng hoặc phiên Live chưa mở)."


def _check_tcp_tls_socket(rtmp_url: str, timeout_sec: float = 3.5) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse(rtmp_url)
    scheme = (parsed.scheme or "").lower()
    host = parsed.hostname or ""
    if not host:
        return False, "URL máy chủ RTMP không hợp lệ (thiếu tên miền máy chủ)."
    port = parsed.port or (443 if scheme == "rtmps" else 1935)
    try:
        raw_sock = socket.create_connection((host, port), timeout=timeout_sec)
        if scheme == "rtmps":
            ctx = ssl.create_default_context()
            with ctx.wrap_socket(raw_sock, server_hostname=host):
                pass
        else:
            raw_sock.close()
        return True, f"{host}:{port}"
    except Exception as exc:
        return False, f"Không kết nối được tới {host}:{port} ({exc})"


def test_rtmp_destination(req: TestLiveDestinationRequest) -> dict[str, Any]:
    """
    2-stage pre-flight RTMP/RTMPS verifier for Facebook, YouTube, TikTok, Telegram & Custom RTMP:
    1. Checks DNS + TCP/TLS socket reachability (auto-switching YouTube port 1935 -> RTMPS 443 if firewall blocks 1935!).
    2. Pushes a 1.1s silent black H.264+AAC handshake probe via FFmpeg to verify whether the Stream Key is accepted live.
    """
    srv, key = normalize_server_and_key(req.platform, req.server_url, req.stream_key)
    dest = LiveDestination(nickname=req.nickname or req.platform.upper(), platform=req.platform, server_url=srv, stream_key=key)
    target_url = resolve_rtmp_target(dest)

    tcp_ok, tcp_detail = _check_tcp_tls_socket(target_url, timeout_sec=3.5)
    upgraded_yt_rtmps = False
    if not tcp_ok and req.platform == "youtube" and target_url.startswith("rtmp://a.rtmp.youtube.com"):
        alt_srv = DEFAULT_INGEST_URLS["youtube_rtmps"]
        alt_url = f"{alt_srv}/{key}"
        alt_ok, alt_detail = _check_tcp_tls_socket(alt_url, timeout_sec=3.5)
        if alt_ok:
            tcp_ok, tcp_detail = True, alt_detail
            srv, target_url = alt_srv, alt_url
            upgraded_yt_rtmps = True

    if not tcp_ok:
        return {
            "ok": False,
            "tcp_ok": False,
            "stage": "network_unreachable",
            "normalized_server_url": srv,
            "message": f"❌ Lỗi mạng / Tường lửa: {tcp_detail}. Kiểm tra lại kết nối mạng hoặc địa chỉ RTMP Server URL.",
        }

    ffmpeg, _ = ensure_ffmpeg()
    probe_cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=640x360:r=15:d=1.1",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t",
        "1.1",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        "600k",
        "-g",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-f",
        "flv",
        target_url,
    ]
    try:
        pr = subprocess.run(probe_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=9)
        if pr.returncode == 0:
            extra = " (Đã tự chuyển sang cổng bảo mật RTMPS 443 vượt tường lửa)" if upgraded_yt_rtmps else ""
            return {
                "ok": True,
                "tcp_ok": True,
                "stage": "stream_accepted",
                "normalized_server_url": srv,
                "message": f"✅ Kết nối {tcp_detail} thông suốt & Mã Stream Key hợp lệ!{extra} Sẵn sàng bấm Phát Trực Tiếp ngay!",
            }
        err_tail = (pr.stderr or "").strip().splitlines()[-1] if (pr.stderr or "").strip() else "Rejected"
        return {
            "ok": False,
            "tcp_ok": True,
            "stage": "key_rejected",
            "normalized_server_url": srv,
            "raw_error": err_tail[:180],
            "message": f"⚠️ { _platform_key_rejection_hint(req.platform) }",
        }
    except subprocess.TimeoutExpired:
        # If FFmpeg stayed connected streaming for >9s without rejection, handshake succeeded!
        return {
            "ok": True,
            "tcp_ok": True,
            "stage": "stream_accepted",
            "normalized_server_url": srv,
            "message": f"✅ Máy chủ {tcp_detail} đã mở kết nối nhận luồng thành công!",
        }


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
        srv, skey = normalize_server_and_key("facebook", "", full_rtmps)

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


def _is_portrait_destination(dest: LiveDestination) -> bool:
    if dest.platform == "tiktok":
        return True
    nick_low = (dest.nickname or "").lower()
    return any(tag in nick_low for tag in ("9:16", "dọc", "shorts", "reels", "tiktok"))


def _escape_ass(t: str) -> str:
    cleaned = t.replace("🔴", "●").replace("✨", "★").replace("🔥", "★")
    return cleaned.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _write_live_overlay_ass(ass_path: Path, w: int, h: int, badge_text: str, banner_text: str) -> Optional[Path]:
    if not badge_text.strip() and not banner_text.strip():
        return None
    font_name = ass_font_name()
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


def _append_canvas_branch(
    fc: list[str],
    v_in: str,
    tag: str,
    w: int,
    h: int,
    req: StartLiveRequest,
    logo_label: Optional[str],
    ass_file: Optional[Path],
    with_monitor: bool,
) -> str:
    """Appends framing (blur_pad / crop_center / black_pad) + color + logo + ASS + FPS normalization for one canvas."""
    v_cur = v_in
    if req.aspect_fill_mode == "crop_center":
        fc.append(f"{v_cur}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[vfrm_{tag}]")
    elif req.aspect_fill_mode == "black_pad":
        fc.append(f"{v_cur}scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black[vfrm_{tag}]")
    else:
        bg_w, bg_h = max(64, (w // 12) // 2 * 2), max(64, (h // 12) // 2 * 2)
        fc.append(
            f"{v_cur}split=2[va_{tag}][vb_{tag}];"
            f"[va_{tag}]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},"
            f"boxblur=4:2,scale={w}:{h}:flags=bilinear,eq=brightness=-0.08[vbg_{tag}];"
            f"[vb_{tag}]scale={w}:{h}:force_original_aspect_ratio=decrease[vfg_{tag}];"
            f"[vbg_{tag}][vfg_{tag}]overlay=(W-w)/2:(H-h)/2[vfrm_{tag}]"
        )
    v_cur = f"[vfrm_{tag}]"

    color_map = {
        "vivid": "eq=saturation=1.22:contrast=1.06:brightness=0.01",
        "warm_film": "eq=saturation=1.10:contrast=1.04,colorbalance=rs=0.07:gs=0.02:bs=-0.06",
        "cool_cinema": "eq=saturation=1.10:contrast=1.06,colorbalance=rs=-0.05:bs=0.08",
        "bw_classic": "hue=s=0,eq=contrast=1.10",
    }
    if req.live_color_preset in color_map:
        fc.append(f"{v_cur}{color_map[req.live_color_preset]}[vcol_{tag}]")
        v_cur = f"[vcol_{tag}]"

    if logo_label is not None:
        lw = max(48, int(w * 0.16))
        pos_expr = {
            "top_left": "24:24",
            "top_right": "W-w-24:24",
            "bottom_left": "24:H-h-36",
            "bottom_right": "W-w-24:H-h-36",
        }.get(req.live_logo_pos, "W-w-24:24")
        fc.append(
            f"{logo_label}scale={lw}:-1,format=rgba[vlg_{tag}];"
            f"{v_cur}[vlg_{tag}]overlay={pos_expr}:eof_action=repeat:format=auto[vwm_{tag}]"
        )
        v_cur = f"[vwm_{tag}]"

    if ass_file is not None:
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_FILE.exists()
            else f"ass={ass_file.name}"
        )
        fc.append(f"{v_cur}{ass_expr}[vass_{tag}]")
        v_cur = f"[vass_{tag}]"

    out_lbl = f"[vout_{tag}]"
    if with_monitor:
        fc.append(
            f"{v_cur}setsar=1,fps={req.fps},format=yuv420p,split=2{out_lbl}[vmon];"
            f"[vmon]fps=0.5:round=up:eof_action=pass,scale=480:-2[vjpg]"
        )
    else:
        fc.append(f"{v_cur}setsar=1,fps={req.fps},format=yuv420p{out_lbl}")
    return out_lbl


def _build_live_filter_complex(
    req: StartLiveRequest,
    canvases: list[tuple[str, int, int, Optional[Path]]],
    has_separate_audio: bool,
    has_source_audio: bool,
    logo_input_idx: Optional[int],
) -> tuple[str, list[tuple[str, str, str]]]:
    """
    Builds single-canvas OR dual-canvas (simultaneous 16:9 YT/FB + 9:16 TikTok!) filter_complex.
    Returns (filter_complex_str, [(tag, v_label, a_label), ...]).
    """
    fc: list[str] = []
    v_cur = "[0:v:0]"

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
            f"[vb_src{idx}]crop={bw}:{bh}:{bx}:{by},boxblur='min(16,min(w,h)/2)':2:'min(16,min(cw,ch)/2)':2[vb_patch{idx}];"
            f"[vb_base{idx}][vb_patch{idx}]overlay={ox}:{oy}[vb_out{idx}]"
        )
        v_cur = f"[vb_out{idx}]"

    if req.mirror_flip:
        fc.append(f"{v_cur}hflip[vmir]")
        v_cur = "[vmir]"

    n_canv = len(canvases)
    if n_canv > 1:
        v_splits = "".join(f"[vpre_{c[0]}]" for c in canvases)
        fc.append(f"{v_cur}split={n_canv}{v_splits}")
    logo_labels: list[Optional[str]] = [None] * n_canv
    if logo_input_idx is not None:
        if n_canv == 1:
            logo_labels = [f"[{logo_input_idx}:v]"]
        else:
            lg_splits = "".join(f"[lgsrc_{c[0]}]" for c in canvases)
            fc.append(f"[{logo_input_idx}:v]split={n_canv}{lg_splits}")
            logo_labels = [f"[lgsrc_{c[0]}]" for c in canvases]

    a_src = "[1:a:0]" if has_separate_audio else "[0:a:0]"
    if not has_source_audio or req.audio_vol <= 0.001:
        fc.append("anullsrc=channel_layout=stereo:sample_rate=44100[abase]")
    else:
        fc.append(f"{a_src}aresample=44100:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={req.audio_vol:.2f}[abase]")

    if n_canv == 1:
        a_labels = ["[abase]"]
    else:
        a_splits = "".join(f"[aout_{c[0]}]" for c in canvases)
        fc.append(f"[abase]asplit={n_canv}{a_splits}")
        a_labels = [f"[aout_{c[0]}]" for c in canvases]

    branch_maps: list[tuple[str, str, str]] = []
    for idx, (tag, cw, ch, ass_f) in enumerate(canvases):
        vin_branch = v_cur if n_canv == 1 else f"[vpre_{tag}]"
        v_out = _append_canvas_branch(
            fc,
            vin_branch,
            tag,
            cw,
            ch,
            req,
            logo_labels[idx],
            ass_f,
            with_monitor=(idx == 0),
        )
        branch_maps.append((tag, v_out, a_labels[idx]))

    return ";".join(fc), branch_maps


def _build_video_encoder_args(use_hw: bool, bitrate_kbps: int, gop: int) -> list[str]:
    if use_hw:
        return [
            "-c:v",
            "h264_videotoolbox",
            "-realtime",
            "true",
            "-allow_sw",
            "1",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            f"{bitrate_kbps}k",
            "-maxrate",
            f"{bitrate_kbps}k",
            "-bufsize",
            f"{bitrate_kbps * 2}k",
            "-g",
            str(gop),
        ]
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        f"{bitrate_kbps}k",
        "-maxrate",
        f"{bitrate_kbps}k",
        "-bufsize",
        f"{bitrate_kbps * 2}k",
        "-g",
        str(gop),
    ]


def _prepare_seamless_playlist(valid_videos: list[Path], sdir: Path, ref_w: int, ref_h: int, fps: int) -> tuple[Path, bool]:
    """
    Ensures 24/7 `-f concat` playlist loops never crash or drop audio at clip boundaries when mixing
    vertical (1080x1920) + horizontal (1920x1080), 30fps + 60fps, or silent + voiced videos.
    If there's only 1 video, streams it directly for instant 0s startup; if multiple videos have
    mismatched geometry/codecs or missing audio, normalizes them into uniform MPEG-TS `.ts` segments.
    """
    infos = [get_media_info(vp) for vp in valid_videos]
    for video, info in zip(valid_videos, infos):
        if not info.get("has_video") or any(c in str(video) for c in ("\n", "\r")):
            raise ValueError(f"Tệp không hợp lệ cho danh sách video: {video.name}")
    # concat interprets every segment using the first segment's streams and clock.
    fields = ("width", "height", "vcodec", "pix_fmt", "video_time_base", "frame_rate",
              "has_audio", "acodec", "audio_channels", "audio_sample_rate")
    needs_norm = len({tuple(info.get(key) for key in fields) for info in infos}) > 1
    all_have_audio = all(info.get("has_audio", True) for info in infos)

    if not needs_norm:
        lines = [ffconcat_entry(vp) for vp in valid_videos]
        pf = sdir / "playlist.txt"
        pf.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return pf, all_have_audio

    ffmpeg, _ = ensure_ffmpeg()
    use_hw = ffmpeg_has_encoder("h264_videotoolbox")
    enc = (
        ["-c:v", "h264_videotoolbox", "-realtime", "false", "-allow_sw", "1", "-b:v", "4500k", "-pix_fmt", "yuv420p"]
        if use_hw
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    )
    norm_paths: list[Path] = []
    for idx, (vp, inf) in enumerate(zip(valid_videos, infos)):
        ts_out = sdir / f"seg_norm_{idx:03d}.ts"
        has_a = bool(inf.get("has_audio", False))
        vf = f"scale={ref_w}:{ref_h}:force_original_aspect_ratio=decrease,pad={ref_w}:{ref_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps}"
        if has_a:
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(vp),
                "-vf", vf,
                *enc, "-g", str(fps * 2),
                "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
                "-f", "mpegts", str(ts_out),
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(vp),
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-vf", vf,
                "-map", "0:v:0", "-map", "1:a:0",
                *enc, "-g", str(fps * 2),
                "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
                "-shortest", "-f", "mpegts", str(ts_out),
            ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        norm_paths.append(ts_out)

    lines = [ffconcat_entry(tp) for tp in norm_paths]
    pf = sdir / "playlist.txt"
    pf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return pf, True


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
            raise ValueError("Hãy tích chọn ít nhất 1 Nick phát trực tiếp (hoặc bấm nút Test Bắt Sóng & Phát Thử Trên Máy).")

        resolved_entries: list[tuple[LiveDestination, str, str]] = []
        for idx, d in enumerate(enabled_dests):
            label = (d.nickname or d.platform.upper()).strip()
            if any(x[1] == label for x in resolved_entries):
                label = f"{label} #{idx + 1}"
            rtmp_u = resolve_rtmp_target(d)
            # Auto-upgrade YouTube to RTMPS 443 if port 1935 is blocked on current network
            if d.platform == "youtube" and rtmp_u.startswith("rtmp://a.rtmp.youtube.com/live2/"):
                ok1935, _ = await asyncio.to_thread(_check_tcp_tls_socket, rtmp_u, 2.0)
                if not ok1935:
                    _, key = normalize_server_and_key("youtube", d.server_url, d.stream_key)
                    alt_u = f"{DEFAULT_INGEST_URLS['youtube_rtmps']}/{key}"
                    ok443, _ = await asyncio.to_thread(_check_tcp_tls_socket, alt_u, 2.5)
                    if ok443:
                        rtmp_u = alt_u
            resolved_entries.append((d, label, rtmp_u))

        stream_id = f"live-{int(time.time())}-{uuid.uuid4().hex[:4]}"
        sdir = LIVE_DIR / stream_id
        sdir.mkdir(parents=True, exist_ok=True)

        # Determine canvas topology (single vs simultaneous 16:9 + 9:16 dual-aspect!)
        if req.resolution == "auto_per_platform":
            port_entries = [e for e in resolved_entries if _is_portrait_destination(e[0])]
            land_entries = [e for e in resolved_entries if not _is_portrait_destination(e[0])]
            if port_entries and land_entries:
                aspect_summary = "Đa khung tự động: Ngang 16:9 (YT/FB) + Dọc 9:16 (TikTok)"
                ref_w, ref_h = 1280, 720
            elif port_entries:
                w_p, h_p = (1080, 1920) if req.bitrate_kbps >= 3600 else (720, 1280)
                aspect_summary = f"Dọc 9:16 ({w_p}×{h_p} • Chuẩn TikTok / Shorts)"
                ref_w, ref_h = w_p, h_p
            else:
                w_l, h_l = (1920, 1080) if req.bitrate_kbps >= 4200 else (1280, 720)
                aspect_summary = f"Ngang 16:9 ({w_l}×{h_l} • Chuẩn YouTube / FB)"
                ref_w, ref_h = w_l, h_l
        else:
            ref_w, ref_h = _target_size(req.resolution)
            aspect_summary = f"{ref_w}×{ref_h}"

        playlist_file: Optional[Path] = None
        initial_live_info: Optional[LiveSourceInfo] = None
        playlist_has_audio = True

        if req.source_mode == "live_url_relay":
            max_h = 1080 if max(ref_w, ref_h) >= 1920 else 720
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

            playlist_file, playlist_has_audio = await asyncio.to_thread(
                _prepare_seamless_playlist, valid_videos, sdir, ref_w, ref_h, req.fps
            )
            src_label = f"🎞️ Playlist {len(valid_videos)} video" + (" lặp 24/7" if req.loop_forever else "")
            vid_count = len(valid_videos)

        use_hw = req.encoder_mode == "auto_hw" and ffmpeg_has_encoder("h264_videotoolbox")
        dest_statuses = {lbl: "⏳ Đang kết nối máy chủ..." for _, lbl, _ in resolved_entries}

        status = LiveSessionStatus(
            stream_id=stream_id,
            title=req.title,
            source_mode=req.source_mode,
            source_label=src_label,
            status="starting",
            started_at=time.time(),
            video_count=vid_count,
            active_platforms=[lbl for _, lbl, _ in resolved_entries],
            destination_statuses=dest_statuses,
            encoder_used="Apple VideoToolbox" if use_hw else "x264 (CPU)",
            aspect_summary=aspect_summary,
            monitor_url=f"/api/live/{stream_id}/monitor.jpg",
            recent_logs=[
                f"Khởi tạo {src_label} ({aspect_summary}) → Phát sang: {', '.join(lbl for _, lbl, _ in resolved_entries)}"
            ],
        )
        self.sessions[stream_id] = status
        self._procs[stream_id] = []
        self._stop_flags[stream_id] = False

        asyncio.create_task(
            self._supervise(
                stream_id,
                sdir,
                playlist_file,
                playlist_has_audio,
                initial_live_info,
                resolved_entries,
                req,
                use_hw,
            )
        )
        return status

    def stop_stream(self, stream_id: str) -> Optional[LiveSessionStatus]:
        s = self.sessions.get(stream_id)
        if s is None or s.status in ("stopped", "failed"):
            return s
        self._stop_flags[stream_id] = True
        for p in self._procs.get(stream_id, []):
            try:
                p.terminate()
                asyncio.get_running_loop().call_later(4, self._kill_if_running, p)
            except Exception:
                pass
        s.status = "stopped"
        for k, state in s.destination_statuses.items():
            if "Lỗi" not in state:
                s.destination_statuses[k] = "⏹️ Đã dừng"
        s.recent_logs = (s.recent_logs + ["⏹️ Đã dừng phát trực tiếp theo yêu cầu người dùng."])[-12:]
        return s

    @staticmethod
    def _kill_if_running(proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    async def _supervise(
        self,
        stream_id: str,
        sdir: Path,
        playlist_file: Optional[Path],
        playlist_has_audio: bool,
        initial_live_info: Optional[LiveSourceInfo],
        resolved_entries: list[tuple[LiveDestination, str, str]],
        req: StartLiveRequest,
        initial_use_hw: bool,
    ) -> None:
        session = self.sessions[stream_id]
        try:
            await self._run_cycles(
                stream_id, sdir, playlist_file, playlist_has_audio, initial_live_info,
                resolved_entries, req, initial_use_hw,
            )
        except asyncio.CancelledError:
            session.status = "stopped"
            raise
        except Exception as exc:
            session.status = "failed"
            session.error = str(exc)
        finally:
            for proc in self._procs.pop(stream_id, []):
                self._kill_if_running(proc)
            self._stop_flags.pop(stream_id, None)
            if session.status == "stopped":
                for label, state in session.destination_statuses.items():
                    if "Lỗi" not in state:
                        session.destination_statuses[label] = "⏹️ Đã dừng"
            for part in sdir.glob("seg_norm_*.ts"):
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass

    async def _run_cycles(
        self,
        stream_id: str,
        sdir: Path,
        playlist_file: Optional[Path],
        playlist_has_audio: bool,
        initial_live_info: Optional[LiveSourceInfo],
        resolved_entries: list[tuple[LiveDestination, str, str]],
        req: StartLiveRequest,
        initial_use_hw: bool,
    ) -> None:
        ffmpeg, _ = ensure_ffmpeg()
        session = self.sessions[stream_id]
        gop = req.fps * 2
        monitor_jpg = sdir / "monitor.jpg"
        rec_ts = sdir / "recorded_live.ts"

        logo_path: Optional[Path] = None
        if req.live_logo_path.strip():
            cand = Path(req.live_logo_path.strip()).expanduser().resolve()
            if cand.exists():
                logo_path = cand

        # Build canvas groups (1 group for uniform orientation, 2 groups for simultaneous 16:9 YT/FB + 9:16 TikTok!)
        canvas_groups: list[tuple[str, int, int, Optional[Path], list[tuple[LiveDestination, str, str]]]] = []
        if req.resolution == "auto_per_platform":
            port_e = [e for e in resolved_entries if _is_portrait_destination(e[0])]
            land_e = [e for e in resolved_entries if not _is_portrait_destination(e[0])]
            if land_e and port_e:
                ass_l = _write_live_overlay_ass(sdir / "live_land.ass", 1280, 720, req.overlay_live_badge, req.bottom_banner_text)
                ass_p = _write_live_overlay_ass(sdir / "live_port.ass", 720, 1280, req.overlay_live_badge, req.bottom_banner_text)
                canvas_groups.append(("land", 1280, 720, ass_l, land_e))
                canvas_groups.append(("port", 720, 1280, ass_p, port_e))
            elif port_e:
                wp, hp = (1080, 1920) if req.bitrate_kbps >= 3600 else (720, 1280)
                ass_p = _write_live_overlay_ass(sdir / "live_port.ass", wp, hp, req.overlay_live_badge, req.bottom_banner_text)
                canvas_groups.append(("port", wp, hp, ass_p, port_e))
            else:
                wl, hl = (1920, 1080) if req.bitrate_kbps >= 4200 else (1280, 720)
                ass_l = _write_live_overlay_ass(sdir / "live_land.ass", wl, hl, req.overlay_live_badge, req.bottom_banner_text)
                canvas_groups.append(("land", wl, hl, ass_l, land_e))
        else:
            w_fix, h_fix = _target_size(req.resolution)
            ass_f = _write_live_overlay_ass(sdir / "live_overlay.ass", w_fix, h_fix, req.overlay_live_badge, req.bottom_banner_text)
            canvas_groups.append(("main", w_fix, h_fix, ass_f, resolved_entries))

        use_hw = initial_use_hw
        cycle = 0
        consecutive_fast_failures = 0

        while not self._stop_flags.get(stream_id, False):
            cycle += 1
            cycle_start = time.time()
            frames_flowing = False
            failed_labels_this_cycle: set[str] = set()
            last_error_line = ""
            try:
                input_args: list[str] = []
                next_idx = 0
                has_sep_audio = False
                has_src_audio = playlist_has_audio

                if req.source_mode == "live_url_relay":
                    if cycle == 1 and initial_live_info is not None:
                        linfo = initial_live_info
                    else:
                        max_h = 1080 if any(max(cg[1], cg[2]) >= 1920 for cg in canvas_groups) else 720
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

                canv_meta = [(cg[0], cg[1], cg[2], cg[3]) for cg in canvas_groups]
                fc_str, branch_maps = _build_live_filter_complex(
                    req, canv_meta, has_sep_audio, has_src_audio, logo_idx
                )

                v_enc_args = _build_video_encoder_args(use_hw, req.bitrate_kbps, gop)
                total_rtmp_targets = len(resolved_entries)

                output_args: list[str] = []
                for idx_g, ((tag, _, _, _, group_entries), (_, v_map, a_map)) in enumerate(zip(canvas_groups, branch_maps)):
                    tee_branches: list[str] = []
                    for _, _, rtmp_url in group_entries:
                        fmt = "mpegts" if rtmp_url.startswith("udp://") else "flv"
                        esc_url = rtmp_url.replace("|", "\\|")
                        # Only set onfail=ignore when streaming to >1 destination so 1 bad key never silently looks "LIVE"!
                        onfail_opt = ":onfail=ignore" if total_rtmp_targets > 1 else ""
                        tee_branches.append(f"[f={fmt}{onfail_opt}]{esc_url}")

                    if req.record_copy and idx_g == 0:
                        # FFmpeg runs in sdir. Drive letters and backslashes are special in tee URLs.
                        tee_branches.append(f"[f=mpegts:onfail=ignore]{rec_ts.name}")

                    output_args += [
                        "-map", v_map,
                        "-map", a_map,
                        *v_enc_args,
                        "-flags", "+global_header",
                        "-c:a", "aac",
                        "-b:a", "160k",
                        "-ar", "44100",
                        "-ac", "2",
                        # Synthetic anullsrc never reaches EOF. End each output with the video.
                        *(["-shortest"] if not has_src_audio or req.audio_vol <= 0.001 else []),
                        "-f", "tee",
                        "|".join(tee_branches),
                    ]

                cmd = [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    *input_args,
                    "-filter_complex",
                    fc_str,
                    *output_args,
                    "-map",
                    "[vjpg]",
                    "-update",
                    "1",
                    "-q:v",
                    "5",
                    str(monitor_jpg),
                ]

                if self._stop_flags.get(stream_id):
                    break
                p = subprocess.Popen(
                    cmd,
                    cwd=str(sdir),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    encoding="utf-8",
                    errors="replace",
                )
                self._procs[stream_id] = [p]
                session.status = "live"
                for _, lbl, _ in resolved_entries:
                    session.destination_statuses[lbl] = "⏳ Đang xác thực RTMP..."

                def _read_telemetry() -> int:
                    nonlocal frames_flowing, last_error_line
                    assert p.stderr is not None
                    for line in p.stderr:
                        if self._stop_flags.get(stream_id, False):
                            continue  # Drain stderr while FFmpeg flushes the recording.
                        ln = line.strip()
                        if not ln:
                            continue

                        # Detect per-destination tee slave failure so dead RTMP keys are caught immediately!
                        if "Slave '" in ln and ("error" in ln.lower() or "failed" in ln.lower()):
                            failed_url = ln.partition("Slave '")[2].partition("'")[0].split("]", 1)[-1]
                            for _, lbl, r_url in resolved_entries:
                                if r_url == failed_url:
                                    failed_labels_this_cycle.add(lbl)
                                    session.destination_statuses[lbl] = "❌ Lỗi Stream Key / Mất kết nối"
                            # If ALL live RTMP destinations failed (even if record_copy is still open!), abort zombie process!
                            if len(failed_labels_this_cycle) >= len(resolved_entries):
                                last_error_line = "Không còn đích phát khả dụng"
                                self._kill_if_running(p)
                                break

                        # The tee muxer prints full endpoint URLs, including access keys.
                        ln = re.sub(r"(?i)(?:rtmps?|https?|srt|udp|tcp)://[^\s'|]+", "[URL]", ln)
                        if "fps=" in ln and "bitrate=" in ln:
                            fps_m = re.search(r"fps=\s*([0-9\.]+)", ln)
                            br_m = re.search(r"bitrate=\s*([^\s]+)", ln)
                            frame_m = re.search(r"frame=\s*([0-9]+)", ln)
                            if fps_m:
                                session.current_fps = f"{fps_m.group(1)} fps"
                            if br_m:
                                session.current_bitrate = br_m.group(1)
                            if frame_m and int(frame_m.group(1)) >= 15:
                                frames_flowing = True
                                for _, lbl, _ in resolved_entries:
                                    if lbl not in failed_labels_this_cycle:
                                        session.destination_statuses[lbl] = "🟢 Đang phát ổn định"
                        elif not any(
                            skip_tok in ln
                            for skip_tok in (
                                "Non-monotonous",
                                "Last message repeated",
                                "Skip ('#EXT-X-",
                                "] Opening 'http",
                            )
                        ):
                            if any(w in ln.lower() for w in ("error", "failed", "refused", "rejected", "i/o error", "-9806")):
                                last_error_line = ln
                            session.recent_logs = (session.recent_logs + [ln])[-12:]
                    return p.wait()

                def _collect_output() -> int:
                    try:
                        return _read_telemetry()
                    finally:
                        self._kill_if_running(p)
                        if p.stderr is not None:
                            p.stderr.close()
                        p.wait()

                ret_code = await asyncio.to_thread(_collect_output)
                self._procs[stream_id] = []

                if self._stop_flags.get(stream_id, False):
                    session.status = "stopped"
                    break

                if req.source_mode == "playlist_files" and not req.loop_forever and ret_code == 0 and len(failed_labels_this_cycle) < len(resolved_entries):
                    session.status = "stopped"
                    session.recent_logs = (session.recent_logs + ["✅ Đã phát hết danh sách video."])[-12:]
                    break

                cycle_alive = time.time() - cycle_start
                # Hardware encoder fallback if VideoToolbox failed before pushing frames on exotic geometry
                if not frames_flowing and use_hw and "videotoolbox" in last_error_line.lower():
                    use_hw = False
                    session.encoder_used = "x264 (CPU Fallback)"
                    continue

                if frames_flowing and cycle_alive >= 12.0:
                    consecutive_fast_failures = 0
                else:
                    consecutive_fast_failures += 1

                # Stop infinite 3-second reconnect loops when Stream Key is rejected immediately (<6s, 0 frames pushed)
                if consecutive_fast_failures >= 3 or (not req.auto_reconnect):
                    session.status = "failed"
                    primary_plat = resolved_entries[0][0].platform
                    for _, lbl, _ in resolved_entries:
                        session.destination_statuses[lbl] = "❌ Máy chủ từ chối khoá luồng"
                    hint_msg = _platform_key_rejection_hint(primary_plat)
                    session.error = f"{hint_msg} (Chi tiết kỹ thuật: {last_error_line[-140:] or f'mã {ret_code}'})"
                    session.recent_logs = (session.recent_logs + [f"❌ Dừng thử lại: {hint_msg}"])[-12:]
                    break

                session.reconnect_count += 1
                session.status = "reconnecting"
                session.recent_logs = (
                    session.recent_logs
                    + [f"⚠️ Luồng gián đoạn (mã {ret_code}), đang tự lấy lại sóng & nối lại lần #{session.reconnect_count} sau 3s..."]
                )[-12:]
                await asyncio.sleep(3.0)
            except Exception as exc:
                if self._stop_flags.get(stream_id, False):
                    session.status = "stopped"
                    break
                consecutive_fast_failures += 1
                if req.auto_reconnect and consecutive_fast_failures < 4 and session.reconnect_count < 8:
                    session.reconnect_count += 1
                    session.status = "reconnecting"
                    session.recent_logs = (
                        session.recent_logs + [f"⚠️ Đang thử nối lại nguồn Live ({exc})..."]
                    )[-12:]
                    await asyncio.sleep(3.5)
                    continue
                session.status = "failed"
                session.error = str(exc)
                break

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
