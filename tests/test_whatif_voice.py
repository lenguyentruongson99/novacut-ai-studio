"""Check offline that What If selects native Edge voices and recovers safely."""
from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from app.ai_creator import listening_render as render


class WhatIfVoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dest = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(render, "ensure_ffmpeg", return_value=("ffmpeg", "ffprobe")))
        self.calls = []

        async def speak(text, voice, speed, path, ffmpeg):
            self.calls.append((text, voice, speed))
            samples = .1 * np.sin(2*np.pi*300*np.arange(render.RATE//5) / render.RATE)
            sf.write(path, samples, render.RATE, subtype="PCM_16")

        self.speak = speak
        self.enterContext(patch.object(render, "_speak", speak))

    async def say(self, lang, text, **kwargs):
        episode = {"lines": [{"speaker": role, "text": text}
                             for role in ("female", "male", "female")]}
        return await render.prepare_voices(episode, lang, "C1", self.dest, whatif=True, **kwargs)

    async def test_six_native_pairs_cache_and_punctuation(self):
        examples = {
            "th": ("โอ้โฮ! ทำไมฉันถึงลอยได้", "th-TH-PremwadeeNeural", "th-TH-NiwatNeural"),
            "es": ("¡Mira, estoy volando!", "es-ES-ElviraNeural", "es-ES-AlvaroNeural"),
            "fr": ("Regarde, je vole !", "fr-FR-YvetteNeural", "fr-FR-YvesNeural"),
            "de": ("Schau mal, ich fliege!", "de-DE-TanjaNeural", "de-DE-ChristophNeural"),
            "vi": ("Jonas ơi, mình bay rồi!", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"),
            "en": ("Look, I’m flying!", "en-US-AvaNeural", "en-US-AndrewNeural"),
        }
        self.assertEqual(set(render.WHATIF_VOICES), set(examples))
        for lang, (line, female, male) in examples.items():
            with self.subTest(lang=lang):
                self.calls.clear()
                paths = await self.say(lang, line)
                self.assertEqual(paths, await self.say(lang, line))
                self.assertEqual(paths[0], paths[2])
                self.assertNotEqual(paths[0], paths[1])
                self.assertCountEqual(self.calls, [(line, female, "+0%"), (line, male, "+0%")])

    async def test_isolated_catalogue_and_providers(self):
        with self.assertRaises(render.ListeningError):
            await self.say("it", "Ciao!")
        for unsupported in ({"expressive":True}, {"local_vi":True}):
            with self.assertRaises(render.ListeningError):
                await self.say("vi", "Xin chào!", **unsupported)
        episode = {"lines": [{"speaker": "male", "text": "Salut !"}]}
        await render.prepare_voices(episode, "fr", "C1", self.dest)
        self.assertEqual(self.calls, [("Salut !", "fr-FR-HenriNeural", "+0%")])

    async def test_retries_only_missing_shot_and_reuses_partial_cache(self):
        log = []
        attempts = 0
        other_finished = asyncio.Event()

        async def interrupted(text, voice, *args):
            nonlocal attempts
            if voice == render.WHATIF_VOICES["th"][0]:
                attempts += 1
                await asyncio.wait_for(other_finished.wait(), 2)
                raise TimeoutError("sensitive request")
            await self.speak(text, voice, *args)
            other_finished.set()

        with patch.object(render, "_speak", interrupted), patch.object(asyncio, "sleep"):
            with self.assertRaisesRegex(render.ListeningError, "cảnh 1") as exc:
                await self.say("th", "ทดสอบ", progress=lambda a,b,m:log.append(m))
            self.assertNotIn("sensitive", str(exc.exception))
        self.assertEqual(attempts, 3)
        self.assertTrue(other_finished.is_set())
        self.assertTrue(any("2/3" in message for message in log))
        await self.say("th", "ทดสอบ")
        self.assertCountEqual([voice for _, voice, _ in self.calls], render.WHATIF_VOICES["th"])
