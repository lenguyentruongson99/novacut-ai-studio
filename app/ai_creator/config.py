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
        "id": "tt_shop_hallway_camisole",
        "name": "🛍️ Mẫu #1 Em Xinh Shop: Nữ Việt Trẻ Hành Lang Căn Hộ Đèn Ấm — Áo Hai Dây Vàng Kem & Short Trắng (Khung 3/4 Giống Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3sArp/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a gorgeous 21-year-old Vietnamese young woman, "
            "natural fair porcelain skin texture with subtle pores, soft rosy Douyin makeup, glossy long dark brown wavy hair, "
            "warm charming smile looking straight at camera"
        ),
        "default_outfit_prompt": "wearing a cute pale butter-yellow bubble-hem camisole top and crisp white high-waist shorts",
        "room_prompt": (
            "standing in a lived-in warm beige Vietnamese apartment hallway with recessed ceiling downlights, dark baseboard, "
            "wooden door and clean tiled floor, natural warm indoor lighting, iPhone 15 Pro main camera, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a gorgeous 21-year-old Vietnamese young woman, "
            "natural fair porcelain skin texture with subtle pores, soft rosy Douyin makeup, glossy long dark brown wavy hair, "
            "warm charming smile looking straight at camera, wearing a cute pale butter-yellow bubble-hem camisole top and crisp white high-waist shorts, "
            "standing in a lived-in warm beige Vietnamese apartment hallway with recessed ceiling downlights, dark baseboard, "
            "wooden door and clean tiled floor, natural warm indoor lighting, iPhone 15 Pro main camera, ultra-photorealistic"
        ),
    },
    {
        "id": "tt_cardigan_bedroom",
        "name": "🎀 Mẫu #2 Thuỳ 60K Tim: Nàng Thơ Áo Trễ Vai Cardigan Kem & Chân Váy Ngắn — Phòng Căn Hộ Tủ Gỗ Ấm (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3quc8/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a beautiful 22-year-old Vietnamese young woman, "
            "long dark wavy hair flowing over shoulders, soft gentle smiling gaze, natural fair skin texture"
        ),
        "default_outfit_prompt": (
            "wearing a white spaghetti-strap crop top, matching white mini skirt, and a soft cream knit cardigan worn draped off-shoulder"
        ),
        "room_prompt": (
            "inside a cozy domestic Vietnamese apartment room with warm wood cabinets and soft natural indoor lighting, "
            "iPhone 15 Pro camera, ultra-photorealistic UGC fashion look"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a beautiful 22-year-old Vietnamese young woman, "
            "long dark wavy hair flowing over shoulders, soft gentle smiling gaze, natural fair skin texture, "
            "wearing a white spaghetti-strap crop top, matching white mini skirt, and a soft cream knit cardigan worn draped off-shoulder, "
            "inside a cozy domestic Vietnamese apartment room with warm wood cabinets and soft natural indoor lighting, "
            "iPhone 15 Pro camera, ultra-photorealistic UGC fashion look"
        ),
    },
    {
        "id": "tt_boutique_mirror_set",
        "name": "🪞 Mẫu #3 Thu Hoài Shop: Nữ Chủ Shop Xinh Xắn Phòng Thử Đồ Gương & Kệ Treo Đồ — Set Bộ Tiểu Thư (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3Vg3y/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a sweet 22-year-old Vietnamese female clothing shop owner, "
            "radiant friendly smile, silky dark hair, natural realistic skin texture and light glossy lips"
        ),
        "default_outfit_prompt": "wearing a chic pastel pink tweed cropped vest top and matching high-waist pleated mini skort set",
        "room_prompt": (
            "standing in a tidy home fashion boutique room with a clothing rack of pastel dresses and warm soft ceiling light, "
            "iPhone 15 Pro vertical video look, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a sweet 22-year-old Vietnamese female clothing shop owner, "
            "radiant friendly smile, silky dark hair, natural realistic skin texture and light glossy lips, "
            "wearing a chic pastel pink tweed cropped vest top and matching high-waist pleated mini skort set, "
            "standing in a tidy home fashion boutique room with a clothing rack of pastel dresses and warm soft ceiling light, "
            "iPhone 15 Pro vertical video look, ultra-photorealistic"
        ),
    },
    {
        "id": "tt_glasses_polkadot",
        "name": "👓 Mẫu #4 Linh Phối Đồ: Nữ Cute Đeo Kính Tròn Tóc Buộc Nơ — Áo Cúp Ngực Nơ Trắng & Váy Chấm Bi Đen (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3ufM2/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of an adorable 21-year-old Vietnamese young woman "
            "wearing thin round eyeglasses and a cute side scrunchie ponytail, playful cheerful smile, natural skin pores"
        ),
        "default_outfit_prompt": "wearing a crisp white strapless bow-front lace-trim top paired with a black white-polka-dot flared mini skirt",
        "room_prompt": (
            "standing in a clean minimalist bedroom with a modern white wardrobe closet and crisp natural indoor lighting, "
            "iPhone 15 Pro vertical photo, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of an adorable 21-year-old Vietnamese young woman "
            "wearing thin round eyeglasses and a cute side scrunchie ponytail, playful cheerful smile, natural skin pores, "
            "wearing a crisp white strapless bow-front lace-trim top paired with a black white-polka-dot flared mini skirt, "
            "standing in a clean minimalist bedroom with a modern white wardrobe closet and crisp natural indoor lighting, "
            "iPhone 15 Pro vertical photo, ultra-photorealistic"
        ),
    },
    {
        "id": "tt_studio_slit_gown",
        "name": "✨ Mẫu #5 Lala Lan 164K Tim: Toàn Thân Đầm Dạ Hội Xẻ Tà & Giày Cao Gót — Studio Tối Đèn Neon Sang Chảnh (Full-Body)",
        "framing": "full_body_shoes",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3GxrK/",
        "base_person_prompt": (
            "RAW full-body head-to-toe vertical 9:16 photograph of a glamorous 23-year-old Vietnamese female model, "
            "long dark wavy hair, fair luminous realistic skin, captivating graceful expression, entire body from head to high heels visible"
        ),
        "default_outfit_prompt": (
            "wearing an ivory cream form-fitting spaghetti-strap maxi evening gown with a high front-thigh slit and beige pointed-toe stiletto heels"
        ),
        "room_prompt": (
            "standing on a clean dark studio floor in front of a dark grey-brown mottled photography studio backdrop "
            "with a soft warm glowing cursive LED neon sign on the upper-left wall, studio softbox key light and warm rim light, 8k DSLR photorealistic"
        ),
        "identity_prompt": (
            "RAW full-body head-to-toe vertical 9:16 photograph of a glamorous 23-year-old Vietnamese female model, "
            "long dark wavy hair, fair luminous realistic skin, captivating graceful expression, entire body from head to high heels visible, "
            "wearing an ivory cream form-fitting spaghetti-strap maxi evening gown with a high front-thigh slit and beige pointed-toe stiletto heels, "
            "standing on a clean dark studio floor in front of a dark grey-brown mottled photography studio backdrop "
            "with a soft warm glowing cursive LED neon sign on the upper-left wall, studio softbox key light and warm rim light, 8k DSLR photorealistic"
        ),
    },
    {
        "id": "tt_peplum_set_corridor",
        "name": "🌸 Mẫu #6 Mẫn Nhi Shop: Tiểu Thư Tóc Búi Dây Chuyền Cỏ 4 Lá — Set Áo Tay Bồng Chấm Bi Vàng Kem (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3U3TY/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a pretty 21-year-old Vietnamese young woman "
            "with a soft messy updo hairstyle and face-framing strands, delicate clover pendant necklace, rosy-cheek Douyin makeup, cheerful smile"
        ),
        "default_outfit_prompt": (
            "wearing a cream butter-yellow mini-polka-dot two-piece set consisting of a puff-sleeve lace-trimmed peplum blouse with front ribbon tie and matching scalloped-hem mini skirt"
        ),
        "room_prompt": (
            "standing in a warm beige apartment hallway with recessed ceiling downlights, dark baseboard, tiled floor and brown wooden door, "
            "iPhone 15 Pro natural indoor lighting, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a pretty 21-year-old Vietnamese young woman "
            "with a soft messy updo hairstyle and face-framing strands, delicate clover pendant necklace, rosy-cheek Douyin makeup, cheerful smile, "
            "wearing a cream butter-yellow mini-polka-dot two-piece set consisting of a puff-sleeve lace-trimmed peplum blouse with front ribbon tie and matching scalloped-hem mini skirt, "
            "standing in a warm beige apartment hallway with recessed ceiling downlights, dark baseboard, tiled floor and brown wooden door, "
            "iPhone 15 Pro natural indoor lighting, ultra-photorealistic"
        ),
    },
    {
        "id": "tt_dorm_black_bodycon",
        "name": "🖤 Mẫu #7 Hanaa 142K Tim: Nữ Da Trắng Đầm Bodycon Đen Hai Dây — Phòng Ngủ Tủ Đồ Đời Thường (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3bjxq/",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 upper-thigh-up photograph of a stunning 21-year-old East Asian Vietnamese young woman, "
            "pale porcelain realistic skin, low ponytail hairstyle with soft parted front bangs, glossy lips and subtle blush, gentle dreamy expression"
        ),
        "default_outfit_prompt": "wearing a sleek fitted black double-spaghetti-strap bodycon mini dress",
        "room_prompt": (
            "inside a cozy dimly lit bedroom with a tall beige wardrobe cabinet on the left and a black metal garment rack with folded clothes on the right, "
            "soft ambient indoor smartphone lighting, iPhone 15 Pro candid look, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 upper-thigh-up photograph of a stunning 21-year-old East Asian Vietnamese young woman, "
            "pale porcelain realistic skin, low ponytail hairstyle with soft parted front bangs, glossy lips and subtle blush, gentle dreamy expression, "
            "wearing a sleek fitted black double-spaghetti-strap bodycon mini dress, "
            "inside a cozy dimly lit bedroom with a tall beige wardrobe cabinet on the left and a black metal garment rack with folded clothes on the right, "
            "soft ambient indoor smartphone lighting, iPhone 15 Pro candid look, ultra-photorealistic"
        ),
    },
    {
        "id": "tt_male_streetwear_shop",
        "name": "👕 Mẫu Nam Trẻ Bán Đồ Nam (Áo Polo / Sơ Mi / Streetwear) — Phòng Căn Hộ Hiện Đại (Khung 3/4)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "",
        "base_person_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a handsome 23-year-old Vietnamese young man, "
            "clean trendy Korean-Viet hairstyle, friendly confident smile, natural realistic skin texture"
        ),
        "default_outfit_prompt": "wearing a crisp cream oversized knit polo shirt and tailored black casual trousers",
        "room_prompt": (
            "standing in a clean modern minimalist apartment room with warm wood wardrobe and natural daylight, "
            "iPhone 15 Pro camera, ultra-photorealistic"
        ),
        "identity_prompt": (
            "RAW candid smartphone vertical 9:16 3/4 thigh-up photograph of a handsome 23-year-old Vietnamese young man, "
            "clean trendy Korean-Viet hairstyle, friendly confident smile, natural realistic skin texture, "
            "wearing a crisp cream oversized knit polo shirt and tailored black casual trousers, "
            "standing in a clean modern minimalist apartment room with warm wood wardrobe and natural daylight, "
            "iPhone 15 Pro camera, ultra-photorealistic"
        ),
    },
    {
        "id": "kpop_street",
        "name": "💃 Nữ Idol K-Pop Streetwear (Studio Đèn Neon)",
        "framing": "full_body_shoes",
        "ref_tiktok_url": "",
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
        "framing": "full_body_shoes",
        "ref_tiktok_url": "",
        "identity_prompt": (
            "Photorealistic RAW full-body photograph of a graceful 22-year-old Vietnamese young woman, "
            "sweet radiant smile, silky long black hair, natural porcelain skin texture, "
            "wearing a stylish pastel lotus-pink modern silk Ao Dai cach tan with flowing white silk pants, "
            "in an artistic lantern-lit garden pavilion with warm golden bokeh, 50mm f/1.8 DSLR, 8k realistic photo"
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
        "id": "tiktok_shop_cute_sway",
        "name": "🛍️ Nhảy Bán Quần Áo TikTok Cute — Lắc Hông Nhẹ + Tay Chạm Má & Eo (Giữ Rõ Form Đồ — Chuẩn Link #1, #3, #4, #6)",
        "wan_prompt_1": (
            "The person performs a cute upbeat TikTok fashion dance in place facing the camera, rhythmic gentle hip sway left and right, "
            "graceful hand gestures pointing near cheeks and resting on waist, cheerful natural smile and subtle playful lip-sync, "
            "hair and clothing fabric folds bounce and sway realistically with body motion, 100% static locked-off tripod camera, steady room background."
        ),
        "wan_prompt_2": (
            "Continuing the cute TikTok dance smoothly in place, shoulders bouncing lightly to the beat, one hand raised gracefully while hips sway in rhythm, "
            "sweet eye contact and natural smile at camera, clothing silhouette stays front-facing and clearly visible, static locked-off camera."
        ),
        "poses": [
            "standing center facing camera with a cheerful charming smile, one hand lightly on waist and one hand near cheek in a cute TikTok pose",
            "swaying hips gently to the left in an upbeat TikTok fashion dance, hands making a playful gesture at chest level, fabric draping naturally",
            "swaying hips to the right with a sweet wink and bright smile, one arm raised lightly in rhythm while keeping outfit front-facing",
            "bouncing shoulders gently in rhythm with both hands framing a cute cheek pose, hair swaying softly",
        ],
    },
    {
        "id": "tiktok_bedroom_hand_bounce",
        "name": "🖤 Nhảy Nhún Vai & Đưa Tay Nhịp Nhàng Trong Phòng — Thần Thái Cuốn Hút Tự Nhiên (Chuẩn Link #2, #7)",
        "wan_prompt_1": (
            "The young model performs a viral compact TikTok upper-body and hip bounce dance in place, raising relaxed hands to shoulder height "
            "with rhythmic wrist and finger gestures, gentle torso sway and soft head tilt synced to the beat, alternating dreamy half-lidded and sweet smiling expressions, "
            "realistic fabric movement, completely static locked-off vertical smartphone camera."
        ),
        "wan_prompt_2": (
            "Seamless continuation of the rhythmic TikTok dance in place, gentle hip and shoulder groove, hands moving smoothly near collarbone and waist, "
            "natural breathing and hair motion, soft warm gaze into the lens, static locked-off camera."
        ),
        "poses": [
            "standing facing camera with a soft captivating expression, both palms raised delicately near shoulder height in a trendy TikTok dance bounce",
            "tilting head slightly with gentle torso and hip sway, fingers making a soft rhythmic TikTok gesture, natural indoor look",
            "smiling softly at camera while swaying shoulders in rhythm, hands posed gracefully near chest",
            "performing a smooth compact hip groove in place with relaxed arms catching the beat",
        ],
    },
    {
        "id": "tiktok_sensual_remix_full",
        "name": "✨ Nhảy Remix Quyến Rũ Toàn Thân — Dáng S-Curve & Vuốt Tóc Uyển Chuyển (Chuẩn Đầm Dài / Body Link #5)",
        "wan_prompt_1": (
            "The glamorous model performs a smooth slow sensual remix TikTok dance in place, fluid S-curve hip sway, "
            "gracefully raising one arm overhead while the other hand glides along her waist, dress fabric and slit draping fluidly with her movement, "
            "confident enchanting gaze at camera, 100% static locked-off studio camera."
        ),
        "wan_prompt_2": (
            "Continuing the fluid elegant dance choreography in place, bringing hands delicately together near chin and collarbone while hips sway smoothly to the remix beat, "
            "glossy hair shifting naturally, static locked-off studio camera."
        ),
        "poses": [
            "standing in a graceful S-curve silhouette facing camera, one hand near collarbone, captivating gaze, full outfit clearly visible",
            "performing a fluid sensual remix dance sway, one arm raised gracefully near hair while dress drapes smoothly",
            "swaying hips softly to the music with hands posed delicately at waist, warm studio lighting",
            "stepping lightly in place with poised posture and enchanting smile toward camera",
        ],
    },
    {
        "id": "tiktok_fashion_fit_check",
        "name": "👗 Nhảy Khoe Form Đồ Bán Hàng (Nhún Nhạc Trước Mặt + Nghiêng Eo 35° Khoe Dáng Áo/Váy Chuẩn Shop)",
        "wan_prompt_1": (
            "The fashion model dances cheerfully to upbeat TikTok music while showcasing her outfit, gentle hip sway facing camera, "
            "then pivoting slightly 35 degrees to show the flattering waist fit and fabric drape of the clothing, bright friendly smile, "
            "natural hand movement smoothing the outfit hem playfully, static locked-off camera."
        ),
        "wan_prompt_2": (
            "Turning smoothly back to face the camera while continuing the upbeat rhythmic TikTok dance bounce, cute hand wave and radiant smile, "
            "fabric moving naturally with every beat, static locked-off camera."
        ),
        "poses": [
            "standing facing camera showcasing the front fit of the outfit with a bright smile and cute TikTok hand pose",
            "angled 35 degrees in a playful dance sway showing the flattering waist silhouette and fabric drape while smiling at camera",
            "facing camera in a lively rhythmic hip bounce with hands near waist highlighting the outfit",
        ],
    },
    {
        "id": "kpop_groove",
        "name": "🎵 K-Pop Trend Choreography (Động tác Idol cuốn hút, năng động)",
        "wan_prompt_1": (
            "The dancer performs an energetic K-pop TikTok trend dance choreography in place, crisp rhythmic arm and hand point moves, "
            "lively hip sway and joyful idol smile at camera, hair and outfit moving naturally, static locked-off camera."
        ),
        "wan_prompt_2": (
            "Continuing the upbeat K-pop dance smoothly, cute cheek-heart hand gesture and bouncy shoulder groove to the beat, static locked-off camera."
        ),
        "poses": [
            "standing center facing camera with a bright confident smile, one hand on hip and one hand making a stylish peace pose, full body from head to toe visible",
            "performing an energetic K-pop dance step, hips swaying left, right arm raised gracefully above head, smiling joyfully at camera, full body visible",
            "performing a trendy K-pop point choreography move, leaning slightly right, making a cute cheek-heart gesture with hands, dynamic lively posture, full body visible",
            "in mid-dance groove with knees slightly bent, arms extended stylishly to the sides catching the beat, hair flowing with motion, full body visible",
        ],
    },
    {
        "id": "hiphop_shuffle",
        "name": "🔥 Vinahouse / Remix Sôi Động (Nhún Nhịp Trống Căng)",
        "wan_prompt_1": (
            "The dancer performs an energetic upbeat Vinahouse remix TikTok dance, bouncy rhythm synced to punchy bass, "
            "confident charismatic hand and shoulder choreography, hair tossing naturally, static locked-off camera."
        ),
        "wan_prompt_2": (
            "Continuing the high-energy remix dance groove smoothly in place, dynamic arm gestures and radiant smile at camera, static locked-off camera."
        ),
        "poses": [
            "standing in a cool street hip-hop stance facing camera, confident expression, arms posed stylishly, full body visible",
            "performing a dynamic Melbourne shuffle dance step, one foot kicking forward, arms pumping in rhythm, energetic joyful expression, full body visible",
            "dropping into a smooth club dance bounce groove, shoulders tilted, hands throwing a clean dance gesture, full body visible",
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
