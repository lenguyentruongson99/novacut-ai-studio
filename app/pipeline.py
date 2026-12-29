from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

from .config import JOBS_DIR, TARGET_LANG_MAP, default_voice_for_lang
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
from .schemas import DubbedVariantInfo, JobOptions, JobStatusResponse, SegmentItem, SocialPostPack
from .storage_manager import find_finished_copy, save_to_output_folder
from .subtitles import render_final_video, write_all_subtitle_tracks, write_styled_ass
from .transcriber import prepare_clean_asr_audio_16k, transcribe_audio
from .translator import _translate_single_free, translate_segments
from .video_editor import register_protected_subtitle_bundle
from .yt_reup_studio import transform_segments_to_fair_use_review


def build_social_post_pack(title: str, segments: list[SegmentItem], target_lang: str, translate_title: bool = True) -> SocialPostPack:
    """Generate a ready-to-copy summary, 3 catchy titles, and SEO hashtags in the target language."""
    lines = [s.vi_text.strip() for s in segments if s.vi_text.strip()]
    lead = " ".join(lines[:4])[:280]
    translated_title = title
    if title and translate_title:
        try:
            translated_title = _translate_single_free(title, target_lang, "auto")
        except Exception:
            # Optional title suggestions must not fail an already exported video.
            translated_title = title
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
        self._resumable_job_ids: list[str] = []
        self._load_existing_jobs()

    def _job_dir(self, job_id: str) -> Path:
        d = JOBS_DIR / job_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_state(self, job: JobStatusResponse) -> None:
        state_path = self._job_dir(job.job_id) / "job.json"
        temporary = state_path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(job.model_dump_json(indent=2), encoding="utf-8")
            temporary.replace(state_path)
        finally:
            temporary.unlink(missing_ok=True)

    def _load_existing_jobs(self) -> None:
        for jfile in sorted(JOBS_DIR.glob("*/job.json"), reverse=True)[:30]:
            try:
                data = json.loads(jfile.read_text(encoding="utf-8"))
                job = JobStatusResponse.model_validate(data)
                if job.status in ("queued", "running"):
                    src_mp4 = jfile.parent / "source.mp4"
                    if src_mp4.is_file() and src_mp4.stat().st_size > 1024:
                        job.status = "running"
                        job.error = None
                        job.message = "Đang tiếp tục xử lý video đã lưu..."
                        self._resumable_job_ids.append(job.job_id)
                    elif job.source_url or self._original_upload(jfile.parent):
                        job.status = "queued"
                        job.error = None
                        job.message = "⚡ Đang tự động chạy tiếp tiến trình..."
                        self._resumable_job_ids.append(job.job_id)
                    else:
                        job.status = "failed"
                        job.error = "Tiến trình bị gián đoạn do máy chủ khởi động lại."
                    self._save_state(job)
                self.jobs[job.job_id] = job
            except Exception:
                continue

    @staticmethod
    def _original_upload(job_dir: Path) -> Optional[Path]:
        return next((p for p in job_dir.iterdir()
                     if p.stem in ("uploaded_raw", "from_vault", "from_dl") and p.is_file()), None)

    def schedule_resumable_jobs(self) -> None:
        ids = list(reversed(self._resumable_job_ids))
        self._resumable_job_ids.clear()
        for jid in ids:
            asyncio.create_task(self.resume_existing_job(jid))

    async def resume_existing_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        job_dir = self._job_dir(job_id)
        source_mp4 = job_dir / "source.mp4"
        ready = source_mp4.is_file() and source_mp4.stat().st_size > 1024
        if ready:
            try:
                info = await asyncio.to_thread(get_media_info, source_mp4)
                ready = bool(info.get("width") and info.get("height"))
            except Exception:
                ready = False
        if ready:
            async with self._queue_sem:
                try:
                    job.status = "running"
                    job.error = None
                    job.orig_video_url = f"/api/jobs/{job_id}/media/source.mp4"
                    self._save_state(job)
                    if job.segments and all(bool((s.vi_text or "").strip()) for s in job.segments):
                        await self._synthesize_and_render(job_id, source_mp4, info)
                    else:
                        await self._process_downloaded_video(job_id, source_mp4, pre_segments=[], pre_lang="auto")
                except Exception as exc:
                    self._update(job_id, status="failed", step="error", message=f"Lỗi: {exc}", error=str(exc))
        else:
            # A restart during normalization may leave only the original upload.
            raw = self._original_upload(job_dir)
            if raw:
                await self.run_upload_job(job_id, raw, job.title + raw.suffix)
            elif job.source_url:
                await self.run_url_job(job_id, job.source_url)
            else:
                self._update(job_id, status="failed", step="error", message="Không còn tệp gốc.", error="Hãy tải lại video gốc.")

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
                    job.options.prefer_bilibili_cc and job.options.output_mode != "frame_only",
                    _dl_prog,
                )
                source_mp4 = await asyncio.to_thread(normalize_video_to_mp4, dl_res["video_path"], job_dir / "source.mp4")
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

        # Standalone Anytime Frame / 2-Color Text / Anti-Copyright Mode (Zero Whisper, Zero Translation, Zero TTS!)
        if job.options.output_mode == "frame_only":
            if custom_srt_raw:
                parsed_custom = _parse_srt_content(custom_srt_raw)
                if parsed_custom:
                    tgt_f = job.options.target_lang or "vi"
                    for seg in parsed_custom:
                        seg.vi_text = seg.orig_text
                        seg.extra_translations[tgt_f] = seg.orig_text
                    job.segments = parsed_custom
                    det_lg = _detect_srt_text_lang(parsed_custom)
                    job.detected_language = det_lg if det_lg != "auto" else "orig"
                else:
                    job.segments = []
                    job.detected_language = "orig"
            else:
                job.segments = []
                job.detected_language = "orig"

            self._update(
                job_id,
                step="render",
                progress=38,
                message="🖼️ Đang dựng khung và chữ theo cài đặt của chế độ độc lập...",
            )
            self._save_state(job)
            await self._synthesize_and_render(job_id, source_mp4, media_info)
            return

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

        # Smart Foreign-Language Promotion: if source video is already in target_lang (e.g. Vietnamese video with target_lang='vi')
        # and the user explicitly selected foreign language(s) in extra_sub_langs (e.g. German 'de', English 'en', Thai 'th'),
        # promote the first chosen foreign language to primary target_lang so it dubs the foreign language instead of repeating Vietnamese!
        foreign_extras = [
            lg for lg in dict.fromkeys(job.options.extra_sub_langs)
            if lg in TARGET_LANG_MAP and lg != job.options.target_lang
        ]
        if (
            not used_custom_srt
            and job.detected_language
            and job.detected_language == job.options.target_lang
            and foreign_extras
        ):
            old_tgt = job.options.target_lang
            new_tgt = foreign_extras[0]
            job.options.target_lang = new_tgt
            job.options.voice_id = default_voice_for_lang(new_tgt)
            job.options.extra_sub_langs = [old_tgt] + [x for x in foreign_extras[1:] if x != old_tgt]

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

        # Optional Fair-Use Movie Critic / 3rd-Person Review Commentary Transformation (satisfies YPP Reused Content rules!)
        if job.options.yt_reup_mode == "full_fair_use_review":
            self._update(job_id, step="translate", progress=68, message="🎬 Đang chuyển thể lời thoại phim sang kịch bản Review & Bình luận ngôi thứ 3 chuẩn Fair-Use...")
            job.segments = await asyncio.to_thread(
                transform_segments_to_fair_use_review,
                job.segments,
                job.title,
                job.options.target_lang,
                None,
            )
            if job.options.viral_frame_preset == "none" and job.options.target_aspect == "original":
                job.options.viral_frame_preset = "yt_review_2color"
                if not job.options.frame_top_text.strip():
                    job.options.frame_top_text = job.title[:68]
                if not job.options.frame_bottom_text.strip():
                    job.options.frame_bottom_text = f"Review & Phân Tích Phim: [{job.title[:36]}] (Fair-Use)"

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
                prev_options = job.options.model_copy(deep=True)
                prev_segments = [s.model_copy(deep=True) for s in job.segments]
                prev_variants = dict(job.dubbed_variants)
                prev_target = prev_options.target_lang
                tgt = updated_options.target_lang or "vi"

                if updated_options.output_mode == "frame_only" or not updated_segments:
                    job.segments = updated_segments
                    job.options = updated_options
                    job.error = None
                    self._update(
                        job_id,
                        status="running",
                        step="render",
                        progress=70,
                        message="🖼️ Đang cập nhật Khung viền, Chữ khung & Khiên chống bản quyền siêu tốc...",
                    )
                    media_info = await asyncio.to_thread(get_media_info, source_mp4)
                    await self._synthesize_and_render(job_id, source_mp4, media_info)
                    return

                # Keep all previously translated/dubbed languages visible in extra_sub_langs chips!
                known_langs = list(
                    dict.fromkeys(
                        ([prev_target] if prev_target and prev_target != tgt else [])
                        + list(updated_options.extra_sub_langs)
                        + [lg for lg in job.dubbed_variants.keys() if lg != tgt]
                    )
                )
                updated_options.extra_sub_langs = [lg for lg in known_langs if lg in TARGET_LANG_MAP and lg != tgt]

                job.segments = updated_segments
                job.options = updated_options
                job.error = None

                # Check whether `updated_segments` ALREADY carries exact subtitle text for `tgt`
                # (either from user editing `#segmentsList` in language `tgt`, or from an already-translated subtitle track!)
                has_ready_tgt_text = tgt in TARGET_LANG_MAP and all(
                    bool((s.extra_translations.get(tgt) or (s.vi_text if tgt == prev_target else "") or "").strip())
                    for s in job.segments
                )
                if has_ready_tgt_text:
                    locked_tgt_lines = [
                        (s.extra_translations.get(tgt) or s.vi_text).strip()
                        for s in job.segments
                    ]
                    for seg, line_txt in zip(job.segments, locked_tgt_lines):
                        seg.vi_text = line_txt
                        seg.extra_translations[tgt] = line_txt

                missing_extra = [
                    lg for lg in updated_options.extra_sub_langs
                    if lg in TARGET_LANG_MAP and lg != tgt
                    and not all(bool((s.extra_translations.get(lg) or "").strip()) for s in job.segments)
                ]

                if not has_ready_tgt_text or missing_extra:
                    self._update(job_id, status="running", step="translate", progress=60, message="Đang dịch bổ sung sang ngôn ngữ đã chọn...")
                    if not has_ready_tgt_text:
                        job.segments = await asyncio.to_thread(
                            translate_segments,
                            job.segments,
                            updated_options,
                            job.detected_language or "auto",
                            None,
                        )
                    else:
                        saved_locked = [s.extra_translations[tgt] for s in job.segments]
                        saved_existing_map = {
                            lg: [s.extra_translations.get(lg, "") for s in job.segments]
                            for lg in updated_options.extra_sub_langs
                            if lg not in missing_extra
                        }
                        temp_opts = updated_options.model_copy(deep=True)
                        temp_opts.extra_sub_langs = missing_extra
                        job.segments = await asyncio.to_thread(
                            translate_segments,
                            job.segments,
                            temp_opts,
                            job.detected_language or "auto",
                            None,
                        )
                        for idx_s, seg in enumerate(job.segments):
                            seg.vi_text = saved_locked[idx_s]
                            seg.extra_translations[tgt] = saved_locked[idx_s]
                            for k_lg, vals in saved_existing_map.items():
                                if idx_s < len(vals) and vals[idx_s]:
                                    seg.extra_translations[k_lg] = vals[idx_s]

                if updated_options.output_mode == "sub_only":
                    for seg in job.segments:
                        seg.dub_start = None
                        seg.dub_end = None

                # Smart Instant Audio Reuse: if existing mixed_dub_{lg}.wav is on disk and only visual options
                # (frames, 2-color text, badge, scrolling ticker, karaoke sub style, flip/rotate, anti-copyright) changed,
                # skip TTS synthesis & mixing completely (0.01s) and jump straight to GPU video rendering!
                can_reuse_dub_langs: set[str] = set()
                if updated_options.output_mode in ("dub_only", "dub_and_sub"):
                    same_bgm_bed = (prev_options.yt_reup_mode != "off") == (updated_options.yt_reup_mode != "off") and (
                        updated_options.yt_reup_mode == "off" or prev_options.yt_bgm_mood == updated_options.yt_bgm_mood
                    )
                    same_voice_cfg = (
                        prev_options.voice_mode == updated_options.voice_mode
                        and prev_options.tts_engine == updated_options.tts_engine
                        and prev_options.emotion_style == updated_options.emotion_style
                        and prev_options.base_speech_rate == updated_options.base_speech_rate
                        and prev_options.vocal_isolation == updated_options.vocal_isolation
                        and abs(float(prev_options.orig_duck_volume) - float(updated_options.orig_duck_volume)) < 0.005
                    )
                    cand_langs = [tgt] + (
                        [lg for lg in updated_options.extra_sub_langs if lg in TARGET_LANG_MAP and lg != tgt]
                        if updated_options.multi_dub_all_langs
                        else []
                    )
                    for c_lg in cand_langs:
                        cand_wav = job_dir / f"mixed_dub_{c_lg}.wav"
                        if not (cand_wav.is_file() and cand_wav.stat().st_size > 1024 and same_bgm_bed):
                            continue
                        if updated_options.reuse_existing_audio_only_visual:
                            can_reuse_dub_langs.add(c_lg)
                            continue
                        prev_v_id = prev_variants[c_lg].voice_id if c_lg in prev_variants else (prev_options.voice_id if c_lg == prev_target else "")
                        want_v_id = updated_options.voice_id if c_lg == tgt else default_voice_for_lang(c_lg)
                        if not (same_voice_cfg and prev_v_id == want_v_id and len(prev_segments) == len(job.segments)):
                            continue
                        same_lines = all(
                            (
                                (ns.extra_translations.get(c_lg) or (ns.vi_text if c_lg == tgt else "")).strip()
                                == (os.extra_translations.get(c_lg) or (os.vi_text if c_lg == prev_target else "")).strip()
                            )
                            and (ns.speaker_gender == os.speaker_gender)
                            and ((ns.emotion_override or "auto") == (os.emotion_override or "auto"))
                            for ns, os in zip(job.segments, prev_segments)
                        )
                        if same_lines:
                            can_reuse_dub_langs.add(c_lg)

                    if tgt in can_reuse_dub_langs and len(prev_segments) == len(job.segments):
                        for ns, os in zip(job.segments, prev_segments):
                            if ns.dub_start is None and os.dub_start is not None:
                                ns.dub_start = os.dub_start
                                ns.dub_end = os.dub_end
                                ns.speed_factor = os.speed_factor

                if can_reuse_dub_langs:
                    self._update(
                        job_id,
                        status="running",
                        step="render",
                        progress=74,
                        message="⚡ Giữ nguyên giọng lồng tiếng sẵn có — Đang cập nhật Khung viền, Ghi chữ & Chống bản quyền siêu tốc...",
                    )
                else:
                    self._update(job_id, status="running", step="dub", progress=70, message="Đang lồng tiếng AI bám chuẩn 100% theo bản Sub...")

                media_info = await asyncio.to_thread(get_media_info, source_mp4)
                await self._synthesize_and_render(job_id, source_mp4, media_info, reusable_dub_langs=can_reuse_dub_langs)
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    step="error",
                    message=f"Lỗi khi xuất lại video: {exc}",
                    error=str(exc),
                )

    async def _synthesize_and_render(
        self,
        job_id: str,
        source_mp4: Path,
        media_info: dict,
        reusable_dub_langs: Optional[set[str]] = None,
    ) -> None:
        job = self.jobs[job_id]
        job_dir = self._job_dir(job_id)
        use_dub = job.options.output_mode in ("dub_only", "dub_and_sub")
        primary_lg = job.options.target_lang or "vi"
        cache_bust = int(time.time())

        for seg in job.segments:
            if seg.extra_translations.get(primary_lg):
                seg.vi_text = seg.extra_translations[primary_lg]
            elif seg.vi_text:
                seg.extra_translations[primary_lg] = seg.vi_text

        if use_dub:
            if job.options.multi_dub_all_langs:
                langs_to_dub = [primary_lg] + [
                    lg for lg in dict.fromkeys(job.options.extra_sub_langs)
                    if lg in TARGET_LANG_MAP and lg != primary_lg
                ]
            else:
                langs_to_dub = [primary_lg]

            n_dubs = len(langs_to_dub)
            primary_timings_snapshot: list[tuple[Optional[float], Optional[float], float]] = []

            for d_idx, lg in enumerate(langs_to_dub):
                lg_name = TARGET_LANG_MAP.get(lg, TARGET_LANG_MAP["vi"])["name"]
                lg_opts = job.options.model_copy(deep=True)
                lg_opts.target_lang = lg
                if lg != primary_lg:
                    lg_opts.voice_id = default_voice_for_lang(lg)

                tts_sub = f"tts_clips_{lg}"
                base_p = 71 + int(d_idx * 26 / max(1, n_dubs))
                span_p = max(4, int(26 / max(1, n_dubs)))

                def _dub_prog(pct: int, msg: str, _bp: int = base_p, _sp: int = span_p, _ln: str = lg_name) -> None:
                    self._update(job_id, step="dub", progress=_bp + int(pct * (_sp * 0.65) / 100), message=f"[{_ln}] {msg}")

                wav_name = f"mixed_dub_{lg}.wav"
                existing_wav = job_dir / wav_name
                if reusable_dub_langs and lg in reusable_dub_langs and existing_wav.is_file() and existing_wav.stat().st_size > 1024:
                    self._update(
                        job_id,
                        step="render",
                        progress=base_p + int(span_p * 0.60),
                        message=f"[{lg_name}] Đang dùng lại âm thanh đã lưu để cập nhật khung và chữ...",
                    )
                    dubbed_wav = existing_wav
                    # If fast_frame_only_no_sub is active and an AAC-encoded output_{lg}.mp4 already exists,
                    # demux its AAC stream in ~0.08s so FFmpeg uses `-c:a copy` (0.00s audio re-encoding)!
                    prev_out_mp4 = job_dir / f"output_{lg}.mp4"
                    cached_m4a = job_dir / f"cached_audio_{lg}.m4a"
                    if lg_opts.fast_frame_only_no_sub and prev_out_mp4.is_file() and prev_out_mp4.stat().st_size > 4096:
                        try:
                            import subprocess as _sp
                            from .config import ensure_ffmpeg as _ef
                            _ff, _ = _ef()
                            await asyncio.to_thread(
                                _sp.run, [_ff, "-y", "-v", "error", "-i", str(prev_out_mp4), "-vn", "-c:a", "copy", str(cached_m4a)],
                                check=True,
                                timeout=20,
                            )
                            if cached_m4a.is_file() and cached_m4a.stat().st_size > 1024:
                                dubbed_wav = cached_m4a
                        except Exception:
                            dubbed_wav = existing_wav
                else:
                    if (job_dir / tts_sub).exists():
                        shutil.rmtree(job_dir / tts_sub, ignore_errors=True)
                    dubbed_wav = await build_dubbed_audio(
                        source_video=source_mp4,
                        segments=job.segments,
                        options=lg_opts,
                        job_dir=job_dir,
                        has_orig_audio=bool(media_info["has_audio"]),
                        video_duration=float(media_info["duration"]),
                        progress_cb=_dub_prog,
                        out_wav_name=wav_name,
                        tts_subdir_name=tts_sub,
                    )

                if lg == primary_lg:
                    primary_timings_snapshot = [(s.dub_start, s.dub_end, s.speed_factor) for s in job.segments]

                ass_lg: Optional[Path] = None
                if not lg_opts.fast_frame_only_no_sub and (
                    lg_opts.output_mode in ("sub_only", "dub_and_sub")
                    or bool((lg_opts.watermark_text or "").strip())
                    or bool((lg_opts.scrolling_ticker_text or "").strip())
                ):
                    ass_lg = await asyncio.to_thread(
                        write_styled_ass,
                        job.segments,
                        job_dir,
                        lg_opts,
                        int(media_info["width"]),
                        int(media_info["height"]),
                        True,
                        float(media_info["duration"]),
                        f"subtitles_{lg}.ass",
                        lg,
                    )

                def _ren_prog(pct: int, msg: str, _bp: int = base_p, _sp: int = span_p, _ln: str = lg_name) -> None:
                    r_start = _bp + int(_sp * 0.65)
                    r_span = max(2, _sp - int(_sp * 0.65))
                    self._update(job_id, step="render", progress=min(98, r_start + int(pct * r_span / 100)), message=f"[{_ln}] {msg}")

                out_lg_name = f"output_{lg}.mp4"
                out_lg_mp4 = await asyncio.to_thread(
                    render_final_video,
                    source_mp4,
                    job_dir,
                    lg_opts,
                    dubbed_wav,
                    ass_lg,
                    float(media_info["duration"]),
                    _ren_prog,
                    out_lg_name,
                )

                saved_lg_disk = ""
                if out_lg_mp4.exists():
                    saved_p = await asyncio.to_thread(
                        save_to_output_folder,
                        out_lg_mp4,
                        "translated",
                        f"{job.title}_{lg.upper()}",
                        job_id=job_id,
                        origin_label="🌐 Đã Dịch & Lồng Tiếng",
                    )
                    saved_lg_disk = str(saved_p)

                job.dubbed_variants[lg] = DubbedVariantInfo(
                    lang=lg,
                    label=lg_name,
                    voice_id=lg_opts.voice_id,
                    video_url=f"/api/jobs/{job_id}/media/{out_lg_name}?v={cache_bust}",
                    audio_url=f"/api/jobs/{job_id}/media/{wav_name}?v={cache_bust}",
                    srt_url=f"/api/jobs/{job_id}/media/subtitles_{lg}.srt?v={cache_bust}",
                    vtt_url=f"/api/jobs/{job_id}/media/subtitles_{lg}.vtt?v={cache_bust}",
                    saved_disk_path=saved_lg_disk,
                )

            if primary_timings_snapshot and len(primary_timings_snapshot) == len(job.segments):
                for seg, (ds, de, spf) in zip(job.segments, primary_timings_snapshot):
                    seg.dub_start = ds
                    seg.dub_end = de
                    seg.speed_factor = spf

            for seg in job.segments:
                seg.vi_text = seg.extra_translations.get(primary_lg) or seg.vi_text

            tracks = await asyncio.to_thread(
                write_all_subtitle_tracks,
                job_id,
                job.segments,
                job_dir,
                job.options,
                True,
                cache_bust,
            )
            job.subtitle_tracks = tracks

            for lg_saved in langs_to_dub:
                srt_f = job_dir / f"subtitles_{lg_saved}.srt"
                saved_srt_out: Optional[Path] = None
                if srt_f.exists():
                    saved_srt_out = await asyncio.to_thread(
                        save_to_output_folder,
                        srt_f,
                        "translated",
                        Path(job.dubbed_variants[lg_saved].saved_disk_path or "").stem or f"{job.title}_{lg_saved.upper()}",
                    )
                # Register clean unburned `source.mp4` + `mixed_dub_{lg}.wav` + `.SRT` so Room 5 Rotate/Flip NEVER flips subtitles!
                prior_tf = []
                if job.options.rotate_deg or job.options.mirror_flip or job.options.vertical_flip:
                    prior_tf.append(
                        {
                            "rotate": int(job.options.rotate_deg),
                            "hflip": bool(job.options.mirror_flip),
                            "vflip": bool(job.options.vertical_flip),
                        }
                    )
                var_info = job.dubbed_variants.get(lg_saved)
                dub_wav_p = job_dir / f"mixed_dub_{lg_saved}.wav"
                fin_copy_p = (
                    (await asyncio.to_thread(find_finished_copy, Path(var_info.saved_disk_path)))
                    if (var_info and var_info.saved_disk_path)
                    else None
                )
                for target_mp4 in (
                    Path(var_info.saved_disk_path) if (var_info and var_info.saved_disk_path) else None,
                    fin_copy_p if (fin_copy_p and fin_copy_p.exists()) else None,
                    job_dir / f"output_{lg_saved}.mp4",
                    (job_dir / "output.mp4") if lg_saved == primary_lg else None,
                ):
                    if target_mp4 is not None:
                        await asyncio.to_thread(
                            register_protected_subtitle_bundle,
                            target_mp4,
                            source_mp4,
                            saved_srt_out or srt_f,
                            dub_wav_p if dub_wav_p.exists() else None,
                            prior_tf,
                        )

            # Refresh URLs of any previously-dubbed variants still present on disk
            for prev_lg, vinfo in list(job.dubbed_variants.items()):
                if (job_dir / f"output_{prev_lg}.mp4").exists():
                    vinfo.srt_url = f"/api/jobs/{job_id}/media/subtitles_{prev_lg}.srt?v={cache_bust}"
                    vinfo.vtt_url = f"/api/jobs/{job_id}/media/subtitles_{prev_lg}.vtt?v={cache_bust}"
                else:
                    job.dubbed_variants.pop(prev_lg, None)

            prim_mp4 = job_dir / f"output_{primary_lg}.mp4"
            prim_wav = job_dir / f"mixed_dub_{primary_lg}.wav"
            if prim_mp4.exists():
                await asyncio.to_thread(fast_copy_file, prim_mp4, job_dir / "output.mp4")
            if prim_wav.exists():
                await asyncio.to_thread(fast_copy_file, prim_wav, job_dir / "mixed_dub.wav")
            if primary_lg in job.dubbed_variants:
                job.saved_disk_path = job.dubbed_variants[primary_lg].saved_disk_path
        else:
            # Sub-only OR Standalone Frame-Only mode: render clean subtitle tracks (if any) + framed/shielded video
            is_frame_only = job.options.output_mode == "frame_only"
            self._update(
                job_id,
                step="render",
                progress=76,
                message=(
                    "🖼️ Đang dựng khung, chữ và các hiệu ứng đã chọn..."
                    if is_frame_only
                    else "Đang dựng khung hình & xuất trọn bộ Phụ đề đa ngôn ngữ..."
                ),
            )
            if job.segments:
                tracks = await asyncio.to_thread(
                    write_all_subtitle_tracks,
                    job_id,
                    job.segments,
                    job_dir,
                    job.options,
                    False,
                    cache_bust,
                )
                job.subtitle_tracks = tracks
            else:
                job.subtitle_tracks = []

            ass_path: Optional[Path] = None
            if (
                job.options.output_mode in ("sub_only", "dub_and_sub")
                or (is_frame_only and bool(job.segments))
                or bool((job.options.watermark_text or "").strip())
                or bool((job.options.scrolling_ticker_text or "").strip())
            ):
                ass_path = await asyncio.to_thread(
                    write_styled_ass,
                    job.segments,
                    job_dir,
                    job.options,
                    int(media_info["width"]),
                    int(media_info["height"]),
                    False,
                    float(media_info["duration"]),
                    "subtitles.ass",
                    primary_lg,
                )

            def _render_prog(pct: int, msg: str) -> None:
                self._update(job_id, step="render", progress=76 + int(pct * 22 / 100), message=msg)

            await asyncio.to_thread(
                render_final_video,
                source_mp4,
                job_dir,
                job.options,
                None,
                ass_path,
                float(media_info["duration"]),
                _render_prog,
                "output.mp4",
            )
            out_mp4_path = job_dir / "output.mp4"
            out_tag = "KHUNG_VIEN" if is_frame_only else f"{primary_lg.upper()}_SUB"
            if out_mp4_path.exists():
                saved_out = await asyncio.to_thread(
                    save_to_output_folder,
                    out_mp4_path,
                    "translated",
                    f"{job.title}_{out_tag}",
                    job_id=job_id,
                    origin_label=("🖼️ Đã Đóng Khung & Né BQ" if is_frame_only else "💬 Đã Dịch & Gắn Sub"),
                )
                job.saved_disk_path = str(saved_out)
            prim_srt_file = job_dir / f"subtitles_{primary_lg}.srt"
            saved_prim_srt: Optional[Path] = None
            if job.segments and prim_srt_file.exists():
                saved_prim_srt = await asyncio.to_thread(
                    save_to_output_folder,
                    prim_srt_file,
                    "translated",
                    Path(job.saved_disk_path or "").stem or f"{job.title}_{out_tag}",
                )
            prior_tf_sub = []
            if job.options.rotate_deg or job.options.mirror_flip or job.options.vertical_flip:
                prior_tf_sub.append(
                    {
                        "rotate": int(job.options.rotate_deg),
                        "hflip": bool(job.options.mirror_flip),
                        "vflip": bool(job.options.vertical_flip),
                    }
                )
            if job.segments and prim_srt_file.exists():
                saved_path = Path(job.saved_disk_path) if job.saved_disk_path else None
                for target_mp4 in (
                    saved_path,
                    await asyncio.to_thread(find_finished_copy, saved_path) if saved_path else None,
                    out_mp4_path if out_mp4_path.exists() else None,
                ):
                    if target_mp4 is not None:
                        await asyncio.to_thread(
                            register_protected_subtitle_bundle,
                            target_mp4,
                            source_mp4,
                            saved_prim_srt or prim_srt_file,
                            None,
                            prior_tf_sub,
                        )

        job.options.reuse_existing_audio_only_visual = False
        job.options.fast_frame_only_no_sub = False
        job.social_pack = await asyncio.to_thread(
            build_social_post_pack,
            job.title,
            job.segments,
            primary_lg,
            job.options.output_mode != "frame_only",
        )

        job.output_video_url = f"/api/jobs/{job_id}/media/output.mp4?v={cache_bust}"
        job.srt_vi_url = f"/api/jobs/{job_id}/media/subtitles_{primary_lg}.srt?v={cache_bust}" if job.segments else None
        job.srt_bilingual_url = f"/api/jobs/{job_id}/media/subtitles_bilingual.srt?v={cache_bust}" if job.segments else None
        self._update(
            job_id,
            status="completed",
            step="done",
            progress=100,
            message=(
                "Hoàn tất! Video đã đóng khung viền, ghi chữ & chống bản quyền độc lập (không qua dịch/lồng tiếng)."
                if job.options.output_mode == "frame_only"
                else "Hoàn tất! Các bản Video lồng tiếng & Phụ đề đa ngôn ngữ đã sẵn sàng."
            ),
        )

    def delete_job(self, job_id: str, delete_saved_file: bool = True) -> bool:
        entry = self.jobs.get(job_id)
        if not entry or entry.status in ("queued", "running") or Path(job_id).name != job_id or job_id in (".", ".."):
            return False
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
        return sum(self.delete_job(key, delete_saved_file=delete_saved_files) for key in list(self.jobs))

    def prune_by_saved_path(self, abs_path: str) -> None:
        target = str(Path(abs_path).expanduser().resolve())
        for k in [
            jid for jid, j in self.jobs.items()
            if j.saved_disk_path and str(Path(j.saved_disk_path).expanduser().resolve()) == target
        ]:
            self.delete_job(k, delete_saved_file=False)


job_manager = JobManager()
