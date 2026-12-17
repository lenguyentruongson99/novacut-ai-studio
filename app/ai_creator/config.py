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
    {"id": "vi-VN-CapCutReview1", "lang": "vi", "gender": "male", "name": "🎬 Giọng CapCut Review Phim 1 (Nam cuốn hút)"},
    {"id": "vi-VN-CapCutSweetGirl", "lang": "vi", "gender": "female", "name": "🌸 Cô Gái Ngọt Ngào CapCut (Nữ ngôn tình)"},
    {"id": "vi-VN-CapCutLivelyGirl", "lang": "vi", "gender": "female", "name": "⚡ Cô Gái Hoạt Ngôn CapCut (Nữ lanh lợi)"},
    {"id": "vi-VN-BinhBossMale", "lang": "vi", "gender": "male", "name": "🎩 Tổng Tài Trầm Uy Quyền (Nam chính hào môn)"},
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
    {
        "id": "tt_beatdrop_glam_red",
        "name": "✨ Biến Hình Lên Đồ Đập Nhịp Beat-Drop (Đồ Ngủ Ở Nhà → Đầm Đỏ Đô Trễ Vai Sang Chảnh • Chuẩn Trend TikTok 220K Tim)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://www.tiktok.com/@linh_linh2208/video/7698358861639585045",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video frame of a real 22-year-old Vietnamese young woman in a sunlit bedroom, "
            "3/4 full-thigh framing, natural fair skin with visible pores, glossy shoulder-length dark layered hair in soft waves with wispy bangs, "
            "radiant charismatic smile walking confidently toward camera"
        ),
        "default_outfit_prompt": "wearing a chic fitted burgundy-red off-shoulder ruched mini dress",
        "room_prompt": (
            "inside a sunlit Vietnamese bedroom with light oak wooden wardrobe on left, white sheer window curtains on right and wooden floor, "
            "sharp unblurred smartphone depth of field, zero CGI, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video frame of a real 22-year-old Vietnamese young woman in a sunlit bedroom, "
            "3/4 full-thigh framing, natural fair skin with visible pores, glossy shoulder-length dark layered hair in soft waves with wispy bangs, "
            "wearing a chic fitted burgundy-red off-shoulder ruched mini dress, "
            "inside a sunlit Vietnamese bedroom with light oak wooden wardrobe on left, white sheer window curtains on right and wooden floor, "
            "sharp unblurred smartphone depth of field, zero CGI, completely real human"
        ),
    },
    {
        "id": "tt_vanity_fitcheck_crop",
        "name": "🪞 Gương Bàn Trang Điểm Khoe Eo & Độ Co Giãn Cạp Quần (Croptop Đen + Quần Suông Cạp Cao Kem • Chuẩn Shop 76K Tim)",
        "framing": "three_quarter_thigh",
        "ref_tiktok_url": "https://www.tiktok.com/@nguyennhatha0710",
        "base_person_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video frame of a real 22-year-old Vietnamese fashion shop girl, 3/4 knee-up framing, "
            "natural fair skin with real pores, dark layered hair with stray baby hairs, bright friendly smile while demonstrating outfit waist fit"
        ),
        "default_outfit_prompt": "wearing a fitted black ribbed short-sleeve crop top and high-waisted cream wide-leg trousers",
        "room_prompt": (
            "inside a warm-lit Vietnamese vanity bedroom with wooden dresser, warm mirror glow and cream wall, "
            "sharp unblurred smartphone depth of field, zero DSLR bokeh, completely real human"
        ),
        "identity_prompt": (
            "Unedited candid vertical 9:16 iPhone 15 video frame of a real 22-year-old Vietnamese fashion shop girl, 3/4 knee-up framing, "
            "natural fair skin with real pores, dark layered hair with stray baby hairs, bright friendly smile, "
            "wearing a fitted black ribbed short-sleeve crop top and high-waisted cream wide-leg trousers, "
            "inside a warm-lit Vietnamese vanity bedroom with wooden dresser, warm mirror glow and cream wall, "
            "sharp unblurred smartphone depth of field, zero DSLR bokeh, completely real human"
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
        "id": "tiktok_uon_eo_mua_tay",
        "name": "💃 Múa Tay & Uốn Eo Lắc Hông Mềm Mại (Chuyển Động Rõ Rệt Toàn Thân • Hông S-Curve • Quạt Tay Mượt)",
        "wan_prompt_1": (
            "The real young woman performs a highly expressive, fluid full-body TikTok dance in place facing the camera: "
            "pronounced rhythmic figure-eight waist wave and sensual S-curve hip sway left and right, raising both arms gracefully "
            "above shoulder height with flowing wrist circles and expressive hand flourishes near her face and waist, playful confident smile, "
            "long hair and clothing fabric swinging naturally with every hip roll, 100% static locked-off tripod smartphone camera, steady room background."
        ),
        "wan_prompt_2": (
            "Seamless energetic continuation of the waist-wave and hand dance in place: undulating torso and waist roll to the beat, "
            "alternating arms sweeping smoothly from chest to hip and framing her cheeks, shoulders popping and rolling naturally, "
            "clothing folds rippling dynamically with full body motion, static locked-off vertical camera."
        ),
        "poses": [
            "standing center facing camera in an expressive S-curve waist tilt, arms raised gracefully in a flowing hand dance flourish",
            "swaying hips strongly to the left in a fluid waist-wave dance move, one hand gliding on waist and the other sweeping near face",
            "swaying hips strongly to the right with a confident playful gaze, both wrists circling gracefully at shoulder height",
            "rolling shoulders and torso forward-back in rhythm with hair swinging naturally",
        ],
    },
    {
        "id": "tiktok_mua_may_soi_dong",
        "name": "🔥 Múa Máy Tay Chân Sôi Động Cực Sung (Vung Tay • Nhún Vai • Xoay Hông • Lắc Đầu Tóc Bay)",
        "wan_prompt_1": (
            "The real young woman dances energetically and dynamically to an upbeat remix song in place facing the camera: "
            "lively big arm swings, crisp rhythmic hand-waving and pointing choreography across chest and overhead, bouncy shoulder pops, "
            "fast rhythmic hip twists and waist grooves left and right, hair tossing and bouncing with every beat, bright joyful expression, "
            "clothing moving realistically with vigorous dancing, 100% static locked-off vertical smartphone camera."
        ),
        "wan_prompt_2": (
            "Continuing the high-energy lively TikTok choreography in place: alternating arm waves, playful double-hand cheek tap then sweeping arms out wide, "
            "energetic hip sway and rhythmic torso bounce synced to the beat, natural breathing and flowing hair motion, static locked-off camera."
        ),
        "poses": [
            "mid-dance lively arm wave with elbows lifted and hips twisted dynamically to the beat",
            "energetic double-arm choreography raised high near shoulders with playful smile and hair in motion",
            "dynamic hip pop to the side with crisp pointing hand move toward camera",
            "bouncy shoulder groove with hands sweeping past waist and skirt swaying naturally",
        ],
    },
    {
        "id": "tiktok_shop_cute_sway",
        "name": "🛍️ Nhảy Bán Quần Áo TikTok Cute — Lắc Hông + Tay Chạm Má & Eo (Giữ Rõ Form Đồ — Chuẩn Link #1, #3, #4, #6)",
        "wan_prompt_1": (
            "The real young woman performs a lively upbeat TikTok fashion dance in place facing the camera: "
            "clear rhythmic hip sway left and right with playful waist bounce, raising both hands to touch her cheeks then gliding smoothly down to her waist, "
            "sweet natural smile and subtle playful lip-sync, hair and clothing fabric bouncing realistically with clear body movement, "
            "100% static locked-off tripod camera, steady room background."
        ),
        "wan_prompt_2": (
            "Continuing the cute TikTok dance smoothly in place: shoulders bouncing briskly to the beat, waving one hand gracefully overhead while the other rests on her swaying hip, "
            "sweet eye contact and natural smile at camera, clothing silhouette front-facing and clearly visible, static locked-off camera."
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

COOKING_VLOG_PRESETS = [
    {
        "id": "kim_anh_lunchbox",
        "name": "🍱 Mẫu #1 Chuẩn Link FB Kim Anh: Dậy Sớm Nấu & Đóng Cơm Hộp 4 Ngăn Cho Chồng (Bếp Trắng Căn Hộ • 39s • Khung ● REC)",
        "default_title": "Chuyên Mục Dậy Sớm Nấu Cơm Hộp Cho Chồng Mỗi Ngày",
        "default_dish": "Cơm trắng dẻo, canh bí đỏ cà rốt, gà áp chảo rắc tiêu đen, bắp cải luộc dưa leo cà chua bi",
        "cook_dna": (
            "real 26-year-old Vietnamese young woman, natural fair skin with real pores, dark hair tied in a high messy bun "
            "secured with a cream square claw clip and natural stray wisps, wearing a black short-sleeve top and a burgundy pleated tennis mini skirt"
        ),
        "kitchen_dna": (
            "modern minimalist apartment kitchen in early morning, matte white upper and lower cabinets, recessed cool-neutral under-cabinet LED lights, "
            "white backsplash with wall socket, speckled black granite countertop, stainless-steel sink on the right, glass induction stove with range hood on the left, "
            "closed dark roller-shutter window on the left, stainless electric rice cooker, soup pot with ladle, black frying pan, wooden cutting board, "
            "4 round white stainless insulated lunch containers with grey lids, sharp unblurred smartphone depth of field, zero CGI, unedited iPhone 15 video frame"
        ),
        "steps": [
            {
                "key": "cook_01_rice",
                "title_vi": "Mở nồi xới cơm trắng vào hộp giữ nhiệt",
                "narration_vi": "Năm rưỡi sáng lại lục đục dậy sớm mở nồi xới hộp cơm trắng nóng hổi cho ông xã mang đi làm nè mọi người.",
                "image_action": "standing at the black granite counter in a 3/4 side-back tripod view (thighs up, not posing at camera), opening the stainless electric rice cooker and scooping steaming white rice with a rice paddle into the 1st round insulated container",
                "motion_prompt": "The real Vietnamese woman naturally opens the rice cooker lid with one hand and scoops steaming fluffy white rice using a paddle into a round stainless lunchbox on the black granite counter, gentle steam rising, brisk realistic everyday morning kitchen movements, 100% static tripod smartphone camera.",
                "dur": 4.5,
            },
            {
                "key": "cook_02_soup",
                "title_vi": "Múc canh bí đỏ cà rốt nóng hổi",
                "narration_vi": "Tới hộp thứ hai là canh bí đỏ cà rốt hầm ngọt nước, múc đầy ắp cho trưa ăn đỡ ngán.",
                "image_action": "standing in the same 3/4 side-back tripod view at the counter, ladling clear golden soup with orange pumpkin and carrot chunks from a stainless soup pot into the 2nd round insulated lunch container",
                "motion_prompt": "The woman smoothly dips a stainless ladle into the soup pot and carefully pours clear broth with orange pumpkin chunks into the second round lunch container on the counter, realistic liquid pouring and light steam rising, completely static tripod camera.",
                "dur": 4.2,
            },
            {
                "key": "cook_03_meat",
                "title_vi": "Gắp thịt gà áp chảo & rắc tiêu đen thơm lừng",
                "narration_vi": "Món mặn hôm nay có gà áp chảo vàng ươm, gắp gọn gàng vào hộp rồi rắc thêm thật nhiều tiêu đen cho thơm nức mũi.",
                "image_action": "in the same 3/4 side-back tripod view, transferring golden pan-seared chicken pieces from the black frying pan into the 3rd round container and shaking a black pepper grinder over the chicken",
                "motion_prompt": "The woman transfers seared golden chicken pieces from the frying pan into the third round container with tongs, then shakes ground black pepper over the meat with brisk natural wrist movements, static tripod smartphone camera.",
                "dur": 4.5,
            },
            {
                "key": "cook_04_veg",
                "title_vi": "Xếp rau bắp cải luộc, dưa leo & cà chua bi",
                "narration_vi": "Không thể thiếu hộp rau xanh cân bằng dinh dưỡng: bắp cải luộc, mấy khoanh dưa leo giòn rụm kèm hai trái cà chua bi đỏ mọng.",
                "image_action": "in the same 3/4 side-back tripod view, adding boiled cabbage from a white bowl plus thick green cucumber slices and two red cherry tomatoes from a wooden cutting board into the 4th round container",
                "motion_prompt": "The woman briskly arranges boiled cabbage, thick fresh cucumber slices, and two cherry tomatoes from the wooden board into the fourth round container with natural hand movements, completely static tripod camera.",
                "dur": 4.8,
            },
            {
                "key": "cook_05_overhead",
                "title_vi": "Cận cảnh 4 hộp cơm đầy đủ sắc màu",
                "narration_vi": "Ta-da! Nhìn cận cảnh bốn hộp cơm nóng hổi đủ cơm, canh, thịt, rau thế này đã đủ uy tín chưa cả nhà ơi!",
                "image_action": "OVERHEAD_ONLY: Unedited handheld 45-degree top-down iPhone 15 close-up (NO person visible) of all 4 open filled round insulated lunch containers arranged in a neat 2x2 grid on the speckled black granite countertop: white steamed rice top-left, golden pumpkin soup top-right, pepper-seasoned seared chicken bottom-right, and boiled cabbage with cucumber slices and 2 red cherry tomatoes bottom-left, natural kitchen LED light, subtle steam",
                "motion_prompt": "Slight natural handheld smartphone inspection close-up hovering gently over four open round stainless lunch containers arranged 2x2 on a black granite countertop filled with white rice, pumpkin soup, black-pepper chicken, and fresh cucumber with cherry tomatoes, delicate warm steam drifting upward.",
                "dur": 3.5,
            },
            {
                "key": "cook_06_lids",
                "title_vi": "Đậy chặt nắp giữ nhiệt từng hộp",
                "narration_vi": "Đậy kín từng nắp giữ nhiệt cẩn thận để tới trưa mở ra vẫn còn nóng hổi y như mới nấu.",
                "image_action": "HANDS_CLOSEUP: Closer counter-level candid iPhone shot focused on the woman's hands firmly snapping and twisting grey insulated lids onto each of the 4 round stainless food containers on the speckled black granite countertop, rice cooker and wooden cutting board behind",
                "motion_prompt": "Close-up of the woman's real hands deftly placing and twisting grey lids shut onto each of the four round stainless lunchbox containers on the black granite countertop, natural crisp everyday hand motion, static smartphone camera.",
                "dur": 3.5,
            },
            {
                "key": "cook_07_thermos",
                "title_vi": "Xếp chồng vào bình cặp lồng giữ nhiệt",
                "narration_vi": "Xếp lần lượt cả bốn hộp vào bình cặp lồng giữ nhiệt gọn gàng rồi vặn chặt nắp bình.",
                "image_action": "back to the 3/4 side-back tripod view at the counter, stacking the 4 lidded round food containers one by one down inside a tall grey cylindrical insulated thermos lunch carrier on the granite counter",
                "motion_prompt": "The woman efficiently lowers the lidded round lunch containers one after another into the tall grey cylindrical thermos carrier on the counter and screws the top cap closed, brisk natural morning routine, static tripod camera.",
                "dur": 4.5,
            },
            {
                "key": "cook_08_bag",
                "title_vi": "Cho vào túi giữ nhiệt & kéo khoá hoàn thiện",
                "narration_vi": "Cuối cùng cho bình vào túi giữ nhiệt kéo khoá gọn gàng là xong nhiệm vụ buổi sáng rồi. Tui không siêng đâu mà thời thế bắt tui siêng đó!",
                "image_action": "same 3/4 side-back tripod view at the counter, placing the tall grey thermos carrier into a navy-blue and cream insulated lunch tote bag with brown straps and zipping the top flap shut",
                "motion_prompt": "The woman slides the grey thermos carrier into a navy-blue and cream insulated lunch tote bag on the counter, folds the top flap over, and zips it closed smoothly with both hands, static tripod smartphone camera.",
                "dur": 5.0,
            },
            {
                "key": "cook_09_wave",
                "title_vi": "Xoay người vẫy tay kết thúc vui vẻ (Khung ● REC)",
                "narration_vi": "Xong xuôi! Chúc mọi người ngày mới thật nhiều năng lượng nha, bye bye!",
                "image_action": "same kitchen tripod angle, the woman turns halfway toward the camera with a cheerful relaxed real smile and gives a quick playful wave with one hand while the zipped navy lunch tote bag sits ready on the black granite counter",
                "motion_prompt": "Finishing packing the lunch bag on the counter, the woman cheerfully turns halfway toward the camera with a bright natural smile and gives a quick lively playful wave of her hand before stepping aside, authentic candid smartphone vlog ending, static tripod camera.",
                "dur": 4.5,
            },
        ],
    },
    {
        "id": "cozy_viet_dinner",
        "name": "🍲 Mẫu #2 Bếp Nhà Ấm Cúng: Nấu Mâm Cơm Gia Đình Việt (Thịt Kho Trứng • Canh Chua • Rau Xào • 42s)",
        "default_title": "Bữa Cơm Nhà Việt Nam Ấm Cúng 3 Món Ngon Hết Nồi",
        "default_dish": "Thịt kho tàu trứng cút, canh chua cá lóc, rau muống xào tỏi, cơm trắng nóng",
        "cook_dna": (
            "real 25-year-old Vietnamese young woman, natural fair skin with real pores, dark hair in a loose low ponytail with wispy bangs, "
            "wearing a comfortable beige cotton home t-shirt and linen apron"
        ),
        "kitchen_dna": (
            "cozy everyday Vietnamese apartment kitchen with warm tungsten ceiling lights, wooden upper cabinets, cream ceramic tile backsplash, "
            "gas stove with stainless wok and clay pot, wooden chopping board, ceramic bowls, fresh herbs and garlic on the counter, "
            "unedited candid vertical 9:16 iPhone 15 video frame, sharp unblurred room background, zero CGI"
        ),
        "steps": [
            {
                "key": "din_01_prep",
                "title_vi": "Sơ chế rau & đập tỏi trên thớt gỗ",
                "narration_vi": "Chiều đi làm về là lao ngay vào bếp chuẩn bị mâm cơm nhà ba món nóng hổi thơm lừng nè.",
                "image_action": "standing at the warm kitchen counter in 3/4 side view chopping fresh green morning glory and garlic on a wooden cutting board with a kitchen knife",
                "motion_prompt": "The Vietnamese woman briskly chops fresh garlic and green vegetables on a wooden cutting board with natural rhythmic knife strokes, real kitchen lighting, static tripod smartphone camera.",
                "dur": 5.0,
            },
            {
                "key": "din_02_braise",
                "title_vi": "Đảo nồi thịt kho tàu lên màu cánh gián",
                "narration_vi": "Nồi thịt ba chỉ kho trứng cút rim lửa nhỏ đang sôi liu riu, màu cánh gián bóng đẹp thơm phức cả gian bếp.",
                "image_action": "standing by the stove gently stirring bubbling caramelized pork belly and quail eggs inside a dark clay pot with wooden chopsticks, light steam rising",
                "motion_prompt": "The woman lifts the clay pot lid and gently stirs simmering golden-brown braised pork belly and quail eggs with chopsticks, fragrant steam curling upward, static tripod camera.",
                "dur": 5.5,
            },
            {
                "key": "din_03_stirfry",
                "title_vi": "Xào rau muống tỏi lửa lớn giòn xanh",
                "narration_vi": "Phi thơm tỏi rồi đổ rau muống vào đảo nhanh tay lửa lớn để rau xanh mướt và giòn sần sật.",
                "image_action": "stir-frying bright green morning glory with golden garlic in a black wok over gas flame using a spatula, steam rising",
                "motion_prompt": "The woman tosses and stir-fries vibrant green morning glory with garlic in a hot wok over the flame, dynamic realistic hand and spatula movement with rising wok steam, static tripod camera.",
                "dur": 5.5,
            },
            {
                "key": "din_04_soup",
                "title_vi": "Nêm canh chua cá thơm mùi ngò om",
                "narration_vi": "Nồi canh chua cá lóc thêm chút rau thơm ngò om, nêm nếm chua ngọt vừa miệng là chuẩn cơm mẹ nấu.",
                "image_action": "sprinkling chopped green herbs and ladling steaming Vietnamese sour fish soup with tomatoes and pineapple into a ceramic bowl",
                "motion_prompt": "The woman drops fresh chopped herbs into simmering sour soup and ladles steaming broth with tomato slices into a ceramic bowl, realistic pouring motion and steam, static tripod camera.",
                "dur": 5.5,
            },
            {
                "key": "din_05_overhead",
                "title_vi": "Cận cảnh mâm cơm Việt 3 món hấp dẫn",
                "narration_vi": "Nhìn mâm cơm nhà nóng hổi đầy đủ thịt kho, canh chua, rau xào thế này ai mà chịu nổi cơ chứ!",
                "image_action": "OVERHEAD_ONLY: Unedited top-down 45-degree iPhone 15 close-up (NO person) of a cozy Vietnamese home dinner tray on a wooden dining table: clay pot of glossy braised pork belly with quail eggs, bowl of steaming sour soup with herbs and tomatoes, plate of garlic stir-fried morning glory, and bowls of steamed white rice with chopsticks",
                "motion_prompt": "Gentle handheld smartphone close-up gliding subtly over a freshly cooked Vietnamese home dinner spread with braised pork belly, steaming sour fish soup, stir-fried greens and white rice, warm steam drifting up.",
                "dur": 5.0,
            },
            {
                "key": "din_06_serve",
                "title_vi": "Bày mâm & mời cả nhà ăn cơm",
                "narration_vi": "Xong xuôi hết rồi, dọn lên bàn mời cả nhà cùng ăn cơm tối thôi nào!",
                "image_action": "placing the last steaming plate onto the wooden dining table and smiling warmly toward the camera with a cheerful gesture",
                "motion_prompt": "The woman places the warm dish onto the dining table, wipes her hands lightly on her apron, and turns toward the camera with a bright natural welcoming smile and wave, static smartphone camera.",
                "dur": 5.5,
            },
        ],
    },
    {
        "id": "countryside_woodfire",
        "name": "🔥 Mẫu #3 Bếp Quê Sân Vườn Chill: Nấu Ăn Bếp Củi Đồng Nội (Cá Kho Tộ • Canh Rau Vườn • 42s)",
        "default_title": "Về Quê Nấu Bữa Cơm Bếp Củi Thơm Nức Xóm",
        "default_dish": "Cá lóc kho tộ tiêu xanh, canh rau tập tàng vườn nhà, cơm niêu bếp củi",
        "cook_dna": (
            "real 24-year-old Vietnamese young woman, natural unretouched fair skin, long black hair loosely clipped back, "
            "wearing a simple pastel floral Vietnamese ba-ba cotton blouse and dark trousers"
        ),
        "kitchen_dna": (
            "authentic peaceful rural Vietnamese countryside outdoor kitchen under a tiled veranda overlooking lush green garden trees in golden morning sunlight, "
            "traditional clay wood-burning stove with glowing firewood embers, clay pots, woven bamboo basket of fresh garden greens, wooden table, "
            "unedited candid vertical 9:16 iPhone 15 video frame, sharp natural daylight, zero CGI"
        ),
        "steps": [
            {
                "key": "rur_01_garden",
                "title_vi": "Rửa rau vườn tươi xanh trong rổ tre",
                "narration_vi": "Sáng sớm ở quê trong lành quá trời, ra vườn hái mớ rau tươi rồi rửa sạch chuẩn bị nấu bữa cơm củi.",
                "image_action": "rinsing fresh leafy green garden vegetables in a woven bamboo basket beside a ceramic water jar in the sunny rural yard",
                "motion_prompt": "The young Vietnamese woman washes fresh green garden leaves gently in clear water inside a bamboo basket, natural water splashes and swaying morning foliage in sunlight, static tripod smartphone camera.",
                "dur": 6.0,
            },
            {
                "key": "rur_02_fire",
                "title_vi": "Nhóm lửa bếp củi & đặt nồi cá kho tộ",
                "narration_vi": "Nhóm bếp củi tí tách rồi bắc nồi đất kho cá lóc với tiêu xanh và ớt đỏ, mùi thơm bay khắp sân luôn.",
                "image_action": "tending gentle firewood flames inside a traditional brick wood stove with a clay pot of caramelized braised fish simmering on top, warm curl of woodsmoke",
                "motion_prompt": "The woman adjusts firewood sticks under the brick stove while the clay pot of braised fish bubbles gently on top, realistic warm flames and drifting woodsmoke, static tripod camera.",
                "dur": 6.0,
            },
            {
                "key": "rur_03_season",
                "title_vi": "Rắc hành lá & tiêu xanh vào nồi cá kho",
                "narration_vi": "Nước kho sánh kẹo lại rồi, rắc thêm nhánh tiêu xanh với ít hành lá cho tròn vị miền quê.",
                "image_action": "dropping green peppercorns, red chili and chopped scallions into the bubbling clay pot of glossy braised fish on the wood stove",
                "motion_prompt": "The woman sprinkles fresh scallions and green peppercorns into the simmering caramelized fish clay pot using natural hand movements, sizzling bubbles and fragrant steam, static smartphone camera.",
                "dur": 6.0,
            },
            {
                "key": "rur_04_soup",
                "title_vi": "Múc canh rau vườn nóng hổi ra tô sứ",
                "narration_vi": "Thêm tô canh rau vườn nấu tôm khô ngọt lịm nữa là hết sảy con bà bảy!",
                "image_action": "ladling steaming clear green vegetable soup into a vintage Vietnamese ceramic bowl on a weathered wooden veranda table",
                "motion_prompt": "The woman smoothly ladles hot garden vegetable soup into a ceramic bowl on the wooden veranda table, warm sunlight catching rising steam, static tripod camera.",
                "dur": 6.0,
            },
            {
                "key": "rur_05_overhead",
                "title_vi": "Cận cảnh mâm cơm quê giản dị ngon lành",
                "narration_vi": "Đơn giản mà đưa cơm kinh khủng: nồi cá kho tộ nóng hổi, tô canh rau xanh mướt ăn với cơm trắng dẻo thơm.",
                "image_action": "OVERHEAD_ONLY: Unedited 45-degree handheld iPhone 15 close-up (NO person) of a rustic Vietnamese countryside meal on a wooden table in sunlight: clay pot of glossy caramelized braised fish with green peppercorns and red chili, ceramic bowl of green vegetable soup, steaming white rice bowls and bamboo chopsticks",
                "motion_prompt": "Gentle handheld close-up hovering over a sunlit rustic Vietnamese meal with simmering clay-pot braised fish, fresh garden soup and steaming white rice.",
                "dur": 5.5,
            },
            {
                "key": "rur_06_smile",
                "title_vi": "Ngồi vào bàn cười tươi mời ăn cơm quê",
                "narration_vi": "Mời mọi người ăn bữa cơm quê cùng mình nha, bình yên hết nấc luôn!",
                "image_action": "sitting happily by the wooden veranda table holding bamboo chopsticks beside the steaming rustic meal, looking toward camera with a warm natural smile",
                "motion_prompt": "The woman sits happily at the rustic wooden table in warm garden sunlight, picks up a piece of fish with chopsticks and smiles warmly at the camera with a gentle nod, static smartphone camera.",
                "dur": 6.0,
            },
        ],
    },
    {
        "id": "cafe_brunch_healthy",
        "name": "🥗 Mẫu #4 Bếp Hiện Đại Eat Clean / Bento Healthy: Chuẩn Bị Hộp Cơm Giảm Cân (Ức Gà • Trứng • Bơ • 36s)",
        "default_title": "Chuẩn Bị Hộp Cơm Eat Clean 10 Phút Siêu Ngon Giữ Dáng",
        "default_dish": "Cơm gạo lứt, ức gà áp chảo thảo mộc, bông cải xanh luộc, trứng lòng đào & bơ sáp",
        "cook_dna": (
            "real 23-year-old Vietnamese young woman, healthy fair natural skin with real pores, dark hair in a neat sleek ponytail, "
            "wearing a sage-green ribbed fitness crop top and cream wide-leg home pants"
        ),
        "kitchen_dna": (
            "bright sunlit modern minimalist apartment kitchen with white matte cabinets, light oak countertop, glass induction cooktop, "
            "nonstick skillet, glass bento meal-prep containers with bamboo lids, wooden board with avocado and cherry tomatoes, "
            "unedited candid vertical 9:16 iPhone 15 video frame, sharp unblurred background, zero CGI"
        ),
        "steps": [
            {
                "key": "fit_01_sear",
                "title_vi": "Áp chảo ức gà thảo mộc vàng ươm không dầu",
                "narration_vi": "Sáng bận cỡ nào cũng chỉ mất mười phút làm hộp cơm eat clean vừa ngon vừa giữ dáng nha các nàng.",
                "image_action": "standing at the bright modern kitchen counter in 3/4 side view flipping golden herb-crusted chicken breast slices in a black nonstick skillet with tongs",
                "motion_prompt": "The young Vietnamese woman flips sizzling herb-seasoned chicken breast slices in a nonstick pan using kitchen tongs, realistic natural arm and wrist motions, static tripod smartphone camera.",
                "dur": 6.0,
            },
            {
                "key": "fit_02_slice",
                "title_vi": "Cắt lát bơ sáp & trứng lòng đào béo ngậy",
                "narration_vi": "Thái thêm nửa trái bơ sáp chín tới cùng quả trứng luộc lòng đào béo ngậy nhìn mê liền.",
                "image_action": "slicing fresh green ripe avocado and halving a soft-boiled jammy egg on an oak cutting board beside glass meal-prep containers",
                "motion_prompt": "The woman smoothly slices creamy green avocado and cuts a soft-boiled egg in half on a wooden board, crisp realistic hand movements, static tripod camera.",
                "dur": 6.0,
            },
            {
                "key": "fit_03_pack",
                "title_vi": "Xếp cơm gạo lứt, ức gà & bông cải vào hộp thuỷ tinh",
                "narration_vi": "Xếp cơm gạo lứt, ức gà áp chảo, bông cải xanh và cà chua bi vào hộp thuỷ tinh rồi rắc nhẹ hạt mè rang.",
                "image_action": "arranging brown rice, sliced seared chicken breast, steamed broccoli florets, avocado slices and soft-boiled egg neatly into a glass bento container and sprinkling toasted sesame seeds",
                "motion_prompt": "The woman neatly places sliced chicken, steamed broccoli, avocado and egg halves into a glass bento box and sprinkles sesame seeds over the top with brisk natural fingers, static tripod camera.",
                "dur": 6.5,
            },
            {
                "key": "fit_04_overhead",
                "title_vi": "Cận cảnh hộp cơm Eat Clean siêu bắt mắt",
                "narration_vi": "Đủ đạm, đủ xơ, đủ chất béo tốt mà màu sắc nhìn cứ như nhà hàng luôn đó mọi người ơi!",
                "image_action": "OVERHEAD_ONLY: Unedited 45-degree top-down iPhone 15 close-up (NO person) of a sleek glass bento meal-prep box on a light oak kitchen counter packed with brown rice, sliced golden herb chicken breast, bright green steamed broccoli, sliced avocado, jammy soft-boiled egg halves and cherry tomatoes, sesame seeds on top",
                "motion_prompt": "Subtle handheld close-up hovering gently over a colorful glass eat-clean bento meal prep box with brown rice, seared chicken, broccoli, avocado and jammy eggs on a sunlit oak counter.",
                "dur": 5.5,
            },
            {
                "key": "fit_05_seal",
                "title_vi": "Đậy nắp tre & mang đi làm siêu gọn",
                "narration_vi": "Đậy nắp tre cái rụp là sẵn sàng mang đi làm rồi, chúc mọi người ăn ngon giữ dáng thành công nha!",
                "image_action": "snapping the natural bamboo lid onto the glass bento container, holding it up briefly with a cheerful natural smile and playful wave toward the camera",
                "motion_prompt": "The woman closes the bamboo lid onto the glass bento box, lifts it gently with a cheerful natural smile toward the camera and gives a quick friendly wave, static tripod smartphone camera.",
                "dur": 6.0,
            },
        ],
    },
    {
        "id": "cottagecore_garden_minivlog",
        "name": "🌿 Mẫu #5 Bếp Cửa Sổ Vườn Nắng \"Mini vlog\" (Nón Cói • Tóc Tết • Chả Giò & Rau Vườn • Chuẩn Trend Cô Thỏ 26K Tim)",
        "default_title": "Mini Vlog Bếp Nhỏ Ngập Nắng Làm Bữa Trưa Bình Yên",
        "default_dish": "Chả giò vàng giòn nhà làm, bún tươi, rau thơm vườn nhà & nước chấm chua ngọt",
        "cook_dna": (
            "real 24-year-old Vietnamese young woman, natural unretouched fair skin, wearing a woven straw hat over a single long dark braid down her back, "
            "a cream fitted long-sleeve cotton top and a blue-and-white gingham check midi skirt"
        ),
        "kitchen_dna": (
            "cozy rustic Vietnamese countryside kitchen with warm wooden countertop and white ceramic apron sink facing a large open window "
            "overlooking a bright sunlit lush green garden, woven baskets, ceramic dishes, unedited candid vertical 9:16 iPhone 15 video frame, sharp unblurred background, zero CGI"
        ),
        "steps": [
            {
                "key": "mv_01_rinse",
                "title_vi": "Rửa rau thơm bên khung cửa sổ ngập nắng vườn",
                "narration_vi": "Một buổi sáng cuối tuần bình yên bên góc bếp nhỏ ngập nắng, mình ra vườn hái mớ rau thơm vào rửa sạch nè.",
                "image_action": "seen from a 3/4 back-side angle at the wooden countertop and white ceramic sink facing the sunlit green garden window, rinsing fresh green herbs and lettuce in open sunlight",
                "motion_prompt": "The young Vietnamese woman in a straw hat and gingham skirt gently rinses fresh green herbs at the ceramic sink facing the sunny green garden window, natural arm and hand movements, static smartphone camera.",
                "dur": 6.5,
            },
            {
                "key": "mv_02_prep",
                "title_vi": "Cuốn chả giò thủ công gọn gàng trên thớt gỗ",
                "narration_vi": "Tự tay cuốn từng cuốn chả giò nhỏ xinh trên mặt bàn gỗ ấm áp, nghe tiếng chim hót ngoài vườn thấy nhẹ lòng ghê.",
                "image_action": "at the warm wooden countertop facing the sunlit garden window, rolling fresh Vietnamese spring rolls on a wooden cutting board with neat natural hands",
                "motion_prompt": "The woman neatly rolls spring rolls on the wooden counter by the sunlit garden window, brisk natural hand movements, static tripod smartphone camera.",
                "dur": 6.5,
            },
            {
                "key": "mv_03_fry",
                "title_vi": "Chiên chả giò vàng ươm giòn rụm thơm nức",
                "narration_vi": "Thả chả giò vào chảo dầu sôi lăn tăn cho tới khi lớp vỏ chuyển màu vàng ươm giòn rụm thơm nức cả gian bếp.",
                "image_action": "standing at the wooden kitchen counter turning golden crispy Vietnamese spring rolls in a small pan with bamboo chopsticks, gentle steam rising",
                "motion_prompt": "The woman turns sizzling golden spring rolls in the pan using bamboo chopsticks with natural wrist motion and light rising steam, static tripod camera.",
                "dur": 6.5,
            },
            {
                "key": "mv_04_plate",
                "title_vi": "Bày mâm bún chả giò & rau vườn ra đĩa gốm",
                "narration_vi": "Xếp chả giò nóng hổi ra đĩa gốm cùng bún tươi, rau sống xanh mướt và chén nước chấm chua ngọt.",
                "image_action": "OVERHEAD_ONLY: Unedited 45-degree top-down iPhone 15 close-up (NO person) of a rustic ceramic plate of crispy golden Vietnamese spring rolls, white rice vermicelli, fresh green garden herbs and dipping sauce on a sunlit wooden kitchen counter by a green garden window",
                "motion_prompt": "Gentle handheld close-up hovering over a sunlit ceramic plate of crispy golden spring rolls, fresh garden herbs and dipping sauce on a warm wooden counter.",
                "dur": 5.5,
            },
            {
                "key": "mv_05_smile",
                "title_vi": "Quay lại mỉm cười mời cả nhà thưởng thức",
                "narration_vi": "Mâm cơm nhà giản dị đã xong rồi, mời cả nhà cùng thưởng thức bữa trưa bình yên với mình nha!",
                "image_action": "turning 3/4 toward the camera with a warm joyful candid smile while holding the ceramic plate of freshly fried golden Vietnamese spring rolls and herbs in the sunlit garden-window kitchen",
                "motion_prompt": "The woman turns warmly toward the camera holding the plate of golden spring rolls with a gentle joyful smile and slight head nod in sunlit kitchen, static smartphone camera.",
                "dur": 6.5,
            },
        ],
    },
]
