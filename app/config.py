from __future__ import annotations

import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = BASE_DIR / "workspace"
JOBS_DIR = WORKSPACE_DIR / "jobs"
DOWNLOADS_DIR = WORKSPACE_DIR / "downloads"
MODELS_DIR = WORKSPACE_DIR / "models"
SETTINGS_FILE = WORKSPACE_DIR / "settings.json"

for _d in (WORKSPACE_DIR, JOBS_DIR, DOWNLOADS_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def ensure_runtime_paths() -> None:
    """Ensure ~/.local/bin (NodeJS for YouTube 4K/1080p60 decryption) is on PATH."""
    extra_bins = [
        str(Path.home() / ".local" / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    cur_path = os.environ.get("PATH", "")
    parts = cur_path.split(os.pathsep) if cur_path else []
    for b in reversed(extra_bins):
        if os.path.isdir(b) and b not in parts:
            parts.insert(0, b)
    os.environ["PATH"] = os.pathsep.join(parts)


def ensure_ffmpeg() -> tuple[str, str]:
    """Ensure ffmpeg, ffprobe, and NodeJS runtime paths are configured."""
    ensure_runtime_paths()
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path and ffprobe_path:
        return ffmpeg_path, ffprobe_path

    try:
        import static_ffmpeg

        static_ffmpeg.add_paths()
    except Exception as exc:
        raise RuntimeError(
            f"Không tìm thấy ffmpeg và không thể khởi tạo static-ffmpeg: {exc}"
        ) from exc

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError("Không thể định vị tệp thực thi ffmpeg / ffprobe.")
    return ffmpeg_path, ffprobe_path


SOURCE_LANGUAGES = [
    {"id": "auto", "name": "🌐 Tự động nhận diện (Mọi ngôn ngữ)"},
    {"id": "zh", "name": "🇨🇳 Tiếng Trung (Bilibili / Douyin)"},
    {"id": "en", "name": "🇬🇧 Tiếng Anh (English)"},
    {"id": "ja", "name": "🇯🇵 Tiếng Nhật (Anime / J-Vlog)"},
    {"id": "ko", "name": "🇰🇷 Tiếng Hàn (K-Content)"},
    {"id": "th", "name": "🇹🇭 Tiếng Thái (ภาษาไทย)"},
    {"id": "es", "name": "🇪🇸 Tiếng Tây Ban Nha (Español)"},
    {"id": "fr", "name": "🇫🇷 Tiếng Pháp (Français)"},
    {"id": "de", "name": "🇩🇪 Tiếng Đức (Deutsch)"},
    {"id": "ru", "name": "🇷🇺 Tiếng Nga (Русский)"},
    {"id": "id", "name": "🇮🇩 Tiếng Indonesia"},
    {"id": "pt", "name": "🇵🇹 Tiếng Bồ Đào Nha (Português)"},
    {"id": "hi", "name": "🇮🇳 Tiếng Hindi"},
    {"id": "ar", "name": "🇸🇦 Tiếng Ả Rập"},
    {"id": "vi", "name": "🇻🇳 Tiếng Việt (để dịch sang Anh/Thái/TBN...)"},
]

TARGET_LANGUAGES = [
    {
        "id": "vi",
        "name": "🇻🇳 Tiếng Việt",
        "native_name": "Tiếng Việt",
        "ts_code": "vi",
        "mm_code": "vi-VN",
    },
    {
        "id": "en",
        "name": "🇬🇧 Tiếng Anh (English)",
        "native_name": "English",
        "ts_code": "en",
        "mm_code": "en-US",
    },
    {
        "id": "th",
        "name": "🇹🇭 Tiếng Thái (ภาษาไทย)",
        "native_name": "ภาษาไทย (Thai)",
        "ts_code": "th",
        "mm_code": "th-TH",
    },
    {
        "id": "es",
        "name": "🇪🇸 Tiếng Tây Ban Nha (Español)",
        "native_name": "Español (Spanish)",
        "ts_code": "es",
        "mm_code": "es-ES",
    },
    {
        "id": "zh",
        "name": "🇨🇳 Tiếng Trung (简体中文)",
        "native_name": "简体中文 (Chinese)",
        "ts_code": "zh-CHS",
        "mm_code": "zh-CN",
    },
    {
        "id": "ja",
        "name": "🇯🇵 Tiếng Nhật (日本語)",
        "native_name": "日本語 (Japanese)",
        "ts_code": "ja",
        "mm_code": "ja-JP",
    },
    {
        "id": "ko",
        "name": "🇰🇷 Tiếng Hàn (한국어)",
        "native_name": "한국어 (Korean)",
        "ts_code": "ko",
        "mm_code": "ko-KR",
    },
    {
        "id": "fr",
        "name": "🇫🇷 Tiếng Pháp (Français)",
        "native_name": "Français (French)",
        "ts_code": "fr",
        "mm_code": "fr-FR",
    },
    {
        "id": "de",
        "name": "🇩🇪 Tiếng Đức (Deutsch)",
        "native_name": "Deutsch (German)",
        "ts_code": "de",
        "mm_code": "de-DE",
    },
    {
        "id": "ru",
        "name": "🇷🇺 Tiếng Nga (Русский)",
        "native_name": "Русский (Russian)",
        "ts_code": "ru",
        "mm_code": "ru-RU",
    },
    {
        "id": "id",
        "name": "🇮🇩 Tiếng Indonesia",
        "native_name": "Bahasa Indonesia",
        "ts_code": "id",
        "mm_code": "id-ID",
    },
    {
        "id": "pt",
        "name": "🇵🇹 Tiếng Bồ Đào Nha (Português)",
        "native_name": "Português",
        "ts_code": "pt",
        "mm_code": "pt-BR",
    },
]

TARGET_LANG_MAP = {item["id"]: item for item in TARGET_LANGUAGES}

SUPPORTED_VOICES = [
    # Vietnamese
    {"id": "vi-VN-HoaiMyNeural", "lang": "vi", "name": "👩 Hoài My (Nữ - Tiếng Việt tự nhiên)", "gender": "female"},
    {"id": "vi-VN-NamMinhNeural", "lang": "vi", "name": "👨 Nam Minh (Nam - Tiếng Việt trầm ấm)", "gender": "male"},
    # English
    {"id": "en-US-AriaNeural", "lang": "en", "name": "👩 Aria (Female - English US)", "gender": "female"},
    {"id": "en-US-ChristopherNeural", "lang": "en", "name": "👨 Christopher (Male - English US)", "gender": "male"},
    # Thai
    {"id": "th-TH-PremwadeeNeural", "lang": "th", "name": "👩 Premwadee (Nữ - Tiếng Thái tự nhiên)", "gender": "female"},
    {"id": "th-TH-NiwatNeural", "lang": "th", "name": "👨 Niwat (Nam - Tiếng Thái thuyết minh)", "gender": "male"},
    # Spanish
    {"id": "es-ES-ElviraNeural", "lang": "es", "name": "👩 Elvira (Nữ - Tiếng Tây Ban Nha)", "gender": "female"},
    {"id": "es-MX-JorgeNeural", "lang": "es", "name": "👨 Jorge (Nam - Tiếng Tây Ban Nha)", "gender": "male"},
    # Chinese
    {"id": "zh-CN-XiaoxiaoNeural", "lang": "zh", "name": "👩 Xiaoxiao (Nữ - Tiếng Trung)", "gender": "female"},
    {"id": "zh-CN-YunxiNeural", "lang": "zh", "name": "👨 Yunxi (Nam - Tiếng Trung)", "gender": "male"},
    # Japanese
    {"id": "ja-JP-NanamiNeural", "lang": "ja", "name": "👩 Nanami (Nữ - Tiếng Nhật)", "gender": "female"},
    {"id": "ja-JP-KeitaNeural", "lang": "ja", "name": "👨 Keita (Nam - Tiếng Nhật)", "gender": "male"},
    # Korean
    {"id": "ko-KR-SunHiNeural", "lang": "ko", "name": "👩 SunHi (Nữ - Tiếng Hàn)", "gender": "female"},
    {"id": "ko-KR-InJoonNeural", "lang": "ko", "name": "👨 InJoon (Nam - Tiếng Hàn)", "gender": "male"},
    # French
    {"id": "fr-FR-DeniseNeural", "lang": "fr", "name": "👩 Denise (Nữ - Tiếng Pháp)", "gender": "female"},
    {"id": "fr-FR-HenriNeural", "lang": "fr", "name": "👨 Henri (Nam - Tiếng Pháp)", "gender": "male"},
    # German
    {"id": "de-DE-KatjaNeural", "lang": "de", "name": "👩 Katja (Nữ - Tiếng Đức)", "gender": "female"},
    {"id": "de-DE-ConradNeural", "lang": "de", "name": "👨 Conrad (Nam - Tiếng Đức)", "gender": "male"},
    # Russian
    {"id": "ru-RU-SvetlanaNeural", "lang": "ru", "name": "👩 Svetlana (Nữ - Tiếng Nga)", "gender": "female"},
    {"id": "ru-RU-DmitryNeural", "lang": "ru", "name": "👨 Dmitry (Nam - Tiếng Nga)", "gender": "male"},
    # Indonesian
    {"id": "id-ID-GadisNeural", "lang": "id", "name": "👩 Gadis (Nữ - Tiếng Indonesia)", "gender": "female"},
    {"id": "id-ID-ArdiNeural", "lang": "id", "name": "👨 Ardi (Nam - Tiếng Indonesia)", "gender": "male"},
    # Portuguese
    {"id": "pt-BR-FranciscaNeural", "lang": "pt", "name": "👩 Francisca (Nữ - Tiếng Bồ Đào Nha)", "gender": "female"},
    {"id": "pt-BR-AntonioNeural", "lang": "pt", "name": "👨 Antonio (Nam - Tiếng Bồ Đào Nha)", "gender": "male"},
]

WHISPER_MODELS = [
    {
        "id": "small",
        "name": "⚡ Small (~465MB) — Nhanh & Chính xác cao (Khuyên dùng hàng ngày)",
    },
    {
        "id": "large-v3-turbo",
        "name": "🔥 Large-v3 Turbo (~800MB) — Chuẩn Studio Quốc Tế, bắt từ cực chuẩn & nhanh!",
    },
    {
        "id": "medium",
        "name": "💎 Medium (~1.5GB) — Chi tiết cao cho video ồn / nhiều thuật ngữ",
    },
    {
        "id": "base",
        "name": "🚀 Base (~145MB) — Siêu tốc cho phim dài hàng giờ thoại rõ",
    },
]

SUBTITLE_THEMES = [
    {
        "id": "tiktok_yellow",
        "name": "🟡 Vàng Đậm Viền Đen TikTok / Shorts Nổi Bật",
        "primary": "&H0026EAFF",
        "outline": "&H00101010",
        "back": "&H80000000",
        "border_style": 1,
    },
    {
        "id": "classic_white",
        "name": "⚪ Trắng Viền Đen Cổ Điển (Dễ đọc mọi nền)",
        "primary": "&H00FFFFFF",
        "outline": "&H00141414",
        "back": "&H80000000",
        "border_style": 1,
    },
    {
        "id": "cinema_gold",
        "name": "🟡 Vàng Điện Ảnh Netflix / Phim Chiếu Rạp",
        "primary": "&H0038D9FF",
        "outline": "&H00101010",
        "back": "&H80000000",
        "border_style": 1,
    },
    {
        "id": "boxed_modern",
        "name": "⬛ Hộp Nền Đen Mờ Hiện Đại (Nổi bật, che nền tốt)",
        "primary": "&H00FFFFFF",
        "outline": "&H00181818",
        "back": "&HB4121212",
        "border_style": 3,
    },
    {
        "id": "tiktok_pop",
        "name": "🌸 Hồng Trắng Bắt Trend TikTok / Reels",
        "primary": "&H00FFFFFF",
        "outline": "&H007A29E6",
        "back": "&H80000000",
        "border_style": 1,
    },
    {
        "id": "cyber_cyan",
        "name": "💎 Xanh Cyan Công Nghệ / Gaming",
        "primary": "&H00FFEE66",
        "outline": "&H00241408",
        "back": "&H80000000",
        "border_style": 1,
    },
]

SUBTITLE_THEME_MAP = {t["id"]: t for t in SUBTITLE_THEMES}

DOWNLOAD_QUALITIES = [
    {"id": "best_4k", "name": "🏆 Chất lượng Cao Nhất (4K 2160p / 2K 1440p / 1080p60 Ultra HD)"},
    {"id": "1080p", "name": "💎 Full HD 1080p (Sắc nét, tương thích mọi thiết bị)"},
    {"id": "720p", "name": "⚡ HD 720p (Tải nhanh, dung lượng vừa phải)"},
    {"id": "480p", "name": "📱 SD 480p (Tiết kiệm dung lượng)"},
    {"id": "mp3_320", "name": "🎵 Chỉ tải Nhạc MP3 320kbps (Chất lượng cao)"},
    {"id": "wav_lossless", "name": "🎼 Chỉ tải Âm thanh gốc WAV Lossless (Dựng phim)"},
]


def default_voice_for_lang(target_lang: str, prefer_gender: str = "female") -> str:
    matches = [v for v in SUPPORTED_VOICES if v["lang"] == target_lang]
    if not matches:
        return "vi-VN-HoaiMyNeural"
    for m in matches:
        if m["gender"] == prefer_gender:
            return m["id"]
    return matches[0]["id"]
