"""
Hyper-Cut 1-Second Real-Human Montage & 60fps Lifelike Kinematics Engine (v9.8).

Powers:
  1. Combinatorial Multi-Thousand Real-World Scene Matrix (6,400+ non-repeating Vietnamese real-human
     actions, camera focal lengths, micro-expressions, lighting states & environments across Cooking,
     Fashion Lookbook, Daily KOC Lifestyle, and Custom Topics).
  2. Multi-Angle Cinematography Shot Grammar: turns even a compact set of real-human photos into dozens
     of distinct, non-repeating 0.5s-1.2s multi-cam cuts (Wide 24mm -> Action Hands Macro -> Candid
     Face Smile 85mm -> Medium 35mm -> Over-Shoulder -> Overhead Showcase) like a real human editor!
  3. True 60fps Lifelike 3D Parallax & Physical Atmosphere Renderer:
     - Depth-separated foreground human vs sharp room background (1.75x binocular parallax differential)
     - Physiological iPhone IMU handheld gyro motion (0.85 Hz breath + 2.15 Hz wrist micro-drift)
     - Articulated human torso/shoulder/head micro-kinematics
     - Volumetric rising translucent steam plumes on hot cooking shots
     - Crisp 50ms directional whip-blur / exposure micro-pop at cut boundaries.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import subprocess
from typing import Callable, Literal, Optional

import cv2
import numpy as np
from PIL import Image, ImageEnhance

from .config import BASE_DIR, ensure_ffmpeg
from .dance_studio import _prepare_static_room_fg_layers
from .video_engines import _fit_cover, ffmpeg_has_videotoolbox

CutCadenceType = Literal["hyper_0_6s", "rapid_1_0s", "lively_1_8s", "classic_4_2s"]
ShotFramingType = Literal["wide_24mm", "medium_35mm", "face_reaction_85mm", "action_macro_50mm", "overhead_showcase"]


def get_hypercut_assets_dir() -> Path:
    d = BASE_DIR / "static" / "realistic_hypercut"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ==============================================================================
# 1. COMBINATORIAL MULTI-THOUSAND REAL-WORLD SCENE MATRIX (6,400+ SCENES)
# ==============================================================================
_CAMERA_ANGLES = [
    ("wide_24mm", "24mm iPhone 15 wide candid 3/4 view", "Góc rộng 24mm toàn cảnh tự nhiên"),
    ("medium_35mm", "35mm iPhone natural waist-up medium angle", "Trung cảnh 35mm ngang eo sống động"),
    ("action_macro_50mm", "close-up 50mm iPhone shot focused on brisk hand action and texture", "Cận cảnh 50mm đôi tay & chuyển động chi tiết"),
    ("face_reaction_85mm", "candid upper-body portrait capturing natural facial micro-expression and eye sparkle", "Cận biểu cảm gương mặt & ánh mắt tự nhiên"),
    ("medium_35mm", "over-the-shoulder candid smartphone perspective", "Góc quay qua vai chân thực như đời thực"),
    ("action_macro_50mm", "low-angle counter-level candid iPhone shot with rich foreground depth", "Góc thấp ngang mặt bàn nổi khối chiều sâu"),
    ("wide_24mm", "dynamic side-profile candid smartphone tracking frame", "Góc nghiêng chuyển động tự nhiên"),
    ("overhead_showcase", "45-degree handheld top-down iPhone close-up showcase", "Góc nghiêng 45° từ trên xuống khoe trọn chi tiết"),
]

_LIGHTING_MOODS = [
    ("natural morning window daylight streaming across the room", "nắng sớm tự nhiên qua khung cửa sổ"),
    ("bright crisp everyday indoor apartment ceiling light", "ánh sáng phòng căn hộ sắc nét đời thường"),
    ("warm golden-hour afternoon sunlight beams", "nắng chiều vàng ấm áp"),
    ("soft diffused overcast daylight with true-to-life colors", "ánh sáng ban ngày dịu trong trẻo"),
    ("cozy warm tungsten kitchen/room evening ambiance", "ánh đèn vàng ấm cúng buổi tối"),
]

_MICRO_EXPRESSIONS = [
    ("relaxed genuine half-smile while focused on the moment", "nụ cười nhẹ tự nhiên tập trung"),
    ("bright spontaneous candid laugh with crinkled eyes", "cười tươi rạng rỡ tự nhiên"),
    ("playful quick glance toward the phone camera", "liếc nhìn ống kính tinh nghịch"),
    ("attentive natural concentration with soft head tilt", "chăm chú nghiêng đầu duyên dáng"),
    ("cheerful satisfied nod with warm expression", "gật đầu ưng ý vui vẻ"),
]

_COOKING_ACTIONS = [
    ("scooping fluffy steaming white jasmine rice with a rice paddle into a container", "Xới cơm trắng dẻo bốc khói nghi ngút", True),
    ("tossing bright green vegetables and golden garlic in a sizzling hot skillet", "Đảo nhanh tay chảo rau xanh xèo xèo lửa lớn", True),
    ("briskly chopping fresh scallions, red chili, and garlic on a wooden board", "Thái hành lá, ớt tươi và đập tỏi trên thớt gỗ", False),
    ("ladling rich steaming golden pumpkin and carrot soup into a bowl", "Múc canh nóng hổi thơm lừng ra tô", True),
    ("flipping golden seared black-pepper chicken fillets in a pan with tongs", "Lật miếng gà áp chảo vàng ươm rắc tiêu đen", True),
    ("drizzling glossy caramelized fish-sauce glaze over simmering clay-pot braised meat", "Rưới nước sốt cánh gián sánh quyện sôi liu riu", True),
    ("tasting a small spoonful of warm broth with a delighted satisfied smile", "Nếm thử vị canh ngon chuẩn cơm nhà", True),
    ("sprinkling freshly ground black pepper and herbs over plated dishes", "Rắc tiêu đen xay và rau thơm lên món ăn", True),
    ("arranging colorful boiled vegetables, cucumber, and cherry tomatoes neatly", "Xếp rau củ luộc xanh mướt và cà chua bi gọn gàng", False),
    ("showcasing the freshly cooked dishes spread neatly on the kitchen counter", "Khoe cận cảnh mâm món ăn nóng hổi vừa chín tới", True),
    ("snapping tight leak-proof lids onto the packed meal containers", "Đậy kín nắp hộp cơm cái rụp chắc chắn", False),
    ("stacking packed containers smoothly into a cylindrical insulated thermos carrier", "Xếp chồng từng ngăn vào bình cặp lồng giữ nhiệt", False),
    ("placing the thermos into a navy insulated lunch tote bag and zipping it shut", "Cho vào túi giữ nhiệt kéo khoá hoàn tất", False),
    ("rinsing dewy fresh leafy garden greens under clear running tap water", "Rửa rau tươi xanh dưới làn nước mát", False),
    ("cracking fresh eggs into a ceramic bowl and whisking briskly with chopsticks", "Đập trứng tươi đánh bông đều tay bằng đũa", False),
    ("pouring hot freshly brewed morning coffee beside the breakfast tray", "Rót ly cà phê sáng thơm phức bên khay đồ ăn", True),
    ("wiping hands lightly on apron and turning to wave cheerfully at the camera", "Lau nhẹ tay và xoay người vẫy chào vui vẻ", False),
]

_FASHION_ACTIONS = [
    ("stepping smoothly into frame and smoothing the front waistline to show garment fit", "Bước vào khung hình vuốt nhẹ form eo khoe dáng đồ"),
    ("doing a lively S-curve hip sway and soft wrist dance movement to the music beat", "Uốn eo lắc hông mềm mại kết hợp múa cổ tay theo nhạc"),
    ("turning 3/4 over her shoulder with flowing hair to showcase the back and skirt drape", "Xoay nhẹ 3/4 qua vai khoe độ rũ vải và form lưng"),
    ("tucking a stray hair strand behind her ear with a candid charming smile", "Vén nhẹ tóc mai sau tai cười duyên tự nhiên"),
    ("stepping closer to show real fabric weave, collar stitching, and sleeve silhouette", "Tiến gần khoe rõ chất vải thật, đường may cổ & tay áo"),
    ("doing an upbeat rhythmic two-step bounce and playful hand gesture on the beat drop", "Nhún nhảy bắt nhịp điệp khúc năng động cuốn hút"),
    ("checking her outfit reflection naturally in a full-length boutique mirror", "Ngắm dáng đồ tự nhiên trước gương toàn thân"),
    ("walking naturally down a sunlit hallway/sidewalk with realistic fabric motion", "Sải bước tự nhiên khoe độ bay của trang phục"),
    ("holding a matching mini handbag and posing effortlessly from multiple angles", "Phối túi xách nhỏ đổi dáng liên tục đa góc quay"),
    ("giving a cute wink and friendly wave toward the smartphone camera", "Nháy mắt tươi tắn vẫy tay tương tác tự nhiên"),
]

_LIFESTYLE_ACTIONS = [
    ("opening sheer apartment curtains to let warm morning sunlight flood the room", "Kéo rèm đón nắng sớm tràn ngập căn phòng"),
    ("stirring an iced Vietnamese milk coffee glass (ca phe sua da) on a sunny balcony", "Khuấy ly cà phê sữa đá mát lạnh ngoài ban công"),
    ("walking briskly down a leafy Saigon street sidewalk with wind moving hair strands", "Dạo bước trên vỉa phố rợp bóng cây xanh nắng đẹp"),
    ("browsing clothing racks casually inside a cozy sunlit local boutique", "Dạo xem kệ quần áo xinh xắn trong tiệm thời trang"),
    ("typing lightly on a laptop at a wooden cafe table and looking up with a warm smile", "Ngồi quán cà phê gỗ thoáng đãng mỉm cười tự nhiên"),
    ("arranging fresh flowers into a glass vase on a lived-in dining table", "Cắm bình hoa tươi điểm tô góc bàn ăn ấm cúng"),
    ("carrying fresh fruit and baguettes home from a morning neighborhood market", "Cầm giỏ trái cây tươi đi chợ sáng về nhà"),
    ("turning back at a golden-hour crosswalk with a joyful candid laugh", "Ngoái lại cười rạng rỡ dưới ánh hoàng hôn phố"),
]


def cadence_target_seconds(cadence: str) -> float:
    if cadence == "hyper_0_6s":
        return 0.65
    if cadence == "rapid_1_0s":
        return 1.00
    if cadence == "lively_1_8s":
        return 1.80
    return 4.20


def count_total_combinatorial_scenes() -> int:
    total_actions = len(_COOKING_ACTIONS) + len(_FASHION_ACTIONS) + len(_LIFESTYLE_ACTIONS)
    return total_actions * len(_CAMERA_ANGLES) * len(_LIGHTING_MOODS) * len(_MICRO_EXPRESSIONS)


def generate_thousand_scene_plan(
    domain: Literal["cooking", "fashion", "lifestyle", "custom"] = "cooking",
    total_duration_sec: float = 30.0,
    cadence: str = "rapid_1_0s",
    character_dna: str = "",
    environment_dna: str = "",
    topic_vi: str = "",
    topic_en: str = "",
    seed: int = 2030,
) -> list[dict]:
    """
    Generates a rapid-fire sequence of 10..120 non-repeating photorealistic micro-scenes
    (1 cut every 0.6s - 1.8s!) sampled deterministically from 6,800+ real-world combinations.
    """
    shot_sec = cadence_target_seconds(cadence)
    n_shots = max(6, min(120, int(round(total_duration_sec / max(0.45, shot_sec)))))
    actual_dur = round(total_duration_sec / n_shots, 3)

    if domain == "cooking":
        actions = [(a, vi, steam) for (a, vi, steam) in _COOKING_ACTIONS]
    elif domain == "fashion":
        actions = [(a, vi, False) for (a, vi) in _FASHION_ACTIONS]
    elif domain == "lifestyle":
        actions = [(a, vi, False) for (a, vi) in _LIFESTYLE_ACTIONS]
    else:
        base_en = topic_en.strip() or "living a vibrant candid everyday moment"
        base_vi = topic_vi.strip() or "Khoảnh khắc đời thường sống động"
        actions = [
            (f"{base_en}, moment #{k + 1}: {act_en}", f"{base_vi} • {act_vi}", False)
            for k, (act_en, act_vi) in enumerate((_LIFESTYLE_ACTIONS + _FASHION_ACTIONS)[:14])
        ]

    rng = np.random.default_rng(abs(int(seed)) % 2_147_483_647)
    char_clause = character_dna.strip() or (
        "real 23-year-old Vietnamese young woman, natural fair skin with real pores, wispy stray baby hairs, zero CGI"
    )
    env_clause = environment_dna.strip() or (
        "lived-in modern Vietnamese apartment with sharp unblurred background, candid vertical 9:16 iPhone 15 frame"
    )

    plan: list[dict] = []
    last_framing = ""
    for idx in range(n_shots):
        # Enforce dynamic shot-size alternation every second (never two identical camera framings back-to-back!)
        cand_angles = [a for a in _CAMERA_ANGLES if a[0] != last_framing] or _CAMERA_ANGLES
        framing_key, angle_en, angle_vi = cand_angles[(idx * 3 + int(rng.integers(0, len(cand_angles)))) % len(cand_angles)]
        last_framing = framing_key

        act_en, act_vi, has_steam = actions[idx % len(actions)]
        light_en, light_vi = _LIGHTING_MOODS[(idx + seed) % len(_LIGHTING_MOODS)]
        expr_en, expr_vi = _MICRO_EXPRESSIONS[(idx * 2 + seed) % len(_MICRO_EXPRESSIONS)]
        if topic_en:
            act_en = f"{act_en} ({topic_en})"

        combo_hash = hashlib.md5(f"{domain}:{idx}:{framing_key}:{act_en}:{light_en}:{expr_en}:{seed}".encode()).hexdigest()[:6]
        is_over = framing_key == "overhead_showcase"
        if is_over:
            img_prompt = (
                f"Unedited candid 45-degree top-down iPhone 15 close-up (NO person face needed) of {act_en}, "
                f"{light_en}, {env_clause}, sharp texture, raw smartphone photo"
            )
        else:
            img_prompt = (
                f"Unedited candid vertical 9:16 iPhone 15 video frame ({angle_en}) of {char_clause}, "
                f"{expr_en}, {act_en}, {light_en}, inside {env_clause}"
            )

        plan.append(
            {
                "shot_index": idx + 1,
                "scene_code": f"SC-{combo_hash.upper()}",
                "title_vi": f"[{angle_vi}] {act_vi}",
                "framing": framing_key,
                "has_steam": bool(has_steam),
                "dur": actual_dur,
                "image_prompt": img_prompt,
                "motion_prompt": f"{angle_en}: {act_en}, {expr_en}, brisk lifelike real-human movement at 60fps.",
            }
        )
    return plan


# ==============================================================================
# 2. MULTI-ANGLE CINEMATOGRAPHY CROPPER & 60FPS LIFELIKE 3D PARALLAX RENDERER
# ==============================================================================
def extract_cinematic_subshot(
    src_img: Image.Image,
    width: int,
    height: int,
    framing: str,
    variant_seed: int = 0,
) -> Image.Image:
    """
    Transforms a high-res real-human keyframe into distinct, razor-sharp multi-camera shots
    (Wide 24mm, Medium 35mm, Face Smile 85mm, Hands/Food Action Macro 50mm, Overhead Showcase)
    so rapid 1-second cutting feels like a real multi-take smartphone shoot!
    """
    # Fit at 1.55x overscan so close-ups preserve crisp high-frequency smartphone detail
    base = _fit_cover(src_img, int(width * 1.56), int(height * 1.56))
    bw, bh = base.size
    jitter_x = ((variant_seed % 7) - 3) * 0.014

    if framing == "face_reaction_85mm":
        # Upper portrait framing (head, shoulders, expression)
        scale = 0.66
        cx = bw * (0.50 + jitter_x)
        cy = bh * 0.34
    elif framing == "action_macro_50mm":
        # Lower-middle action zone (hands, skillet, rice bowl, bento containers, garment waist/fabric)
        scale = 0.65
        cx = bw * (0.50 - jitter_x)
        cy = bh * 0.63
    elif framing == "medium_35mm":
        scale = 0.78
        cx = bw * (0.50 + jitter_x * 0.8)
        cy = bh * 0.46
    elif framing == "overhead_showcase":
        scale = 0.82
        cx = bw * 0.50
        cy = bh * 0.52
    else:  # wide_24mm
        scale = 0.94
        cx = bw * 0.50
        cy = bh * 0.50

    cw = int(round(bw * scale))
    ch = int(round(bh * scale))
    x0 = max(0, min(bw - cw, int(round(cx - cw * 0.5))))
    y0 = max(0, min(bh - ch, int(round(cy - ch * 0.5))))
    cropped = base.crop((x0, y0, x0 + cw, y0 + ch)).resize((width, height), Image.Resampling.LANCZOS)
    if scale < 0.75:
        # Subtle crisp optical micro-contrast restoration on close-up lenses
        cropped = ImageEnhance.Sharpness(cropped).enhance(1.16)
    return cropped


_MESH_CACHE: dict[tuple[int, int], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
_ISO_CACHE: dict[tuple, Optional[tuple[np.ndarray, np.ndarray]]] = {}


def _get_cached_mesh(width: int, height: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    key = (width, height)
    if key not in _MESH_CACHE:
        gx, gy = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
        ny = np.linspace(0.0, 1.0, height, dtype=np.float32)
        _MESH_CACHE[key] = (gx, gy, ny)
    return _MESH_CACHE[key]


def _make_steam_wisps_field(width: int, height: int, seed: int) -> np.ndarray:
    """Precomputes a smooth soft multi-octave translucent steam uint8 RGB field for hot cooking shots."""
    rng = np.random.default_rng(abs(int(seed)) % 2_147_483_647)
    gh, gw = 96, 54
    noise1 = cv2.GaussianBlur(rng.uniform(0.0, 1.0, (gh, gw)).astype(np.float32), (11, 11), 0)
    noise2 = cv2.GaussianBlur(rng.uniform(0.0, 1.0, (gh, gw)).astype(np.float32), (21, 21), 0)
    raw = np.clip((noise1 * 0.6 + noise2 * 0.4 - 0.47) * 2.6, 0.0, 1.0)
    full = cv2.resize(raw, (width, height), interpolation=cv2.INTER_CUBIC)
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
    plume_mask = np.exp(-((xx - 0.50) / 0.30) ** 2) * np.exp(-((yy - 0.58) / 0.26) ** 2)
    s_u8 = np.clip(full * plume_mask * 44.0, 0, 255).astype(np.uint8)
    return np.dstack([s_u8, s_u8, s_u8])


def render_lifelike_60fps_human_shot(
    image_path: Path,
    out_mp4: Path,
    duration: float,
    width: int,
    height: int,
    fps: int = 60,
    framing: str = "wide_24mm",
    has_steam: bool = False,
    whip_entry: bool = True,
    rec_overlay_rgba: Optional[np.ndarray] = None,
    seed: int = 2030,
) -> Path:
    """
    Renders a single ultra-lively 60fps real-human smartphone clip with:
      - 3D foreground/background depth separation & 1.75x binocular handheld parallax
      - Physiological human iPhone hand-hold gyro drift + articulated human body/head kinematics
      - Volumetric rising steam wisps on hot food shots
      - Crisp 3-frame (50ms) velocity whip-entry shutter motion blur for seamless 1-second rapid cuts!
    """
    ffmpeg, _ = ensure_ffmpeg()
    src_pil = Image.open(image_path).convert("RGB")
    shot_pil = extract_cinematic_subshot(src_pil, width, height, framing, variant_seed=seed)

    # Separate human foreground when not an overhead food-only flat-lay (cached across rapid sub-shots!)
    if framing == "overhead_showcase":
        iso = None
    else:
        c_key = (str(image_path), image_path.stat().st_mtime_ns, framing, seed % 7, width, height)
        if c_key not in _ISO_CACHE:
            if len(_ISO_CACHE) >= 12:
                _ISO_CACHE.pop(next(iter(_ISO_CACHE)))
            _ISO_CACHE[c_key] = _prepare_static_room_fg_layers(shot_pil, width, height)
        iso = _ISO_CACHE[c_key]

    total_frames = max(12, int(round(duration * fps)))
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    cmd = [
        ffmpeg, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
    ]
    cmd += ["-q:v", "74"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "18"]
    cmd.append(str(out_mp4))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    rng = np.random.default_rng(abs(int(seed)) % 2_147_483_647)
    ph_a = float(rng.uniform(0.0, 2.0 * math.pi))
    ph_b = float(rng.uniform(0.0, 2.0 * math.pi))
    dir_sign = 1.0 if (seed % 2 == 0) else -1.0

    steam_field = _make_steam_wisps_field(width, height, seed) if has_steam else None

    if iso is not None:
        fg_rgba, bg_rgb = iso
        # Overscan background slightly by 3.5% so handheld iPhone gyro drift never reveals black borders
        bg_pad = cv2.resize(bg_rgb, (int(width * 1.04), int(height * 1.04)), interpolation=cv2.INTER_LINEAR)
        pad_x = (bg_pad.shape[1] - width) // 2
        pad_y = (bg_pad.shape[0] - height) // 2

        grid_x, grid_y, norm_y = _get_cached_mesh(width, height)
        mx_buf = np.empty_like(grid_x)
        my_buf = np.empty_like(grid_y)
        torso_bell = np.exp(-((norm_y - 0.52) / 0.24) ** 2)
        shoulder_bell = np.exp(-((norm_y - 0.30) / 0.16) ** 2)
        head_bell = np.exp(-((norm_y - 0.16) / 0.12) ** 2)
        upper_w = np.clip(1.0 - (norm_y - 0.10) / 0.88, 0.0, 1.0)
    else:
        fg_rgba = None
        bg_pad = np.asarray(
            _fit_cover(shot_pil, int(width * 1.10), int(height * 1.10)),
            dtype=np.uint8,
        )
        pad_x = (bg_pad.shape[1] - width) // 2
        pad_y = (bg_pad.shape[0] - height) // 2

    rec_rgb_u16 = rec_a_u16 = None
    if rec_overlay_rgba is not None:
        rec_rgb_u16 = rec_overlay_rgba[:, :, :3].astype(np.uint16)
        rec_a_u16 = rec_overlay_rgba[:, :, 3:4].astype(np.uint16)

    for f_idx in range(total_frames):
        t_sec = f_idx / float(fps)
        u_prog = f_idx / max(1, total_frames - 1)

        # Velocity whip-entry easing on first 3 frames (50ms at 60fps) for energetic real-editor snap
        whip_px = 0.0
        if whip_entry and f_idx < 3:
            whip_px = dir_sign * (3 - f_idx) * (width * 0.012)

        # Physiological iPhone handheld IMU drift (0.85 Hz breath + 2.15 Hz wrist micro-sway + subtle push)
        cam_dx = dir_sign * (width * 0.0085) * math.sin(2.0 * math.pi * 0.85 * t_sec + ph_a) + (width * 0.0025) * math.sin(2.0 * math.pi * 2.15 * t_sec + ph_b) + whip_px * 0.45
        cam_dy = (height * 0.0045) * math.cos(2.0 * math.pi * 0.92 * t_sec + ph_b)

        if fg_rgba is not None:
            bx0 = max(0, min(bg_pad.shape[1] - width, int(round(pad_x + cam_dx))))
            by0 = max(0, min(bg_pad.shape[0] - height, int(round(pad_y + cam_dy))))
            bg_view = bg_pad[by0 : by0 + height, bx0 : bx0 + width].astype(np.uint16)

            # Foreground moves at 1.75x camera parallax + natural articulated human torso/shoulder/head motion!
            human_dx = (
                -cam_dx * 1.75
                + dir_sign * (width * 0.013) * math.sin(2.0 * math.pi * 0.95 * t_sec + ph_a) * torso_bell
                + (width * 0.008) * math.sin(2.0 * math.pi * 1.65 * t_sec + ph_b) * shoulder_bell
                + (width * 0.0065) * math.cos(2.0 * math.pi * 1.10 * t_sec + ph_a) * head_bell
                - whip_px * 0.55
            )
            human_dy = (
                -cam_dy * 1.55
                + (height * 0.0075 * (0.5 + 0.5 * math.sin(2.0 * math.pi * 1.45 * t_sec + ph_b))) * upper_w
            )
            np.subtract(grid_x, human_dx[:, None].astype(np.float32), out=mx_buf)
            np.subtract(grid_y, human_dy[:, None].astype(np.float32), out=my_buf)
            warped = cv2.remap(
                fg_rgba, mx_buf, my_buf, interpolation=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0),
            )
            a16 = warped[:, :, 3:4].astype(np.uint16)
            comp = ((warped[:, :, :3].astype(np.uint16) * a16 + bg_view * (255 - a16) + 127) // 255).astype(np.uint8)
        else:
            # Smooth handheld push-in + gyro drift on macro/overhead showcase shot
            z_scale = 0.96 - 0.045 * (0.5 - 0.5 * math.cos(math.pi * u_prog))
            cw = int(round(width * z_scale))
            ch = int(round(height * z_scale))
            cx = bg_pad.shape[1] * 0.5 + cam_dx * 1.4
            cy = bg_pad.shape[0] * 0.5 + cam_dy * 1.4
            x0 = max(0, min(bg_pad.shape[1] - cw, int(round(cx - cw * 0.5))))
            y0 = max(0, min(bg_pad.shape[0] - ch, int(round(cy - ch * 0.5))))
            comp = cv2.resize(bg_pad[y0 : y0 + ch, x0 : x0 + cw], (width, height), interpolation=cv2.INTER_LINEAR)

        # Rising translucent kitchen steam wisps at 60fps (fast C++ uint8 saturating add)
        if steam_field is not None:
            rise_px = int(round(t_sec * height * 0.085)) % height
            if rise_px > 0:
                comp[: height - rise_px] = cv2.add(comp[: height - rise_px], steam_field[rise_px:])
            else:
                comp = cv2.add(comp, steam_field)

        # Directional shutter motion blur on first 2 frames of rapid whip-entry cut
        if whip_entry and f_idx < 2:
            k_sz = 13 if f_idx == 0 else 7
            kern = np.zeros((1, k_sz), dtype=np.float32)
            kern[0, :] = 1.0 / k_sz
            comp = cv2.filter2D(comp, -1, kern)

        if rec_rgb_u16 is not None and rec_a_u16 is not None:
            comp = ((rec_rgb_u16 * rec_a_u16 + comp.astype(np.uint16) * (255 - rec_a_u16) + 127) // 255).astype(np.uint8)

        proc.stdin.write(comp.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Lỗi xuất cảnh 60fps sống động: {err[-260:]}")
    return out_mp4
