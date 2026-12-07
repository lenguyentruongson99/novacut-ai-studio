from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

from .config import JOBS_DIR, TARGET_LANG_MAP
from .downloader import download_video_from_url
from .dubber import build_dubbed_audio
from .hardsub_ocr import (
    _parse_srt_content,
    deduplicate_subtitle_segments,
    extract_embedded_subtitle_stream,
    proofread_subtitle_segments,
    refine_segments_with_onscreen_ocr,
)
from .media_utils import extract_audio_wav, fast_copy_file, get_media_info, normalize_video_to_mp4
from .schemas import JobOptions, JobStatusResponse, SegmentItem, SocialPostPack
from .storage_manager import save_to_output_folder
from .subtitles import render_final_video, write_all_subtitle_tracks, write_styled_ass
from .transcriber import prepare_clean_asr_audio_16k, transcribe_audio
from .translator import _translate_single_free, translate_segments


def build_social_post_pack(title: str, segments: list[SegmentItem], target_lang: str) -> SocialPostPack:
    """Generate a ready-to-copy summary, 3 catchy titles, and SEO hashtags in the target language."""
    lines = [s.vi_text.strip() for s in segments if s.vi_text.strip()]
    lead = " ".join(lines[:4])[:280]
    translated_title = _translate_single_free(title, target_lang, "auto") if title else ""
    base_t = translated_title or (lines[0][:55] if lines else title)

    if target_lang == "vi":
        titles = [
            f"🔥 {base_t} — Xem đến cuối cực cuốn!",
            f"✨ Giải mã chi tiết: {base_t} (Bản Lồng Tiếng Chuẩn)",
            f"🎬 Tóm tắt & Phân tích nhanh: {base_t}",
        ]
        tags = "#xuhuong #bilibili #vietsub #longtiengAI #review #kienthuc #viral #reels"
    elif target_lang == "en":
        titles = [
            f"🔥 {base_t} — Watch Till The End!",
            f"✨ Full Breakdown: {base_t} (English Dub & Sub)",
            f"🎬 Must-Watch Highlight: {base_t}",
        ]
        tags = "#trending #viral #shorts #aidubbing #bilibili #mustwatch #fyp"
    elif target_lang == "th":
        titles = [
            f"🔥 {base_t} — ดูจบเข้าใจทันที!",
            f"✨ พากย์ไทยจัดเต็ม: {base_t}",
            f"🎬 ไฮไลท์เด็ดห้ามพลาด: {base_t}",
        ]
        tags = "#พากย์ไทย #ไวรัล #ฟีด #ซับไทย #คลิปเด็ด #tiktokthailand"
    elif target_lang == "es":
        titles = [
            f"🔥 {base_t} — ¡Increíble de principio a fin!",
            f"✨ Doblaje al Español: {base_t}",
            f"🎬 Resumen imperdible: {base_t}",
        ]
        tags = "#viral #tendencia #parati #doblaje #subespanol #shorts"
    else:
        titles = [f"🔥 {base_t}", f"✨ {base_t} (HD)", f"🎬 {base_t}"]
        tags = f"#viral #trending #{target_lang} #shorts"

    return SocialPostPack(summary=lead, titles=titles, hashtags=tags)


_VI_UNIQUE_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯắằẳẵặấầẩẫậếềểễệốồổỗộớờởỡợứừửữựỳỷỹỵ]"
)


def _detect_srt_text_lang(segments: list[SegmentItem]) -> str:
    """Lightweight script/orthography detector so an already-translated .SRT (e.g. Vietnamese) is dubbed 100% verbatim!"""
    sample = " ".join(s.orig_text for s in segments[:30] if s.orig_text)
    if not sample.strip():
        return "auto"
    if len(_VI_UNIQUE_DIACRITIC_RE.findall(sample)) >= 2:
        return "vi"
    if len(re.findall(r"[\u0e00-\u0e7f]", sample)) >= 3:
        return "th"
    if len(re.findall(r"[\u0e80-\u0eff]", sample)) >= 3:
        return "lo"
    if len(re.findall(r"[\u1780-\u17ff]", sample)) >= 3:
        return "km"
    if len(re.findall(r"[\u1000-\u109f]", sample)) >= 3:
        return "my"
    if len(re.findall(r"[\u3040-\u30ff]", sample)) >= 2:
        return "ja"
    if len(re.findall(r"[\uac00-\ud7af]", sample)) >= 2:
        return "ko"
    if len(re.findall(r"[\u4e00-\u9fff]", sample)) >= 2:
        return "zh"
    if len(re.findall(r"[\u0400-\u04ff]", sample)) >= 3:
        return "ru"
    if len(re.findall(r"[\u0600-\u06ff]", sample)) >= 3:
        return "ar"
    if len(re.findall(r"[\u0900-\u097f]", sample)) >= 3:
        return "hi"
    return "auto"


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, JobStatusResponse] = {}
        self._queue_sem = asyncio.Semaphore(1)
        self._load_existing_jobs()

    def _job_dir(self, job_id: str) -> Path:
        d = JOBS_DIR / job_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_state(self, job: JobStatusResponse) -> None:
        state_path = self._job_dir(job.job_id) / "job.json"
        state_path.write_text(job.model_dump_json(indent=2), encoding="utf-8")

    def _load_existing_jobs(self) -> None:
        for jfile in sorted(JOBS_DIR.glob("*/job.json"), reverse=True)[:30]:
            try:
                data = json.loads(jfile.read_text(encoding="utf-8"))
                job = JobStatusResponse.model_validate(data)
                if job.status in ("queued", "running"):
                    job.status = "failed"
                    job.error = "Tiến trình bị gián đoạn do máy chủ khởi động lại."
                    self._save_state(job)
                self.jobs[job.job_id] = job
            except Exception:
                continue

    def _update(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        step: Optional[str] = None,
        progress: Optional[int] = None,
        message: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        if status is not None:
            job.status = status  # type: ignore[assignment]
        if step is not None:
            job.step = step
        if progress is not None:
            job.progress = max(0, min(100, progress))
        if message is not None:
            job.message = message
        if error is not None:
            job.error = error
        self._save_state(job)

    def create_job(self, options: JobOptions, title: str = "Đang chờ xử lý...", source_url: Optional[str] = None) -> JobStatusResponse:
        job_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
        self._job_dir(job_id)
        job = JobStatusResponse(
            job_id=job_id,
            status="queued",
            step="init",
            progress=1,
            message="Đang xếp hàng chờ xử lý...",
            title=title,
            source_url=source_url,
            options=options,
        )
        self.jobs[job_id] = job
        self._save_state(job)
        return job

    def list_jobs(self) -> list[JobStatusResponse]:
        return sorted(self.jobs.values(), key=lambda j: j.job_id, reverse=True)[:25]

    def get_job(self, job_id: str) -> Optional[JobStatusResponse]:
        return self.jobs.get(job_id)

    def mark_rerender_queued(self, job_id: str) -> None:
        self._update(
            job_id,
            status="queued",
            step="dub",
            progress=62,
            message="Đang chuẩn bị lồng tiếng & xuất video theo bản Phụ đề...",
            error="",
        )
        job = self.jobs.get(job_id)
        if job:
            job.error = None
            self._save_state(job)

    async def run_url_job(self, job_id: str, raw_url: str) -> None:
        async with self._queue_sem:
            job = self.jobs[job_id]
            job_dir = self._job_dir(job_id)
            try:
                self._update(job_id, status="running", step="download", progress=3, message="Đang kết nối và tải video gốc...")

                def _dl_prog(pct: int, msg: str) -> None:
                    self._update(job_id, step="download", progress=3 + int(pct * 0.22), message=msg)

                dl_res = await asyncio.to_thread(
                    download_video_from_url,
                    raw_url,
                    job_dir,
                    job.options.prefer_bilibili_cc,
                    _dl_prog,
                )
                source_mp4 = normalize_video_to_mp4(dl_res["video_path"], job_dir / "source.mp4")
                job.title = dl_res["title"]
                job.source_url = dl_res["clean_url"]
                job.orig_video_url = f"/api/jobs/{job_id}/media/source.mp4"
                self._save_state(job)

                await self._process_downloaded_video(
                    job_id=job_id,
                    source_mp4=source_mp4,
                    pre_segments=dl_res.get("cc_segments") or [],
                    pre_lang=dl_res.get("cc_lang") or "auto",
                )
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    step="error",
                    message=f"Lỗi: {exc}",
                    error=str(exc),
                )

    async def run_upload_job(self, job_id: str, uploaded_path: Path, original_name: str) -> None:
        async with self._queue_sem:
            job = self.jobs[job_id]
            job_dir = self._job_dir(job_id)
            try:
                self._update(job_id, status="running", step="download", progress=8, message="Đang chuẩn hoá tệp video tải lên...")
                def _norm_prog(pct: int, msg: str) -> None:
                    self._update(job_id, step="download", progress=8 + int(pct * 0.16), message=msg)

                source_mp4 = await asyncio.to_thread(normalize_video_to_mp4, uploaded_path, job_dir / "source.mp4", _norm_prog)
                if uploaded_path != source_mp4 and uploaded_path.exists():
                    uploaded_path.unlink(missing_ok=True)
                job.title = Path(original_name).stem or "Video tải lên"
                job.orig_video_url = f"/api/jobs/{job_id}/media/source.mp4"
                self._save_state(job)

                await self._process_downloaded_video(job_id=job_id, source_mp4=source_mp4, pre_segments=[], pre_lang="auto")
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    step="error",
                    message=f"Lỗi: {exc}",
                    error=str(exc),
                )

    async def _process_downloaded_video(
        self,
        job_id: str,
        source_mp4: Path,
        pre_segments: list[SegmentItem],
        pre_lang: str = "auto",
    ) -> None:
        job = self.jobs[job_id]
        job_dir = self._job_dir(job_id)

        media_info = await asyncio.to_thread(get_media_info, source_mp4)
        job.duration = round(float(media_info["duration"]), 2)
        self._save_state(job)

        custom_srt_raw = (job.options.custom_srt_text or "").strip()
        used_custom_srt = False
        if custom_srt_raw:
            parsed_custom = _parse_srt_content(custom_srt_raw)
            if parsed_custom:
                pre_segments = parsed_custom
                used_custom_srt = True
                det_srt_lg = _detect_srt_text_lang(parsed_custom)
                pre_lang = det_srt_lg if det_srt_lg != "auto" else (job.options.source_lang or "auto")

        if not pre_segments and job.options.prefer_bilibili_cc:
            embedded = await asyncio.to_thread(extract_embedded_subtitle_stream, source_mp4)
            if embedded:
                pre_segments = embedded

        if pre_segments:
            segments = pre_segments
            job.detected_language = pre_lang if pre_lang and pre_lang != "auto" else (job.options.source_lang or "auto")
            self._update(job_id, step="transcribe", progress=52, message=f"Đã trích xuất {len(segments)} câu phụ đề gốc chuẩn xác!")
        else:
            if not media_info["has_audio"]:
                raise RuntimeError("Video này không có luồng âm thanh để nhận diện giọng nói.")

            self._update(job_id, step="transcribe", progress=24, message="🎧 Đang tách lọc giọng nói/hát sạch khỏi nhạc nền cho AI Nghe chuẩn...")
            wav_16k = job_dir / "speech_16k.wav"
            await asyncio.to_thread(
                prepare_clean_asr_audio_16k,
                source_mp4,
                wav_16k,
                job_dir / "orig_44k.wav",
            )

            def _stt_prog(pct: int, msg: str) -> None:
                self._update(job_id, step="transcribe", progress=26 + int(pct * 0.21), message=msg)

            segments, detected_lang = await asyncio.to_thread(
                transcribe_audio,
                wav_16k,
                job.duration,
                job.options.whisper_model,
                job.options.source_lang,
                _stt_prog,
            )
            job.detected_language = detected_lang

            # Layer 3: Apple Vision On-Screen Hardsub Verification + Gap Hardsub Recovery (even if segments == []!)
            if job.options.ocr_hardsub_mode != "whisper_only":
                def _ocr_prog(pct: int, msg: str) -> None:
                    self._update(job_id, step="transcribe", progress=48 + int(pct * 0.06), message=msg)

                segments, rep_cnt = await asyncio.to_thread(
                    refine_segments_with_onscreen_ocr,
                    source_mp4,
                    segments,
                    job.detected_language,
                    job.options.ocr_hardsub_mode == "prefer_ocr",
                    _ocr_prog,
                    job.duration,
                )
                if rep_cnt > 0:
                    self._update(
                        job_id,
                        step="transcribe",
                        progress=54,
                        message=f"👁️ Đã đối chiếu & bổ sung {rep_cnt} câu theo đúng Phụ đề gốc trên hình!",
                    )

        if segments:
            segments = await asyncio.to_thread(
                proofread_subtitle_segments,
                segments,
                job.detected_language or "auto",
                True,
            )
            segments = deduplicate_subtitle_segments(segments)

        if not segments:
            raise RuntimeError("Không phát hiện lời thoại nào trong video để dịch.")

        job.segments = segments
        target_name = TARGET_LANG_MAP.get(job.options.target_lang, TARGET_LANG_MAP["vi"])["name"]

        # If user uploaded a custom .SRT already written in the target language, lock it 100% verbatim for voiceover!
        if used_custom_srt and job.detected_language == job.options.target_lang:
            for seg in job.segments:
                seg.vi_text = seg.orig_text
                seg.extra_translations[job.options.target_lang] = seg.orig_text
            if any(lg != job.options.target_lang for lg in job.options.extra_sub_langs):
                saved_verbatim = [s.orig_text for s in job.segments]
                job.segments = await asyncio.to_thread(
                    translate_segments,
                    job.segments,
                    job.options,
                    job.detected_language,
                    None,
                )
                for seg, vb in zip(job.segments, saved_verbatim):
                    seg.vi_text = vb
                    seg.extra_translations[job.options.target_lang] = vb
        else:
            self._update(job_id, step="translate", progress=56, message=f"Đang dịch {len(segments)} câu thoại sang {target_name}...")

            def _tr_prog(pct: int, msg: str) -> None:
                self._update(job_id, step="translate", progress=56 + int(pct * 0.14), message=msg)

            job.segments = await asyncio.to_thread(
                translate_segments,
                job.segments,
                job.options,
                job.detected_language,
                _tr_prog,
            )
        self._save_state(job)

        await self._synthesize_and_render(job_id, source_mp4, media_info)

    async def rerender_job(self, job_id: str, updated_segments: list[SegmentItem], updated_options: JobOptions) -> None:
        async with self._queue_sem:
            job = self.jobs[job_id]
            job_dir = self._job_dir(job_id)
            source_mp4 = job_dir / "source.mp4"
            if not source_mp4.exists():
                raise RuntimeError("Không còn tệp video gốc để xuất lại.")

            try:
                prev_target = job.options.target_lang
                job.segments = updated_segments
                job.options = updated_options
                job.error = None

                missing_extra = [
                    lg for lg in updated_options.extra_sub_langs
                    if lg in TARGET_LANG_MAP and lg != updated_options.target_lang
                    and not all(s.extra_translations.get(lg) for s in job.segments)
                ]
                if updated_options.target_lang != prev_target or missing_extra:
                    self._update(job_id, status="running", step="translate", progress=60, message="Đang dịch bổ sung sang ngôn ngữ mới...")
                    if updated_options.target_lang != prev_target:
                        job.segments = await asyncio.to_thread(
                            translate_segments,
                            job.segments,
                            updated_options,
                            job.detected_language or "auto",
                            None,
                        )
                    else:
                        saved_primary = [s.vi_text for s in job.segments]
                        job.segments = await asyncio.to_thread(
                            translate_segments,
                            job.segments,
                            updated_options,
                            job.detected_language or "auto",
                            None,
                        )
                        for seg, pv in zip(job.segments, saved_primary):
                            seg.vi_text = pv
                            seg.extra_translations[updated_options.target_lang] = pv
                else:
                    for seg in job.segments:
                        seg.extra_translations[updated_options.target_lang] = seg.vi_text

                self._update(job_id, status="running", step="dub", progress=72, message="Đang cập nhật bản lồng tiếng & phụ đề mới...")

                if updated_options.output_mode == "sub_only":
                    for seg in job.segments:
                        seg.dub_start = None
                        seg.dub_end = None

                tts_dir = job_dir / "tts_clips"
                if tts_dir.exists():
                    shutil.rmtree(tts_dir, ignore_errors=True)

                media_info = await asyncio.to_thread(get_media_info, source_mp4)
                await self._synthesize_and_render(job_id, source_mp4, media_info)
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    step="error",
                    message=f"Lỗi khi xuất lại video: {exc}",
                    error=str(exc),
                )

    async def _synthesize_and_render(self, job_id: str, source_mp4: Path, media_info: dict) -> None:
        job = self.jobs[job_id]
        job_dir = self._job_dir(job_id)
        use_dub = job.options.output_mode in ("dub_only", "dub_and_sub")

        dubbed_wav: Optional[Path] = None
        if use_dub:
            self._update(job_id, step="dub", progress=73, message="Đang tạo giọng lồng tiếng AI tự nhiên...")

            def _dub_prog(pct: int, msg: str) -> None:
                self._update(job_id, step="dub", progress=73 + int(pct * 0.17), message=msg)

            dubbed_wav = await build_dubbed_audio(
                source_video=source_mp4,
                segments=job.segments,
                options=job.options,
                job_dir=job_dir,
                has_orig_audio=bool(media_info["has_audio"]),
                video_duration=float(media_info["duration"]),
                progress_cb=_dub_prog,
            )

        self._update(job_id, step="render", progress=91, message="Đang dựng khung hình, phụ đề đa ngữ & gợi ý tiêu đề đăng kênh...")

        cache_bust = int(time.time())
        tracks = await asyncio.to_thread(
            write_all_subtitle_tracks,
            job_id,
            job.segments,
            job_dir,
            job.options,
            use_dub,
            cache_bust,
        )
        job.subtitle_tracks = tracks

        ass_path: Optional[Path] = None
        if job.options.output_mode in ("sub_only", "dub_and_sub") or bool((job.options.watermark_text or "").strip()):
            ass_path = await asyncio.to_thread(
                write_styled_ass,
                job.segments,
                job_dir,
                job.options,
                int(media_info["width"]),
                int(media_info["height"]),
                use_dub,
                float(media_info["duration"]),
            )

        render_base_pct = 90 if use_dub else 74

        def _render_prog(pct: int, msg: str) -> None:
            span = 99 - render_base_pct
            self._update(job_id, step="render", progress=render_base_pct + int(pct * span / 100), message=msg)

        await asyncio.to_thread(
            render_final_video,
            source_mp4,
            job_dir,
            job.options,
            dubbed_wav,
            ass_path,
            float(media_info["duration"]),
            _render_prog,
        )

        job.social_pack = await asyncio.to_thread(
            build_social_post_pack,
            job.title,
            job.segments,
            job.options.target_lang or "vi",
        )

        primary_lg = job.options.target_lang or "vi"
        out_mp4_path = job_dir / "output.mp4"
        if out_mp4_path.exists():
            saved_out = await asyncio.to_thread(
                save_to_output_folder,
                out_mp4_path,
                "translated",
                f"{job.title}_{primary_lg.upper()}",
            )
            job.saved_disk_path = str(saved_out)
            prim_srt_file = job_dir / f"subtitles_{primary_lg}.srt"
            if prim_srt_file.exists():
                await asyncio.to_thread(
                    save_to_output_folder,
                    prim_srt_file,
                    "translated",
                    f"{job.title}_{primary_lg.upper()}",
                )

        job.output_video_url = f"/api/jobs/{job_id}/media/output.mp4?v={cache_bust}"
        job.srt_vi_url = f"/api/jobs/{job_id}/media/subtitles_{primary_lg}.srt?v={cache_bust}"
        job.srt_bilingual_url = f"/api/jobs/{job_id}/media/subtitles_bilingual.srt?v={cache_bust}"
        self._update(
            job_id,
            status="completed",
            step="done",
            progress=100,
            message="Hoàn tất! Video, bộ phụ đề đa ngôn ngữ & gợi ý tiêu đề đăng bài đã sẵn sàng.",
        )

    def delete_job(self, job_id: str, delete_saved_file: bool = True) -> bool:
        job = self.jobs.pop(job_id, None)
        jdir = JOBS_DIR / job_id
        if jdir.exists():
            shutil.rmtree(jdir, ignore_errors=True)
        if job and delete_saved_file and job.saved_disk_path:
            try:
                sp = Path(job.saved_disk_path).expanduser().resolve()
                if sp.is_file():
                    sp.unlink(missing_ok=True)
            except Exception:
                pass
        return job is not None

    def clear_all_jobs(self, delete_saved_files: bool = False) -> int:
        ids = list(self.jobs.keys())
        for jid in ids:
            self.delete_job(jid, delete_saved_file=delete_saved_files)
        return len(ids)

    def prune_by_saved_path(self, abs_path: str) -> None:
        target = str(Path(abs_path).expanduser().resolve())
        for k in [
            jid for jid, j in self.jobs.items()
            if j.saved_disk_path and str(Path(j.saved_disk_path).expanduser().resolve()) == target
        ]:
            self.delete_job(k, delete_saved_file=False)


job_manager = JobManager()
