"""Project and prompt preparation shared by the batch and single-clip Veo tools."""
from __future__ import annotations

import asyncio
import os
import re
import unicodedata

from dotenv import dotenv_values

from .config import BASE_DIR
from .muse_gateway import MuseError
from .veo_gateway import normalize_project


def configured_veo_project() -> str:
    names = ("NOVACUT_VEO_PROJECT", "GOOGLE_CLOUD_PROJECT")
    for source in (os.environ, dotenv_values(BASE_DIR / ".env", interpolate=False)):
        for key in names:
            if value := (source.get(key) or "").strip():
                # A malformed setting must not leak into the public config response
                # or prevent unrelated renderers from opening.
                try:
                    return normalize_project(value)
                except MuseError:
                    return ""
    return ""


_VI = re.compile("[àáâãèéêìíòóôõùúýăđĩũơưạ-ỹ]", re.IGNORECASE)


def _english(text: str) -> str:
    from deep_translator import GoogleTranslator

    # This step is disclosed when the user chooses Veo. No other provider
    # should receive the prompt if the requested translation service fails.
    translator = GoogleTranslator(source="vi", target="en")
    translated = []
    while text:
        end = len(text)
        if end > 3800:
            end = text.rfind(" ", 0, 3801)
            if end < 1:
                raise ValueError("long word")
        part, text = text[:end].strip(), text[end:].strip()
        result = (translator.translate(part) or "").strip() if _VI.search(part) else part
        if not result or (_VI.search(part) and result == part):
            raise ValueError("missing translation")
        translated.append(result)
    return " ".join(translated)


async def english_prompt(prompt: str) -> str:
    text = unicodedata.normalize("NFC", prompt.strip())
    if not text:
        raise MuseError("Nhập mô tả cảnh cho Veo.", status=400)
    if not _VI.search(text):
        return text
    try:
        return await asyncio.wait_for(asyncio.to_thread(_english, text), timeout=35)
    except Exception:
        raise MuseError("Chưa dịch được mô tả cảnh sang tiếng Anh. Kiểm tra mạng hoặc nhập prompt tiếng Anh. "
                        "Cảnh này chưa gửi đến Veo.", retryable=True) from None
