from __future__ import annotations

import asyncio
from pathlib import Path
import time
from typing import Literal, Optional
import uuid

import edge_tts
import numpy as np
from pydantic import BaseModel, Field
import soundfile as sf

from .config import SUBTITLE_THEMES, SUBTITLE_THEME_MAP, SUPPORTED_VOICES, WORKSPACE_DIR, ensure_ffmpeg, resolve_edge_voice_preset
from .downloader import download_universal_media
from .dubber import _compute_segment_prosody, _master_voice_audio, _prepare_expressive_tts_text
from .media_utils import ffmpeg_has_encoder, get_media_info, run_cmd, run_ffmpeg_with_progress
from .storage_manager import save_to_output_folder
from .tts_studio import _fmt_srt_ts, _pick_gender_voice, _synth_bgm_block
from .vocal_separator import _stft_separate_block

NARRATOR_DIR = WORKSPACE_DIR / "narrator_jobs"
NARRATOR_DIR.mkdir(parents=True, exist_ok=True)
SAMPLE_RATE = 44100
MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


class VideoNarrateRequest(BaseModel):
    title: str = "Video Thuyết Minh & Phụ Đề AI"
    video_url: str = ""
    script_text: str
    lang: str = "vi"
    voice_id: str = "vi-VN-HoaiMyNeural"
    dialogue_mode: bool = False
    rate_pct: int = Field(default=0, ge=-35, le=55)
    pitch_hz: int = Field(default=0, ge=-20, le=20)

    # Smart Video <-> Voice Duration Alignment
    fit_mode: Literal["auto_fit_video", "auto_fit_voice", "keep_video_at_offset"] = "auto_fit_video"
    start_offset_sec: float = Field(default=0.3, ge=0.0, le=600.0)

    # Subtitle Burn-In & Alignment Options
    burn_subtitles: bool = True
    sub_theme: str = "tiktok_yellow"
    sub_position: Literal["bottom", "lower_third", "center"] = "lower_third"
    sub_font_size: int = Field(default=24, ge=14, le=46)
    sub_margin_v_pct: int = Field(default=14, ge=4, le=48)

    # Audio & Visual Styling (including Original Voice Stripping & Anti-Copyright!)
    orig_audio_mode: Literal[
        "duck",
        "strip_vocal_keep_bgm",
        "mute_orig",
        "bgm_warm",
        "bgm_cinematic",
        "bgm_upbeat",
    ] = "strip_vocal_keep_bgm"
    anti_copyright_shield: bool = True
    orig_duck_vol: float = Field(default=0.16, ge=0.0, le=1.0)
    voice_vol: float = Field(default=1.15, ge=0.5, le=2.0)
    aspect_mode: Literal[
        "original",
        "9:16_blur",
        "9:16_crop",
        "9:16_stretch",
        "16:9_blur",
        "16:9_yt_inset",
        "1:1_blur",
        "4:5_blur",
        "2:3_blur",
        "21:9_blur",
    ] = "original"
    color_preset: str = "none"


class VideoNarrateStatus(BaseModel):
    nar_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = 0
    message: str = ""
    title: str = ""
    duration: float = 0.0
    phrase_count: int = 0
    output_url: Optional[str] = None
    download_url: Optional[str] = None
    srt_url: Optional[str] = None
    saved_disk_path: Optional[str] = None
    error: Optional[str] = None


def _split_into_short_sub_phrases(raw_text: str, lang: str, primary_voice: str, dialogue_mode: bool) -> list[tuple[str, str]]:
    """
    Split user script into punchy, readable 1–2 line subtitle phrases (<= 68 Latin chars / <= 28 CJK chars)
    so subtitles look clean, centered, and perfectly timed inside the video!
    """
    import re

    is_cjk = lang in ("zh", "ja", "ko")
    max_len = 28 if is_cjk else 68
    female_v = _pick_gender_voice(lang, "female", primary_voice)
    male_v = _pick_gender_voice(lang, "male", primary_voice)
    role_re = re.compile(r"^\s*\[?(nữ|nu|female|girl|mc|nam|male|boy)\]?\s*[:\-]\s*(.+)$", re.IGNORECASE)

    phrases: list[tuple[str, str]] = []
    lines = [ln.strip() for ln in re.split(r"\r?\n+", raw_text or "") if ln.strip() and not re.match(r"^\d+$", ln.strip()) and "-->" not in ln]

    for l_idx, line in enumerate(lines):
        cur_v = primary_voice
        m = role_re.match(line)
        if m:
            tag = m.group(1).lower()
            line = m.group(2).strip()
            cur_v = male_v if tag in ("nam", "male", "boy") else female_v
        elif dialogue_mode:
            cur_v = female_v if l_idx % 2 == 0 else male_v

        # Split at sentence & clause punctuation for crisp subtitle pacing
        clauses = re.split(r"(?<=[\.\!\?。！？；;])\s+|(?<=[:，,])\s+", line)
        buf = ""
        for cl in clauses:
            cl = cl.strip()
            if not cl:
                continue
            if len(buf) + len(cl) + 1 <= max_len:
                buf = f"{buf} {cl}".strip() if buf else cl
            else:
                if buf:
                    phrases.append((cur_v, buf))
                while len(cl) > max_len:
                    cut = cl.rfind(" ", 0, max_len) if not is_cjk else max_len
                    if cut < 15:
                        cut = max_len
                    phrases.append((cur_v, cl[:cut].strip()))
                    cl = cl[cut:].strip()
                buf = cl
        if buf:
            phrases.append((cur_v, buf))

    return phrases


def _fmt_ass_ts(sec: float) -> str:
    sec = max(0.0, sec)
    cs = int(round((sec - int(sec)) * 100))
    tot = int(sec)
    if cs >= 100:
        cs -= 100
        tot += 1
    h, rem = divmod(tot, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass(txt: str) -> str:
    return txt.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _build_color_filter_expr(preset: str) -> str:
    mapping = {
        "bw_classic": "hue=s=0,eq=contrast=1.08:brightness=0.01",
        "bw_noir": "hue=s=0,eq=contrast=1.32:brightness=-0.03",
        "sepia_vintage": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
        "vivid": "eq=saturation=1.26:contrast=1.08:brightness=0.01",
        "warm_film": "eq=saturation=1.12:contrast=1.05,colorbalance=rs=0.08:gs=0.02:bs=-0.07",
        "cool_cinema": "eq=saturation=1.12:contrast=1.08,colorbalance=rs=-0.06:bs=0.09",
        "pastel_kr": "eq=saturation=0.94:contrast=0.97:brightness=0.04,colorbalance=rh=0.04:bh=0.03",
        "cyberpunk": "eq=saturation=1.35:contrast=1.14,colorbalance=rm=0.08:bm=0.12:gm=-0.05",
        "retro_90s": "eq=saturation=0.82:contrast=0.94:gamma=1.08,colorbalance=rs=0.05:gs=0.04:bs=-0.04",
        "sharpen_hd": "unsharp=5:5:1.0:5:5:0.0",
        "moody_dark": "eq=saturation=0.88:contrast=1.16:brightness=-0.06",
    }
    return mapping.get(preset, "")


def _write_narrator_ass(
    timed_items: list[tuple[float, float, str]],
    ass_path: Path,
    out_w: int,
    out_h: int,
    req: VideoNarrateRequest,
) -> Path:
    short_s = min(max(1, out_w), max(1, out_h))
    sc = 720.0 / short_s
    px, py = int(round(out_w * sc)), int(round(out_h * sc))

    font_px = int(round(req.sub_font_size * 1.95))
    font_name = "Arial Unicode MS" if MAC_UNICODE_FONT_FILE.exists() else "Arial"
    theme = SUBTITLE_THEME_MAP.get(req.sub_theme) or SUBTITLE_THEMES[0]

    if req.sub_position == "center":
        align = 5
        margin_v = 20
    elif req.sub_position == "lower_third":
        align = 2
        margin_v = int(py * max(0.10, min(0.45, req.sub_margin_v_pct / 100.0)))
    else:
        align = 2
        margin_v = int(py * max(0.04, min(0.35, req.sub_margin_v_pct / 100.0)))

    margin_lr = int(px * 0.06)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {px}
PlayResY: {py}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: NarSub,{font_name},{font_px},{theme["primary"]},&H0000FFFF,{theme["outline"]},{theme["back"]},-1,0,0,0,100,100,0,0,{theme["border_style"]},3.4,1.6,{align},{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [
        f"Dialogue: 0,{_fmt_ass_ts(s)},{_fmt_ass_ts(e)},NarSub,,0,0,0,,{_escape_ass(txt)}"
        for s, e, txt in timed_items
        if txt.strip()
    ]
    ass_path.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
    return ass_path


class VideoNarratorManager:
    def __init__(self) -> None:
        self.jobs: dict[str, VideoNarrateStatus] = {}
        self._load_existing()

    def _jdir(self, nar_id: str) -> Path:
        d = NARRATOR_DIR / nar_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(self, job: VideoNarrateStatus) -> None:
        (self._jdir(job.nar_id) / "nar.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing(self) -> None:
        for jf in sorted(NARRATOR_DIR.glob("*/nar.json"), reverse=True)[:25]:
            try:
                j = VideoNarrateStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                if j.status in ("queued", "running"):
                    j.status = "failed"
                    j.error = "Tiến trình bị gián đoạn khi khởi động lại máy chủ."
                self.jobs[j.nar_id] = j
            except Exception:
                continue

    def list_jobs(self) -> list[VideoNarrateStatus]:
        return sorted(self.jobs.values(), key=lambda x: x.nar_id, reverse=True)[:20]

    def get_job(self, nar_id: str) -> Optional[VideoNarrateStatus]:
        return self.jobs.get(nar_id)

    def start_job(self, req: VideoNarrateRequest, video_path: Optional[Path] = None) -> VideoNarrateStatus:
        if not (req.script_text or "").strip():
            raise ValueError("Hãy nhập nội dung kịch bản cần đọc và gắn phụ đề vào video!")
        if video_path is None and not (req.video_url or "").strip():
            raise ValueError("Hãy chọn video hoặc dán link video cần lồng nội dung đọc!")

        nar_id = f"nar-{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
        self._jdir(nar_id)
        job = VideoNarrateStatus(
            nar_id=nar_id,
            status="running",
            progress=3,
            message="Đang chuẩn bị video & phân nhịp nội dung thuyết minh...",
            title=(req.title or req.script_text[:38]).strip() or "Video Thuyết Minh AI",
        )
        self.jobs[nar_id] = job
        self._save(job)
        asyncio.create_task(self._run(nar_id, req, video_path))
        return job

    async def _run(self, nar_id: str, req: VideoNarrateRequest, video_path: Optional[Path]) -> None:
        job = self.jobs[nar_id]
        jdir = self._jdir(nar_id)
        clips_dir = jdir / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg, _ = ensure_ffmpeg()

        try:
            src_vid = video_path
            if src_vid is None:
                def _dl_cb(pct: int, msg: str) -> None:
                    job.progress = max(3, min(22, int(pct * 0.22)))
                    job.message = msg
                    self._save(job)

                dl_res = await asyncio.to_thread(download_universal_media, req.video_url.strip(), jdir, "1080p", "none", "", "", _dl_cb)
                src_vid = dl_res["file_path"]
                if req.title == "Video Thuyết Minh & Phụ Đề AI":
                    job.title = f"{dl_res['title'][:45]}_ThuyetMinh"

            assert src_vid is not None and src_vid.exists()
            minfo = await asyncio.to_thread(get_media_info, src_vid)
            orig_vid_dur = max(1.0, float(minfo["duration"] or 10.0))
            orig_w, orig_h = int(minfo["width"]), int(minfo["height"])
            has_orig_audio = bool(minfo["has_audio"])

            phrases = _split_into_short_sub_phrases(req.script_text, req.lang, req.voice_id, req.dialogue_mode)
            if not phrases:
                raise RuntimeError("Không tách được câu hợp lệ từ nội dung đã nhập.")
            job.phrase_count = len(phrases)

            rate_str = f"{req.rate_pct:+d}%"
            pitch_str = f"{req.pitch_hz:+d}Hz"
            sem = asyncio.Semaphore(8)
            done_c = 0
            wav_map: dict[int, Path] = {}

            async def _synth_one(idx: int, v_id: str, txt: str) -> None:
                nonlocal done_c
                mp3_p = clips_dir / f"p_{idx:04d}.mp3"
                wav_p = clips_dir / f"p_{idx:04d}.wav"
                exp_txt = _prepare_expressive_tts_text(txt, req.lang) or txt
                dyn_rate, dyn_pitch, dyn_vol, _ = _compute_segment_prosody(
                    text=exp_txt,
                    seg_idx=idx,
                    energy_ratio=1.0,
                    base_rate=req.rate_pct,
                    emotion_style="auto_expressive",
                )
                p_val = max(-20, min(20, int(dyn_pitch.replace("Hz", "")) + req.pitch_hz))
                final_pitch = f"{p_val:+d}Hz"
                async with sem:
                    for attempt in range(3):
                        try:
                            ev_voice, ev_rate, ev_pitch = resolve_edge_voice_preset(v_id, dyn_rate, final_pitch)
                            comm = edge_tts.Communicate(
                                text=exp_txt,
                                voice=ev_voice,
                                rate=ev_rate,
                                pitch=ev_pitch,
                                volume=dyn_vol,
                            )
                            await comm.save(str(mp3_p))
                            if mp3_p.exists() and mp3_p.stat().st_size > 100:
                                break
                        except Exception:
                            await asyncio.sleep(0.5 * (attempt + 1))
                    if mp3_p.exists() and mp3_p.stat().st_size > 100:
                        await asyncio.to_thread(
                            run_cmd,
                            [ffmpeg, "-y", "-i", str(mp3_p), "-ac", "2", "-ar", str(SAMPLE_RATE), "-acodec", "pcm_s16le", str(wav_p)],
                        )
                        raw_a, _ = await asyncio.to_thread(sf.read, str(wav_p), dtype="float32", always_2d=True)
                        mono_m = await asyncio.to_thread(_master_voice_audio, raw_a[:, 0])
                        stereo_m = np.column_stack([mono_m, mono_m])
                        await asyncio.to_thread(sf.write, str(wav_p), stereo_m, SAMPLE_RATE, subtype="PCM_16")
                        wav_map[idx] = wav_p
                done_c += 1
                job.progress = 22 + int(done_c * 38 / len(phrases))
                job.message = f"AI đang đọc nội dung ({done_c}/{len(phrases)} câu)..."
                self._save(job)

            await asyncio.gather(*(_synth_one(i, v, t) for i, (v, t) in enumerate(phrases)))

            job.progress = 62
            job.message = "Đang tự động căn chỉnh khớp thời lượng giọng đọc, phụ đề & khung hình..."
            self._save(job)

            def _build_aligned_audio_and_subs() -> tuple[Path, Path, Optional[Path], float, float, bool]:
                # Trim & measure all spoken phrases
                trimmed_clips: list[tuple[str, np.ndarray]] = []
                for idx, (_, txt) in enumerate(phrases):
                    wp = wav_map.get(idx)
                    if not wp or not wp.exists():
                        continue
                    arr, _ = sf.read(str(wp), dtype="float32", always_2d=True)
                    mono = np.max(np.abs(arr), axis=1)
                    act = np.where(mono > 0.004)[0]
                    if act.size > 0:
                        s0 = max(0, int(act[0]) - int(0.02 * SAMPLE_RATE))
                        s1 = min(arr.shape[0], int(act[-1]) + int(0.03 * SAMPLE_RATE))
                        arr = arr[s0:s1]
                    if arr.shape[0] > 0:
                        trimmed_clips.append((txt, arr))

                if not trimmed_clips:
                    raise RuntimeError("Không tạo được âm thanh giọng đọc.")

                raw_voice_sec = sum(c.shape[0] for _, c in trimmed_clips) / float(SAMPLE_RATE)
                n_gaps = max(1, len(trimmed_clips) - 1)
                default_gap = 0.22
                natural_total_nar = raw_voice_sec + n_gaps * default_gap + 0.70

                video_speed = 1.0
                loop_video = False
                pause_sec = default_gap
                lead_offset = 0.30

                if req.fit_mode == "auto_fit_video":
                    target_out_dur = max(2.0, natural_total_nar)
                    ratio = target_out_dur / orig_vid_dur
                    if 0.55 <= ratio <= 1.65:
                        # Smoothly stretch/speed video to match narration 1:1!
                        video_speed = orig_vid_dur / target_out_dur
                    elif ratio > 1.65:
                        # Narration is much longer than clip -> loop video seamlessly!
                        loop_video = True
                    else:
                        # Video is much longer -> trim/fit cleanly to narration + 1.0s tail
                        target_out_dur = natural_total_nar + 0.6
                elif req.fit_mode == "auto_fit_voice":
                    target_out_dur = orig_vid_dur
                    usable_window = max(1.0, orig_vid_dur - 0.7)
                    if raw_voice_sec > usable_window * 1.04:
                        # Speed up voice clips proportionally up to 1.55x so they fit inside video!
                        sp_f = min(1.55, raw_voice_sec / usable_window)
                        stretched_list: list[tuple[str, np.ndarray]] = []
                        for k_i, (txt, arr) in enumerate(trimmed_clips):
                            tmp_in = clips_dir / f"st_in_{k_i}.wav"
                            tmp_out = clips_dir / f"st_out_{k_i}.wav"
                            sf.write(str(tmp_in), arr, SAMPLE_RATE, subtype="PCM_16")
                            run_cmd([ffmpeg, "-y", "-i", str(tmp_in), "-af", f"atempo={sp_f:.4f}", str(tmp_out)])
                            s_arr, _ = sf.read(str(tmp_out), dtype="float32", always_2d=True)
                            stretched_list.append((txt, s_arr))
                        trimmed_clips = stretched_list
                        raw_voice_sec = sum(c.shape[0] for _, c in trimmed_clips) / float(SAMPLE_RATE)
                        pause_sec = 0.12
                        target_out_dur = max(orig_vid_dur, raw_voice_sec + n_gaps * pause_sec + 0.5)
                    else:
                        # Distribute natural pauses evenly so narration spans nicely across the video!
                        extra_room = max(0.0, usable_window - raw_voice_sec)
                        pause_sec = min(1.15, max(0.18, extra_room / (n_gaps + 1)))
                else:  # keep_video_at_offset
                    lead_offset = req.start_offset_sec
                    target_out_dur = max(orig_vid_dur, lead_offset + natural_total_nar)
                    if target_out_dur > orig_vid_dur * 1.05:
                        loop_video = True

                total_frames = int(round(target_out_dur * SAMPLE_RATE))
                voice_stereo = np.zeros((total_frames, 2), dtype=np.float32)
                timed_subs: list[tuple[float, float, str]] = []
                srt_lines: list[str] = []

                cur_f = int(round(lead_offset * SAMPLE_RATE))
                gap_f = int(round(pause_sec * SAMPLE_RATE))

                for s_i, (txt, arr) in enumerate(trimmed_clips, start=1):
                    end_f = min(total_frames, cur_f + arr.shape[0])
                    if end_f <= cur_f:
                        break
                    voice_stereo[cur_f:end_f] += arr[: end_f - cur_f] * float(req.voice_vol)
                    ts_0 = cur_f / float(SAMPLE_RATE)
                    ts_1 = end_f / float(SAMPLE_RATE)
                    timed_subs.append((ts_0, ts_1, txt))
                    srt_lines.append(f"{s_i}\n{_fmt_srt_ts(ts_0)} --> {_fmt_srt_ts(ts_1)}\n{txt}\n")
                    cur_f = end_f + gap_f

                # Mix background audio (ducked original video audio OR synthetic BGM OR clean voice)
                bg_stereo = np.zeros((total_frames, 2), dtype=np.float32)
                if req.orig_audio_mode in ("duck", "strip_vocal_keep_bgm") and has_orig_audio:
                    orig_a_wav = jdir / "orig_44k.wav"
                    spd_af = f",atempo={max(0.5, min(2.0, video_speed)):.4f}" if abs(video_speed - 1.0) > 0.02 else ""
                    lp_args = ["-stream_loop", "-1"] if loop_video else []
                    run_cmd([
                        ffmpeg, "-y", *lp_args, "-i", str(src_vid), "-t", f"{target_out_dur:.3f}",
                        "-vn", "-af", f"aresample={SAMPLE_RATE}{spd_af}", "-ac", "2", "-acodec", "pcm_s16le", str(orig_a_wav),
                    ])
                    oa, _ = sf.read(str(orig_a_wav), dtype="float32", always_2d=True)
                    if req.orig_audio_mode == "strip_vocal_keep_bgm":
                        oa, _ = _stft_separate_block(oa, SAMPLE_RATE)
                    use_n = min(total_frames, oa.shape[0])
                    base_idle = 0.65 if req.orig_audio_mode == "strip_vocal_keep_bgm" else 0.78
                    duck_lv = max(float(req.orig_duck_vol), 0.28) if req.orig_audio_mode == "strip_vocal_keep_bgm" else float(req.orig_duck_vol)
                    gain_env = np.full(use_n, base_idle, dtype=np.float32)
                    for ts_0, ts_1, _ in timed_subs:
                        i0 = max(0, int((ts_0 - 0.12) * SAMPLE_RATE))
                        i1 = min(use_n, int((ts_1 + 0.18) * SAMPLE_RATE))
                        gain_env[i0:i1] = duck_lv
                    sm = int(0.15 * SAMPLE_RATE)
                    if use_n > sm > 4:
                        win = np.hanning(sm).astype(np.float32)
                        win /= win.sum()
                        gain_env = np.convolve(np.pad(gain_env, (sm // 2, sm - 1 - sm // 2), mode="edge"), win, mode="valid")[:use_n]
                    bg_stereo[:use_n] = oa[:use_n] * gain_env[:, None]
                elif req.orig_audio_mode.startswith("bgm_"):
                    style_tag = req.orig_audio_mode.replace("bgm_", "")
                    bg_stereo = _synth_bgm_block(total_frames, 0, style_tag) * 0.18

                mixed = np.clip(bg_stereo + voice_stereo, -0.98, 0.98)
                master_wav = jdir / "narrated_master.wav"
                sf.write(str(master_wav), mixed, SAMPLE_RATE, subtype="PCM_16")

                srt_path = jdir / "narrated.srt"
                srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

                nar_dims = {
                    "9:16_blur": (1080, 1920),
                    "9:16_crop": (1080, 1920),
                    "9:16_stretch": (1080, 1920),
                    "16:9_blur": (1920, 1080),
                    "16:9_yt_inset": (1920, 1080),
                    "1:1_blur": (1080, 1080),
                    "4:5_blur": (1080, 1350),
                    "2:3_blur": (1080, 1620),
                    "21:9_blur": (1920, 822),
                }
                out_w, out_h = nar_dims.get(req.aspect_mode, (orig_w, orig_h))
                ass_path: Optional[Path] = None
                if req.burn_subtitles:
                    ass_path = _write_narrator_ass(timed_subs, jdir / "narrated.ass", out_w, out_h, req)

                return master_wav, srt_path, ass_path, target_out_dur, video_speed, loop_video

            master_wav, srt_path, ass_path, target_out_dur, video_speed, loop_video = await asyncio.to_thread(_build_aligned_audio_and_subs)

            # Build FFmpeg visual filter chain (Speed Alignment + Aspect Ratio + Color Preset + Burned-in Subtitles)
            fc_parts: list[str] = []
            v_cur = "[0:v]"
            if abs(video_speed - 1.0) > 0.02:
                pts = 1.0 / video_speed
                fc_parts.append(f"{v_cur}setpts={pts:.5f}*PTS[vspd]")
                v_cur = "[vspd]"

            nar_dims_map = {
                "9:16_blur": (1080, 1920),
                "16:9_blur": (1920, 1080),
                "1:1_blur": (1080, 1080),
                "4:5_blur": (1080, 1350),
                "2:3_blur": (1080, 1620),
                "21:9_blur": (1920, 822),
            }
            if req.aspect_mode == "9:16_crop":
                fc_parts.append(f"{v_cur}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[vref]")
                v_cur = "[vref]"
            elif req.aspect_mode == "9:16_stretch":
                fc_parts.append(f"{v_cur}scale=1080:1920,setsar=1[vref]")
                v_cur = "[vref]"
            elif req.aspect_mode == "16:9_yt_inset":
                tw, th, vw, vh = 1920, 1080, 1536, 864
                fc_parts.append(
                    f"{v_cur}split[va][vb];"
                    f"[va]scale=160:90:force_original_aspect_ratio=increase,crop=160:90,boxblur=6:2,"
                    f"scale={tw}:{th}:flags=bilinear,eq=brightness=-0.16:saturation=1.22,"
                    f"drawbox=x={(tw - vw)//2 + 8}:y={(th - vh)//2 + 10}:w={vw}:h={vh}:color=0x000000@0.55:t=fill[vbg];"
                    f"[vb]scale={vw}:{vh}:force_original_aspect_ratio=decrease,"
                    f"pad={vw}:{vh}:(ow-iw)/2:(oh-ih)/2:black,"
                    f"drawbox=x=0:y=0:w=iw:h=ih:color=0xfacc5c@0.92:t=3[vfg];"
                    f"[vbg][vfg]overlay=(W-w)/2:(H-h)/2[vref]"
                )
                v_cur = "[vref]"
            elif req.aspect_mode in nar_dims_map:
                tw, th = nar_dims_map[req.aspect_mode]
                bg_w, bg_h = max(64, (tw // 12) // 2 * 2), max(64, (th // 12) // 2 * 2)
                fc_parts.append(
                    f"{v_cur}split[va][vb];"
                    f"[va]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,crop={bg_w}:{bg_h},boxblur=4:2,"
                    f"scale={tw}:{th}:flags=bilinear,eq=brightness=-0.10[vbg];"
                    f"[vb]scale={tw}:{th}:force_original_aspect_ratio=decrease[vfg];"
                    f"[vbg][vfg]overlay=(W-w)/2:(H-h)/2[vref]"
                )
                v_cur = "[vref]"

            col_expr = _build_color_filter_expr(req.color_preset)
            if col_expr:
                fc_parts.append(f"{v_cur}{col_expr}[vcol]")
                v_cur = "[vcol]"

            if ass_path is not None:
                ass_expr = (
                    f"ass={ass_path.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
                    if MAC_UNICODE_FONT_FILE.exists()
                    else f"ass={ass_path.name}"
                )
                fc_parts.append(f"{v_cur}{ass_expr}[vsub]")
                v_cur = "[vsub]"

            fc_parts.append(f"{v_cur}scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p[vout]")

            out_mp4 = jdir / "narrated.mp4"
            enc = "h264_videotoolbox" if ffmpeg_has_encoder("h264_videotoolbox") else "libx264"
            loop_in = ["-stream_loop", "-1"] if loop_video else []

            cmd = [
                ffmpeg, "-y", "-threads", "0",
                *loop_in, "-i", str(src_vid),
                "-i", str(master_wav),
                "-filter_complex", ";".join(fc_parts),
                "-map", "[vout]", "-map", "1:a:0",
                "-map_metadata", "-1",
                "-t", f"{target_out_dur:.3f}",
                "-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
            ]
            if enc == "h264_videotoolbox":
                cmd += ["-realtime", "false", "-allow_sw", "1", "-q:v", "72"]
            else:
                cmd += ["-preset", "veryfast", "-crf", "19"]
            cmd += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_mp4)]

            def _enc_prog(pct: int, msg: str) -> None:
                job.progress = 68 + int(pct * 31 / 100)
                job.message = msg
                self._save(job)

            await asyncio.to_thread(
                run_ffmpeg_with_progress, cmd, target_out_dur, _enc_prog, str(jdir), "Đang xuất Video đọc + Sub khớp"
            )

            saved_mp4 = await asyncio.to_thread(save_to_output_folder, out_mp4, "translated", job.title)
            await asyncio.to_thread(save_to_output_folder, srt_path, "translated", job.title)

            ts_q = int(time.time())
            job.duration = round(target_out_dur, 2)
            job.output_url = f"/api/narrator/{nar_id}/file/narrated.mp4?v={ts_q}"
            job.download_url = f"/api/narrator/{nar_id}/file/narrated.mp4?download=true"
            job.srt_url = f"/api/narrator/{nar_id}/file/narrated.srt?download=true"
            job.saved_disk_path = str(saved_mp4)
            job.status = "completed"
            job.progress = 100
            job.message = f"100% — Đã xuất Video đọc nội dung + gắn Sub căn khớp ({job.duration}s): {saved_mp4.name}"
            self._save(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            self._save(job)


narrator_manager = VideoNarratorManager()
