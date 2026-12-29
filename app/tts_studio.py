from __future__ import annotations

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import re
import shutil
import time
from typing import Literal, Optional
import uuid

import edge_tts
import numpy as np
from pydantic import BaseModel, Field
import soundfile as sf

from .config import SUPPORTED_VOICES, WORKSPACE_DIR, ensure_ffmpeg, resolve_edge_voice_preset
from .dubber import _compute_segment_prosody, _master_voice_audio, _prepare_expressive_tts_text
from .media_utils import run_cmd
from .storage_manager import save_to_output_folder

TTS_DIR = WORKSPACE_DIR / "tts_jobs"
TTS_DIR.mkdir(parents=True, exist_ok=True)
SAMPLE_RATE = 44100


class TTSGenerateRequest(BaseModel):
    title: str = "Giọng Đọc AI TTS"
    text: str
    lang: str = "vi"
    voice_id: str = "vi-VN-HoaiMyNeural"
    dialogue_mode: bool = False
    rate_pct: int = Field(default=0, ge=-45, le=65)
    pitch_hz: int = Field(default=0, ge=-25, le=25)
    pause_ms: int = Field(default=260, ge=50, le=1500)
    bgm_style: Literal["none", "warm", "cinematic", "upbeat"] = "none"
    bgm_volume: float = Field(default=0.16, ge=0.0, le=0.7)


class TTSJobStatus(BaseModel):
    tts_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = 0
    message: str = ""
    title: str = ""
    lang: str = "vi"
    voice_id: str = ""
    duration: float = 0.0
    sentence_count: int = 0
    mp3_url: Optional[str] = None
    wav_url: Optional[str] = None
    srt_url: Optional[str] = None
    saved_mp3_path: Optional[str] = None
    saved_srt_path: Optional[str] = None
    error: Optional[str] = None


def _fmt_srt_ts(sec: float) -> str:
    sec = max(0.0, sec)
    ms = int(round((sec - int(sec)) * 1000))
    tot = int(sec)
    if ms >= 1000:
        ms -= 1000
        tot += 1
    h, rem = divmod(tot, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _pick_gender_voice(lang: str, gender: str, fallback: str) -> str:
    for v in SUPPORTED_VOICES:
        if v["lang"] == lang and v.get("gender") == gender:
            return v["id"]
    return fallback


def script_lines(raw_text: str) -> list[str]:
    """Do not read SRT timecodes/indices aloud, but preserve numbers in the script."""
    lines = (raw_text or "").lstrip("\ufeff").splitlines()
    timecode = re.compile(r"^\s*\d{1,2}:\d{2}:\d{2}[,.]\d+\s*-->")
    return [
        line.strip() for i, line in enumerate(lines)
        if line.strip() and not timecode.match(line)
        and not (line.strip().isdigit() and i + 1 < len(lines) and timecode.match(lines[i + 1]))
    ]


def _split_script_into_items(raw_text: str, lang: str, primary_voice: str, dialogue_mode: bool) -> list[tuple[str, str]]:
    """
    Split arbitrarily long scripts (supports 50,000+ characters!) into natural sentence chunks,
    recognizing optional [Nữ]: / [Nam]: / [Female]: / [Male]: speaker tags.
    """
    female_v = _pick_gender_voice(lang, "female", primary_voice)
    male_v = _pick_gender_voice(lang, "male", primary_voice)

    items: list[tuple[str, str]] = []
    role_re = re.compile(r"^\s*\[?(nữ|nu|female|girl|mc|nam|male|boy)\]?\s*[:\-]\s*(.+)$", re.IGNORECASE)

    paragraphs = script_lines(raw_text)
    for p_idx, para in enumerate(paragraphs):
        cur_voice = primary_voice
        m = role_re.match(para)
        if m:
            tag = m.group(1).lower()
            para = m.group(2).strip()
            cur_voice = male_v if tag in ("nam", "male", "boy") else female_v
        elif dialogue_mode:
            cur_voice = female_v if p_idx % 2 == 0 else male_v

        # Split long paragraphs cleanly at sentence boundaries (. ! ? 。 ！ ？ ;)
        sents = re.split(r"(?<=[\.\!\?。！？；;])\s+", para)
        buf = ""
        for st in sents:
            st = st.strip()
            if not st:
                continue
            if len(buf) + len(st) + 1 <= 260:
                buf = f"{buf} {st}".strip() if buf else st
            else:
                if buf:
                    items.append((cur_voice, buf))
                # If a single unpunctuated clause exceeds 260 chars, split at commas/spaces
                while len(st) > 280:
                    cut = st.rfind(" ", 0, 260)
                    if cut < 60:
                        cut = 260
                    items.append((cur_voice, st[:cut].strip()))
                    st = st[cut:].strip()
                buf = st
        if buf:
            items.append((cur_voice, buf))

    return items


def _synth_bgm_block(num_samples: int, offset_samples: int, style: str) -> np.ndarray:
    t = (np.arange(num_samples, dtype=np.float32) + offset_samples) / SAMPLE_RATE
    if style == "upbeat":
        freqs = (196.0, 246.94, 293.66, 392.0)
        pulse = 0.65 + 0.35 * np.sin(2 * np.pi * 2.0 * t)
    elif style == "cinematic":
        freqs = (110.0, 130.81, 164.81, 220.0)
        pulse = 0.8 + 0.2 * np.sin(2 * np.pi * 0.25 * t)
    else:  # warm
        freqs = (130.81, 164.81, 196.0, 246.94)
        pulse = 0.85 + 0.15 * np.sin(2 * np.pi * 0.35 * t)

    l_ch = sum(0.22 * np.sin(2 * np.pi * f * t + 0.2 * i) for i, f in enumerate(freqs)) * pulse
    r_ch = sum(0.22 * np.sin(2 * np.pi * (f * 1.002) * t + 0.5 * i) for i, f in enumerate(freqs)) * pulse
    return np.column_stack([l_ch.astype(np.float32), r_ch.astype(np.float32)])


async def synthesize_phrase(
    idx: int, text: str, voice: str, lang: str, rate: int, pitch_hz: int,
    wav: Path, ffmpeg: str,
) -> None:
    """Only publish a phrase after the service completes and the file decodes."""
    spoken = _prepare_expressive_tts_text(text, lang) or text
    dyn_rate, pitch, volume, _, gain = _compute_segment_prosody(
        text=spoken, seg_idx=idx, energy_ratio=1.0, base_rate=rate, emotion_style="auto_expressive"
    )
    adjusted = max(-20, min(20, int(pitch.replace("Hz", "")) + pitch_hz))
    v_id, speed, tone = resolve_edge_voice_preset(voice, dyn_rate, f"{adjusted:+d}Hz")
    mp3 = wav.with_suffix(".mp3")
    for attempt in range(3):
        try:
            comm = edge_tts.Communicate(text=spoken, voice=v_id, rate=speed, pitch=tone, volume=volume)
            await comm.save(str(mp3))
            if not mp3.is_file() or mp3.stat().st_size <= 100:
                raise ValueError("Đoạn thu trống.")
            await asyncio.to_thread(run_cmd, [
                ffmpeg, "-y", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-acodec", "pcm_s16le", str(wav),
            ])
            audio, _ = await asyncio.to_thread(sf.read, str(wav), dtype="float32")
            if not audio.size:
                raise ValueError("Không giải mã được giọng đọc.")
            break
        except Exception as exc:
            if attempt == 2:
                raise RuntimeError(f"Không tạo được giọng đọc câu {idx + 1} sau 3 lần thử. Kiểm tra kết nối và giọng đã chọn.") from exc
            await asyncio.sleep(0.5 * (attempt + 1))
        finally:
            # A cancelled decoder can still hold this temporary file open on Windows.
            with suppress(PermissionError):
                mp3.unlink(missing_ok=True)
    mono = await asyncio.to_thread(_master_voice_audio, audio, gain)
    await asyncio.to_thread(sf.write, str(wav), np.column_stack([mono, mono]), SAMPLE_RATE, subtype="PCM_16")


async def run_speech_tasks(coroutines) -> None:
    # A failed sentence must not leave other workers rewriting a failed job's progress.
    tasks = [asyncio.create_task(coro) for coro in coroutines]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class TTSStudioManager:
    def __init__(self) -> None:
        self.jobs: dict[str, TTSJobStatus] = {}
        self._load_existing()

    def _jdir(self, tts_id: str) -> Path:
        d = TTS_DIR / tts_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save(self, job: TTSJobStatus) -> None:
        (self._jdir(job.tts_id) / "tts.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing(self) -> None:
        for jf in sorted(TTS_DIR.glob("*/tts.json"), reverse=True)[:30]:
            try:
                j = TTSJobStatus.model_validate_json(jf.read_text(encoding="utf-8"))
                if j.status in ("queued", "running"):
                    j.status = "failed"
                    j.error = "Tiến trình bị gián đoạn khi khởi động lại máy chủ."
                self.jobs[j.tts_id] = j
            except Exception:
                continue

    def list_jobs(self) -> list[TTSJobStatus]:
        return sorted(self.jobs.values(), key=lambda x: x.tts_id, reverse=True)[:25]

    def get_job(self, tts_id: str) -> Optional[TTSJobStatus]:
        return self.jobs.get(tts_id)

    def delete_job(self, tts_id: str, delete_saved_file: bool = True) -> bool:
        entry = self.jobs.get(tts_id)
        if not entry or entry.status in ("queued", "running") or Path(tts_id).name != tts_id or tts_id in (".", ".."):
            return False
        job = self.jobs.pop(tts_id, None)
        jdir = TTS_DIR / tts_id
        if jdir.exists():
            shutil.rmtree(jdir, ignore_errors=True)
        if job and delete_saved_file:
            for p_str in (job.saved_mp3_path, job.saved_srt_path):
                if p_str:
                    try:
                        Path(p_str).expanduser().resolve().unlink(missing_ok=True)
                    except Exception:
                        pass
        return job is not None

    def clear_all_jobs(self, delete_saved_files: bool = False) -> int:
        return sum(self.delete_job(key, delete_saved_file=delete_saved_files) for key in list(self.jobs))

    def prune_by_saved_path(self, abs_path: str) -> None:
        target = str(Path(abs_path).expanduser().resolve())
        for tid in [
            k for k, j in self.jobs.items()
            if j.saved_mp3_path and str(Path(j.saved_mp3_path).expanduser().resolve()) == target
        ]:
            self.delete_job(tid, delete_saved_file=False)

    def start_job(self, req: TTSGenerateRequest, bgm_upload_path: Optional[Path] = None) -> TTSJobStatus:
        clean_txt = (req.text or "").strip()
        if not clean_txt:
            raise ValueError("Vui lòng nhập nội dung văn bản cần chuyển thành giọng nói TTS.")

        tts_id = f"tts-{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
        self._jdir(tts_id)
        title = (req.title or clean_txt[:42]).strip() or "Giọng Đọc AI TTS"
        job = TTSJobStatus(
            tts_id=tts_id,
            status="running",
            progress=3,
            message="Đang phân tách câu & khởi tạo phòng thu AI TTS đa luồng...",
            title=title,
            lang=req.lang,
            voice_id=req.voice_id,
        )
        self.jobs[tts_id] = job
        self._save(job)
        asyncio.create_task(self._run(tts_id, req, bgm_upload_path))
        return job

    async def _run(self, tts_id: str, req: TTSGenerateRequest, bgm_upload_path: Optional[Path]) -> None:
        job = self.jobs[tts_id]
        jdir = self._jdir(tts_id)
        clips_dir = jdir / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        try:
            ffmpeg, _ = ensure_ffmpeg()
            items = _split_script_into_items(req.text, req.lang, req.voice_id, req.dialogue_mode)
            if not items:
                raise RuntimeError("Không tìm thấy câu văn hợp lệ để đọc.")

            total = len(items)
            job.sentence_count = total
            sem = asyncio.Semaphore(8)
            done_cnt = 0
            wav_paths: dict[int, Path] = {}

            async def _synth_idx(idx: int, voice: str, sentence: str) -> None:
                nonlocal done_cnt
                wav_p = clips_dir / f"c_{idx:04d}.wav"
                async with sem:
                    await synthesize_phrase(idx, sentence, voice, req.lang, req.rate_pct, req.pitch_hz, wav_p, ffmpeg)
                    wav_paths[idx] = wav_p
                done_cnt += 1
                job.progress = min(84, max(5, int(done_cnt * 82 / total)))
                job.message = f"Đang tổng hợp giọng đọc AI ({done_cnt}/{total} đoạn • {job.progress}%)..."
                self._save(job)

            await run_speech_tasks(_synth_idx(i, v, s) for i, (v, s) in enumerate(items))

            job.progress = 88
            job.message = "Đang ghép luồng âm thanh chất lượng cao 320kbps & xuất phụ đề .SRT..."
            self._save(job)

            def _assemble() -> tuple[Path, Path, Path, float]:
                out_wav = jdir / "tts_output.wav"
                out_mp3 = jdir / "tts_output.mp3"
                out_srt = jdir / "tts_subtitles.srt"

                bgm_wav_prep: Optional[Path] = None
                if bgm_upload_path and bgm_upload_path.exists():
                    bgm_wav_prep = jdir / "bgm_44k.wav"
                    run_cmd([ffmpeg, "-y", "-i", str(bgm_upload_path), "-ac", "2", "-ar", str(SAMPLE_RATE), "-acodec", "pcm_s16le", str(bgm_wav_prep)])

                pause_frames = int((req.pause_ms / 1000.0) * SAMPLE_RATE)
                pause_arr = np.zeros((pause_frames, 2), dtype=np.float32)

                srt_blocks: list[str] = []
                cursor_frames = 0

                bgm_sf = sf.SoundFile(str(bgm_wav_prep), "r") if (bgm_wav_prep and bgm_wav_prep.exists()) else None
                try:
                    with sf.SoundFile(str(out_wav), "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16") as f_out:
                        for idx, (_, sentence) in enumerate(items):
                            wp = wav_paths.get(idx)
                            if not wp or not wp.exists():
                                continue
                            seg_audio, _ = sf.read(str(wp), dtype="float32", always_2d=True)
                            # Trim leading/trailing digital silence gently
                            mono_abs = np.max(np.abs(seg_audio), axis=1)
                            act = np.where(mono_abs > 0.004)[0]
                            if act.size > 0:
                                s0 = max(0, int(act[0]) - int(0.02 * SAMPLE_RATE))
                                s1 = min(seg_audio.shape[0], int(act[-1]) + int(0.03 * SAMPLE_RATE))
                                seg_audio = seg_audio[s0:s1]

                            seg_frames = seg_audio.shape[0]
                            if seg_frames == 0:
                                continue

                            t_start = cursor_frames / float(SAMPLE_RATE)
                            t_end = (cursor_frames + seg_frames) / float(SAMPLE_RATE)
                            srt_blocks.append(f"{len(srt_blocks) + 1}\n{_fmt_srt_ts(t_start)} --> {_fmt_srt_ts(t_end)}\n{sentence}\n")

                            chunk = np.vstack([seg_audio, pause_arr])
                            c_len = chunk.shape[0]

                            if bgm_sf is not None:
                                bgm_part = bgm_sf.read(c_len, dtype="float32", always_2d=True)
                                while bgm_part.shape[0] < c_len:
                                    bgm_sf.seek(0)
                                    more = bgm_sf.read(c_len - bgm_part.shape[0], dtype="float32", always_2d=True)
                                    if more.shape[0] == 0:
                                        break
                                    bgm_part = np.vstack([bgm_part, more])
                                chunk = np.clip(chunk + bgm_part[:c_len] * float(req.bgm_volume), -0.98, 0.98)
                            elif req.bgm_style != "none":
                                bgm_synth = _synth_bgm_block(c_len, cursor_frames, req.bgm_style)
                                chunk = np.clip(chunk + bgm_synth * float(req.bgm_volume), -0.98, 0.98)

                            f_out.write(chunk)
                            cursor_frames += c_len
                finally:
                    if bgm_sf is not None:
                        bgm_sf.close()

                out_srt.write_text("\n".join(srt_blocks), encoding="utf-8")
                run_cmd([ffmpeg, "-y", "-i", str(out_wav), "-c:a", "libmp3lame", "-b:a", "320k", str(out_mp3)])
                return out_mp3, out_wav, out_srt, round(cursor_frames / float(SAMPLE_RATE), 2)

            out_mp3, out_wav, out_srt, total_dur = await asyncio.to_thread(_assemble)
            saved_mp3 = await asyncio.to_thread(save_to_output_folder, out_mp3, "tts", job.title)
            saved_srt = await asyncio.to_thread(save_to_output_folder, out_srt, "tts", saved_mp3.stem)

            ts_q = int(time.time())
            job.duration = total_dur
            job.mp3_url = f"/api/tts/{tts_id}/file/tts_output.mp3?v={ts_q}"
            job.wav_url = f"/api/tts/{tts_id}/file/tts_output.wav?v={ts_q}"
            job.srt_url = f"/api/tts/{tts_id}/file/tts_subtitles.srt?v={ts_q}"
            job.saved_mp3_path = str(saved_mp3)
            job.saved_srt_path = str(saved_srt)
            job.status = "completed"
            job.progress = 100
            job.message = f"Hoàn tất thu âm TTS ({total_dur}s • {len(items)} câu) & đã lưu: {saved_mp3.name}"
            self._save(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Lỗi TTS: {exc}"
            self._save(job)


tts_manager = TTSStudioManager()
