"""Offline checks for explicit, single-clip Vertex Veo in the legacy creator tools."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from PIL import Image

from app.ai_creator import cooking_studio, dance_studio, motion_engine, story_stitcher, talking_studio, video_engines
from app.ai_creator.muse_gateway import MuseError
from app.ai_creator.schemas import (
    CookingVlogRequest, DanceGenerateRequest, ScenePlan, StoryVideoRequest, TalkingAvatarRequest,
)
from app.ai_creator.veo_gateway import AmbiguousSubmission, VEO_MODELS


OPTIONS = {"veo_project": "demo-project", "veo_token": "demo-oauth", "veo_model": VEO_MODELS[1]}


class LegacyVeoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.photo = self.root / "pose.jpg"
        self.out = self.root / "out.mp4"
        Image.new("RGB", (128, 160), (120, 45, 60)).save(self.photo)

    def test_tokens_excluded_from_job_metadata_and_legacy_keys_do_not_trigger_gcloud(self):
        for cls, params in (
            (StoryVideoRequest, {"scenes": [], "video_engine": "veo3"}),
            (DanceGenerateRequest, {"motion_mode": "veo3_dance"}),
            (CookingVlogRequest, {"motion_engine": "veo3"}),
            (TalkingAvatarRequest, {"cloud_mode": "veo3_talk"}),
        ):
            with self.subTest(model=cls.__name__):
                key = "api_key" if cls is TalkingAvatarRequest else "gemini_api_key"
                req = cls(**params, **OPTIONS, **{key: "old-secret"})
                self.assertEqual(req.veo_options(), OPTIONS)
                self.assertNotIn("veo_token", req.model_dump())
                self.assertNotIn("demo-oauth", req.model_dump_json())
                self.assertNotIn("demo-oauth", repr(req))
                with self.assertRaisesRegex(ValueError, "OAuth"):
                    cls(**params, **{key: "old-secret"}).veo_options()
                with patch("app.ai_creator.veo_config.configured_veo_project", return_value="env-project"):
                    auth = cls(**params).veo_options()
                self.assertEqual(auth, dict(veo_model=VEO_MODELS[0], veo_project="env-project", veo_token=""))
                with self.assertRaisesRegex(ValueError, "Veo 3.1"):
                    cls(**params, veo_model="deprecated-preview").veo_options()

    def test_status_retries_never_resubmit_and_preserve_first_frame(self):
        with (
            patch.object(video_engines, "VeoGateway") as factory,
            patch.object(video_engines, "english_prompt", return_value="A morning walk") as translate,
            patch.object(asyncio, "sleep", new_callable=AsyncMock),
        ):
            client = factory.return_value.__aenter__.return_value
            client.submit.return_value = {"id": "operation"}
            done = {"id": "operation", "status": "succeeded"}
            client.poll.side_effect = [
                MuseError("Busy", retryable=True), {"status": "running"}, done,
            ]
            output = asyncio.run(video_engines.generate_veo3_clip(
                "Đi dạo buổi sáng", self.out, **OPTIONS, init_image_path=self.photo, aspect_ratio="9:16", duration=6,
            ))
        factory.assert_called_once_with("demo-project", "demo-oauth")
        client.check.assert_awaited_once()
        translate.assert_awaited_once_with("Đi dạo buổi sáng")
        client.submit.assert_awaited_once()
        args = client.submit.await_args.kwargs
        self.assertEqual(args["model"], VEO_MODELS[1])
        self.assertEqual(args["prompt"], "A morning walk")
        self.assertEqual(args["duration"], 6)
        self.assertEqual(args["ratio"], "9:16")
        self.assertEqual(args["init_image_path"], self.photo)
        self.assertEqual(client.poll.await_count, 3)
        client.poll.assert_awaited_with("operation")
        client.download.assert_awaited_once_with(done, self.out)
        self.assertEqual(output, self.out)

    def test_unknown_submission_stops_motion_without_charging_another_service(self):
        with (
            patch.object(video_engines, "VeoGateway") as factory,
            patch.object(motion_engine, "_resolve_fal_key") as resolve,
            patch.object(motion_engine, "generate_muse_cloud_clip") as kling,
            patch.object(motion_engine, "generate_wan_realistic_dance_clip") as wan,
        ):
            client = factory.return_value.__aenter__.return_value
            client.submit.side_effect = AmbiguousSubmission()
            with self.assertRaises(AmbiguousSubmission):
                asyncio.run(motion_engine.animate_real_human_clip(
                    self.photo, "A cook stirs soup", self.out, preferred="veo3", **OPTIONS,
                ))
        client.submit.assert_awaited_once()
        client.poll.assert_not_called()
        resolve.assert_not_called()
        kling.assert_not_called()
        wan.assert_not_called()

    def test_auto_kling_and_wan_never_choose_veo(self):
        for choice in ("auto", "kling", "wan"):
            with (
                self.subTest(choice=choice),
                patch.object(motion_engine, "generate_veo3_clip") as veo,
                patch.object(motion_engine, "generate_muse_cloud_clip", side_effect=ValueError),
                patch.object(motion_engine, "generate_wan_realistic_dance_clip", side_effect=ValueError),
                self.assertRaisesRegex(RuntimeError, "NO_REAL_MOTION_ENGINE"),
            ):
                asyncio.run(motion_engine.animate_real_human_clip(
                    self.photo, "motion", self.out, preferred=choice, fal_key="fallback", **OPTIONS,
                ))
            veo.assert_not_called()

    def test_story_preflights_all_prompts_and_chains_the_last_frame(self):
        scenes = [
            ScenePlan(scene_number=i, title="A", narration="", veo3_prompt=prompt, muse_prompt="")
            for i, prompt in enumerate(("Rolling hills", " "), 1)
        ]
        req = StoryVideoRequest(scenes=scenes, video_engine="veo3", **OPTIONS)
        with (
            patch.object(story_stitcher, "_synth_narration_wav", return_value=0),
            patch.object(story_stitcher, "extract_last_frame", side_effect=lambda _, dst: dst),
            patch.object(story_stitcher, "_normalize_clip_duration_and_res"),
            patch.object(story_stitcher, "generate_veo3_clip", side_effect=[self.out, MuseError("filtered")]) as veo,
        ):
            with self.assertRaisesRegex(ValueError, "tất cả"):
                asyncio.run(story_stitcher.create_seamless_story_movie(req, self.root))
            veo.assert_not_called()
            req.scenes[1].veo3_prompt = "A green field"
            with self.assertRaisesRegex(MuseError, "filtered"):
                asyncio.run(story_stitcher.create_seamless_story_movie(req, self.root))
        self.assertEqual(veo.await_count, 2)
        self.assertIsNone(veo.await_args_list[0].kwargs["init_image_path"])
        self.assertEqual(veo.await_args.kwargs["init_image_path"], self.root / "last_01.png")
        self.assertEqual(veo.await_args.kwargs["veo_token"], OPTIONS["veo_token"])

    def test_turbo_cooking_propagates_veo_errors_instead_of_local_fallback(self):
        req = CookingVlogRequest(
            motion_engine="veo3", speed_mode="turbo", audio_mode="bgm_only", ending_rec_overlay=False,
            dish_name="", **OPTIONS,
        )
        with (
            patch.object(cooking_studio, "target_dimensions", return_value=(128, 160)),
            patch.object(cooking_studio, "get_cooking_3d_cache_dir", return_value=self.root),
            patch.object(cooking_studio, "get_cooking_assets_dir", return_value=self.root),
            patch.object(cooking_studio, "get_hypercut_assets_dir", return_value=self.root),
            patch.object(cooking_studio, "motion_capabilities", side_effect=AssertionError("unrelated keys")),
            patch.object(motion_engine, "generate_veo3_clip", side_effect=MuseError("filtered")) as veo,
            self.assertRaisesRegex(MuseError, "filtered"),
        ):
            asyncio.run(cooking_studio.create_long_cooking_vlog_video(
                req, self.root, uploaded_step_photos=[self.photo, self.photo],
            ))
        veo.assert_awaited_once()
        self.assertEqual(veo.await_args.kwargs["duration"], 6)
        self.assertEqual(veo.await_args.kwargs["veo_token"], OPTIONS["veo_token"])

    def test_cooking_rejects_more_scenes_than_confirmed(self):
        req = CookingVlogRequest(motion_engine="veo3", veo_clip_limit=1, **OPTIONS)
        with (
            patch.object(cooking_studio, "animate_real_human_clip") as animate,
            self.assertRaisesRegex(ValueError, "vượt mức"),
        ):
            asyncio.run(cooking_studio.create_long_cooking_vlog_video(
                req, self.root, uploaded_step_photos=[self.photo, self.photo],
            ))
        animate.assert_not_called()

    def test_mc_veo_uses_project_without_musetalk_key(self):
        req = TalkingAvatarRequest(script_text="Hello.", cloud_mode="veo3_talk", **OPTIONS)
        voice = Mock(save=AsyncMock())
        with (
            patch.object(talking_studio, "target_dimensions", return_value=(128, 160)),
            patch.object(talking_studio.edge_tts, "Communicate", return_value=voice),
            patch.object(talking_studio, "ensure_ffmpeg", return_value=("ffmpeg", "ffprobe")),
            patch.object(talking_studio.subprocess, "run"),
            patch.object(talking_studio.sf, "read", return_value=(np.zeros(100), 44100)),
            patch.object(talking_studio, "_synthesize_ambient_bgm", side_effect=lambda n, _: np.zeros((n, 2))),
            patch.object(talking_studio, "generate_veo3_clip", side_effect=MuseError("filtered")) as veo,
            self.assertRaisesRegex(MuseError, "filtered"),
        ):
            asyncio.run(talking_studio.create_talking_mc_video(req, self.root, uploaded_photo=self.photo))
        veo.assert_awaited_once()
        args = veo.await_args.kwargs
        self.assertEqual(args["veo_token"], OPTIONS["veo_token"])
        self.assertEqual(args["init_image_path"], self.root / "mc_avatar.jpg")
        self.assertNotIn("api_key", args)

    def test_unsupported_dance_layout_stops_before_creating_media(self):
        req = DanceGenerateRequest(motion_mode="veo3_dance", tiktok_format="beat_drop_transform", **OPTIONS)
        with self.assertRaisesRegex(ValueError, "tiêu chuẩn"):
            asyncio.run(dance_studio.create_female_dance_video(req, self.root))


if __name__ == "__main__":
    unittest.main()
