"""Exercise the timed animation, real FFmpeg retiming, captions and final mux offline."""
import asyncio
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from app.ai_creator import film_dub, german_animation, muse_assembly
from app.ai_creator.muse_pool import BatchOptions, LOCAL_SOURCE, MuseQueue
from app.config import ensure_ffmpeg

RATE = 48_000
LINES = [
    {"speaker": "female", "narration": "Was möchten Sie?", "translation": "Anh muốn dùng gì?"},
    {"speaker": "male", "narration": "Einen Kaffee, bitte.", "translation": "Cho tôi một cà phê."},
]


class TimedExportTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg, cls.probe = ensure_ffmpeg()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name).resolve()
        (cls.root / muse_assembly.SUBFOLDER_MAP["edited"]).mkdir()
        cls.six, cls.short, cls.tiny = (cls.root / name for name in ("six.mp4", "short.mov", "tiny.mp4"))
        # The last half second changes color and pitch. A naive -t 5 drops both.
        for path, seconds in ((cls.six, 6), (cls.short, 2.5), (cls.tiny, 2)):
            cls.ff("-f", "lavfi", "-i", f"color=red:s=160x90:d={seconds}:r=24,"
                   f"drawbox=color=blue:t=fill:enable='gt(t,{seconds-.5})'",
                   "-f", "lavfi", "-i", f"aevalsrc='0.4*cos(2*PI*t*if(gt(t,{seconds-.5}),1100,440))'"
                   f":s=48000:d={seconds}", "-c:v", "libx264", "-c:a", "aac", str(path))

    @classmethod
    def ff(cls, *args):
        return subprocess.check_output([cls.ffmpeg, "-v", "error", "-nostdin", *args], timeout=30)

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.queue = MuseQueue(self.work / "queue.sqlite")
        self.addAsyncCleanup(self.queue.close)
        self.export = muse_assembly.MuseAssembly(self.queue)
        self.enterContext(patch.object(muse_assembly, "get_output_root", return_value=self.root))
        self.spoken = []

        async def speech(text, voice, destination, _ffmpeg):
            self.spoken.append((text, voice))
            # Alternate short answers with speech that needs time fitting.
            t = np.arange(round(RATE * (.85 if text == LINES[0]["narration"] else 5.3))) / RATE
            sf.write(destination, .4 * np.cos(2 * np.pi * np.where(t > 4.7, 1480, 740) * t), RATE)

        self.enterContext(patch.object(film_dub, "_speech", speech))

    def batch(self, target, base, *, german=True):
        count = target // 5
        opts = BatchOptions(prompts=["scene"] * count, ratio="16:9", duration=6, concurrency=1,
                            target_seconds=target)
        bid = self.queue._create(opts, base, self.work)
        self.export.register(self.queue.detail(bid), 1)
        if german:
            with self.queue.db:
                self.queue.db.execute(
                    "INSERT INTO film_tracks(run_id,batch_id,voice,subtitles,narrations) VALUES (?,?,?,?,?)",
                    (bid, bid, "de-dialogue", 1, json.dumps(LINES * (count // 2))),
                )
        return bid

    async def movie(self, bid, paths, target):
        await self.export._assemble(bid, paths, "16:9")
        state = self.export.status(bid)
        self.assertEqual(state["status"], "completed", state)
        path = self.export.media(bid)
        video, audio, container = await muse_assembly._streams(self.probe, path)
        self.assertEqual(int(video["nb_frames"]), target * 30)
        for stream in (container, audio, video):
            self.assertAlmostEqual(float(stream["duration"]), target, delta=.001)
        return path

    def audio(self, path):
        return np.frombuffer(self.ff("-i", str(path), "-map", "0:a", "-ac", "1", "-ar", str(RATE),
                                     "-f", "f32le", "-"), dtype="<f4")

    def frame(self, path, t):
        pixels = self.ff("-ss", str(t), "-i", str(path), "-frames:v", "1", "-pix_fmt", "rgb24",
                         "-f", "rawvideo", "pipe:1")
        return np.frombuffer(pixels, dtype=np.uint8).astype(np.float32)

    def assert_pitch(self, audio, start, expected):
        offset = round(start * RATE)
        segment = audio[offset:offset + RATE // 8]
        self.assertGreater(np.max(np.abs(segment)), .08)
        self.assertAlmostEqual(np.argmax(np.abs(np.fft.rfft(segment))) * RATE / len(segment), expected, delta=24)

    def assert_subtitles(self, bid, seconds):
        entries = self.export.subtitle_file(bid).read_text(encoding="utf-8").strip().split("\n\n")
        self.assertEqual(len(entries), seconds // 5)
        for index, item in enumerate(entries):
            start, end = index * 5, (index + 1) * 5
            line = LINES[index % 2]
            self.assertEqual(item.splitlines(), [
                str(index + 1),
                f"00:{start//60:02}:{start%60:02},000 --> 00:{end//60:02}:{end%60:02},000",
                line["narration"], line["translation"],
            ])

    async def test_web_clips_keep_last_frame_last_sound_and_quiet_seams(self):
        bid = self.batch(30, "web:video", german=False)
        with patch.object(muse_assembly, "_run", wraps=muse_assembly._run) as run:
            movie = await asyncio.wait_for(self.movie(bid, [self.six, self.short] * 3, 30), timeout=45)
        # In particular the 2.5 s source must stretch at 0.5x without sharing
        # an FFmpeg scheduler with the retimed video on Windows or Linux.
        tempo = [call.args for call in run.await_args_list if any("atempo=" in arg for arg in call.args)]
        self.assertEqual(len(tempo), 6)
        self.assertTrue(any("atempo=0.5" in arg for args in tempo for arg in args))
        self.assertTrue(all("-vn" in args and "-vf" not in args for args in tempo))
        self.assertTrue(all(not Path(args[-1]).exists() for args in tempo))
        audio = self.audio(movie)
        for t in (0, 5):
            self.assertGreater(self.frame(movie, t + .1)[0], 220)
            self.assertGreater(self.frame(movie, t + 4.94)[2], 220)
            self.assert_pitch(audio, t + .3, 440)
            self.assert_pitch(audio, t + 4.77, 1100)
        for cut in range(5, 30, 5):
            self.assertLess(np.max(np.abs(audio[cut*RATE-48:cut*RATE+48])), .08)
        self.assertFalse(self.spoken)

    async def test_too_short_or_missing_clip_never_publishes(self):
        bid = self.batch(30, "web:video")
        for paths, message in (([self.six] * 5, "Số cảnh"), ([self.tiny] * 6, "2,5 giây")):
            await self.export._assemble(bid, paths, "16:9")
            state = self.export.status(bid)
            self.assertEqual(state["status"], "failed")
            self.assertIn(message, state["message"])
            self.assertIsNone(state["url"])
        self.assertFalse(self.spoken)

    async def test_drawn_turns_continue_across_cuts_and_use_the_original_voice(self):
        bid = self.batch(30, LOCAL_SOURCE)
        paths = []
        with patch.dict(german_animation.SIZES, {"16:9": (320, 180)}):
            for index, line in enumerate(LINES * 3, 1):
                scene = self.work / f"clip{index}.mp4"
                payload = dict(line, index=index, topic="cafe", level="A1", target_seconds=30)
                await german_animation.render_scene(payload, scene, "16:9", 6)
                self.assertEqual((await muse_assembly._probe(self.probe, scene))[2], 5.)
                paths.append(scene)
        # At the cut the previous speaker has returned to the shared two-shot.
        a, b = self.frame(paths[0], 4.92), self.frame(paths[1], .0)
        self.assertLess(np.abs(a-b).mean(), 3)
        self.assertGreater(np.abs(a-self.frame(paths[0], 4.37)).mean(), .6)
        self.assertGreater(np.abs(b-self.frame(paths[1], 1.5)).mean(), 2.)
        movie = await self.movie(bid, paths, 30)
        self.assert_subtitles(bid, 30)
        self.assertEqual(len(self.spoken), 6)
        self.assert_pitch(self.audio(movie), 1.1, 740)

    async def test_external_video_speech_and_exact_long_timelines(self):
        for target in (60, 120, 180):
            bid = self.batch(target, "veo:novacut-demo")
            movie = await self.movie(bid, [self.six] * (target // 5), target)
            self.assert_subtitles(bid, target)
            audio = await asyncio.to_thread(self.audio, movie)
            self.assertLess(np.max(np.abs(audio[:RATE // 2])), .002)
            self.assert_pitch(audio, 1.1, 740)
            self.assert_pitch(audio, target - .74, 1480)
            self.assertLess(np.max(np.abs(audio[-RATE // 8:])), .002)
        self.assertEqual(len(self.spoken), (60 + 120 + 180) // 5)
