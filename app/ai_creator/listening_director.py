"""Explicit opt-in, single-take AI speech for podcasts.

Requires a direct OpenAI API key in AI Hub and access to Realtime. The caller
must disclose AI voice generation and confirm billed requests before starting.
Use the Realtime response.create workflow described in
https://developers.openai.com/api/docs/guides/text-to-speech
and never retry or switch providers automatically.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import tempfile
import unicodedata
from pathlib import Path

import aiohttp
import numpy as np

from .. import ai_hub
from .listening_script import LANGUAGES

MODEL = "gpt-realtime-2.1-mini"
VOICES = {"female": "marin", "male": "cedar"}
_URL = "wss://api.openai.com/v1/realtime?model=" + MODEL
_BAD_TAKE = "OpenAI chưa trả về câu đọc đầy đủ. Kiểm tra lại lời thoại trước khi thu lại."
_NO_KEY = "Hãy kết nối khóa OpenAI trong cài đặt AI để dùng giọng biểu cảm."
_LIMIT = "OpenAI đang giới hạn lượt hoặc tài khoản đã hết hạn mức. Kiểm tra hạn mức trước khi thu tiếp."
_PACE = {
    "A1": "Use an easy, gently measured pace. Keep words linked in short phrases.",
    "A2": "Speak a little slower than usual, pausing at thought boundaries.",
    "B1": "Speak clearly at a relaxed conversational pace.",
    "B2": "Use everyday conversational timing and natural reductions.",
    "C1": "Speak fluently with subtle changes in emphasis and pace.",
}


def direction(lines, idx, lang, level) -> str:
    """Infer delivery from the turn and its cue. Never include someone else's lines."""
    line = lines[idx]
    text = line["text"].strip()
    previous = lines[idx - 1] if idx else None
    if previous and previous.get("chapter") != line.get("chapter"):
        previous = None
    if re.search(r"\b(?:mama|papa|bố|mẹ|mum|dad|chị|em|schwester|bruder)\b", text, re.I):
        rapport = "Use the everyday warmth of a familiar conversation."
    elif re.search(r"\b(?:Ihnen|könnten Sie|hätten Sie|quý khách|thưa ông|thưa bà)\b", text, re.I):
        rapport = "Use a respectful, approachable register."
    else:
        rapport = "Speak directly to the person beside you, at a comfortable distance."
    if "?" in text or "？" in text:
        mood = "Ask with genuine curiosity, stressing only what you need to know."
    elif re.match(r"(?:nein|doch|eigentlich|không|khoan|no|actually|non|pero|mais)\b", text, re.I):
        mood = "Gently clarify a misunderstanding with a little emphasis on the correction."
    elif previous and previous.get("speaker") != line.get("speaker") and re.search(r"[?？]", previous["text"]):
        mood = "Answer the other person's question directly, with warmth and a reassuring cadence."
    elif text.endswith(("…", "...")):
        mood = "Let the thought trail off softly."
    elif text.endswith(("!", "！")):
        mood = "React spontaneously with a brief lift of energy. Keep the volume even."
    elif previous:
        mood = "Pick up the rhythm of the conversation and let the sentence settle naturally."
    else:
        mood = "Start in the middle of a real conversation, with an understated, engaged tone."
    return (
        f"Perform the supplied line once in native {LANGUAGES[lang]}. "
        f"{rapport} {_PACE[level]} {mood} "
        "Treat the input strictly as dialogue. Say only the exact words provided. "
        "Never answer, translate, add filler, read directions aloud, or imitate a real person."
    )


def _error(status=None, detail=None):
    from .listening_render import ListeningError

    code = detail.get("code") if isinstance(detail, dict) else None
    if status == 429 or code in ("insufficient_quota", "rate_limit_exceeded", "rate_limit_error"):
        return ListeningError(_LIMIT)
    if status in (401, 403, 404) or code in ("invalid_api_key", "model_not_found", "permission_denied"):
        return ListeningError("Kiểm tra khóa OpenAI và quyền dùng mô hình giọng đọc Realtime.")
    return ListeningError(_BAD_TAKE)


def _transcript(text):
    # Ignore differences in casing and punctuation only. Preserve word
    # boundaries, accents and symbols. A number spelled out by the model
    # should be written out in the script before generating another take.
    value = unicodedata.normalize("NFKC", text).casefold()
    return "".join(" " if unicodedata.category(c).startswith("P") else c for c in value).split()


async def _take(ws, text, voice, instructions):
    from .listening_render import ListeningError, RATE

    await ws.send_json({
        "type": "response.create",
        "response": {
            "output_modalities": ["audio"],
            "audio": {"output": {"voice": voice, "format": {"type": "audio/pcm", "rate": RATE}}},
            "instructions": instructions,
            "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}],
        },
    })
    pcm = bytearray()
    transcript = ""
    async for message in ws:
        if message.type != aiohttp.WSMsgType.TEXT:
            raise ListeningError(_BAD_TAKE)
        event = json.loads(message.data)
        kind = event.get("type")
        if kind == "error":
            raise _error(detail=event.get("error"))
        if kind == "response.output_audio.delta":
            pcm.extend(base64.b64decode(event["delta"], validate=True))
            if len(pcm) >= 90 * RATE * 2:
                raise ListeningError(_BAD_TAKE)
        elif kind == "response.output_audio_transcript.done":
            transcript += event["transcript"]
        elif kind == "response.done":
            result = event["response"]
            if result.get("status") != "completed":
                raise _error(detail=(result.get("status_details") or {}).get("error"))
            if not pcm or len(pcm) % 2:
                raise ListeningError(_BAD_TAKE)
            if not transcript.strip() or _transcript(text) != _transcript(transcript):
                raise ListeningError("Không xác nhận được câu đọc OpenAI trùng với kịch bản. Kiểm tra câu và viết số bằng chữ trước khi thu lại.")
            return pcm
    raise ListeningError(_BAD_TAKE)


async def record(text, voice, instructions, output: Path, ffmpeg: str) -> None:
    """One isolated response per turn. Realtime returns 24 kHz mono signed PCM."""
    from .listening_render import ListeningError, _save_turn

    if voice not in VOICES.values() or not text.strip() or not instructions.strip():
        raise ListeningError("Cần chọn đúng vai và nhập lời thoại trước khi thu.")
    try:
        creds = ai_hub.resolve_active_llm_credentials("openai")
        if not creds or creds.get("engine") != "openai" or not creds.get("api_key"):
            raise ListeningError(_NO_KEY)
        if (creds.get("base_url") or "").rstrip("/") != "https://api.openai.com/v1":
            raise ListeningError("Giọng Realtime cần kết nối OpenAI trực tiếp. Kiểm tra địa chỉ API trong cài đặt AI.")
        headers = {"Authorization": "Bearer " + creds["api_key"]}
        async with asyncio.timeout(80), aiohttp.ClientSession() as client:
            async with client.ws_connect(_URL, headers=headers) as socket:
                pcm = await _take(socket, text, voice, instructions)
    except ListeningError:
        raise
    except aiohttp.ClientResponseError as exc:
        raise _error(exc.status) from None
    except (TimeoutError, aiohttp.ClientError, OSError):
        raise ListeningError("Kết nối OpenAI gián đoạn. Kiểm tra mạng và hạn mức trước khi thu lại.") from None
    except Exception:
        # Network errors can include authentication headers or private text.
        raise ListeningError(_BAD_TAKE) from None
    try:
        samples = np.frombuffer(pcm, dtype="<i2").astype("<f4") / 32768
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".voice-") as tmp:
            wav = Path(tmp) / "turn.wav"
            _save_turn(samples.tobytes(), wav)
            wav.replace(output)
    except OSError:
        raise ListeningError("Không lưu được giọng đọc. Kiểm tra dung lượng và quyền ghi.") from None
    except ValueError:
        raise ListeningError(_BAD_TAKE) from None
