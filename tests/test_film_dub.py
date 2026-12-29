"""Offline voice and subtitle rendering with real FFmpeg video and synthetic speech."""
import asyncio
import json
import subprocess
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from app.ai_creator import film_dub
from app.ai_creator.muse_pool import QueueError
from app.config import ensure_ffmpeg

VOICE = "vi-VN-HoaiMyNeural"
RATE = 48000


def tone(seconds, rate=RATE):
    sample = np.arange(round(seconds * rate)) / rate
    return np.sin(2 * np.pi * 740 * sample) * .4


class FilmDubTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.ff, cls.probe = ensure_ffmpeg()
        tmp = tempfile.TemporaryDirectory(prefix="Cảnh [1], NovaCut 's ")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / "base.mov"
        subprocess.run([
            cls.ff, "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=black:s=360x640:d=2:r=30",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-bf", "0", "-c:a", "pcm_s16le", "-ac", "2",
            "-movie_timescale", "48000", str(cls.source)
        ], timeout=30, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.dest = self.work / "cảnh đã lồng.mov"
        self.voice = tone(.8)
        self.rate = RATE
        self.spoken = []

        async def fake(text, voice, destination, _ff):
            self.spoken.append((text, voice))
            sf.write(destination, self.voice, self.rate)
        self.dispatch = film_dub._speech
        provider = patch.object(film_dub, "_speech", fake)
        provider.start()
        self.addCleanup(provider.stop)

    async def render(self, text="Xin chào Việt Nam!", voice=VOICE, subs=True):
        return await film_dub.dub_clip(self.source, self.dest, text, voice, subs, 2, self.work)

    def verify(self):
        info = json.loads(subprocess.check_output([
            self.probe, "-v", "error", "-show_streams", "-of", "json", str(self.dest)
        ], timeout=15))
        v, a = info["streams"]
        self.assertEqual((v["codec_name"], v["pix_fmt"], v["nb_frames"], v["r_frame_rate"]),
                         ("h264", "yuv420p", "60", "30/1"))
        self.assertEqual((a["codec_name"], a["sample_rate"], a["channels"], a["duration_ts"]),
                         ("pcm_s16le", str(RATE), 2, 2 * RATE))
        self.assertEqual(list(self.work.iterdir()), [self.dest])

    def read_audio(self, path):
        pcm = subprocess.check_output([
            self.ff, "-v", "error", "-i", str(path), "-map", "0:a", "-f", "f32le", "pipe:1"
        ], timeout=15)
        return np.frombuffer(pcm, dtype="<f4").reshape(-1, 2)[:, 0]

    def frame(self, t):
        pixels = subprocess.check_output([
            self.ff, "-v", "error", "-ss", str(t), "-i", str(self.dest), "-frames:v", "1",
            "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"
        ], timeout=15)
        return np.frombuffer(pixels, dtype="u1").reshape(640, 360)

    async def test_caption_visible_while_speaking_and_ducking_releases(self):
        cues = await self.render()
        self.verify()
        self.assertEqual(self.spoken, [("Xin chào Việt Nam!", VOICE)])
        self.assertEqual(cues, [(0., .8, "Xin chào Việt Nam!")])
        self.assertGreater(np.count_nonzero(self.frame(.2)[320:] > 100), 100)
        self.assertLess(self.frame(1.5).max(), 32)
        original, mixed = self.read_audio(self.source), self.read_audio(self.dest)
        self.assertGreater(np.max(np.abs(mixed[:RATE // 2])), .65)
        # The carrier and the source are orthogonal over half a second.
        bg = original[:RATE // 2]
        self.assertAlmostEqual(float((bg @ mixed[:len(bg)]) / (bg @ bg)), .18, delta=.02)
        np.testing.assert_allclose(mixed[RATE:], original[RATE:], atol=.00005)

    async def test_fit_speech_retains_last_syllable_and_full_frame_count(self):
        self.rate = 44100
        samples = tone(3.2, self.rate)
        samples[-self.rate // 2:] = .4 * np.sin(2 * np.pi * 1750 * np.arange(self.rate // 2) / self.rate)
        self.voice = samples
        text = "Bên kia con dốc, trời đang mưa. Cô bé cầm chiếc ô đi qua cây cầu."
        cues = await self.render(text, "vieneu")
        self.verify()
        self.assertGreater(len(cues), 1)
        self.assertEqual(" ".join(c[2] for c in cues), text)
        self.assertEqual(cues[0][0], 0)
        self.assertLessEqual(cues[-1][1], 2)
        self.assertGreater(cues[-1][1], 1.7)
        self.assertTrue(all(a[1] == b[0] for a, b in pairwise(cues)))
        tail = self.read_audio(self.dest)[int(RATE * 1.72):int(RATE * 1.87)]
        peak = np.argmax(np.abs(np.fft.rfft(tail))) * RATE / len(tail)
        self.assertAlmostEqual(peak, 1750, delta=25)

    async def test_subtitle_only_keeps_sound_and_literal_markup(self):
        text = r"Vẫn thấy {\alpha&HFF&} chữ ở Hà Nội"
        self.assertEqual(await self.render(text, "none"), [(0., 2., text)])
        self.verify()
        self.assertEqual(self.spoken, [])
        self.assertGreater(np.count_nonzero(self.frame(1.5) > 100), 100)
        np.testing.assert_array_equal(self.read_audio(self.source), self.read_audio(self.dest))

    async def test_opening_keeps_long_scene_but_finishes_speaking_within_three_seconds(self):
        scene = self.work / "opening.mov"
        await asyncio.to_thread(subprocess.run, [
            self.ff, "-v", "error", "-stream_loop", "1", "-i", str(self.source), "-c", "copy", str(scene)
        ], check=True, timeout=15)
        self.voice = tone(3.8)
        cues = await film_dub.dub_clip(scene, self.dest, "Chiếc chuông đâu rồi?", VOICE,
                                       True, 4, self.work, opening=True)
        self.assertGreater(cues[-1][1], 2.7)
        self.assertLessEqual(cues[-1][1], 3)
        self.assertEqual(len(self.read_audio(self.dest)), 4 * RATE)
        self.assertLess(self.frame(3.4).max(), 32)

    async def test_voice_only_keeps_video_clean(self):
        self.assertEqual(await self.render(voice="system", subs=False), [])
        self.verify()
        self.assertEqual(self.spoken[0][1], "system")
        self.assertLess(self.frame(.2).max(), 32)
        self.assertGreater(np.max(np.abs(self.read_audio(self.dest))), .65)

    async def test_empty_or_unrequested_keeps_clip(self):
        for text, voice, subs in [("  ", VOICE, True), ("Dòng chữ", "none", False)]:
            self.assertEqual(await self.render(text, voice, subs), [])
            self.assertEqual(self.dest.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.spoken, [])

    async def test_only_selected_speech_provider_receives_text(self):
        line = "Đà Lạt vào mùa hoa."
        wav = self.work / "voice.wav"
        with (patch("app.tts_studio.synthesize_phrase") as edge,
              patch("app.ai_creator.local_voice.synthesize_vieneu") as local):
            await self.dispatch(line, "vieneu", wav, self.ff)
            local.assert_awaited_once_with(line, wav)
            edge.assert_not_awaited()
            await self.dispatch(line, VOICE, wav, self.ff)
            edge.assert_awaited_once_with(0, line, VOICE, "vi", 0, 0, wav, self.ff)
            with self.assertRaises(QueueError):
                await self.dispatch(line, "unknown", wav, self.ff)
            self.assertEqual(local.await_count, 1)
            self.assertEqual(edge.await_count, 1)

    async def test_invalid_silent_or_excessive_voice_never_replaces_target(self):
        self.dest.write_bytes(b"previous")
        self.voice = np.zeros(RATE)
        with self.assertRaisesRegex(QueueError, "Linh"):
            await film_dub.check_system_voice()
        self.voice = tone(6)
        with self.assertRaisesRegex(QueueError, "quá dài"):
            await self.render()
        with patch.object(film_dub, "_speech", side_effect=RuntimeError("private-provider-detail")):
            with self.assertRaises(QueueError) as caught:
                await self.render()
            self.assertNotIn("private", str(caught.exception))
        self.assertEqual(self.dest.read_bytes(), b"previous")
        self.assertEqual(list(self.work.iterdir()), [self.dest])

    async def test_cancel_during_synthesis_cleans_up(self):
        entered = asyncio.Event()

        async def blocked(text, voice, wav, ffmpeg):
            wav.write_bytes(b"partial")
            entered.set()
            await asyncio.Event().wait()

        with patch.object(film_dub, "_speech", blocked):
            task = asyncio.create_task(self.render())
            await asyncio.wait_for(entered.wait(), timeout=5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(list(self.work.iterdir()))
