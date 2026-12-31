"""Check the fonts that ship in NovaCut without depending on any system fonts."""
from concurrent.futures import ThreadPoolExecutor
import unittest
import unicodedata

from PIL import Image, ImageDraw

from app.ai_creator import whatif_type as types


class WhatIfType(unittest.TestCase):
    def test_kanit_glyphs_cover_six_languages_and_shape_tone_marks(self):
        # Exercise the portable backend even on Linux with RAQM.
        f = types._ShapedKanit(str(types._KANIT), 72)
        text = "Milo น้ำแข็ง ปี่ หยุดเวลา ได้ไหม? ¿Qué pasó? Größe ça đây!"
        _, shapes = types._shape(text, 72)
        self.assertTrue(shapes)
        self.assertNotIn(0, [g[0] for g in shapes])
        self.assertAlmostEqual(f.getlength("ก"), f.getlength("กี่"), delta=.1)
        self.assertLess(f.getbbox("กี่")[1], f.getbbox("กิ")[1])
        self.assertGreater(f.getbbox("กู")[3], f.getbbox("ก")[3])
        self.assertTrue(types.font(40, text=text).getname()[0].startswith("Kanit"))
        self.assertTrue(types.font(40, "fr").getname()[0].startswith("Montserrat"))

    def test_drawn_bounds_and_stroke(self):
        text = "คุณอยู่ที่นี่ น้ำแข็ง!"
        for f in (types.font(58,"th"),types._ShapedKanit(str(types._KANIT),58)):
            for anchor in (None, "mm", "lt", "rs"):
                pos = (520,125)
                im = Image.new("L", (1050,250))
                draw = ImageDraw.Draw(im)
                draw.text(pos, text, font=f, fill=255, stroke_width=4, stroke_fill=128, anchor=anchor)
                box = draw.textbbox(pos, text, font=f, stroke_width=4, anchor=anchor)
                actual = im.getbbox()
                self.assertIsNotNone(actual)
                histogram = im.histogram()
                self.assertTrue(histogram[128] and histogram[255])
                for i in (0,1):
                    self.assertLessEqual(box[i], actual[i]+1)
                    self.assertGreaterEqual(box[i+2], actual[i+2]-1)

    def test_thai_word_boundaries_and_subtitle_timing(self):
        s = "ฉันปรบมือแล้วแรงโน้มถ่วงก็หายไปทันที!"
        tokens = types.chunks(s, 10, 61)
        self.assertEqual(tokens[0][0],10)
        self.assertEqual(tokens[-1][1],61)
        self.assertGreater(len(tokens),1)
        self.assertEqual("".join(t[2] for t in tokens),s)
        self.assertTrue(all(a[1] == b[0] for a,b in zip(tokens,tokens[1:])))
        self.assertTrue(any("แรงโน้มถ่วง" in t[2] for t in tokens))
        self.assertEqual(types.chunks(s,0,1),[(0,1,s)])
        self.assertEqual(types.chunks("Vỗ cái nữa. Hạ cánh!",0,12),[(0,12,"Vỗ cái nữa. Hạ cánh!")])

    def test_wrap_mixed_thai_latin(self):
        for text in ("ปิดแรงโน้มถ่วงเพียงแค่ปรบมือครั้งเดียว", "น้ำแข็ง! เรื่องนี้มีปัญหา",
                     "Milo หยุดเวลาได้ไหม?", "Ça flotte déjà !", "¿Qué pasó?", "Vỗ tay là bay!",
                     "UN AIMANT HUMAIN !", "« Et si on flottait ? »"):
            f, rows = types.wrap(text, 238, 127, 30)
            self.assertEqual("".join("".join(rows).split()), "".join(text.split()))
            self.assertLessEqual(len(rows) * types.line_step(f,rows),127)
            for line in rows:
                self.assertLessEqual(f.getlength(line), 238)
                self.assertFalse(unicodedata.category(line[0]).startswith("M"))
                self.assertNotIn(line[0], "ๆฯะาำ.,!?:…")
                self.assertNotIn(line[-1], "เแโใไ¿¡")

    def test_parallel_thai_raster(self):
        def render(text):
            f = types.font(33, "th")
            return bytes(f.getmask(text))
        seq = ["ยกมือขึ้น!","ผลไม้ลอยได้","น้ำแข็ง","ขึ้นไปอีก","ตื่นเถอะ"]*3
        with ThreadPoolExecutor(max_workers=3) as pool:
            parallel = list(pool.map(render,seq))
        self.assertEqual(parallel,list(map(render,seq)))
