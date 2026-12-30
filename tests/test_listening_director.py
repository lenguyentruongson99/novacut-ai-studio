"""OpenAI dialogue directions and simulated Realtime sockets. Never use a real key."""
import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import numpy as np
import soundfile as sf

from app.ai_creator import listening_director as director
from app.ai_creator.listening_render import ListeningError, RATE, _valid_voice


class DirectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.output = Path(work) / "Lượt thoại.wav"
        self.key = self.enterContext(patch.object(director.ai_hub, "resolve_active_llm_credentials"))
        self.key.return_value = {
            "engine": "openai", "api_key": "placeholder-for-test", "base_url": "https://api.openai.com/v1",
        }
        self.session = self.enterContext(patch.object(aiohttp, "ClientSession"))
        self.connect = MagicMock()
        self.session.return_value.__aenter__.return_value.ws_connect = self.connect
        self.socket = MagicMock()
        self.socket.send_json = AsyncMock()
        self.connect.return_value.__aenter__.return_value = self.socket
        self.text = "Ist das unser Zug?"
        signal = (9000 * np.sin(np.arange(RATE // 2) * .08)).astype("<i2").tobytes()
        self.audio = [{"type": "response.output_audio.delta", "delta": base64.b64encode(part).decode()}
                      for part in (signal[:8000], signal[8000:])]
        self.transcript = {"type": "response.output_audio_transcript.done", "transcript": "Ist das unser Zug!"}
        self.done = {"type": "response.done", "response": {"status": "completed"}}

    def events(self, *events):
        self.socket.__aiter__.return_value = [
            SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=json.dumps(e)) for e in events
        ]

    async def render(self, text=None):
        await director.record(text or self.text, "marin", "Read once.", self.output, "unused")

    def test_role_mood_and_pace_do_not_echo_private_dialogue(self):
        lines = [{"text": "Private detail?", "speaker": "female", "chapter": "Station"},
                 {"text": "Natürlich.", "speaker": "male", "chapter": "Station"},
                 {"text": "Nein, später.", "speaker": "female", "chapter": "Station"}]
        question, answer, correction = [director.direction(lines, i, "de", "B1") for i in range(3)]
        self.assertIn("curiosity", question)
        self.assertIn("Answer", answer)
        self.assertIn("clarify", correction)
        self.assertNotIn("Private detail", answer + question + correction)
        self.assertIn("German", question)
        self.assertNotEqual(director.direction(lines, 0, "de", "A1"), question)
        lines[1]["chapter"] = "Later"
        self.assertNotIn("Answer", director.direction(lines, 1, "vi", "B2"))
        self.assertEqual(director.VOICES, {"female": "marin", "male": "cedar"})
        self.session.assert_not_called()
        self.key.assert_not_called()

    async def test_exact_turn_is_published_once_as_mono_pcm16(self):
        self.events({"type": "session.created"}, *self.audio, self.transcript, self.done)
        await self.render()
        self.assertTrue(_valid_voice(self.output))
        info = sf.info(self.output)
        self.assertEqual((info.samplerate, info.channels, info.subtype, info.frames), (24000, 1, "PCM_16", 12000))
        self.key.assert_called_once_with("openai")
        self.connect.assert_called_once_with("wss://api.openai.com/v1/realtime?model=" + director.MODEL,
                                             headers={"Authorization": "Bearer placeholder-for-test"})
        self.socket.send_json.assert_awaited_once()
        packet = self.socket.send_json.await_args.args[0]
        self.assertEqual(packet["type"], "response.create")
        body = packet["response"]
        self.assertEqual(body["input"][0]["content"][0]["text"], self.text)
        self.assertEqual(body["instructions"], "Read once.")
        self.assertEqual(body["audio"]["output"]["voice"], "marin")
        self.assertEqual(body["audio"]["output"]["format"], {"type": "audio/pcm", "rate": 24000})
        self.assertNotIn("placeholder-for-test", str(packet))

    async def test_missing_or_incompatible_connection_never_sends_dialogue(self):
        for creds in (None, {"engine": "openai", "api_key": "private", "base_url": "https://proxy.invalid/v1"},
                      {"engine": "gemini", "api_key": "private"}):
            self.key.return_value = creds
            with self.assertRaisesRegex(ListeningError, "OpenAI"):
                await self.render()
        self.session.assert_not_called()

    async def test_reject_missing_extra_substituted_or_mispronounced_words(self):
        for original, spoken in (
            (self.text, ""), (self.text, "Ist das ihr Zug?"), (self.text, "Ja, ist das unser Zug?"),
            ("Chị nhìn bên này.", "Chi nhìn bên này."), ("我等你。", "我等你呢。"),
            ("Wo bist du?", "Wobist du?"), ("Dein Zug.", "Zug."),
        ):
            self.events(*self.audio, {**self.transcript, "transcript": spoken}, self.done)
            with self.assertRaisesRegex(ListeningError, "kịch bản"):
                await self.render(original)
            self.assertFalse(self.output.exists())

    async def test_handle_unicode_punctuation_and_case(self):
        self.events(*self.audio, {**self.transcript, "transcript": "CHỊ nhìn bên này!"}, self.done)
        await self.render("Chị nhìn bên này.")
        self.assertTrue(_valid_voice(self.output))

    async def test_no_cache_for_incomplete_missing_or_corrupt_audio(self):
        for events in (
            [*self.audio, self.done], [self.transcript, self.done], [*self.audio, self.transcript],
            [*self.audio, self.transcript, {"type": "response.done", "response": {"status": "cancelled"}}],
            [{"type": "response.output_audio.delta", "delta": "!"}, self.transcript, self.done],
            [{"type": "response.output_audio.delta", "delta": "YQ=="}, self.transcript, self.done],
        ):
            self.events(*events)
            with self.assertRaises(ListeningError):
                await self.render()
            self.assertEqual(list(self.output.parent.iterdir()), [])

    async def test_rate_limit_has_no_retry_or_private_error_details(self):
        self.events({"type": "error", "error": {"code": "rate_limit_exceeded", "message": "private data"}})
        with self.assertRaisesRegex(ListeningError, "hạn mức") as exc:
            await self.render()
        self.assertNotIn("private", str(exc.exception))
        self.assertFalse(self.output.exists())
        self.connect.assert_called_once()
        self.socket.send_json.assert_awaited_once()

    async def test_handshake_error_and_cancellation(self):
        handshake = self.connect.return_value.__aenter__
        handshake.side_effect = aiohttp.ClientResponseError(None, (), status=401, message="private")
        with self.assertRaisesRegex(ListeningError, "khóa OpenAI") as exc:
            await self.render()
        self.assertNotIn("private", str(exc.exception))
        handshake.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.render()
        self.assertFalse(self.output.exists())
