from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import subprocess
from typing import Callable, Optional

import edge_tts
import numpy as np
import soundfile as sf

from ..frame_designer import ass_font_name
from .config import BASE_DIR, ensure_ffmpeg, voice_for_lang_and_gender
from .hypercut_engine import render_lifelike_60fps_human_shot
from .schemas import ScenePlan, StoryVideoRequest
from .thumbnail_gen import generate_viral_thumbnail
from .video_engines import (
    _fit_cover,
    _resolve_hf_token,
    extract_last_frame,
    fetch_photorealistic_image,
    ffmpeg_has_videotoolbox,
    generate_muse_cloud_clip,
    generate_veo3_clip,
    render_cinematic_motion_clip,
    target_dimensions,
)

SAMPLE_RATE = 44100
MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


def _image_seed(prompt: str, default: int) -> int:
    locked = re.search(r"\bseed:\s*(\d+)", prompt, re.IGNORECASE)
    return int(locked.group(1)) if locked else default


def _probe_duration(media_path: Path) -> float:
    _, ffprobe = ensure_ffmpeg()
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(media_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        return 5.0
    data = json.loads(proc.stdout or "{}")
    return float(data.get("format", {}).get("duration") or 5.0)


async def _synth_narration_wav(text: str, voice_id: str, out_wav: Path) -> float:
    clean = (text or "").strip()
    if not clean:
        return 0.0
    from ..config import resolve_edge_voice_preset

    mp3_path = out_wav.with_suffix(".mp3")
    ev_v, ev_r, ev_p = resolve_edge_voice_preset(voice_id, "+3%", "+0Hz")
    for attempt in range(3):
        try:
            await edge_tts.Communicate(text=clean, voice=ev_v, rate=ev_r, pitch=ev_p).save(str(mp3_path))
            if mp3_path.exists() and mp3_path.stat().st_size > 100:
                break
        except Exception:
            await asyncio.sleep(0.5 * (attempt + 1))
    else:
        return 0.0

    ffmpeg, _ = ensure_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(mp3_path),
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-acodec",
            "pcm_s16le",
            str(out_wav),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    samples, _ = sf.read(str(out_wav), dtype="float32")
    active = np.where(np.abs(samples) > 0.004)[0]
    if active.size == 0:
        return 0.0
    pad = int(0.025 * SAMPLE_RATE)
    trimmed = samples[max(0, int(active[0]) - pad) : min(samples.size, int(active[-1]) + pad)]
    sf.write(str(out_wav), trimmed, SAMPLE_RATE, subtype="PCM_16")
    return trimmed.size / SAMPLE_RATE


def _normalize_clip_duration_and_res(
    in_mp4: Path,
    out_mp4: Path,
    target_dur: float,
    width: int,
    height: int,
    fps: int = 24,
) -> Path:
    """Conform any generated or uploaded video clip to exact resolution, FPS, and target duration cleanly."""
    ffmpeg, _ = ensure_ffmpeg()
    orig_dur = max(1.0 / fps, _probe_duration(in_mp4))
    pts_factor = target_dur / orig_dur

    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,"
        f"setpts={pts_factor:.5f}*(PTS-STARTPTS),"
        f"fps={fps},tpad=stop_mode=clone:stop_duration={target_dur:.3f},format=yuv420p"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(in_mp4),
        "-an",
        "-vf",
        vf,
        "-t",
        f"{target_dur:.3f}",
        "-c:v",
        enc,
    ]
    if enc == "h264_videotoolbox":
        cmd += ["-q:v", "70"]
    else:
        cmd += ["-preset", "veryfast", "-crf", "19"]
    cmd.append(str(out_mp4))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Lỗi chuẩn hoá cảnh video: {proc.stderr[-300:]}")
    return out_mp4


def _synthesize_ambient_bgm(total_samples: int, style: str) -> np.ndarray:
    """Generate warm stereo atmospheric cinema background score in pure NumPy."""
    if style == "none" or total_samples <= 0:
        return np.zeros((max(1, total_samples), 2), dtype=np.float32)

    t = np.arange(total_samples, dtype=np.float32) / SAMPLE_RATE
    if style == "cyber":
        chord_sets = [
            (110.0, 164.81, 220.0, 261.63),
            (87.31, 130.81, 174.61, 220.0),
            (98.0, 146.83, 196.0, 246.94),
            (82.41, 123.47, 164.81, 196.0),
        ]
    elif style == "warm":
        chord_sets = [
            (130.81, 164.81, 196.0, 246.94),
            (146.83, 174.61, 220.0, 261.63),
            (110.0, 164.81, 220.0, 261.63),
            (98.0, 146.83, 196.0, 246.94),
        ]
    else:  # cinematic
        chord_sets = [
            (110.0, 130.81, 164.81, 220.0),
            (87.31, 130.81, 174.61, 261.63),
            (130.81, 164.81, 196.0, 261.63),
            (98.0, 146.83, 196.0, 246.94),
        ]

    bar_sec = 4.0
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)
    bar_samples = int(bar_sec * SAMPLE_RATE)

    for idx, s0 in enumerate(range(0, total_samples, bar_samples)):
        s1 = min(total_samples, s0 + bar_samples)
        seg_t = t[s0:s1] - t[s0]
        freqs = chord_sets[idx % len(chord_sets)]
        env = np.maximum(0.0, np.sin(np.pi * np.linspace(0, 1, s1 - s0, dtype=np.float32))) ** 0.45
        pad_l = sum(0.22 * np.sin(2 * np.pi * f * seg_t + 0.1 * k) for k, f in enumerate(freqs))
        pad_r = sum(0.22 * np.sin(2 * np.pi * (f * 1.002) * seg_t + 0.4 * k) for k, f in enumerate(freqs))
        left[s0:s1] += (pad_l * env).astype(np.float32)
        right[s0:s1] += (pad_r * env).astype(np.float32)

    return np.column_stack([left, right])


def _write_story_srt_and_ass(
    timed_lines: list[tuple[float, float, str]],
    proj_dir: Path,
    width: int,
    height: int,
) -> tuple[Path, Path]:
    def _srt_t(sec: float) -> str:
        ms = int(round((sec - int(sec)) * 1000))
        ts = int(sec)
        if ms >= 1000:
            ms -= 1000
            ts += 1
        return f"{ts // 3600:02d}:{(ts % 3600) // 60:02d}:{ts % 60:02d},{ms:03d}"

    def _ass_t(sec: float) -> str:
        cs = int(round((sec - int(sec)) * 100))
        ts = int(sec)
        if cs >= 100:
            cs -= 100
            ts += 1
        return f"{ts // 3600}:{(ts % 3600) // 60:02d}:{ts % 60:02d}.{cs:02d}"

    srt_blocks = []
    for i, (s, e, txt) in enumerate(timed_lines, start=1):
        srt_blocks.append(f"{i}\n{_srt_t(s)} --> {_srt_t(e)}\n{txt}\n")
    srt_path = proj_dir / "story.srt"
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")

    short_side = min(width, height)
    scale = 720.0 / short_side
    px, py = int(round(width * scale)), int(round(height * scale))
    font_name = ass_font_name()

    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {px}
PlayResY: {py}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: StorySub,{font_name},36,&H00FFFFFF,&H0000FFFF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,2.6,1.2,2,50,50,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for s, e, txt in timed_lines:
        esc = txt.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
        esc = r"\N".join(esc.splitlines())
        ev.append(f"Dialogue: 0,{_ass_t(s)},{_ass_t(e)},StorySub,,0,0,0,,{esc}")
    ass_path = proj_dir / "story.ass"
    ass_path.write_text(ass_header + "\n".join(ev) + "\n", encoding="utf-8")
    return srt_path, ass_path


async def create_seamless_story_movie(
    req: StoryVideoRequest,
    proj_dir: Path,
    uploaded_clips: Optional[list[Path]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> dict:
    width, height = target_dimensions(req.aspect_ratio)
    scenes = req.scenes
    n_scenes = len(scenes)
    if n_scenes == 0:
        raise ValueError("Cần ít nhất 1 phân cảnh để tạo video.")
    if uploaded_clips is not None and (
        len(uploaded_clips) != n_scenes or any(not path.is_file() for path in uploaded_clips)
    ):
        raise ValueError("Mỗi phân cảnh cần có đúng một tệp video tải lên.")

    veo = req.veo_options() if req.video_engine == "veo3" and uploaded_clips is None else {}
    if veo and any(not scene.veo3_prompt.strip() for scene in scenes):
        raise ValueError("Nhập mô tả cho tất cả các cảnh trước khi tạo video Veo 3.1.")

    # Step 1: Synthesize expressive narration per scene so video clips match narration duration seamlessly
    if progress_cb:
        progress_cb(6, "Đang tạo giọng kể chuyện truyền cảm cho từng phân cảnh...")

    vo_wavs: list[Optional[Path]] = []
    scene_durs: list[float] = []
    is_hyper_rapid = n_scenes > 12 or min(float(s.duration_hint or 5.5) for s in scenes) <= 1.85
    td = 0.0 if is_hyper_rapid else (min(req.transition_duration, 1.2) if n_scenes > 1 else 0.0)
    story_fps = 60 if is_hyper_rapid else 24

    story_sem = asyncio.Semaphore(6)

    async def _synth_story_vo(idx: int, sc: ScenePlan) -> tuple[Optional[Path], float]:
        vo_path = proj_dir / f"vo_{idx + 1:02d}.wav"
        if sc.speaker_role == "male_lead":
            sc_voice = voice_for_lang_and_gender(req.narration_lang, "male")
        elif sc.speaker_role == "female_lead":
            sc_voice = voice_for_lang_and_gender(req.narration_lang, "female")
        else:
            sc_voice = req.voice_id
        async with story_sem:
            vo_dur = await _synth_narration_wav(sc.narration, sc_voice, vo_path)
        wp = vo_path if vo_dur > 0 else None
        if uploaded_clips:
            # The stitch form supplies a generic hint. Preserve each source's own
            # duration unless the requested narration needs more time.
            async with story_sem:
                original = await asyncio.to_thread(_probe_duration, uploaded_clips[idx])
            min_dur = max(1 / story_fps, original, vo_dur + td + 0.85 if vo_dur else 0.0)
        elif is_hyper_rapid:
            min_dur = max(0.50, float(sc.duration_hint or 1.0), vo_dur + 0.20 if vo_dur > 0 else 0.0)
        else:
            min_dur = max(sc.duration_hint, vo_dur + td + 0.85, 3.8)
        return wp, round(min_dur, 3)

    vo_pairs = await asyncio.gather(*(_synth_story_vo(idx, sc) for idx, sc in enumerate(scenes)))
    for wp, md in vo_pairs:
        vo_wavs.append(wp)
        scene_durs.append(md)
    td = min(td, min(scene_durs) / 2)

    # Step 2: Acquire or generate visual clips for every scene with continuity chaining
    conformed_clips: list[Path] = []
    preview_imgs: list[str] = []
    prev_last_frame: Optional[Path] = None

    # Pre-fetch photorealistic keyframes IN PARALLEL when using free_cinema mode
    if not uploaded_clips and req.video_engine == "free_cinema":
        from concurrent.futures import ThreadPoolExecutor
        from PIL import Image

        has_hf = bool(_resolve_hf_token(None))
        # Build domain-aware local 100% real-human asset bank for zero-wait 30-120 scene hyper-cut runs!
        cook_bank = (
            sorted((BASE_DIR / "static" / "realistic_hypercut").glob("seq_cook_*.jpg"))
            + sorted((BASE_DIR / "static" / "realistic_hypercut").glob("hc_cook_*.jpg"))
            + sorted((BASE_DIR / "static" / "realistic_cooking").rglob("*.jpg"))
        )
        fash_bank = (
            sorted((BASE_DIR / "static" / "realistic_hypercut").glob("seq_dance_*.jpg"))
            + sorted((BASE_DIR / "static" / "realistic_hypercut").glob("hc_fashion_*.jpg"))
            + sorted((BASE_DIR / "static" / "realistic_models").glob("*.jpg"))
        )
        life_bank = sorted((BASE_DIR / "static" / "realistic_hypercut").glob("*.jpg")) + fash_bank + cook_bank

        if progress_cb:
            progress_cb(18, f"AI đang chuẩn bị {n_scenes} khung hình người thật sắc nét ({story_fps}fps)...")

        if is_hyper_rapid and not has_hf and n_scenes >= 8 and life_bank:
            for i_sc, s_obj in enumerate(scenes):
                f_img = proj_dir / f"preview_{i_sc + 1:02d}.jpg"
                p_low = s_obj.veo3_prompt.lower()
                if any(w in p_low for w in ("kitchen", "cook", "rice", "soup", "skillet", "chop", "bento", "lunch")):
                    bank = cook_bank or life_bank
                elif any(w in p_low for w in ("fashion", "outfit", "dress", "mirror", "skirt", "boutique", "garment")):
                    bank = fash_bank or life_bank
                else:
                    bank = life_bank
                src_b = bank[i_sc % len(bank)]
                _fit_cover(Image.open(src_b), width, height).save(f_img, format="JPEG", quality=93)
        else:
            def _prefetch_one(pair: tuple[int, ScenePlan]) -> None:
                i_sc, s_obj = pair
                f_img = proj_dir / f"preview_{i_sc + 1:02d}.jpg"
                seed = _image_seed(s_obj.veo3_prompt, 2026 + i_sc)
                fetch_photorealistic_image(s_obj.veo3_prompt, f_img, width, height, seed)

            def _prefetch_all() -> None:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(_prefetch_one, enumerate(scenes)))

            await asyncio.to_thread(_prefetch_all)

    for idx, sc in enumerate(scenes):
        pct_base = 15 + int(idx * 55 / n_scenes)
        raw_clip = proj_dir / f"raw_scene_{idx + 1:02d}.mp4"
        frame_img = proj_dir / f"preview_{idx + 1:02d}.jpg"

        if uploaded_clips and idx < len(uploaded_clips) and uploaded_clips[idx].exists():
            if progress_cb:
                progress_cb(pct_base, f"Đang đồng bộ phân cảnh video tải lên #{idx + 1}/{n_scenes}...")
            raw_clip = uploaded_clips[idx]
            await asyncio.to_thread(extract_last_frame, raw_clip, frame_img)
        elif req.video_engine == "veo3":
            if progress_cb:
                progress_cb(
                    pct_base,
                    f"Đang gọi Google Veo 3.1 tạo cảnh #{idx + 1}/{n_scenes} (nối tiếp khung hình cuối cảnh trước)...",
                )
            await generate_veo3_clip(
                prompt=sc.veo3_prompt,
                out_mp4=raw_clip,
                **veo,
                aspect_ratio=req.aspect_ratio,
                init_image_path=prev_last_frame,
            )
            prev_last_frame = await asyncio.to_thread(extract_last_frame, raw_clip, proj_dir / f"last_{idx + 1:02d}.png")
            await asyncio.to_thread(extract_last_frame, raw_clip, frame_img)
        elif req.video_engine in ("muse_cloud", "kling_cloud", "luma_cloud", "wan_cloud"):
            default_ep = {
                "muse_cloud": "fal-ai/wan-i2v",
                "kling_cloud": "fal-ai/kling-video/v1.6/standard/image-to-video",
                "luma_cloud": "fal-ai/luma-dream-machine/image-to-video",
                "wan_cloud": "fal-ai/wan-i2v",
            }[req.video_engine]
            if progress_cb:
                progress_cb(pct_base, f"Đang gọi {req.video_engine.upper()} tạo chuyển động cảnh #{idx + 1}/{n_scenes}...")
            if prev_last_frame is None:
                prev_last_frame = await asyncio.to_thread(
                    fetch_photorealistic_image,
                    sc.veo3_prompt,
                    frame_img,
                    width,
                    height,
                    _image_seed(sc.veo3_prompt, 1000 + idx * 17),
                )
            await generate_muse_cloud_clip(
                prompt=sc.veo3_prompt if req.video_engine != "muse_cloud" else sc.muse_prompt,
                out_mp4=raw_clip,
                provider=req.muse_provider,
                api_key=req.muse_api_key or "",
                endpoint=req.muse_model_endpoint or default_ep,
                ref_image_path=prev_last_frame,
            )
            prev_last_frame = await asyncio.to_thread(extract_last_frame, raw_clip, proj_dir / f"last_{idx + 1:02d}.png")
            if not frame_img.exists():
                await asyncio.to_thread(extract_last_frame, raw_clip, frame_img)
        else:
            # Free Instant AI Cinema Engine (uses locked character seed if present in prompt for cross-episode consistency!)
            base_seed = _image_seed(sc.veo3_prompt, 2026 + idx)
            if progress_cb:
                progress_cb(pct_base, f"AI đang vẽ & dựng chuyển động điện ảnh đồng nhất cảnh #{idx + 1}/{n_scenes}...")
            if not frame_img.exists():
                await asyncio.to_thread(
                    fetch_photorealistic_image,
                    sc.veo3_prompt,
                    frame_img,
                    width,
                    height,
                    base_seed,
                )
            if is_hyper_rapid:
                framings = ["wide_24mm", "action_macro_50mm", "face_reaction_85mm", "medium_35mm", "overhead_showcase"]
                p_low = sc.veo3_prompt.lower()
                has_st = any(w in p_low for w in ("steaming", "sizzling", "soup", "rice", "coffee", "skillet"))
                if any(w in p_low for w in ("wave", "goodbye", "vẫy")):
                    sc_style = "cook_wave_rec"
                elif any(w in p_low for w in ("chop", "slice", "cutting", "knife", "pack", "lid")):
                    sc_style = "cook_chop_pack"
                elif any(w in p_low for w in ("kitchen", "cook", "rice", "soup", "skillet", "bento", "lunch", "wok")):
                    sc_style = "cook_stir_scoop"
                else:
                    sc_style = "dance_uon_eo_mua_tay"
                norm_clip = proj_dir / f"norm_scene_{idx + 1:03d}.mp4"
                await asyncio.to_thread(
                    render_lifelike_60fps_human_shot,
                    frame_img,
                    norm_clip,
                    scene_durs[idx],
                    width,
                    height,
                    story_fps,
                    framings[idx % len(framings)],
                    has_st,
                    idx > 0,
                    None,
                    base_seed + idx * 13,
                    sc_style,
                    122.0,
                )
                if frame_img.exists():
                    preview_imgs.append(frame_img.name)
                conformed_clips.append(norm_clip)
                continue

            await asyncio.to_thread(
                render_cinematic_motion_clip,
                frame_img,
                raw_clip,
                scene_durs[idx],
                sc.camera_motion,
                width,
                height,
                24,
            )

        if frame_img.exists():
            preview_imgs.append(frame_img.name)

        norm_clip = proj_dir / f"norm_scene_{idx + 1:02d}.mp4"
        await asyncio.to_thread(
            _normalize_clip_duration_and_res,
            raw_clip,
            norm_clip,
            scene_durs[idx],
            width,
            height,
            story_fps,
        )
        conformed_clips.append(norm_clip)

    # Step 3: Stitch clips seamlessly with FFmpeg xfade transitions
    if progress_cb:
        progress_cb(76, "Đang nối liền mạch các phân cảnh bằng chuyển cảnh điện ảnh mượt mà...")

    ffmpeg, _ = ensure_ffmpeg()
    stitched_visual = proj_dir / "stitched_visual.mp4"

    if len(conformed_clips) == 1:
        stitched_visual = conformed_clips[0]
        scene_offsets = [0.0]
        total_visual_dur = scene_durs[0]
    elif is_hyper_rapid or td <= 0.01:
        proj_abs = proj_dir.resolve()
        concat_txt = proj_abs / "story_hyper_concat.txt"
        concat_txt.write_text("\n".join(f"file '{c.name}'" for c in conformed_clips), encoding="utf-8")
        stitched_visual = proj_abs / "stitched_visual.mp4"
        await asyncio.to_thread(
            subprocess.run,
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "copy", str(stitched_visual)],
            cwd=str(proj_abs),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        scene_offsets = []
        acc_s = 0.0
        for d_s in scene_durs:
            scene_offsets.append(acc_s)
            acc_s += d_s
        total_visual_dur = acc_s
    else:
        inputs: list[str] = []
        for cp in conformed_clips:
            inputs += ["-i", str(cp)]

        filter_parts: list[str] = []
        scene_offsets = [0.0]
        cum_offset = scene_durs[0] - td

        for idx in range(1, len(conformed_clips)):
            scene_offsets.append(max(0.0, cum_offset))
            in_a = "[0:v]" if idx == 1 else f"[vx{idx - 1}]"
            in_b = f"[{idx}:v]"
            out_lbl = "[vout]" if idx == len(conformed_clips) - 1 else f"[vx{idx}]"
            filter_parts.append(
                f"{in_a}{in_b}xfade=transition={req.transition}:duration={td:.3f}:offset={cum_offset:.3f}{out_lbl}"
            )
            if idx + 1 < len(conformed_clips):
                cum_offset += scene_durs[idx] - td

        total_visual_dur = cum_offset + scene_durs[-1]
        enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
        cmd = [
            ffmpeg,
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[vout]",
            "-c:v",
            enc,
            "-pix_fmt",
            "yuv420p",
        ]
        if enc == "h264_videotoolbox":
            cmd += ["-q:v", "70"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "19"]
        cmd.append(str(stitched_visual))
        proc = await asyncio.to_thread(subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Lỗi nối liền mạch xfade: {proc.stderr[-350:]}")

    # Step 4: Mix seamless narration voiceover + atmospheric BGM with dynamic ducking
    if progress_cb:
        progress_cb(86, "Đang hoà âm giọng kể chuyện liền mạch và nhạc nền điện ảnh...")

    total_samples = max(1, int(round(total_visual_dur * SAMPLE_RATE)))
    bgm_stereo = await asyncio.to_thread(_synthesize_ambient_bgm, total_samples, req.bgm_style)
    vo_track = np.zeros(total_samples, dtype=np.float32)
    duck_gain = np.full(total_samples, float(req.bgm_volume), dtype=np.float32)
    timed_subs: list[tuple[float, float, str]] = []

    for idx, (sc, vo_w, offset_s) in enumerate(zip(scenes, vo_wavs, scene_offsets)):
        speak_start = offset_s + (0.10 if is_hyper_rapid else (0.35 if idx > 0 else 0.25))
        if vo_w and vo_w.exists():
            clip_s, _ = sf.read(str(vo_w), dtype="float32")
            s_i = int(round(speak_start * SAMPLE_RATE))
            e_i = min(total_samples, s_i + clip_s.size)
            if e_i > s_i:
                vo_track[s_i:e_i] += clip_s[: e_i - s_i]
                duck_gain[max(0, s_i - int(0.15 * SAMPLE_RATE)) : min(total_samples, e_i + int(0.25 * SAMPLE_RATE))] = (
                    float(req.bgm_volume) * 0.42
                )
                timed_subs.append((speak_start, speak_start + (e_i - s_i) / SAMPLE_RATE, sc.narration))
        elif sc.narration.strip():
            end = scene_offsets[idx + 1] if idx + 1 < len(scene_offsets) else total_visual_dur
            timed_subs.append((min(speak_start, (offset_s + end) / 2), end, sc.narration))

    smooth_w = int(0.20 * SAMPLE_RATE)
    if total_samples > smooth_w and any(vo_wavs) and req.bgm_style != "none" and req.bgm_volume:
        from scipy.signal import oaconvolve

        win = np.hanning(smooth_w).astype(np.float32)
        win /= win.sum()
        padded = np.pad(duck_gain, (smooth_w // 2, smooth_w - 1 - smooth_w // 2), mode="edge")
        duck_gain = (await asyncio.to_thread(oaconvolve, padded, win, mode="valid"))[:total_samples]

    master_audio = bgm_stereo * duck_gain[:, None] + vo_track[:, None] * 1.05
    peak = float(np.max(np.abs(master_audio))) if master_audio.size > 0 else 0.0
    if peak > 0.96:
        master_audio *= 0.96 / peak

    master_wav = proj_dir / "master_story.wav"
    sf.write(str(master_wav), master_audio, SAMPLE_RATE, subtype="PCM_16")

    srt_path, ass_path = _write_story_srt_and_ass(timed_subs, proj_dir, width, height)

    # Step 5: Final mux (and burn subtitles if requested)
    if progress_cb:
        progress_cb(94, "Đang xuất bộ phim hoàn chỉnh chất lượng cao (.MP4)...")

    final_mp4 = proj_dir / "output.mp4"
    color_vf_parts: list[str] = []
    if req.color_grade == "kodak_warm":
        color_vf_parts.append("eq=saturation=1.12:contrast=1.06,colorbalance=rs=0.06:gs=0.02:bs=-0.05")
    elif req.color_grade == "teal_orange":
        color_vf_parts.append("eq=saturation=1.18:contrast=1.08,colorbalance=rs=-0.05:bs=0.07:rh=0.08:bh=-0.06")
    elif req.color_grade == "cyber_neon":
        color_vf_parts.append("eq=saturation=1.28:contrast=1.10:brightness=0.01")
    elif req.color_grade == "letterbox_cinema":
        bar_h = int(height * 0.10)
        color_vf_parts.append(f"drawbox=x=0:y=0:w=iw:h={bar_h}:color=black:t=fill,drawbox=x=0:y=ih-{bar_h}:w=iw:h={bar_h}:color=black:t=fill")

    if (req.burn_subtitles and timed_subs) or color_vf_parts:
        enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
        vf_list = list(color_vf_parts)
        if req.burn_subtitles and timed_subs:
            ass_vf = (
                f"ass={ass_path.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
                if MAC_UNICODE_FONT_FILE.exists()
                else f"ass={ass_path.name}"
            )
            vf_list.append(ass_vf)
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(stitched_visual),
            "-i",
            str(master_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            ",".join(vf_list),
            "-c:v",
            enc,
            "-pix_fmt",
            "yuv420p",
        ]
        if enc == "h264_videotoolbox":
            cmd += ["-q:v", "70"]
        else:
            cmd += ["-preset", "veryfast", "-crf", "19"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final_mp4)]
        proc = await asyncio.to_thread(
            subprocess.run, cmd, cwd=str(proj_dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Lỗi xuất phim: {proc.stderr[-300:]}")
    else:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(stitched_visual),
            "-i",
            str(master_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(final_mp4),
        ]
        await asyncio.to_thread(subprocess.run, cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    thumb_name: Optional[str] = None
    if preview_imgs:
        first_p = proj_dir / preview_imgs[0]
        if first_p.exists():
            th = await asyncio.to_thread(
                generate_viral_thumbnail,
                first_p,
                proj_dir / "thumbnail.jpg",
                req.story_title,
                "AI CINEMA STORY",
                width,
                height,
            )
            thumb_name = th.name

    return {
        "output_mp4": final_mp4,
        "srt_path": srt_path,
        "thumbnail": thumb_name,
        "preview_images": preview_imgs,
    }
