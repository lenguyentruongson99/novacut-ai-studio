"""Animated glTF 2.0 binary export of the same 3D stage used for movie frames."""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Callable

import numpy as np
from scipy.spatial.transform import Rotation

from .whatif_3d import geometry, make_stage


_ARRAY_BUFFER = 34962
_ELEMENT_ARRAY_BUFFER = 34963
_YFOV = math.radians(48)
_FPS = 10


def _quaternions(matrices):
    """glTF wants XYZW. Keep each track on the same hemisphere between keys."""
    matrices = np.asarray(matrices)
    q = Rotation.from_matrix(matrices.reshape(-1, 3, 3)).as_quat()
    q = q.reshape(*matrices.shape[:-2], 4)
    dots = np.sum(q[:-1] * q[1:], axis=-1)
    q[1:] *= np.cumprod(np.where(dots < 0, -1, 1), axis=0)[..., None]
    return q.astype("<f4")


def _linear(channel):
    c = channel / 255.
    return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4


def _add(seq, obj):
    seq.append(obj)
    return len(seq) - 1


class _Scene:
    def __init__(self, aspect):
        self.roots = []
        self.animation = {"name": "What If", "channels": [], "samplers": []}
        self.gltf = {
            "asset": {"version": "2.0", "generator": "NovaCut What If 3D"},
            "scene": 0, "scenes": [{"nodes": self.roots}],
            "nodes": [], "meshes": [], "materials": [], "accessors": [], "bufferViews": [],
            "animations": [self.animation],
            "cameras": [{"type": "perspective", "perspective": {
                "aspectRatio": aspect, "yfov": _YFOV, "znear": .02, "zfar": 200.}}],
        }
        self.blob = bytearray()
        self.arrays = {}
        self.shapes = {}
        self.materials = {}
        self.meshes = {}
        self.samplers = {}

    def accessor(self, values, target=None):
        indices = target == _ELEMENT_ARRAY_BUFFER
        data = np.asarray(values, dtype="<u2" if indices else "<f4")
        kind = "SCALAR" if data.ndim == 1 else f"VEC{data.shape[1]}"
        raw = data.tobytes()
        key = (target, kind, raw)
        if key in self.arrays:
            return self.arrays[key]

        view = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(raw)}
        if target:
            view["target"] = target
        if target == _ARRAY_BUFFER:
            view["byteStride"] = 12
        view_id = _add(self.gltf["bufferViews"], view)
        self.blob.extend(raw)
        self.blob.extend(b"\0" * (-len(raw) % 4))
        spec = {"bufferView": view_id, "componentType": 5123 if indices else 5126,
                "count": len(data), "type": kind}
        if kind == "SCALAR" or target == _ARRAY_BUFFER:
            spec["min"] = np.atleast_1d(data.min(axis=0)).tolist()
            spec["max"] = np.atleast_1d(data.max(axis=0)).tolist()
        self.arrays[key] = _add(self.gltf["accessors"], spec)
        return self.arrays[key]

    def mesh(self, item):
        shape, color = item.shape, item.color
        key = shape, color
        if key in self.meshes:
            return self.meshes[key]
        if shape not in self.shapes:
            pos, normals, faces = geometry(shape, 24)
            if len(pos) > 65535:
                raise ValueError("Không thể lưu khối 3D có quá nhiều đỉnh.")
            self.shapes[shape] = {
                "attributes": {"POSITION": self.accessor(pos, _ARRAY_BUFFER),
                               "NORMAL": self.accessor(normals, _ARRAY_BUFFER)},
                "indices": self.accessor(faces.ravel(), _ELEMENT_ARRAY_BUFFER),
            }
        if color not in self.materials:
            pbr = {"metallicFactor": 0., "roughnessFactor": .68,
                   "baseColorFactor": [_linear(c) for c in color] + [1.]}
            self.materials[color] = _add(self.gltf["materials"], {"pbrMetallicRoughness": pbr})
        primitive = dict(self.shapes[shape], material=self.materials[color])
        self.meshes[key] = _add(self.gltf["meshes"], {"primitives": [primitive]})
        return self.meshes[key]

    def node(self, **spec):
        return _add(self.gltf["nodes"], spec)

    def animate(self, node, path, times, values, interpolation="LINEAR"):
        # Static poses are the correct fallback in viewers with animation off.
        self.gltf["nodes"][node][path] = values[0].tolist()
        if np.max(np.abs(values - values[0])) < 1.e-6:
            return
        key = (self.accessor(times), self.accessor(values), interpolation)
        if key not in self.samplers:
            self.samplers[key] = _add(self.animation["samplers"], {
                "input": key[0], "output": key[1], "interpolation": interpolation,
            })
        self.animation["channels"].append({
            "sampler": self.samplers[key], "target": {"node": node, "path": path},
        })

    def group(self, number, count, start, end):
        children = []
        node = self.node(name=f"Shot {number:02d}", children=children)
        self.roots.append(node)
        # Keep the last scene visible when playback stops on the last frame.
        times, visible = [start], [1.]
        if number > 1:
            times.insert(0, 0.)
            visible.insert(0, 0.)
        if number < count:
            times.append(end)
            visible.append(0.)
        self.animate(node, "scale", times, np.repeat(np.array(visible)[:, None], 3, axis=1), "STEP")
        return children

    def write(self, path):
        self.gltf["buffers"] = [{"byteLength": len(self.blob)}]
        encoded = json.dumps(self.gltf, separators=(",", ":"), allow_nan=False).encode("utf-8")
        encoded += b" " * (-len(encoded) % 4)
        with Path(path).open("wb") as out:
            out.write(struct.pack("<4sII", b"glTF", 2, 28 + len(encoded) + len(self.blob)))
            out.write(struct.pack("<I4s", len(encoded), b"JSON"))
            out.write(encoded)
            out.write(struct.pack("<I4s", len(self.blob), b"BIN\0"))
            out.write(self.blob)


def write_scene(path: Path, shots: list[dict], hero: dict, aspect: float,
                cancel: Callable[[], bool]) -> None:
    """Sample one shot at a time to bound memory independently of movie length."""
    if not shots or not math.isfinite(aspect) or aspect <= 0:
        raise ValueError("Cần ít nhất một cảnh và tỉ lệ khung hình hợp lệ.")
    scene = _Scene(aspect)
    camera = scene.node(name="Camera", camera=0)
    scene.roots.append(camera)
    camera_times, eyes, bases = [], [], []
    start = 0.
    for number, shot in enumerate(shots, start=1):
        seconds = shot["seconds"]
        end = start + seconds
        intervals = max(1, round(seconds * _FPS))
        times = np.linspace(start, end, intervals + 1, dtype="<f4")
        children = scene.group(number, len(shots), start, end)
        positions, scales, matrices = [], [], []
        for k, when in enumerate(times):
            if cancel():
                raise InterruptedError
            t = k / intervals
            stage = make_stage(shot, t, start + t * seconds, hero, aspect)
            if k == 0:
                parts = stage.items
            positions.append(np.array([p.pos for p in stage.items]))
            scales.append(np.array([p.scale for p in stage.items]))
            matrices.append(np.array([p.rot for p in stage.items]))

            # Core glTF has one fixed lens. Dolly along the sight line to
            # preserve framing on the target plane during close-ups.
            ratio = math.tan(math.radians(stage.fov) * .5) / math.tan(_YFOV * .5)
            eyes.append(stage.target + ratio * (stage.eye - stage.target))
            bases.append(stage.basis)
            # Hold the outgoing camera until just before the cut. Duplicate
            # timestamps are invalid, and regular keys would tween across cuts.
            outgoing = k == intervals and number < len(shots)
            camera_times.append(end - .001 if outgoing else float(when))

        rotations = _quaternions(matrices)
        positions, scales = np.asarray(positions), np.asarray(scales)
        for index, part in enumerate(parts):
            node = scene.node(name=part.key, mesh=scene.mesh(part))
            children.append(node)
            scene.animate(node, "translation", times, positions[:, index])
            scene.animate(node, "rotation", times, rotations[:, index])
            scene.animate(node, "scale", times, scales[:, index])
        start = end

    scene.animate(camera, "translation", camera_times, np.asarray(eyes))
    scene.animate(camera, "rotation", camera_times, _quaternions(bases))
    if cancel():
        raise InterruptedError
    scene.write(path)
