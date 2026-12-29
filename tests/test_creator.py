"""Offline checks for AI Creator. No API calls, models or user assets required."""

import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
import soundfile as sf
from PIL import Image

from app import continuity_memory as memory
from app import creator_extras as extras
from app.ai_creator import cooking_studio as cooking
from app.ai_creator import dance_studio as dance
from app.ai_creator import limb_kinematics
from app.ai_creator import prompt_director, video_engines
from app.ai_creator import story_stitcher as story
from app.ai_creator.config import ensure_ffmpeg
from app.ai_creator.schemas import CookingVlogRequest, DanceGenerateRequest, PromptDirectorRequest, ScenePlan, StoryVideoRequest


def streams(path):
    _, probe = ensure_ffmpeg()
    output = subprocess.check_output([
        probe, "-v", "error", "-show_entries", "stream=codec_type,duration,avg_frame_rate",
        "-of", "json", str(path),
    ])
    return {stream["codec_type"]: stream for stream in json.loads(output)["streams"]}


class CreatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="novacut's test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.photo = self.root / "approved.jpg"
        Image.new("RGB", (320, 200), (140, 45, 90)).save(self.photo)
        self.wav = self.root / "silent.wav"
        sf.write(str(self.wav), np.zeros(44100, dtype=np.float32), 44100)

    def test_storyboard_fallback_translation(self):
        translate = Mock(return_value="Translated line")
        with patch.dict(sys.modules, {
            "deep_translator": SimpleNamespace(GoogleTranslator=Mock(side_effect=RuntimeError)),
            "translators": SimpleNamespace(translate_text=translate),
        }), patch.object(prompt_director, "_translate_to_en", return_value="A journey"):
            req = PromptDirectorRequest(idea="Chuyến đi", scene_count=3, narration_lang="en")
            storyboard = prompt_director.build_storyboard_prompts(req)
        self.assertEqual(translate.call_count, 3)
        self.assertEqual([s.narration for s in storyboard.scenes], ["Translated line"] * 3)
        for scene in storyboard.scenes:
            self.assertIn(storyboard.character_bible, scene.muse_prompt)

    def test_continuity_late_render_and_history_after_restart(self):
        with (
            patch.object(memory, "MEMORY_FILE", self.root / "memory.json"),
            patch.object(memory, "BATCH_HISTORY_FILE", self.root / "history.json"),
            patch.object(memory, "_translate_to_en", side_effect=lambda text: text),
        ):
            manager = memory.ContinuityMemoryManager()
            first = manager.generate_seamless_batch(memory.BatchContinuityRequest(
                idea="The old lighthouse", clip_count=3, memory_mode="new_profile",
            ))
            profile_id = first.profile.profile_id
            second = manager.generate_seamless_batch(memory.BatchContinuityRequest(
                idea="The last light", clip_count=2, memory_mode="continue_story", profile_id=profile_id,
            ))
            self.assertEqual(second.clips[0].entry_bridge, first.clips[-1].exit_bridge)
            self.assertEqual([story._image_seed(c.veo3_prompt, i) for i, c in enumerate(second.clips)],
                             [first.profile.face_seed] * 2)
            self.assertEqual(len(first.profile.episodes), 1)
            manager.record_rendered_video(profile_id, "The old lighthouse", "one.mp4")
            saved = memory.ContinuityMemoryManager()
            episodes = saved.profiles[profile_id].episodes
            self.assertEqual([e.output_video_path for e in episodes], ["one.mp4", None])
            self.assertEqual(len(saved.batches[1].profile.episodes), 1)
            self.assertEqual(saved.batches[1].profile.episodes[0].output_video_path, "one.mp4")

    def test_cooking_two_uploaded_photos_keep_requested_runtime_and_subtitles(self):
        other = self.root / "second.png"
        Image.new("RGB", (160, 90), (20, 180, 90)).save(other)
        req = CookingVlogRequest(
            dish_name="", kitchen_asmr=False, ending_rec_overlay=False, burn_subtitles=True,
            duration_seconds=30, cut_cadence="classic_4_2s", target_fps=30,
        )

        async def silence(text, voice, destination):
            shutil.copyfile(self.wav, destination)
            return 1.0

        with (
            patch.object(cooking, "target_dimensions", return_value=(128, 96)),
            patch.object(cooking, "get_cooking_3d_cache_dir", return_value=self.root / "cache"),
            patch.object(cooking, "get_cooking_assets_dir", return_value=self.root / "assets"),
            patch.object(cooking, "get_hypercut_assets_dir", return_value=self.root / "assets"),
            patch.object(cooking, "motion_capabilities", return_value={}),
            patch.object(cooking, "_synth_narration_wav", new=silence),
            patch.object(cooking, "fetch_photorealistic_image", side_effect=AssertionError("unexpected generation")),
            patch.object(limb_kinematics, "get_cached_human_rig", return_value=None),
        ):
            result = asyncio.run(cooking.create_long_cooking_vlog_video(
                req, self.root, uploaded_music=self.wav, uploaded_step_photos=[self.photo, other],
            ))
        self.assertEqual(len(result["preview_images"]), 2)
        self.assertEqual(result["srt_file"], "cooking.srt")
        self.assertEqual(result["duration_sec"], 30.0)
        info = streams(result["output_mp4"])
        self.assertAlmostEqual(float(info["video"]["duration"]), 30, delta=.05)
        self.assertAlmostEqual(float(info["audio"]["duration"]), 30, delta=.05)

    def test_rapid_real_motion_cuts_advance_through_source(self):
        ffmpeg, _ = ensure_ffmpeg()
        original = self.root / "real.mp4"
        subprocess.run([
            ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x90:r=30:d=1",
            "-f", "lavfi", "-i", "color=blue:s=160x90:r=30:d=1",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(original),
        ], check=True)
        self.assertAlmostEqual(sum(cooking._shot_durations(4.5, 8, 30)), 4.5)
        out = cooking._fit_clip_to_duration_30fps(
            original, self.root / "second.mp4", .6, 160, 90, fps=60, start_sec=1.1,
        )
        preview = video_engines.extract_last_frame(out, self.root / "second.jpg")
        with Image.open(preview) as frame:
            self.assertGreater(frame.getpixel((30, 40))[2], 200)
        self.assertAlmostEqual(float(streams(out)["video"]["duration"]), .6, delta=.02)

    def test_creator_utilities_handle_short_audio_and_sparse_video(self):
        ffmpeg, _ = ensure_ffmpeg()
        short_audio = self.root / "sparse.mp4"
        subprocess.run([
            ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=blue:s=160x90:r=1:d=1",
            "-t", "0.15", "-i", str(self.wav),
            "-c:v", "libx264", "-c:a", "aac", str(short_audio),
        ], check=True)
        second = video_engines.render_cinematic_motion_clip(
            self.photo, self.root / "silent.mp4", .5, "pan_left", 160, 90, 30,
        )

        def save(source, category, title):
            return shutil.copy(source, self.root / source.name)

        with (
            patch.object(extras, "EXTRAS_DIR", self.root / "scratch"),
            patch.object(extras, "save_to_output_folder", side_effect=save),
        ):
            info = extras.render_split_screen_video(extras.SplitScreenRequest(
                video1_path=str(short_audio), video2_path=str(second),
            ))
            output = streams(info["saved_path"])
            self.assertAlmostEqual(float(output["video"]["duration"]), 1, delta=.05)
            self.assertAlmostEqual(float(output["audio"]["duration"]), 1, delta=.05)
            thumb = extras.generate_custom_thumbnail(extras.CustomThumbnailRequest(
                media_path=str(short_audio), timestamp_sec=2,
            ))
            self.assertTrue(Path(thumb["saved_path"]).is_file())
            with self.assertRaises(ValueError):
                extras.run_quick_video_utility(extras.QuickVideoUtilityRequest(
                    video_path=str(second), utility="gif", start_time=5,
                ))
            self.assertEqual(list(extras.EXTRAS_DIR.iterdir()), [])

    def test_approved_portrait_and_steady_frame_rate(self):
        req = DanceGenerateRequest(
            precomputed_model_path=str(self.photo), camera_cut_mode="steady_full",
            target_fps=30, shop_safe_audio=False,
        )
        with (
            patch.object(dance, "target_dimensions", return_value=(128, 192)),
            patch.object(dance, "motion_capabilities", return_value={}),
            patch.object(dance, "fetch_photorealistic_image", side_effect=AssertionError("unexpected generation")),
        ):
            result = asyncio.run(dance.create_female_dance_video(req, self.root, uploaded_music=self.wav))
        self.assertEqual(result["preview_images"], ["pose_01.jpg"])
        with Image.open(self.root / "pose_01.jpg") as pose:
            np.testing.assert_allclose(pose.getpixel((50, 50)), (140, 45, 90), atol=3)
        info = streams(result["output_mp4"])
        self.assertEqual(info["video"]["avg_frame_rate"], "30/1")
        self.assertAlmostEqual(float(info["video"]["duration"]), 1, delta=.05)
        self.assertIn("audio", info)

    def test_missing_approved_portrait_does_not_switch_models(self):
        req = DanceGenerateRequest(precomputed_model_path=str(self.root / "missing.jpg"))
        with self.assertRaisesRegex(ValueError, "khóa"):
            asyncio.run(dance.prepare_fashion_model_portrait(req, self.root, 160, 90))

    def test_cloud_dance_providers_keep_recorded_model_and_requested_frame_rate(self):
        source = video_engines.render_cinematic_motion_clip(
            self.photo, self.root / "provider.mp4", 1.4, "zoom_in", 160, 90, 24,
        )

        async def fake_clip(**options):
            shutil.copyfile(source, options["out_mp4"])

        for name, fps in (("musepose_cloud", 30), ("veo3_dance", 60)):
            req = DanceGenerateRequest(
                motion_mode=name, target_fps=fps, shop_safe_audio=False, driving_dance_url="https://example.test/clip",
                veo_project="test-project", veo_token="test-oauth", muse_api_key="mock",
            )
            with (
                self.subTest(provider=name),
                patch.object(dance, "target_dimensions", return_value=(128, 192)),
                patch.object(dance, "motion_capabilities", return_value={}),
                patch.object(dance, "generate_muse_cloud_clip", side_effect=fake_clip) as muse,
                patch.object(dance, "generate_veo3_clip", side_effect=fake_clip) as veo,
                patch.object(dance, "animate_real_human_clip", side_effect=AssertionError("unexpected fallback")),
                patch.object(dance, "fetch_photorealistic_image", side_effect=AssertionError("unexpected generation")),
            ):
                result = asyncio.run(dance.create_female_dance_video(
                    req, self.root, uploaded_photo=self.photo, uploaded_music=self.wav,
                ))
                if name == "musepose_cloud":
                    muse.assert_awaited_once()
                    veo.assert_not_called()
                    self.assertEqual(muse.call_args.kwargs["driving_video_url"], req.driving_dance_url)
                else:
                    veo.assert_awaited_once()
                    self.assertEqual(veo.call_args.kwargs["veo_project"], "test-project")
                    self.assertEqual(veo.call_args.kwargs["veo_token"], "test-oauth")
                    self.assertEqual(veo.call_args.kwargs["duration"], 6)
                    self.assertNotIn("api_key", veo.call_args.kwargs)
                    muse.assert_not_called()
                self.assertTrue(result["is_real_motion"])
                self.assertEqual(result["preview_images"], ["pose_01.jpg"])
                info = streams(result["output_mp4"])
                self.assertEqual(info["video"]["avg_frame_rate"], f"{fps}/1")
                self.assertAlmostEqual(float(info["video"]["duration"]), 1, delta=.04)
                self.assertAlmostEqual(float(info["audio"]["duration"]), 1, delta=.04)

    def test_stitch_preserves_uploaded_clip_durations_and_short_captions(self):
        clips = [
            video_engines.render_cinematic_motion_clip(
                self.photo, self.root / f"{i}.mp4", duration, "zoom_in", 160, 90, 30
            )
            for i, duration in enumerate((.5, 1.2))
        ]
        self.assertAlmostEqual(float(streams(clips[0])["video"]["duration"]), .5, delta=.02)
        for hint, expected_fps, expected_duration in ((.5, 60, 1.7), (5, 24, 1.45)):
            with (
                self.subTest(fps=expected_fps),
                patch.object(story, "target_dimensions", return_value=(160, 90)),
                patch.object(story, "_synth_narration_wav", new=AsyncMock(return_value=0.0)),
            ):
                scenes = [
                    ScenePlan(scene_number=i, title="Test", narration="First\nSecond",
                              veo3_prompt="", muse_prompt="", duration_hint=hint)
                    for i in (1, 2)
                ]
                req = StoryVideoRequest(scenes=scenes, bgm_style="none")
                with self.assertRaisesRegex(ValueError, "tệp video"):
                    asyncio.run(story.create_seamless_story_movie(req, self.root, clips[:1]))
                result = asyncio.run(story.create_seamless_story_movie(req, self.root, clips))
                info = streams(result["output_mp4"])
                self.assertEqual(info["video"]["avg_frame_rate"], f"{expected_fps}/1")
                for track in ("audio", "video"):
                    self.assertAlmostEqual(float(info[track]["duration"]), expected_duration, delta=.05)
                self.assertEqual(len(result["preview_images"]), 2)
                self.assertIn(r"First\NSecond", (self.root / "story.ass").read_text())
                times = [line.split(" --> ") for line in result["srt_path"].read_text().splitlines() if "-->" in line]
                self.assertEqual(len(times), 2)
                self.assertTrue(all(start < end for start, end in times))


if __name__ == "__main__":
    unittest.main()
