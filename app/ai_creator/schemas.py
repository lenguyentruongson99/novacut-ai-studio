from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field, SecretStr

from .veo_gateway import VEO_MODELS, normalize_project


VideoEngineType = Literal["free_cinema", "veo3", "muse_cloud", "kling_cloud", "luma_cloud", "wan_cloud"]
AspectRatioType = Literal["16:9", "9:16"]
TransitionStyle = Literal["fade", "smoothleft", "circleopen", "fadeblack", "dissolve"]
SpeakerRoleType = Literal["narrator", "female_lead", "male_lead"]


class ScenePlan(BaseModel):
    scene_number: int
    title: str
    speaker_role: SpeakerRoleType = "narrator"
    narration: str
    veo3_prompt: str
    muse_prompt: str
    camera_motion: Literal["zoom_in", "zoom_out", "pan_right", "pan_left", "drift_up"] = "zoom_in"
    duration_hint: float = 5.5
    clip_url: Optional[str] = None


class PromptDirectorRequest(BaseModel):
    idea: str
    scene_count: int = Field(default=4, ge=2, le=8)
    narration_lang: str = "vi"
    dialogue_mode: bool = False
    visual_style: str = "Photorealistic 8k cinema, 35mm anamorphic lens, natural skin texture, rich lighting"
    character_desc: str = ""
    llm_engine: Literal["free", "gemini", "openai"] = "free"
    api_key: Optional[str] = None
    api_model: Optional[str] = None
    api_base_url: Optional[str] = None


class PromptDirectorResponse(BaseModel):
    story_title: str
    character_bible: str
    scenes: list[ScenePlan]


class VeoOptions(BaseModel):
    """Only resolve Google Cloud credentials for explicitly selected Veo jobs."""

    veo_project: str = ""
    veo_token: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    veo_model: str = VEO_MODELS[0]
    # Recognize old clients so their Gemini key cannot silently trigger gcloud billing.
    gemini_api_key: Optional[SecretStr] = Field(default=None, exclude=True, repr=False)

    def veo_options(self) -> dict[str, str]:
        token = self.veo_token.get_secret_value()
        project = self.veo_project.strip()
        if not project and not token and (self.gemini_api_key or getattr(self, "api_key", None)):
            raise ValueError("Veo 3.1 dùng dự án Google Cloud và OAuth hoặc gcloud. Hãy bỏ khóa API cũ.")
        if self.veo_model not in VEO_MODELS:
            raise ValueError("Hãy chọn Veo 3.1 Fast hoặc Standard trong cài đặt Veo.")
        if not project:
            from .veo_config import configured_veo_project

            project = configured_veo_project()
        return {
            "veo_project": normalize_project(project),
            "veo_token": token,
            "veo_model": self.veo_model,
        }


class StoryVideoRequest(VeoOptions):
    story_title: str = "Phim AI Liền Mạch"
    profile_id: Optional[str] = None
    character_bible: str = ""
    scenes: list[ScenePlan]
    video_engine: VideoEngineType = "free_cinema"
    aspect_ratio: AspectRatioType = "16:9"
    voice_id: str = "vi-VN-HoaiMyNeural"
    narration_lang: str = "vi"
    burn_subtitles: bool = True
    color_grade: str = "natural"
    bgm_style: Literal["cinematic", "warm", "cyber", "none"] = "cinematic"
    bgm_volume: float = Field(default=0.18, ge=0.0, le=0.6)
    transition: TransitionStyle = "fade"
    transition_duration: float = Field(default=0.65, ge=0.25, le=1.5)

    muse_provider: Literal["fal", "replicate"] = "fal"
    muse_api_key: Optional[str] = None
    muse_model_endpoint: Optional[str] = None


class DanceGenerateRequest(VeoOptions):
    title: str = "Người Mẫu AI Nhảy Bán Quần Áo"
    preset_id: str = "tt_shop_hallway_camisole"
    custom_character_prompt: str = ""
    outfit_prompt: str = ""  # Optional text description of the clothing being sold
    garment_category: Literal["upper_body", "dresses", "lower_body"] = "dresses"
    precomputed_model_path: str = ""  # Reuse already-dressed Virtual Try-On model across multiple songs!
    dance_style_id: str = "tiktok_shop_cute_sway"
    motion_mode: Literal[
        "wan22_realistic_dance",
        "viggle_motion_clone",
        "kling_fal_cloud",
        "multi_pose_ai",
        "single_photo_groove",
        "veo3_dance",
        "musepose_cloud",
    ] = "wan22_realistic_dance"
    camera_cut_mode: Literal[
        "locked_tiktok_static",
        "hypercut_1s_lookbook",
        "hypercut_beat_0_6s",
        "multicam_mv",
        "steady_full",
    ] = "locked_tiktok_static"
    target_fps: Literal[30, 60] = 60
    framing_mode: Literal["auto_preset", "three_quarter_thigh", "full_body_shoes"] = "auto_preset"
    stage_particles: Literal["none", "sparkles", "sakura", "lasers"] = "none"
    shop_tag_text: str = ""  # Optional subtle corner product/shop badge (empty = 100% clean canvas like the 7 TikTok refs)
    tiktok_format: Literal[
        "standard_dance",
        "beat_drop_transform",
        "split_50_50_compare",
        "tryon_set1_set2_haul",
    ] = "standard_dance"
    conversion_pill_style: Literal[
        "none",
        "pain_point_yellow",
        "meme_vs_check",
        "comic_set_sparkle",
    ] = "none"
    model_size_badge: str = ""  # VD: Mẫu 1m60 - 47kg (Mặc Size S) • Sẵn giỏ hàng 🛒
    hook_headline_vi: str = ""  # VD: Che bắp tay • Mỡ lưng • Tôn vòng eo đỉnh ✨
    shop_safe_audio: bool = True  # Micro-pitch audio shield so attaching TikTok Shop yellow basket avoids music mute
    driving_dance_url: str = ""  # Optional TikTok/Shorts video URL whose exact dance moves will be cloned!
    song_banner_text: str = ""
    aspect_ratio: AspectRatioType = "9:16"
    builtin_beat_id: str = "vinahouse_136"
    music_url: str = ""  # Optional TikTok / YouTube / Bilibili music link!
    duration_seconds: float = Field(default=10.0, ge=5.0, le=45.0)
    beat_effects: bool = False
    require_real_motion: bool = False
    speed_mode: Literal["turbo", "quality"] = "turbo"
    seed: int = 2026

    hf_token: Optional[str] = None
    muse_api_key: Optional[str] = None
    muse_driving_video_url: Optional[str] = None


class TalkingAvatarRequest(VeoOptions):
    title: str = "Nữ MC AI Thuyết Minh"
    preset_id: str = "mc_news_studio"
    custom_avatar_prompt: str = ""
    script_text: str = "Xin chào mọi người! Chào mừng các bạn đã quay trở lại với kênh của mình. Hôm nay chúng ta sẽ cùng khám phá những điều thú vị nhất nhé!"
    voice_id: str = "vi-VN-HoaiMyNeural"
    aspect_ratio: AspectRatioType = "9:16"
    burn_subtitles: bool = True
    bgm_volume: float = Field(default=0.10, ge=0.0, le=0.4)
    seed: int = 2028
    cloud_mode: Literal["free_live", "veo3_talk", "musetalk_cloud"] = "free_live"
    api_key: Optional[str] = None


class CookingVlogRequest(VeoOptions):
    title: str = "Dậy Sớm Nấu Cơm Hộp Cho Chồng"
    preset_id: str = "kim_anh_lunchbox"
    dish_name: str = "Cơm trắng dẻo, canh bí đỏ cà rốt, gà áp chảo rắc tiêu đen, bắp cải luộc dưa leo cà chua bi"
    custom_cook_prompt: str = ""
    custom_steps_vi: str = ""  # Optional line-by-line custom cooking steps
    precomputed_cook_path: str = ""  # Optional KOC model portrait bridged from Dance Studio
    duration_seconds: float = Field(default=39.0, ge=20.0, le=95.0)
    aspect_ratio: AspectRatioType = "9:16"
    audio_mode: Literal["bgm_only", "voiceover_bgm", "vinahouse_bgm", "music_url"] = "voiceover_bgm"
    tiktok_vlog_style: Literal[
        "kim_anh_rec",
        "morning_5am_clock",
        "reverse_hook_tasting",
        "bento_labels_d42",
        "cottagecore_minivlog",
    ] = "kim_anh_rec"
    voice_id: str = "vi-VN-HoaiMyNeural"
    voiceover_script_vi: str = ""
    music_url: str = ""
    kitchen_asmr: bool = True  # Realistic action-matched kitchen Foley (sizzle, ladle pour, lid snap, zipper)
    burn_subtitles: bool = False
    ending_rec_overlay: bool = True
    cut_cadence: Literal["hyper_0_6s", "rapid_1_0s", "lively_1_8s", "classic_4_2s"] = "rapid_1_0s"
    target_fps: Literal[30, 60] = 60
    motion_engine: Literal["auto", "wan", "kling", "veo3"] = "auto"
    # A changed preset or rejected photo must not increase the confirmed cost.
    veo_clip_limit: Optional[int] = Field(default=None, ge=1)
    require_real_motion: bool = False
    speed_mode: Literal["turbo", "quality"] = "turbo"
    seed: int = 2029

    hf_token: Optional[str] = None
    muse_api_key: Optional[str] = None


class HyperCutPlanRequest(BaseModel):
    domain: Literal["cooking", "fashion", "lifestyle", "custom"] = "cooking"
    duration_seconds: float = Field(default=30.0, ge=6.0, le=120.0)
    cut_cadence: Literal["hyper_0_6s", "rapid_1_0s", "lively_1_8s", "classic_4_2s"] = "rapid_1_0s"
    character_desc: str = ""
    topic_vi: str = ""
    seed: int = 2030


class StudioJobStatus(BaseModel):
    job_id: str
    kind: Literal["story", "dance", "stitch", "talking", "cooking"]
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = 0
    step: str = "init"
    message: str = ""
    title: str = ""
    error: Optional[str] = None
    output_video_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    saved_disk_path: Optional[str] = None
    dressed_model_path: Optional[str] = None
    preview_images: list[str] = Field(default_factory=list)
    scenes: list[ScenePlan] = Field(default_factory=list)
    srt_url: Optional[str] = None
    bpm_detected: Optional[float] = None
    shop_caption_pack: Optional[dict] = None
    is_real_motion: bool = True
    motion_engine_used: str = ""
    motion_warning: Optional[str] = None
