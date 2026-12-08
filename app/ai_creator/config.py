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
        "name": "🛍️ Mẫu #1 Em Xinh Shop: Nữ Việt Trẻ Hành Lang Căn Hộ Đèn Ấm — Áo Hai Dây Vàng Kem & Short Trắng (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3sArp/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "filming a TikTok outfit check at home, 3/4 thigh-up framing, natural pale fair East Asian skin with real skin "
            "micro-texture and collarbone, zero airbrushing, relaxed soft closed-lip sweet smile and gentle natural gaze, "
            "natural long dark brown slightly wavy hair with wispy stray flyaway baby hairs"
        ),
        "default_outfit_prompt": "wearing a pale butter-yellow bubble-hem camisole top and crisp white high-waist shorts",
        "room_prompt": (
            "standing in an ordinary lived-in warm beige Vietnamese apartment hallway with recessed ceiling downlights, "
            "dark baseboard, wooden door and tiled floor, sharp deep depth of field with unblurred room background (no DSLR bokeh), "
            "natural ambient indoor lighting, subtle smartphone CMOS sensor grain, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "filming a TikTok outfit check at home, 3/4 thigh-up framing, natural pale fair East Asian skin with real skin "
            "micro-texture and collarbone, zero airbrushing, relaxed soft closed-lip sweet smile and gentle natural gaze, "
            "natural long dark brown slightly wavy hair with wispy stray flyaway baby hairs, "
            "wearing a pale butter-yellow bubble-hem camisole top and crisp white high-waist shorts, "
            "standing in an ordinary lived-in warm beige Vietnamese apartment hallway with recessed ceiling downlights, "
            "dark baseboard, wooden door and tiled floor, sharp deep depth of field with unblurred room background (no DSLR bokeh), "
            "natural ambient indoor lighting, subtle smartphone CMOS sensor grain, completely real human"
        ),
    },
    {
        "id": "tt_cardigan_bedroom",
        "name": "🎀 Mẫu #2 Thuỳ 60K Tim: Nữ Việt Áo Trễ Vai Cardigan Kem & Chân Váy Ngắn — Phòng Căn Hộ Tủ Gỗ Ấm (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3quc8/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 22-year-old Vietnamese young woman "
            "filming a TikTok outfit video at home, 3/4 thigh-up framing, natural fair East Asian skin with real pores "
            "and zero airbrushing, long dark natural hair resting over shoulders with wispy stray baby hairs, "
            "soft relaxed closed-lip gentle expression looking into the phone camera"
        ),
        "default_outfit_prompt": (
            "wearing a white spaghetti-strap crop top, matching white mini skirt, and a soft cream knit cardigan worn draped off-shoulder"
        ),
        "room_prompt": (
            "inside an ordinary lived-in Vietnamese apartment room with warm laminate wood cabinets and natural soft indoor ceiling lighting, "
            "sharp deep depth of field with unblurred background (no bokeh), subtle smartphone sensor grain, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 22-year-old Vietnamese young woman "
            "filming a TikTok outfit video at home, 3/4 thigh-up framing, natural fair East Asian skin with real pores "
            "and zero airbrushing, long dark natural hair resting over shoulders with wispy stray baby hairs, "
            "soft relaxed closed-lip gentle expression looking into the phone camera, "
            "wearing a white spaghetti-strap crop top, matching white mini skirt, and a soft cream knit cardigan worn draped off-shoulder, "
            "inside an ordinary lived-in Vietnamese apartment room with warm laminate wood cabinets and natural soft indoor ceiling lighting, "
            "sharp deep depth of field with unblurred background (no bokeh), subtle smartphone sensor grain, completely real human"
        ),
    },
    {
        "id": "tt_boutique_mirror_set",
        "name": "🪞 Mẫu #3 Thu Hoài Shop: Nữ Chủ Shop Phòng Thử Đồ & Kệ Treo Quần Áo — Set Bộ Tiểu Thư (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3Vg3y/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 22-year-old Vietnamese female clothing shop owner "
            "filming a TikTok Shop outfit showcase, 3/4 thigh-up framing, natural fair skin with real micro-texture and zero plastic sheen, "
            "natural straight dark hair with wispy bangs, soft friendly closed-lip smile"
        ),
        "default_outfit_prompt": "wearing a pastel pink tweed cropped vest top and matching high-waist pleated mini skort set",
        "room_prompt": (
            "standing in an ordinary home clothing shop room with a metal garment rack of pastel dresses and everyday indoor ceiling light, "
            "sharp unblurred background (no DSLR bokeh), authentic iPhone video look, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 22-year-old Vietnamese female clothing shop owner "
            "filming a TikTok Shop outfit showcase, 3/4 thigh-up framing, natural fair skin with real micro-texture and zero plastic sheen, "
            "natural straight dark hair with wispy bangs, soft friendly closed-lip smile, "
            "wearing a pastel pink tweed cropped vest top and matching high-waist pleated mini skort set, "
            "standing in an ordinary home clothing shop room with a metal garment rack of pastel dresses and everyday indoor ceiling light, "
            "sharp unblurred background (no DSLR bokeh), authentic iPhone video look, completely real human"
        ),
    },
    {
        "id": "tt_glasses_polkadot",
        "name": "👓 Mẫu #4 Linh Phối Đồ: Nữ Đeo Kính Tròn Tóc Buộc Nơ — Áo Cúp Ngực Nơ Trắng & Váy Chấm Bi (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3ufM2/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "wearing thin metal round eyeglasses and a casual side scrunchie ponytail with wispy stray baby hairs, 3/4 thigh-up framing, "
            "natural pale East Asian skin with real skin texture and zero airbrushing, gentle cute closed-lip smile"
        ),
        "default_outfit_prompt": "wearing a crisp white strapless bow-front top paired with a black white-polka-dot flared mini skirt",
        "room_prompt": (
            "standing in an ordinary clean bedroom with a white laminate wardrobe closet and natural indoor daylight, "
            "sharp deep depth of field with unblurred room background (no bokeh), authentic smartphone camera grain, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "wearing thin metal round eyeglasses and a casual side scrunchie ponytail with wispy stray baby hairs, 3/4 thigh-up framing, "
            "natural pale East Asian skin with real skin texture and zero airbrushing, gentle cute closed-lip smile, "
            "wearing a crisp white strapless bow-front top paired with a black white-polka-dot flared mini skirt, "
            "standing in an ordinary clean bedroom with a white laminate wardrobe closet and natural indoor daylight, "
            "sharp deep depth of field with unblurred room background (no bokeh), authentic smartphone camera grain, completely real human"
        ),
    },
    {
        "id": "tt_studio_slit_gown",
        "name": "✨ Mẫu #5 Lala Lan 164K Tim: Toàn Thân Đầm Dạ Hội Xẻ Tà & Giày Cao Gót — Studio Tối Đèn Neon (Người Thật 100%)",
        "framing": "full_body_shoes",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3GxrK/",
        "base_person_prompt": (
            "Unedited candid full-body head-to-toe vertical 9:16 iPhone 15 Pro video still of a real 23-year-old Vietnamese female fashion model, "
            "natural long dark wavy hair with stray flyaway strands, natural fair skin with real collarbone and skin micro-texture, "
            "poised soft relaxed expression, entire body from head to high heels visible"
        ),
        "default_outfit_prompt": (
            "wearing an ivory cream form-fitting spaghetti-strap maxi evening dress with a front-thigh slit and beige pointed-toe heels"
        ),
        "room_prompt": (
            "standing on a dark studio floor in front of a dark grey-brown matte backdrop wall with a warm cursive LED neon sign on the upper-left wall, "
            "natural soft studio lighting without CGI glow, sharp focus across body and room, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid full-body head-to-toe vertical 9:16 iPhone 15 Pro video still of a real 23-year-old Vietnamese female fashion model, "
            "natural long dark wavy hair with stray flyaway strands, natural fair skin with real collarbone and skin micro-texture, "
            "poised soft relaxed expression, entire body from head to high heels visible, "
            "wearing an ivory cream form-fitting spaghetti-strap maxi evening dress with a front-thigh slit and beige pointed-toe heels, "
            "standing on a dark studio floor in front of a dark grey-brown matte backdrop wall with a warm cursive LED neon sign on the upper-left wall, "
            "natural soft studio lighting without CGI glow, sharp focus across body and room, completely real human"
        ),
    },
    {
        "id": "tt_peplum_set_corridor",
        "name": "🌸 Mẫu #6 Mẫn Nhi Shop: Nữ Tóc Búi Tự Nhiên Dây Chuyền Cỏ 4 Lá — Set Tay Bồng Chấm Bi Vàng Kem (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3U3TY/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "with a casual messy updo hairstyle and wispy face-framing strands, thin clover pendant necklace, 3/4 thigh-up framing, "
            "natural pale East Asian skin with subtle blush and real skin pores, zero airbrushing, soft gentle smile"
        ),
        "default_outfit_prompt": (
            "wearing a cream butter-yellow mini-polka-dot two-piece set with a puff-sleeve lace-trimmed peplum blouse and matching mini skirt"
        ),
        "room_prompt": (
            "standing in an ordinary lived-in warm beige apartment hallway with recessed ceiling downlights, dark baseboard, tiled floor and wooden door, "
            "sharp unblurred background (no DSLR bokeh), natural indoor smartphone lighting, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 21-year-old Vietnamese young woman "
            "with a casual messy updo hairstyle and wispy face-framing strands, thin clover pendant necklace, 3/4 thigh-up framing, "
            "natural pale East Asian skin with subtle blush and real skin pores, zero airbrushing, soft gentle smile, "
            "wearing a cream butter-yellow mini-polka-dot two-piece set with a puff-sleeve lace-trimmed peplum blouse and matching mini skirt, "
            "standing in an ordinary lived-in warm beige apartment hallway with recessed ceiling downlights, dark baseboard, tiled floor and wooden door, "
            "sharp unblurred background (no DSLR bokeh), natural indoor smartphone lighting, completely real human"
        ),
    },
    {
        "id": "tt_dorm_black_bodycon",
        "name": "🖤 Mẫu #7 Hanaa 142K Tim: Nữ Da Trắng Đầm Đen Hai Dây — Phòng Ngủ Tủ Gỗ & Kệ Quần Áo Đời Thường (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://vt.tiktok.com/ZSsK3bjxq/",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 front-camera video still of a real 21-year-old Vietnamese young woman "
            "filming a TikTok outfit check at home, 3/4 upper-thigh-up framing, natural pale fair East Asian skin with real skin "
            "micro-texture and subtle collarbone, relaxed soft closed-lip expression with gentle gaze, natural dark hair tied in a "
            "casual low bun/ponytail with soft parted front bangs and wispy stray baby hairs"
        ),
        "default_outfit_prompt": "wearing a fitted black double-spaghetti-strap bodycon mini dress",
        "room_prompt": (
            "standing inside an ordinary lived-in Vietnamese bedroom with a beige laminate wardrobe closet on the left "
            "and a black metal garment rack with hanging clothes on the right, off-white painted wall, sharp deep depth of field "
            "(unblurred background, no bokeh), soft natural indoor room lighting, subtle smartphone CMOS sensor grain, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 front-camera video still of a real 21-year-old Vietnamese young woman "
            "filming a TikTok outfit check at home, 3/4 upper-thigh-up framing, natural pale fair East Asian skin with real skin "
            "micro-texture and subtle collarbone, relaxed soft closed-lip expression with gentle gaze, natural dark hair tied in a "
            "casual low bun/ponytail with soft parted front bangs and wispy stray baby hairs, "
            "wearing a fitted black double-spaghetti-strap bodycon mini dress, "
            "standing inside an ordinary lived-in Vietnamese bedroom with a beige laminate wardrobe closet on the left "
            "and a black metal garment rack with hanging clothes on the right, off-white painted wall, sharp deep depth of field "
            "(unblurred background, no bokeh), soft natural indoor room lighting, subtle smartphone CMOS sensor grain, completely real human"
        ),
    },
    {
        "id": "tt_male_streetwear_shop",
        "name": "👕 Mẫu Nam Trẻ Việt Nam Bán Đồ Nam (Áo Polo / Sơ Mi / Streetwear) — Phòng Căn Hộ Đời Thường (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 23-year-old Vietnamese young man "
            "filming a TikTok outfit check at home, 3/4 thigh-up framing, natural neat dark hair, natural Asian skin texture with real pores "
            "and zero airbrushing, relaxed friendly closed-lip expression"
        ),
        "default_outfit_prompt": "wearing a crisp cream oversized knit polo shirt and tailored black casual trousers",
        "room_prompt": (
            "standing in an ordinary lived-in modern Vietnamese apartment bedroom with a wood wardrobe closet and natural window daylight, "
            "sharp deep depth of field with unblurred room background (no bokeh), subtle smartphone sensor grain, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 camera video still of a real 23-year-old Vietnamese young man "
            "filming a TikTok outfit check at home, 3/4 thigh-up framing, natural neat dark hair, natural Asian skin texture with real pores "
            "and zero airbrushing, relaxed friendly closed-lip expression, "
            "wearing a crisp cream oversized knit polo shirt and tailored black casual trousers, "
            "standing in an ordinary lived-in modern Vietnamese apartment bedroom with a wood wardrobe closet and natural window daylight, "
            "sharp deep depth of field with unblurred room background (no bokeh), subtle smartphone sensor grain, completely real human"
        ),
    },
    {
        "id": "kpop_street",
        "name": "💃 Nữ Dancer Trẻ Streetwear — Phòng Tập Nhảy Gương Đời Thực (Người Thật 100%)",
        "framing": "full_body_shoes",
        "ref_tiktok_url": "",
        "base_person_prompt": (
            "Unedited candid full-body vertical 9:16 iPhone 15 video still of a real 21-year-old Vietnamese female dancer, "
            "natural fair East Asian skin with real skin texture and zero plastic sheen, natural long dark hair with stray wisps, "
            "relaxed confident natural expression"
        ),
        "default_outfit_prompt": "wearing a white fitted baby-tee crop top, loose black street dance cargo pants and white sneakers",
        "room_prompt": (
            "inside a real everyday wooden-floor dance practice studio with wall mirrors and natural ceiling fluorescent lights, "
            "sharp deep depth of field with unblurred background, authentic smartphone video frame, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid full-body vertical 9:16 iPhone 15 video still of a real 21-year-old Vietnamese female dancer, "
            "natural fair East Asian skin with real skin texture and zero plastic sheen, natural long dark hair with stray wisps, "
            "relaxed confident natural expression, wearing a white fitted baby-tee crop top, loose black street dance cargo pants and white sneakers, "
            "inside a real everyday wooden-floor dance practice studio with wall mirrors and natural ceiling fluorescent lights, "
            "sharp deep depth of field with unblurred background, authentic smartphone video frame, completely real human"
        ),
    },
    {
        "id": "viet_aodai_modern",
        "name": "🌸 Nữ Việt Mặc Áo Dài Cách Tân — Hiên Nhà / Phố Việt Tự Nhiên (Người Thật 100%)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video still of a real 22-year-old Vietnamese young woman, 3/4 thigh-up framing, "
            "natural fair skin with real pores and zero airbrushing, natural straight black hair with wispy strands, gentle soft closed-lip smile"
        ),
        "default_outfit_prompt": "wearing a pastel lotus-pink silk modern Ao Dai cach tan with ivory silk trousers",
        "room_prompt": (
            "standing in a sunlit Vietnamese courtyard corridor with wooden doors and potted green plants, "
            "sharp natural smartphone depth of field without fake CGI bokeh, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video still of a real 22-year-old Vietnamese young woman, 3/4 thigh-up framing, "
            "natural fair skin with real pores and zero airbrushing, natural straight black hair with wispy strands, gentle soft closed-lip smile, "
            "wearing a pastel lotus-pink silk modern Ao Dai cach tan with ivory silk trousers, "
            "standing in a sunlit Vietnamese courtyard corridor with wooden doors and potted green plants, "
            "sharp natural smartphone depth of field without fake CGI bokeh, completely real human"
        ),
    },
]

MC_AVATAR_PRESETS = [
    {
        "id": "mc_news_studio",
        "name": "🎙️ Nữ MC Truyền Hình / Tin Tức Thanh Lịch (Người Thật 100%)",
        "prompt": (
            "Unedited candid waist-up vertical 9:16 camera frame of a real 24-year-old Vietnamese female TV news presenter, "
            "looking directly into lens with a calm natural expression, shoulder-length natural dark hair with wispy strands, "
            "real skin pores and zero airbrushing, wearing a tailored pearl-white blazer over a silk blouse in a clean modern newsroom, completely real human"
        ),
    },
    {
        "id": "mc_beauty_creator",
        "name": "💄 Nữ KOL Review & Bán Hàng Đời Thường Trên Điện Thoại (Người Thật 100%)",
        "prompt": (
            "Unedited candid waist-up vertical 9:16 iPhone 15 video frame of a real 22-year-old Vietnamese female creator at home, "
            "looking at camera with natural friendly eyes and soft smile, natural dark brown hair with stray baby hairs, real skin texture, "
            "wearing a beige off-shoulder knit top in an ordinary cozy apartment room with sharp unblurred background, completely real human"
        ),
    },
    {
        "id": "mc_teacher",
        "name": "📚 Cô Giáo Ngoại Ngữ / Diễn Giả Thân Thiện (Người Thật 100%)",
        "prompt": (
            "Unedited candid waist-up vertical 9:16 camera frame of a real 25-year-old Vietnamese female language teacher, "
            "gentle natural smile looking at camera, thin eyeglasses, long straight dark hair, real skin pores and zero plastic sheen, "
            "wearing a smart-casual cream blouse in a bright study room with bookshelf behind her, completely real human"
        ),
    },
    {
        "id": "mc_tech_streamer",
        "name": "🎧 Nữ Reviewer Công Nghệ Trẻ Trung (Người Thật 100%)",
        "prompt": (
            "Unedited candid waist-up vertical 9:16 iPhone 15 video frame of a real 21-year-old Vietnamese female tech reviewer "
            "with wireless headphones around her neck, relaxed friendly smile looking at camera, real skin pores and natural hair wisps, "
            "sitting in a real home desk setup room, completely real human"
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
