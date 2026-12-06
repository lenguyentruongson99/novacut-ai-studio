from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess
import time
import uuid
from typing import Optional

from .config import WORKSPACE_DIR, ensure_ffmpeg
from .downloader import _parse_timecode_to_sec
from .media_utils import ffmpeg_has_encoder, get_media_info
from .schemas import EditJobStatus, EraseRegion, VideoEditOptions
from .storage_manager import save_to_output_folder

EDITS_DIR = WORKSPACE_DIR / "edits"
EDITS_DIR.mkdir(parents=True, exist_ok=True)

MAC_UNICODE_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
MAC_UNICODE_FONT_FILE = MAC_UNICODE_FONT_DIR / "Arial Unicode.ttf"


def _escape_ass(txt: str) -> str:
    return txt.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _write_editor_overlay_ass(
    ass_path: Path,
    out_w: int,
    out_h: int,
    brand_text: str,
    top_hook_banner: str,
    bottom_ticker_text: str,
) -> Optional[Path]:
    if not any([brand_text.strip(), top_hook_banner.strip(), bottom_ticker_text.strip()]):
        return None

    short_s = min(max(1, out_w), max(1, out_h))
    sc = 720.0 / short_s
    px, py = int(round(out_w * sc)), int(round(out_h * sc))
    font_name = "Arial Unicode MS" if MAC_UNICODE_FONT_FILE.exists() else "Arial"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {px}
PlayResY: {py}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BrandTag,{font_name},28,&H18FFFFFF,&H00FFFFFF,&H70000000,&H00000000,-1,0,0,0,100,100,0,0,1,2.0,1.0,9,30,30,28,1
Style: TopHook,{font_name},40,&H0038EBFF,&H00FFFFFF,&H00121212,&HC8101420,-1,0,0,0,100,100,0,0,3,12.0,0.0,8,35,35,42,1
Style: BotBanner,{font_name},28,&H00FFFFFF,&H00FFFFFF,&H00101010,&HB4101018,-1,0,0,0,100,100,0,0,3,8.0,0.0,2,25,25,22,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev: list[str] = []
    if brand_text.strip():
        ev.append(f"Dialogue: 2,0:00:00.00,9:59:59.00,BrandTag,,0,0,0,,{_escape_ass(brand_text.strip())}")
    if top_hook_banner.strip():
        ev.append(f"Dialogue: 3,0:00:00.00,9:59:59.00,TopHook,,0,0,0,,  {_escape_ass(top_hook_banner.strip())}  ")
    if bottom_ticker_text.strip():
        ev.append(f"Dialogue: 3,0:00:00.00,9:59:59.00,BotBanner,,0,0,0,,  {_escape_ass(bottom_ticker_text.strip())}  ")

    ass_path.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
    return ass_path


def _clamp_box(reg: EraseRegion, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """Clamp region inside [2 .. frame_dim - 3] so FFmpeg delogo 1px sample border never overflows."""
    x = int(round(reg.x * frame_w))
    y = int(round(reg.y * frame_h))
    w = int(round(reg.w * frame_w))
    h = int(round(reg.h * frame_h))

    x = max(2, min(frame_w - 8, x))
    y = max(2, min(frame_h - 8, y))
    w = max(4, min(frame_w - x - 3, w))
    h = max(4, min(frame_h - y - 3, h))
    return x, y, w, h


def process_video_edit(
    input_video: Path,
    work_dir: Path,
    opts: VideoEditOptions,
    logo_image: Optional[Path] = None,
    bgm_audio: Optional[Path] = None,
) -> Path:
    ffmpeg, _ = ensure_ffmpeg()
    info = get_media_info(input_video)
    cur_w, cur_h = int(info["width"]), int(info["height"])
    has_orig_audio = bool(info["has_audio"])

    t_start = _parse_timecode_to_sec(opts.trim_start)
    t_end = _parse_timecode_to_sec(opts.trim_end)

    fc: list[str] = []
    v_cur = "[0:v]"
    step_i = 0

    def _next_v() -> str:
        nonlocal step_i
        step_i += 1
        return f"[v{step_i}]"

    # 1. Watermark / Source Removal Regions (applied in source coordinate space so user's visual box matches 1:1!)
    first_erased_px: Optional[tuple[int, int, int, int]] = None
    for idx, reg in enumerate(opts.erase_regions[:6]):
        bx, by, bw, bh = _clamp_box(reg, cur_w, cur_h)
        if idx == 0:
            first_erased_px = (bx, by, bw, bh)

        if reg.mode == "delogo":
            vn = _next_v()
            fc.append(f"{v_cur}delogo=x={bx}:y={by}:w={bw}:h={bh}{vn}")
            v_cur = vn
        elif reg.mode == "blur":
            v_a, v_b, v_bl, vn = _next_v(), _next_v(), _next_v(), _next_v()
            fc.append(
                f"{v_cur}split{v_a}{v_b};"
                f"{v_b}crop={bw}:{bh}:{bx}:{by},boxblur=16:3{v_bl};"
                f"{v_a}{v_bl}overlay={bx}:{by}{vn}"
            )
            v_cur = vn
        else:  # solid_bar
            vn = _next_v()
            fc.append(f"{v_cur}drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=0x0f172a@0.94:t=fill{vn}")
            v_cur = vn

    # 2. Replace Source Logo directly at erased region #1 if logo_position == 'cover_region_1' (before crop/reframe)
    used_logo_early = False
    logo_input_idx: Optional[int] = None
    bgm_input_idx: Optional[int] = None
    next_input_idx = 1
    extra_inputs: list[str] = []

    if logo_image and logo_image.exists():
        logo_input_idx = next_input_idx
        next_input_idx += 1
        extra_inputs += ["-i", str(logo_image)]

    if bgm_audio and bgm_audio.exists():
        bgm_input_idx = next_input_idx
        next_input_idx += 1
        extra_inputs += ["-stream_loop", "-1", "-i", str(bgm_audio)]

    if logo_input_idx is not None and opts.logo_position == "cover_region_1" and first_erased_px is not None:
        used_logo_early = True
        bx, by, bw, bh = first_erased_px
        lw = max(32, int(round(cur_w * opts.logo_scale_pct / 100.0)))
        v_lg = _next_v()
        vn = _next_v()
        fc.append(
            f"[{logo_input_idx}:v]scale={lw}:-1,format=rgba,"
            f"colorchannelmixer=aa={opts.logo_opacity:.2f}{v_lg};"
            f"{v_cur}{v_lg}overlay={bx}+({bw}-w)/2:{by}+({bh}-h)/2{vn}"
        )
        v_cur = vn

    # 3. Top / Bottom percentage crop (strips old channel bars)
    if opts.crop_top_pct > 0 or opts.crop_bottom_pct > 0:
        keep_frac = max(0.40, 1.0 - (opts.crop_top_pct + opts.crop_bottom_pct) / 100.0)
        top_y = int(round(cur_h * opts.crop_top_pct / 100.0))
        new_h = max(64, int(round(cur_h * keep_frac)) // 2 * 2)
        vn = _next_v()
        fc.append(f"{v_cur}crop={cur_w}:{new_h}:0:{top_y}{vn}")
        v_cur = vn
        cur_h = new_h

    # 4. Rotate & Mirror Flip
    if opts.rotate == 90:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=1{vn}")
        v_cur = vn
        cur_w, cur_h = cur_h, cur_w
    elif opts.rotate == 180:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=1,transpose=1{vn}")
        v_cur = vn
    elif opts.rotate == 270:
        vn = _next_v()
        fc.append(f"{v_cur}transpose=2{vn}")
        v_cur = vn
        cur_w, cur_h = cur_h, cur_w

    if opts.mirror_flip:
        vn = _next_v()
        fc.append(f"{v_cur}hflip{vn}")
        v_cur = vn

    # 5. Aspect Ratio Reframe with Blurred Background
    if opts.aspect_mode != "original":
        if opts.aspect_mode == "9:16_blur":
            tw, th = 720, 1280
        elif opts.aspect_mode == "16:9_blur":
            tw, th = 1280, 720
        else:  # 1:1_blur
            tw, th = 1080, 1080
        va, vb, vbg, vfg, vn = _next_v(), _next_v(), _next_v(), _next_v(), _next_v()
        fc.append(
            f"{v_cur}split{va}{vb};"
            f"{va}scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},boxblur=24:4,eq=brightness=-0.08{vbg};"
            f"{vb}scale={tw}:{th}:force_original_aspect_ratio=decrease{vfg};"
            f"{vbg}{vfg}overlay=(W-w)/2:(H-h)/2{vn}"
        )
        v_cur = vn
        cur_w, cur_h = tw, th

    # 6. Color Filter & Sharpening
    if opts.color_preset == "vivid":
        vn = _next_v()
        fc.append(f"{v_cur}eq=saturation=1.22:contrast=1.07:brightness=0.01{vn}")
        v_cur = vn
    elif opts.color_preset == "warm_film":
        vn = _next_v()
        fc.append(f"{v_cur}eq=saturation=1.10:contrast=1.05,colorbalance=rs=0.07:gs=0.02:bs=-0.06{vn}")
        v_cur = vn
    elif opts.color_preset == "cool_cinema":
        vn = _next_v()
        fc.append(f"{v_cur}eq=saturation=1.12:contrast=1.08,colorbalance=rs=-0.05:bs=0.08{vn}")
        v_cur = vn
    elif opts.color_preset == "bw_noir":
        vn = _next_v()
        fc.append(f"{v_cur}hue=s=0,eq=contrast=1.15{vn}")
        v_cur = vn
    elif opts.color_preset == "sharpen_hd":
        vn = _next_v()
        fc.append(f"{v_cur}unsharp=5:5:0.85:5:5:0.0{vn}")
        v_cur = vn

    # 7. Corner PNG Logo Overlay (if not already placed over erased region #1)
    if logo_input_idx is not None and not used_logo_early:
        lw = max(36, int(round(cur_w * opts.logo_scale_pct / 100.0)))
        pos_expr = {
            "top_right": "W-w-28:28",
            "top_left": "28:28",
            "bottom_right": "W-w-28:H-h-36",
            "bottom_left": "28:H-h-36",
            "cover_region_1": "W-w-28:28",
        }[opts.logo_position]
        v_lg = _next_v()
        vn = _next_v()
        fc.append(
            f"[{logo_input_idx}:v]scale={lw}:-1,format=rgba,"
            f"colorchannelmixer=aa={opts.logo_opacity:.2f}{v_lg};"
            f"{v_cur}{v_lg}overlay={pos_expr}{vn}"
        )
        v_cur = vn

    # 8. Brand Text, Top Hook Banner & Bottom Ticker via Unicode ASS
    ass_file = _write_editor_overlay_ass(
        work_dir / "edit_overlay.ass",
        cur_w,
        cur_h,
        opts.brand_text,
        opts.top_hook_banner,
        opts.bottom_ticker_text,
    )
    if ass_file is not None:
        ass_expr = (
            f"ass={ass_file.name}:fontsdir={MAC_UNICODE_FONT_DIR}"
            if MAC_UNICODE_FONT_FILE.exists()
            else f"ass={ass_file.name}"
        )
        vn = _next_v()
        fc.append(f"{v_cur}{ass_expr}{vn}")
        v_cur = vn

    # 9. Playback Speed
    if abs(opts.speed - 1.0) > 0.02:
        pts = 1.0 / opts.speed
        vn = _next_v()
        fc.append(f"{v_cur}setpts={pts:.5f}*PTS{vn}")
        v_cur = vn

    fc.append(f"{v_cur}scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[vfinal]")

    # 10. Audio Mixing (Original Speed/Volume + Optional Replacement/Background Music)
    has_out_audio = False
    if has_orig_audio and bgm_input_idx is not None:
        a_orig = "[0:a]"
        if abs(opts.speed - 1.0) > 0.02:
            fc.append(f"{a_orig}atempo={opts.speed:.4f},volume={opts.orig_audio_vol:.2f}[ao]")
        else:
            fc.append(f"{a_orig}volume={opts.orig_audio_vol:.2f}[ao]")
        fc.append(f"[{bgm_input_idx}:a]volume={opts.bgm_vol:.2f}[abgm]")
        fc.append("[ao][abgm]amix=inputs=2:duration=first:dropout_transition=2[afinal]")
        has_out_audio = True
    elif has_orig_audio:
        if abs(opts.speed - 1.0) > 0.02:
            fc.append(f"[0:a]atempo={opts.speed:.4f},volume={opts.orig_audio_vol:.2f}[afinal]")
        else:
            fc.append(f"[0:a]volume={opts.orig_audio_vol:.2f}[afinal]")
        has_out_audio = True
    elif bgm_input_idx is not None:
        fc.append(f"[{bgm_input_idx}:a]volume={opts.bgm_vol:.2f}[afinal]")
        has_out_audio = True

    out_mp4 = work_dir / "edited.mp4"
    enc = "h264_videotoolbox" if ffmpeg_has_encoder("h264_videotoolbox") else "libx264"

    trim_args_in: list[str] = []
    trim_args_out: list[str] = []
    if t_start is not None and t_start > 0:
        trim_args_in = ["-ss", f"{t_start:.2f}"]
    if t_end is not None and (t_start is None or t_end > t_start):
        trim_args_out = ["-t", f"{t_end - (t_start or 0.0):.2f}"]

    cmd = [
        ffmpeg,
        "-y",
        *trim_args_in,
        "-i",
        str(input_video),
        *trim_args_out,
        *extra_inputs,
        "-filter_complex",
        ";".join(fc),
        "-map",
        "[vfinal]",
    ]
    if has_out_audio:
        cmd += ["-map", "[afinal]", "-c:a", "aac", "-b:a", "192k", "-shortest"]

    cmd += ["-c:v", enc, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]
    if enc == "h264_videotoolbox":
        cmd += ["-q:v", "72"]
    else:
        cmd += ["-preset", "veryfast", "-crf", "19"]
    cmd += ["-movflags", "+faststart", str(out_mp4)]

    proc = subprocess.run(cmd, cwd=str(work_dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        err_tail = "\n".join(proc.stderr.splitlines()[-15:])
        raise RuntimeError(f"Lỗi chỉnh sửa video:\n{err_tail}")

    return out_mp4


class VideoEditorManager:
    def __init__(self) -> None:
        self.jobs: dict[str, EditJobStatus] = {}
        self._load_existing()

    def _save(self, job: EditJobStatus) -> None:
        wdir = EDITS_DIR / job.edit_id
        wdir.mkdir(parents=True, exist_ok=True)
        (wdir / "edit.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing(self) -> None:
        for d in sorted(EDITS_DIR.iterdir(), reverse=True)[:25]:
            if not d.is_dir() or d.name.startswith("prep_"):
                continue
            jf = d / "edit.json"
            ed_mp4 = d / "edited.mp4"
            if jf.exists():
                try:
                    j = EditJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                    if j.status in ("queued", "running"):
                        j.status = "failed"
                        j.error = "Tiến trình bị gián đoạn khi khởi động lại máy chủ."
                    self.jobs[j.edit_id] = j
                    continue
                except Exception:
                    pass
            if ed_mp4.exists() and ed_mp4.stat().st_size > 4096:
                saved = save_to_output_folder(ed_mp4, "edited", f"Edited_{d.name}")
                self.jobs[d.name] = EditJobStatus(
                    edit_id=d.name,
                    status="completed",
                    progress=100,
                    message=f"Hoàn tất chỉnh sửa & đã lưu vào thư mục: {saved.name}",
                    title=f"Edited_{d.name}",
                    output_url=f"/api/editor/{d.name}/edited.mp4?v={int(ed_mp4.stat().st_mtime)}",
                    download_url=f"/api/editor/{d.name}/edited.mp4?download=true",
                    saved_disk_path=str(saved),
                )

    def get_job(self, edit_id: str) -> Optional[EditJobStatus]:
        return self.jobs.get(edit_id)

    def list_jobs(self) -> list[EditJobStatus]:
        return sorted(self.jobs.values(), key=lambda x: x.edit_id, reverse=True)[:20]

    def start_edit(
        self,
        source_video: Path,
        opts: VideoEditOptions,
        logo_path: Optional[Path] = None,
        bgm_path: Optional[Path] = None,
    ) -> EditJobStatus:
        edit_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
        wdir = EDITS_DIR / edit_id
        wdir.mkdir(parents=True, exist_ok=True)

        job = EditJobStatus(
            edit_id=edit_id,
            status="running",
            progress=12,
            message="Đang xoá watermark, gắn logo mới & dựng hiệu ứng video...",
            title=opts.title or source_video.stem,
        )
        self.jobs[edit_id] = job
        self._save(job)
        asyncio.create_task(self._run(edit_id, wdir, source_video, opts, logo_path, bgm_path))
        return job

    async def _run(
        self,
        edit_id: str,
        wdir: Path,
        source_video: Path,
        opts: VideoEditOptions,
        logo_path: Optional[Path],
        bgm_path: Optional[Path],
    ) -> None:
        job = self.jobs[edit_id]
        try:
            out_mp4 = await asyncio.to_thread(
                process_video_edit, source_video, wdir, opts, logo_path, bgm_path
            )
            saved_disk = await asyncio.to_thread(
                save_to_output_folder, out_mp4, "edited", job.title
            )
            ts_q = int(time.time())
            job.output_url = f"/api/editor/{edit_id}/edited.mp4?v={ts_q}"
            job.download_url = f"/api/editor/{edit_id}/edited.mp4?download=true"
            job.saved_disk_path = str(saved_disk)
            job.status = "completed"
            job.progress = 100
            job.message = f"Hoàn tất chỉnh sửa & đã lưu vào thư mục: {saved_disk.name}"
            self._save(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi: {exc}"
            self._save(job)


editor_manager = VideoEditorManager()
