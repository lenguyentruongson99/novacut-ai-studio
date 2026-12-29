from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
from typing import Literal, Optional
import uuid

from pydantic import BaseModel, Field

from .ai_creator.prompt_director import _translate_from_vi, _translate_to_en
from .ai_creator.schemas import ScenePlan
from .config import WORKSPACE_DIR

MEMORY_FILE = WORKSPACE_DIR / "continuity_memory.json"
BATCH_HISTORY_FILE = WORKSPACE_DIR / "batch_prompts_history.json"


class EpisodeHistoryEntry(BaseModel):
    episode_num: int
    title: str
    idea: str
    clip_count: int
    end_state: str
    output_video_path: Optional[str] = None
    created_at: float


class ContinuityMemoryProfile(BaseModel):
    profile_id: str
    name: str
    character_name: str = "Linh"
    immutable_character_dna: str
    immutable_outfit_dna: str
    immutable_world_style_dna: str
    face_seed: int = 2026
    voice_id: str = "vi-VN-HoaiMyNeural"
    narration_lang: str = "vi"
    last_exit_bridge: str = "standing gracefully looking toward soft glowing horizon under warm cinematic light"
    reference_image_path: Optional[str] = None
    keywords: list[str] = Field(default_factory=list)
    episodes: list[EpisodeHistoryEntry] = Field(default_factory=list)
    updated_at: float = Field(default_factory=time.time)


class SeamlessClipPrompt(BaseModel):
    clip_index: int
    clip_title: str
    speaker_role: Literal["narrator", "female_lead", "male_lead"] = "narrator"
    narration: str
    entry_bridge: str
    core_action: str
    exit_bridge: str
    veo3_prompt: str
    muse_prompt: str
    kling_prompt: str
    negative_prompt: str
    camera_motion: Literal["zoom_in", "zoom_out", "pan_right", "pan_left", "drift_up"] = "zoom_in"
    locked_seed: int = 2026


class BatchContinuityRequest(BaseModel):
    idea: str
    clip_count: int = Field(default=5, ge=2, le=20)
    memory_mode: Literal["auto_recognize", "new_profile", "continue_story", "reuse_character_new_topic"] = "auto_recognize"
    profile_id: Optional[str] = None
    profile_name: str = ""
    character_desc: str = ""
    outfit_desc: str = ""
    visual_style: str = "Photorealistic 8k cinema, ARRI Alexa 35mm anamorphic lens, natural skin pores, consistent color grading"
    narration_lang: str = "vi"
    voice_id: str = "vi-VN-HoaiMyNeural"
    dialogue_mode: bool = True
    llm_engine: Literal["free", "gemini", "openai"] = "free"
    api_key: Optional[str] = None
    api_model: Optional[str] = None


class BatchContinuityResponse(BaseModel):
    batch_id: str
    profile: ContinuityMemoryProfile
    matched_from_history: bool = False
    match_reason: str = ""
    story_title: str
    clips: list[SeamlessClipPrompt]
    scenes_for_render: list[ScenePlan]
    created_at: float


CONTINUATION_CUES = (
    "phần 2", "phần 3", "phần tiếp", "tập 2", "tập 3", "tập tiếp", "tiếp theo",
    "làm tiếp", "nối tiếp", "cảnh tiếp", "video tiếp", "nhân vật cũ", "cô gái đó",
    "cô ấy tiếp", "episode 2", "part 2", "continue",
)


def _extract_keywords(text: str) -> list[str]:
    words = re.findall(r"[0-9a-zA-ZÀ-ỹ]{3,}", (text or "").lower())
    stop = {"một", "những", "các", "của", "trong", "ngoài", "với", "cho", "làm", "video", "cảnh", "tiếp", "theo"}
    return list(dict.fromkeys(w for w in words if w not in stop))[:20]


class ContinuityMemoryManager:
    def __init__(self) -> None:
        self._generation_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self.profiles: dict[str, ContinuityMemoryProfile] = {}
        self.batches: list[BatchContinuityResponse] = []
        self._load()

    def _load(self) -> None:
        if MEMORY_FILE.exists():
            try:
                raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
                for item in raw:
                    p = ContinuityMemoryProfile.model_validate(item)
                    self.profiles[p.profile_id] = p
            except Exception:
                pass
        if BATCH_HISTORY_FILE.exists():
            try:
                raw_b = json.loads(BATCH_HISTORY_FILE.read_text(encoding="utf-8"))
                self.batches = [BatchContinuityResponse.model_validate(x) for x in raw_b[:35]]
            except Exception:
                pass

    def _save(self) -> None:
        with self._save_lock:
            for path, entries in ((MEMORY_FILE, self.list_profiles()[:50]), (BATCH_HISTORY_FILE, self.batches[:35])):
                temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
                try:
                    rows = [item.model_dump() for item in entries]
                    temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)

    def list_profiles(self) -> list[ContinuityMemoryProfile]:
        return sorted(self.profiles.values(), key=lambda x: x.updated_at, reverse=True)

    def list_batches(self) -> list[BatchContinuityResponse]:
        return self.batches[:25]

    def delete_profile(self, profile_id: str) -> bool:
        if profile_id in self.profiles:
            del self.profiles[profile_id]
            self._save()
            return True
        return False

    def record_rendered_video(
        self,
        profile_id: Optional[str],
        title: str,
        video_path: str,
        ref_image_path: Optional[str] = None,
    ) -> None:
        if not profile_id or profile_id not in self.profiles:
            return
        prof = self.profiles[profile_id]
        if ref_image_path and Path(ref_image_path).exists() and not prof.reference_image_path:
            prof.reference_image_path = ref_image_path
        if prof.episodes:
            # A render may complete after the next episode has already been planned.
            # The creator UI submits the first 50 characters of the idea as its title.
            episode = next(
                (ep for ep in reversed(prof.episodes) if title in (ep.title, ep.idea, ep.idea[:50])),
                prof.episodes[-1],
            )
            episode.output_video_path = video_path
            episode.title = title or episode.title
            for batch in self.batches:
                if batch.profile.profile_id == profile_id and batch.profile.episodes:
                    saved = batch.profile.episodes[-1]
                    if saved.episode_num == episode.episode_num:
                        saved.output_video_path = video_path
                        saved.title = episode.title
                        batch.profile.reference_image_path = prof.reference_image_path
                        break
        prof.updated_at = time.time()
        self._save()

    def auto_recognize_profile(self, idea: str) -> tuple[Optional[ContinuityMemoryProfile], str]:
        """Automatically recognize if a new prompt refers to an existing character/universe in history!"""
        if not self.profiles:
            return None, ""

        low_idea = (idea or "").lower()
        ordered = self.list_profiles()

        # 1. Direct mention of saved profile name or character name
        for p in ordered:
            if p.character_name and len(p.character_name) >= 3 and p.character_name.lower() in low_idea:
                return p, f"Tự động nhận diện nhân vật đã lưu: '{p.character_name}' ({p.name})"
            if p.name and len(p.name) >= 5 and p.name.lower()[:16] in low_idea:
                return p, f"Tự động khớp vũ trụ lịch sử: '{p.name}'"

        # 2. Explicit continuation cue ("phần 2", "tập tiếp", "làm tiếp"...) -> recall most recent profile!
        if any(cue in low_idea for cue in CONTINUATION_CUES):
            latest = ordered[0]
            return latest, f"Phát hiện yêu cầu nối tiếp lịch sử → Tự động kế thừa nhân vật & bối cảnh cuối từ '{latest.name}' (Tập {len(latest.episodes)})"

        # 3. Keyword overlap with saved universe (>= 3 shared meaningful keywords)
        idea_kws = set(_extract_keywords(idea))
        best_p: Optional[ContinuityMemoryProfile] = None
        best_overlap = 0
        for p in ordered:
            overlap = len(idea_kws.intersection(set(p.keywords)))
            if overlap > best_overlap:
                best_overlap = overlap
                best_p = p
        if best_p and best_overlap >= 3:
            return best_p, f"Nhận diện chủ đề liên quan lịch sử '{best_p.name}' ({best_overlap} điểm chung) → Đồng bộ ngoại hình & phong cách"

        return None, ""

    def generate_seamless_batch(self, req: BatchContinuityRequest) -> BatchContinuityResponse:
        # Keep the entry pose and episode number consistent across simultaneous requests.
        with self._generation_lock:
            return self._generate_seamless_batch(req)

    def _generate_seamless_batch(self, req: BatchContinuityRequest) -> BatchContinuityResponse:
        idea_vi = req.idea.strip() or "Cô gái trẻ khám phá thành phố tương lai rực rỡ ánh đèn neon"
        idea_en = _translate_to_en(idea_vi)

        matched_history = False
        match_reason = ""
        prof: Optional[ContinuityMemoryProfile] = None

        if req.profile_id and req.profile_id in self.profiles and req.memory_mode != "new_profile":
            prof = self.profiles[req.profile_id]
            matched_history = True
            match_reason = f"Đang dùng Hồ sơ Lịch sử đã chọn: '{prof.name}' (Đã có {len(prof.episodes)} tập)"
        elif req.memory_mode == "auto_recognize":
            prof, match_reason = self.auto_recognize_profile(idea_vi)
            if prof is not None:
                matched_history = True

        # Create new persistent profile if none matched or user explicitly chose new_profile
        if prof is None or req.memory_mode == "new_profile":
            seed_val = uuid.uuid4().int % 8000 + 1000
            char_en = (
                _translate_to_en(req.character_desc.strip())
                if req.character_desc.strip()
                else "Minh Anh, a 22-year-old East Asian young woman, delicate oval face, warm expressive almond eyes, glossy long dark brown wavy hair with soft bangs, natural realistic skin pores"
            )
            outfit_en = (
                _translate_to_en(req.outfit_desc.strip())
                if req.outfit_desc.strip()
                else "wearing a tailored cream trench jacket over a black fitted knit top, high-waisted dark trousers and clean white sneakers"
            )
            prof_name = req.profile_name.strip() or f"Vũ trụ: {idea_vi[:34]}"
            prof = ContinuityMemoryProfile(
                profile_id=f"mem-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}",
                name=prof_name,
                character_name="Minh Anh",
                immutable_character_dna=char_en,
                immutable_outfit_dna=outfit_en,
                immutable_world_style_dna=req.visual_style,
                face_seed=seed_val,
                voice_id=req.voice_id,
                narration_lang=req.narration_lang,
                last_exit_bridge="standing center-right looking ahead with a gentle intrigued smile under soft cinematic key light",
                keywords=_extract_keywords(f"{idea_vi} {req.character_desc} {prof_name}"),
            )
            self.profiles[prof.profile_id] = prof
        else:
            # Update outfit only if user explicitly requested reuse_character_new_topic with a new outfit!
            if req.memory_mode == "reuse_character_new_topic" and req.outfit_desc.strip():
                prof.immutable_outfit_dna = _translate_to_en(req.outfit_desc.strip())
            prof.keywords = list(dict.fromkeys(prof.keywords + _extract_keywords(idea_vi)))[:30]

        n_clips = req.clip_count
        is_continuing_story = matched_history and req.memory_mode in ("auto_recognize", "continue_story")
        prev_exit = (
            prof.last_exit_bridge
            if is_continuing_story
            else "entering frame smoothly from left in a steady medium-wide establishing shot, natural posture"
        )

        # Build progression beats across N clips with ZERO drift (every clip chains prev_exit -> core_action -> exit_bridge!)
        progression_stages = [
            (
                "Khởi đầu mạch truyện",
                f"opening scene of ({idea_en}), protagonist observes the surroundings with subtle wonder and begins stepping forward",
                "standing in medium shot facing slightly right, soft rim light catching hair, ready to step forward",
                f"{idea_vi}. Hành trình bắt đầu mở ra trong không gian đầy cuốn hút.",
            ),
            (
                "Tiến sâu khám phá",
                f"continuing seamlessly along ({idea_en}), protagonist walks gracefully deeper into the environment, hand brushing past glowing details",
                "paused mid-step in 3/4 profile looking toward a newly revealed focal point ahead, warm key light on face",
                "Từng bước chân nối tiếp đưa cô tiến sâu hơn vào khung cảnh kỳ diệu trước mắt.",
            ),
            (
                "Phát hiện điểm nhấn",
                f"discovering the central marvel of ({idea_en}), camera glides closer as protagonist leans in with captivated eyes",
                "medium close-up facing camera-right, eyes softly illuminated by ambient glow, gentle smile forming",
                "Một chi tiết đặc biệt bất ngờ hé lộ, kết nối trọn vẹn mạch cảm xúc của câu chuyện.",
            ),
            (
                "Chuyển biến cao trào",
                f"dynamic climax moment of ({idea_en}), atmospheric light and gentle wind swirl naturally around protagonist",
                "graceful poised stance at center frame, hair settling softly, radiant confident expression",
                "Khoảnh khắc cao trào bừng sáng rực rỡ, mọi chuyển động hoà quyện liền mạch không một vết gợn.",
            ),
            (
                "Tương tác sinh động",
                f"intimate expressive moment within ({idea_en}), protagonist turns smoothly toward camera sharing a heartfelt reaction",
                "warm waist-up framing facing 3/4 front, serene eyes, consistent lighting direction",
                "Ánh mắt chân thực truyền tải trọn vẹn linh hồn và chiều sâu của nhân vật.",
            ),
            (
                "Mở rộng không gian",
                f"sweeping scenic continuation of ({idea_en}), camera pulls back smoothly revealing the grand scale around protagonist",
                "silhouette-lit full-body framing looking toward the distant horizon, calm breathing posture",
                "Không gian mở rộng hùng vĩ nhưng vẫn giữ trọn sự đồng nhất tuyệt đối từ cảnh đầu tiên.",
            ),
        ]

        cam_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left", "drift_up"]
        role_cycle = ["narrator", "female_lead", "male_lead", "female_lead"]
        neg_prompt = (
            "character inconsistency, changing face, different person, changing clothes, wrong hair color, "
            "jump cut mismatch, deformed hands, extra fingers, blurry, watermark, text, cartoon, flicker"
        )

        clips: list[SeamlessClipPrompt] = []
        scenes_for_render: list[ScenePlan] = []

        locked_identity_block = (
            f"[IMMUTABLE CHARACTER DNA: {prof.immutable_character_dna}, {prof.immutable_outfit_dna}, seed:{prof.face_seed}] "
            f"[IMMUTABLE STYLE & LENS: {prof.immutable_world_style_dna}]"
        )

        ep_number = len(prof.episodes) + 1

        for idx in range(n_clips):
            stage_title_vi, stage_act_en, stage_exit_en, stage_narr_vi = progression_stages[idx % len(progression_stages)]
            if idx == n_clips - 1 and n_clips >= 3:
                stage_title_vi = "Kết nối mở sang tập sau"
                stage_exit_en = (
                    f"protagonist standing poised at the threshold of ({idea_en}), looking forward with an inviting smile, "
                    f"perfect match-cut anchor frame for next episode"
                )
                stage_narr_vi = "Khung cảnh khép lại êm ái, sẵn sàng nối tiếp hoàn hảo sang những tập phim tiếp theo."

            entry_b = prev_exit
            core_a = f"{stage_act_en} (Clip {idx + 1} of {n_clips}, Episode {ep_number})"
            exit_b = stage_exit_en
            prev_exit = exit_b

            cam = cam_cycle[idx % len(cam_cycle)]
            role = role_cycle[idx % len(role_cycle)] if req.dialogue_mode else "narrator"
            narr_localized = _translate_from_vi(stage_narr_vi, req.narration_lang)

            veo3_p = (
                f"{locked_identity_block}. "
                f"SEAMLESS CONTINUATION FROM PREVIOUS SHOT ({entry_b}) -> "
                f"ACTION: {core_a} -> "
                f"ENDING POSE FOR NEXT SHOT ({exit_b}). "
                f"Camera: smooth {cam.replace('_', ' ')} gimbal motion, exact color temperature and lighting continuity, 24fps 8k photorealistic."
            )
            muse_p = (
                f"{locked_identity_block}. Consistent identity and outfit. "
                f"Start from posture ({entry_b}), perform fluid natural motion ({core_a}), finish smoothly at ({exit_b})."
            )
            kling_p = f"{veo3_p} --neg {neg_prompt}"

            clip_seed = prof.face_seed  # Keep identical base seed so Flux/Diffusion locks facial structure!

            clips.append(
                SeamlessClipPrompt(
                    clip_index=idx + 1,
                    clip_title=f"Tập {ep_number} • Cảnh {idx + 1}/{n_clips}: {stage_title_vi}",
                    speaker_role=role,  # type: ignore[arg-type]
                    narration=narr_localized,
                    entry_bridge=entry_b,
                    core_action=core_a,
                    exit_bridge=exit_b,
                    veo3_prompt=veo3_p,
                    muse_prompt=muse_p,
                    kling_prompt=kling_p,
                    negative_prompt=neg_prompt,
                    camera_motion=cam,  # type: ignore[arg-type]
                    locked_seed=clip_seed,
                )
            )

            scenes_for_render.append(
                ScenePlan(
                    scene_number=idx + 1,
                    title=f"Cảnh {idx + 1}: {stage_title_vi}",
                    speaker_role=role,  # type: ignore[arg-type]
                    narration=narr_localized,
                    veo3_prompt=veo3_p,
                    muse_prompt=muse_p,
                    camera_motion=cam,  # type: ignore[arg-type]
                    duration_hint=5.2,
                )
            )

        # Save updated exit state & episode record into Persistent Continuity Memory!
        prof.last_exit_bridge = prev_exit
        prof.updated_at = time.time()
        story_title = f"[Tập {ep_number}] {idea_vi[:44]}"
        prof.episodes.append(
            EpisodeHistoryEntry(
                episode_num=ep_number,
                title=story_title,
                idea=idea_vi,
                clip_count=n_clips,
                end_state=prev_exit,
                created_at=time.time(),
            )
        )

        resp = BatchContinuityResponse(
            batch_id=f"batch-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}",
            profile=prof.model_copy(deep=True),
            matched_from_history=matched_history,
            match_reason=match_reason or f"Đã lưu Vũ trụ & Nhân vật mới '{prof.name}' vào Bộ Nhớ Lịch Sử để tái sử dụng cho các video sau!",
            story_title=story_title,
            clips=clips,
            scenes_for_render=scenes_for_render,
            created_at=time.time(),
        )
        self.batches.insert(0, resp)
        del self.batches[35:]
        self._save()
        return resp


continuity_manager = ContinuityMemoryManager()
