from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Literal, Optional

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel

from .config import BASE_DIR, TARGET_LANG_MAP, WORKSPACE_DIR

AI_CONNECTIONS_FILE = WORKSPACE_DIR / "ai_connections.json"
OLLAMA_SELECTION = WORKSPACE_DIR / "ollama_model.txt"


def selected_ollama_model() -> str:
    try:
        return OLLAMA_SELECTION.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        name = os.getenv("NOVACUT_OLLAMA_MODEL")
        if name is None:
            name = dotenv_values(BASE_DIR / ".env", interpolate=False).get("NOVACUT_OLLAMA_MODEL")
        return (name or "").strip()


def select_ollama_model(name: str) -> None:
    """Save only the local model name. Never rewrite the user's .env or AI keys."""
    if not name:
        OLLAMA_SELECTION.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=OLLAMA_SELECTION.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(name, encoding="utf-8")
        path.replace(OLLAMA_SELECTION)
    finally:
        path.unlink(missing_ok=True)


class AIConnectionsConfig(BaseModel):
    preferred_provider: Literal["auto", "gemini", "openai", "deepseek", "groq", "free"] = "auto"

    # Google Gemini
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # OpenAI / ChatGPT
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"

    # DeepSeek / OpenRouter (OpenAI-compatible)
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com/v1"

    # Groq Free Cloud (Whisper-large-v3-turbo ultra-fast STT + Llama-3.3-70B Drama Pronoun LLM)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Optional Free HuggingFace Token (multiplies free ZeroGPU quota 10x for Wan 2.2 AI Dance & Virtual Try-On) + Fal.ai Key
    hf_token: str = ""
    fal_api_key: str = ""


class AITestRequest(BaseModel):
    provider: Literal["gemini", "openai", "deepseek", "groq"]
    api_key: str = ""
    model: str = ""
    base_url: str = ""


class AIAssistantRequest(BaseModel):
    mode: Literal["viral_script", "polish_subtitles", "viral_seo", "free_chat"] = "viral_script"
    prompt: str
    target_lang: str = "vi"
    provider: Literal["auto", "gemini", "openai", "deepseek", "groq", "free"] = "auto"


def load_ai_connections() -> AIConnectionsConfig:
    if AI_CONNECTIONS_FILE.exists():
        try:
            data = json.loads(AI_CONNECTIONS_FILE.read_text(encoding="utf-8"))
            return AIConnectionsConfig.model_validate(data)
        except Exception:
            pass
    return AIConnectionsConfig()


def with_project_keys(cfg: AIConnectionsConfig) -> AIConnectionsConfig:
    """Use .env fallbacks only for the original provider, never for a custom host."""
    settings = dotenv_values(BASE_DIR / ".env", interpolate=False)
    defaults = AIConnectionsConfig()
    updates = {}
    for provider in ("gemini", "openai", "deepseek", "groq"):
        field = f"{provider}_api_key"
        key = (settings.get(field.upper()) or "").strip()
        if not key or getattr(cfg, field).strip():
            continue
        url = f"{provider}_base_url"
        if getattr(cfg, url, "").strip().rstrip("/") == getattr(defaults, url, ""):
            updates[field] = key
    return cfg.model_copy(update=updates)


def save_ai_connections(cfg: AIConnectionsConfig) -> AIConnectionsConfig:
    AI_CONNECTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    AI_CONNECTIONS_FILE.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return cfg


def resolve_active_llm_credentials(
    requested_engine: str = "auto",
    inline_api_key: Optional[str] = None,
    inline_model: Optional[str] = None,
    inline_base_url: Optional[str] = None,
) -> Optional[dict]:
    """
    Resolves active LLM credentials from inline job options OR persistent Global AI Hub.
    Returns `{"engine": "gemini"|"openai"|"ollama", "api_key": ..., "model": ..., "base_url": ..., "label": ...}`
    or `None` when using the Free Neural Context Engine.
    """
    cfg = with_project_keys(load_ai_connections())
    eng = (requested_engine or "auto").strip().lower()

    if eng == "free":
        return None
    if eng == "ollama":
        # Explicit opt-in. Do not probe other services or copy a provider's key to localhost.
        model = selected_ollama_model()
        if not model or "cloud" in model.lower() or len(model) > 180:
            return None
        return {"engine": "ollama", "api_key": "", "model": model,
                "base_url": "http://127.0.0.1:11434", "label": f"Ollama ({model})"}

    # An explicit selection must never send the prompt/key to a different provider.
    providers = ("gemini", "openai", "deepseek", "groq")
    if inline_api_key and inline_api_key.strip():
        provider = eng if eng in providers else "openai"
        overrides = {f"{provider}_api_key": inline_api_key.strip()}
        if inline_model and inline_model.strip():
            overrides[f"{provider}_model"] = inline_model.strip()
        if provider in ("openai", "deepseek") and inline_base_url and inline_base_url.strip():
            overrides[f"{provider}_base_url"] = inline_base_url.strip()
        cfg = cfg.model_copy(update=overrides)
        eng = provider

    elif eng in ("openai", "deepseek") and inline_base_url and inline_base_url.strip():
        saved = getattr(cfg, f"{eng}_base_url")
        if saved.strip().rstrip("/") != inline_base_url.strip().rstrip("/"):
            raise ValueError("Địa chỉ API khác cấu hình đã lưu. Hãy nhập khóa riêng cho địa chỉ này.")

    if eng in providers:
        order = [eng]
    else:
        # "auto" or "auto_best": honor preferred_provider first, then any connected key
        pref = cfg.preferred_provider
        if pref == "free":
            return None
        order = [pref] if pref in providers else []
        for p in providers:
            if p not in order:
                order.append(p)

    for prov in order:
        if prov == "gemini" and cfg.gemini_api_key.strip():
            return {
                "engine": "gemini",
                "api_key": cfg.gemini_api_key.strip(),
                "model": (cfg.gemini_model or "gemini-2.5-flash").strip(),
                "base_url": "",
                "label": f"Gemini ({cfg.gemini_model or 'gemini-2.5-flash'})",
            }
        if prov == "openai" and cfg.openai_api_key.strip():
            return {
                "engine": "openai",
                "api_key": cfg.openai_api_key.strip(),
                "model": (cfg.openai_model or "gpt-4o-mini").strip(),
                "base_url": (cfg.openai_base_url or "https://api.openai.com/v1").strip().rstrip("/"),
                "label": f"ChatGPT ({cfg.openai_model or 'gpt-4o-mini'})",
            }
        if prov == "deepseek" and cfg.deepseek_api_key.strip():
            return {
                "engine": "openai",
                "api_key": cfg.deepseek_api_key.strip(),
                "model": (cfg.deepseek_model or "deepseek-chat").strip(),
                "base_url": (cfg.deepseek_base_url or "https://api.deepseek.com/v1").strip().rstrip("/"),
                "label": f"DeepSeek ({cfg.deepseek_model or 'deepseek-chat'})",
            }
        if prov == "groq" and cfg.groq_api_key.strip():
            return {
                "engine": "openai",
                "api_key": cfg.groq_api_key.strip(),
                "model": (cfg.groq_model or "llama-3.3-70b-versatile").strip(),
                "base_url": "https://api.groq.com/openai/v1",
                "label": f"Groq Cloud ({cfg.groq_model or 'llama-3.3-70b-versatile'})",
            }
    return None


def call_llm_text(
    system_prompt: str,
    user_prompt: str,
    creds: dict,
    temperature: float = 0.25,
    json_mode: bool = False,
    timeout: float = 90.0,
) -> str:
    if creds["engine"] == "ollama":
        payload = {
            "model": creds["model"], "stream": False, "options": {"temperature": temperature},
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        }
        if json_mode:
            payload["format"] = "json"
        with httpx.Client(timeout=httpx.Timeout(max(timeout, 180), connect=5), trust_env=False) as local:
            response = local.post("http://127.0.0.1:11434/api/chat", json=payload)
            if response.status_code != 200:
                raise RuntimeError("Không chạy được mô hình Ollama. Kiểm tra Ollama và tên mô hình đã tải.")
            return str(response.json()["message"]["content"]).strip()
    with httpx.Client(timeout=timeout) as client:
        if creds["engine"] == "gemini":
            model = creds["model"] or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            gen_cfg: dict = {"temperature": temperature}
            if json_mode:
                gen_cfg["responseMimeType"] = "application/json"
            resp = client.post(
                url,
                headers={"x-goog-api-key": creds["api_key"], "Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": gen_cfg,
                },
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Lỗi Gemini API ({resp.status_code}): {resp.text[:280]}")
            return (
                resp.json()
                .get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )

        base_url = (creds.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        model = creds["model"] or "gpt-4o-mini"
        payload: dict = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {creds['api_key']}", "Content-Type": "application/json"},
            json=payload,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Lỗi ChatGPT/OpenAI API ({resp.status_code}): {resp.text[:280]}")
        return str(resp.json()["choices"][0]["message"]["content"]).strip()


def test_ai_provider_connection(req: AITestRequest) -> dict:
    creds = resolve_active_llm_credentials(req.provider, req.api_key, req.model, req.base_url)
    if not creds:
        raise ValueError(f"Hãy nhập khóa API của {req.provider} trước khi kiểm tra.")
    if req.model.strip():
        creds["model"] = req.model.strip()

    t0 = time.time()
    reply = call_llm_text(
        "Reply in one short Vietnamese sentence confirming connection.",
        "Xin chào! Hãy xác nhận kết nối với NovaCut AI Studio.",
        creds,
        temperature=0.1,
        timeout=25.0,
    )
    ms = int(round((time.time() - t0) * 1000))
    return {
        "ok": True,
        "provider": req.provider,
        "model": creds["model"],
        "latency_ms": ms,
        "reply": reply[:200],
    }


def run_ai_creator_assistant(req: AIAssistantRequest) -> dict:
    """
    Runs Gemini / ChatGPT / DeepSeek co-pilot for scriptwriting, subtitle polishing, viral SEO,
    or free Q&A — with smart built-in Neural fallback when no API key is configured yet!
    """
    from .translator import _translate_texts_free

    raw = (req.prompt or "").strip()
    if not raw:
        raise ValueError("Vui lòng nhập nội dung hoặc ý tưởng cần AI xử lý.")

    t_info = TARGET_LANG_MAP.get(req.target_lang, TARGET_LANG_MAP["vi"])
    lang_name = t_info["native_name"]
    creds = resolve_active_llm_credentials(req.provider)

    if creds:
        if req.mode == "viral_script":
            sys_p = (
                f"You are an elite viral short-form video scriptwriter for TikTok, Reels, and YouTube Shorts. "
                f"Write a punchy, high-retention voiceover script in {lang_name} ({req.target_lang}). "
                f"Include a strong 3-second hook on line 1, vivid spoken pacing (6-12 sentences, 1 sentence per line), "
                f"and a natural call-to-action at the end. Output ONLY the clean spoken lines without markdown bullets."
            )
        elif req.mode == "polish_subtitles":
            sys_p = (
                f"You are a cinema subtitle localization editor. Rewrite/polish the user's subtitle lines into "
                f"ultra-natural, idiomatic, crisp spoken {lang_name} ({req.target_lang}), preserving the exact line count."
            )
        elif req.mode == "viral_seo":
            sys_p = (
                f"You are a TikTok/YouTube growth strategist. Generate in {lang_name} ({req.target_lang}): "
                f"1) 5 high-CTR viral titles, 2) An engaging post caption, 3) 12 trending hashtags."
            )
        else:
            sys_p = (
                f"You are NovaCut AI Studio's built-in creative assistant. Respond helpfully, concisely, "
                f"and accurately in {lang_name} ({req.target_lang})."
            )
        out_text = call_llm_text(sys_p, raw, creds, temperature=0.45)
        return {"output": out_text, "engine_used": creds["label"], "used_llm": True}

    # Smart Free Fallback when user hasn't entered Gemini/ChatGPT API key yet
    if req.mode == "viral_script":
        vi_template = [
            f"Bạn có biết sự thật bất ngờ đằng sau chủ đề: {raw}?",
            "Chỉ trong chưa đầy một phút, điều này sẽ thay đổi hoàn toàn góc nhìn của bạn.",
            f"Điểm mấu chốt đầu tiên nằm ở cách {raw} tác động trực tiếp đến trải nghiệm thực tế mỗi ngày.",
            "Hầu hết mọi người đều bỏ qua chi tiết quan trọng nhất ngay trước mắt.",
            "Nhưng khi nắm rõ nguyên lý cốt lõi này, bạn sẽ tiết kiệm được hàng giờ thử sai.",
            "Hãy lưu lại video này và để lại bình luận ý kiến của bạn ngay bên dưới nhé!",
        ]
        lines = _translate_texts_free(vi_template, req.target_lang, "vi") if req.target_lang != "vi" else vi_template
        return {
            "output": "\n".join(lines),
            "engine_used": "Neural AI Tích Hợp (Chưa gắn Key Gemini/ChatGPT)",
            "used_llm": False,
        }
    if req.mode == "viral_seo":
        vi_seo = [
            f"🔥 Sự thật gây sốt về {raw} — Xem đến giây cuối!",
            f"✨ Giải mã chi tiết {raw} cực dễ hiểu trong 60 giây",
            f"🎬 Điều ít ai kể cho bạn nghe về {raw}!",
            "",
            f"📌 Tóm tắt nhanh: Khám phá góc nhìn sắc nét nhất về {raw} dành cho bạn. Đừng quên thả tim và theo dõi kênh!",
            "#xuhuong #viral #reels #shorts #tiktok #novacut #kienthuc",
        ]
        lines = _translate_texts_free([x for x in vi_seo if x], req.target_lang, "vi") if req.target_lang != "vi" else [x for x in vi_seo if x]
        return {
            "output": "\n".join(lines),
            "engine_used": "Neural AI Tích Hợp (Chưa gắn Key Gemini/ChatGPT)",
            "used_llm": False,
        }

    lines_in = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    tr_lines = _translate_texts_free(lines_in, req.target_lang, "auto")
    return {
        "output": "\n".join(tr_lines),
        "engine_used": "Neural AI Đa Câu (Kết nối Gemini/ChatGPT ở Thanh trên cùng để mở khoá AI sáng tạo sâu)",
        "used_llm": False,
    }
