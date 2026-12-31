"""Offline HTTP workflow, cancellation, assembly, saved project and voice alignment."""
import asyncio
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np
import soundfile as sf
from fastapi import FastAPI
from PIL import Image

from app.ai_creator import whatif_api as api, whatif_media as media
from app.ai_creator.muse_assembly import _streams
from app.config import ensure_ffmpeg


BASE = api.PREFIX
STORY = {"title":"Nếu quả bóng biết bay?", "language":"vi", "idea":"Bóng nảy",
         "shots":[{"action":"ball", "place":"plaza","camera":"wide","emotion":"wow",
                   "strength":.9,"seconds":.5, "text":"Một quả bóng nảy lên!"}]}


def fake_frame(shot, t, elapsed, hero, width, height):
    return np.full((height,width,3), (18, round(174*t), 96), dtype=np.uint8)


def voice(duration, silent=False):
    stream = io.BytesIO()
    t = np.arange(int(duration*16000)) / 16000
    sf.write(stream, np.sin(t * 2100) * (0 if silent else .5), 16000, format="WAV")
    return stream.getvalue()


class WhatIfTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="NovaCut video ")))
        stack.enter_context(patch.object(api, "ROOT", root/"state"))
        stack.enter_context(patch.object(api, "get_output_root", return_value=root/"Dự án"))
        stack.enter_context(patch.object(media.whatif_3d, "render_frame", side_effect=fake_frame))
        self.ffmpeg, self.probe = await asyncio.to_thread(ensure_ffmpeg)
        app = FastAPI()
        app.include_router(api.router)
        await stack.enter_async_context(app.router.lifespan_context(app))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local"))

    async def start(self, **payload):
        response = await self.client.post(BASE+"/jobs", json=payload)
        self.assertEqual(response.status_code, 202, response.text)
        return BASE+"/jobs/"+response.json()["id"]

    async def wait(self, url):
        for _ in range(600):
            item = (await self.client.get(url)).json()
            if item["status"] != "running":
                return item
            await asyncio.sleep(.05)
        self.fail("job timed out")

    async def complete(self, **payload):
        item = await self.wait(await self.start(**payload))
        self.assertEqual(item["status"],"done",item)
        self.assertEqual(item["progress"],100)
        self.assertNotIn("output",item)
        return item

    async def test_draft_board_and_restart(self):
        info = (await self.client.get(BASE+"/info")).json()
        self.assertIn("silent", info["voices"])
        reply = await self.client.post(BASE+"/draft",json={"idea":"Mất trọng lực"})
        self.assertEqual(reply.status_code, 200)
        story = reply.json()
        item = await self.complete(kind="boards",story=story,ratio="16:9")
        board = (await self.client.get(item["files"][0]["url"])).content
        with Image.open(io.BytesIO(board)) as photo:
            self.assertGreater(photo.width, 512)
        jobs = (await self.client.get(BASE+"/jobs")).json()["jobs"]
        self.assertEqual(jobs[0]["payload"]["story"], story)
        jid = item["id"]
        file = api.ROOT/jid/"status.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        data["status"]="running"
        file.write_text(json.dumps(data), encoding="utf-8")
        stale = (await self.client.get(BASE+"/jobs/"+jid)).json()
        self.assertEqual(stale["status"], "failed")
        self.assertEqual((await self.client.get(item["files"][0]["url"])).status_code,404)

    async def test_localized_covers_and_saved_translations(self):
        info = (await self.client.get(BASE+"/info")).json()
        languages = {"vi", "de", "en", "th", "es", "fr"}
        self.assertEqual(set(info["languages"]), languages)
        self.assertTrue(all(len(info["voice_names"][lang]) == 2 for lang in languages))
        story = (await self.client.post(BASE+"/draft", json={"idea":"Mất trọng lực", "language":"th"})).json()
        with patch.object(media, "_voices", side_effect=AssertionError):
            job = await self.complete(kind="covers", story=story, voice="female")
        files = {f["label"]:f["url"] for f in job["files"]}
        response = await self.client.get(files.pop("WhatIf-covers.zip")+"?download=true")
        self.assertEqual(set(files), {f"WhatIf-{lang}.jpg" for lang in languages})
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), set(files))
            for name, url in files.items():
                jpg = (await self.client.get(url)).content
                self.assertEqual(jpg, archive.read(name))
                self.assertLess(len(jpg), 2_000_000)
                with Image.open(io.BytesIO(jpg)) as photo:
                    self.assertEqual(photo.size, (1280,720))
                    photo.verify()
        story["titles"] = {"es":"¡A volar!", "fr":"On décolle !"}
        saved = (await self.client.post(BASE+"/validate",json=story)).json()
        self.assertEqual(saved,story)
        custom = await self.complete(kind="covers", story=saved)
        self.assertEqual({f["label"] for f in custom["files"]},
                         {"WhatIf-th.jpg","WhatIf-fr.jpg","WhatIf-es.jpg","WhatIf-covers.zip"})
        for invalid in ({"bad":"x"},{"fr":""},{"th":"x"*101}):
            bad = await self.client.post(BASE+"/validate",json=dict(story,titles=invalid))
            self.assertEqual(bad.status_code,422)

    async def test_ball_and_file_access(self):
        item = await self.complete(kind="test",ratio="9:16",voice="male",effects=False)
        self.assertEqual([item[k] for k in ("duration","width","height","fps")],[5,288,512,12])
        target = item["files"][0]["url"]
        response = await self.client.get(target+"?download=true")
        self.assertIn("attachment",response.headers["content-disposition"])
        path = api.ROOT/"download.mp4"
        path.write_bytes(response.content)
        video,audio,container=await _streams(self.probe,path)
        self.assertEqual((video["width"],video["height"],int(video["nb_frames"])),(288,512,60))
        self.assertIsNotNone(audio)
        self.assertAlmostEqual(float(container["duration"]),5,delta=.09)
        self.assertEqual((await self.client.get(target.replace("WhatIf-test.mp4","status.json"))).status_code,404)
        self.assertEqual((await self.client.get(target.replace("WhatIf-test.mp4","WhatIf.glb"))).status_code,404)
        self.assertEqual((await self.client.get(BASE+"/jobs/bad")).status_code,422)

    async def test_render_uploaded_audio_align_glb_and_manifest(self):
        reply = await self.client.post(BASE+"/audio", content=voice(1.75))
        self.assertEqual(reply.status_code,200,reply.text)
        aid = reply.json()["id"]
        self.assertAlmostEqual(reply.json()["duration"],1.75,delta=.01)
        def export(path,shots,hero,aspect,cancel):
            self.assertEqual(shots[0]["seconds"],1.75)
            self.assertEqual(aspect,1)
            path.write_bytes(b"glTF")
        with patch.object(media.whatif_3d,"export_glb", side_effect=export), \
             patch.object(media.listening_render,"prepare_voices",side_effect=AssertionError):
            item = await self.complete(kind="render",story=STORY,narration=aid,voice="male",
                                       ratio="1:1",glb=True,brand="dethitiengduc.net")
        self.assertEqual(item["frames"], 42)
        file=next(f for f in item["files"] if f["label"].endswith(".zip"))
        with zipfile.ZipFile(io.BytesIO((await self.client.get(file["url"])).content)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()),{"WhatIf."+ext for ext in ("wav","srt","mp4","glb","json","jpg")}|{"timing.json"})
            self.assertEqual(json.loads(z.read("timing.json"))["duration"],1.75)
            self.assertIn("00:00:01,750",z.read("WhatIf.srt").decode())
            data,sr=sf.read(io.BytesIO(z.read("WhatIf.wav")))
            self.assertAlmostEqual(len(data)/sr,1.75)
            self.assertGreater(np.max(abs(data)),.3)
            self.assertLess(np.max(abs(data)),1)
            self.assertEqual(Image.open(io.BytesIO(z.read("WhatIf.jpg"))).size,(1280,720))

    async def test_voice_extension_and_failures(self):
        async def fake_voices(episode,lang,level,root,*args,**kwargs):
            self.assertFalse(kwargs.get("expressive", False))
            self.assertTrue(kwargs.get("natural"))
            wav=root/"recorded.wav"
            sf.write(wav,np.full(media.RATE,.2),media.RATE)
            return [wav]
        with patch.object(media.listening_render,"prepare_voices",side_effect=fake_voices):
            job = await self.complete(kind="preview", story=STORY, voice="female", captions=False)
            self.assertGreaterEqual(job["duration"],1.24)
        with patch.object(media.whatif_3d,"render_frame",side_effect=media.MediaError("Thử lại")):
            job = await self.wait(await self.start(kind="boards",story=STORY))
            self.assertEqual(job["status"],"failed")
            self.assertEqual(job["files"],[])

    async def test_piper_cache_shared_across_jobs(self):
        api.ROOT.mkdir()
        model = api.ROOT / "voice.onnx"
        model.touch()
        async def synthesize(text, path):
            path.write_bytes(voice(1.25))
        with patch.object(media.local_voice, "_piper_settings", return_value=(["piper"], model)), \
             patch.object(media.local_voice, "synthesize_piper", side_effect=synthesize) as speak:
            for _ in range(2):
                with tempfile.TemporaryDirectory(dir=api.ROOT) as tmp:
                    paths = await media._voices({"kind":"preview","voice":"piper"}, STORY, Path(tmp),
                                                api.ROOT, self.ffmpeg, lambda *_: None, lambda: False)
                    self.assertTrue(media.listening_render._valid_voice(paths[0]))
            speak.assert_awaited_once()

    async def test_invalid_inputs_and_audio(self):
        for body in ({"kind":"render"}, {"kind":"test","ratio":"99:1"},
                     {"kind":"preview","story":dict(STORY,language="de"),"voice":"piper"},
                     {"kind":"render","story":STORY,"narration":"../../evil"}):
            self.assertEqual((await self.client.post(BASE+"/jobs",json=body)).status_code,422)
        for invalid in (b"media", voice(.2), voice(2,silent=True)):
            self.assertEqual((await self.client.post(BASE+"/audio",content=invalid)).status_code,422)
        body={"kind":"render","story":STORY,"narration":"a"*32}
        self.assertEqual((await self.client.post(BASE+"/jobs",json=body)).status_code,404)

    async def test_cancel_and_concurrent(self):
        hold = asyncio.Event()
        started = asyncio.Event()
        async def fake(req,work,root,progress,cancel):
            started.set()
            await hold.wait()
            progress(40,"stop")
        with patch.object(media,"create",side_effect=fake):
            try:
                url=await self.start(kind="test")
                await asyncio.wait_for(started.wait(),timeout=2)
                response = await self.client.post(BASE+"/jobs",json={"kind":"test"})
                self.assertEqual(response.status_code,409)
                self.assertEqual((await self.client.post(url+"/cancel")).status_code,200)
            finally:
                hold.set()
            self.assertEqual((await self.wait(url))["status"],"cancelled")
