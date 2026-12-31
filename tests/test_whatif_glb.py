"""Read exported GLB bytes independently, without requiring Blender or a GPU."""
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from app.ai_creator.whatif_3d import export_glb, make_stage
from app.ai_creator.whatif_script import Hero


HERO = Hero().model_dump()
ASPECT = 9 / 16
SHOTS = [
    dict(action="float", place="room", camera="medium", strength=.7, emotion="wow", seconds=1.2),
    dict(action="spin", place="plaza", camera="orbit", strength=.8, emotion="happy", seconds=2.4),
    dict(action="normal", place="rooftop", camera="close", strength=.3, emotion="proud", seconds=.6),
]


def rotation_matrix(q):
    x, y, z, w = q
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                     [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


class TestWhatIfGLB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Cảnh thử.glb"
            export_glb(path, SHOTS, HERO, ASPECT, lambda: False)
            cls.raw = path.read_bytes()
        cls.json_size, cls.json_chunk = struct.unpack_from("<I4s", cls.raw, 12)
        cls.doc = json.loads(cls.raw[20:20 + cls.json_size])
        cls.binary = cls.raw[28 + cls.json_size:]
        cls.nodes = cls.doc["nodes"]
        cls.root = cls.doc["scenes"][cls.doc["scene"]]["nodes"]
        cls.camera, *cls.groups = cls.root
        anim, = cls.doc["animations"]
        cls.tracks = {(c["target"]["node"], c["target"]["path"]): anim["samplers"][c["sampler"]]
                      for c in anim["channels"]}

    def array(self, index):
        acc = self.doc["accessors"][index]
        view = self.doc["bufferViews"][acc["bufferView"]]
        offset = view["byteOffset"] + acc.get("byteOffset", 0)
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        dtype = {5123: "<u2", 5126: "<f4"}[acc["componentType"]]
        data = np.frombuffer(self.binary, dtype, width * acc["count"], offset)
        self.assertEqual(view["byteOffset"] % 4, 0)
        self.assertEqual(data.nbytes, view["byteLength"])
        return data if width == 1 else data.reshape(-1, width)

    def test_binary_structure_and_shared_geometry(self):
        self.assertEqual(struct.unpack_from("<4sII", self.raw), (b"glTF", 2, len(self.raw)))
        self.assertEqual(self.doc["asset"]["version"], "2.0")
        self.assertEqual((self.json_chunk, self.json_size % 4), (b"JSON", 0))
        self.assertEqual(struct.unpack_from("<I4s", self.raw, self.json_size + 20),
                         (len(self.binary), b"BIN\0"))
        self.assertEqual(self.doc["buffers"], [{"byteLength": len(self.binary)}])
        self.assertEqual(len(self.binary) % 4, 0)
        meshes = self.doc["meshes"]
        self.assertLess(len(meshes), len(self.nodes) // 2)
        pos_ids = set()
        for mesh in meshes:
            primitive, = mesh["primitives"]
            attrs = primitive["attributes"]
            pos_ids.add(attrs["POSITION"])
            pos = self.array(attrs["POSITION"])
            normal = self.array(attrs["NORMAL"])
            indices = self.array(primitive["indices"])
            self.assertEqual(indices.dtype, np.dtype("<u2"))
            self.assertLess(indices.max(), len(pos))
            self.assertEqual(indices.size % 3, 0)
            self.assertEqual(pos.shape, normal.shape)
            np.testing.assert_allclose(np.linalg.norm(normal, axis=1), 1., atol=2e-6)
            np.testing.assert_allclose(self.doc["accessors"][attrs["POSITION"]]["min"], pos.min(axis=0))
            np.testing.assert_allclose(self.doc["accessors"][attrs["POSITION"]]["max"], pos.max(axis=0))
        self.assertLess(len(pos_ids), len(meshes))
        colors = [m["pbrMetallicRoughness"]["baseColorFactor"] for m in self.doc["materials"]]
        expected = [((c/255+.055)/1.055)**2.4 for c in bytes.fromhex(HERO["shirt"][1:])] + [1.]
        self.assertIn(expected, colors)

    def test_visible_shot_and_sparse_motion(self):
        self.assertEqual(len(self.groups), len(SHOTS))
        for t, current in [(0, 0), (1.19, 0), (1.2, 1), (3.5, 1), (3.6, 2), (4.2, 2)]:
            for i, group in enumerate(self.groups):
                track = self.tracks[group, "scale"]
                self.assertEqual(track["interpolation"], "STEP")
                index = np.searchsorted(self.array(track["input"]), np.float32(t), side="right") - 1
                np.testing.assert_array_equal(self.array(track["output"])[index], [int(i == current)]*3)
        room = {self.nodes[n]["name"]: n for n in self.nodes[self.groups[0]]["children"]}
        self.assertFalse(any(n == room["wall"] for n, _ in self.tracks))
        self.assertIn((room["pagesheet"], "translation"), self.tracks)
        self.assertNotIn((room["pagesheet"], "scale"), self.tracks)
        self.assertEqual(len(self.tracks), len(self.doc["animations"][0]["channels"]))
        for (_, path), sampler in self.tracks.items():
            times = self.array(sampler["input"])
            values = self.array(sampler["output"])
            self.assertEqual(len(times), len(values))
            self.assertTrue(np.all(np.diff(times) > 0))
            self.assertTrue(np.isfinite(values).all())
            if path == "rotation":
                np.testing.assert_allclose(np.linalg.norm(values, axis=1), 1., atol=2e-6)
                self.assertTrue((np.sum(values[1:] * values[:-1], axis=1) >= -1e-6).all())

    def test_camera_cuts_and_lens_compensation(self):
        camera, = self.doc["cameras"]
        lens = camera["perspective"]
        self.assertEqual(lens["aspectRatio"], ASPECT)
        trans = self.tracks[self.camera, "translation"]
        rot = self.tracks[self.camera, "rotation"]
        times = self.array(trans["input"])
        self.assertEqual(trans["input"], rot["input"])
        self.assertAlmostEqual(float(times[-1]), 4.2, places=5)
        for i, start in enumerate((0, 1.2, 3.6)):
            index = np.flatnonzero(times == np.float32(start)).item()
            if i:
                self.assertLess(times[index]-times[index-1], .002)
            stage = make_stage(SHOTS[i], 0, start, HERO, ASPECT)
            q = self.array(rot["output"])[index]
            np.testing.assert_allclose(rotation_matrix(q), stage.basis, atol=2e-6)
            delta = self.array(trans["output"])[index] - stage.target
            actual = delta * math.tan(lens["yfov"] / 2)
            expected = (stage.eye - stage.target) * math.tan(math.radians(stage.fov) / 2)
            np.testing.assert_allclose(actual, expected, atol=2e-6)

    def test_cancel_leaves_no_partial_file(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "cancel.glb"
            calls = iter([False, False, True])
            with self.assertRaises(InterruptedError):
                export_glb(out, SHOTS, HERO, ASPECT, lambda: next(calls))
            self.assertFalse(out.exists())
