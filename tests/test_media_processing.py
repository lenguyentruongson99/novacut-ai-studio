"""Small local media fixtures. No external downloads, publication or user outputs."""
from __future__ import annotations

from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from app import media_utils, oss_powertools, video_editor, video_splicer
from app.config import ensure_ffmpeg
from app.frame_designer import compute_canvas_dimensions
from app.schemas import VideoEditOptions
from app.video_splicer import BatchSplitRequest, SpliceClipItem, SplicerRenderRequest


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        cls.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        cls.ffmpeg, cls.ffprobe = ensure_ffmpeg()
        cls.src, cls.silent, cls.tone = [cls.root / n for n in ("clip.mp4", "silent.mp4", "tone.wav")]

        def export(src, category, name):
            path = cls.root / (name + src.suffix)
            shutil.copyfile(src, path)
            return path

        for mod in (video_editor, video_splicer, oss_powertools):
            stack.enter_context(patch.object(mod, "save_to_output_folder", export))
        stack.enter_context(patch.object(video_editor, "EDITS_DIR", cls.root))
        stack.enter_context(patch.object(oss_powertools, "POWERTOOLS_DIR", cls.root))
        stack.enter_context(patch.multiple(
            video_splicer, SPLICER_DIR=cls.root, SPLICER_THUMBS_DIR=cls.root / "thumbs"
        ))
        # One long GOP, 3 seconds of picture and just half a second of audio.
        cls.ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=30:duration=3",
               "-c:v", "libx264", "-g", "120", str(cls.silent))
        cls.ff("-f", "lavfi", "-i", "sine=frequency=500:duration=0.5", str(cls.tone))
        cls.ff("-i", str(cls.silent), "-i", str(cls.tone), "-c:v", "copy", "-c:a", "aac", str(cls.src))

    @classmethod
    def ff(cls, *args):
        subprocess.run([cls.ffmpeg, "-v", "error", "-y", *args], check=True, timeout=15)

    def test_videotoolbox_must_encode_and_probe_is_cached(self):
        with patch.dict(media_utils._ENCODER_CACHE, clear=True), patch.object(
            media_utils, "ensure_ffmpeg", return_value=("ffmpeg", "ffprobe")
        ), patch("app.media_utils.subprocess.run", side_effect=[
            subprocess.CompletedProcess([], 0, stdout=" V..... h264_videotoolbox test"),
            subprocess.CompletedProcess([], 1),
        ]) as run:
            for _ in range(2):
                self.assertFalse(media_utils.ffmpeg_has_encoder("h264_videotoolbox"))
            self.assertEqual(run.call_count, 2)

    def test_editor_trim_speed_applies_only_to_source(self):
        opts = VideoEditOptions(trim_start="1", trim_end="2", speed=0.5, audio_mode="mix_music",
                                preserve_subtitles_on_transform=False)
        output = video_editor.process_video_edit(self.silent, self.root, opts, bgm_audio=self.tone)
        streams = json.loads(subprocess.check_output([
            self.ffprobe, "-v", "error", "-show_streams", "-of", "json", str(output)
        ]))["streams"]
        self.assertEqual({s["codec_type"] for s in streams}, {"video", "audio"})
        for stream in streams:
            self.assertAlmostEqual(float(stream["duration"]), 2.0, delta=0.08)

    def test_metadata_rotation_matches_ffmpeg_display_coordinates(self):
        metadata = {"streams": [
            {"codec_type": "video", "width": 64, "height": 64, "disposition": {"attached_pic": 1}},
            {"codec_type": "video", "width": 160, "height": 90, "side_data_list": [{"rotation": -90}]},
        ]}
        with patch.object(media_utils, "run_cmd", return_value=subprocess.CompletedProcess([], 0, json.dumps(metadata))):
            info = media_utils.get_media_info(self.src)
        self.assertEqual((info["width"], info["height"]), (90, 160))

    def test_original_aspect_ratio_at_4k(self):
        self.assertEqual(compute_canvas_dimensions(2560, 1080, "original", "2160p"), (3840, 1620))
        self.assertEqual(compute_canvas_dimensions(1080, 2560, "original", "2160p"), (1620, 3840))

    def test_editor_rejects_inverted_range(self):
        with self.assertRaisesRegex(ValueError, "Mốc kết thúc"):
            video_editor.process_video_edit(self.silent, self.root, VideoEditOptions(
                trim_start="2", trim_end="1", preserve_subtitles_on_transform=False,
            ))

    def test_small_blur_and_eof_snapshot(self):
        edited = video_editor.process_video_edit(self.silent, self.root, VideoEditOptions(
            trim_end="0.3", preserve_subtitles_on_transform=False,
            erase_regions=[dict(x=0.2, y=0.1, w=0.1, h=0.1, mode="blur")],
        ))
        self.assertAlmostEqual(media_utils.get_media_info(edited)["duration"], 0.3, delta=0.05)
        with Image.open(video_editor.extract_snapshot_png(self.silent, 3.0)) as img:
            self.assertEqual(img.size, (160, 90))
        with self.assertRaisesRegex(ValueError, "không có âm thanh"):
            video_editor.extract_video_mp3(self.silent)

    def test_short_soundtrack_does_not_truncate_rotated_picture(self):
        req = SplicerRenderRequest(resolution="720p", clips=[SpliceClipItem(path=str(self.src), rotate_deg=90)])
        output, duration = video_splicer.execute_splicer_job(req, self.root, lambda *_: None, threading.Event())
        info = media_utils.get_media_info(output)
        self.assertTrue(info["has_audio"])
        self.assertEqual((info["width"], info["height"]), (720, 1280))
        self.assertAlmostEqual(duration, 3, delta=0.1)

    def test_three_equal_parts_do_not_repeat_gop_preroll(self):
        result = video_splicer.run_batch_video_splitter(BatchSplitRequest(
            video_path=str(self.silent), split_mode="by_parts", num_parts=3, fast_stream_copy=True,
        ))
        self.assertEqual(result["count"], 3)
        for part in result["parts"]:
            info = media_utils.get_media_info(Path(part["saved_path"]))
            self.assertAlmostEqual(info["duration"], 1.0, delta=0.08)

    def test_fixed_intervals_do_not_stop_at_part_80(self):
        with patch.object(video_splicer, "get_media_info", return_value={
            "duration": 270.0, "vcodec": "h264", "has_video": True,
        }), patch.object(video_splicer, "run_cmd"), patch.object(
            video_splicer, "save_to_output_folder", return_value=self.src,
        ):
            result = video_splicer.run_batch_video_splitter(BatchSplitRequest(
                video_path=str(self.silent), split_mode="by_seconds", segment_seconds=3,
            ))
        self.assertEqual(result["count"], 90)
        self.assertEqual(result["parts"][-1]["end_sec"], 270)

    def test_mastering_retains_longer_picture(self):
        result = oss_powertools.run_spotify_pedalboard_mastering(self.src)
        info = media_utils.get_media_info(Path(result["saved_path"]))
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 3.0, delta=0.08)

    def test_jumpcut_rejects_missing_audio(self):
        with self.assertRaisesRegex(ValueError, "không có âm thanh"):
            oss_powertools.run_auto_editor_jumpcut(self.silent)
        self.assertFalse(list(self.root.glob("jumpcut_*")))

    @unittest.skipUnless(Path(oss_powertools.AUTO_EDITOR_BIN).is_file(), "Auto-Editor is not installed")
    def test_jumpcut_removes_pause_and_cleans_scratch_on_success_and_failure(self):
        clip = self.root / "Kiểm tra khoảng lặng.mp4"
        self.ff("-i", str(self.silent), "-f", "lavfi", "-i", "sine=frequency=500:duration=3",
                "-af", "volume=enable='between(t,0.5,2.5)':volume=0", "-c:v", "copy", "-c:a", "aac", str(clip))
        result = oss_powertools.run_auto_editor_jumpcut(clip)
        video = media_utils.get_media_info(Path(result["saved_path"]))
        self.assertEqual((video["vcodec"], video["acodec"]), ("h264", "aac"))
        self.assertAlmostEqual(video["duration"], 1.36, delta=0.15)
        self.assertAlmostEqual(result["removed_seconds"], 1.64, delta=0.15)
        self.assertFalse(list(self.root.glob("jumpcut_*")))

        self.ff("-i", str(self.silent), "-f", "lavfi", "-i", "anullsrc=d=3", "-c:v", "copy", "-c:a", "aac", str(clip))
        with self.assertRaisesRegex(ValueError, "đủ lớn"):
            oss_powertools.run_auto_editor_jumpcut(clip)
        self.assertFalse(list(self.root.glob("jumpcut_*")))
