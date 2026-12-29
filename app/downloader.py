from __future__ import annotations

import gc
import html
import json
from pathlib import Path
import math
import re
import shutil
import subprocess
import time
from typing import Callable, Optional
import urllib.parse
import urllib.request

import httpx
import yt_dlp

from .config import WORKSPACE_DIR, ensure_ffmpeg, ensure_runtime_paths
from .media_utils import ensure_universal_h264_mp4, get_media_info
from .schemas import CookieBrowserType, DownloadQualityType, ProbeUrlResponse, SegmentItem

URL_PATTERN = re.compile(r"https?://[^\s<>\"'】）\]\)]+")
DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

DIRECT_MEDIA_EXTS = (".mp4", ".m3u8", ".mpd", ".webm", ".mov", ".mkv", ".mp3", ".m4a", ".wav")


def extract_url(raw_text: str) -> str:
    """Extract clean URL even if user pastes share text from TikTok, Bilibili, Douyin, Facebook, YouTube..."""
    raw_text = (raw_text or "").strip()
    match = URL_PATTERN.search(raw_text)
    if not match:
        raise ValueError("Không tìm thấy đường dẫn hợp lệ. Hãy dán link YouTube, TikTok, Bilibili hoặc trang Web.")
    return match.group(0).rstrip(".,;!")


def detect_platform_name(url: str) -> str:
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "tiktok.com" in u:
        return "TikTok"
    if "douyin.com" in u or "iesdouyin.com" in u:
        return "Douyin"
    if "bilibili.com" in u or "b23.tv" in u or "bilivideo" in u:
        return "Bilibili"
    if "facebook.com" in u or "fb.watch" in u or "fb.com" in u:
        return "Facebook"
    if "instagram.com" in u:
        return "Instagram"
    if "twitter.com" in u or "x.com" in u:
        return "X / Twitter"
    if "threads.net" in u:
        return "Threads"
    if "vimeo.com" in u:
        return "Vimeo"
    if "dailymotion.com" in u:
        return "Dailymotion"
    if "reddit.com" in u or "redd.it" in u:
        return "Reddit"
    if "soundcloud.com" in u:
        return "SoundCloud"
    if "twitch.tv" in u:
        return "Twitch"
    return "Web Video"


def _parse_timecode_to_sec(tc: str) -> Optional[float]:
    tc = (tc or "").strip()
    if not tc:
        return None
    if not re.fullmatch(r"(?:[0-9]+:){0,2}[0-9]+(?:[.][0-9]+)?", tc):
        return None
    parts = tc.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
        if len(parts) == 3:
            return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
    except Exception:
        return None
    return None


def _headers_for_url(url: str) -> dict[str, str]:
    headers = {"User-Agent": DESKTOP_UA}
    low = url.lower()
    if "bilibili.com" in low or "b23.tv" in low or "bilivideo" in low:
        headers["Referer"] = "https://www.bilibili.com/"
    elif "douyin.com" in low:
        headers["Referer"] = "https://www.douyin.com/"
    return headers


def _apply_browser_cookies(ydl_opts: dict, cookies_browser: CookieBrowserType) -> None:
    if not cookies_browser or cookies_browser == "none":
        return
    coccoc_dir = Path("~/Library/Application Support/CocCoc/Browser").expanduser()
    chrome_dir = Path("~/Library/Application Support/Google/Chrome").expanduser()
    cookie_txt = WORKSPACE_DIR / "live_cookies.txt"
    if cookies_browser == "cookies_file":
        if cookie_txt.exists() and cookie_txt.stat().st_size > 16:
            ydl_opts["cookiefile"] = str(cookie_txt)
        return
    if cookies_browser == "coccoc":
        if coccoc_dir.exists():
            ydl_opts["cookiesfrombrowser"] = ("chrome", str(coccoc_dir))
        elif cookie_txt.exists() and cookie_txt.stat().st_size > 16:
            ydl_opts["cookiefile"] = str(cookie_txt)
        return
    if cookies_browser == "chrome" and not chrome_dir.exists() and coccoc_dir.exists():
        ydl_opts["cookiesfrombrowser"] = ("chrome", str(coccoc_dir))
        return
    ydl_opts["cookiesfrombrowser"] = (cookies_browser,)


def sniff_webpage_media(page_url: str) -> dict:
    """Deep HTML sniffer for general websites: finds embedded iframes, <video>, og:video, .m3u8 HLS, or .mp4 streams."""
    parsed = urllib.parse.urlparse(page_url)
    path_low = parsed.path.lower()
    if any(path_low.endswith(ext) for ext in DIRECT_MEDIA_EXTS):
        return {
            "kind": "direct_stream",
            "media_url": page_url,
            "referer": f"{parsed.scheme}://{parsed.netloc}/",
            "title": Path(parsed.path).stem or "Web Media",
            "thumbnail": "",
        }

    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        resp = client.get(
            page_url,
            headers={
                "User-Agent": DESKTOP_UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        resp.raise_for_status()
        final_url = str(resp.url)
        raw_html = resp.text

    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.IGNORECASE | re.DOTALL)
    page_title = html.unescape(title_m.group(1)).strip() if title_m else "Video từ Trang Web"
    page_title = re.sub(r"\s+", " ", page_title)[:90]

    thumb_m = re.search(
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        raw_html,
        flags=re.IGNORECASE,
    )
    thumb_url = urllib.parse.urljoin(final_url, html.unescape(thumb_m.group(1))) if thumb_m else ""

    # 1. Check embedded known video player iframes (YouTube, Vimeo, Dailymotion, Bilibili, TikTok, Cloudflare, Bunny...)
    for iframe_m in re.finditer(r'<iframe[^>]+src=["\']([^"\']+)["\']', raw_html, flags=re.IGNORECASE):
        src = urllib.parse.urljoin(final_url, html.unescape(iframe_m.group(1)))
        if any(
            k in src.lower()
            for k in (
                "youtube.com/embed",
                "player.vimeo.com",
                "dailymotion.com/embed",
                "player.bilibili.com",
                "tiktok.com/embed",
                "mediadelivery.net",
                "cloudflarestream.com",
                "streamable.com",
            )
        ):
            return {
                "kind": "embedded_Url",
                "media_url": src,
                "referer": final_url,
                "title": page_title,
                "thumbnail": thumb_url,
            }

    # 2. Check OpenGraph video / HTML5 <video> & <source> tags
    tag_patterns = [
        r'<meta[^>]+property=["\'](?:og:video:secure_url|og:video:url|og:video|twitter:player:stream)["\'][^>]+content=["\']([^"\']+)["\']',
        r'<video[^>]+src=["\']([^"\']+)["\']',
        r'<source[^>]+src=["\']([^"\']+)["\']',
    ]
    for pat in tag_patterns:
        for m in re.finditer(pat, raw_html, flags=re.IGNORECASE):
            cand = urllib.parse.urljoin(final_url, html.unescape(m.group(1).strip()))
            if cand.startswith("http"):
                return {
                    "kind": "direct_stream",
                    "media_url": cand,
                    "referer": final_url,
                    "title": page_title,
                    "thumbnail": thumb_url,
                }

    # 3. Scan inline JS/JSON scripts for .m3u8 (HLS) or .mp4 streams
    unescaped_js = raw_html.replace(r"\/", "/")
    m3u8_matches = re.findall(r'https?://[^"\'\s<>\\]+?\.m3u8(?:\?[^"\'\s<>\\]*)?', unescaped_js, flags=re.IGNORECASE)
    if m3u8_matches:
        return {
            "kind": "direct_stream",
            "media_url": html.unescape(m3u8_matches[0]),
            "referer": final_url,
            "title": page_title,
            "thumbnail": thumb_url,
        }

    mp4_matches = re.findall(r'https?://[^"\'\s<>\\]+?\.mp4(?:\?[^"\'\s<>\\]*)?', unescaped_js, flags=re.IGNORECASE)
    if mp4_matches:
        return {
            "kind": "direct_stream",
            "media_url": html.unescape(mp4_matches[0]),
            "referer": final_url,
            "title": page_title,
            "thumbnail": thumb_url,
        }

    raise RuntimeError(
        "Không tìm thấy luồng video công khai trên trang web này (trang có thể yêu cầu đăng nhập hoặc mã hoá DRM)."
    )


def _probe_tiktok_tikwm(url: str) -> Optional[dict]:
    """Fallback HD No-Watermark TikTok/Douyin resolver via TikWM public API."""
    try:
        with httpx.Client(timeout=18.0, follow_redirects=True) as client:
            resp = client.post(
                "https://www.tikwm.com/api/",
                data={"url": url, "hd": 1},
                headers={"User-Agent": DESKTOP_UA},
            )
            j = resp.json()
            if j.get("code") == 0 and j.get("data"):
                d = j["data"]
                play_url = d.get("hdplay") or d.get("play")
                if play_url:
                    return {
                        "title": d.get("title") or f"TikTok_{d.get('id', 'video')}",
                        "uploader": (d.get("author") or {}).get("nickname") or "",
                        "duration": float(d.get("duration") or 0.0),
                        "thumbnail": d.get("cover") or "",
                        "video_url": play_url,
                    }
    except Exception:
        return None
    return None


def _yt_dlp_defaults(url: str) -> dict:
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "http_headers": _headers_for_url(url),
    }
    # yt-dlp enables Deno by default, even when Node is installed alongside NovaCut.
    if node := shutil.which("node"):
        options["js_runtimes"] = {"deno": {}, "node": {"path": node}}
    return options


def probe_video_url(raw_url: str, cookies_browser: CookieBrowserType = "none") -> ProbeUrlResponse:
    ensure_ffmpeg()
    url = extract_url(raw_url)
    platform = detect_platform_name(url)
    ydl_opts = _yt_dlp_defaults(url)
    _apply_browser_cookies(ydl_opts, cookies_browser)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if isinstance(info, dict) and "entries" in info and info["entries"]:
            info = info["entries"][0]

        heights = sorted(
            {int(f["height"]) for f in (info.get("formats") or []) if f.get("height") and f.get("vcodec") != "none"},
            reverse=True,
        )
        return ProbeUrlResponse(
            url=url,
            platform=platform,
            title=str(info.get("title") or "Video"),
            uploader=str(info.get("uploader") or info.get("channel") or ""),
            duration=float(info.get("duration") or 0.0),
            thumbnail=str(info.get("thumbnail") or ""),
            available_heights=heights,
            is_direct_web_stream=False,
        )
    except Exception:
        if platform in ("TikTok", "Douyin"):
            tk = _probe_tiktok_tikwm(url)
            if tk:
                return ProbeUrlResponse(
                    url=url,
                    platform=platform,
                    title=tk["title"],
                    uploader=tk["uploader"],
                    duration=tk["duration"],
                    thumbnail=tk["thumbnail"],
                    available_heights=[1080, 720],
                    is_direct_web_stream=False,
                )

        sniffed = sniff_webpage_media(url)
        return ProbeUrlResponse(
            url=url,
            platform=platform,
            title=sniffed["title"],
            uploader=urllib.parse.urlparse(url).netloc,
            duration=0.0,
            thumbnail=sniffed.get("thumbnail") or "",
            available_heights=[1080, 720],
            is_direct_web_stream=True,
        )


def _format_selector_for_quality(quality: DownloadQualityType) -> str:
    if quality in ("mp3_320", "wav_lossless"):
        return "bestaudio/best"
    if quality == "best_4k":
        # Unlocks 4K 2160p / 2K 1440p / 1080p60; any AV1/VP9 stream is automatically GPU-converted to universal H.264 avc1!
        return (
            "bestvideo[height<=2160][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[height<=2160]+bestaudio/best"
        )
    if quality == "1080p":
        return (
            "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
        )
    if quality == "720p":
        return (
            "bestvideo[height<=720][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
        )
    # 480p
    return (
        "bestvideo[height<=480][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=480]+bestaudio/best[height<=480]/best"
    )


def _download_stream_via_ffmpeg(
    media_url: str,
    referer: str,
    out_file: Path,
    audio_only: str = "",
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    hdr_str = f"User-Agent: {DESKTOP_UA}\r\n"
    if referer:
        hdr_str += f"Referer: {referer}\r\n"

    cmd = [ffmpeg, "-y", "-headers", hdr_str]
    if clip_start is not None and clip_start > 0:
        cmd += ["-ss", f"{clip_start:.2f}"]
    cmd += ["-i", media_url]
    if clip_end is not None and (clip_start is None or clip_end > clip_start):
        dur = clip_end - (clip_start or 0.0)
        cmd += ["-t", f"{dur:.2f}"]

    if audio_only == "mp3_320":
        cmd += ["-vn", "-c:a", "libmp3lame", "-b:a", "320k", str(out_file)]
    elif audio_only == "wav_lossless":
        cmd += ["-vn", "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(out_file)]
    else:
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(out_file)]

    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        err_tail = "\n".join(proc.stderr.splitlines()[-12:])
        raise RuntimeError(f"Không thể tải luồng đa phương tiện: {err_tail}")
    return out_file


def _finalize_media_container(
    raw_downloaded: Path,
    dest_dir: Path,
    quality: DownloadQualityType,
    clip_start: Optional[float] = None,
    clip_end: Optional[float] = None,
) -> Path:
    """Convert audio to MP3/WAV if audio-only, or ensure video MP4 has universal AAC audio & optional time trim."""
    ffmpeg, _ = ensure_ffmpeg()

    trim_in: list[str] = []
    trim_out: list[str] = []
    if clip_start is not None and clip_start > 0:
        trim_in = ["-ss", f"{clip_start:.2f}"]
    if clip_end is not None and (clip_start is None or clip_end > clip_start):
        trim_out = ["-t", f"{clip_end - (clip_start or 0.0):.2f}"]

    if quality == "mp3_320":
        out_mp3 = dest_dir / "media.mp3"
        subprocess.run(
            [ffmpeg, "-y", *trim_in, "-i", str(raw_downloaded), *trim_out, "-vn", "-c:a", "libmp3lame", "-b:a", "320k", str(out_mp3)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if raw_downloaded != out_mp3:
            raw_downloaded.unlink(missing_ok=True)
        return out_mp3

    if quality == "wav_lossless":
        out_wav = dest_dir / "media.wav"
        subprocess.run(
            [ffmpeg, "-y", *trim_in, "-i", str(raw_downloaded), *trim_out, "-vn", "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(out_wav)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if raw_downloaded != out_wav:
            raw_downloaded.unlink(missing_ok=True)
        return out_wav

    out_mp4 = dest_dir / "media.mp4"
    ensure_universal_h264_mp4(raw_downloaded, out_mp4, clip_start=clip_start, clip_end=clip_end)
    if raw_downloaded.resolve() != out_mp4.resolve():
        raw_downloaded.unlink(missing_ok=True)
    return out_mp4


def download_universal_media(
    raw_url: str,
    dest_dir: Path,
    quality: DownloadQualityType = "best_4k",
    cookies_browser: CookieBrowserType = "none",
    clip_start: str = "",
    clip_end: str = "",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> dict:
    """Universal downloader supporting YouTube 4K/2K/1080p60, TikTok/Douyin No-Watermark, Bilibili, Social & Web."""
    ffmpeg_path, _ = ensure_ffmpeg()
    url = extract_url(raw_url)
    platform = detect_platform_name(url)
    t_start = _parse_timecode_to_sec(clip_start)
    t_end = _parse_timecode_to_sec(clip_end)
    for raw, value in ((clip_start, t_start), (clip_end, t_end)):
        if (raw or "").strip() and (value is None or not math.isfinite(value)):
            raise ValueError("Mốc cắt cần là số giây, phút:giây hoặc giờ:phút:giây.")
    if t_end is not None and t_end <= (t_start or 0):
        raise ValueError("Mốc kết thúc phải lớn hơn mốc bắt đầu.")
    is_audio = quality in ("mp3_320", "wav_lossless")

    def _hook(d: dict) -> None:
        if not progress_cb:
            return
        st = d.get("status")
        if st == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            spd = d.get("speed") or 0
            spd_txt = f" • {spd / (1024 * 1024):.1f} MB/s" if spd else ""
            if tot > 0:
                pct = min(88, max(5, int(done * 88 / tot)))
                progress_cb(pct, f"Đang tải từ {platform} ({int(done * 100 / tot)}%{spd_txt})...")
            else:
                progress_cb(45, f"Đang tải luồng dữ liệu từ {platform}{spd_txt}...")
        elif st == "finished":
            progress_cb(90, "Đang ghép luồng hình ảnh & âm thanh chất lượng cao...")

    ydl_opts: dict = {
        **_yt_dlp_defaults(url),
        "format": _format_selector_for_quality(quality),
        "outtmpl": str(dest_dir / "raw_dl.%(ext)s"),
        "continuedl": True,
        "retries": 20,
        "fragment_retries": 20,
        "extractor_retries": 6,
        "file_access_retries": 6,
        "socket_timeout": 30,
        "buffersize": 65536,
        "http_chunk_size": 4 * 1024 * 1024,
        "concurrent_fragment_downloads": 6,
        "source_address": "0.0.0.0",
        "retry_sleep_functions": {
            "http": lambda n: min(10.0, 1.4 * n),
            "fragment": lambda n: min(10.0, 1.4 * n),
            "extractor": lambda n: min(6.0, 1.0 * n),
        },
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "progress_hooks": [_hook],
    }
    has_range = (t_start is not None and t_start > 0) or (t_end is not None and t_end > 0)
    if has_range:
        ydl_opts["download_ranges"] = yt_dlp.utils.download_range_func(
            None, [(t_start or 0.0, t_end if (t_end and t_end > 0) else float("inf"))]
        )
    if not is_audio:
        ydl_opts["merge_output_format"] = "mp4"
    _apply_browser_cookies(ydl_opts, cookies_browser)

    title = "Video tải về"
    thumbnail = ""
    raw_file: Optional[Path] = None
    used_ydl_ranges = False

    transient_markers = (
        "no buffer space",
        "errno 55",
        "oserror(55",
        "connection broken",
        "timed out",
        "incompleteread",
        "connection reset",
        "eof occurred",
        "temporarily unavailable",
        "http error 503",
        "http error 502",
    )

    try:
        last_transient_exc: Optional[Exception] = None
        info = None
        for att in range(6):
            run_opts = dict(ydl_opts)
            if att >= 1:
                run_opts["http_chunk_size"] = 1536 * 1024  # 1.5 MB ultra-light kernel socket chunks
            if att >= 2:
                run_opts["concurrent_fragment_downloads"] = 2
            if att == 4:
                run_opts.pop("source_address", None)  # Allow dual-stack fallback if host is IPv6-only
            try:
                with yt_dlp.YoutubeDL(run_opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                last_transient_exc = None
                break
            except Exception as exc_attempt:
                err_low = str(exc_attempt).lower()
                gc.collect()
                if att < 5 and any(m in err_low for m in transient_markers):
                    last_transient_exc = exc_attempt
                    wait_s = 2.2 * (att + 1)
                    if progress_cb:
                        progress_cb(
                            50,
                            f"Kết nối bị gián đoạn. Đang thử tải tiếp (lần {att + 2}/6)...",
                        )
                    time.sleep(wait_s)
                    continue
                raise
        if last_transient_exc is not None and info is None:
            raise last_transient_exc

        used_ydl_ranges = has_range
        if isinstance(info, dict) and "entries" in info and info["entries"]:
            info = info["entries"][0]
        if isinstance(info, dict):
            title = str(info.get("title") or title)
            thumbnail = str(info.get("thumbnail") or "")

        cands = [
            p
            for p in sorted(dest_dir.glob("raw_dl.*"), key=lambda p: p.stat().st_size, reverse=True)
            if not p.name.endswith(".part") and not p.name.endswith(".ytdl")
        ]
        if cands:
            raw_file = cands[0]
    except Exception as ydl_exc:
        # Fallback 1: TikTok / Douyin HD No-Watermark API
        if platform in ("TikTok", "Douyin"):
            if progress_cb:
                progress_cb(30, f"Đang lấy video {platform} HD không logo qua cổng dự phòng...")
            tk = _probe_tiktok_tikwm(url)
            if tk and tk.get("video_url"):
                title = tk["title"]
                thumbnail = tk["thumbnail"]
                raw_file = dest_dir / "raw_dl.mp4"
                with httpx.Client(timeout=60.0, follow_redirects=True) as client:
                    r = client.get(tk["video_url"], headers={"User-Agent": DESKTOP_UA})
                    r.raise_for_status()
                    raw_file.write_bytes(r.content)

        # Fallback 2: Deep Webpage HTML Media Sniffer (only for generic websites, NOT YouTube/Bilibili)
        if raw_file is None and platform not in ("YouTube", "Bilibili"):
            if progress_cb:
                progress_cb(35, "Đang quét mã nguồn trang Web để bắt luồng video gốc...")
            try:
                sniffed = sniff_webpage_media(url)
                title = sniffed["title"]
                thumbnail = sniffed.get("thumbnail") or ""
                if sniffed["kind"] == "embedded_Url":
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl2:
                        info2 = ydl2.extract_info(sniffed["media_url"], download=True)
                    used_ydl_ranges = has_range
                    if isinstance(info2, dict):
                        title = str(info2.get("title") or title)
                        thumbnail = str(info2.get("thumbnail") or thumbnail)
                    cands = sorted((p for p in dest_dir.glob("raw_dl.*") if p.suffix not in (".part", ".ytdl")), key=lambda p: p.stat().st_size, reverse=True)
                    if cands:
                        raw_file = cands[0]
                else:
                    ext = ".mp3" if quality == "mp3_320" else (".wav" if quality == "wav_lossless" else ".mp4")
                    out_direct = dest_dir / f"media{ext}"
                    if progress_cb:
                        progress_cb(55, "Đã bắt được luồng video trên Web! Đang tải và đóng gói...")
                    final_direct = _download_stream_via_ffmpeg(
                        sniffed["media_url"],
                        sniffed["referer"],
                        out_direct,
                        audio_only=quality if is_audio else "",
                        clip_start=t_start,
                        clip_end=t_end,
                    )
                    raw_file = final_direct
            except Exception:
                raise RuntimeError(f"Không thể tải đường dẫn này ({platform}): {ydl_exc}") from ydl_exc
        elif raw_file is None:
            raise RuntimeError(f"Không thể tải đường dẫn này ({platform}): {ydl_exc}") from ydl_exc

    if raw_file is None or not raw_file.exists():
        raise RuntimeError("Không tìm thấy tệp đa phương tiện sau khi tải.")

    if progress_cb:
        progress_cb(93, "Đang chuẩn hoá định dạng phát mượt trên mọi thiết bị...")

    if raw_file.name in ("media.mp3", "media.wav"):
        final_file = raw_file
    elif raw_file.name == "media.mp4":
        final_file = ensure_universal_h264_mp4(raw_file, dest_dir / "media.mp4")
    else:
        final_file = _finalize_media_container(
            raw_file,
            dest_dir,
            quality,
            None if used_ydl_ranges else t_start,
            None if used_ydl_ranges else t_end,
        )

    size_mb = round(final_file.stat().st_size / (1024 * 1024), 2)
    duration = 0.0
    res_label = "MP3 320kbps" if quality == "mp3_320" else ("WAV Lossless" if quality == "wav_lossless" else "HD")

    if not is_audio:
        minfo = get_media_info(final_file)
        duration = round(float(minfo["duration"]), 1)
        w, h = int(minfo["width"]), int(minfo["height"])
        short_dim = min(w, h)
        long_dim = max(w, h)
        if long_dim >= 3800 or short_dim >= 2100:
            res_label = f"4K Ultra HD ({w}×{h})"
        elif long_dim >= 2500 or short_dim >= 1400:
            res_label = f"2K QHD ({w}×{h})"
        elif short_dim >= 1000 or long_dim >= 1900:
            res_label = f"Full HD 1080p ({w}×{h})"
        elif short_dim >= 700:
            res_label = f"HD 720p ({w}×{h})"
        else:
            res_label = f"{w}×{h}"
    else:
        try:
            import soundfile as sf

            duration = round(float(sf.info(str(final_file)).duration), 1)
        except Exception:
            duration = 0.0

    return {
        "file_path": final_file,
        "filename": final_file.name,
        "platform": platform,
        "title": title,
        "thumbnail": thumbnail,
        "duration": duration,
        "resolution_label": res_label,
        "file_size_mb": size_mb,
        "is_audio_only": is_audio,
    }


def _parse_bilibili_json_sub(url: str) -> list[SegmentItem]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    body = data.get("body") or []
    segments: list[SegmentItem] = []
    for idx, item in enumerate(body, start=1):
        text = str(item.get("content", "")).strip()
        start = float(item.get("from", 0.0))
        end = float(item.get("to", start + 1.5))
        if text and end > start:
            segments.append(
                SegmentItem(id=idx, start=round(start, 3), end=round(end, 3), orig_text=text)
            )
    return segments


def _parse_youtube_json3_sub(url: str, referer: str) -> list[SegmentItem]:
    req = urllib.request.Request(url, headers={"User-Agent": DESKTOP_UA, "Referer": referer})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    events = data.get("events") or []
    segments: list[SegmentItem] = []
    for ev in events:
        segs = ev.get("segs")
        if not segs:
            continue
        txt = "".join(str(s.get("utf8") or "") for s in segs).replace("\n", " ").strip()
        txt = re.sub(r"\s+", " ", txt)
        if not txt or re.fullmatch(r"\[.*\]|\(.*\)|[♪♫♬\s]+", txt):
            continue
        start = float(ev.get("tStartMs", 0)) / 1000.0
        dur = float(ev.get("dDurationMs", 1800)) / 1000.0
        end = start + max(0.35, min(7.5, dur))
        if segments and start < segments[-1].end:
            segments[-1].end = round(max(segments[-1].start + 0.22, start - 0.02), 3)
        segments.append(SegmentItem(id=len(segments) + 1, start=round(start, 3), end=round(end, 3), orig_text=txt))
    return segments


def download_video_from_url(
    raw_url: str,
    job_dir: Path,
    prefer_cc: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> dict:
    """Used by the AI Translator pipeline — extracts human-authored CC from Bilibili & YouTube when available!"""
    url = extract_url(raw_url)
    is_bili = any(h in url.lower() for h in ("bilibili.com", "b23.tv", "bilivideo"))

    cc_segments: list[SegmentItem] = []
    cc_lang: str = "auto"
    if prefer_cc:
        ensure_runtime_paths()
        try:
            with yt_dlp.YoutubeDL(_yt_dlp_defaults(url)) as ydl:
                info = ydl.extract_info(url, download=False)
            if isinstance(info, dict):
                # Only use `subtitles` (official human-authored captions), NEVER noisy word-by-word `automatic_captions`!
                subs = info.get("subtitles") or {}
                priority_keys = ["zh-CN", "zh-Hans", "zh", "en", "en-US", "en-GB", "ja", "ko", "vi", "fr", "de", "es", "ru", "th"]
                ordered_keys = [k for k in priority_keys if k in subs] + [k for k in subs.keys() if k not in priority_keys and k != "live_chat"]
                for key in ordered_keys:
                    tracks = subs.get(key) or []
                    for track in tracks:
                        sub_url = track.get("url")
                        ext = str(track.get("ext") or "").lower()
                        if not sub_url:
                            continue
                        if is_bili and (ext in ("json", "bcc") or "json" in sub_url):
                            cc_segments = _parse_bilibili_json_sub(sub_url)
                            break
                        if not is_bili and ext == "json3":
                            cc_segments = _parse_youtube_json3_sub(sub_url, url)
                            break
                    if len(cc_segments) >= 3:
                        cc_lang = key.split("-")[0].lower() if key else ("zh" if is_bili else "auto")
                        break
                    cc_segments = []
        except Exception:
            cc_segments = []

    res = download_universal_media(
        raw_url=url,
        dest_dir=job_dir,
        quality="1080p",
        cookies_browser="none",
        progress_cb=progress_cb,
    )
    source_mp4 = job_dir / "source.mp4"
    if res["file_path"] != source_mp4:
        res["file_path"].replace(source_mp4)

    return {
        "video_path": source_mp4,
        "title": res["title"],
        "clean_url": url,
        "cc_segments": cc_segments,
        "cc_lang": cc_lang,
    }
