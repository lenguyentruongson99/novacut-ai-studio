from __future__ import annotations

import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
WORKSPACE_DIR = BASE_DIR / "workspace"
PROJECTS_DIR = WORKSPACE_DIR / "ai_projects"
ASSETS_DIR = WORKSPACE_DIR / "assets"

for _d in (WORKSPACE_DIR, PROJECTS_DIR, ASSETS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def ensure_ffmpeg() -> tuple[str, str]:
    node_dir = str(Path.home() / ".local" / "bin")
    if os.path.isdir(node_dir) and node_dir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{node_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path and ffprobe_path:
        return ffmpeg_path, ffprobe_path

    import static_ffmpeg

    static_ffmpeg.add_paths()
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError("Không thể khởi tạo ffmpeg / ffprobe.")
    return ffmpeg_path, ffprobe_path


NARRATION_VOICES = [
    {"id": "vi-VN-HoaiMyNeural", "lang": "vi", "gender": "female", "name": "👩 Hoài My (Tiếng Việt - Nữ truyền cảm)"},
    {"id": "vi-VN-NamMinhNeural", "lang": "vi", "gender": "male", "name": "👨 Nam Minh (Tiếng Việt - Nam trầm ấm)"},
    {"id": "en-US-AriaNeural", "lang": "en", "gender": "female", "name": "👩 Aria (English - Female Cinematic)"},
    {"id": "en-US-ChristopherNeural", "lang": "en", "gender": "male", "name": "👨 Christopher (English - Male Narrator)"},
    {"id": "th-TH-PremwadeeNeural", "lang": "th", "gender": "female", "name": "👩 Premwadee (Tiếng Thái - Nữ)"},
    {"id": "th-TH-NiwatNeural", "lang": "th", "gender": "male", "name": "👨 Niwat (Tiếng Thái - Nam)"},
    {"id": "es-ES-ElviraNeural", "lang": "es", "gender": "female", "name": "👩 Elvira (Tiếng Tây Ban Nha - Nữ)"},
    {"id": "es-MX-JorgeNeural", "lang": "es", "gender": "male", "name": "👨 Jorge (Tiếng Tây Ban Nha - Nam)"},
    {"id": "zh-CN-XiaoxiaoNeural", "lang": "zh", "gender": "female", "name": "👩 Xiaoxiao (Tiếng Trung - Nữ)"},
    {"id": "zh-CN-YunxiNeural", "lang": "zh", "gender": "male", "name": "👨 Yunxi (Tiếng Trung - Nam)"},
    {"id": "ja-JP-NanamiNeural", "lang": "ja", "gender": "female", "name": "👩 Nanami (Tiếng Nhật - Nữ)"},
    {"id": "ja-JP-KeitaNeural", "lang": "ja", "gender": "male", "name": "👨 Keita (Tiếng Nhật - Nam)"},
    {"id": "ko-KR-SunHiNeural", "lang": "ko", "gender": "female", "name": "👩 SunHi (Tiếng Hàn - Nữ)"},
    {"id": "ko-KR-InJoonNeural", "lang": "ko", "gender": "male", "name": "👨 InJoon (Tiếng Hàn - Nam)"},
]


def voice_for_lang_and_gender(lang: str, gender: str) -> str:
    matches = [v for v in NARRATION_VOICES if v["lang"] == lang]
    if not matches:
        matches = [v for v in NARRATION_VOICES if v["lang"] == "vi"]
    for m in matches:
        if m["gender"] == gender:
            return m["id"]
    return matches[0]["id"]


STORY_PRESETS = [
    {
        "id": "cyber_girl_cat",
        "title": "🌃 Cô gái Sài Gòn tương lai & Chú mèo phát sáng",
        "idea": "Một cô gái trẻ xinh đẹp đi dưới cơn mưa đêm rực rỡ ánh đèn neon, tình cờ gặp chú mèo máy phát sáng dẫn cô đến khu vườn bí mật trên tầng thượng.",
        "visual_style": "Photorealistic cinematic 8k, anamorphic 35mm lens, rain reflections, cyberpunk warm neon & teal lighting",
    },
    {
        "id": "ancient_lantern",
        "title": "🏮 Thiếu nữ phố cổ đèn lồng & Điều ước đêm trăng",
        "idea": "Thiếu nữ mặc trang phục lụa thanh lịch bước qua cây cầu gỗ rực rỡ hàng ngàn đèn lồng bay lên bầu trời đêm trăng tròn, mở ra khung cảnh thần tiên.",
        "visual_style": "Hyper-realistic fantasy cinema, golden lantern glow, shallow depth of field, Kodak Vision3 film look",
    },
    {
        "id": "love_coffee_rain",
        "title": "☕ Cuộc gặp gỡ định mệnh ở tiệm cà phê chiều mưa",
        "idea": "Cô gái hoạ sĩ trẻ ngồi vẽ bên khung cửa kính tiệm cà phê ấm áp chiều mưa, chàng nhạc sĩ bước vào che chung chiếc ô và bắt đầu cuộc trò chuyện dịu dàng.",
        "visual_style": "Photorealistic romantic cinema, warm tungsten cafe lights against rainy street bokeh, 50mm f/1.4",
    },
    {
        "id": "ocean_healing",
        "title": "🌊 Hành trình chữa lành bên bờ biển bình minh",
        "idea": "Cô gái trẻ rời thành phố ồn ào về ngôi làng ven biển lúc bình minh, chạy dọc bờ cát trắng lắng nghe tiếng sóng và tìm lại nụ cười bình yên.",
        "visual_style": "Photorealistic natural sunlight, golden hour coastal cinematography, 50mm prime lens, airy warm tones",
    },
]

DANCER_PRESETS = [
    {
        "id": "kpop_street",
        "name": "💃 Nữ Idol K-Pop Streetwear (Giống thật 100% - Studio Neon)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a gorgeous 22-year-old East Asian female K-pop dancer, "
            "natural realistic skin texture, expressive almond eyes, glossy long dark brown wavy hair, "
            "wearing trendy white cropped jacket, sleek black high-waist cargo pants and white sneakers, "
            "inside a modern dark dance studio with glowing cyan and pink neon tube lights on the wall, "
            "sharp focus, 50mm f/1.8 DSLR lens, 8k ultra-realistic human photography"
        ),
    },
    {
        "id": "viet_aodai_modern",
        "name": "🌸 Thiếu nữ Việt Áo Dài Cách Tân Hiện Đại (Duyên dáng & Tươi trẻ)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a graceful 22-year-old Vietnamese young woman, "
            "sweet radiant smile, silky long black hair, natural porcelain skin texture, "
            "wearing a stylish pastel lotus-pink modern silk Ao Dai cach tan with flowing white silk pants, "
            "in an artistic lantern-lit garden pavilion with warm golden bokeh, 50mm f/1.8 DSLR, 8k realistic photo"
        ),
    },
    {
        "id": "elegant_modern",
        "name": "✨ Mỹ nhân Thanh lịch Váy trắng Dự tiệc (Sang trọng)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a stunning 23-year-old Vietnamese young woman, "
            "radiant natural smile, silky straight black hair, realistic skin pores and soft makeup, "
            "wearing an elegant flowing knee-length white satin dress and silver heels, "
            "in a luxury modern penthouse lounge with warm golden bokeh city lights at night, "
            "50mm f/1.8 lens, 8k ultra-realistic human portrait photography"
        ),
    },
    {
        "id": "red_gala_queen",
        "name": "🔥 Nữ Hoàng Váy Đỏ Dạ Hội Quyến Rũ (Sân khấu Ánh Vàng)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a glamorous 24-year-old Asian female dancer, "
            "captivating eyes, wavydark hair, realistic natural skin texture, "
            "wearing a chic fitted crimson red cocktail dance dress and sparkling heels, "
            "under warm golden spotlight in a luxury theater lounge, 8k DSLR photography"
        ),
    },
    {
        "id": "campus_youth",
        "name": "🎀 Nữ Sinh Hàn Quốc Năng Động (Tươi sáng, Đáng yêu)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a cute energetic 20-year-old Korean female dancer, "
            "bright cheerful smile, ponytail hair with soft bangs, realistic skin, "
            "wearing preppy pastel blue cardigan crop top, pleated plaid tennis skirt and clean white sneakers, "
            "in a sunlit modern dance practice room with mirror wall, 8k DSLR photography"
        ),
    },
    {
        "id": "cyber_club",
        "name": "🎧 Nữ DJ / Dancer Cyberpunk Năng động (Sân khấu Laser)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a charismatic 22-year-old Asian female street dancer, "
            "stylish silver-highlighted bob hair, confident smile, realistic human skin, "
            "wearing futuristic metallic silver bomber vest, black sporty crop top and techwear pants, "
            "on a vibrant futuristic concert stage with laser beams and volumetric lights, 8k DSLR photography"
        ),
    },
    {
        "id": "beach_sunset",
        "name": "🌅 Cô gái Năng động Nhảy bên Bãi biển Hoàng hôn",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a cheerful 21-year-old Asian woman dancer, "
            "long ponytail hair blowing gently in sea breeze, warm natural sunlit skin, "
            "wearing stylish pastel pink summer crop top and white denim shorts, "
            "on a scenic tropical beach boardwalk at golden sunset with warm ocean glow, 8k DSLR photography"
        ),
    },
    {
        "id": "scifi_valkyrie",
        "name": "🛡️ Nữ Chiến Binh Bạc Sci-Fi Tương Lai (Cá tính, Độc đáo)",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a stunning 23-year-old Asian female heroine, "
            "sharp expressive gaze, sleek high ponytail, realistic human skin, "
            "wearing futuristic sleek white-and-silver cybernetic bodysuit armor with glowing cyan accents, "
            "inside a high-tech holographic starship hall, 8k cinema DSLR photography"
        ),
    },
]

MC_AVATAR_PRESETS = [
    {
        "id": "mc_news_studio",
        "name": "🎙️ Nữ MC Truyền Hình / Tin Tức Thanh Lịch (Chuyên nghiệp)",
        "prompt": (
            "Photorealistic medium close-up DSLR portrait from waist up of a poised 24-year-old Vietnamese female TV presenter, "
            "looking directly into camera with a warm trustworthy smile, silky shoulder-length dark hair, natural skin texture, "
            "wearing a tailored pearl-white blazer over silk blouse, modern broadcast studio background with soft blue bokeh, 85mm f/1.8"
        ),
    },
    {
        "id": "mc_beauty_creator",
        "name": "💄 Nữ KOL / Chuyên Gia Review & Bán Hàng Duyên Dáng",
        "prompt": (
            "Photorealistic waist-up DSLR portrait of a charming 22-year-old Asian female lifestyle creator, "
            "looking directly at camera with friendly expressive eyes and natural smile, glossy wavy brown hair, "
            "wearing stylish pastel beige off-shoulder knit top, cozy aesthetic studio room with warm fairy lights bokeh, 85mm f/1.8"
        ),
    },
    {
        "id": "mc_teacher",
        "name": "📚 Cô Giáo Ngoại Ngữ / Diễn Giả Thân Thiện",
        "prompt": (
            "Photorealistic waist-up DSLR portrait of an intelligent attractive 25-year-old Asian female teacher, "
            "warm encouraging smile looking at camera, neat stylish glasses optional, long straight dark hair, "
            "wearing smart-casual cream blouse, sunlit modern library bookshelf soft bokeh background, 85mm f/1.8"
        ),
    },
    {
        "id": "mc_tech_streamer",
        "name": "🎧 Nữ Streamer / Reviewer Công Nghệ & Game Cá Tính",
        "prompt": (
            "Photorealistic waist-up DSLR portrait of a cute 21-year-old Asian female streamer wearing sleek wireless headphones around neck, "
            "bright lively smile looking straight at camera, modern RGB gaming creator room bokeh background, 85mm f/1.8"
        ),
    },
]

DANCE_STYLES = [
    {
        "id": "kpop_groove",
        "name": "🎵 K-Pop Trend Choreography (Động tác Idol cuốn hút, đa tư thế)",
        "poses": [
            "standing center facing camera with a bright confident smile, one hand on hip and one hand making a stylish peace pose, full body from head to toe visible",
            "performing an energetic K-pop dance step, hips swaying left, right arm raised gracefully above head, smiling joyfully at camera, full body visible",
            "performing a trendy K-pop point choreography move, leaning slightly right, making a cute cheek-heart gesture with hands, dynamic lively posture, full body visible",
            "in mid-dance groove with knees slightly bent, arms extended stylishly to the sides catching the beat, hair flowing with motion, full body visible",
            "performing a graceful dance turn looking back over shoulder toward camera with a radiant wink and smile, full body visible",
        ],
    },
    {
        "id": "hiphop_shuffle",
        "name": "🔥 Vinahouse / Shuffle & Hip-Hop Sôi động (Bắt nhịp trống căng)",
        "poses": [
            "standing in a cool street hip-hop stance facing camera, confident expression, arms posed stylishly, full body visible",
            "performing a dynamic Melbourne shuffle dance step, one foot kicking forward, arms pumping in rhythm, energetic joyful expression, full body visible",
            "dropping into a smooth club dance bounce groove, shoulders tilted, hands throwing a clean dance gesture, full body visible",
            "sliding sideways in a crisp urban choreography move, hair tossing dynamically, bright charismatic smile, full body visible",
        ],
    },
    {
        "id": "graceful_wave",
        "name": "🌸 Nhảy Mềm mại & Quyến rũ (Uyển chuyển theo giai điệu)",
        "poses": [
            "standing gracefully facing camera with soft enchanting smile, hands posed delicately near collarbone, full body visible",
            "performing a fluid contemporary wave dance movement, silhouette curving elegantly, one arm sweeping upward, full body visible",
            "stepping lightly in rhythm with outfit and hair swaying gently, warm captivating gaze at camera, full body visible",
            "twirling softly with arms open gracefully, dreamy joyful expression, full body visible",
        ],
    },
]

BUILTIN_BEATS = [
    {"id": "vinahouse_136", "name": "🔥 Vinahouse Remix Căng Đét (136 BPM — Nhảy cực sung)", "bpm": 136, "style": "vinahouse"},
    {"id": "edm_128", "name": "⚡ EDM Pop Festival Sôi Động (128 BPM — Nhảy cực cuốn)", "bpm": 128, "style": "edm"},
    {"id": "kpop_118", "name": "💖 K-Pop Dance Pop Tươi Trẻ (118 BPM — Bắt trend)", "bpm": 118, "style": "kpop"},
    {"id": "disco_120", "name": "🪩 Disco Funky Vui Nhộn (120 BPM — Sảng khoái)", "bpm": 120, "style": "disco"},
    {"id": "house_122", "name": "🌙 Deep Neon House Thời Thượng (122 BPM — Mượt mà)", "bpm": 122, "style": "house"},
    {"id": "hiphop_98", "name": "🎤 Hip-Hop Trap Groove (98 BPM — Ngầu & Chất)", "bpm": 98, "style": "hiphop"},
]

COLOR_GRADES = [
    {"id": "natural", "name": "🎨 Tự nhiên Chuẩn Gốc (Natural 8K)"},
    {"id": "kodak_warm", "name": "🎞️ Phim Nhựa Ấm Áp (Kodak Vision3 Warm)"},
    {"id": "teal_orange", "name": "🎬 Bom Tấn Hollywood (Teal & Orange)"},
    {"id": "cyber_neon", "name": "🌌 Đêm Neon Tương Lai (Vibrant Cyber)"},
    {"id": "letterbox_cinema", "name": "📽️ Màn Ảnh Rộng Chiếu Rạp (Viền Đen 2.35:1)"},
]
