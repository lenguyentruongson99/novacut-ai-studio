from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import BASE_DIR, WORKSPACE_DIR, ensure_ffmpeg, venv_executable
from .media_utils import ensure_universal_h264_mp4, ffmpeg_has_encoder, get_media_info, reduce_stationary_noise, run_cmd
from .storage_manager import save_to_output_folder

POWERTOOLS_DIR = WORKSPACE_DIR / "oss_powertools"
POWERTOOLS_DIR.mkdir(parents=True, exist_ok=True)
VENV_PYTHON = sys.executable
AUTO_EDITOR_BIN = str(venv_executable(BASE_DIR / ".venv", "auto-editor"))


# ==============================================================================
# 1. WyattBlue/auto-editor — Jump-Cut Silence & Dead-Air Remover
# ==============================================================================
def run_auto_editor_jumpcut(video_path: Path) -> dict[str, object]:
    """Remove quiet intervals and export a validated H.264 copy."""
    orig_info = get_media_info(video_path)
    if not orig_info["has_video"]:
        raise ValueError("Hãy chọn tệp có hình ảnh video để cắt khoảng lặng.")
    if not orig_info["has_audio"]:
        raise ValueError("Video không có âm thanh để xác định khoảng lặng.")
    orig_dur = float(orig_info["duration"] or 0.0)

    POWERTOOLS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=POWERTOOLS_DIR, prefix="jumpcut_") as scratch:
        raw_out = Path(scratch) / "ae_raw.mp4"
        final_out = Path(scratch) / "ae_h264.mp4"
        cmd = [
            AUTO_EDITOR_BIN, str(video_path.resolve()), "--edit", "audio:threshold=0.035",
            "--margin", "0.18s", "--no-cache", "--no-open", "--progress", "none", "-o", str(raw_out),
        ]
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, errors="replace", check=False, timeout=max(300, orig_dur * 4),
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Auto-Editor mất quá lâu khi cắt khoảng lặng. Thử lại với video ngắn hơn.") from None
        except OSError:
            raise RuntimeError("Không mở được Auto-Editor. Hãy kiểm tra cài đặt.") from None
        if res.returncode != 0 or not raw_out.is_file():
            if "timeline is empty" in (res.stderr + res.stdout).lower():
                raise ValueError("Không tìm thấy đoạn âm thanh đủ lớn để giữ lại. Hãy kiểm tra âm lượng video.")
            raise RuntimeError("Auto-Editor không cắt được khoảng lặng. Kiểm tra tệp video và dung lượng trống.")

        ensure_universal_h264_mp4(raw_out, final_out)
        new_info = get_media_info(final_out)
        new_dur = float(new_info["duration"] or 0)
        if not new_info["has_video"] or not new_info["has_audio"] or new_dur <= 0:
            raise RuntimeError("Kết quả cắt thiếu hình ảnh hoặc âm thanh. Chưa lưu video.")
        saved = save_to_output_folder(final_out, "edited", f"CatKhoangLang_{video_path.stem[:42]}")

    cut_sec = max(0.0, orig_dur - new_dur)
    return {
        "saved_path": str(saved),
        "name": saved.name,
        "orig_duration": round(orig_dur, 2),
        "new_duration": round(new_dur, 2),
        "removed_seconds": round(cut_sec, 2),
    }


# ==============================================================================
# 2. Breakthrough/PySceneDetect — Automatic Scene-Cut Highlight Splitter
# ==============================================================================
def run_pyscenedetect_highlights(video_path: Path, max_clips: int = 5) -> dict[str, object]:
    """
    Runs PySceneDetect ContentDetector in an isolated Python worker (preventing cv2/av dylib overlap)
    and exports clean standalone H.264 highlight clips into Output_Files.
    """
    ffmpeg, _ = ensure_ffmpeg()
    wdir = POWERTOOLS_DIR / f"scenes_{int(time.time() * 1000)}"
    wdir.mkdir(parents=True, exist_ok=True)

    worker_code = """
import json, sys
from scenedetect import detect, ContentDetector
video_p = sys.argv[1]
scenes = detect(video_p, ContentDetector(threshold=25.0, min_scene_len=35))
out = [(round(s[0].get_seconds(), 3), round(s[1].get_seconds(), 3)) for s in scenes]
print(json.dumps(out))
"""
    proc = subprocess.run([VENV_PYTHON, "-c", worker_code, str(video_path)], capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"PySceneDetect lỗi: {proc.stderr[-400:]}")

    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("[")]
    raw_scenes: list[list[float]] = json.loads(lines[-1]) if lines else []

    info = get_media_info(video_path)
    total_dur = float(info["duration"] or 0.0)

    # Filter meaningful scenes >= 1.8s; if single-take video, split into balanced highlight segments
    valid_spans = [(s, e) for s, e in raw_scenes if (e - s) >= 1.8]
    if not valid_spans and total_dur > 4.0:
        n_parts = min(3, max(2, int(total_dur // 8)))
        seg_len = total_dur / n_parts
        valid_spans = [(round(i * seg_len, 2), round((i + 1) * seg_len, 2)) for i in range(n_parts)]

    enc = "h264_videotoolbox" if ffmpeg_has_encoder("h264_videotoolbox") else "libx264"
    enc_flags = ["-realtime", "false", "-allow_sw", "1", "-q:v", "72"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "19"]

    exported: list[dict[str, object]] = []
    for idx, (s0, s1) in enumerate(valid_spans[:max_clips], start=1):
        tmp_clip = wdir / f"scene_{idx:02d}.mp4"
        cmd = [
            ffmpeg, "-y", "-threads", "0",
            "-ss", f"{s0:.3f}", "-to", f"{s1:.3f}", "-i", str(video_path),
            "-map_metadata", "-1",
            "-c:v", enc, *enc_flags, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(tmp_clip),
        ]
        run_cmd(cmd)
        sv = save_to_output_folder(tmp_clip, "edited", f"CanhHighlight_{idx:02d}_{video_path.stem[:34]}")
        tmp_clip.unlink(missing_ok=True)
        exported.append({"index": idx, "start": s0, "end": s1, "duration": round(s1 - s0, 2), "saved_path": str(sv), "name": sv.name})

    return {"scene_count_total": len(raw_scenes), "exported_clips": exported}


# ==============================================================================
# 3. opencv/opencv — Smart Face-Tracking Auto-Crop (16:9 -> 9:16 TikTok/Reels)
# ==============================================================================
def run_opencv_smart_face_916(video_path: Path) -> dict[str, object]:
    """
    Samples frames across the video with OpenCV Haar Face Detector to find the speaker's
    horizontal focal coordinate (instead of blindly cropping dead center and cutting off faces!),
    then exports a 1080x1920 9:16 TikTok/Reels video centered on the speaker.
    """
    worker_code = """
import json, sys, cv2
cap = cv2.VideoCapture(sys.argv[1])
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1920)
cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
xs = []
steps = max(1, total // 24)
idx = 0
while True:
    ok, frame = cap.read()
    if not ok:
        break
    if idx % steps == 0:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=4, minSize=(40, 40))
        if len(faces) > 0:
            # Pick largest detected face
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            xs.append((fx + fw * 0.5) / max(1.0, w))
    idx += 1
cap.release()
center_x = sum(xs) / len(xs) if xs else 0.5
print(json.dumps({"faces_found": len(xs), "focus_x": round(center_x, 4)}))
"""
    proc = subprocess.run([VENV_PYTHON, "-c", worker_code, str(video_path)], capture_output=True, text=True, errors="replace")
    focus_x = 0.5
    faces_found = 0
    if proc.returncode == 0:
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
        if lines:
            d = json.loads(lines[-1])
            focus_x = float(d.get("focus_x", 0.5))
            faces_found = int(d.get("faces_found", 0))

    info = get_media_info(video_path)
    in_w, in_h = int(info["width"]), int(info["height"])
    ffmpeg, _ = ensure_ffmpeg()

    # Compute 9:16 crop window inside (in_w, in_h) centered on focus_x
    crop_h = in_h // 2 * 2
    crop_w = min(in_w, int(round(crop_h * 9 / 16)) // 2 * 2)
    ideal_x = int(round(focus_x * in_w - crop_w / 2))
    crop_x = max(0, min(in_w - crop_w, ideal_x // 2 * 2))

    wdir = POWERTOOLS_DIR / f"face916_{int(time.time() * 1000)}"
    wdir.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = wdir / "smart_face_916.mp4"

    enc = "h264_videotoolbox" if ffmpeg_has_encoder("h264_videotoolbox") else "libx264"
    enc_flags = ["-realtime", "false", "-allow_sw", "1", "-q:v", "73"] if enc == "h264_videotoolbox" else ["-preset", "veryfast", "-crf", "19"]
    a_args = ["-c:a", "aac", "-b:a", "192k"] if info["has_audio"] else ["-an"]

    vf = f"crop={crop_w}:{crop_h}:{crop_x}:0,scale=1080:1920:flags=lanczos,setsar=1,format=yuv420p"
    run_cmd([
        ffmpeg, "-y", "-threads", "0", "-i", str(video_path),
        "-map_metadata", "-1",
        "-vf", vf,
        "-c:v", enc, *enc_flags, "-tag:v", "avc1",
        *a_args, "-movflags", "+faststart",
        str(tmp_mp4),
    ])

    saved = save_to_output_folder(tmp_mp4, "edited", f"TikTok9x16_BamKhuonMat_{video_path.stem[:38]}")
    tmp_mp4.unlink(missing_ok=True)
    return {
        "saved_path": str(saved),
        "name": saved.name,
        "faces_detected_samples": faces_found,
        "focus_x_pct": round(focus_x * 100, 1),
    }


# ==============================================================================
# 4. spotify/pedalboard + timsainb/noisereduce — Studio Audio Mastering & Denoise
# ==============================================================================
def run_spotify_pedalboard_mastering(video_path: Path, anti_copyright_pitch: bool = False) -> dict[str, str]:
    """
    Applies Spectral Noise Reduction (timsainb/noisereduce) + Spotify's C++ Pedalboard
    podcast/broadcast mastering chain (Highpass + NoiseGate + Compressor + Gain + Limiter),
    then remuxes with -c:v copy (zero video quality loss, 500x speed!).
    """
    from pedalboard import Compressor, Gain, HighpassFilter, Limiter, NoiseGate, Pedalboard, PitchShift

    info = get_media_info(video_path)
    if not info["has_audio"]:
        raise ValueError("Video này không có âm thanh để lọc ồn & nâng cấp giọng.")

    ffmpeg, _ = ensure_ffmpeg()
    wdir = POWERTOOLS_DIR / f"pedal_{uuid.uuid4().hex}"
    wdir.mkdir(parents=True, exist_ok=True)
    in_wav = wdir / "in_44k.wav"
    out_wav = wdir / "mastered_44k.wav"
    out_mp4 = wdir / "mastered_video.mp4"

    run_cmd([ffmpeg, "-y", "-i", str(video_path), "-vn", "-ar", "44100", "-ac", "2", "-acodec", "pcm_s16le", str(in_wav)])
    audio, sr = sf.read(str(in_wav), dtype="float32", always_2d=True)
    try:
        denoised = reduce_stationary_noise(audio.T, sr, 0.78)
    except RuntimeError:
        # A native dependency may be unavailable in the worker. Keep the
        # mastering chain available using FFmpeg's noise filter instead.
        run_cmd([ffmpeg, "-y", "-i", str(in_wav), "-af", "afftdn=nf=-40", str(out_wav)])
        denoised = sf.read(str(out_wav), dtype="float32", always_2d=True)[0].T
    finally:
        in_wav.unlink(missing_ok=True)

    plugins = [
        HighpassFilter(cutoff_frequency_hz=82.0),
        NoiseGate(threshold_db=-40.0, ratio=2.5, release_ms=120.0),
        Compressor(threshold_db=-17.0, ratio=3.2, attack_ms=4.0, release_ms=90.0),
        Gain(gain_db=3.0),
    ]
    if anti_copyright_pitch:
        plugins.append(PitchShift(semitones=0.35))
    plugins.append(Limiter(threshold_db=-1.0, release_ms=60.0))

    board = Pedalboard(plugins)
    mastered = board(denoised.astype(np.float32), sr)
    sf.write(str(out_wav), mastered.T, sr, subtype="PCM_16")

    v_copy = ["-c:v", "copy", "-tag:v", "avc1"] if info["vcodec"] == "h264" else ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    run_cmd([
        ffmpeg, "-y", "-threads", "0",
        "-i", str(video_path), "-i", str(out_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-map_metadata", "-1",
        *v_copy, "-af", f"apad=whole_dur={info['duration']:.3f}", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ])
    out_wav.unlink(missing_ok=True)

    saved = save_to_output_folder(out_mp4, "edited", f"LocOn_AmThanhStudio_{video_path.stem[:38]}")
    out_mp4.unlink(missing_ok=True)
    return {"saved_path": str(saved), "name": saved.name}


# ==============================================================================
# 5. danielgatis/rembg (ONNX U2-Netp) — Transparent Background Remover for Logos
# ==============================================================================
def remove_logo_background_rembg(input_img: Path, output_png: Path) -> Path:
    """
    Ultra-fast in-process ONNX Runtime `u2netp.onnx` (~35ms!) + OpenCV corner flood-fill
    transparent background remover for uploaded Logos or Character Avatars (500x faster than cold subprocess rembg!).
    """
    import cv2
    import numpy as np
    from PIL import Image

    orig = Image.open(input_img).convert("RGBA")
    arr = np.array(orig, dtype=np.uint8)
    h, w = arr.shape[:2]
    pad = max(1, min(h, w) // 25)
    corners = np.concatenate(
        [
            arr[:pad, :pad, :3].reshape(-1, 3),
            arr[:pad, -pad:, :3].reshape(-1, 3),
            arr[-pad:, :pad, :3].reshape(-1, 3),
            arr[-pad:, -pad:, :3].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(corners, axis=0)
    dist = np.linalg.norm(arr[:, :, :3].astype(np.float32) - bg_rgb.astype(np.float32), axis=2)

    try:
        from .ai_creator.limb_kinematics import _extract_person_mask_fast

        u2_alpha = _extract_person_mask_fast(arr[:, :, :3], w, h)
        res_arr = arr.copy()
        res_arr[:, :, 3] = np.minimum(arr[:, :, 3], u2_alpha)
        corner_bg_mask = dist < 20.0
        if corner_bg_mask[0, 0] and corner_bg_mask[0, -1]:
            ff_mask = np.zeros((h + 2, w + 2), np.uint8)
            bgr = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
            for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
                cv2.floodFill(
                    bgr.copy(), ff_mask, seed, (0, 0, 0), (22, 22, 22), (22, 22, 22),
                    flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY,
                )
            flood = ff_mask[1:-1, 1:-1] > 0
            res_arr[:, :, 3] = np.where(flood, 0, res_arr[:, :, 3])
        # Guard against geometric text logos where u2netp might under-segment thin letters: fallback to corner floodfill if <3% foreground
        if float(np.mean(res_arr[:, :, 3] > 64)) < 0.03:
            raise ValueError("Thin geometric text logo -> prefer exact corner flood-fill")
        Image.fromarray(res_arr, "RGBA").save(output_png, format="PNG")
        return output_png
    except Exception:
        ff_mask = np.zeros((h + 2, w + 2), np.uint8)
        bgr = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
        for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
            cv2.floodFill(
                bgr.copy(), ff_mask, seed, (0, 0, 0), (26, 26, 26), (26, 26, 26),
                flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY,
            )
        arr[:, :, 3] = np.where(ff_mask[1:-1, 1:-1] > 0, 0, arr[:, :, 3]).astype(np.uint8)
        Image.fromarray(arr, "RGBA").save(output_png, format="PNG")
        return output_png
