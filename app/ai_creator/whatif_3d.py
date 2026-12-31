"""Solid 3D scene graph for both the CPU movie renderer and Blender interchange.

World units are metres, Y points up. The camera looks down local -Z. Geometry
lives on the unit sphere, unit cube or cylinder, with separate TRS instances.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path

import numpy as np

F32 = np.float32


def unit(vec):
    v = np.asarray(vec, dtype=F32)
    return v / max(float(np.linalg.norm(v)), 1e-8)


def rotation(rot):
    if np.ndim(rot) == 2:
        return np.asarray(rot, dtype=F32)
    x, y, z = rot
    if not (x or y or z):
        return np.eye(3, dtype=F32)
    a, b, c = math.cos(x), math.cos(y), math.cos(z)
    d, e, f = math.sin(x), math.sin(y), math.sin(z)
    return np.array([[b*c, d*e*c-a*f, a*e*c+d*f],
                     [b*f, d*e*f+a*c, a*e*f-d*c], [-e, b*d, a*b]], dtype=F32)


def _cross(a, b):
    return np.array([a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]], dtype=F32)


@lru_cache(maxsize=512)
def _hex(value):
    return tuple(bytes.fromhex(value.lstrip("#")))


def rgb(value):
    return _hex(value) if isinstance(value, str) else tuple(value)


@dataclass(slots=True)
class Item:
    key: str
    shape: tuple
    color: tuple
    pos: np.ndarray
    scale: np.ndarray
    rot: np.ndarray


class Stage:
    def __init__(self, aspect):
        self.aspect = aspect
        self.items = []
        self.background("#83bcea", "#fee7ba")
        self.camera((0, 1.35, 5.0), (0, 1.35, 0), 42)

    def background(self, tophex, bottomhex):
        self.sky = (rgb(tophex), rgb(bottomhex))

    def camera(self, eye, target, fov):
        self.eye = np.asarray(eye, dtype=F32)
        self.target = np.asarray(target, dtype=F32)
        z = unit(self.eye - self.target)
        x = unit((z[2], 0, -z[0])) if abs(z[1]) < .999999 else np.array([1,0,0], dtype=F32)
        self.basis = np.column_stack((x, _cross(z, x), z))
        self.fov = float(fov)

    def box(self, key, center, size, color, rot=(0,0,0), rounding=0.0):
        scale = np.maximum(np.asarray(size, dtype=F32)*.5, .0001)
        if rounding > 0:
            r = min(rounding, float(scale.min())*.99)
            shape = ("box", *(round(float(r/s), 4) for s in scale))
        else:
            shape = ("box",)
        self.items.append(Item(str(key), shape, rgb(color), np.asarray(center, dtype=F32), scale, rotation(rot)))

    def ellipsoid(self, key, center, radii, color, rot=(0,0,0)):
        self.items.append(Item(str(key), ("sphere",), rgb(color), np.asarray(center, dtype=F32),
                               np.maximum(np.asarray(radii, dtype=F32), .0001), rotation(rot)))

    def rod(self, key, start, end, radius, color):
        a, b = np.asarray(start, dtype=F32), np.asarray(end, dtype=F32)
        delta = b-a
        length = float(np.linalg.norm(delta))
        y = delta / length if length > 1e-6 else np.array([0,1,0],dtype=F32)
        x = unit((y[1], -y[0], 0)) if abs(y[2]) < .99999 else np.array([1,0,0],dtype=F32)
        self.items.append(Item(str(key), ("rod",), rgb(color), (a+b)*.5,
                               np.array([radius,max(.0001,length*.5),radius],dtype=F32),
                               np.column_stack((x,y,_cross(x,y)))))


@lru_cache(maxsize=256)
def geometry(shape, detail):
    """Indexed geometry, including separate smooth edge normals for bevels."""
    verts, normals, triangles = [], [], []
    def grid(rows, cols, wrap=False):
        offset = len(verts)
        for j in range(rows-1):
            for i in range(cols if wrap else cols-1):
                a = offset + j*cols + i
                b = offset + j*cols + (i+1)%cols
                triangles.extend(((a,b,a+cols),(b,b+cols,a+cols)))
    if shape[0] == "box":
        # Minkowski sum of a box and a sphere, mapped back to the unit cube.
        radius = np.maximum(.00001, np.array(shape[1:] or [0,0,0]))
        edge = [-1, -.5, 0, 0, .5, 1] if len(shape)>1 else [-1, 1]
        for axis in range(3):
            for sign in (-1,1):
                grid(len(edge),len(edge))
                for j,v in enumerate(edge):
                    for i,u in enumerate(edge):
                        direction = np.zeros(3)
                        direction[axis] = sign
                        direction[(axis+1)%3] = u
                        direction[(axis+2)%3] = v
                        anchor = np.sign(direction)
                        anchor[(axis+1)%3] = -1 if i<len(edge)//2 else 1
                        anchor[(axis+2)%3] = -1 if j<len(edge)//2 else 1
                        if len(shape)>1:
                            n = unit(direction)
                            verts.append(anchor*(1-radius)+radius*n)
                            normals.append(unit(radius*n))
                        else:
                            verts.append(anchor)
                            normals.append(np.eye(3)[axis]*sign)
    elif shape[0] == "sphere":
        n = detail
        grid(n//2+1,n,True)
        for j in range(n//2+1):
            v = math.pi*(2*j/n-.5)
            for i in range(n):
                u = 2*math.pi*i/n
                verts.append((math.cos(v)*math.sin(u),math.sin(v),math.cos(v)*math.cos(u)))
        normals = verts
    else:
        n = max(12,detail)
        ring = [(math.sin(2*math.pi*i/n),math.cos(2*math.pi*i/n)) for i in range(n)]
        grid(2,n,True)
        for y in (-1,1):
            for x,z in ring:
                verts.append((x,y,z))
                normals.append((x,0,z))
        for y in (-1,1):
            a = len(verts)
            verts.extend((x,y,z) for x,z in ring)
            normals.extend([(0,y,0)]*n)
            triangles.extend((a,a+i,a+i+1) for i in range(1,n-1))
    p, ns, tri = np.asarray(verts,dtype=F32), np.asarray(normals,dtype=F32), np.asarray(triangles,dtype=np.int32)
    a,b,c = p[tri].transpose(1,0,2)
    cross = np.cross(b-a,c-a)
    flip = np.einsum("ij,ij->i",cross,ns[tri[:,0]]) < 0
    tri[flip] = tri[flip,::-1]
    return p, ns, tri[np.linalg.norm(cross,axis=1)>1e-10]


def make_stage(shot,t,elapsed,hero,aspect):
    from .whatif_scene import scene
    stage = Stage(aspect)
    scene(stage,shot,t,elapsed,hero)
    return stage


def render_frame(shot:dict, t:float, elapsed:float, hero:dict, width:int, height:int):
    from .whatif_pixels import render
    return render(make_stage(shot,t,elapsed,hero,width/height),width,height)


def export_glb(path:Path,shots:list[dict],hero:dict,aspect:float,cancel):
    from .whatif_glb import write_scene
    return write_scene(path,shots,hero,aspect,cancel)

