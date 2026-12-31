"""Real FFmpeg and synthetic dialogue. No TTS service calls."""
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PIL import Image

from app.ai_creator import listening_render as lr
from app.ai_creator import listening_director as director
from app.ai_creator import local_voice
from app.config import ensure_ffmpeg


class ListeningRenderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.ff, self.probe = ensure_ffmpeg()
        self.images = []
        for color in ("red", "blue"):
            path = self.root / f"{color}.png"
            Image.new("RGB", (320, 180), color).save(path)
            self.images.append(path)
        self.episode = {
            "title": "Der Zug", "subtitle": "Chuyến tàu", "speakers": {"female": "Mara", "male": "Jonas"},
            "lines": [dict(text=f"Ist der Zug auf Gleis {i}?", translation=f"Tàu ở đường ray {i} à?",
                           chapter="Am Bahnhof" if i <= 2 else "Der Bahnsteig",
                           speaker="female" if i % 2 else "male") for i in range(1, 7)]
        }
        self.dest = self.root / "Bài nghe [1]"
        self.cache = self.root / "cache"
        self.calls, self.updates = [], []
        self.active = self.peak = 0
        self.duration = 4.

        async def speak(text, voice, speed, wav, ffmpeg):
            self.calls.append((text, voice, speed))
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await asyncio.sleep(.01)
                hz = 600 if voice == "de-DE-KatjaNeural" else 900
                t = np.arange(int(lr.RATE * self.duration)) / lr.RATE
                sf.write(wav, .42 * np.sin(2 * np.pi * hz * t), lr.RATE)
            finally:
                self.active -= 1

        self.adapter = lr._speak
        self.enterContext(patch.object(lr, "_speak", speak))

    async def render(self, *, seconds=30, second="vi", cancel=lambda: False):
        self.updates.clear()
        await asyncio.wait_for(lr.render_episode(
            self.episode, "de", second, "B1", seconds, self.images, self.dest,
            lambda *args: self.updates.append(args), cancel, voice_cache=self.cache,
        ), timeout=40)
        self.movie = self.dest / "movie.mp4"
        self.srt = (self.dest / "subtitles.srt").read_text(encoding="utf-8").strip().split("\n\n")
        self.assertEqual({f.name for f in self.dest.iterdir()}, {"movie.mp4", "subtitles.srt"})
        self.assertEqual(self.updates[-1][0], self.updates[-1][1])
        self.assertEqual([s[0] for s in self.updates], sorted(s[0] for s in self.updates))

    def decode(self, *args):
        return subprocess.check_output([self.ff, "-v", "error", "-nostdin", "-i", str(self.movie),
                                        *args, "pipe:1"], timeout=15)

    async def test_bilingual_picture_sound_chapters_and_exact_subtitle_times(self):
        await self.render()
        self.assertEqual(len(self.calls), 6)
        self.assertLessEqual(self.peak, 3)
        self.assertGreater(self.peak, 1)
        self.assertTrue(all(rate == "+0%" for _, _, rate in self.calls))
        self.assertEqual({a[0] for a in self.calls}, {line["text"] for line in self.episode["lines"]})
        media = json.loads(subprocess.check_output([
            self.probe, "-v", "error", "-show_streams", "-of", "json", str(self.movie),
        ], timeout=12))
        video, audio = media["streams"]
        self.assertEqual((video["width"], video["height"], video["codec_name"], audio["codec_name"]),
                         (1280, 720, "h264", "aac"))
        self.assertLess(int(video["nb_frames"]), 20)
        self.assertEqual(float(video["duration"]), 30.)
        self.assertEqual(float(audio["duration"]), 30.)
        self.assertEqual(len(self.srt), 6)
        self.assertIn("00:00:00,000 -->", self.srt[0])
        self.assertIn("--> 00:00:30,000", self.srt[-1])
        sound = np.frombuffer(self.decode("-map", "0:a", "-f", "f32le"), dtype="<f4")
        self.assertLess(np.max(np.abs(sound[:lr.RATE // 10])), .002)
        timestamps = json.loads(subprocess.check_output([
            self.probe, "-v", "error", "-select_streams", "v", "-show_entries", "frame=pts_time",
            "-of", "json", str(self.movie),
        ], timeout=12))
        frames_at = {round(float(frame["pts_time"]), 3) for frame in timestamps["frames"]}
        for i, (cue, line) in enumerate(zip(self.srt, self.episode["lines"])):
            number, times, german, viet = cue.splitlines()
            self.assertEqual((number, german, viet), (str(i+1), line["text"], line["translation"]))
            start, end = times.split(" --> ")
            if i:
                self.assertEqual(start, previous)
            previous = end
            seconds = float(start.split(":")[-1].replace(",", "."))
            self.assertIn(seconds, frames_at)
            pos = round((1 + seconds) * lr.RATE)
            window = sound[pos:pos + lr.RATE // 5]
            self.assertAlmostEqual(np.argmax(abs(np.fft.rfft(window)))*5, 600 if i % 2 == 0 else 900, delta=10)
        frames = self.decode("-map", "0:v", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo")
        frames = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 720, 1280, 3)
        self.assertGreater(frames[0, 160, 1000, 0], 210)
        self.assertGreater(frames[-1, 160, 1000, 2], 210)
        # Both subtitle rows have visible text against a dark backing.
        for region in (frames[0, 450:565], frames[0, 576:661]):
            self.assertGreater(np.count_nonzero(region.min(axis=2) > 120), 500)
            self.assertLess(np.median(region), 55)

    async def test_shared_cache_and_replay_reuse_unchanged_text_and_repair_bad_wav(self):
        self.duration = .8
        await self.render(second="")
        self.assertEqual(len(self.srt), 18)
        self.assertEqual([turn.splitlines()[2] for turn in self.srt], [s["text"] for s in self.episode["lines"]]*3)
        self.assertTrue(all(len(entry.splitlines()) == 3 for entry in self.srt))
        self.assertEqual(len(self.calls), 6)
        self.dest = self.root / "other"
        self.episode["lines"][0]["translation"] = "Bản dịch vừa sửa."
        await self.render()
        self.assertIn("Bản dịch vừa sửa.", self.srt[0])
        self.assertEqual(len(self.calls), 6)
        paths = await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        paths[3].write_bytes(b"invalid")
        self.episode["lines"][0]["text"] = "Ein neuer Satz."
        await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(lr._valid_voice(paths[3]))

    async def test_oversized_or_sparse_script_keeps_existing_files(self):
        self.dest.mkdir()
        for filename in ("movie.mp4", "subtitles.srt"):
            (self.dest / filename).write_bytes(b"old")
        self.duration = 7.
        with self.assertRaisesRegex(lr.ListeningError, "quá dài"):
            await self.render()
        with self.assertRaisesRegex(lr.ListeningError, "quá ngắn"):
            await self.render(seconds=5400)
        with self.assertRaisesRegex(lr.ListeningError, "quá ngắn"):
            await self.render(seconds=600)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual([p.read_bytes() for p in self.dest.iterdir()], [b"old", b"old"])

    async def test_slightly_long_audio_is_fitted_and_full_90_minute_plan_has_no_drift(self):
        self.duration = 4.95
        await self.render()
        self.assertEqual(len(self.srt), 6)
        path = next((self.cache / "voices").glob("*.wav"))
        self.assertAlmostEqual(sf.info(path).duration, self.duration)
        slots = await lr._timeline([path]*900, self.episode["lines"]*150, 5400, self.root, self.ff, lambda: False)
        self.assertEqual(len(slots), 900)
        self.assertEqual(slots[-1][-1], 5400*lr.FPS)
        self.assertTrue(all(slot[3] < slot[5] < slot[6] for slot in slots))

    async def test_cancel_stops_waiting_workers_and_does_not_publish(self):
        entered = asyncio.Event()

        async def blocked(*args):
            entered.set()
            await asyncio.Event().wait()

        with patch.object(lr, "_speak", blocked), self.assertRaises(asyncio.CancelledError):
            await self.render(cancel=entered.is_set)
        self.assertFalse(list(self.dest.iterdir()))
        await self.render()

    async def test_provider_failure_is_retried_and_resume_reuses_every_other_voice(self):
        paths = await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        paths[4].unlink()
        with patch.object(lr, "_speak", side_effect=RuntimeError("sensitive endpoint")) as speak, \
             patch.object(asyncio, "sleep"):
            with self.assertRaisesRegex(lr.ListeningError, "lượt 5") as error:
                await self.render()
            self.assertNotIn("sensitive", str(error.exception))
            self.assertEqual(speak.await_count, 3)
            self.assertFalse((self.dest / "movie.mp4").exists())
        await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        self.assertEqual(len(self.calls), 7)

    async def test_local_vietnamese_is_opt_in_cached_separately_and_uses_one_turbo_session(self):
        for line in self.episode["lines"]:
            line["text"], line["translation"] = line["translation"], line["text"]
        calls = []

        async def fake_piper(command, text, destination, error, timeout):
            calls.append(text)
            self.assertNotIn(text, command)
            t = np.arange(lr.RATE * 4) / lr.RATE
            sf.write(destination, .35 * np.sin(600 * 2 * np.pi * t), lr.RATE)

        # Exercise the same long-lived stdin/stdout protocol without having
        # to install or download either speech model on the test machine.
        sample = self.root / "sample.wav"
        sf.write(sample, .35 * np.sin(900 * 2 * np.pi * np.arange(lr.RATE * 4) / lr.RATE), lr.RATE)
        script = f"""
import sys, shutil
for line in sys.stdin.buffer:
    assert line.decode('utf-8').strip()
    shutil.copyfile({str(sample)!r}, "turbo.wav")
    print("NOVACUT_WAV_READY", flush=True)
"""
        with (patch.object(lr, "_TURBO", script),
              patch.object(local_voice, "_piper_settings", return_value=(["piper"], self.root / "test.onnx")),
              patch.object(local_voice, "_voice_command", fake_piper),
              patch.object(local_voice, "podcast_python", return_value=Path(sys.executable)) as installed):
            await asyncio.wait_for(lr.render_episode(
                self.episode, "vi", "de", "B1", 30, self.images, self.dest,
                lambda *args: None, lambda: False, voice_cache=self.cache, local_vi=True, natural=False,
            ), 30)
            installed.assert_called_once_with()
        self.assertTrue((self.dest / "movie.mp4").is_file())
        self.assertEqual(calls, [line["text"] for line in self.episode["lines"][::2]])
        self.assertFalse(self.calls)
        with (patch.object(local_voice, "_piper_settings", side_effect=AssertionError),
              patch.object(local_voice, "podcast_python", side_effect=AssertionError)):
            local = await lr.prepare_voices(self.episode, "vi", "B1", self.cache, local_vi=True, natural=False)
            self.assertFalse(self.calls)
            online = await lr.prepare_voices(self.episode, "vi", "B1", self.cache, natural=False)
            self.assertEqual(len(self.calls), 6)
            self.assertEqual([p.name for p in online], [p.name for p in local])
            self.assertTrue(all(p.parent.name == "voices-vi-local" for p in local))
            self.assertTrue(all(p.parent.name == "voices" for p in online))
            await lr.prepare_voices(self.episode, "de", "B1", self.cache, local_vi=True)
            self.assertEqual(len(self.calls), 12)

    async def test_missing_local_models_are_reported_without_network_fallback(self):
        with patch.object(local_voice, "_piper_settings", return_value=None):
            with self.assertRaisesRegex(lr.ListeningError, "Piper"):
                await lr.prepare_voices(self.episode, "vi", "B1", self.cache, local_vi=True, natural=False)
        with (patch.object(local_voice, "_piper_settings", return_value=(["piper"], self.root / "test.onnx")),
              patch.object(local_voice, "podcast_python", return_value=None)):
            with self.assertRaisesRegex(lr.ListeningError, "VieNeu"):
                await lr.prepare_voices(self.episode, "vi", "B1", self.cache, local_vi=True)
        self.assertFalse(self.calls)

    async def test_natural_local_duet_uses_two_turbo_presets_and_keeps_written_names(self):
        episode = {"lines": [
            {"speaker": "female", "text": "Jonas, về thôi!"},
            {"speaker": "male", "text": "Ừ, Mara."},
        ]}
        sample = self.root / "turn.wav"
        sf.write(sample, .35*np.sin(520*2*np.pi*np.arange(lr.RATE)/lr.RATE), lr.RATE)
        script = f"""
import json, sys, shutil
for i, line in enumerate(sys.stdin.buffer):
    text, presets = json.loads(line)
    assert presets == [['Đoan Trang', 'Trúc Ly'], ['Xuân Vĩnh', 'Hải Đăng']][i]
    assert text == ['Yô nas, về thôi!', 'Ừ, Ma ra.'][i]
    shutil.copyfile({str(sample)!r}, "turbo.wav")
    print("NOVACUT_WAV_READY", flush=True)
"""
        with (patch.object(lr, "_TURBO", script),
              patch.object(local_voice, "_piper_settings", side_effect=AssertionError),
              patch.object(local_voice, "podcast_python", return_value=Path(sys.executable))):
            takes = await lr.prepare_voices(episode, "vi", "B1", self.cache, local_vi=True, natural=True)
        self.assertEqual(episode["lines"][0]["text"], "Jonas, về thôi!")
        self.assertEqual(episode["lines"][1]["text"], "Ừ, Mara.")
        self.assertTrue(all(abs(sf.info(w).duration-1.) < .02 for w in takes))
        self.assertFalse(self.calls)

    async def test_preview_matches_first_dialogue_pass_and_separates_practice_cache(self):
        snippet = {**self.episode, "lines": self.episode["lines"][:4]}
        await lr.render_preview(snippet, "de", "B1", self.dest, lambda *args: self.updates.append(args),
                                lambda: False, voice_cache=self.cache)
        preview, rate = sf.read(self.dest / "preview.wav")
        self.assertEqual(rate, lr.RATE)
        self.assertEqual(self.updates[-1][:2], (5, 5))
        paths = await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        self.assertEqual(len(self.calls), 6)
        slots = await lr._timeline(paths, self.episode["lines"], 60, self.root, self.ff, lambda: False)
        self.assertEqual((len(slots), slots[-1][-1]), (12, 60*lr.FPS))
        self.assertLess(slots[0][-1]-slots[0][-2], slots[6][-1]-slots[6][-2])
        self.assertLess(slots[5][-1], 27*lr.FPS)
        for i, _, _, start, lead, _, _ in slots[:4]:
            raw = sf.read(paths[i])[0]
            pos = (start+lead) * lr.TICK
            np.testing.assert_array_equal(preview[pos:pos+len(raw)], raw)
        old = await lr.prepare_voices(snippet, "de", "B1", self.cache, natural=False)
        self.assertTrue(all(path not in paths for path in old))
        self.assertTrue(all(s[2] == "-5%" for s in self.calls[-4:]))
        with self.assertRaisesRegex(lr.ListeningError, "bốn"):
            await lr.render_preview(self.episode, "de", "B1", self.dest, lambda *args: None,
                                    lambda: False, voice_cache=self.cache)

    async def test_fit_voice_single_pass_exact_movie_and_rejection_of_oversize(self):
        async def export(natural):
            return await lr.render_episode(self.episode, "de", "vi", "B1", 5400, self.images, self.dest,
                                           lambda *args: None, lambda: False, voice_cache=self.cache,
                                           natural=natural, fit_voice=True)
        with self.assertRaisesRegex(lr.ListeningError, "tự nhiên"):
            await export(False)
        self.assertFalse(self.calls)
        duration = await export(True)
        self.assertTrue(24 < duration < 27)
        self.assertEqual(len(self.calls), 6)
        srt = (self.dest / "subtitles.srt").read_text(encoding="utf-8")
        self.assertEqual(srt.count("-->"), 6)
        self.assertIn("--> " + lr._timestamp(duration), srt)
        probe = subprocess.check_output([self.probe, "-v", "error", "-show_entries", "stream=duration",
                                         "-of", "json", str(self.dest / "movie.mp4")], timeout=15)
        for s in json.loads(probe)["streams"]:
            self.assertAlmostEqual(float(s["duration"]), duration, delta=.005)
        wave = next((self.cache / "voices").glob("*.wav"))
        with self.assertRaisesRegex(lr.ListeningError, "90 phút"):
            await lr._timeline([wave]*1500, self.episode["lines"]*250, 0, self.root, self.ff,
                               lambda: False, fit_voice=True)

    async def test_near_double_reserves_replay_and_never_edits_cached_wave(self):
        paths = await lr.prepare_voices(self.episode, "de", "B1", self.cache)
        original = [p.read_bytes() for p in paths]
        for target in (51, 49):
            slots = await lr._timeline(paths.copy(), self.episode["lines"], target,
                                       self.root, self.ff, lambda: False)
            self.assertEqual(len(slots), 12)
            self.assertEqual(slots[-1][-1], target*lr.FPS)
            self.assertLess(max(s[-1]-s[-2] for s in slots), lr.FPS)
        self.assertEqual([p.read_bytes() for p in paths], original)

    async def test_shorten_long_silence_but_leave_breaths_and_recording_untouched(self):
        path, output = self.root / "original.wav", self.root / "trimmed.wav"
        tone = np.sin(np.arange(lr.RATE)*.1)*.35
        sf.write(path, np.concatenate([tone, np.zeros(lr.RATE), tone]), lr.RATE)
        self.assertEqual(lr._trim_dead_air(path, output), output)
        self.assertAlmostEqual(sf.info(output).duration, 2.5, places=3)
        self.assertEqual(sf.info(path).duration, 3.)
        sf.write(path, np.concatenate([tone, tone*.01, tone]), lr.RATE)
        self.assertEqual(lr._trim_dead_air(path, output), path)

    async def test_expressive_preview_is_opt_in_and_cache_matches_voice_direction_and_model(self):
        snippet = {**self.episode, "lines": self.episode["lines"][:2]}
        async def record(text, voice, instruction, output, ffmpeg):
            sf.write(output, .3*np.sin(350*2*np.pi*np.arange(lr.RATE)/lr.RATE), lr.RATE)
        with patch.object(director, "record", side_effect=record) as take:
            await lr.prepare_voices(snippet, "de", "B1", self.cache)
            take.assert_not_called()
            await lr.render_preview(snippet, "de", "B1", self.dest, lambda *args: None, lambda: False,
                                    voice_cache=self.cache, expressive=True)
            self.assertEqual([c.args[1] for c in take.await_args_list], ["marin", "cedar"])
            await lr.prepare_voices(snippet, "de", "B1", self.cache, expressive=True)
            self.assertEqual(take.await_count, 2)
            with patch.object(director, "direction", return_value="new mood"):
                await lr.prepare_voices(snippet, "de", "B1", self.cache, expressive=True)
            with patch.object(director, "MODEL", "other"):
                await lr.prepare_voices(snippet, "de", "B1", self.cache, expressive=True)
            self.assertEqual(take.await_count, 6)
            self.assertEqual(len(self.calls), 2)

    async def test_expressive_audio_no_auto_retry_no_edge_fallback_no_partial_cache(self):
        async def fail(text, voice, instruction, output, ffmpeg):
            sf.write(output, np.ones(lr.RATE)*.1, lr.RATE)
            raise RuntimeError("private")
        with patch.object(director, "record", side_effect=fail) as take:
            with self.assertRaisesRegex(lr.ListeningError, "lượt 1") as failure:
                await lr.prepare_voices(self.episode, "de", "B1", self.cache, expressive=True)
            take.assert_awaited_once()
            self.assertNotIn("private", str(failure.exception))
            self.assertFalse(self.calls)
            self.assertFalse(list((self.cache / "voices-expressive").iterdir()))

    async def test_edge_adapter_uses_selected_role_and_decodes_an_actual_mp3(self):
        mp3 = self.root / "test.mp3"
        subprocess.run([self.ff, "-v", "error", "-f", "lavfi", "-i", "sine=duration=1:sample_rate=24000",
                        "-c:a", "libmp3lame", str(mp3)], timeout=15, check=True)

        async def save(dest):
            shutil.copyfile(mp3, dest)

        with patch("edge_tts.Communicate") as edge:
            edge.return_value.save = save
            path = self.root / "test.wav"
            await self.adapter("Hallo!", "de-DE-KatjaNeural", "-5%", path, self.ff)
            edge.assert_called_once_with(text="Hallo!", voice="de-DE-KatjaNeural", rate="-5%")
        self.assertTrue(lr._valid_voice(path))
        self.assertAlmostEqual(sf.info(path).duration, 1., delta=.04)
