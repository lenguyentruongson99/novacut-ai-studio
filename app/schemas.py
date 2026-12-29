from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


OutputMode = Literal["dub_and_sub", "dub_only", "sub_only", "frame_only"]
TranslationEngine = Literal["auto", "free", "gemini", "openai", "deepseek"]
VoiceModeType = Literal["single", "auto_gender", "alternating"]
TargetAspectType = Literal[
    "original",
    "9:16_blur",
    "9:16_crop",
    "9:16_stretch",
    "16:9_blur",
    "16:9_yt_inset",
    "1:1_blur",
    "4:5_blur",
    "2:3_blur",
    "4:3_blur",
    "21:9_blur",
]

ViralFramePresetType = Literal[
    "none",
    "dethitiengduc_tiktok",
    "dethitiengduc_cream",
    "dethitiengduc_festive",
    "dethitiengduc_yt",
    "yt_review_2color",
    "yt_cinema_gold",
    "yt_breaking_red",
    "yt_neon_cyber",
    "fb_reels_meme",
    "fb_white_clean",
    "fb_navy_gold",
    "fb_feed_4_5",
    "tiktok_news_60s",
    "tiktok_hanoinews",
    "tiktok_trending_glow",
    "tiktok_luxury_dark",
]

FrameFontFamilyType = Literal[
    "modern_bold",
    "heavy_meme",
    "rounded_edtech",
    "impact_news",
    "cinema_serif",
    "luxury_roman",
    "comic_hand",
    "tech_futura",
    "italic_drama",
    "typewriter_retro",
]

FrameBgStyleType = Literal[
    "preset_default",
    "solid_color",
    "gradient_2color",
    "doodle_pattern",
    "motion_blur",
    "german_tricolor",
]

SubAnimationModeType = Literal[
    "auto_theme",
    "static_clean",
    "karaoke_word_pop",
    "karaoke_sweep",
]

YtReupModeType = Literal[
    "off",
    "shield_keep_sync",
    "full_fair_use_review",
]

YtBgmMoodType = Literal[
    "suspense_thriller",
    "emotional_drama",
    "mystery_scifi",
    "light_comedy",
    "mute_bgm",
]

CornerLogoBlurType = Literal[
    "none",
    "top_right",
    "top_left",
    "both_top",
]


class SegmentItem(BaseModel):
    id: int
    start: float
    end: float
    dub_start: Optional[float] = None
    dub_end: Optional[float] = None
    orig_text: str
    vi_text: str = ""
    extra_translations: dict[str, str] = Field(default_factory=dict)
    speaker_gender: Optional[Literal["female", "male"]] = None
    voice_override: Optional[str] = None
    emotion_override: Optional[Literal["auto", "angry", "sad", "excited", "whisper", "dramatic"]] = None
    speed_factor: float = 1.0


class SubtitleTrackInfo(BaseModel):
    lang: str
    label: str
    srt_url: str
    vtt_url: str


class DubbedVariantInfo(BaseModel):
    lang: str
    label: str
    voice_id: str = ""
    video_url: str
    audio_url: str
    srt_url: str
    vtt_url: str
    saved_disk_path: str = ""


class SocialPostPack(BaseModel):
    summary: str = ""
    titles: list[str] = Field(default_factory=list)
    hashtags: str = ""


class JobOptions(BaseModel):
    output_mode: OutputMode = "dub_and_sub"
    source_lang: str = "auto"
    target_lang: str = "vi"
    extra_sub_langs: list[str] = Field(default_factory=list)
    multi_dub_all_langs: bool = False
    whisper_model: str = "large-v3-turbo"
    prefer_bilibili_cc: bool = True
    ocr_hardsub_mode: Literal["auto", "prefer_ocr", "whisper_only"] = "auto"
    custom_srt_text: str = ""

    # Translation options
    translation_engine: TranslationEngine = "auto"
    api_key: Optional[str] = Field(default=None, exclude=True, repr=False)
    api_model: Optional[str] = None
    api_base_url: Optional[str] = None
    translation_style: str = "Tự nhiên, truyền cảm, đúng ngữ cảnh người nói để lồng tiếng và làm phụ đề"
    custom_glossary: str = ""

    # Dubbing, Expressive Prosody, Singing Mode, Multi-Speaker & Vocal Isolation options
    tts_engine: Literal["expressive_neural", "gemini_tts", "openai_tts"] = "expressive_neural"
    singing_mode: Literal["auto", "always_sing", "speech_only"] = "speech_only"
    emotion_style: Literal[
        "auto_expressive",
        "storytelling_warm",
        "energetic_viral",
        "dramatic_cinema",
        "calm_documentary",
    ] = "auto_expressive"
    voice_id: str = "vi-VN-HoaiMyNeural"
    voice_mode: VoiceModeType = "single"
    vocal_isolation: bool = False  # DSP Mid-Side vocal suppression to keep BGM/SFX clean
    base_speech_rate: int = Field(default=0, ge=-25, le=40)
    max_auto_speed: float = Field(default=1.24, ge=1.0, le=1.85)
    orig_duck_volume: float = Field(default=0.14, ge=0.0, le=1.0)
    orig_idle_volume: float = Field(default=0.90, ge=0.0, le=1.2)
    dub_volume: float = Field(default=1.10, ge=0.5, le=2.0)

    # Subtitle & Anti-Hardsub / Social Reup options
    bilingual_sub: bool = False
    sub_theme: str = "classic_white"
    sub_animation_mode: SubAnimationModeType = "auto_theme"
    sub_highlight_color: str = "#FF3DC8"
    sub_uppercase: bool = False
    sub_font_size: int = Field(default=22, ge=14, le=46)
    sub_position: Literal["bottom", "middle_low"] = "bottom"
    blur_original_sub: bool = False
    blur_sub_height_pct: int = Field(default=16, ge=8, le=30)

    # Video Reframe, Viral Frame Templates (YT / FB / TikTok) & Anti-Copyright Shield options
    target_aspect: TargetAspectType = "original"
    viral_frame_preset: ViralFramePresetType = "none"
    frame_top_text: str = ""
    frame_bottom_text: str = ""
    frame_badge_text: str = ""
    frame_bar_color: str = "#C93333"
    frame_accent_color: str = "#F5D033"
    frame_text_color: str = ""
    frame_border_color: str = "#F5D033"
    frame_font_family: FrameFontFamilyType = "modern_bold"
    frame_bg_style: FrameBgStyleType = "preset_default"
    frame_bar_size_pct: int = Field(default=0, ge=0, le=34)
    frame_font_scale_pct: int = Field(default=100, ge=65, le=155)
    frame_stroke_px: int = Field(default=-1, ge=-1, le=10)
    frame_border_px: int = Field(default=-1, ge=-1, le=14)
    scrolling_ticker_text: str = ""
    anti_copyright_shield: bool = False
    yt_reup_mode: YtReupModeType = "off"
    yt_bgm_mood: YtBgmMoodType = "suspense_thriller"
    blur_corner_logo: CornerLogoBlurType = "none"
    watermark_text: str = ""
    mirror_flip: bool = False
    vertical_flip: bool = False
    rotate_deg: Literal[0, 90, 180, 270] = 0
    logo_path: str = ""
    logo_position: Literal["custom_xy", "top_right", "top_left", "bottom_right", "bottom_left", "center"] = "top_right"
    logo_x: float = Field(default=0.80, ge=0.0, le=0.98)
    logo_y: float = Field(default=0.04, ge=0.0, le=0.98)
    logo_scale_pct: int = Field(default=15, ge=3, le=60)
    logo_opacity: float = Field(default=0.92, ge=0.1, le=1.0)
    color_boost: bool = False
    reuse_existing_audio_only_visual: bool = False
    fast_frame_only_no_sub: bool = False


class RerenderRequest(BaseModel):
    segments: list[SegmentItem]
    options: JobOptions


class UrlJobRequest(BaseModel):
    url: str
    options: JobOptions = JobOptions()


class BatchUrlJobRequest(BaseModel):
    urls: list[str]
    options: JobOptions = JobOptions()


DownloadQualityType = Literal["best_4k", "1080p", "720p", "480p", "mp3_320", "wav_lossless"]
CookieBrowserType = Literal["none", "coccoc", "cookies_file", "chrome", "safari", "brave", "edge", "firefox"]


class ProbeUrlRequest(BaseModel):
    url: str
    cookies_browser: CookieBrowserType = "none"


class ProbeUrlResponse(BaseModel):
    url: str
    platform: str
    title: str
    uploader: str = ""
    duration: float = 0.0
    thumbnail: str = ""
    available_heights: list[int] = Field(default_factory=list)
    is_direct_web_stream: bool = False


class DirectDownloadRequest(BaseModel):
    urls: list[str]
    quality: DownloadQualityType = "best_4k"
    cookies_browser: CookieBrowserType = "none"
    clip_start: str = ""
    clip_end: str = ""
    remove_watermark: bool = True


class DownloadItemStatus(BaseModel):
    dl_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = 0
    message: str = ""
    url: str
    platform: str = ""
    title: str = ""
    thumbnail: str = ""
    duration: float = 0.0
    resolution_label: str = ""
    file_size_mb: float = 0.0
    is_audio_only: bool = False
    media_filename: str = ""
    download_url: Optional[str] = None
    stream_url: Optional[str] = None
    saved_disk_path: Optional[str] = None
    error: Optional[str] = None


class EraseRegion(BaseModel):
    id: str = ""
    x: float = Field(ge=0.0, le=0.99)  # Normalized [0..1]
    y: float = Field(ge=0.0, le=0.99)
    w: float = Field(ge=0.01, le=1.0)
    h: float = Field(ge=0.01, le=1.0)
    mode: Literal["blur", "mosaic", "delogo", "solid_bar"] = "blur"
    blur_strength: int = Field(default=22, ge=6, le=55)


class LogoLayerItem(BaseModel):
    id: str = ""
    logo_path: str = ""  # Server-side uploaded/vault logo or image path
    x: float = Field(default=0.80, ge=0.0, le=0.98)
    y: float = Field(default=0.04, ge=0.0, le=0.98)
    scale_pct: int = Field(default=15, ge=3, le=85)
    opacity: float = Field(default=0.94, ge=0.10, le=1.0)
    rotate_deg: int = Field(default=0, ge=-180, le=180)
    start_sec: float = Field(default=0.0, ge=0.0)
    end_sec: float = Field(default=0.0, ge=0.0)  # 0 = show full video duration


class VideoEditOptions(BaseModel):
    title: str = "Video Đã Chỉnh Sửa"
    trim_start: str = ""
    trim_end: str = ""
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    crop_top_pct: int = Field(default=0, ge=0, le=25)
    crop_bottom_pct: int = Field(default=0, ge=0, le=25)
    rotate: Literal[0, 90, 180, 270] = 0
    free_angle: float = Field(default=0.0, ge=-45.0, le=45.0)
    mirror_flip: bool = False
    vertical_flip: bool = False
    aspect_mode: Literal[
        "original",
        "16:9",
        "16:9_blur",
        "fb_watch_16_9",
        "9:16",
        "9:16_blur",
        "tiktok_9_16",
        "fb_reels_9_16",
        "1:1",
        "1:1_blur",
        "fb_square_1_1",
        "4:5",
        "fb_feed_4_5",
        "2:3",
        "fb_ad_2_3",
        "4:3",
        "3:4",
        "21:9",
        "custom",
    ] = "original"
    aspect_fit_mode: Literal["contain_frame", "crop_fill", "stretch_exact"] = "contain_frame"
    output_res: Literal["auto", "720p", "1080p", "1440p", "2160p"] = "auto"
    custom_width: int = Field(default=1920, ge=256, le=3840)
    custom_height: int = Field(default=1080, ge=256, le=3840)

    # Shrunk-Video / YouTube Surround Frame & Border Designer
    video_scale_pct: int = Field(default=100, ge=42, le=100)
    video_pos_mode: Literal["center", "top_bias", "bottom_bias", "left_focus", "right_focus"] = "center"
    frame_style: Literal[
        "ambient_blur",
        "yt_cinema_gold",
        "yt_modern_glass",
        "yt_news_studio",
        "yt_cyber_neon",
        "yt_warm_lounge",
        "split_3panel",
        "solid_dark",
        "custom_bg",
    ] = "ambient_blur"
    corner_radius: int = Field(default=0, ge=0, le=60)
    border_style: Literal["gold", "white_glass", "neon_cyan", "rose_pink", "silver", "none"] = "gold"
    shadow_strength: int = Field(default=75, ge=0, le=100)
    viral_frame_preset: ViralFramePresetType = "none"
    frame_top_text: str = ""
    frame_bottom_text: str = ""
    frame_badge_text: str = ""
    frame_bar_color: str = "#C93333"
    frame_accent_color: str = "#F5D033"
    frame_text_color: str = ""
    frame_border_color: str = "#F5D033"
    frame_font_family: FrameFontFamilyType = "modern_bold"
    frame_bg_style: FrameBgStyleType = "preset_default"
    frame_bar_size_pct: int = Field(default=0, ge=0, le=34)
    frame_font_scale_pct: int = Field(default=100, ge=65, le=155)
    frame_stroke_px: int = Field(default=-1, ge=-1, le=10)
    frame_border_px: int = Field(default=-1, ge=-1, le=14)
    scrolling_ticker_text: str = ""

    color_preset: str = "none"

    # Pro Fine-Grained Color Grading & Cinema FX
    brightness: float = Field(default=0.0, ge=-0.45, le=0.45)
    contrast: float = Field(default=1.0, ge=0.45, le=1.90)
    saturation: float = Field(default=1.0, ge=0.0, le=2.50)  # 0.0 = Pure Black & White!
    warmth: int = Field(default=0, ge=-50, le=50)             # <0 Cold Blue, >0 Golden Warm
    sharpness: int = Field(default=0, ge=0, le=100)
    vignette: bool = False
    fade_in_out: bool = False
    loudnorm: bool = False

    # Anti-Copyright Shield, Subtitle Orientation Lock, Vocal Removal & Viral Retention Boosters
    strip_orig_vocals: bool = False
    anti_copyright_shield: bool = False
    yt_reup_mode: YtReupModeType = "off"
    yt_bgm_mood: YtBgmMoodType = "suspense_thriller"
    blur_corner_logo: CornerLogoBlurType = "none"
    preserve_subtitles_on_transform: bool = True
    viral_progress_bar: bool = False

    # Custom Burned-in Subtitles / SRT inside Editor with Vertical Alignment & Karaoke Running Mode
    custom_srt_text: str = ""
    sub_theme: str = "fb_karaoke_pink"
    sub_animation_mode: SubAnimationModeType = "auto_theme"
    sub_highlight_color: str = "#FF3DC8"
    sub_uppercase: bool = False
    sub_font_size: int = Field(default=24, ge=14, le=48)
    sub_position_pct: int = Field(default=14, ge=4, le=48)

    # Blur / Mosaic / Watermark removal regions (up to 15 interactive regions!)
    erase_regions: list[EraseRegion] = Field(default_factory=list)

    # Multi-Logo draggable layers (add anywhere, move, resize, or delete!)
    logo_layers: list[LogoLayerItem] = Field(default_factory=list)

    # Legacy single-logo fields kept for seamless compatibility
    logo_position: Literal["custom_xy", "top_right", "top_left", "bottom_right", "bottom_left", "center", "cover_region_1"] = "top_right"
    logo_x: float = Field(default=0.80, ge=0.0, le=0.98)
    logo_y: float = Field(default=0.04, ge=0.0, le=0.98)
    logo_scale_pct: int = Field(default=15, ge=3, le=65)
    logo_opacity: float = Field(default=0.92, ge=0.10, le=1.0)
    brand_text: str = ""
    top_hook_banner: str = ""
    bottom_ticker_text: str = ""

    # Audio & Music replacement / mixing
    audio_mode: Literal["keep_orig", "replace_music", "mix_music", "mute"] = "keep_orig"
    orig_audio_vol: float = Field(default=1.0, ge=0.0, le=2.0)
    bgm_vol: float = Field(default=0.85, ge=0.0, le=2.0)
    bgm_offset_sec: float = Field(default=0.0, ge=0.0, le=3600.0)
    bgm_url: str = ""


class EditJobStatus(BaseModel):
    edit_id: str
    status: Literal["queued", "running", "completed", "failed", "canceled"]
    progress: int = 0
    message: str = ""
    title: str = ""
    source_video_path: Optional[str] = None
    output_url: Optional[str] = None
    download_url: Optional[str] = None
    saved_disk_path: Optional[str] = None
    error: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    step: str
    progress: int
    message: str
    title: str = ""
    source_url: Optional[str] = None
    duration: float = 0.0
    detected_language: str = ""
    error: Optional[str] = None
    options: JobOptions
    segments: list[SegmentItem] = []
    output_video_url: Optional[str] = None
    orig_video_url: Optional[str] = None
    saved_disk_path: Optional[str] = None
    srt_vi_url: Optional[str] = None
    srt_bilingual_url: Optional[str] = None
    subtitle_tracks: list[SubtitleTrackInfo] = Field(default_factory=list)
    dubbed_variants: dict[str, DubbedVariantInfo] = Field(default_factory=dict)
    social_pack: Optional[SocialPostPack] = None
