from __future__ import annotations

from functools import cache
from importlib.util import find_spec
import os
import shutil
import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = BASE_DIR / "workspace"
JOBS_DIR = WORKSPACE_DIR / "jobs"
DOWNLOADS_DIR = WORKSPACE_DIR / "downloads"
MODELS_DIR = WORKSPACE_DIR / "models"
SETTINGS_FILE = WORKSPACE_DIR / "settings.json"

for _d in (WORKSPACE_DIR, JOBS_DIR, DOWNLOADS_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def venv_executable(venv: Path, program: str = "python") -> Path:
    if sys.platform == "win32":
        return venv / "Scripts" / f"{program}.exe"
    return venv / "bin" / program


@cache
def _wheel_node_dir() -> Path | None:
    """Prefer the native Node executable to a Python console-script wrapper."""
    executable = "node.exe" if sys.platform == "win32" else "node"
    for package in ("nodejs_wheel", "nodejs_wheel_binaries"):
        spec = find_spec(package)
        if spec and spec.submodule_search_locations:
            for folder in spec.submodule_search_locations:
                for candidate in (Path(folder) / "bin", Path(folder)):
                    if (candidate / executable).is_file():
                        return candidate
    return None


def ensure_runtime_paths() -> None:
    """Include bundled tools and GUI launcher paths without duplicating entries."""
    extra_bins = [
        BASE_DIR / ".runtime" / "bin",
        BASE_DIR / ".runtime" / "ffmpeg" / "bin",
    ]
    if node_dir := _wheel_node_dir():
        extra_bins.append(node_dir)
    extra_bins.extend([venv_executable(BASE_DIR / ".venv").parent, Path.home() / ".local" / "bin"])
    if sys.platform == "win32":
        if program_files := os.environ.get("ProgramFiles"):
            extra_bins.append(Path(program_files) / "nodejs")
    else:
        extra_bins.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    cur_path = os.environ.get("PATH", "")
    parts = cur_path.split(os.pathsep) if cur_path else []
    for b in reversed(extra_bins):
        if b.is_dir() and str(b) not in parts:
            parts.insert(0, str(b))
    os.environ["PATH"] = os.pathsep.join(parts)


_ffmpeg_lock = threading.Lock()


def ensure_ffmpeg() -> tuple[str, str]:
    """Initialize the shared FFmpeg runtime once even when jobs start together."""
    with _ffmpeg_lock:
        return _find_ffmpeg()


def _find_ffmpeg() -> tuple[str, str]:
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
            "Thiếu FFmpeg hoặc FFprobe. Kiểm tra mạng để tải tự động hoặc đặt cả hai "
            "chương trình vào .runtime/ffmpeg/bin rồi khởi động lại NovaCut."
        ) from exc

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError("Không thể định vị tệp thực thi ffmpeg / ffprobe.")
    return ffmpeg_path, ffprobe_path


SOURCE_LANGUAGES = [
    {"id": "auto", "name": "🌐 Tự động nhận diện (Mọi ngôn ngữ)"},
    {"id": "zh", "name": "🇨🇳 Tiếng Trung Giản Thể (Bilibili / Douyin)"},
    {"id": "zh-TW", "name": "🇹🇼 Tiếng Trung Phồn Thể (Đài Loan / HK)"},
    {"id": "yue", "name": "🇭🇰 Tiếng Quảng Đông (TVB / Hồng Kông)"},
    {"id": "en", "name": "🇺🇸 Tiếng Anh (English US / UK)"},
    {"id": "vi", "name": "🇻🇳 Tiếng Việt (để dịch & lồng sang 25 tiếng nước ngoài!)"},
    {"id": "ja", "name": "🇯🇵 Tiếng Nhật (Anime / J-Vlog)"},
    {"id": "ko", "name": "🇰🇷 Tiếng Hàn (K-Drama / K-Content)"},
    {"id": "th", "name": "🇹🇭 Tiếng Thái (ภาษาไทย)"},
    {"id": "id", "name": "🇮🇩 Tiếng Indonesia (Bahasa Indonesia)"},
    {"id": "ms", "name": "🇲🇾 Tiếng Mã Lai (Bahasa Melayu)"},
    {"id": "fil", "name": "🇵🇭 Tiếng Philippines / Tagalog"},
    {"id": "km", "name": "🇰🇭 Tiếng Khmer Campuchia (ភាសាខ្មែរ)"},
    {"id": "lo", "name": "🇱🇦 Tiếng Lào (ພາສາລາວ)"},
    {"id": "my", "name": "🇲🇲 Tiếng Myanmar (မြန်မာ)"},
    {"id": "hi", "name": "🇮🇳 Tiếng Ấn Độ - Hindi (हिन्दी)"},
    {"id": "ar", "name": "🇸🇦 Tiếng Ả Rập (العربية)"},
    {"id": "tr", "name": "🇹🇷 Tiếng Thổ Nhĩ Kỳ (Türkçe)"},
    {"id": "es", "name": "🇪🇸 Tiếng Tây Ban Nha (Español)"},
    {"id": "fr", "name": "🇫🇷 Tiếng Pháp (Français)"},
    {"id": "de", "name": "🇩🇪 Tiếng Đức (Deutsch)"},
    {"id": "it", "name": "🇮🇹 Tiếng Ý (Italiano)"},
    {"id": "pt", "name": "🇧🇷 Tiếng Bồ Đào Nha (Português)"},
    {"id": "ru", "name": "🇷🇺 Tiếng Nga (Русский)"},
    {"id": "nl", "name": "🇳🇱 Tiếng Hà Lan (Nederlands)"},
    {"id": "pl", "name": "🇵🇱 Tiếng Ba Lan (Polski)"},
    {"id": "sv", "name": "🇸🇪 Tiếng Thuỵ Điển (Svenska)"},
]

TARGET_LANGUAGES = [
    {"id": "vi", "name": "🇻🇳 Tiếng Việt", "native_name": "Tiếng Việt (Vietnamese)", "ts_code": "vi", "mm_code": "vi-VN"},
    {"id": "en", "name": "🇺🇸 Tiếng Anh (English)", "native_name": "English", "ts_code": "en", "mm_code": "en-US"},
    {"id": "zh", "name": "🇨🇳 Tiếng Trung Giản Thể (简体中文)", "native_name": "简体中文 (Simplified Chinese)", "ts_code": "zh-CHS", "mm_code": "zh-CN"},
    {"id": "zh-TW", "name": "🇹🇼 Tiếng Trung Phồn Thể (繁體中文)", "native_name": "繁體中文 (Traditional Chinese)", "ts_code": "zh-CHT", "mm_code": "zh-TW"},
    {"id": "yue", "name": "🇭🇰 Tiếng Quảng Đông - HK (粵語)", "native_name": "粵語 (Cantonese)", "ts_code": "yue", "mm_code": "zh-HK"},
    {"id": "ja", "name": "🇯🇵 Tiếng Nhật (日本語)", "native_name": "日本語 (Japanese)", "ts_code": "ja", "mm_code": "ja-JP"},
    {"id": "ko", "name": "🇰🇷 Tiếng Hàn (한국어)", "native_name": "한국어 (Korean)", "ts_code": "ko", "mm_code": "ko-KR"},
    {"id": "th", "name": "🇹🇭 Tiếng Thái (ภาษาไทย)", "native_name": "ภาษาไทย (Thai)", "ts_code": "th", "mm_code": "th-TH"},
    {"id": "id", "name": "🇮🇩 Tiếng Indonesia", "native_name": "Bahasa Indonesia", "ts_code": "id", "mm_code": "id-ID"},
    {"id": "ms", "name": "🇲🇾 Tiếng Mã Lai (Melayu)", "native_name": "Bahasa Melayu (Malay)", "ts_code": "ms", "mm_code": "ms-MY"},
    {"id": "fil", "name": "🇵🇭 Tiếng Philippines (Tagalog)", "native_name": "Filipino (Tagalog)", "ts_code": "fil", "mm_code": "tl-PH"},
    {"id": "km", "name": "🇰🇭 Tiếng Khmer Campuchia (ខ្មែរ)", "native_name": "ភាសាខ្មែរ (Khmer)", "ts_code": "km", "mm_code": "km-KH"},
    {"id": "lo", "name": "🇱🇦 Tiếng Lào (ພາສາລາວ)", "native_name": "ພາສາລາວ (Lao)", "ts_code": "lo", "mm_code": "lo-LA"},
    {"id": "my", "name": "🇲🇲 Tiếng Myanmar (မြန်မာ)", "native_name": "မြန်မာဘာသာ (Burmese)", "ts_code": "my", "mm_code": "my-MM"},
    {"id": "hi", "name": "🇮🇳 Tiếng Ấn Độ - Hindi (हिन्दी)", "native_name": "हिन्दी (Hindi)", "ts_code": "hi", "mm_code": "hi-IN"},
    {"id": "ar", "name": "🇸🇦 Tiếng Ả Rập (العربية)", "native_name": "العربية (Arabic)", "ts_code": "ar", "mm_code": "ar-SA"},
    {"id": "tr", "name": "🇹🇷 Tiếng Thổ Nhĩ Kỳ (Türkçe)", "native_name": "Türkçe (Turkish)", "ts_code": "tr", "mm_code": "tr-TR"},
    {"id": "es", "name": "🇪🇸 Tiếng Tây Ban Nha (Español)", "native_name": "Español (Spanish)", "ts_code": "es", "mm_code": "es-ES"},
    {"id": "fr", "name": "🇫🇷 Tiếng Pháp (Français)", "native_name": "Français (French)", "ts_code": "fr", "mm_code": "fr-FR"},
    {"id": "de", "name": "🇩🇪 Tiếng Đức (Deutsch)", "native_name": "Deutsch (German)", "ts_code": "de", "mm_code": "de-DE"},
    {"id": "it", "name": "🇮🇹 Tiếng Ý (Italiano)", "native_name": "Italiano (Italian)", "ts_code": "it", "mm_code": "it-IT"},
    {"id": "pt", "name": "🇧🇷 Tiếng Bồ Đào Nha (Português)", "native_name": "Português (Portuguese)", "ts_code": "pt", "mm_code": "pt-BR"},
    {"id": "ru", "name": "🇷🇺 Tiếng Nga (Русский)", "native_name": "Русский (Russian)", "ts_code": "ru", "mm_code": "ru-RU"},
    {"id": "nl", "name": "🇳🇱 Tiếng Hà Lan (Nederlands)", "native_name": "Nederlands (Dutch)", "ts_code": "nl", "mm_code": "nl-NL"},
    {"id": "pl", "name": "🇵🇱 Tiếng Ba Lan (Polski)", "native_name": "Polski (Polish)", "ts_code": "pl", "mm_code": "pl-PL"},
    {"id": "sv", "name": "🇸🇪 Tiếng Thuỵ Điển (Svenska)", "native_name": "Svenska (Swedish)", "ts_code": "sv", "mm_code": "sv-SE"},
]

TARGET_LANG_MAP = {item["id"]: item for item in TARGET_LANGUAGES}

SUPPORTED_VOICES = [
    # 1. Vietnamese (Standard + DramaHub / CapCut Review Viral Cast Presets)
    {"id": "vi-VN-HoaiMyNeural", "lang": "vi", "name": "👩 Hoài My (Nữ - Tiếng Việt tự nhiên)", "gender": "female"},
    {"id": "vi-VN-NamMinhNeural", "lang": "vi", "name": "👨 Nam Minh (Nam - Tiếng Việt trầm ấm)", "gender": "male"},
    {"id": "vi-VN-CapCutReview1", "lang": "vi", "name": "🎬 Giọng CapCut Review Phim 1 (Nam cuốn hút • Chuẩn DramaHub)", "gender": "male"},
    {"id": "vi-VN-CapCutReview2", "lang": "vi", "name": "🎬 Giọng CapCut Review Phim 2 (Nữ kể chuyện sắc sảo)", "gender": "female"},
    {"id": "vi-VN-CapCutSweetGirl", "lang": "vi", "name": "🌸 Cô Gái Ngọt Ngào CapCut (Nữ chính ngôn tình / Hào môn)", "gender": "female"},
    {"id": "vi-VN-CapCutLivelyGirl", "lang": "vi", "name": "⚡ Cô Gái Hoạt Ngôn CapCut (Nữ lanh lợi / Gia đình / Hài)", "gender": "female"},
    {"id": "vi-VN-QuynhAnhNorth", "lang": "vi", "name": "👩 Quỳnh Anh (Nữ miền Bắc dịu dàng — Phim gia đình)", "gender": "female"},
    {"id": "vi-VN-CapCutConfidentGuy", "lang": "vi", "name": "🔥 Thanh Niên Tự Tin CapCut (Nam chính lật kèo / Chiến thần)", "gender": "male"},
    {"id": "vi-VN-BinhBossMale", "lang": "vi", "name": "🎩 Tổng Tài Trầm Uy Quyền (Nam chính hào môn / Lão tổ)", "gender": "male"},
    {"id": "vi-VN-DoanSouthFemale", "lang": "vi", "name": "🌺 Nữ Trầm Cảm Xúc (Vai mẹ / Trưởng bối / Ngược tâm)", "gender": "female"},
    {"id": "vi-VN-CapCutTeenGirl", "lang": "vi", "name": "👧 Giọng Gái Mới Lớn / Bé Con CapCut (Vai con nhỏ / Em gái)", "gender": "female"},
    # 2. English (US & UK)
    {"id": "en-US-AvaNeural", "lang": "en", "name": "👩 Ava (Nữ - English US cực tự nhiên)", "gender": "female"},
    {"id": "en-US-AndrewNeural", "lang": "en", "name": "👨 Andrew (Nam - English US thuyết minh)", "gender": "male"},
    {"id": "en-US-AriaNeural", "lang": "en", "name": "👩 Aria (Nữ - English US Review)", "gender": "female"},
    {"id": "en-US-ChristopherNeural", "lang": "en", "name": "👨 Christopher (Nam - English US Cinema)", "gender": "male"},
    {"id": "en-GB-SoniaNeural", "lang": "en", "name": "👩 Sonia (Nữ - Anh Quốc UK sang trọng)", "gender": "female"},
    {"id": "en-GB-RyanNeural", "lang": "en", "name": "👨 Ryan (Nam - Anh Quốc UK lịch lãm)", "gender": "male"},
    # 3. Simplified Chinese (Mainland)
    {"id": "zh-CN-XiaoxiaoNeural", "lang": "zh", "name": "👩 Xiaoxiao (Nữ - Tiếng Trung tự nhiên)", "gender": "female"},
    {"id": "zh-CN-YunxiNeural", "lang": "zh", "name": "👨 Yunxi (Nam - Tiếng Trung trẻ trung)", "gender": "male"},
    {"id": "zh-CN-YunjianNeural", "lang": "zh", "name": "👨 Yunjian (Nam - Tiếng Trung review phim)", "gender": "male"},
    # 4. Traditional Chinese (Taiwan)
    {"id": "zh-TW-HsiaoChenNeural", "lang": "zh-TW", "name": "👩 HsiaoChen (Nữ - Đài Loan tự nhiên)", "gender": "female"},
    {"id": "zh-TW-YunJheNeural", "lang": "zh-TW", "name": "👨 YunJhe (Nam - Đài Loan trầm ấm)", "gender": "male"},
    # 5. Cantonese (Hong Kong)
    {"id": "zh-HK-HiuMaanNeural", "lang": "yue", "name": "👩 HiuMaan (Nữ - Quảng Đông HK TVB)", "gender": "female"},
    {"id": "zh-HK-WanLungNeural", "lang": "yue", "name": "👨 WanLung (Nam - Quảng Đông HK TVB)", "gender": "male"},
    # 6. Japanese
    {"id": "ja-JP-NanamiNeural", "lang": "ja", "name": "👩 Nanami (Nữ - Tiếng Nhật trong trẻo)", "gender": "female"},
    {"id": "ja-JP-KeitaNeural", "lang": "ja", "name": "👨 Keita (Nam - Tiếng Nhật tự nhiên)", "gender": "male"},
    # 7. Korean
    {"id": "ko-KR-SunHiNeural", "lang": "ko", "name": "👩 SunHi (Nữ - Tiếng Hàn chuẩn Seoul)", "gender": "female"},
    {"id": "ko-KR-InJoonNeural", "lang": "ko", "name": "👨 InJoon (Nam - Tiếng Hàn trầm ấm)", "gender": "male"},
    {"id": "ko-KR-HyunsuMultilingualNeural", "lang": "ko", "name": "👨 Hyunsu (Nam - Tiếng Hàn thuyết minh)", "gender": "male"},
    # 8. Thai
    {"id": "th-TH-PremwadeeNeural", "lang": "th", "name": "👩 Premwadee (Nữ - Tiếng Thái tự nhiên)", "gender": "female"},
    {"id": "th-TH-NiwatNeural", "lang": "th", "name": "👨 Niwat (Nam - Tiếng Thái thuyết minh)", "gender": "male"},
    # 9. Indonesian
    {"id": "id-ID-GadisNeural", "lang": "id", "name": "👩 Gadis (Nữ - Tiếng Indonesia)", "gender": "female"},
    {"id": "id-ID-ArdiNeural", "lang": "id", "name": "👨 Ardi (Nam - Tiếng Indonesia)", "gender": "male"},
    # 10. Malay
    {"id": "ms-MY-YasminNeural", "lang": "ms", "name": "👩 Yasmin (Nữ - Tiếng Mã Lai Malaysia)", "gender": "female"},
    {"id": "ms-MY-OsmanNeural", "lang": "ms", "name": "👨 Osman (Nam - Tiếng Mã Lai Malaysia)", "gender": "male"},
    # 11. Filipino / Tagalog
    {"id": "fil-PH-BlessicaNeural", "lang": "fil", "name": "👩 Blessica (Nữ - Tiếng Philippines)", "gender": "female"},
    {"id": "fil-PH-AngeloNeural", "lang": "fil", "name": "👨 Angelo (Nam - Tiếng Philippines)", "gender": "male"},
    # 12. Khmer (Cambodia)
    {"id": "km-KH-SreymomNeural", "lang": "km", "name": "👩 Sreymom (Nữ - Tiếng Khmer Campuchia)", "gender": "female"},
    {"id": "km-KH-PisethNeural", "lang": "km", "name": "👨 Piseth (Nam - Tiếng Khmer Campuchia)", "gender": "male"},
    # 13. Lao
    {"id": "lo-LA-KeomanyNeural", "lang": "lo", "name": "👩 Keomany (Nữ - Tiếng Lào tự nhiên)", "gender": "female"},
    {"id": "lo-LA-ChanthavongNeural", "lang": "lo", "name": "👨 Chanthavong (Nam - Tiếng Lào trầm ấm)", "gender": "male"},
    # 14. Myanmar (Burmese)
    {"id": "my-MM-NilarNeural", "lang": "my", "name": "👩 Nilar (Nữ - Tiếng Myanmar)", "gender": "female"},
    {"id": "my-MM-ThihaNeural", "lang": "my", "name": "👨 Thiha (Nam - Tiếng Myanmar)", "gender": "male"},
    # 15. Hindi (India)
    {"id": "hi-IN-SwaraNeural", "lang": "hi", "name": "👩 Swara (Nữ - Tiếng Hindi Ấn Độ)", "gender": "female"},
    {"id": "hi-IN-MadhurNeural", "lang": "hi", "name": "👨 Madhur (Nam - Tiếng Hindi Ấn Độ)", "gender": "male"},
    # 16. Arabic
    {"id": "ar-SA-ZariyahNeural", "lang": "ar", "name": "👩 Zariyah (Nữ - Tiếng Ả Rập chuẩn)", "gender": "female"},
    {"id": "ar-SA-HamedNeural", "lang": "ar", "name": "👨 Hamed (Nam - Tiếng Ả Rập thuyết minh)", "gender": "male"},
    # 17. Turkish
    {"id": "tr-TR-EmelNeural", "lang": "tr", "name": "👩 Emel (Nữ - Tiếng Thổ Nhĩ Kỳ)", "gender": "female"},
    {"id": "tr-TR-AhmetNeural", "lang": "tr", "name": "👨 Ahmet (Nam - Tiếng Thổ Nhĩ Kỳ)", "gender": "male"},
    # 18. Spanish (Spain & LatAm)
    {"id": "es-ES-ElviraNeural", "lang": "es", "name": "👩 Elvira (Nữ - Tây Ban Nha Châu Âu)", "gender": "female"},
    {"id": "es-MX-JorgeNeural", "lang": "es", "name": "👨 Jorge (Nam - Tây Ban Nha Mỹ Latin)", "gender": "male"},
    {"id": "es-MX-DaliaNeural", "lang": "es", "name": "👩 Dalia (Nữ - Tây Ban Nha Mỹ Latin)", "gender": "female"},
    # 19. French
    {"id": "fr-FR-DeniseNeural", "lang": "fr", "name": "👩 Denise (Nữ - Tiếng Pháp chuẩn Paris)", "gender": "female"},
    {"id": "fr-FR-HenriNeural", "lang": "fr", "name": "👨 Henri (Nam - Tiếng Pháp lịch lãm)", "gender": "male"},
    # 20. German
    {"id": "de-DE-KatjaNeural", "lang": "de", "name": "👩 Katja (Nữ - Tiếng Đức tự nhiên)", "gender": "female"},
    {"id": "de-DE-ConradNeural", "lang": "de", "name": "👨 Conrad (Nam - Tiếng Đức thuyết minh)", "gender": "male"},
    # 21. Italian
    {"id": "it-IT-ElsaNeural", "lang": "it", "name": "👩 Elsa (Nữ - Tiếng Ý tự nhiên)", "gender": "female"},
    {"id": "it-IT-DiegoNeural", "lang": "it", "name": "👨 Diego (Nam - Tiếng Ý trầm ấm)", "gender": "male"},
    # 22. Portuguese
    {"id": "pt-BR-FranciscaNeural", "lang": "pt", "name": "👩 Francisca (Nữ - Tiếng Bồ Đào Nha)", "gender": "female"},
    {"id": "pt-BR-AntonioNeural", "lang": "pt", "name": "👨 Antonio (Nam - Tiếng Bồ Đào Nha)", "gender": "male"},
    # 23. Russian
    {"id": "ru-RU-SvetlanaNeural", "lang": "ru", "name": "👩 Svetlana (Nữ - Tiếng Nga tự nhiên)", "gender": "female"},
    {"id": "ru-RU-DmitryNeural", "lang": "ru", "name": "👨 Dmitry (Nam - Tiếng Nga thuyết minh)", "gender": "male"},
    # 24. Dutch
    {"id": "nl-NL-FennaNeural", "lang": "nl", "name": "👩 Fenna (Nữ - Tiếng Hà Lan)", "gender": "female"},
    {"id": "nl-NL-MaartenNeural", "lang": "nl", "name": "👨 Maarten (Nam - Tiếng Hà Lan)", "gender": "male"},
    # 25. Polish
    {"id": "pl-PL-ZofiaNeural", "lang": "pl", "name": "👩 Zofia (Nữ - Tiếng Ba Lan)", "gender": "female"},
    {"id": "pl-PL-MarekNeural", "lang": "pl", "name": "👨 Marek (Nam - Tiếng Ba Lan)", "gender": "male"},
    # 26. Swedish
    {"id": "sv-SE-SofieNeural", "lang": "sv", "name": "👩 Sofie (Nữ - Tiếng Thuỵ Điển)", "gender": "female"},
    {"id": "sv-SE-MattiasNeural", "lang": "sv", "name": "👨 Mattias (Nam - Tiếng Thuỵ Điển)", "gender": "male"},
]

WHISPER_MODELS = [
    {
        "id": "large-v3-turbo",
        "name": "🔥 Large-v3 Turbo (~800MB) — Chuẩn Rạp Phim, ít sai chính tả nhất (Khuyên dùng)",
    },
    {
        "id": "small",
        "name": "⚡ Small (~465MB) — Nhanh & Nhẹ cho thoại rõ ràng",
    },
    {
        "id": "medium",
        "name": "💎 Medium (~1.5GB) — Chi tiết cao cho đa ngôn ngữ khó",
    },
    {
        "id": "base",
        "name": "🚀 Base (~145MB) — Siêu tốc cho phim dài hàng giờ",
    },
]

SUBTITLE_THEMES = [
    {
        "id": "fb_karaoke_pink",
        "name": "🔥 Chữ Chạy Nhảy Màu Hồng Từng Từ (Chuẩn Facebook Reels / Sơ Hở Là Hài)",
        "primary": "&H00FFFFFF",
        "highlight": "&H00C83DFF",
        "outline": "&H00080808",
        "back": "&H80000000",
        "border_style": 1,
        "karaoke_pop": True,
    },
    {
        "id": "tiktok_karaoke_gold",
        "name": "⚡ Chữ Chạy Nhảy Màu Vàng Từng Từ (Chuẩn TikTok / CapCut Viral)",
        "primary": "&H00FFFFFF",
        "highlight": "&H0015D6FF",
        "outline": "&H00080808",
        "back": "&H80000000",
        "border_style": 1,
        "karaoke_pop": True,
    },
    {
        "id": "reels_karaoke_cyan",
        "name": "💎 Chữ Chạy Nhảy Màu Xanh Cyan Từng Từ (Reels / Shorts Hiện Đại)",
        "primary": "&H00FFFFFF",
        "highlight": "&H00F2E622",
        "outline": "&H00080808",
        "back": "&H80000000",
        "border_style": 1,
        "karaoke_pop": True,
    },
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


VOICE_PRESET_TUNING: dict[str, tuple[str, int, int]] = {
    # virtual_voice_id -> (underlying_edge_neural_voice, rate_delta_pct, pitch_delta_hz)
    "vi-VN-CapCutReview1": ("vi-VN-NamMinhNeural", 11, 2),
    "vi-VN-CapCutReview2": ("vi-VN-HoaiMyNeural", 10, -2),
    "vi-VN-CapCutSweetGirl": ("vi-VN-HoaiMyNeural", 3, 5),
    "vi-VN-CapCutLivelyGirl": ("vi-VN-HoaiMyNeural", 12, 4),
    "vi-VN-QuynhAnhNorth": ("vi-VN-HoaiMyNeural", 1, 2),
    "vi-VN-CapCutConfidentGuy": ("vi-VN-NamMinhNeural", 8, 3),
    "vi-VN-BinhBossMale": ("vi-VN-NamMinhNeural", -3, -7),
    "vi-VN-DoanSouthFemale": ("vi-VN-HoaiMyNeural", -3, -6),
    "vi-VN-CapCutTeenGirl": ("vi-VN-HoaiMyNeural", 7, 13),
}


def resolve_edge_voice_preset(voice_id: str, rate_str: str = "+0%", pitch_str: str = "+0Hz") -> tuple[str, str, str]:
    """Resolves virtual CapCut/DramaHub voice IDs into valid Edge-TTS voice + combined rate/pitch strings."""
    tuning = VOICE_PRESET_TUNING.get(voice_id)
    if not tuning:
        return voice_id, rate_str, pitch_str
    base_v, d_rate, d_pitch = tuning
    try:
        cur_r = int(str(rate_str or "+0%").replace("%", "").replace("+", "").strip() or "0")
    except Exception:
        cur_r = 0
    try:
        cur_p = int(str(pitch_str or "+0Hz").replace("Hz", "").replace("hz", "").replace("+", "").strip() or "0")
    except Exception:
        cur_p = 0
    new_r = max(-45, min(65, cur_r + d_rate))
    new_p = max(-30, min(30, cur_p + d_pitch))
    return base_v, f"{new_r:+d}%", f"{new_p:+d}Hz"


def default_voice_for_lang(target_lang: str, prefer_gender: str = "female") -> str:
    matches = [v for v in SUPPORTED_VOICES if v["lang"] == target_lang]
    if not matches:
        return "vi-VN-HoaiMyNeural"
    for m in matches:
        if m["gender"] == prefer_gender:
            return m["id"]
    return matches[0]["id"]
