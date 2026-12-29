from __future__ import annotations

import asyncio
import math
from pathlib import Path
import subprocess
from typing import Callable, Optional

import edge_tts
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance
import soundfile as sf

from .config import MC_AVATAR_PRESETS, ensure_ffmpeg
from .prompt_director import _translate_to_en
from .schemas import TalkingAvatarRequest
from .story_stitcher import _synthesize_ambient_bgm, _write_story_srt_and_ass
from .video_engines import (
    _fit_cover,
    fetch_photorealistic_image,
    ffmpeg_has_videotoolbox,
    generate_muse_cloud_clip,
    generate_veo3_clip,
    target_dimensions,
)

SAMPLE_RATE = 44100
MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


def _split_script_sentences(text: str) -> list[str]:
    import re

    raw = re.split(r"(?<=[\.\!\?。！？\n])\s*", (text or "").strip())
    out = [s.strip() for s in raw if s and s.strip()]
    return out if out else ["Xin chào các bạn!"]


async def create_talking_mc_video(
    req: TalkingAvatarRequest,
    proj_dir: Path,
    uploaded_photo: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> dict:
    veo = req.veo_options() if req.cloud_mode == "veo3_talk" else {}
    width, height = target_dimensions(req.aspect_ratio)
    ffmpeg, _ = ensure_ffmpeg()

    # 1. Prepare realistic female presenter portrait
    avatar_jpg = proj_dir / "mc_avatar.jpg"
    if uploaded_photo and uploaded_photo.exists():
        img = _fit_cover(Image.open(uploaded_photo), width, height)
        img.save(avatar_jpg, quality=93)
    else:
        preset = next((p for p in MC_AVATAR_PRESETS if p["id"] == req.preset_id), MC_AVATAR_PRESETS[0])
        if req.custom_avatar_prompt.strip():
            en_desc = await asyncio.to_thread(_translate_to_en, req.custom_avatar_prompt.strip())
            full_p = (
                f"Photorealistic waist-up DSLR portrait of {en_desc}, looking directly at camera "
                f"with warm natural smile, realistic skin pores, 85mm f/1.8 lens, 8k RAW photo"
            )
        else:
            full_p = preset["prompt"]

        if progress_cb:
            progress_cb(15, "AI đang tạo hình ảnh Nữ MC người thật sắc nét...")
        await asyncio.to_thread(
            fetch_photorealistic_image, full_p, avatar_jpg, width, height, req.seed, allow_credentials=not veo
        )

    # 2. Synthesize sentence-by-sentence speech for accurate captions & syllable cadence
    sentences = _split_script_sentences(req.script_text)
    if progress_cb:
        progress_cb(35, f"Đang thu âm giọng thuyết minh truyền cảm ({len(sentences)} câu)...")

    chunks_audio: list[np.ndarray] = []
    timed_subs: list[tuple[float, float, str]] = []
    cursor = 0.25
    pause_samples = int(0.18 * SAMPLE_RATE)

    chunks_audio.append(np.zeros(int(cursor * SAMPLE_RATE), dtype=np.float32))
    from ..config import resolve_edge_voice_preset

    for idx, sent in enumerate(sentences):
        mp3_p = proj_dir / f"mc_s{idx + 1:02d}.mp3"
        wav_p = proj_dir / f"mc_s{idx + 1:02d}.wav"
        ev_v, ev_r, ev_p = resolve_edge_voice_preset(req.voice_id, "+2%", "+0Hz")
        await edge_tts.Communicate(text=sent, voice=ev_v, rate=ev_r, pitch=ev_p).save(str(mp3_p))
        await asyncio.to_thread(
            subprocess.run,
            [ffmpeg, "-y", "-i", str(mp3_p), "-ac", "1", "-ar", str(SAMPLE_RATE), str(wav_p)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        s_arr, _ = sf.read(str(wav_p), dtype="float32")
        act = np.where(np.abs(s_arr) > 0.004)[0]
        if act.size > 0:
            s_arr = s_arr[max(0, int(act[0]) - 800) : min(s_arr.size, int(act[-1]) + 800)]
        dur = s_arr.size / SAMPLE_RATE
        timed_subs.append((cursor, cursor + dur, sent))
        chunks_audio.append(s_arr)
        chunks_audio.append(np.zeros(pause_samples, dtype=np.float32))
        cursor += dur + (pause_samples / SAMPLE_RATE)

    chunks_audio.append(np.zeros(int(0.35 * SAMPLE_RATE), dtype=np.float32))
    speech_mono = np.concatenate(chunks_audio)
    total_samples = speech_mono.size
    total_dur = total_samples / SAMPLE_RATE

    bgm = await asyncio.to_thread(_synthesize_ambient_bgm, total_samples, "warm")
    master_stereo = bgm * float(req.bgm_volume) + speech_mono[:, None] * 1.05
    peak = float(np.max(np.abs(master_stereo))) if master_stereo.size > 0 else 1.0
    if peak > 0.96:
        master_stereo *= 0.96 / peak
    master_wav = proj_dir / "mc_master.wav"
    sf.write(str(master_wav), master_stereo, SAMPLE_RATE, subtype="PCM_16")

    srt_path, ass_path = _write_story_srt_and_ass(timed_subs, proj_dir, width, height)

    # 3. Cloud Veo 3 / MuseTalk OR Instant Speech-Reactive Presenter Animation
    raw_vis = proj_dir / "mc_visual.mp4"
    if req.cloud_mode == "veo3_talk":
        if progress_cb:
            progress_cb(58, "Đang gọi Google Veo 3.1 tạo chuyển động Nữ MC nói chuyện...")
        await generate_veo3_clip(
            prompt="Photorealistic female presenter speaking naturally to camera with warm smile, subtle head nods, natural blinking, studio bokeh lighting",
            out_mp4=raw_vis,
            **veo,
            aspect_ratio=req.aspect_ratio,
            init_image_path=avatar_jpg,
        )
    elif req.cloud_mode == "musetalk_cloud" and (req.api_key or "").strip():
        if progress_cb:
            progress_cb(58, "Đang gọi MuseTalk Cloud đồng bộ khẩu hình Nữ MC...")
        await generate_muse_cloud_clip(
            prompt="Natural talking presenter looking at camera",
            out_mp4=raw_vis,
            provider="fal",
            api_key=req.api_key or "",
            endpoint="fal-ai/wan-i2v",
            ref_image_path=avatar_jpg,
        )
    else:
        if progress_cb:
            progress_cb(60, "Đang dựng chuyển động nhịp nói, hơi thở & ánh sáng trường quay 24fps...")

        def _render_mc() -> None:
            fps = 24
            n_frames = max(24, int(round(total_dur * fps)))
            hop = max(1, int(round(SAMPLE_RATE / fps)))
            base_overscan = _fit_cover(Image.open(avatar_jpg), int(width * 1.14), int(height * 1.14))
            bw, bh = base_overscan.size

            # Frame-accurate speech syllable amplitude envelope
            talk_env = np.zeros(n_frames, dtype=np.float32)
            for f in range(n_frames):
                c0 = f * hop
                seg_w = speech_mono[max(0, c0 - 900) : min(total_samples, c0 + 900)]
                talk_env[f] = float(np.sqrt(np.mean(seg_w * seg_w) + 1e-8)) if seg_w.size else 0.0
            if np.max(talk_env) > 1e-6:
                talk_env = np.clip(talk_env / float(np.percentile(talk_env, 95) or np.max(talk_env)), 0.0, 1.0)

            enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
            cmd = [
                ffmpeg,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{width}x{height}",
                "-r",
                str(fps),
                "-i",
                "-",
                "-c:v",
                enc,
                "-pix_fmt",
                "yuv420p",
            ]
            if enc == "h264_videotoolbox":
                cmd += ["-q:v", "72"]
            else:
                cmd += ["-preset", "veryfast", "-crf", "19"]
            cmd.append(str(raw_vis))

            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            assert proc.stdin is not None

            for f in range(n_frames):
                t_sec = f / fps
                sp_v = float(talk_env[f])
                # Natural breathing + expressive syllable head nod + gentle studio camera push-pull
                breath_y = math.sin(2 * math.pi * 0.28 * t_sec) * 0.006 * height
                nod_y = sp_v * math.sin(2 * math.pi * 3.2 * t_sec) * 0.008 * height
                sway_x = math.sin(2 * math.pi * 0.19 * t_sec) * 0.007 * width
                tilt = math.sin(2 * math.pi * 0.22 * t_sec) * 0.007
                zoom = 0.91 - 0.025 * (0.5 - 0.5 * math.cos(2 * math.pi * t_sec / max(4.0, total_dur))) - 0.008 * sp_v

                cw, ch = width * zoom, height * zoom
                cx = bw * 0.5 + sway_x
                cy = bh * 0.48 + breath_y + nod_y
                cs, sn = math.cos(tilt), math.sin(tilt)
                sx, sy = cw / width, ch / height
                a, b = sx * cs, -sy * sn
                d, e = sx * sn, sy * cs
                c_off = cx - a * (width * 0.5) - b * (height * 0.5)
                f_off = cy - d * (width * 0.5) - e * (height * 0.5)

                fr = base_overscan.transform(
                    (width, height),
                    Image.Transform.AFFINE,
                    (a, b, c_off, d, e, f_off),
                    resample=Image.Resampling.BICUBIC,
                )

                # Subtle live voice-wave indicator badge in corner
                ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                dr = ImageDraw.Draw(ov, "RGBA")
                for bi in range(7):
                    bh_px = int(5 + 22 * sp_v * (0.45 + 0.55 * abs(math.sin(t_sec * 9.0 + bi * 0.8))))
                    bx = 28 + bi * 9
                    by = 42
                    dr.rounded_rectangle((bx, by - bh_px // 2, bx + 5, by + bh_px // 2), radius=2, fill=(56, 189, 248, 200))
                fr = Image.alpha_composite(fr.convert("RGBA"), ov).convert("RGB")
                proc.stdin.write(fr.tobytes())

            _, stderr = proc.communicate()
            err = stderr.decode("utf-8", errors="replace")
            if proc.returncode != 0:
                raise RuntimeError(f"Lỗi xuất khung hình Nữ MC: {err[-300:]}")

        await asyncio.to_thread(_render_mc)

    # 4. Final mux + optional crisp subtitles
    if progress_cb:
        progress_cb(92, "Đang ghép phụ đề thuyết minh & xuất video Nữ MC (.MP4)...")

    out_mp4 = proj_dir / "output.mp4"
    enc = "h264_videotoolbox" if ffmpeg_has_videotoolbox() else "libx264"
    ass_vf = (
        f"ass={ass_path.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
        if MAC_UNICODE_FONT_FILE.exists()
        else f"ass={ass_path.name}"
    )

    cmd = [ffmpeg, "-y", "-stream_loop", "-1", "-i", str(raw_vis), "-i", str(master_wav), "-t", f"{total_dur:.2f}"]
    if req.burn_subtitles:
        cmd += ["-vf", ass_vf, "-map", "0:v:0", "-map", "1:a:0", "-c:v", enc, "-pix_fmt", "yuv420p"]
        cmd += ["-q:v", "70"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "19"]
    else:
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy"]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_mp4)]

    await asyncio.to_thread(
        subprocess.run, cmd, cwd=str(proj_dir), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    raw_vis.unlink(missing_ok=True)

    return {
        "output_mp4": out_mp4,
        "srt_path": srt_path,
        "preview_images": [avatar_jpg.name],
    }
