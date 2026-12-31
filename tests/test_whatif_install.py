"""Check the resources and a complete offline export on each desktop runner."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from zipfile import ZipFile

from PIL import Image

from app.ai_creator import whatif_cover, whatif_media
from app.ai_creator.whatif_api import RenderRequest
from app.ai_creator.whatif_script import Draft, make_story
from app.config import ensure_ffmpeg


class InstalledWhatIf(IsolatedAsyncioTestCase):
    def test_all_illustrations_are_in_package(self):
        # Without these assets the renderer silently falls back to a 3D portrait.
        actions = {"freeze", "float", "grow", "jump", "magnet", "shrink"}
        self.assertEqual(set(whatif_cover.CATALOG), actions)
        for action in actions:
            with self.subTest(action=action):
                with Image.open(whatif_cover.ART / (action + ".png")) as art:
                    self.assertGreaterEqual(art.width, 1280)
                    self.assertGreaterEqual(art.height, 720)
                    art.verify()

    async def test_thai_mp4_subtitles_and_artwork_in_unicode_path(self):
        story = await make_story(Draft(idea="Mất trọng lực", language="th"))
        story.shots = story.shots[:1]
        story.shots[0].seconds = 0.5
        story.shots[0].text = "บินแล้ว!"
        payload = RenderRequest(kind="render", story=story, captions=True, voice="silent")
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "Phim ngắn ไทย"
            dest.mkdir()
            files, meta = await whatif_media.create(payload.model_dump(), dest, Path(tmp),
                                                    lambda *_: None, lambda: False)
            self.assertIn("WhatIf.zip", files)
            self.assertEqual(meta["frames"], 12)
            ffmpeg, probe = ensure_ffmpeg()
            movie = str(dest / "WhatIf.mp4")
            data = subprocess.check_output([probe, "-v", "error", "-show_streams", "-of", "json", movie],
                                           timeout=30)
            streams = json.loads(data)["streams"]
            self.assertEqual({s["codec_type"] for s in streams}, {"video", "audio"})
            video = next(s for s in streams if s["codec_type"] == "video")
            self.assertEqual((video["width"], video["height"]), (720, 1280))
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", movie,
                            "-f", "null", "-"], timeout=30, check=True)
            with ZipFile(dest / "WhatIf.zip") as z:
                self.assertIsNone(z.testzip())
                self.assertIn(story.shots[0].text, z.read("WhatIf.srt").decode("utf-8"))
                self.assertEqual(json.loads(z.read("WhatIf.json"))["language"], "th")
                with z.open("WhatIf.jpg") as f, Image.open(f) as image:
                    self.assertEqual(image.size, (1280, 720))
                    image.verify()
