from __future__ import annotations

import json
import re
import warnings

warnings.filterwarnings("ignore", category=SyntaxWarning)

import httpx

from .schemas import PromptDirectorRequest, PromptDirectorResponse, ScenePlan

_EN_TR_CACHE: dict[str, str] = {}


DIRECTOR_SYSTEM_PROMPT = """You are a master AI Film Director, Screenwriter, and Prompt Engineer specialized in Google Veo 3 and Tencent Muse (MuseV / MusePose / MuseTalk).
Given a user's rough story idea, design a cohesive, emotionally engaging multi-scene video storyboard where EVERY scene connects seamlessly in visual continuity, character appearance, story arc, and voiceover narration.

Mandatory rules:
1. Create a detailed `character_bible` in English (exact age, ethnicity, face features, hairstyle, exact outfit colors/fabrics, lighting palette) AND repeat key visual anchors of `character_bible` inside EVERY scene's `veo3_prompt` and `muse_prompt` so the character never changes appearance across clips!
2. Write `narration` in the requested `narration_lang` (e.g. 'vi' = natural, expressive cinematic Vietnamese narration, ~12-22 words per scene so spoken pacing is smooth).
3. Write `veo3_prompt` in rich cinematic English optimized for Google Veo 3: [Subject + Character Bible] + [Specific Scene Action continuing smoothly from previous scene] + [Environment & Atmosphere] + [Camera Lens & Smooth Camera Movement] + [Lighting & Photorealism].
4. Write `muse_prompt` in English optimized for MuseV / MusePose character motion: focus on facial micro-expressions, body movement, posture, lip/head motion, and continuity.
5. Choose varied `camera_motion` values from: ["zoom_in", "zoom_out", "pan_right", "pan_left", "drift_up"].
6. Output ONLY valid JSON matching:
{
  "story_title": "...",
  "character_bible": "...",
  "scenes": [
    {
      "scene_number": 1,
      "title": "...",
      "narration": "...",
      "veo3_prompt": "...",
      "muse_prompt": "...",
      "camera_motion": "zoom_in",
      "duration_hint": 5.5
    }
  ]
}"""


def _translate_to_en(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    cached = _EN_TR_CACHE.get(clean)
    if cached:
        return cached
    try:
        from deep_translator import GoogleTranslator

        g_out = GoogleTranslator(source="auto", target="en").translate(clean)
        if g_out and g_out.strip():
            res = g_out.strip()
            _EN_TR_CACHE[clean] = res
            return res
    except Exception:
        pass
    try:
        import translators as _ts

        for eng in ("bing", "alibaba"):
            try:
                out = _ts.translate_text(clean, translator=eng, from_language="auto", to_language="en")
                if out and out.strip():
                    res = out.strip()
                    _EN_TR_CACHE[clean] = res
                    return res
            except Exception:
                continue
    except Exception:
        pass
    return clean


def _translate_from_vi(text: str, target_lang: str) -> str:
    if target_lang == "vi" or not text.strip():
        return text.strip()
    try:
        from deep_translator import GoogleTranslator

        t_code = "zh-CN" if target_lang == "zh" else target_lang
        g_out = GoogleTranslator(source="vi", target=t_code).translate(text.strip())
        if g_out and g_out.strip():
            return g_out.strip()
    except Exception:
        pass
    try:
        import translators as ts
    except Exception:
        return text.strip()
    for eng in ("bing", "alibaba"):
        try:
            to_code = "zh" if (target_lang == "zh" and eng == "alibaba") else target_lang
            out = ts.translate_text(text, translator=eng, from_language="vi", to_language=to_code)
            if out and out.strip():
                return out.strip()
        except Exception:
            continue
    return text.strip()


def _generate_free_storyboard(req: PromptDirectorRequest) -> PromptDirectorResponse:
    """Built-in Smart AI Prompt Director (works 100% free with zero API key!)."""
    idea_vi = req.idea.strip() or "Một cô gái trẻ bước vào hành trình khám phá thế giới kỳ diệu dưới ánh đèn đêm"
    idea_en = _translate_to_en(idea_vi)

    if req.character_desc.strip():
        char_en = _translate_to_en(req.character_desc.strip())
        character_bible = (
            f"Consistent main character: {char_en}, realistic skin pores, expressive eyes, "
            f"natural hair physics, wearing identical outfit across all shots"
        )
    else:
        character_bible = (
            "Consistent protagonist: Linh, a graceful 22-year-old young Asian woman with warm expressive eyes, "
            "long flowing dark chestnut hair, realistic natural skin texture, wearing a stylish cream trench coat "
            "over a soft knit top, identical face and outfit across every scene"
        )

    n = req.scene_count
    cam_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left", "drift_up", "zoom_in", "pan_right", "zoom_out"]

    arc_beats_vi = [
        ("Mở đầu bối cảnh", f"{idea_vi}. Ánh sáng dịu nhẹ dần hé mở khoảnh khắc khởi đầu đầy cuốn hút."),
        ("Bước ngoặt xuất hiện", "Một chi tiết bất ngờ lấp lánh xuất hiện trước mắt, khơi dậy sự tò mò và rung động sâu sắc."),
        ("Đắm chìm vào hành trình", "Từng bước chân tiến sâu hơn vào không gian huyền diệu, nơi cảm xúc và ánh sáng hoà quyện liền mạch."),
        ("Cao trào cảm xúc", "Khoảnh khắc đẹp nhất bừng sáng rực rỡ, lưu giữ trọn vẹn vẻ đẹp chân thực và đầy cảm hứng."),
        ("Lan toả dư âm", "Ánh mắt rạng rỡ nhìn về phía chân trời mới, mở ra niềm hy vọng ấm áp không thể nào quên."),
        ("Khép lại trọn vẹn", "Khung cảnh lắng đọng trong giai điệu êm ái, khép lại câu chuyện bằng một nụ cười bình yên."),
        ("Hồi ức rực rỡ", "Ánh đèn khẽ phản chiếu trong đôi mắt trong veo, giữ mãi khoảnh khắc kỳ diệu của đêm nay."),
        ("Hành trình tiếp nối", "Bước chân nhẹ nhàng tiếp tục tiến về phía trước trong ánh bình minh rực rỡ."),
    ]

    arc_actions_en = [
        f"Establishing cinematic medium-wide shot introducing the story: {idea_en}. Protagonist enters frame naturally, looking around with wonder",
        f"Seamless continuation from previous frame: {idea_en}, protagonist steps closer reaching out gently as magical lighting illuminates her face",
        f"Continuous tracking shot following protagonist moving gracefully through the scene ({idea_en}), wind softly moving hair, rich depth of field",
        f"Emotional climax medium close-up shot ({idea_en}), protagonist smiles radiantly surrounded by atmospheric particles and dramatic cinematic rim light",
        f"Sweeping cinematic wide-to-medium shot ({idea_en}), protagonist gazes toward the glowing horizon with serene fulfillment",
        f"Final poetic lingering shot ({idea_en}), camera slowly pulls back as warm bokeh lights softly shimmer around protagonist",
        f"Reflected glow close-up shot ({idea_en}), subtle joyful micro-expression, ultra-sharp eyes",
        f"Graceful walking-forward finale shot ({idea_en}), golden cinematic flare",
    ]

    scenes: list[ScenePlan] = []
    for idx in range(n):
        title_vi, narr_vi = arc_beats_vi[idx % len(arc_beats_vi)]
        narration_final = _translate_from_vi(narr_vi, req.narration_lang)
        action_en = arc_actions_en[idx % len(arc_actions_en)]
        cam = cam_cycle[idx % len(cam_cycle)]

        veo3_p = (
            f"{character_bible}. {action_en}. "
            f"Visual style: {req.visual_style}. "
            f"Smooth gimbal {cam.replace('_', ' ')} camera movement, realistic physics, 24fps cinema motion, "
            f"seamless color continuity from previous shot, ultra-detailed 8k photorealistic."
        )
        muse_p = (
            f"{character_bible}. Natural human motion: subtle breathing, expressive eye blink, "
            f"fluid head turn and graceful posture transition matching scene {idx + 1}: {action_en}."
        )

        scenes.append(
            ScenePlan(
                scene_number=idx + 1,
                title=f"Cảnh {idx + 1}: {title_vi}",
                narration=narration_final,
                veo3_prompt=veo3_p,
                muse_prompt=muse_p,
                camera_motion=cam,  # type: ignore[arg-type]
                duration_hint=5.5,
            )
        )

    short_title = idea_vi[:48] + ("..." if len(idea_vi) > 48 else "")
    return PromptDirectorResponse(
        story_title=short_title,
        character_bible=character_bible,
        scenes=scenes,
    )


def build_storyboard_prompts(req: PromptDirectorRequest) -> PromptDirectorResponse:
    if req.llm_engine == "free" or not (req.api_key or "").strip():
        return _generate_free_storyboard(req)

    api_key = (req.api_key or "").strip()
    user_msg = (
        f"Story idea: {req.idea}\n"
        f"Number of scenes: {req.scene_count}\n"
        f"Narration language code: {req.narration_lang}\n"
        f"Visual style: {req.visual_style}\n"
        f"Optional character description: {req.character_desc or 'Design a fitting photorealistic protagonist'}\n"
    )

    try:
        with httpx.Client(timeout=60.0) as client:
            if req.llm_engine == "gemini":
                model = (req.api_model or "gemini-2.5-flash").strip()
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                resp = client.post(
                    url,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json={
                        "systemInstruction": {"parts": [{"text": DIRECTOR_SYSTEM_PROMPT}]},
                        "contents": [{"parts": [{"text": user_msg}]}],
                        "generationConfig": {"temperature": 0.45, "responseMimeType": "application/json"},
                    },
                )
                resp.raise_for_status()
                raw_json = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            else:
                base_url = (req.api_base_url or "https://api.openai.com/v1").strip().rstrip("/")
                model = (req.api_model or "gpt-4o-mini").strip()
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "temperature": 0.45,
                        "messages": [
                            {"role": "system", "content": DIRECTOR_SYSTEM_PROMPT},
                            {"role": "user", "content": user_msg},
                        ],
                    },
                )
                resp.raise_for_status()
                raw_json = resp.json()["choices"][0]["message"]["content"]

        raw_json = re.sub(r"^```(?:json)?\s*", "", raw_json.strip())
        raw_json = re.sub(r"\s*```$", "", raw_json)
        data = json.loads(raw_json)
        return PromptDirectorResponse.model_validate(data)
    except Exception:
        return _generate_free_storyboard(req)
