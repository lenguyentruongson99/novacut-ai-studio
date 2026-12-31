"""Renderer regression checks without external AI, GPU, network or audio devices."""
from pathlib import Path
import re
import unittest

import numpy as np

from app.ai_creator.whatif_3d import render_frame
from app.ai_creator.whatif_media import _chunks, _fx, RATE
from app.ai_creator.whatif_pixels import _raster
from app.ai_creator.whatif_script import Hero


class WhatIfRender(unittest.TestCase):
    def test_render_in_motion(self):
        hero = Hero().model_dump()
        shot = dict(action="float", strength=.82, camera="medium", place="room", emotion="wow")
        a = render_frame(shot, .1, .2, hero, 108, 192)
        b = render_frame(shot, .8, 2., hero, 108, 192)
        self.assertEqual(a.shape, (192,108,3))
        self.assertEqual(a.dtype, np.uint8)
        self.assertGreater(a.std(), 24)
        self.assertGreater(np.mean(abs(a.astype(float)-b)), 9)
        c = render_frame(dict(shot, place="plaza", camera="orbit"), .2, 1., hero, 192, 108)
        self.assertEqual(c.shape, (108,192,3))
        self.assertGreater(c.std(), 24)

    def test_depth_and_clipping(self):
        # A nearer triangle hides the middle of a much larger oblique triangle.
        v = np.array([[-1000,-1000,1],[0,2000,1],[2000,0,1],
                      [1,1,.5],[1,9,.5],[9,1,.5]], dtype=np.float32)
        f = np.arange(6,dtype=np.int32).reshape(2,3)
        d, ix = _raster(v,f,25,25,False)
        self.assertEqual(ix[5,5],1)
        self.assertEqual(d[5,5],2)
        self.assertEqual(ix[22,22],0)
        v[:,2] = -1
        self.assertTrue((_raster(v,f,25,25,False)[1]==-1).all())

    def test_clapping_and_captions(self):
        for sentence in ("Bạn vỗ tay. Trọng lực tắt luôn!","Vỗ cái nữa. Hạ cánh!"):
            self.assertEqual(_chunks(sentence,1,44),[(1,44,sentence)])
        source = "Was passiert, wenn du plötzlich leichter als eine Feder bist und einfach davonfliegst?"
        cues = _chunks(source,5,45)
        self.assertEqual(" ".join(row[2] for row in cues), source)
        self.assertEqual(cues[0][0],5)
        self.assertEqual(cues[-1][1],45)
        self.assertTrue(all(a[1]==b[0] for a,b in zip(cues,cues[1:])))
        out = np.zeros(RATE,dtype=np.float32)
        _fx(out,dict(action="float",place="room",camera="medium"),np.random.default_rng(0))
        self.assertGreater(np.max(np.abs(out[int(RATE*.14):int(RATE*.2)])),.15)

    def test_ui_and_demo_resources(self):
        src = Path(__file__).resolve().parents[1]/"static"
        html = (src/"index.html").read_text(encoding="utf-8")
        js = (src/"whatif.js").read_text(encoding="utf-8")
        for prop in set(re.findall(r'\b(?:el|val)\("(\w+)"\)',js)):
            self.assertIn('id="wi'+prop+'"',html)
        for f in ["whatif-demo.mp4","whatif-poster.jpg","whatif.css","whatif.js"]:
            self.assertIn('"/'+f+'"',html)
            self.assertGreater((src/f).stat().st_size,1000)

