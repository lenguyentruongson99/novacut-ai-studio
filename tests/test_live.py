import io
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from app import livestream_engine as live


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.manager = live.LiveStreamManager()
        self.session = live.LiveSessionStatus(
            stream_id="id", title="test", status="starting", started_at=0
        )
        self.manager.sessions["id"] = self.session
        self.manager._stop_flags["id"] = False

    def test_mixed_codec_or_clock(self):
        first = dict(has_video=True, has_audio=True, width=160, height=90,
                     vcodec="h264", video_time_base="1/12000")
        for other in (dict(vcodec="vp9"), dict(video_time_base="1/90000")):
            with self.subTest(other=other), patch.object(
                live, "get_media_info", side_effect=[first, dict(first, **other)]
            ), patch.object(live, "ffmpeg_has_encoder", return_value=False), patch.object(
                live, "ensure_ffmpeg", return_value=("ffmpeg", "")
            ), patch.object(subprocess, "run") as run:
                playlist, audio = live._prepare_seamless_playlist(
                    [Path("a"), Path("b")], self.folder, 160, 90, 30
                )
                self.assertEqual(run.call_count, 2)
                self.assertIn("seg_norm_001.ts", playlist.read_text())
                self.assertTrue(audio)

    def test_small_video_filter_local(self):
        ffmpeg, _ = live.ensure_ffmpeg()
        req = live.StartLiveRequest(destinations=[], blur_source_logo="both_top")
        fc, branches = live._build_live_filter_complex(
            req, [("main", 160, 90, None)], False, False, None
        )
        _, video, audio = branches[0]
        subprocess.run(
            [ffmpeg, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-t", "0.3",
             "-i", "testsrc2=size=160x90:rate=30:duration=0.3",
             "-filter_complex", fc, "-map", video, "-map", audio, "-map", "[vjpg]",
             "-t", "0.3", "-f", "null", "-"],
            timeout=8, check=True,
        )

    async def test_stopped_and_missing_session(self):
        self.assertIsNone(self.manager.stop_stream("unknown"))
        self.assertNotIn("unknown", self.manager._stop_flags)
        p = MagicMock()
        self.manager._procs["id"] = [p]
        self.manager.stop_stream("id")
        self.manager.stop_stream("id")
        p.terminate.assert_called_once()
        self.assertEqual(self.session.status, "stopped")

    async def test_finite_muted_playlist_with_one_failed_destination(self):
        targets = [(live.LiveDestination(), label, "rtmp://example.invalid/" + label)
                   for label in ("a123", "b456")]
        req = live.StartLiveRequest(destinations=[d for d, _, _ in targets],
                                    audio_vol=0, loop_forever=False, auto_reconnect=False)
        proc = MagicMock()
        proc.wait.return_value = proc.poll.return_value = 0
        proc.stderr = io.StringIO("Slave 'rtmp://example.invalid/a123' failed\n"
                                  "frame=30 fps=30 bitrate=1\n")
        part = self.folder / "seg_norm_000.ts"
        part.touch()
        with patch.object(live, "ensure_ffmpeg", return_value=("ffmpeg", "")), patch.object(
            subprocess, "Popen", return_value=proc
        ) as launch:
            await self.manager._supervise("id", self.folder, Path("playlist.txt"),
                                          True, None, targets, req, False)
        self.assertIn("-shortest", launch.call_args.args[0])
        self.assertTrue(proc.stderr.closed)
        self.assertFalse(part.exists())
        self.assertNotIn("id", self.manager._procs)
        self.assertNotIn("id", self.manager._stop_flags)
        self.assertNotIn("rtmp://", " ".join(self.session.recent_logs))
        self.assertEqual(self.session.status, "stopped")
        self.assertIn("Lỗi", self.session.destination_statuses["a123"])
        self.assertIn("Đã dừng", self.session.destination_statuses["b456"])
