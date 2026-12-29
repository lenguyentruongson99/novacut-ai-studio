from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import hashlib
import html
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Callable, Literal, Optional
import unicodedata
import urllib.parse
import uuid

import httpx
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from pydantic import BaseModel, Field
import soundfile as sf
import yt_dlp

from .ai_hub import call_llm_text, resolve_active_llm_credentials
from .auto_publisher import PublishPostRequest, publisher_manager
from .config import WORKSPACE_DIR, ensure_ffmpeg
from .downloader import download_video_from_url
from .dubber import _estimate_segment_f0_hz, build_dubbed_audio
from .frame_designer import ass_font_name, load_system_font
from .livestream_engine import LIVE_COOKIES_FILE
from .media_utils import extract_audio_wav, ffmpeg_has_encoder, get_media_info, normalize_video_to_mp4, run_cmd
from .schemas import JobOptions, SegmentItem
from .storage_manager import save_to_finished_collection, save_to_output_folder
from .subtitles import write_all_subtitle_tracks, write_styled_ass
from .telegram_hub import load_telegram_config, send_media_to_telegram, send_text_to_telegram
from .transcriber import prepare_clean_asr_audio_16k, transcribe_audio
from .translator import _translate_single_free, _translate_texts_free, translate_segments

DRAMAHUB_DIR = WORKSPACE_DIR / "dramahub_jobs"
DRAMAHUB_POSTERS_DIR = WORKSPACE_DIR / "dramahub_posters"
DRAMAHUB_COOKIES_JSON = WORKSPACE_DIR / "dramahub_cookies.json"
DRAMAHUB_BATCHES_JSON = WORKSPACE_DIR / "dramahub_publish_batches.json"
DRAMAHUB_AUTOPOST_JSON = WORKSPACE_DIR / "dramahub_autopost.json"

for _d in (DRAMAHUB_DIR, DRAMAHUB_POSTERS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")

DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Bilibili WBI signature table
_BILI_MIXIN_TABLE = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]

_NOT_DRAMA_JUNK_RE = re.compile(
    r"制作|手搓|幕后|花絮|教程|入门|零基础|vlog|解说|reaction|盘点|测评|开箱|直播|游戏|翻唱|探店|抢先看|预告|完结文|助眠|有声|小说|听书",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

DRAMAHUB_TOPICS: list[dict[str, Any]] = [
    {"id": "hot_full", "name": "🔥 Trọn Bộ Hot Nhất", "keywords": ["短剧全集 完结", "爆款短剧 全集", "热播短剧"]},
    {"id": "family_marriage", "name": "💍 Hôn Nhân • Ly Hôn Phản Đòn", "keywords": ["离婚后悔 短剧", "婚姻家庭 短剧", "前夫追妻 短剧"]},
    {"id": "mother_in_law", "name": "👵 Mẹ Chồng Nàng Dâu • Gia Đình", "keywords": ["婆媳 短剧", "家庭伦理 短剧", "偏心父母 短剧"]},
    {"id": "ceo_luxury", "name": "💼 Tổng Tài Hào Môn • Sủng Ngọt", "keywords": ["霸道总裁 短剧", "闪婚总裁 短剧", "豪门甜宠 短剧"]},
    {"id": "rebirth_revenge", "name": "🔄 Trọng Sinh Báo Thù • Lật Mặt", "keywords": ["重生复仇 短剧", "逆袭打脸 短剧", "重生归来 短剧"]},
    {"id": "cute_baby", "name": "👶 Bé Con Tìm Bố Chủ Tịch", "keywords": ["萌宝寻亲 短剧", "天才萌宝 短剧", "萌宝总裁 短剧"]},
    {"id": "time_travel", "name": "⏳ Xuyên Không • Cổ Trang • Cung Đấu", "keywords": ["穿越古装 短剧", "宫斗逆袭 短剧", "古装短剧 全集"]},
    {"id": "cultivation_god", "name": "⚔️ Tu Tiên • Chiến Thần • Long Vương", "keywords": ["修仙短剧 全集", "战神归来 短剧", "龙王赘婿 短剧"]},
    {"id": "miracle_doctor", "name": "🏥 Thần Y Hạ Sơn • Thân Phận Ẩn", "keywords": ["神医下山 短剧", "绝世神医 短剧", "隐藏身份 短剧"]},
    {"id": "apocalypse_sys", "name": "🧟 Tận Thế • Hệ Thống Thức Tỉnh", "keywords": ["末世觉醒 短剧", "系统爽剧 短剧", "末日重生 短剧"]},
    {"id": "elder_counter", "name": "👴 Lão Tổ / Ông Bà Cụ Lật Kèo", "keywords": ["老祖出关 短剧", "银发短剧 全集", "八十岁 短剧"]},
    {"id": "angst_romance", "name": "💔 Ngược Luyến • Hối Hận Muộn", "keywords": ["虐恋短剧 全集", "追妻火葬场 短剧"]},
]

DRAMAHUB_POSTER_STYLES: list[dict[str, str]] = [
    {"id": "co_trang", "name": "👑 Cổ Trang / Tu Tiên (Dải Cọ Đỏ • Vàng 3D • Vương Miện Vàng)"},
    {"id": "bao_thu", "name": "🔥 Báo Thù / Lật Mặt (Đỏ Đen Kịch Tính • Chữ 3D Tia Lửa Tàn Tro)"},
    {"id": "hao_mon", "name": "💎 Tổng Tài / Hào Môn (Ánh Kim Champagne • Kim Cương Sang Trọng)"},
    {"id": "gia_dinh", "name": "🌸 Gia Đình / Hôn Nhân (Hồng Vàng Ấm Áp • Viền Trắng Cảm Xúc)"},
]

_TOPIC_ROTATION_CURSOR: dict[str, int] = {}
_BILI_WBI_CACHE: dict[str, Any] = {"key": "", "buvid3": "", "ts": 0.0}
_SEARCH_MEMO_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_QR_SESSIONS: dict[str, httpx.Client] = {}


# ==============================================================================
# 1. COOKIES & BILIBILI QR LOGIN (SYNCED TO YT-DLP NETSCAPE COOKIE JAR)
# ==============================================================================
class DramaCookieConfig(BaseModel):
    bilibili_cookie: str = ""
    douyin_cookie: str = ""
    bili_uname: str = ""
    bili_vip: bool = False
    updated_at: float = 0.0


def load_drama_cookies() -> DramaCookieConfig:
    if DRAMAHUB_COOKIES_JSON.exists():
        try:
            return DramaCookieConfig.model_validate_json(DRAMAHUB_COOKIES_JSON.read_text(encoding="utf-8"))
        except Exception:
            pass
    return DramaCookieConfig()


def _parse_cookie_header_pairs(raw_cookie: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for chunk in (raw_cookie or "").replace("\n", ";").split(";"):
        part = chunk.strip()
        if "=" in part and not part.startswith("#"):
            k, v = part.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and v:
                pairs[k] = v
    return pairs


def _sync_cookies_to_netscape_file(cfg: DramaCookieConfig) -> None:
    """Writes saved Bilibili & Douyin cookie headers into Netscape `live_cookies.txt` for yt-dlp."""
    existing_lines: list[str] = []
    if LIVE_COOKIES_FILE.exists():
        try:
            for ln in LIVE_COOKIES_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not any(dom in ln for dom in (".bilibili.com", ".douyin.com")):
                    existing_lines.append(ln)
        except Exception:
            pass
    if not existing_lines or not existing_lines[0].startswith("# Netscape HTTP Cookie File"):
        existing_lines.insert(0, "# Netscape HTTP Cookie File")

    exp_ts = int(time.time()) + 180 * 86400
    for dom, raw in ((".bilibili.com", cfg.bilibili_cookie), (".douyin.com", cfg.douyin_cookie)):
        for k, v in _parse_cookie_header_pairs(raw).items():
            existing_lines.append(f"{dom}\tTRUE\t/\tTRUE\t{exp_ts}\t{k}\t{v}")

    if len(existing_lines) > 1:
        LIVE_COOKIES_FILE.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")


def save_drama_cookies(bilibili_cookie: Optional[str] = None, douyin_cookie: Optional[str] = None) -> dict[str, Any]:
    cfg = load_drama_cookies()
    if bilibili_cookie is not None:
        cfg.bilibili_cookie = bilibili_cookie.strip()
    if douyin_cookie is not None:
        cfg.douyin_cookie = douyin_cookie.strip()
    cfg.updated_at = time.time()

    if cfg.bilibili_cookie:
        acc = verify_bilibili_cookie(cfg.bilibili_cookie)
        cfg.bili_uname = str(acc.get("uname") or "")
        cfg.bili_vip = bool(acc.get("vip"))
    else:
        cfg.bili_uname = ""
        cfg.bili_vip = False

    DRAMAHUB_COOKIES_JSON.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    _sync_cookies_to_netscape_file(cfg)
    return get_drama_cookie_status()


def verify_bilibili_cookie(cookie_str: str) -> dict[str, Any]:
    if not cookie_str.strip():
        return {"logged_in": False, "uname": "", "vip": False, "message": "Chưa lưu Cookie Bilibili."}
    try:
        with httpx.Client(timeout=12.0, headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/", "Cookie": cookie_str}) as cl:
            r = cl.get("https://api.bilibili.com/x/web-interface/nav")
            d = (r.json().get("data") or {})
            if d.get("isLogin"):
                uname = str(d.get("uname") or "Tài khoản Bilibili")
                vip = bool(d.get("vipStatus"))
                return {
                    "logged_in": True,
                    "uname": uname,
                    "vip": vip,
                    "message": f"✅ Đã đăng nhập Bilibili: {uname}{' (VIP 1080p+)' if vip else ''}",
                }
    except Exception as exc:
        return {"logged_in": False, "uname": "", "vip": False, "message": f"Không kiểm tra được Bilibili: {exc}"}
    return {"logged_in": False, "uname": "", "vip": False, "message": "Cookie Bilibili đã hết hạn hoặc chưa đăng nhập."}


def get_drama_cookie_status() -> dict[str, Any]:
    cfg = load_drama_cookies()
    return {
        "has_bilibili_cookie": bool(cfg.bilibili_cookie.strip()),
        "has_douyin_cookie": bool(cfg.douyin_cookie.strip()),
        "bili_uname": cfg.bili_uname,
        "bili_vip": cfg.bili_vip,
        "updated_at": cfg.updated_at,
    }


def _make_qr_svg(url: str) -> str:
    try:
        import segno

        buf = io.BytesIO()
        segno.make(url, error="m").save(
            buf, kind="svg", scale=6, border=2, dark="#0f172a", light="#ffffff", xmldecl=False, svgns=True, omitsize=True
        )
        return buf.getvalue().decode("utf-8")
    except Exception:
        esc = html.escape(url)
        return f'<div style="padding:12px;background:#fff;color:#111;border-radius:8px;font-size:12px;">Mở link trên điện thoại: <a href="{esc}" target="_blank">{esc}</a></div>'


def start_bilibili_qr_login() -> dict[str, str]:
    client = httpx.Client(timeout=15.0, headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/"})
    r = client.get("https://passport.bilibili.com/x/passport-login/web/qrcode/generate")
    payload = r.json()
    if payload.get("code") != 0:
        client.close()
        raise RuntimeError(f"Bilibili không tạo được mã QR: {payload.get('message')}")
    data = payload.get("data") or {}
    qkey = str(data.get("qrcode_key") or "")
    qurl = str(data.get("url") or "")
    if len(_QR_SESSIONS) > 12:
        old_k = next(iter(_QR_SESSIONS.keys()))
        try:
            _QR_SESSIONS.pop(old_k).close()
        except Exception:
            pass
    _QR_SESSIONS[qkey] = client
    return {"qrcode_key": qkey, "url": qurl, "svg": _make_qr_svg(qurl)}


def poll_bilibili_qr_login(qrcode_key: str) -> dict[str, Any]:
    client = _QR_SESSIONS.get(qrcode_key)
    own_client = False
    if client is None:
        client = httpx.Client(timeout=15.0, headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/"})
        own_client = True
    try:
        r = client.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
            params={"qrcode_key": qrcode_key},
        )
        payload = r.json()
        data = payload.get("data") or {}
        code = data.get("code")
        if code == 86101:
            return {"status": "waiting", "message": "📱 Mở App Bilibili trên điện thoại → Quét mã QR này..."}
        if code == 86090:
            return {"status": "scanned", "message": "✅ Đã quét! Hãy bấm nút Xác nhận đăng nhập trên điện thoại..."}
        if code == 86038:
            return {"status": "expired", "message": "⚠️ Mã QR đã hết hạn. Bấm Tạo Mã QR Mới để quét lại."}
        if code != 0:
            return {"status": "error", "message": str(data.get("message") or "Lỗi đăng nhập QR Bilibili.")}

        keep_keys = {"SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "buvid3", "buvid4", "sid"}
        jar: dict[str, str] = {k: v for k, v in r.cookies.items() if k in keep_keys}
        for k, v in client.cookies.items():
            if k in keep_keys and k not in jar:
                jar[k] = v
        q_params = urllib.parse.parse_qs(urllib.parse.urlparse(str(data.get("url") or "")).query)
        for k in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5"):
            if k not in jar and q_params.get(k):
                val = q_params[k][0]
                jar[k] = urllib.parse.quote(val, safe="*") if k == "SESSDATA" else val

        if "buvid3" not in jar:
            try:
                spi = client.get("https://api.bilibili.com/x/frontend/finger/spi").json()
                b3 = ((spi.get("data") or {}).get("b_3")) or ""
                if b3:
                    jar["buvid3"] = str(b3)
            except Exception:
                pass

        cookie_str = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
        st = save_drama_cookies(bilibili_cookie=cookie_str)
        if qrcode_key in _QR_SESSIONS:
            try:
                _QR_SESSIONS.pop(qrcode_key).close()
            except Exception:
                pass
        return {
            "status": "ok",
            "message": f"🎉 Đã đăng nhập & lưu Cookie Bilibili thành công ({st.get('bili_uname') or 'OK'})!",
            "cookie_status": st,
        }
    finally:
        if own_client:
            client.close()


# ==============================================================================
# 2. BILIBILI WBI + YOUTUBE SHORT-DRAMA SEARCH & EPISODE SERIES INSPECTOR
# ==============================================================================
def _bili_mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    return "".join(raw[i] for i in _BILI_MIXIN_TABLE if i < len(raw))[:32]


def _bili_wbi_sign(params: dict[str, Any], mixin_k: str) -> dict[str, Any]:
    p = dict(params, wts=int(time.time()))
    cleaned = {k: re.sub(r"[!'()*]", "", str(v)) for k, v in sorted(p.items())}
    query = urllib.parse.urlencode(cleaned)
    cleaned["w_rid"] = hashlib.md5((query + mixin_k).encode("utf-8")).hexdigest()
    return cleaned


def _clean_html_tags(txt: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", txt or "")).strip()


def _parse_bili_dur(val: Any) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    total = 0
    for tok in re.findall(r"\d+", str(val or "")):
        total = total * 60 + int(tok)
    return total


def _https_url(u: str) -> str:
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    return re.sub(r"^http://", "https://", u)


def _ensure_bili_wbi_and_headers() -> tuple[str, dict[str, str]]:
    cfg = load_drama_cookies()
    ck = cfg.bilibili_cookie.strip()
    now = time.time()
    if _BILI_WBI_CACHE["key"] and now - float(_BILI_WBI_CACHE["ts"]) < 1800:
        b3 = _BILI_WBI_CACHE["buvid3"]
        full_ck = ck if "buvid3=" in ck else (f"{ck}; buvid3={b3}".strip("; ") if b3 else ck)
        hdrs = {"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/", "Origin": "https://www.bilibili.com"}
        if full_ck:
            hdrs["Cookie"] = full_ck
        return str(_BILI_WBI_CACHE["key"]), hdrs

    hdrs = {"User-Agent": DESKTOP_UA, "Referer": "https://www.bilibili.com/", "Origin": "https://www.bilibili.com"}
    if ck:
        hdrs["Cookie"] = ck

    with httpx.Client(timeout=14.0, headers=hdrs) as cl:
        b3 = ""
        if "buvid3=" not in ck:
            try:
                spi = cl.get("https://api.bilibili.com/x/frontend/finger/spi").json()
                b3 = str(((spi.get("data") or {}).get("b_3")) or "")
                if b3:
                    hdrs["Cookie"] = f"{ck}; buvid3={b3}".strip("; ")
            except Exception:
                pass
        nav = cl.get("https://api.bilibili.com/x/web-interface/nav", headers=hdrs).json()
        wbi_img = ((nav.get("data") or {}).get("wbi_img")) or {}
        ik = str(wbi_img.get("img_url") or "").rsplit("/", 1)[-1].split(".")[0]
        sk = str(wbi_img.get("sub_url") or "").rsplit("/", 1)[-1].split(".")[0]
        if not ik or not sk:
            raise RuntimeError("Bilibili tạm chặn lấy khoá tìm kiếm (hãy quét mã QR Bilibili để mở khoá VIP ổn định).")
        mkey = _bili_mixin_key(ik, sk)
        _BILI_WBI_CACHE.update({"key": mkey, "buvid3": b3, "ts": now})
        return mkey, hdrs


def _clean_chinese_promo_noise(raw_title: str) -> str:
    t = _clean_html_tags(raw_title)
    t = re.sub(r"【[^】]{1,18}】|\[[^\]]{1,18}\]", " ", t)
    t = re.sub(r"(?:一口气看完|短剧全集|热播短剧|爆款短剧|全集完结|大结局|短剧推荐|短剧|全集|合集)", " ", t)
    return re.sub(r"\s+", " ", t).strip(" -–—|_·") or _clean_html_tags(raw_title)


def _score_drama_attractiveness(title_zh: str, title_vi: str, duration_sec: int, views: int, days_ago: int) -> tuple[float, str]:
    score = 7.2
    reasons: list[str] = []
    blob = f"{title_zh} {title_vi}".lower()
    if any(k in blob for k in ("离婚", "婆媳", "婚姻", "前夫", "老公", "老婆", "ly hôn", "mẹ chồng", "vợ", "chồng", "ngoại tình")):
        score += 1.1
        reasons.append("Chủ đề Hôn nhân/Gia đình cực hút khán giả Việt")
    elif any(k in blob for k in ("重生", "复仇", "逆袭", "打脸", "后悔", "trọng sinh", "báo thù", "lật mặt", "hối hận", "quỳ")):
        score += 1.0
        reasons.append("Mô-típ Lật kèo/Báo thù giữ chân người xem cao")
    elif any(k in blob for k in ("总裁", "豪门", "萌宝", "神医", "战神", "修仙", "穿越", "tổng tài", "hào môn", "bé con", "thần y", "xuyên không")):
        score += 0.85
        reasons.append("Thân phận ẩn/Tổng tài/Cổ trang dễ làm Poster 3D")

    if 18 * 60 <= duration_sec <= 155 * 60:
        score += 0.55
        reasons.append(f"Trọn bộ {duration_sec // 60} phút chuẩn cắt tập")
    if views >= 200_000:
        score += 0.45
    elif views >= 30_000:
        score += 0.25
    if 0 <= days_ago <= 30:
        score += 0.45
        reasons.append(f"Phim mới đăng ({max(1, days_ago)} ngày) ít kênh đụng hàng")

    final_sc = round(min(9.8, max(6.5, score)), 1)
    if not reasons:
        reasons.append("Phim ngắn cốt truyện liền mạch dễ chia tập Reels")
    return final_sc, " • ".join(reasons[:2])


def _polish_viral_vi_titles(raw_zh_titles: list[str]) -> list[str]:
    if not raw_zh_titles:
        return []
    cleaned_inputs = [_clean_chinese_promo_noise(t) for t in raw_zh_titles]
    creds = resolve_active_llm_credentials("auto")
    if creds:
        try:
            numbered = "\n".join(f"{idx + 1}. {t}" for idx, t in enumerate(cleaned_inputs))
            sys_p = (
                "Bạn là biên tập viên kênh phim ngắn Trung Quốc lồng tiếng Việt triệu view trên Facebook Reels & TikTok. "
                "Dịch mỗi tiêu đề phim tiếng Trung sau sang tên tiếng Việt 2 vế khơi gợi tò mò mạnh (8-16 từ, viết hoa chữ cái đầu, "
                "tên riêng dịch âm Hán-Việt chuẩn, bỏ hết chữ quảng cáo/tên kênh/chữ Trung, không emoji). "
                "Trả về ĐÚNG số dòng tương ứng, mỗi dòng định dạng: <số>. <Tên Tiếng Việt>"
            )
            reply = call_llm_text(sys_p, numbered, creds, temperature=0.3, timeout=22.0)
            parsed_map: dict[int, str] = {}
            for ln in reply.splitlines():
                m = re.match(r"^\s*(\d+)[\.\)\-:]\s*(.+)$", ln.strip())
                if m:
                    idx_1 = int(m.group(1)) - 1
                    cand = m.group(2).strip().strip("\"'«»“”")
                    if 0 <= idx_1 < len(cleaned_inputs) and cand and not _CJK_RE.search(cand):
                        parsed_map[idx_1] = cand
            if len(parsed_map) >= max(1, len(cleaned_inputs) // 2):
                fallback_tr = _translate_texts_free(cleaned_inputs, "vi", "zh")
                return [parsed_map.get(i) or fallback_tr[i] or cleaned_inputs[i] for i in range(len(cleaned_inputs))]
        except Exception:
            pass

    tr_list = _translate_texts_free(cleaned_inputs, "vi", "zh")
    out: list[str] = []
    for orig, tr in zip(cleaned_inputs, tr_list):
        s = re.sub(r"\s+", " ", (tr or orig)).strip().strip("\"'«»“”")
        out.append(s[:110] if s else orig[:110])
    return out


def _search_youtube_short_dramas(zh_query: str, max_items: int = 12) -> list[dict[str, Any]]:
    q = zh_query if "短剧" in zh_query else f"{zh_query} 短剧 全集"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    items: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{max_items}:{q}", download=False)
            for ent in (info.get("entries") or []):
                if not ent:
                    continue
                vid = ent.get("id") or ""
                title = str(ent.get("title") or "").strip()
                dur = int(ent.get("duration") or 0)
                if not vid or not title or _NOT_DRAMA_JUNK_RE.search(title):
                    continue
                thumbs = ent.get("thumbnails") or []
                cover = ent.get("thumbnail") or (thumbs[-1].get("url") if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
                items.append({
                    "id": vid,
                    "source": "youtube",
                    "title_zh": title,
                    "author": str(ent.get("uploader") or ent.get("channel") or "YouTube Drama"),
                    "duration_sec": dur,
                    "views": int(ent.get("view_count") or 0),
                    "days_ago": 15,
                    "cover": _https_url(str(cover)),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "orientation": "vertical" if any(k in title.lower() for k in ("竖屏", "shorts", "短剧")) else "auto",
                })
    except Exception:
        pass
    return items


def search_short_dramas(
    query: str = "",
    topic_id: str = "hot_full",
    source: Literal["bilibili", "youtube", "both"] = "both",
    duration_filter: Literal["all", "full_20_180m", "short_under_20m"] = "all",
    order: Literal["totalrank", "click", "pubdate"] = "totalrank",
    page: int = 1,
) -> dict[str, Any]:
    raw_q = (query or "").strip()
    # Direct URL pasted into search box -> inspect directly!
    if raw_q.startswith(("http://", "https://")) or re.match(r"^BV[0-9A-Za-z]{10}$", raw_q):
        detail = get_drama_series_detail(raw_q)
        ep0_dur = sum(int(e.get("duration_sec") or 0) for e in (detail.get("episodes") or [])) or int(detail.get("duration_sec") or 0)
        sc, why = _score_drama_attractiveness(detail["title_zh"], detail["title_vi"], ep0_dur, int(detail.get("views") or 50000), 5)
        card = {
            "id": detail["id"],
            "source": detail["source"],
            "title_zh": detail["title_zh"],
            "title_vi": detail["title_vi"],
            "author": detail.get("author") or "",
            "duration_sec": ep0_dur,
            "views": int(detail.get("views") or 0),
            "days_ago": 0,
            "cover_url": detail["cover_url"],
            "url": detail["url"],
            "orientation": detail.get("orientation") or "vertical",
            "episodes_count": len(detail.get("episodes") or []) or 1,
            "score": sc,
            "why": why,
        }
        return {"query_used": raw_q, "items": [card], "warning": ""}

    # Determine Chinese search keyword
    if raw_q:
        if _CJK_RE.search(raw_q):
            zh_kw = raw_q
        else:
            tr_zh = _translate_single_free(raw_q, "zh", "vi").strip()
            zh_kw = f"{tr_zh} 短剧" if tr_zh and "短剧" not in tr_zh else (tr_zh or f"{raw_q} 短剧")
    else:
        topic = next((t for t in DRAMAHUB_TOPICS if t["id"] == topic_id), DRAMAHUB_TOPICS[0])
        kws = topic["keywords"]
        cur = _TOPIC_ROTATION_CURSOR.get(topic["id"], 0)
        zh_kw = kws[cur % len(kws)]
        _TOPIC_ROTATION_CURSOR[topic["id"]] = cur + 1

    cache_k = f"{source}|{zh_kw}|{duration_filter}|{order}|{page}"
    now = time.time()
    cached = _SEARCH_MEMO_CACHE.get(cache_k)
    if cached and now - cached[0] < 600:
        return cached[1]

    raw_items: list[dict[str, Any]] = []
    warn_msg = ""

    if source in ("bilibili", "both"):
        try:
            mkey, hdrs = _ensure_bili_wbi_and_headers()
            bili_dur = 0
            if duration_filter == "full_20_180m":
                bili_dur = 3  # Bilibili duration=3 (30-60m) or 4 (>60m); 0 gets all and we filter >=15m
            params = _bili_wbi_sign(
                {"search_type": "video", "keyword": zh_kw, "order": order, "duration": bili_dur, "page": max(1, page)},
                mkey,
            )
            with httpx.Client(timeout=16.0, headers=hdrs) as cl:
                resp = cl.get("https://api.bilibili.com/x/web-interface/wbi/search/type", params=params).json()
                if resp.get("code") == 0:
                    res_list = ((resp.get("data") or {}).get("result")) or []
                    for r in res_list:
                        if not isinstance(r, dict) or not r.get("bvid"):
                            continue
                        t_clean = _clean_html_tags(str(r.get("title") or ""))
                        if not t_clean or _NOT_DRAMA_JUNK_RE.search(t_clean):
                            continue
                        dur_s = _parse_bili_dur(r.get("duration"))
                        pub = int(r.get("pubdate") or 0)
                        days_ago = max(0, int((now - pub) // 86400)) if pub > 0 else 30
                        pic = _https_url(str(r.get("pic") or ""))
                        raw_items.append({
                            "id": str(r["bvid"]),
                            "source": "bilibili",
                            "title_zh": t_clean,
                            "author": str(r.get("author") or "Bilibili UP"),
                            "duration_sec": dur_s,
                            "views": int(r.get("play") or 0),
                            "days_ago": days_ago,
                            "cover": pic,
                            "url": f"https://www.bilibili.com/video/{r['bvid']}",
                            "orientation": "vertical" if any(w in (t_clean + str(r.get("tag") or "")) for w in ("竖屏", "短剧", "女频", "男频")) else "auto",
                        })
                else:
                    warn_msg = f"Bilibili tạm giới hạn tìm kiếm (mã {resp.get('code')}) — hãy quét QR Bilibili để mở full, đang kèm kết quả YouTube."
        except Exception as exc:
            warn_msg = f"Bilibili đang bận ({str(exc)[:90]}) — đang hiển thị nguồn YouTube Phim Ngắn."

    if source in ("youtube", "both") and (source == "youtube" or len(raw_items) < 8):
        yt_items = _search_youtube_short_dramas(zh_kw, max_items=12)
        raw_items.extend(yt_items)

    # Apply duration filter
    filtered: list[dict[str, Any]] = []
    for it in raw_items:
        d_s = int(it.get("duration_sec") or 0)
        if duration_filter == "full_20_180m" and d_s > 0 and d_s < 15 * 60:
            continue
        if duration_filter == "short_under_20m" and d_s > 22 * 60:
            continue
        filtered.append(it)

    filtered = filtered[:18]
    vi_titles = _polish_viral_vi_titles([x["title_zh"] for x in filtered])

    cards: list[dict[str, Any]] = []
    for it, t_vi in zip(filtered, vi_titles):
        sc, why = _score_drama_attractiveness(
            it["title_zh"], t_vi, int(it["duration_sec"]), int(it["views"]), int(it["days_ago"])
        )
        cov = it["cover"]
        proxied_cov = (
            f"/api/dramahub/cover-proxy?url={urllib.parse.quote(cov, safe='')}"
            if "hdslb.com" in cov or "bilibili.com" in cov
            else cov
        )
        cards.append({
            "id": it["id"],
            "source": it["source"],
            "title_zh": it["title_zh"],
            "title_vi": t_vi,
            "author": it["author"],
            "duration_sec": it["duration_sec"],
            "views": it["views"],
            "days_ago": it["days_ago"],
            "cover_url": proxied_cov,
            "url": it["url"],
            "orientation": it["orientation"],
            "episodes_count": 1,
            "score": sc,
            "why": why,
        })

    cards.sort(key=lambda c: (-float(c["score"]), -int(c["views"])))
    result = {"query_used": zh_kw, "items": cards, "warning": warn_msg}
    _SEARCH_MEMO_CACHE[cache_k] = (now, result)
    return result


def get_drama_series_detail(url_or_bvid: str) -> dict[str, Any]:
    raw = (url_or_bvid or "").strip()
    if not raw:
        raise ValueError("Vui lòng chọn phim hoặc dán link Bilibili / Douyin / YouTube.")

    bv_m = re.search(r"(BV[0-9A-Za-z]{10})", raw)
    if bv_m:
        bvid = bv_m.group(1)
        _, hdrs = _ensure_bili_wbi_and_headers()
        with httpx.Client(timeout=15.0, headers=hdrs) as cl:
            resp = cl.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}).json()
            if resp.get("code") != 0:
                raise RuntimeError(f"Bilibili báo lỗi ({resp.get('code')}): {resp.get('message')}")
            d = resp.get("data") or {}
            title_zh = _clean_html_tags(str(d.get("title") or bvid))
            title_vi = _polish_viral_vi_titles([title_zh])[0]
            dim = d.get("dimension") or ((d.get("pages") or [{}])[0].get("dimension")) or {}
            w, h = int(dim.get("width") or 0), int(dim.get("height") or 0)
            if dim.get("rotate"):
                w, h = h, w
            orient = "vertical" if (h > w and w > 0) else ("horizontal" if w >= h and w > 0 else "vertical")
            cov = _https_url(str(d.get("pic") or ""))
            prox_cov = f"/api/dramahub/cover-proxy?url={urllib.parse.quote(cov, safe='')}" if cov else ""
            paid = bool(d.get("is_upower_exclusive") or d.get("is_upower_preview"))

            episodes: list[dict[str, Any]] = []
            season = d.get("ugc_season")
            if season and season.get("sections"):
                raw_eps = [e for sec in season["sections"] for e in (sec.get("episodes") or []) if e.get("bvid")]
                if len(raw_eps) > 1:
                    ep_titles_vi = _polish_viral_vi_titles([str(e.get("title") or f"Tập {i+1}") for i, e in enumerate(raw_eps[:40])])
                    for idx, ep in enumerate(raw_eps):
                        vi_lbl = ep_titles_vi[idx] if idx < len(ep_titles_vi) else f"Tập {idx + 1}"
                        episodes.append({
                            "ep_num": idx + 1,
                            "title_zh": str(ep.get("title") or f"P{idx + 1}"),
                            "title_vi": vi_lbl,
                            "duration_sec": _parse_bili_dur((ep.get("arc") or {}).get("duration")),
                            "url": f"https://www.bilibili.com/video/{ep['bvid']}",
                        })
            if not episodes:
                pages = d.get("pages") or []
                if len(pages) > 1:
                    for p_obj in pages:
                        p_num = int(p_obj.get("page") or 1)
                        part_t = str(p_obj.get("part") or f"Tập {p_num}")
                        episodes.append({
                            "ep_num": p_num,
                            "title_zh": part_t,
                            "title_vi": f"Tập {p_num} — {title_vi[:42]}",
                            "duration_sec": _parse_bili_dur(p_obj.get("duration")),
                            "url": f"https://www.bilibili.com/video/{bvid}?p={p_num}",
                        })
                else:
                    episodes.append({
                        "ep_num": 1,
                        "title_zh": title_zh,
                        "title_vi": title_vi,
                        "duration_sec": _parse_bili_dur(d.get("duration")),
                        "url": f"https://www.bilibili.com/video/{bvid}",
                    })

            return {
                "id": bvid,
                "source": "bilibili",
                "title_zh": title_zh,
                "title_vi": title_vi,
                "author": str((d.get("owner") or {}).get("name") or ""),
                "views": int((d.get("stat") or {}).get("view") or 0),
                "width": w,
                "height": h,
                "orientation": orient,
                "paid_exclusive": paid,
                "cover_url": prox_cov,
                "url": f"https://www.bilibili.com/video/{bvid}",
                "episodes": episodes,
            }

    # Generic Douyin / YouTube / Web URL via yt-dlp
    ydl_opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "skip_download": True}
    if LIVE_COOKIES_FILE.exists() and LIVE_COOKIES_FILE.stat().st_size > 24:
        ydl_opts["cookiefile"] = str(LIVE_COOKIES_FILE)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(raw, download=False)
        if info and "entries" in info and info["entries"]:
            entries = [e for e in info["entries"] if e]
            first = entries[0]
            t_zh = str(info.get("title") or first.get("title") or "Phim Ngắn")
            t_vi = _polish_viral_vi_titles([t_zh])[0]
            eps = [
                {
                    "ep_num": idx + 1,
                    "title_zh": str(e.get("title") or f"Tập {idx + 1}"),
                    "title_vi": f"Tập {idx + 1} — {t_vi[:42]}",
                    "duration_sec": int(e.get("duration") or 0),
                    "url": str(e.get("webpage_url") or e.get("url") or raw),
                }
                for idx, e in enumerate(entries[:60])
            ]
            w, h = int(first.get("width") or 0), int(first.get("height") or 0)
            return {
                "id": str(info.get("id") or uuid.uuid4().hex[:8]),
                "source": "douyin" if "douyin" in raw.lower() else "youtube",
                "title_zh": t_zh,
                "title_vi": t_vi,
                "author": str(info.get("uploader") or first.get("uploader") or ""),
                "views": int(first.get("view_count") or 0),
                "width": w,
                "height": h,
                "orientation": "vertical" if h >= w else "horizontal",
                "paid_exclusive": False,
                "cover_url": _https_url(str(first.get("thumbnail") or "")),
                "url": raw,
                "episodes": eps,
            }

        t_zh = str(info.get("title") or "Phim Ngắn")
        t_vi = _polish_viral_vi_titles([t_zh])[0] if _CJK_RE.search(t_zh) else t_zh
        w, h = int(info.get("width") or 0), int(info.get("height") or 0)
        return {
            "id": str(info.get("id") or uuid.uuid4().hex[:8]),
            "source": "douyin" if "douyin" in raw.lower() else "youtube",
            "title_zh": t_zh,
            "title_vi": t_vi,
            "author": str(info.get("uploader") or info.get("channel") or ""),
            "views": int(info.get("view_count") or 0),
            "width": w,
            "height": h,
            "orientation": "vertical" if h >= w else "horizontal",
            "paid_exclusive": False,
            "cover_url": _https_url(str(info.get("thumbnail") or "")),
            "url": raw,
            "episodes": [{
                "ep_num": 1,
                "title_zh": t_zh,
                "title_vi": t_vi,
                "duration_sec": int(info.get("duration") or 0),
                "url": raw,
            }],
        }


def fetch_proxied_cover_bytes(url: str) -> bytes:
    clean = _https_url((url or "").strip())
    parsed = urllib.parse.urlparse(clean)
    host = (parsed.hostname or "").lower()
    if not clean or not any(host.endswith(d) for d in ("hdslb.com", "bilibili.com", "ytimg.com", "douyinpic.com", "byteimg.com")):
        raise ValueError("Chỉ hỗ trợ tải ảnh bìa từ Bilibili / Douyin / YouTube.")
    ref = "https://www.bilibili.com/" if ("hdslb" in host or "bilibili" in host) else f"https://{host}/"
    with httpx.Client(timeout=12.0, follow_redirects=True) as cl:
        r = cl.get(clean, headers={"User-Agent": DESKTOP_UA, "Referer": ref})
        r.raise_for_status()
        return r.content


# ==============================================================================
# 3. AUTO WATERMARK (BILIBILI/TV CORNER) & HARDCODED-SUBTITLE BAND SCANNER
# ==============================================================================
def detect_drama_watermark_and_sub_band(
    video_path: Path,
    out_preview_jpg: Optional[Path] = None,
    segments: Optional[list[SegmentItem]] = None,
) -> dict[str, Any]:
    """
    Runs 100% locally on Mac in <1.5s:
    1. Samples 14 frames across the video in parallel (4 threads).
    2. Computes the 20th-percentile temporal luminance image to expose static bright corner watermarks
       (like `bilibili` or TV station logos) and calculates optimal logo cover placement `(x, y, w, h)`.
    3. Computes horizontal text-edge density in the lower 42% of frames to locate hardcoded Chinese subtitles `(sub_y, sub_h)`.
    """
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(video_path)
    dur = max(1.0, float(info.get("duration") or 30.0))
    sw = max(160, int(info.get("width") or 1080))
    sh = max(160, int(info.get("height") or 1920))

    scale_k = 420.0 / min(sw, sh)
    w = max(160, int(round(sw * scale_k / 2)) * 2)
    h = max(160, int(round(sh * scale_k / 2)) * 2)

    if segments and len(segments) >= 6:
        step = max(1, len(segments) // 14)
        sample_ts = [min(dur - 0.15, max(0.1, 0.5 * (s.start + s.end))) for s in segments[::step][:14]]
    else:
        sample_ts = [dur * (i + 1) / 15.0 for i in range(14)]

    def _grab_gray(t_s: float) -> Optional[np.ndarray]:
        pr = subprocess.run(
            [
                ffmpeg, "-nostats", "-v", "error", "-ss", f"{t_s:.2f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-",
            ],
            capture_output=True,
            timeout=30,
        )
        if len(pr.stdout) == w * h:
            return np.frombuffer(pr.stdout, dtype=np.uint8).reshape((h, w))
        return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        frames = [f for f in ex.map(_grab_gray, sample_ts) if f is not None]

    if len(frames) < 4:
        return {
            "watermark_found": False,
            "wm_corner": "top_right",
            "wm_box": {"x": 0.72, "y": 0.03, "w": 0.24, "h": 0.07},
            "sub_band_found": True,
            "sub_y": 0.76,
            "sub_h": 0.13,
        }

    stack = np.stack(frames, axis=0)  # (N, H, W)
    # 1. Static bright watermark map: 22nd percentile luminance minus local blur
    p22 = np.percentile(stack, 22, axis=0).astype(np.float32)
    pil_low = Image.fromarray(np.clip(p22, 0, 255).astype(np.uint8), mode="L")
    bg_blur = np.asarray(pil_low.filter(ImageFilter.BoxBlur(max(5, min(w, h) // 24))), dtype=np.float32)
    wm_salience = np.maximum(0.0, p22 - bg_blur)

    # Scan the 4 corners for persistent watermark cluster
    corners = [
        ("top_right", int(w * 0.62), int(w * 0.99), int(h * 0.01), int(h * 0.18)),
        ("top_left", int(w * 0.01), int(w * 0.38), int(h * 0.01), int(h * 0.18)),
        ("bottom_right", int(w * 0.62), int(w * 0.99), int(h * 0.82), int(h * 0.98)),
    ]
    wm_found = False
    wm_corner = "top_right"
    wm_box = {"x": 0.73, "y": 0.03, "w": 0.23, "h": 0.07}
    best_wm_energy = 0.0
    for c_name, x0, x1, y0, y1 in corners:
        patch = wm_salience[y0:y1, x0:x1]
        mask = patch > 22.0
        hot_px = int(np.sum(mask))
        if hot_px >= max(16, int(w * h * 0.00045)):
            energy = float(np.sum(patch[mask]))
            if energy > best_wm_energy:
                ys, xs = np.where(mask)
                bx0 = max(0, x0 + int(np.min(xs)) - 4)
                bx1 = min(w, x0 + int(np.max(xs)) + 5)
                by0 = max(0, y0 + int(np.min(ys)) - 3)
                by1 = min(h, y0 + int(np.max(ys)) + 4)
                bw_px, bh_px = bx1 - bx0, by1 - by0
                if bw_px >= 12 and 5 <= bh_px <= int(h * 0.15):
                    best_wm_energy = energy
                    wm_found = True
                    wm_corner = c_name
                    wm_box = {
                        "x": round(bx0 / w, 4),
                        "y": round(by0 / h, 4),
                        "w": round(bw_px / w, 4),
                        "h": round(bh_px / h, 4),
                    }

    # 2. Hardcoded subtitle band detection via horizontal character-stroke gradient in lower half
    # Dynamic text changes across frames -> high temporal std AND high horizontal edge |dx|
    dx_edges = np.abs(stack[:, :, 2:].astype(np.float32) - stack[:, :, :-2].astype(np.float32))
    temporal_var = np.std(stack[:, :, 1:-1].astype(np.float32), axis=0)
    # Weight central 76% width where subtitles sit
    cx0, cx1 = int(w * 0.12), int(w * 0.88)
    row_score = np.mean(dx_edges[:, :, cx0:cx1], axis=(0, 2)) * (0.4 + 0.6 * np.minimum(1.0, np.mean(temporal_var[:, cx0:cx1], axis=1) / 24.0))

    y_search_0, y_search_1 = int(h * 0.56), int(h * 0.95)
    sub_slice = row_score[y_search_0:y_search_1]
    med_bg = float(np.median(sub_slice)) + 1e-5
    peak_idx = int(np.argmax(sub_slice))
    peak_val = float(sub_slice[peak_idx])

    sub_found = peak_val > med_bg * 1.32 and peak_val > 5.5
    if sub_found:
        thresh = med_bg + 0.42 * (peak_val - med_bg)
        top_i = peak_idx
        while top_i > 0 and sub_slice[top_i - 1] >= thresh:
            top_i -= 1
        bot_i = peak_idx
        while bot_i < len(sub_slice) - 1 and sub_slice[bot_i + 1] >= thresh:
            bot_i += 1
        raw_y = (y_search_0 + top_i) / float(h)
        raw_h = max(0.075, min(0.22, ((bot_i - top_i + 1) / float(h)) + 0.036))
        sub_y = round(max(0.52, min(0.88, raw_y - 0.018)), 3)
        sub_h = round(min(0.97 - sub_y, raw_h), 3)
    else:
        sub_y, sub_h = (0.76, 0.125) if sh > sw else (0.81, 0.135)

    if out_preview_jpg is not None:
        mid_t = sample_ts[len(sample_ts) // 2]
        tmp_raw = out_preview_jpg.with_name("det_raw.jpg")
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-ss", f"{mid_t:.2f}", "-i", str(video_path), "-frames:v", "1", "-vf", "scale=540:-2", str(tmp_raw)],
            capture_output=True,
        )
        if tmp_raw.exists():
            im = Image.open(tmp_raw).convert("RGBA")
            pw, ph = im.size
            ov = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            dr = ImageDraw.Draw(ov)
            sy0, sy1 = int(sub_y * ph), int((sub_y + sub_h) * ph)
            dr.rectangle([int(pw * 0.04), sy0, int(pw * 0.96), sy1], fill=(16, 185, 129, 78), outline=(52, 211, 153, 240), width=3)
            if wm_found:
                wx0 = int(wm_box["x"] * pw)
                wy0 = int(wm_box["y"] * ph)
                wx1 = int((wm_box["x"] + wm_box["w"]) * pw)
                wy1 = int((wm_box["y"] + wm_box["h"]) * ph)
                dr.rectangle([wx0, wy0, wx1, wy1], fill=(244, 63, 94, 88), outline=(251, 113, 133, 250), width=3)
            Image.alpha_composite(im, ov).convert("RGB").save(out_preview_jpg, "JPEG", quality=88)
            tmp_raw.unlink(missing_ok=True)

    return {
        "watermark_found": wm_found,
        "wm_corner": wm_corner,
        "wm_box": wm_box,
        "sub_band_found": sub_found,
        "sub_y": sub_y,
        "sub_h": sub_h,
    }


# ==============================================================================
# 4. SPEECH-ONSET MOUTH-OPEN SNAP, F0 PITCH CASTING & PRONOUN MATRIX
# ==============================================================================
def snap_segments_to_speech_onset(wav_16k_path: Path, segments: list[SegmentItem]) -> list[SegmentItem]:
    """
    DramaHub 1.0.14 Word/Mouth-Open Alignment:
    Scans 20ms RMS energy inside each segment and advances `seg.start` past any leading silence
    so dubbed Vietnamese dialogue starts at the exact instant the character opens their mouth!
    """
    if not segments or not wav_16k_path.exists():
        return segments
    try:
        audio, sr = sf.read(str(wav_16k_path), dtype="float32")
        if audio.ndim > 1:
            audio = np.mean(audio, axis=1)
    except Exception:
        return segments

    hop = max(1, int(0.02 * sr))  # 20 ms
    global_p98 = float(np.percentile(np.abs(audio), 98.5)) if audio.size else 0.05
    floor_gate = max(0.0045, global_p98 * 0.055)

    for seg in segments:
        i0 = max(0, int(seg.start * sr))
        i1 = min(audio.size, int(seg.end * sr))
        if i1 - i0 < int(0.45 * sr):
            continue
        clip = audio[i0:i1]
        local_peak = float(np.percentile(np.abs(clip), 95))
        gate = max(floor_gate, local_peak * 0.14)
        n_steps = (clip.size - hop) // hop
        onset_step = 0
        for st in range(n_steps):
            frm = clip[st * hop : (st + 1) * hop]
            rms = float(np.sqrt(np.mean(frm * frm)))
            if rms >= gate:
                onset_step = st
                break
        shift_s = max(0.0, (onset_step * hop) / float(sr) - 0.03)
        if 0.08 <= shift_s <= min(3.2, (seg.end - seg.start) - 0.32):
            seg.start = round(seg.start + shift_s, 3)
    return segments


_KINSHIP_REPLACEMENTS: list[tuple[str, str, str]] = [
    ("老公", r"\bchồng\b", "chồng"),
    ("老婆", r"\bvợ\b", "vợ"),
    ("婆婆", r"mẹ chồng", "mẹ chồng"),
    ("总裁", r"tổng tài", "Tổng tài"),
    ("师父", r"sư phụ", "Sư phụ"),
    ("陛下", r"bệ hạ", "Bệ hạ"),
    ("皇上", r"hoàng thượng", "Hoàng thượng"),
    ("本座", r"bổn tọa", "bổn tọa"),
]


def cast_and_review_drama_pronouns(
    title: str,
    wav_16k_path: Path,
    segments: list[SegmentItem],
    male_voice_id: str = "vi-VN-BinhBossMale",
    female_voice_id: str = "vi-VN-CapCutSweetGirl",
    child_voice_id: str = "vi-VN-CapCutTeenGirl",
    glossary_notes: str = "",
) -> dict[str, Any]:
    """
    1. Measures fundamental frequency F0 (Hz) of every line to classify Nam (<168Hz), Nữ (168-268Hz), or Bé con (>268Hz).
    2. Builds a Character & Pronoun Consistency Sheet across the drama and repairs reversed Vietnamese pronouns
       (`anh/em`, `tôi/cô`, `mẹ/con`, `chồng/vợ`) so female characters never call themselves 'anh' and male characters never call themselves 'em'.
    """
    mono = np.zeros(0, dtype=np.float32)
    sr = 16000
    if wav_16k_path.exists():
        try:
            raw_a, sr = sf.read(str(wav_16k_path), dtype="float32")
            mono = raw_a if raw_a.ndim == 1 else np.mean(raw_a, axis=1).astype(np.float32)
        except Exception:
            pass

    male_cnt, female_cnt, child_cnt = 0, 0, 0
    seg_roles: list[str] = []

    for seg in segments:
        f0 = _estimate_segment_f0_hz(mono, sr, seg.start, seg.end) if mono.size > 0 else None
        orig = seg.orig_text or ""
        if f0 is not None and f0 > 272.0 or any(k in orig for k in ("妈妈", "爸爸", "爹地", "妈咪")):
            if f0 is not None and f0 > 258.0:
                role = "child"
                seg.speaker_gender = "female"
                seg.voice_override = child_voice_id
                child_cnt += 1
            elif f0 is not None and f0 < 168.0:
                role = "male"
                seg.speaker_gender = "male"
                seg.voice_override = male_voice_id
                male_cnt += 1
            else:
                role = "female"
                seg.speaker_gender = "female"
                seg.voice_override = female_voice_id
                female_cnt += 1
        elif f0 is not None and f0 < 168.0:
            role = "male"
            seg.speaker_gender = "male"
            seg.voice_override = male_voice_id
            male_cnt += 1
        else:
            role = "female"
            seg.speaker_gender = "female"
            seg.voice_override = female_voice_id
            female_cnt += 1
        seg_roles.append(role)

    # Pass 1: Deterministic acoustic-gender & Chinese kinship pronoun fix (works 100% offline with 0 API keys!)
    fixed_count = 0
    for idx, seg in enumerate(segments):
        vi = (seg.vi_text or "").strip()
        zh = (seg.orig_text or "").strip()
        if not vi:
            continue
        role = seg_roles[idx]
        new_vi = vi
        # If female speaker calls husband (老公) and translation says "Tôi ... bạn", upgrade to "Em ... anh"
        if role == "female" and "老公" in zh:
            new_vi = re.sub(r"\b[Tt]ôi\b", "Em", new_vi)
            new_vi = re.sub(r"\bbạn\b", "anh", new_vi)
        elif role == "male" and "老婆" in zh:
            new_vi = re.sub(r"\b[Tt]ôi\b", "Anh", new_vi)
            new_vi = re.sub(r"\bbạn\b", "em", new_vi)
        elif role == "child" and ("妈妈" in zh or "妈咪" in zh):
            new_vi = re.sub(r"\b[Tt]ôi\b", "Con", new_vi)
            new_vi = re.sub(r"\bbạn\b", "mẹ", new_vi)
        elif role == "child" and ("爸爸" in zh or "爹地" in zh):
            new_vi = re.sub(r"\b[Tt]ôi\b", "Con", new_vi)
            new_vi = re.sub(r"\bbạn\b", "bố", new_vi)

        # Prevent female speaker self-referring as "Anh sẽ / Anh không / Anh là" when Chinese starts with 我
        if role == "female" and zh.startswith("我") and re.match(r"^Anh\s+(?:sẽ|không|đã|là|muốn|xin|đi)\b", new_vi):
            new_vi = re.sub(r"^Anh\b", "Em" if ("老公" in zh or "哥" in zh) else "Tôi", new_vi)
        elif role == "male" and zh.startswith("我") and re.match(r"^Em\s+(?:sẽ|không|đã|là|muốn|xin|đi)\b", new_vi):
            new_vi = re.sub(r"^Em\b", "Anh" if ("老婆" in zh or "妹" in zh) else "Tôi", new_vi)

        if new_vi != vi:
            seg.vi_text = new_vi
            fixed_count += 1

    # Pass 2: Full LLM Character Sheet + Pronoun Audit (when Gemini / OpenAI / DeepSeek / Groq is connected!)
    cast_sheet_summary = f"Phân vai âm học F0: {female_cnt} câu Nữ • {male_cnt} câu Nam • {child_cnt} câu Trẻ em/Thiếu nữ"
    creds = resolve_active_llm_credentials("auto")
    if creds and segments:
        try:
            sample_script = "\n".join(
                f"{s.id} [{seg_roles[i].upper()}]: {s.orig_text} => {s.vi_text}"
                for i, s in enumerate(segments[:90])
                if s.orig_text.strip()
            )[:14000]
            sheet_sys = (
                "Bạn là đạo diễn lồng tiếng phim ngắn Trung Quốc sang tiếng Việt. "
                "Đọc kịch bản kèm nhãn giọng [MALE/FEMALE/CHILD], tóm tắt ngắn gọn Bảng Nhân Vật & Quy Tắc Xưng Hô "
                "(tối đa 8 dòng: ai là nam/nữ, quan hệ vợ chồng/mẹ chồng/tổng tài/thần y/mẹ con, xưng hô anh-em/mẹ-con/tôi-cô...)."
            )
            user_ctx = f"Tên phim: {title}\nGhi chú thuật ngữ: {glossary_notes}\n\n{sample_script}"
            sheet_txt = call_llm_text(sheet_sys, user_ctx, creds, temperature=0.2, timeout=25.0)
            if sheet_txt:
                cast_sheet_summary = sheet_txt.strip()[:900]

            review_sys = (
                "Bạn soát lỗi XƯNG HÔ phụ đề phim ngắn Trung Quốc lồng tiếng Việt. "
                "Mỗi câu có nhãn người nói [MALE], [FEMALE] hoặc [CHILD]. "
                "CHỈ sửa những câu bị sai đại từ xưng hô nam/nữ/vai vế (ví dụ FEMALE mà tự xưng 'anh', MALE mà tự xưng 'em' sai vai, "
                "vợ chồng gọi nhau là 'bạn/tôi' cứng nhắc, đảo ngược chủ ngữ anh/em). Giữ nguyên độ dài câu để khớp khẩu hình. "
                'Trả về JSON duy nhất: {"fixes": [{"id": 1, "vi": "câu đã sửa"}]}'
            )
            for start_i in range(0, min(len(segments), 240), 55):
                batch = segments[start_i : start_i + 55]
                rows_json = json.dumps(
                    [
                        {
                            "id": s.id,
                            "speaker": seg_roles[start_i + j].upper(),
                            "zh": s.orig_text,
                            "vi": s.vi_text,
                        }
                        for j, s in enumerate(batch)
                    ],
                    ensure_ascii=False,
                )
                raw_fix = call_llm_text(
                    review_sys,
                    f"Bảng nhân vật:\n{cast_sheet_summary}\n\nĐoạn hội thoại:\n{rows_json}",
                    creds,
                    temperature=0.15,
                    json_mode=True,
                    timeout=28.0,
                )
                m_j = re.search(r"\{.*\}", raw_fix, re.DOTALL)
                if m_j:
                    f_obj = json.loads(m_j.group(0))
                    id_map = {s.id: s for s in batch}
                    for item in (f_obj.get("fixes") or []):
                        sid = int(item.get("id") or -1)
                        cand_vi = str(item.get("vi") or "").strip()
                        if sid in id_map and cand_vi and not _CJK_RE.search(cand_vi):
                            if cand_vi != id_map[sid].vi_text:
                                id_map[sid].vi_text = cand_vi
                                fixed_count += 1
        except Exception:
            pass

    return {
        "male_lines": male_cnt,
        "female_lines": female_cnt,
        "child_lines": child_cnt,
        "pronouns_fixed": fixed_count,
        "cast_sheet": cast_sheet_summary,
    }


# ==============================================================================
# 5. VIRAL 4-STYLE 3D VIETNAMESE DRAMA POSTER GENERATOR (CROWN • BRUSH • REELS SAFE)
# ==============================================================================
def _load_drama_font(size: int, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return load_system_font(max(12, int(size)), italic=italic)


def compose_poster_3line_copy(
    title_vi: str,
    summary_vi: str = "",
    style_id: str = "co_trang",
    badge_text: str = "TRỌN BỘ",
) -> dict[str, str]:
    """
    Splits or AI-composes the iconic 3-line Vietnamese short-drama poster copy (`bang` + `giua` + `lon`)
    so all 3 lines read continuously as ONE dramatic, natural Vietnamese hook sentence!
    """
    clean_t = re.sub(r"\s+", " ", (title_vi or "Bí Mật Thân Phận Thực Sự")).strip()
    creds = resolve_active_llm_credentials("auto")
    if creds:
        try:
            sys_p = (
                "Bạn thiết kế chữ bìa Poster phim ngắn Trung Quốc lồng tiếng Việt triệu view. "
                "Tách hoặc viết lại tiêu đề thành 3 dòng ĐỌC LIỀN NHAU THÀNH MỘT CÂU TRỌN NGHĨA, CỰC CUỐN:\n"
                '- "line1": 3-6 chữ mở đầu tình huống sốc (VD: "Bị chồng ép ly hôn", "Tận thế bất ngờ")\n'
                '- "line2": 2-5 chữ cầu nối sang cú ngoặt (VD: "ai ngờ cô chính là", "xuyên không hoá thành")\n'
                '- "line3": 2-3 chữ ĐẮT NHẤT, tối đa 12 ký tự, làm chữ 3D lớn nhất (VD: "Nữ Tỷ Phú", "Thi Vương", "Long Vương")\n'
                'Chỉ trả về JSON: {"line1": "...", "line2": "...", "line3": "..."}'
            )
            raw = call_llm_text(sys_p, f"Tên phim: {clean_t}\nTóm tắt: {summary_vi[:400]}", creds, temperature=0.35, json_mode=True, timeout=18.0)
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                d = json.loads(m.group(0))
                l1 = str(d.get("line1") or "").strip()
                l2 = str(d.get("line2") or "").strip()
                l3 = str(d.get("line3") or "").strip()
                if l1 and l3:
                    return {"line1": l1, "line2": l2 or "ai ngờ hoá ra là", "line3": l3[:16], "badge": badge_text, "style_id": style_id}
        except Exception:
            pass

    # Deterministic continuous-sentence 3-part splitter (connector- & compound-noun-aware!)
    words = [w for w in re.split(r"[\s,;:\-–—]+", clean_t) if w]
    role_prefixes = {"nữ", "nam", "đại", "tiểu", "siêu", "thánh", "thần", "đế", "tổng", "bà", "ông", "cô", "chàng", "lão", "thiếu"}
    if len(words) >= 7:
        if len(words) >= 8 and words[-3].lower() in role_prefixes and len(" ".join(words[-3:])) <= 14:
            l3 = " ".join(words[-3:])
        else:
            l3 = " ".join(words[-2:]) if len(" ".join(words[-2:])) <= 13 else words[-1]
        n_l3 = len(l3.split())
        rem = words[:-n_l3]
        # Prefer splitting right before Vietnamese twist connectors ("ai ngờ", "không ngờ", "hoá ra", "thì ra", "ngờ đâu")
        rem_lower = [w.lower() for w in rem]
        pivot_idx = None
        for idx in range(2, len(rem) - 1):
            pair = f"{rem_lower[idx]} {rem_lower[idx + 1]}" if idx + 1 < len(rem_lower) else ""
            if pair in {"ai ngờ", "không ngờ", "hoá ra", "hóa ra", "thì ra", "ngờ đâu", "bất ngờ", "đến khi", "ngày lộ"} or rem_lower[idx] in {"nhưng", "bỗng"}:
                pivot_idx = idx
                break
        split_k = pivot_idx if pivot_idx is not None else max(2, min(5, int(round(len(rem) * 0.58))))
        l1 = " ".join(rem[:split_k])
        l2 = " ".join(rem[split_k:]) or "ai ngờ lại là"
    elif len(words) >= 4:
        l1 = " ".join(words[:-2])
        l2 = "ai ngờ chính là"
        l3 = " ".join(words[-2:])
    else:
        l1 = "Bị coi thường ruồng bỏ"
        l2 = "ai ngờ thân phận là"
        l3 = clean_t[:14]
    return {"line1": l1, "line2": l2, "line3": l3.upper(), "badge": badge_text, "style_id": style_id}


def _draw_brush_ribbon(canvas: Image.Image, cx: int, cy: int, w_box: int, h_box: int, fill_rgba: tuple[int, int, int, int], border_rgba: tuple[int, int, int, int]) -> None:
    ov = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    x0, y0 = cx - w_box // 2, cy - h_box // 2
    x1, y1 = cx + w_box // 2, cy + h_box // 2
    # Painted torn brush-stroke polygon ends
    pts = [
        (x0 + 14, y0),
        (x1 - 10, y0 - 2),
        (x1 + 16, cy - h_box // 5),
        (x1 + 4, cy + h_box // 6),
        (x1 + 14, y1),
        (x0 - 10, y1 + 2),
        (x0 - 18, cy + h_box // 5),
        (x0 - 5, cy - h_box // 6),
    ]
    dr.polygon([(px + 3, py + 5) for px, py in pts], fill=(0, 0, 0, 155))
    dr.polygon(pts, fill=fill_rgba, outline=border_rgba)
    canvas.alpha_composite(ov)


def _draw_golden_crown(canvas: Image.Image, cx: int, bottom_y: int, crown_w: int) -> None:
    ov = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    cw = max(36, crown_w)
    ch = int(cw * 0.62)
    x0, x1 = cx - cw // 2, cx + cw // 2
    y_base = bottom_y
    y_top = bottom_y - ch
    poly = [
        (x0 + 4, y_base),
        (x0 - 4, y_top + int(ch * 0.22)),
        (cx - cw // 4, y_base - int(ch * 0.38)),
        (cx, y_top),
        (cx + cw // 4, y_base - int(ch * 0.38)),
        (x1 + 4, y_top + int(ch * 0.22)),
        (x1 - 4, y_base),
    ]
    dr.polygon([(px + 2, py + 3) for px, py in poly], fill=(20, 10, 0, 190))
    dr.polygon(poly, fill=(255, 210, 48, 255), outline=(120, 58, 6, 255))
    dr.rectangle([x0 + 3, y_base - 7, x1 - 3, y_base], fill=(245, 158, 11, 255), outline=(120, 58, 6, 255))
    for jx, jy, col in [
        (cx, y_top - 4, (254, 240, 138, 255)),
        (x0 - 4, y_top + int(ch * 0.20), (254, 240, 138, 255)),
        (x1 + 4, y_top + int(ch * 0.20), (254, 240, 138, 255)),
        (cx, y_base - int(ch * 0.22), (239, 68, 68, 255)),
    ]:
        dr.ellipse([jx - 5, jy - 5, jx + 5, jy + 5], fill=col, outline=(120, 53, 15, 255))
    canvas.alpha_composite(ov)


def _draw_3d_extruded_title(
    canvas: Image.Image,
    cx: int,
    cy: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    top_rgb: tuple[int, int, int],
    bot_rgb: tuple[int, int, int],
    depth_rgb: tuple[int, int, int],
    glow_rgba: tuple[int, int, int, int],
    depth_px: int = 8,
) -> tuple[int, int, int, int]:
    w, h = canvas.size
    probe_dr = ImageDraw.Draw(canvas)
    bb = probe_dr.textbbox((0, 0), text, font=font, stroke_width=6)
    tw, th = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
    tx = cx - tw // 2 - bb[0]
    ty = cy - th // 2 - bb[1]

    # Outer glow layer
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g_dr = ImageDraw.Draw(glow_layer)
    g_dr.text((tx, ty), text, font=font, fill=glow_rgba, stroke_width=14, stroke_fill=glow_rgba)
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(11))
    canvas.alpha_composite(glow_layer)

    # 3D bevel depth extrusion
    ext_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    e_dr = ImageDraw.Draw(ext_layer)
    for d in range(depth_px, 0, -1):
        shade = tuple(max(0, int(c * (0.55 + 0.45 * (1.0 - d / max(1, depth_px))))) for c in depth_rgb) + (255,)
        e_dr.text((tx + d // 2, ty + d), text, font=font, fill=shade, stroke_width=7, stroke_fill=(12, 8, 6, 250))
    canvas.alpha_composite(ext_layer)

    # Metallic vertical gradient face masked by glyph alpha
    mask = Image.new("L", (tw + 24, th + 24), 0)
    m_dr = ImageDraw.Draw(mask)
    m_dr.text((12 - bb[0], 12 - bb[1]), text, font=font, fill=255)

    grad = np.zeros((th + 24, tw + 24, 4), dtype=np.uint8)
    ys = np.linspace(0.0, 1.0, th + 24, dtype=np.float32)[:, None]
    # Add specular horizon highlight near 42% height
    shine = np.exp(-((ys - 0.38) ** 2) / 0.018) * 58.0
    for c_i in range(3):
        col = top_rgb[c_i] * (1.0 - ys) + bot_rgb[c_i] * ys + shine
        grad[:, :, c_i] = np.clip(col, 0, 255).astype(np.uint8)
    grad[:, :, 3] = np.asarray(mask, dtype=np.uint8)

    stroke_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    s_dr = ImageDraw.Draw(stroke_layer)
    s_dr.text((tx, ty), text, font=font, fill=(0, 0, 0, 0), stroke_width=6, stroke_fill=(24, 12, 6, 255))
    canvas.alpha_composite(stroke_layer)

    face_im = Image.fromarray(grad, mode="RGBA")
    canvas.alpha_composite(face_im, dest=(cx - tw // 2 - 12, cy - th // 2 - 12))
    return cx - tw // 2, cy - th // 2, tw, th


def generate_viral_drama_poster(
    out_path: Path,
    line1_ribbon: str,
    line2_bridge: str,
    line3_hero: str,
    style_id: str = "co_trang",
    badge_bottom: str = "TRỌN BỘ",
    episode_corner_label: str = "",
    orientation: Literal["vertical_9_16", "horizontal_16_9_reels_safe"] = "vertical_9_16",
    background_image_path: Optional[Path] = None,
    source_video_path: Optional[Path] = None,
) -> Path:
    """
    Renders a broadcast-grade Vietnamese short-drama poster in <0.4s locally on Mac:
    - `vertical_9_16`: 1080×1920 full vertical poster (characters upper 62%, 3D title stack lower 38%).
    - `horizontal_16_9_reels_safe`: 1920×1080 where subject & entire 3D title stack stay inside the
      central 32% column (`~610px`) with blurred atmospheric wings on left/right so Facebook Reels
      9:16 center-crops NEVER cut off a single character or face!
    """
    is_vert = orientation == "vertical_9_16"
    W, H = (1080, 1920) if is_vert else (1920, 1080)

    src_im: Optional[Image.Image] = None
    if background_image_path and background_image_path.exists():
        try:
            src_im = Image.open(background_image_path).convert("RGB")
        except Exception:
            src_im = None

    if src_im is None and source_video_path and source_video_path.exists():
        ffmpeg, _ = ensure_ffmpeg()
        info = get_media_info(source_video_path)
        t_grab = max(1.0, float(info.get("duration") or 12.0) * 0.14)
        tmp_f = out_path.with_name(f"poster_src_{uuid.uuid4().hex[:5]}.jpg")
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-ss", f"{t_grab:.2f}", "-i", str(source_video_path), "-frames:v", "1", str(tmp_f)],
            capture_output=True,
        )
        if tmp_f.exists():
            try:
                src_im = Image.open(tmp_f).convert("RGB")
            finally:
                tmp_f.unlink(missing_ok=True)

    if src_im is None:
        # Rich dramatic gradient studio backdrop when previewing without source media
        arr = np.zeros((H, W, 3), dtype=np.uint8)
        yy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, W, dtype=np.float32)[None, :]
        rad = np.clip(1.0 - 0.65 * (xx * xx + (yy - 0.35) ** 2), 0.0, 1.0)
        arr[:, :, 0] = np.clip(28 + 115 * rad, 0, 255).astype(np.uint8)
        arr[:, :, 1] = np.clip(16 + 42 * rad, 0, 255).astype(np.uint8)
        arr[:, :, 2] = np.clip(38 + 75 * (1.0 - yy), 0, 255).astype(np.uint8)
        src_im = Image.fromarray(arr, mode="RGB")

    # Compose background canvas
    if is_vert:
        base_rgb = ImageOps.fit(src_im, (W, H), Image.LANCZOS)
        base_rgb = ImageEnhance.Contrast(ImageEnhance.Color(base_rgb).enhance(1.18)).enhance(1.08)
    else:
        # DramaHub 1.0.16 Horizontal Reels-Safe Layout: blurred atmospheric wings + crisp centered subject column!
        wings = ImageEnhance.Brightness(
            ImageOps.fit(src_im, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(34))
        ).enhance(0.48)
        center_w = int(W * 0.36)  # ~690px central portrait safe strip
        fg_strip = ImageOps.fit(src_im, (center_w, H), Image.LANCZOS)
        fg_strip = ImageEnhance.Contrast(ImageEnhance.Color(fg_strip).enhance(1.18)).enhance(1.08)
        # Soft feather mask on left/right edges of central column
        m_arr = np.ones((H, center_w), dtype=np.float32) * 255.0
        feather = 44
        ramp = np.linspace(0.0, 255.0, feather, dtype=np.float32)
        m_arr[:, :feather] = ramp[None, :]
        m_arr[:, -feather:] = ramp[::-1][None, :]
        wings.paste(fg_strip, ((W - center_w) // 2, 0), Image.fromarray(m_arr.astype(np.uint8), mode="L"))
        base_rgb = wings

    canvas = base_rgb.convert("RGBA")

    # Cinematic bottom vignette so 3-line typography pops without covering faces in upper 60%
    vig = np.zeros((H, W, 4), dtype=np.uint8)
    yy = np.linspace(0.0, 1.0, H, dtype=np.float32)
    alpha_y = np.clip(np.maximum(0.0, (yy - 0.44) / 0.56) ** 1.35 * 228.0, 0, 232).astype(np.uint8)
    vig[:, :, 0] = 10
    vig[:, :, 1] = 7
    vig[:, :, 2] = 12
    vig[:, :, 3] = alpha_y[:, None]
    canvas.alpha_composite(Image.fromarray(vig, mode="RGBA"))

    # Style palette presets
    palettes = {
        "co_trang": {
            "ribbon_fill": (185, 22, 28, 238),
            "ribbon_border": (253, 224, 71, 235),
            "l1_col": (254, 240, 138, 255),
            "l2_col": (255, 255, 255, 255),
            "l2_glow": (34, 211, 238, 215),
            "hero_top": (255, 247, 175),
            "hero_bot": (217, 119, 6),
            "hero_depth": (110, 48, 8),
            "hero_glow": (250, 204, 21, 180),
            "crown": True,
            "spark_col": (254, 240, 138, 210),
        },
        "bao_thu": {
            "ribbon_fill": (127, 17, 22, 244),
            "ribbon_border": (251, 146, 60, 235),
            "l1_col": (255, 255, 255, 255),
            "l2_col": (254, 215, 170, 255),
            "l2_glow": (239, 68, 68, 225),
            "hero_top": (255, 228, 180),
            "hero_bot": (220, 38, 38),
            "hero_depth": (69, 10, 10),
            "hero_glow": (249, 115, 22, 195),
            "crown": False,
            "spark_col": (251, 146, 60, 220),
        },
        "hao_mon": {
            "ribbon_fill": (24, 24, 38, 238),
            "ribbon_border": (250, 204, 21, 240),
            "l1_col": (254, 249, 195, 255),
            "l2_col": (255, 255, 255, 255),
            "l2_glow": (244, 114, 182, 195),
            "hero_top": (255, 252, 230),
            "hero_bot": (234, 179, 8),
            "hero_depth": (82, 62, 14),
            "hero_glow": (253, 224, 71, 175),
            "crown": False,
            "spark_col": (254, 249, 195, 220),
        },
        "gia_dinh": {
            "ribbon_fill": (190, 24, 93, 232),
            "ribbon_border": (255, 255, 255, 235),
            "l1_col": (255, 255, 255, 255),
            "l2_col": (254, 240, 138, 255),
            "l2_glow": (244, 114, 182, 210),
            "hero_top": (255, 245, 200),
            "hero_bot": (244, 63, 94),
            "hero_depth": (112, 26, 55),
            "hero_glow": (251, 113, 133, 185),
            "crown": False,
            "spark_col": (253, 164, 175, 210),
        },
    }
    pal = palettes.get(style_id, palettes["co_trang"])

    # Safe column width: 88% on vertical 9:16; strictly 29% (~556px) on horizontal 16:9 so Reels 9:16 crop keeps 100% of text!
    safe_col_w = int(W * 0.88) if is_vert else int(W * 0.295)
    cx = W // 2

    # Subtle glowing ring + floating particles behind title zone
    fx_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fx_dr = ImageDraw.Draw(fx_layer)
    ring_r = int(min(safe_col_w, H) * 0.27)
    ring_cy = int(H * (0.77 if is_vert else 0.74))
    fx_dr.ellipse([cx - ring_r, ring_cy - int(ring_r * 0.55), cx + ring_r, ring_cy + int(ring_r * 0.55)], outline=pal["spark_col"], width=4)
    rng = np.random.default_rng(202612)
    for _ in range(28):
        sx = int(cx + rng.integers(-safe_col_w // 2, safe_col_w // 2))
        sy = int(rng.integers(int(H * 0.56), int(H * 0.94)))
        sr_px = int(rng.integers(2, 6))
        fx_dr.ellipse([sx - sr_px, sy - sr_px, sx + sr_px, sy + sr_px], fill=pal["spark_col"])
    fx_layer = fx_layer.filter(ImageFilter.GaussianBlur(1.5))
    canvas.alpha_composite(fx_layer)

    dr = ImageDraw.Draw(canvas)

    def _fit_single_line(txt: str, start_sz: int, max_px: int, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        sz = start_sz
        while sz > 18:
            f = _load_drama_font(sz, italic=italic)
            bb = dr.textbbox((0, 0), txt, font=f)
            if (bb[2] - bb[0]) <= max_px:
                return f
            sz = int(sz * 0.91)
        return _load_drama_font(18, italic=italic)

    l1_txt = (line1_ribbon or "Bí mật thân phận").strip()
    l2_txt = (line2_bridge or "ai ngờ chính là").strip()
    l3_txt = (line3_hero or "LONG VƯƠNG").strip()

    y_l1 = int(H * (0.645 if is_vert else 0.61))
    y_l2 = int(H * (0.715 if is_vert else 0.695))
    y_l3 = int(H * (0.805 if is_vert else 0.80))
    y_badge = int(H * (0.905 if is_vert else 0.915))

    # Line 1: Painted Brush Ribbon
    f_l1 = _fit_single_line(l1_txt, int(H * (0.032 if is_vert else 0.040)), int(safe_col_w * 0.88), italic=False)
    bb1 = dr.textbbox((0, 0), l1_txt, font=f_l1)
    w1, h1 = bb1[2] - bb1[0], bb1[3] - bb1[1]
    _draw_brush_ribbon(canvas, cx, y_l1, w1 + 56, h1 + 26, pal["ribbon_fill"], pal["ribbon_border"])
    dr = ImageDraw.Draw(canvas)
    dr.text((cx - w1 // 2 - bb1[0], y_l1 - h1 // 2 - bb1[1]), l1_txt, font=f_l1, fill=pal["l1_col"], stroke_width=3, stroke_fill=(15, 10, 10, 250))

    # Line 2: Glowing Italic Bridge
    f_l2 = _fit_single_line(l2_txt, int(H * (0.030 if is_vert else 0.038)), int(safe_col_w * 0.88), italic=True)
    bb2 = dr.textbbox((0, 0), l2_txt, font=f_l2)
    w2, h2 = bb2[2] - bb2[0], bb2[3] - bb2[1]
    g2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(g2).text((cx - w2 // 2 - bb2[0], y_l2 - h2 // 2 - bb2[1]), l2_txt, font=f_l2, fill=pal["l2_glow"], stroke_width=8, stroke_fill=pal["l2_glow"])
    canvas.alpha_composite(g2.filter(ImageFilter.GaussianBlur(6)))
    dr = ImageDraw.Draw(canvas)
    dr.text((cx - w2 // 2 - bb2[0], y_l2 - h2 // 2 - bb2[1]), l2_txt, font=f_l2, fill=pal["l2_col"], stroke_width=3, stroke_fill=(10, 14, 24, 245))

    # Line 3: Large 3D Metallic Beveled Hero Text + Optional Golden Crown
    f_l3 = _fit_single_line(l3_txt, int(H * (0.068 if is_vert else 0.082)), int(safe_col_w * 0.94), italic=False)
    hx, hy, hw, hh = _draw_3d_extruded_title(
        canvas, cx, y_l3, l3_txt, f_l3,
        top_rgb=pal["hero_top"], bot_rgb=pal["hero_bot"], depth_rgb=pal["hero_depth"], glow_rgba=pal["hero_glow"],
        depth_px=max(6, int(H * 0.0055)),
    )
    if pal["crown"]:
        _draw_golden_crown(canvas, hx + min(hw // 4, 52), hy + 6, crown_w=max(46, int(hh * 0.56)))

    # Line 4: Bottom Ornate / Pill Badge (`TRỌN BỘ` / `MÙA 1`)
    b_txt = (badge_bottom or "").strip()
    if b_txt:
        dr = ImageDraw.Draw(canvas)
        f_b = _fit_single_line(b_txt.upper(), int(H * (0.024 if is_vert else 0.032)), int(safe_col_w * 0.7))
        bbb = dr.textbbox((0, 0), b_txt.upper(), font=f_b)
        bw, bh = bbb[2] - bbb[0], bbb[3] - bbb[1]
        px, py = 28, 12
        dr.rounded_rectangle(
            [cx - bw // 2 - px, y_badge - bh // 2 - py, cx + bw // 2 + px, y_badge + bh // 2 + py],
            radius=(bh + py * 2) // 2,
            fill=(18, 14, 12, 225),
            outline=pal["ribbon_border"],
            width=3,
        )
        dr.text((cx - bw // 2 - bbb[0], y_badge - bh // 2 - bbb[1]), b_txt.upper(), font=f_b, fill=pal["l1_col"])

    # Top-Left Episode Corner Pill (`TẬP 1/8` or `TẬP 1`)
    ep_lbl = (episode_corner_label or "").strip()
    if ep_lbl:
        dr = ImageDraw.Draw(canvas)
        f_ep = _load_drama_font(int(H * (0.028 if is_vert else 0.038)))
        ebb = dr.textbbox((0, 0), ep_lbl.upper(), font=f_ep)
        ew, eh = ebb[2] - ebb[0], ebb[3] - ebb[1]
        ex0 = int(W * 0.035) if is_vert else (W - safe_col_w) // 2
        ey0 = int(H * 0.035)
        dr.rounded_rectangle([ex0, ey0, ex0 + ew + 36, ey0 + eh + 20], radius=14, fill=(220, 38, 38, 245), outline=(254, 240, 138, 245), width=3)
        dr.text((ex0 + 18 - ebb[0], ey0 + 10 - ebb[1]), ep_lbl.upper(), font=f_ep, fill=(255, 255, 255, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, "JPEG", quality=93)
    return out_path


# ==============================================================================
# 6. SILENCE-AWARE EPISODE SPLITTER, 3S CLIMAX COLD-OPEN HOOK & MARQUEE RENDERER
# ==============================================================================
def plan_silence_episode_cuts(
    total_duration: float,
    segments: list[SegmentItem],
    target_ep_minutes: float = 3.5,
    threads_reels_safe_4m50: bool = True,
) -> list[tuple[float, float]]:
    """
    DramaHub 1.0.11 + 1.0.23 Silence-Aware Episode Cutter:
    Splits a long drama into [(start_s, end_s), ...] episodes strictly inside inter-sentence silence gaps
    so no sentence is ever chopped in half, and enforces <= 288s (4m48s) when `threads_reels_safe_4m50=True`.
    """
    max_cap = 288.0 if threads_reels_safe_4m50 else 1800.0
    target_len = min(max_cap, max(45.0, float(target_ep_minutes) * 60.0))
    if total_duration <= min(max_cap, target_len * 1.28):
        return [(0.0, round(total_duration, 3))]

    spans = sorted((float(s.start), float(s.end)) for s in segments if s.end > s.start)
    gaps: list[tuple[float, float]] = []  # (midpoint_sec, gap_width_sec)
    last_end: Optional[float] = None
    for a, b in spans:
        if last_end is not None and a - last_end >= 0.14:
            gaps.append(((last_end + a) * 0.5, a - last_end))
        last_end = b if last_end is None else max(last_end, b)

    cuts: list[float] = [0.0]
    cur = 0.0
    while total_duration - cur > min(max_cap, target_len * 1.22):
        ideal = cur + target_len
        hi_bound = min(cur + max_cap - 4.0, cur + target_len * 1.18)
        lo_bound = cur + target_len * 0.72
        cands = [(g_mid, g_w) for g_mid, g_w in gaps if lo_bound <= g_mid <= hi_bound]
        if cands:
            # Prefer wider silence pauses near ideal target
            chosen = min(cands, key=lambda item: abs(item[0] - ideal) - min(1.2, item[1]) * 4.0)[0]
        else:
            chosen = min(ideal, cur + max_cap - 4.0)
        cuts.append(round(chosen, 3))
        cur = chosen

    cuts.append(round(total_duration, 3))
    return [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1) if cuts[i + 1] - cuts[i] >= 8.0]


_CLIMAX_CONFLICT_RE = re.compile(
    r"\b(?:ly hôn|quỳ xuống|cút|lật mặt|tỷ phú|chủ tịch|tổng tài|thân phận|báo thù|hối hận|phản bội|ngoại tình|tát|không ngờ|sốc|cứu|chết|hệ thống|long vương|thần y)\b|[!？！]",
    re.IGNORECASE,
)


def select_episode_climax_hook(
    ep_segments: list[SegmentItem],
    ep_start: float,
    ep_end: float,
    drama_title_vi: str,
) -> dict[str, Any]:
    """Picks the highest-drama 3.0s moment inside an episode and builds 3-tier hook text (`lead`, `punch`, `tail`)."""
    best_t = min(max(ep_start + 3.0, ep_start + (ep_end - ep_start) * 0.45), max(ep_start, ep_end - 3.5))
    best_line = drama_title_vi
    best_score = -1.0

    for s in ep_segments:
        if s.start < ep_start + 2.5 or s.start > ep_end - 3.5:
            continue
        txt = (s.vi_text or "").strip()
        if len(txt) < 8:
            continue
        sc = len(_CLIMAX_CONFLICT_RE.findall(txt)) * 3.0 + (1.5 if "!" in txt or "?" in txt else 0.0) + min(2.0, len(txt) / 28.0)
        if sc > best_score:
            best_score = sc
            best_t = s.start
            best_line = txt

    words = [w for w in re.split(r"\s+", re.sub(r"[^\w\sÀ-ỹ]", " ", best_line)) if w]
    if len(words) >= 6:
        lead = " ".join(words[:3])
        punch = " ".join(words[3:6]).upper()
        tail = (" ".join(words[6:12]) + "...") if len(words) > 6 else "Xem cái kết cực gắt..."
    else:
        lead = "Khoảnh khắc gay cấn"
        punch = (best_line[:22] or "CÚ NGOẶT BẤT NGỜ").upper()
        tail = "Xem tiếp diễn biến..."

    return {"hook_start_sec": round(best_t, 2), "lead": lead[:34], "punch": punch[:26], "tail": tail[:46]}


def _ass_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def _clean_ass_txt(txt: str) -> str:
    return re.sub(r"\s+", " ", (txt or "")).replace("{", "(").replace("}", ")").replace("\\", "/").strip()


def write_drama_overlay_decor_ass(
    base_ass_path: Path,
    out_ass_path: Path,
    width: int,
    height: int,
    total_dur: float,
    top_drama_title: str = "",
    episode_badge: str = "",
    channel_marquee_text: str = "",
) -> Path:
    r"""
    Appends DramaHub 1.0.23 + 1.0.24 broadcast overlays onto the styled subtitle ASS file:
    1. Persistent Top Drama Title Bar (semi-transparent rounded pill with gold accent).
    2. Persistent Top-Left `TẬP k/N` red badge (DramaHub 1.0.23).
    3. Single-Line Uppercase Scrolling Channel Marquee every 5 minutes (`WrapStyle: 2` + `\q2` so long text NEVER wraps into 2 lines — DramaHub 1.0.24 fix!).
    """
    raw_ass = base_ass_path.read_text(encoding="utf-8") if base_ass_path.exists() else ""
    font_name = ass_font_name()
    min_dim = min(width, height)
    t_clean_preview = _clean_ass_txt(top_drama_title)[:60] if top_drama_title.strip() else ""
    title_fs = max(
        18,
        min(
            max(24, int(min_dim * 0.036)),
            int((width - 96) / max(16.0, (len(t_clean_preview) + 4) * 0.56)),
        ),
    )
    ep_fs = max(22, int(min_dim * 0.032))
    marq_fs = max(22, int(min_dim * 0.030))

    extra_styles = (
        f"Style: DHTitleBar,{font_name},{title_fs},&H0028EAFF,&H00FFFFFF,&H00101010,&H880A0E18,-1,0,0,0,100,100,0.5,0,3,10,0,8,40,40,{int(height * 0.075)},1\n"
        f"Style: DHEpBadge,{font_name},{ep_fs},&H00FFFFFF,&H00FFFFFF,&H001818C8,&HB41818D8,-1,0,0,0,100,100,0.8,0,3,9,0,7,26,26,26,1\n"
        f"Style: DHMarquee,{font_name},{marq_fs},&H00B4F8FF,&H00FFFFFF,&H00080808,&H64000000,-1,0,0,0,100,100,1.0,0,1,3,1,8,0,0,12,1\n"
    )

    extra_events: list[str] = []
    t_end = _ass_ts(total_dur + 5.0)
    if top_drama_title.strip():
        t_clean = _clean_ass_txt(top_drama_title)[:60]
        extra_events.append(f"Dialogue: 4,0:00:00.00,{t_end},DHTitleBar,,0,0,0,,  {t_clean}  ")
    if episode_badge.strip():
        ep_clean = _clean_ass_txt(episode_badge.upper())[:24]
        extra_events.append(f"Dialogue: 5,0:00:00.00,{t_end},DHEpBadge,,0,0,0,,  {ep_clean}  ")
    if channel_marquee_text.strip():
        mq = _clean_ass_txt(channel_marquee_text).upper()
        # Scroll right-to-left on a single non-wrapping line (\q2) at the very top every 300s (5m)
        t_cursor = 2.0
        travel_s = max(11.0, min(20.0, len(mq) * 0.24))
        x_start = width + int(len(mq) * marq_fs * 0.35)
        x_end = -int(len(mq) * marq_fs * 0.75)
        y_mq = int(height * 0.022)
        while t_cursor < total_dur - 4.0:
            t0_s = _ass_ts(t_cursor)
            t1_s = _ass_ts(min(total_dur, t_cursor + travel_s))
            extra_events.append(
                f"Dialogue: 6,{t0_s},{t1_s},DHMarquee,,0,0,0,,{{\\q2\\move({x_start},{y_mq},{x_end},{y_mq})}}{mq}"
            )
            t_cursor += 300.0

    if "[V4+ Styles]" in raw_ass and "[Events]" in raw_ass:
        patched = raw_ass.replace("\n[Events]", "\n" + extra_styles + "\n[Events]", 1)
        patched = patched.rstrip() + "\n" + "\n".join(extra_events) + "\n"
    else:
        patched = (
            f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
            f"[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            f"Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"{extra_styles}\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(extra_events)
            + "\n"
        )
    out_ass_path.write_text(patched, encoding="utf-8")
    return out_ass_path


def write_cold_open_hook_ass(
    ass_path: Path,
    width: int,
    height: int,
    hook_info: dict[str, Any],
    ep_label: str,
    hook_dur: float = 3.0,
) -> Path:
    font_name = ass_font_name()
    base_fs = max(34, int(min(width, height) * 0.064))
    punch_fs = int(base_fs * 1.28)
    tail_fs = int(base_fs * 0.74)
    ep_fs = max(24, int(base_fs * 0.58))

    lead = _clean_ass_txt(str(hook_info.get("lead") or ""))
    punch = _clean_ass_txt(str(hook_info.get("punch") or ""))
    tail = _clean_ass_txt(str(hook_info.get("tail") or ""))
    end_ts = _ass_ts(hook_dur)
    cx = width // 2
    y_mid = int(height * 0.44)

    content = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
        f"[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        f"Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: HK,{font_name},{base_fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,5,2,5,40,40,0,1\n"
        f"Style: HKEP,{font_name},{ep_fs},&H00FFFFFF,&H00FFFFFF,&H001818D8,&HC81818D8,-1,0,0,0,100,100,1,0,3,10,0,8,30,30,{int(height * 0.168)},1\n\n"
        f"[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 2,0:00:00.00,{end_ts},HKEP,,0,0,0,,  {_clean_ass_txt(ep_label)} • XEM NGAY  \n"
        f"Dialogue: 3,0:00:00.00,{end_ts},HK,,0,0,0,,{{\\pos({cx},{y_mid - punch_fs})\\fs{base_fs}\\fad(100,0)}}{lead}\n"
        f"Dialogue: 4,0:00:00.20,{end_ts},HK,,0,0,0,,{{\\pos({cx},{y_mid})\\fs{punch_fs}\\1c&H0018D8FF&\\fscx135\\fscy135\\t(0,180,\\fscx100\\fscy100)}}{punch}\n"
        f"Dialogue: 3,0:00:00.55,{end_ts},HK,,0,0,0,,{{\\pos({cx},{y_mid + int(punch_fs * 0.95)})\\fs{tail_fs}\\fad(120,0)}}{tail}\n"
    )
    ass_path.write_text(content, encoding="utf-8")
    return ass_path


# ==============================================================================
# 7. END-TO-END AUTO DRAMA FACTORY (`DramaAutoRequest` & `DramaHubJobManager`)
# ==============================================================================
class DramaAutoRequest(BaseModel):
    title: str = ""
    source_url: str = ""
    local_video_path: str = ""
    source_lang: str = "zh"
    target_lang: str = "vi"
    whisper_model: str = "large-v3-turbo"

    # Voice & Pronoun Matrix
    male_voice_id: str = "vi-VN-BinhBossMale"
    female_voice_id: str = "vi-VN-CapCutSweetGirl"
    child_voice_id: str = "vi-VN-CapCutTeenGirl"
    auto_pitch_cast: bool = True
    review_pronouns: bool = True
    glossary_notes: str = ""
    bgm_duck_volume: float = Field(default=0.22, ge=0.0, le=0.8)

    # Framing, Auto Sub-Blur, Auto Bilibili Logo Cover, Title Bar & Marquee
    target_aspect: Literal["vertical_9_16", "horizontal_16_9", "keep_original"] = "vertical_9_16"
    auto_blur_Chinese_sub: bool = True
    auto_cover_bili_watermark: bool = True
    logo_path: str = ""
    subtitle_theme: str = "tiktok_karaoke_gold"
    subtitle_font_scale: float = Field(default=1.0, ge=0.5, le=1.6)
    show_top_title_bar: bool = True
    channel_marquee_text: str = ""

    # Poster, Cold-Open Hook, Smart Episode Splitting & Auto-Publish
    poster_style: Literal["co_trang", "bao_thu", "hao_mon", "gia_dinh"] = "co_trang"
    auto_generate_poster: bool = True
    cold_open_climax_3s: bool = True
    split_episodes: bool = True
    episode_minutes: float = Field(default=3.5, ge=1.0, le=30.0)
    threads_reels_safe_4m50: bool = True
    stamp_episode_badge: bool = True
    auto_queue_publish: bool = False
    publish_platforms: list[Literal["facebook", "youtube", "tiktok", "telegram", "webhook"]] = Field(default_factory=list)
    publish_gap_minutes: int = Field(default=30, ge=10, le=360)


class DramaEpisodeOutput(BaseModel):
    ep_num: int
    ep_label: str
    title: str
    duration_sec: float
    video_url: str
    saved_video_path: str
    poster_url: str = ""
    saved_poster_path: str = ""
    viral_caption: str = ""


class DramaAutoJobStatus(BaseModel):
    drama_id: str
    status: Literal["queued", "running", "completed", "failed"]
    stage: str = "queued"
    progress: int = 0
    message: str = ""
    title_zh: str = ""
    title_vi: str = ""
    cast_summary: str = ""
    detect_summary: str = ""
    detect_preview_url: str = ""
    poster_url: str = ""
    saved_poster_path: str = ""
    master_video_url: str = ""
    saved_master_path: str = ""
    episodes: list[DramaEpisodeOutput] = Field(default_factory=list)
    publish_batch_id: str = ""
    created_at: float = 0.0
    error: Optional[str] = None


def build_viral_drama_reels_caption(title_vi: str, ep_num: int, total_eps: int, hook_summary: str = "") -> str:
    """DramaHub 1.0.15 + 1.0.11 viral Reels caption (<400 chars: Title + 1-sentence summary + open question + 3 hashtags)."""
    ep_tag = f" – Tập {ep_num}/{total_eps}" if total_eps > 1 else " (Trọn Bộ)"
    questions = [
        "Theo bạn tập sau màn lật mặt này sẽ đi tới đâu? Để lại bình luận nhé!",
        "Nếu ở trong hoàn cảnh này bạn sẽ tha thứ hay phản đòn tới cùng?",
        "Xem tới đoạn này ai cũng bất ngờ, bạn đoán thân phận thật sự là gì?",
    ]
    q = questions[(ep_num - 1) % len(questions)]
    tail_note = " Bấm Theo dõi trang để xem Tập sau lên sớm nhé!" if ep_num < total_eps else ""
    lead = (hook_summary or "Diễn biến ngày càng kịch tính không thể rời mắt.").strip()
    cap = f"🎬 {title_vi}{ep_tag}\n{lead[:130]}\n💬 {q}{tail_note}\n#phimngan #phimtrungquoc #novacut"
    return cap[:395]


def _render_drama_video_ffmpeg(
    in_video: Path,
    dub_wav: Path,
    ass_file: Path,
    out_mp4: Path,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    blur_sub: bool,
    sub_y: float,
    sub_h: float,
    cover_wm: bool,
    wm_box: dict[str, float],
    logo_path: Optional[Path],
) -> Path:
    """Single-pass hardware-accelerated M1 VideoToolbox renderer: Sub-Blur + Watermark Cover/Logo + Blur-Pad Reframe + ASS."""
    ffmpeg, _ = ensure_ffmpeg()
    use_hw = ffmpeg_has_encoder("h264_videotoolbox")
    fc: list[str] = []
    v_cur = "[0:v:0]"

    # 1. Blur original hardcoded Chinese subtitle band on source frame
    if blur_sub and sub_h > 0.02:
        bx = int(src_w * 0.05)
        bw = max(64, int(src_w * 0.90) // 2 * 2)
        by = max(0, min(src_h - 32, int(src_h * sub_y)))
        bh = max(24, min(src_h - by, int(src_h * sub_h) // 2 * 2))
        fc.append(
            f"{v_cur}split=2[v_sb0][v_sb1];"
            f"[v_sb1]crop={bw}:{bh}:{bx}:{by},boxblur=16:2[v_sbp];"
            f"[v_sb0][v_sbp]overlay={bx}:{by}[v_sbout]"
        )
        v_cur = "[v_sbout]"

    # 2. Cover/blur original Bilibili corner watermark on source frame
    if cover_wm and logo_path is None:
        wx = max(0, min(src_w - 24, int(src_w * float(wm_box.get("x", 0.72)))))
        wy = max(0, min(src_h - 20, int(src_h * float(wm_box.get("y", 0.03)))))
        ww = max(24, min(src_w - wx, int(src_w * max(0.16, float(wm_box.get("w", 0.23)))) // 2 * 2))
        wh = max(18, min(src_h - wy, int(src_h * max(0.06, float(wm_box.get("h", 0.07)))) // 2 * 2))
        fc.append(
            f"{v_cur}split=2[v_wm0][v_wm1];"
            f"[v_wm1]crop={ww}:{wh}:{wx}:{wy},boxblur=14:2[v_wmp];"
            f"[v_wm0][v_wmp]overlay={wx}:{wy}[v_wmout]"
        )
        v_cur = "[v_wmout]"

    # 3. Aspect Ratio Conversion (DramaHub 1.0.18 optimization: skip blur-pad when source already matches target aspect!)
    same_aspect = abs((src_w / float(max(1, src_h))) - (out_w / float(max(1, out_h)))) < 0.06
    if same_aspect:
        fc.append(f"{v_cur}scale={out_w}:{out_h}:flags=bicubic,setsar=1[vfrm]")
    else:
        bg_w, bg_h = max(64, (out_w // 12) // 2 * 2), max(64, (out_h // 12) // 2 * 2)
        fc.append(
            f"{v_cur}split=2[v_fa][v_fb];"
            f"[v_fa]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},"
            f"boxblur=4:2,scale={out_w}:{out_h}:flags=bilinear,eq=brightness=-0.08[v_fbg];"
            f"[v_fb]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[v_ffg];"
            f"[v_fbg][v_ffg]overlay=(W-w)/2:(H-h)/2,setsar=1[vfrm]"
        )
    v_cur = "[vfrm]"

    # 4. Channel Logo Overlay placed precisely over watermark corner (trimming transparent margins automatically — DramaHub 1.0.24!)
    input_args = ["-i", str(in_video), "-i", str(dub_wav)]
    if logo_path is not None and logo_path.exists():
        trimmed_logo = out_mp4.with_name("logo_trimmed.png")
        try:
            lim = Image.open(logo_path).convert("RGBA")
            bbox = lim.split()[3].getbbox()
            if bbox:
                lim = lim.crop(bbox)
            lim.save(trimmed_logo, "PNG")
        except Exception:
            shutil.copyfile(logo_path, trimmed_logo)
        input_args += ["-i", str(trimmed_logo)]
        lw = max(64, int(min(out_w, out_h) * 0.17))
        is_left = float(wm_box.get("x", 0.72)) < 0.45
        pos_xy = "24:24" if is_left else "W-w-24:24"
        fc.append(f"[2:v]scale={lw}:-1,format=rgba[vlg];{v_cur}[vlg]overlay={pos_xy}:format=auto[vlgout]")
        v_cur = "[vlgout]"

    # 5. Burn styled subtitles + Title Bar + Marquee
    ass_expr = (
        f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
        if (MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf").exists()
        else f"ass={ass_file.name}"
    )
    fc.append(f"{v_cur}{ass_expr},format=yuv420p[vfinal]")

    enc_args = (
        ["-c:v", "h264_videotoolbox", "-realtime", "false", "-allow_sw", "1", "-q:v", "70", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if use_hw
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )
    cmd = [
        ffmpeg, "-y", "-nostats", "-loglevel", "error",
        *input_args,
        "-filter_complex", ";".join(fc),
        "-map", "[vfinal]", "-map", "1:a:0",
        *enc_args,
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, cwd=str(ass_file.parent), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return out_mp4


def _export_single_episode_clip(
    master_mp4: Path,
    jdir: Path,
    ep_idx: int,
    total_eps: int,
    s_sec: float,
    e_sec: float,
    out_w: int,
    out_h: int,
    ep_segments: list[SegmentItem],
    title_vi: str,
    use_cold_open_3s: bool,
    stamp_ep_badge: bool,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    use_hw = ffmpeg_has_encoder("h264_videotoolbox")
    enc_args = (
        ["-c:v", "h264_videotoolbox", "-realtime", "false", "-allow_sw", "1", "-q:v", "70", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
        if use_hw
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    )
    ep_label = f"TẬP {ep_idx}/{total_eps}" if total_eps > 1 else "TẬP 1"
    ep_dur = max(1.0, e_sec - s_sec)
    ep_out = jdir / f"ep_{ep_idx:02d}.mp4"

    body_mp4 = jdir / f"ep_body_{ep_idx:02d}.mp4"
    if stamp_ep_badge and total_eps > 1:
        badge_ass = jdir / f"ep_badge_{ep_idx:02d}.ass"
        write_drama_overlay_decor_ass(Path("/nonexistent"), badge_ass, out_w, out_h, ep_dur, "", ep_label, "")
        ass_expr = (
            f"ass={badge_ass.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if (MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf").exists()
            else f"ass={badge_ass.name}"
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-nostats", "-loglevel", "error",
                "-ss", f"{s_sec:.3f}", "-t", f"{ep_dur:.3f}", "-i", str(master_mp4),
                "-vf", f"{ass_expr},format=yuv420p",
                *enc_args, "-c:a", "aac", "-b:a", "192k",
                str(body_mp4),
            ],
            cwd=str(jdir),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    else:
        subprocess.run(
            [
                ffmpeg, "-y", "-nostats", "-loglevel", "error",
                "-ss", f"{s_sec:.3f}", "-t", f"{ep_dur:.3f}", "-i", str(master_mp4),
                "-c", "copy", "-movflags", "+faststart", str(body_mp4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    if not use_cold_open_3s or ep_dur < 12.0:
        body_mp4.replace(ep_out)
        return ep_out

    # Prepend 3.0s Climax Cold-Open Hook with 3-tier Pop-In ASS typography!
    hook_meta = select_episode_climax_hook(ep_segments, s_sec, e_sec, title_vi)
    hook_ass = jdir / f"ep_hook_{ep_idx:02d}.ass"
    write_cold_open_hook_ass(hook_ass, out_w, out_h, hook_meta, ep_label, 3.0)
    hook_mp4 = jdir / f"ep_hook_{ep_idx:02d}.mp4"
    ass_expr_h = (
        f"ass={hook_ass.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
        if (MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf").exists()
        else f"ass={hook_ass.name}"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-nostats", "-loglevel", "error",
            "-ss", f"{hook_meta['hook_start_sec']:.2f}", "-t", "3.00", "-i", str(master_mp4),
            "-vf", f"{ass_expr_h},format=yuv420p",
            *enc_args, "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            str(hook_mp4),
        ],
        cwd=str(jdir),
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    # Concat 3s hook + episode body cleanly via filter_complex or ts
    subprocess.run(
        [
            ffmpeg, "-y", "-nostats", "-loglevel", "error",
            "-i", str(hook_mp4), "-i", str(body_mp4),
            "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]",
            *enc_args, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(ep_out),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    hook_mp4.unlink(missing_ok=True)
    body_mp4.unlink(missing_ok=True)
    return ep_out


class DramaHubJobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, DramaAutoJobStatus] = {}
        self._load()

    def _jdir(self, drama_id: str) -> Path:
        d = DRAMAHUB_DIR / drama_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(self, job: DramaAutoJobStatus) -> None:
        (self._jdir(job.drama_id) / "drama_job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load(self) -> None:
        for jf in sorted(DRAMAHUB_DIR.glob("*/drama_job.json"), reverse=True)[:30]:
            try:
                j = DramaAutoJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                if j.status in ("queued", "running"):
                    j.status = "failed"
                    j.error = "Tiến trình bị gián đoạn khi khởi động lại máy chủ."
                self.jobs[j.drama_id] = j
            except Exception:
                continue

    def list_jobs(self) -> list[DramaAutoJobStatus]:
        return sorted(self.jobs.values(), key=lambda x: x.created_at, reverse=True)[:25]

    def get_job(self, drama_id: str) -> Optional[DramaAutoJobStatus]:
        return self.jobs.get(drama_id)

    def delete_job(self, drama_id: str) -> bool:
        entry = self.jobs.get(drama_id)
        if not entry or entry.status in ("queued", "running") or Path(drama_id).name != drama_id or drama_id in (".", ".."):
            return False
        removed = self.jobs.pop(drama_id, None) is not None
        shutil.rmtree(DRAMAHUB_DIR / drama_id, ignore_errors=True)
        return removed

    def start_job(
        self,
        req: DramaAutoRequest,
        uploaded_video_path: Optional[Path] = None,
        uploaded_logo_path: Optional[Path] = None,
    ) -> DramaAutoJobStatus:
        if not uploaded_video_path and not req.local_video_path.strip() and not req.source_url.strip():
            raise ValueError("Hãy chọn 1 phim từ tab Tìm Phim, chọn video từ Kho Tệp hoặc dán Link Bilibili / Douyin / YouTube!")

        drama_id = f"dh-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
        self._jdir(drama_id)
        job = DramaAutoJobStatus(
            drama_id=drama_id,
            status="running",
            stage="download",
            progress=4,
            message="🚀 Khởi tạo Xưởng Phim Ngắn Tự Động DramaHub A→Z...",
            title_zh=req.title,
            title_vi=req.title or "Phim Ngắn Lồng Tiếng Việt",
            created_at=time.time(),
        )
        self.jobs[drama_id] = job
        self._save(job)
        asyncio.create_task(self._run_pipeline(drama_id, req, uploaded_video_path, uploaded_logo_path))
        return job

    def _upd(self, drama_id: str, **kwargs: Any) -> None:
        j = self.jobs.get(drama_id)
        if not j:
            return
        for k, v in kwargs.items():
            setattr(j, k, v)
        self._save(j)

    async def _run_pipeline(
        self,
        drama_id: str,
        req: DramaAutoRequest,
        uploaded_video_path: Optional[Path],
        uploaded_logo_path: Optional[Path],
    ) -> None:
        jdir = self._jdir(drama_id)
        try:
            # STAGE 1: Acquire Video
            src_mp4 = jdir / "source.mp4"
            raw_title = req.title.strip()
            if uploaded_video_path and uploaded_video_path.exists():
                self._upd(drama_id, stage="download", progress=10, message="📥 Đang chuẩn hoá tệp phim tải lên...")
                await asyncio.to_thread(normalize_video_to_mp4, uploaded_video_path, src_mp4)
                raw_title = raw_title or uploaded_video_path.stem
            elif req.local_video_path.strip():
                lp = Path(req.local_video_path.strip()).expanduser().resolve()
                if not lp.exists():
                    raise FileNotFoundError(f"Không tìm thấy tệp video: {lp}")
                self._upd(drama_id, stage="download", progress=10, message=f"📥 Đang nạp phim từ Kho Tệp ({lp.name})...")
                await asyncio.to_thread(normalize_video_to_mp4, lp, src_mp4)
                raw_title = raw_title or lp.stem
            else:
                self._upd(drama_id, stage="download", progress=8, message="⬇️ Bước 1/6: Đang tải phim ngắn tốc độ cao (Bilibili / Douyin / YouTube)...")
                ck_mode = "cookies_file" if (LIVE_COOKIES_FILE.exists() and LIVE_COOKIES_FILE.stat().st_size > 24) else "coccoc"
                dl_mp4, dl_title = await asyncio.to_thread(
                    download_video_from_url,
                    req.source_url.strip(),
                    jdir,
                    lambda p, m: self._upd(drama_id, progress=min(22, 6 + int(p * 0.16)), message=f"⬇️ Bước 1/6: {m}"),
                    ck_mode,  # type: ignore[arg-type]
                )
                if dl_mp4 != src_mp4:
                    await asyncio.to_thread(normalize_video_to_mp4, dl_mp4, src_mp4)
                raw_title = raw_title or dl_title

            media_info = await asyncio.to_thread(get_media_info, src_mp4)
            total_dur = max(1.0, float(media_info.get("duration") or 30.0))
            src_w = max(160, int(media_info.get("width") or 1080))
            src_h = max(160, int(media_info.get("height") or 1920))

            title_vi = _polish_viral_vi_titles([raw_title])[0] if _CJK_RE.search(raw_title) else (raw_title or "Phim Ngắn Độc Quyền")
            self._upd(drama_id, title_zh=raw_title, title_vi=title_vi)

            # STAGE 2: Speech-to-Text + Word/Mouth-Open Onset Snap
            self._upd(drama_id, stage="transcribe", progress=25, message="🎧 Bước 2/6: Đang nghe lời thoại & căn chính xác mốc nhân vật mở miệng...")
            wav_16k = jdir / "speech_16k.wav"
            orig_44k = jdir / "orig_44k.wav"
            await asyncio.to_thread(prepare_clean_asr_audio_16k, src_mp4, wav_16k, orig_44k)
            segments, det_lang = await asyncio.to_thread(
                transcribe_audio,
                wav_16k,
                total_dur,
                req.whisper_model or "large-v3-turbo",
                req.source_lang,
                lambda p, m: self._upd(drama_id, progress=min(42, 25 + int(p * 0.17)), message=f"🎧 Bước 2/6: {m}"),
            )
            segments = await asyncio.to_thread(snap_segments_to_speech_onset, wav_16k, segments)
            if not segments:
                segments = [SegmentItem(id=1, start=0.5, end=min(4.0, total_dur), orig_text=raw_title, vi_text=title_vi)]

            # STAGE 3: Translation + F0 Multi-Voice Pitch Casting + Character Pronoun Matrix
            self._upd(drama_id, stage="pronoun_translate", progress=45, message="🧠 Bước 3/6: Đang lập bảng nhân vật, dịch & soát xưng hô đúng vai Nam/Nữ...")
            job_opts = JobOptions(
                source_lang=req.source_lang,
                target_lang=req.target_lang,
                whisper_model=req.whisper_model or "large-v3-turbo",
                voice_id=req.female_voice_id,
                voice_mode="auto_gender" if req.auto_pitch_cast else "single",
                vocal_isolation=True,
                sub_theme=req.subtitle_theme,
                sub_font_size=max(14, min(46, int(round(22 * req.subtitle_font_scale)))),
                orig_duck_volume=req.bgm_duck_volume,
                custom_glossary=req.glossary_notes,
            )
            segments = await asyncio.to_thread(
                translate_segments,
                segments,
                job_opts,
                det_lang or req.source_lang,
                lambda p, m: self._upd(drama_id, progress=min(55, 45 + int(p * 0.10)), message=f"🧠 Bước 3/6: {m}"),
            )

            if req.auto_pitch_cast or req.review_pronouns:
                cast_res = await asyncio.to_thread(
                    cast_and_review_drama_pronouns,
                    title_vi,
                    wav_16k,
                    segments,
                    req.male_voice_id,
                    req.female_voice_id,
                    req.child_voice_id,
                    req.glossary_notes,
                )
                cast_msg = (
                    f"Nam: {cast_res['male_lines']} câu • Nữ: {cast_res['female_lines']} câu • "
                    f"Trẻ em/Cao: {cast_res['child_lines']} câu • Đã chuẩn hoá {cast_res['pronouns_fixed']} cặp xưng hô"
                )
                self._upd(drama_id, cast_summary=cast_msg)

            # STAGE 4: Multi-Cast Expressive Dubbing (with Stereo BGM/SFX Preservation)
            self._upd(drama_id, stage="dubbing", progress=58, message="🎙️ Bước 4/6: Đang thu âm lồng tiếng phân vai Nam/Nữ CapCut & giữ nhạc nền phim...")
            dub_master_wav = await build_dubbed_audio(
                source_video=src_mp4,
                segments=segments,
                options=job_opts,
                job_dir=jdir,
                has_orig_audio=bool(media_info.get("has_audio", True)),
                video_duration=total_dur,
                progress_cb=lambda p, m: self._upd(drama_id, progress=min(74, 58 + int(p * 0.16)), message=f"🎙️ Bước 4/6: {m}"),
                out_wav_name="dub_master.wav",
            )

            # STAGE 5: Auto Detect Hardcoded Sub Band & Bilibili Watermark + Hardware Render
            self._upd(drama_id, stage="render", progress=76, message="Bước 5/6 • Đang dò dải phụ đề gốc, chữ chìm Bilibili và dựng phim...")
            det_jpg = jdir / "detect_preview.jpg"
            det_info = await asyncio.to_thread(detect_drama_watermark_and_sub_band, src_mp4, det_jpg, segments)
            det_summary = (
                f"Che Sub gốc: y={int(det_info['sub_y']*100)}% (cao {int(det_info['sub_h']*100)}%) • "
                f"Chữ chìm góc: {'Đã bắt trúng ' + det_info['wm_corner'] if det_info['watermark_found'] else 'Góc trên phải tiêu chuẩn'}"
            )
            self._upd(
                drama_id,
                detect_summary=det_summary,
                detect_preview_url=f"/api/dramahub/jobs/{drama_id}/file/detect_preview.jpg" if det_jpg.exists() else "",
            )

            if req.target_aspect == "vertical_9_16":
                out_w, out_h = (1080, 1920) if max(src_w, src_h) >= 1000 else (720, 1280)
            elif req.target_aspect == "horizontal_16_9":
                out_w, out_h = (1920, 1080) if max(src_w, src_h) >= 1080 else (1280, 720)
            else:
                out_w, out_h = (src_w // 2 * 2), (src_h // 2 * 2)

            final_ass = jdir / "subs_drama.ass"
            write_all_subtitle_tracks(drama_id, segments, jdir, job_opts, use_dub_timing=True)
            base_ass = write_styled_ass(
                segments,
                jdir,
                job_opts,
                video_width=out_w,
                video_height=out_h,
                use_dub_timing=True,
                total_duration=total_dur,
                ass_filename="subs_base.ass",
            )

            # Determine episode ranges ahead of master render so single-episode dramas get `TRỌN BỘ` or `TẬP 1` cleanly
            ep_ranges = (
                plan_silence_episode_cuts(total_dur, segments, req.episode_minutes, req.threads_reels_safe_4m50)
                if req.split_episodes
                else [(0.0, round(total_dur, 3))]
            )
            single_ep_badge = "TẬP 1/1" if (len(ep_ranges) == 1 and req.stamp_episode_badge and req.split_episodes) else ""
            write_drama_overlay_decor_ass(
                base_ass,
                final_ass,
                out_w,
                out_h,
                total_dur,
                top_drama_title=title_vi if req.show_top_title_bar else "",
                episode_badge=single_ep_badge,
                channel_marquee_text=req.channel_marquee_text,
            )

            chosen_logo: Optional[Path] = None
            if uploaded_logo_path and uploaded_logo_path.exists():
                chosen_logo = uploaded_logo_path
            elif req.logo_path.strip():
                cand_l = Path(req.logo_path.strip()).expanduser().resolve()
                if cand_l.exists():
                    chosen_logo = cand_l

            master_mp4 = jdir / "drama_master.mp4"
            await asyncio.to_thread(
                _render_drama_video_ffmpeg,
                src_mp4,
                dub_master_wav,
                final_ass,
                master_mp4,
                src_w,
                src_h,
                out_w,
                out_h,
                req.auto_blur_Chinese_sub,
                float(det_info["sub_y"]),
                float(det_info["sub_h"]),
                req.auto_cover_bili_watermark,
                det_info["wm_box"],
                chosen_logo,
            )
            saved_master = await asyncio.to_thread(
                save_to_output_folder,
                master_mp4,
                "translated",
                f"DramaHub_{title_vi[:45]}",
                job_id=drama_id,
                origin_label="🐉 DramaHub Phim Ngắn A→Z",
            )

            # STAGE 6: Viral 3D Crown Poster + Smart Episode Splitting (`TẬP k/N` + 3s Climax Cold-Open Hook)
            self._upd(drama_id, stage="poster_and_split", progress=90, message="👑 Bước 6/6: Đang vẽ Poster Bìa 3D Vương Miện & cắt các tập vào khoảng lặng...")
            poster_orient: Literal["vertical_9_16", "horizontal_16_9_reels_safe"] = (
                "horizontal_16_9_reels_safe" if out_w > out_h else "vertical_9_16"
            )
            lead_summary = " ".join((s.vi_text or "") for s in segments[:12])[:320]
            copy_3 = await asyncio.to_thread(compose_poster_3line_copy, title_vi, lead_summary, req.poster_style, "TRỌN BỘ")

            main_poster = jdir / "poster.jpg"
            saved_poster_str = ""
            if req.auto_generate_poster:
                await asyncio.to_thread(
                    generate_viral_drama_poster,
                    main_poster,
                    copy_3["line1"],
                    copy_3["line2"],
                    copy_3["line3"],
                    req.poster_style,
                    "TRỌN BỘ" if len(ep_ranges) == 1 else f"TRỌN BỘ {len(ep_ranges)} TẬP",
                    "",
                    poster_orient,
                    None,
                    src_mp4,
                )
                sp = await asyncio.to_thread(
                    save_to_output_folder,
                    main_poster,
                    "ai_created",
                    f"Poster_{title_vi[:40]}",
                    job_id=drama_id,
                    origin_label="👑 DramaHub Poster 3D",
                    mirror_to_finished=False,
                )
                saved_poster_str = str(sp)

            ep_outputs: list[DramaEpisodeOutput] = []
            total_eps = len(ep_ranges)

            if total_eps == 1:
                ep1_video_url = f"/api/dramahub/jobs/{drama_id}/file/drama_master.mp4"
                ep1_saved_path = saved_master
                ep1_dur = round(total_dur, 1)
                if req.cold_open_climax_3s and total_dur >= 12.0:
                    ep_mp4 = await asyncio.to_thread(
                        _export_single_episode_clip,
                        master_mp4,
                        jdir,
                        1,
                        1,
                        0.0,
                        total_dur,
                        out_w,
                        out_h,
                        segments,
                        title_vi,
                        True,
                        False,
                    )
                    ep1_saved_path = await asyncio.to_thread(
                        save_to_output_folder,
                        ep_mp4,
                        "translated",
                        f"DramaHub_Hook3s_{title_vi[:40]}",
                        job_id=drama_id,
                        origin_label="🐉 DramaHub Phim Ngắn A→Z",
                    )
                    ep1_video_url = f"/api/dramahub/jobs/{drama_id}/file/{ep_mp4.name}"
                    ep1_dur = round(total_dur + 3.0, 1)
                cap1 = build_viral_drama_reels_caption(title_vi, 1, 1, lead_summary)
                ep_outputs.append(
                    DramaEpisodeOutput(
                        ep_num=1,
                        ep_label="TRỌN BỘ",
                        title=title_vi,
                        duration_sec=ep1_dur,
                        video_url=ep1_video_url,
                        saved_video_path=str(ep1_saved_path),
                        poster_url=f"/api/dramahub/jobs/{drama_id}/file/poster.jpg" if main_poster.exists() else "",
                        saved_poster_path=saved_poster_str,
                        viral_caption=cap1,
                    )
                )
            else:
                for idx_e, (s_e, e_e) in enumerate(ep_ranges, start=1):
                    self._upd(
                        drama_id,
                        progress=min(98, 90 + int((idx_e / total_eps) * 8)),
                        message=f"✂️ Bước 6/6: Đang xuất Tập {idx_e}/{total_eps} (3s mở đầu gay cấn + nhãn TẬP {idx_e}/{total_eps})...",
                    )
                    ep_segs = [sg for sg in segments if sg.end > s_e and sg.start < e_e]
                    ep_mp4 = await asyncio.to_thread(
                        _export_single_episode_clip,
                        master_mp4,
                        jdir,
                        idx_e,
                        total_eps,
                        s_e,
                        e_e,
                        out_w,
                        out_h,
                        ep_segs,
                        title_vi,
                        req.cold_open_climax_3s,
                        req.stamp_episode_badge,
                    )
                    ep_title = f"{title_vi} – Tập {idx_e}/{total_eps}"
                    saved_ep = await asyncio.to_thread(
                        save_to_output_folder,
                        ep_mp4,
                        "translated",
                        f"{title_vi[:36]}_Tap_{idx_e:02d}_of_{total_eps:02d}",
                        job_id=drama_id,
                        origin_label=f"🐉 DramaHub Tập {idx_e}/{total_eps}",
                    )

                    ep_poster = jdir / f"poster_ep_{idx_e:02d}.jpg"
                    saved_ep_poster = ""
                    if req.auto_generate_poster:
                        await asyncio.to_thread(
                            generate_viral_drama_poster,
                            ep_poster,
                            copy_3["line1"],
                            copy_3["line2"],
                            copy_3["line3"],
                            req.poster_style,
                            f"TẬP {idx_e}/{total_eps}",
                            f"TẬP {idx_e}/{total_eps}",
                            poster_orient,
                            None,
                            src_mp4,
                        )
                        saved_ep_poster = str(ep_poster)

                    ep_lead = " ".join((sg.vi_text or "") for sg in ep_segs[:6])[:160]
                    ep_outputs.append(
                        DramaEpisodeOutput(
                            ep_num=idx_e,
                            ep_label=f"TẬP {idx_e}/{total_eps}",
                            title=ep_title,
                            duration_sec=round((e_e - s_e) + (3.0 if req.cold_open_climax_3s and (e_e - s_e) >= 12.0 else 0.0), 1),
                            video_url=f"/api/dramahub/jobs/{drama_id}/file/{ep_mp4.name}",
                            saved_video_path=str(saved_ep),
                            poster_url=f"/api/dramahub/jobs/{drama_id}/file/{ep_poster.name}" if ep_poster.exists() else "",
                            saved_poster_path=saved_ep_poster,
                            viral_caption=build_viral_drama_reels_caption(title_vi, idx_e, total_eps, ep_lead),
                        )
                    )

            # Optional Telegram Poster Preview & Auto Batch Drip-Publish Enrollment
            tg_cfg = load_telegram_config()
            if tg_cfg.bot_token.strip() and tg_cfg.default_chat_id.strip() and main_poster.exists():
                try:
                    await send_media_to_telegram(
                        main_poster,
                        caption=f"👑 Đã hoàn thành phim ngắn: {title_vi} ({len(ep_outputs)} tập)!",
                        chat_id=tg_cfg.default_chat_id.strip(),
                        bot_token=tg_cfg.bot_token.strip(),
                    )
                except Exception:
                    pass

            batch_id = ""
            if req.auto_queue_publish and req.publish_platforms and ep_outputs:
                b = drama_series_publisher.create_batch(
                    DramaBatchCreateRequest(
                        series_title=title_vi,
                        drama_id=drama_id,
                        platforms=req.publish_platforms,
                        gap_minutes=req.publish_gap_minutes,
                    )
                )
                batch_id = b.batch_id

            self._upd(
                drama_id,
                status="completed",
                stage="completed",
                progress=100,
                message=f"✅ Hoàn tất trọn bộ «{title_vi}» ({len(ep_outputs)} tập + Poster 3D)!",
                poster_url=f"/api/dramahub/jobs/{drama_id}/file/poster.jpg" if main_poster.exists() else "",
                saved_poster_path=saved_poster_str,
                master_video_url=f"/api/dramahub/jobs/{drama_id}/file/drama_master.mp4",
                saved_master_path=str(saved_master),
                episodes=ep_outputs,
                publish_batch_id=batch_id,
            )
        except Exception as exc:
            self._upd(
                drama_id,
                status="failed",
                stage="failed",
                error=str(exc),
                message=f"❌ Lỗi xử lý phim ngắn: {exc}",
            )


dramahub_manager = DramaHubJobManager()


# ==============================================================================
# 8. BATCH SERIES DRIP-PUBLISHER (`Đăng Tất Cả N Tập`) & DAILY GOLDEN-HOUR QUEUE
# ==============================================================================
class DramaBatchEpisodeItem(BaseModel):
    ep_num: int
    title: str
    video_path: str
    caption: str
    status: Literal["waiting", "posting", "done", "failed"] = "waiting"
    posted_at: float = 0.0
    result_note: str = ""


class DramaPublishBatch(BaseModel):
    batch_id: str
    series_title: str
    drama_id: str = ""
    platforms: list[Literal["facebook", "youtube", "tiktok", "telegram", "webhook"]]
    gap_minutes: int = 30
    daily_cap: int = 25
    fixed_hashtags: str = "#phimngan #phimtrungquoc #novacut"
    status: Literal["running", "paused", "completed", "cancelled"] = "running"
    next_post_at: float = 0.0
    items: list[DramaBatchEpisodeItem] = Field(default_factory=list)
    created_at: float = 0.0


class DramaBatchCreateRequest(BaseModel):
    series_title: str = ""
    drama_id: str = ""
    video_paths: list[str] = Field(default_factory=list)
    platforms: list[Literal["facebook", "youtube", "tiktok", "telegram", "webhook"]] = Field(
        default_factory=lambda: ["facebook"]
    )
    gap_minutes: int = Field(default=30, ge=10, le=720)
    daily_cap: int = Field(default=25, ge=1, le=28)
    fixed_hashtags: str = "#phimngan #phimtrungquoc #novacut"


class DailyAutopostConfig(BaseModel):
    enabled: bool = False
    daily_times: list[str] = Field(default_factory=lambda: ["12:00", "19:00", "21:00"])
    platforms: list[Literal["facebook", "youtube", "tiktok", "telegram", "webhook"]] = Field(
        default_factory=lambda: ["facebook"]
    )
    fired_slots: list[str] = Field(default_factory=list)


class DramaSeriesPublisher:
    def __init__(self) -> None:
        self.batches: dict[str, DramaPublishBatch] = {}
        self.post_timestamps_24h: list[float] = []
        self.daily_cfg: DailyAutopostConfig = DailyAutopostConfig()
        self._scheduler: asyncio.Task | None = None
        self._manual_posts: dict[str, asyncio.Task] = {}
        self._load()

    def _load(self) -> None:
        if DRAMAHUB_BATCHES_JSON.exists():
            try:
                raw = json.loads(DRAMAHUB_BATCHES_JSON.read_text(encoding="utf-8"))
                for b in raw.get("batches", []):
                    try:
                        obj = DramaPublishBatch.model_validate(b)
                    except ValueError:
                        continue
                    for it in obj.items:
                        if it.status == "posting":
                            it.status = "failed"
                            it.result_note = "Đăng bài bị gián đoạn. Kiểm tra kênh trước khi đăng lại."
                            if obj.status == "running":
                                obj.status = "paused"
                    self.batches[obj.batch_id] = obj
                self.post_timestamps_24h = [float(x) for x in raw.get("post_timestamps_24h", [])]
            except Exception:
                pass
        if DRAMAHUB_AUTOPOST_JSON.exists():
            try:
                self.daily_cfg = DailyAutopostConfig.model_validate_json(DRAMAHUB_AUTOPOST_JSON.read_text(encoding="utf-8"))
            except Exception:
                pass

    def _save(self) -> None:
        now = time.time()
        self.post_timestamps_24h = [t for t in self.post_timestamps_24h if now - t < 86400]
        arr = self._history(30)
        tmp = DRAMAHUB_BATCHES_JSON.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"batches": arr, "post_timestamps_24h": self.post_timestamps_24h}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(DRAMAHUB_BATCHES_JSON)
        self.daily_cfg.fired_slots = self.daily_cfg.fired_slots[-90:]
        DRAMAHUB_AUTOPOST_JSON.write_text(self.daily_cfg.model_dump_json(indent=2), encoding="utf-8")

    def ensure_scheduler(self) -> None:
        if self._scheduler is None or self._scheduler.done():
            self._scheduler = asyncio.create_task(self._worker_loop())

    def _history(self, limit: int):
        batches = sorted(self.batches.values(), key=lambda x: x.created_at, reverse=True)
        return [b.model_dump() for i, b in enumerate(batches) if i < limit or b.status in ("running", "paused")]

    def list_batches(self) -> dict[str, Any]:
        now = time.time()
        self.post_timestamps_24h = [t for t in self.post_timestamps_24h if now - t < 86400]
        return {
            "posts_last_24h": len(self.post_timestamps_24h),
            "daily_config": self.daily_cfg.model_dump(),
            "batches": self._history(20),
        }

    def update_daily_config(self, cfg: DailyAutopostConfig) -> dict[str, Any]:
        valid_times = []
        for t in cfg.daily_times:
            t_s = t.strip()
            if re.fullmatch(r"\d{1,2}:\d{2}", t_s):
                hh, mm = map(int, t_s.split(":"))
                if 0 <= hh <= 23 and 0 <= mm <= 59:
                    valid_times.append(f"{hh:02d}:{mm:02d}")
        if cfg.enabled and (not valid_times or len(valid_times) != len(cfg.daily_times)):
            raise ValueError("Nhập giờ đăng hợp lệ theo định dạng HH:MM.")
        self.daily_cfg.enabled = cfg.enabled
        self.daily_cfg.daily_times = sorted(set(valid_times)) or ["12:00", "19:00", "21:00"]
        self.daily_cfg.platforms = cfg.platforms or ["facebook"]
        self._save()
        self.ensure_scheduler()
        return self.list_batches()

    def create_batch(self, req: DramaBatchCreateRequest) -> DramaPublishBatch:
        if not req.platforms:
            raise ValueError("Hãy chọn ít nhất 1 nền tảng đăng loạt (Facebook, YouTube, TikTok, Telegram...).")

        ep_items: list[DramaBatchEpisodeItem] = []
        series_name = req.series_title.strip()

        if req.drama_id and dramahub_manager.get_job(req.drama_id):
            djob = dramahub_manager.get_job(req.drama_id)
            assert djob is not None
            series_name = series_name or djob.title_vi
            for ep in djob.episodes:
                if Path(ep.saved_video_path).is_file():
                    ep_items.append(
                        DramaBatchEpisodeItem(
                            ep_num=ep.ep_num,
                            title=ep.title,
                            video_path=ep.saved_video_path,
                            caption=ep.viral_caption,
                        )
                    )
        else:
            valid_paths = [Path(p).expanduser().resolve() for p in req.video_paths if Path(p).expanduser().is_file()]
            if not valid_paths:
                raise ValueError("Chưa chọn các tệp tập phim để xếp hàng đăng loạt.")
            series_name = series_name or valid_paths[0].stem
            total = len(valid_paths)
            for idx, vp in enumerate(valid_paths, start=1):
                ep_items.append(
                    DramaBatchEpisodeItem(
                        ep_num=idx,
                        title=f"{series_name} – Tập {idx}/{total}" if total > 1 else series_name,
                        video_path=str(vp),
                        caption=build_viral_drama_reels_caption(series_name, idx, total),
                    )
                )

        if not ep_items:
            raise ValueError("Không tìm thấy tập phim hoàn chỉnh nào để xếp hàng đăng.")

        bid = f"batch-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
        batch = DramaPublishBatch(
            batch_id=bid,
            series_title=series_name,
            drama_id=req.drama_id,
            platforms=req.platforms,
            gap_minutes=max(10, req.gap_minutes),
            daily_cap=max(1, min(28, req.daily_cap)),
            fixed_hashtags=req.fixed_hashtags,
            status="running",
            next_post_at=time.time() + 3.0,
            items=ep_items,
            created_at=time.time(),
        )
        self.batches[bid] = batch
        self._save()
        self.ensure_scheduler()
        return batch

    def control_batch(self, batch_id: str, action: Literal["pause", "resume", "cancel", "post_next_now"]) -> DramaPublishBatch:
        b = self.batches.get(batch_id)
        if not b:
            raise ValueError("Không tìm thấy loạt đăng này.")
        if b.status in ("completed", "cancelled"):
            raise ValueError("Loạt đăng đã kết thúc.")
        if action == "pause":
            b.status = "paused"
        elif action == "resume":
            if b.status != "paused":
                raise ValueError("Loạt đăng chưa tạm dừng.")
            b.status = "running"
            b.next_post_at = max(b.next_post_at, time.time() + 2.0)
        elif action == "cancel":
            b.status = "cancelled"
        elif action == "post_next_now":
            if b.status != "running" or batch_id in self._manual_posts or any(it.status == "posting" for it in b.items):
                raise ValueError("Loạt đã tạm dừng hoặc đang đăng một tập.")
            task = asyncio.create_task(self._post_one_from_batch(b, manual=True))
            self._manual_posts[batch_id] = task
            task.add_done_callback(lambda _: self._manual_posts.pop(batch_id, None))
        self._save()
        return b

    async def _post_one_from_batch(self, b: DramaPublishBatch, manual: bool = False) -> bool:
        if b.status != "running" or any(it.status == "posting" for it in b.items):
            return False
        if not manual and (b.batch_id in self._manual_posts or time.time() < b.next_post_at):
            return False
        now = time.time()
        self.post_timestamps_24h = [t for t in self.post_timestamps_24h if now - t < 86400]
        in_flight = sum(it.status == "posting" for batch in self.batches.values() for it in batch.items)
        if len(self.post_timestamps_24h) + in_flight >= b.daily_cap:
            # Anti-spam daily cap reached -> wait 20 minutes and re-check
            b.next_post_at = now + 1200.0
            self._save()
            return False

        nxt = next((it for it in b.items if it.status == "waiting"), None)
        if nxt is None:
            b.status = "completed"
            self._save()
            return False

        nxt.status = "posting"
        self._save()
        try:
            pub_rec = publisher_manager.submit_post(
                PublishPostRequest(
                    video_path=nxt.video_path,
                    title=nxt.title,
                    description=nxt.caption,
                    hashtags=b.fixed_hashtags,
                    platforms=b.platforms,
                )
            )
            # A large upload can take longer than 90 seconds. Never queue another
            # episode while the original publisher is still sending this one.
            while pub_rec.status in ("uploading", "scheduled"):
                await asyncio.sleep(1.0)
            if pub_rec.status in ("completed", "partial"):
                nxt.status = "done"
                nxt.posted_at = time.time()
                nxt.result_note = " | ".join(pub_rec.results.values())[:200]
                self.post_timestamps_24h.append(time.time())
            else:
                nxt.status = "failed"
                nxt.result_note = " | ".join(pub_rec.results.values())[:200] or "Lỗi tải lên nền tảng"
        except Exception as exc:
            nxt.status = "failed"
            nxt.result_note = str(exc)[:200]

        if b.status != "cancelled" and all(it.status in ("done", "failed") for it in b.items):
            b.status = "completed"
        else:
            b.next_post_at = time.time() + b.gap_minutes * 60.0
        self._save()

        tg = load_telegram_config()
        if tg.bot_token.strip() and tg.default_chat_id.strip():
            rem = sum(1 for it in b.items if it.status == "waiting")
            try:
                await send_text_to_telegram(
                    f"📅 Đăng loạt DramaHub: {nxt.title}\nTrạng thái: {nxt.status.upper()} ({nxt.result_note})\nCòn {rem} tập chờ đăng.",
                    chat_id=tg.default_chat_id.strip(),
                    bot_token=tg.bot_token.strip(),
                )
            except Exception:
                pass
        return True

    async def _worker_loop(self) -> None:
        while True:
            await asyncio.sleep(12.0)
            now = time.time()
            # 1. Process active multi-episode drip batches (FIFO)
            for b in sorted(self.batches.values(), key=lambda x: x.created_at):
                if b.status == "running" and now >= b.next_post_at:
                    await self._post_one_from_batch(b)
                    break

            # 2. Daily Golden-Hour Auto-Slot (with 3-hour reboot catch-up window — DramaHub 1.0.8!)
            if self.daily_cfg.enabled and self.daily_cfg.daily_times:
                dt_now = datetime.now()
                for t_str in self.daily_cfg.daily_times:
                    try:
                        hh, mm = map(int, t_str.split(":"))
                        slot_dt = dt_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                        slot_key = slot_dt.strftime("%Y-%m-%d %H:%M")
                        diff_s = (dt_now - slot_dt).total_seconds()
                        if 0 <= diff_s <= 3 * 3600 and slot_key not in self.daily_cfg.fired_slots:
                            self.daily_cfg.fired_slots.append(slot_key)
                            self._save()
                            # Daily slots must honor the same batch state and interval.
                            cand_b = next(
                                (
                                    x for x in sorted(self.batches.values(), key=lambda i: i.created_at)
                                    if x.status == "running" and x.next_post_at <= time.time()
                                    and set(x.platforms).issubset(self.daily_cfg.platforms)
                                    and any(ep.status == "waiting" for ep in x.items)
                                ),
                                None,
                            )
                            if cand_b:
                                await self._post_one_from_batch(cand_b)
                            break
                    except Exception:
                        continue


drama_series_publisher = DramaSeriesPublisher()
