"""Small offline triangle renderer. No graphics driver or browser required.

A depth-only light pass and a perspective pass share indexed world geometry.
The final pass shades only visible samples. Buffers are local to one frame.
"""
from __future__ import annotations

import math
import numpy as np
import cv2
from numba import njit

from .whatif_3d import F32, geometry, unit


@njit(cache=True, nogil=True)
def _raster(points, faces, width, height, sunlight):
    # x, y are homogeneous pixel coordinates, z is positive into the image.
    # Near-plane clipping is done before division (especially floor, walls).
    zbuf = np.full((height,width), -1.e9, dtype=np.float32)
    ids = np.full((height,width), -1, dtype=np.int32)
    a = np.empty((4, 3), dtype=np.float32)
    for i in range(len(faces)):
        count = 0
        for j in range(3):
            idx = faces[i,j]
            x,y,z = points[idx,0],points[idx,1],points[idx,2]
            if not sunlight:
                prev = faces[i,(j+2)%3]
                z0 = points[prev,2]
                if (z0 < .035) != (z < .035):
                    r = (.035-z0)/(z-z0)
                    a[count,0] = (points[prev,0]*(1-r)+x*r)/.035
                    a[count,1] = (points[prev,1]*(1-r)+y*r)/.035
                    a[count,2] = 1/.035
                    count += 1
                if z < .035:
                    continue
                x,y,z = x/z, y/z, 1/z
            a[count,0],a[count,1],a[count,2] = x,y,z
            count+=1
        for k in range(1,count-1):
            ax,ay,az = a[0,0],a[0,1],a[0,2]
            bx,by,bz = a[k,0],a[k,1],a[k,2]
            cx,cy,cz = a[k+1,0],a[k+1,1],a[k+1,2]
            x0=max(0,math.ceil(min(ax,bx,cx)))
            x1=min(width-1,math.floor(max(ax,bx,cx)))
            y0=max(0,math.ceil(min(ay,by,cy)))
            y1=min(height-1,math.floor(max(ay,by,cy)))
            if x0>x1 or y0>y1: continue
            det = (bx-ax)*(cy-ay)-(by-ay)*(cx-ax)
            if abs(det)<.00001: continue
            # Winding on screen reverses as image rows go down.
            if not sunlight and det>0: continue
            du,dv = (cy-ay)/det, (ay-by)/det
            yu,yv = (ax-cx)/det, (bx-ax)/det
            # Limit the inner loop to the triangle's scanline, especially
            # for long, narrow bevels on floorboards in the shadow pass.
            scan = (x1-x0+1)*(y1-y0+1)>256
            for y in range(y0,y1+1):
                start,stop = x0,x1
                if scan:
                    left,right = 1.e12,-1.e12
                    for p,q,r,s in ((ax,ay,bx,by),(bx,by,cx,cy),(cx,cy,ax,ay)):
                        if min(q,s)<=y<=max(q,s) and q!=s:
                            ix = p + (r-p)*((y-q)/(s-q))
                            left=min(left,ix)
                            right=max(right,ix)
                    if left>right: continue
                    start=max(x0,math.floor(left))
                    stop=min(x1,math.ceil(right))
                u0,v0 = (y-ay)*yu, (y-ay)*yv
                for x in range(start,stop+1):
                    u = (x-ax)*du+u0
                    v = (x-ax)*dv+v0
                    if u>=-1.e-6 and v>=-1.e-6 and u+v<=1.000001:
                        depth = az+u*(bz-az)+v*(cz-az)
                        if depth>zbuf[y,x]:
                            zbuf[y,x]=depth
                            ids[y,x]=i
    return zbuf,ids


@njit(cache=True, nogil=True)
def _shade(depth,ids,screen,normals,faces,colors,shadow,light_coords,light,fill,sky,bias,focus):
    h,w = depth.shape
    size=shadow.shape[0]
    image=np.empty((h,w,3),dtype=np.uint8)
    # Interpolate normals and sun coordinates using homogeneous barycentrics,
    # including triangles that have a vertex behind the camera.
    for y in range(h):
        for x in range(w):
            i = ids[y,x]
            vignette = 1-.145*((x/w-.5)**2+(y/h-.5)**2)
            if i<0:
                r = min(1.,y/h*1.33)
                for c in range(3):
                    image[y,x,c]=int((sky[0,c]*(1-r)+sky[1,c]*r)*vignette)
                continue
            a,b,c=faces[i,0],faces[i,1],faces[i,2]
            ax,ay=screen[a,0]-x*screen[a,2],screen[a,1]-y*screen[a,2]
            bx,by=screen[b,0]-x*screen[b,2],screen[b,1]-y*screen[b,2]
            cx,cy=screen[c,0]-x*screen[c,2],screen[c,1]-y*screen[c,2]
            u,v,z=bx*cy-by*cx,cx*ay-cy*ax,ax*by-ay*bx
            d=u+v+z
            if abs(d)<1.e-12: u,v,z,d=1.,0.,0.,1.
            u/=d
            v/=d
            z/=d
            nx=normals[a,0]*u+normals[b,0]*v+normals[c,0]*z
            ny=normals[a,1]*u+normals[b,1]*v+normals[c,1]*z
            nz=normals[a,2]*u+normals[b,2]*v+normals[c,2]*z
            length=1/math.sqrt(nx*nx+ny*ny+nz*nz+1.e-10)
            nx*=length
            ny*=length
            nz*=length
            ndl=nx*light[0]+ny*light[1]+nz*light[2]
            key = max(0., min(1.,(ndl+.22)*.86))
            # Soft penumbra from four bilinear shadow comparisons around the fragment.
            sx=light_coords[a,0]*u+light_coords[b,0]*v+light_coords[c,0]*z
            sy=light_coords[a,1]*u+light_coords[b,1]*v+light_coords[c,1]*z
            if ndl>-.2 and 2<=sx<size-3 and 2<=sy<size-3:
                sz=light_coords[a,2]*u+light_coords[b,2]*v+light_coords[c,2]*z
                cut = sz + bias*min(5.,1.+1.5*(1.-ndl))
                shadowed=0.
                for oy in (-1,1):
                    for ox in (-1,1):
                        fx,fy=sx+ox*.64,sy+oy*.64
                        ix,iy=int(fx),int(fy)
                        dx,dy=fx-ix,fy-iy
                        shadowed+=((shadow[iy,ix]>cut)*(1-dx)+(shadow[iy,ix+1]>cut)*dx)*(1-dy)
                        shadowed+=((shadow[iy+1,ix]>cut)*(1-dx)+(shadow[iy+1,ix+1]>cut)*dx)*dy
                key *= 1-.215*shadowed
            view=max(0.,min(1.,nx*fill[0]+ny*fill[1]+nz*fill[2]))
            rim=max(0.,.7*nx+.55*ny-.45*nz)*(1-view)**2
            shine=max(0.,nx*fill[3]+ny*fill[4]+nz*fill[5])**26*key
            # Screen-space contact shading, in a small neighbourhood only.
            inv=depth[y,x]
            ao=0.
            radius=max(2,int(h*.011))
            for j in (2,radius):
                for dx,dy in ((-j,0),(j,0),(0,-j),(0,j)):
                    ix=min(w-1,max(0,x+dx))
                    iy=min(h-1,max(0,y+dy))
                    t=(depth[iy,ix]-inv)/max(inv,.00001)
                    if t>j/h*1.45 and t<.18: ao+=1-t/.18
            ambient=(.59+.103*ny+.06*view)
            vignet=vignette*(1-.036*ao)
            haze=min(.40,max(0.,(1/max(.000001,inv)-focus)*.023))
            for channel in range(3):
                col=colors[a,channel]
                lum=ambient*(.94+.059*channel)+key*(.55-.068*channel)
                value=(col*lum+rim*(100-channel*21)+shine*31+2+channel*1.3)*vignet
                value=value*(1-haze)+haze*sky[1,channel]
                if value>239: value=239+16*(1-math.exp((239-value)/16))
                image[y,x,channel]=max(0,min(255,int(value+.5)))
    return image


def _world(stage, focal):
    xyz, normals, colors, faces = [], [], [], []
    first = 0
    for item in stage.items:
        distance = float((stage.eye-item.pos) @ stage.basis[:,2])
        if distance+float(np.linalg.norm(item.scale)) < .035: continue
        size = float(item.scale.max())*focal / max(.01,distance)
        detail = 12 if size < 15 else 20 if size < 50 else 32 if size < 180 else 44
        verts, ns, tri = geometry(item.shape, detail)
        xyz.append(verts @ (item.rot*item.scale).T + item.pos)
        n = ns @ (item.rot/np.maximum(.00001,item.scale)).T
        n /= np.maximum(.00001, np.linalg.norm(n,axis=1,keepdims=True))
        normals.append(n)
        colors.append(np.broadcast_to(np.asarray(item.color,dtype=F32),verts.shape))
        faces.append(tri+first)
        first+=len(verts)
    if not first: raise ValueError("Cảnh chưa có vật thể trong khung hình.")
    return [np.concatenate(chunks,axis=0) for chunks in (xyz,normals,colors,faces)]


def render(stage, width, height):
    # Supersample drafts to keep thin glasses, eyebrows and seams readable.
    factor=1.5 if max(width,height)<=640 else (1.18 if max(width,height)<=1280 else 1.)
    w,h = round(width*factor),round(height*factor)
    focal = h/(2*math.tan(math.radians(stage.fov)/2))
    xyz, normals, colors, faces = _world(stage,focal)
    screen = (xyz-stage.eye) @ stage.basis
    screen[:,2]*=-1
    screen[:,0]=screen[:,0]*focal+screen[:,2]*((w-1)/2)
    screen[:,1]=screen[:,1]*(-focal)+screen[:,2]*((h-1)/2)
    depth,ids = _raster(screen,faces,w,h,False)
    light = unit((-.55,.84,.48))
    sunx=unit((light[2],0,-light[0]))
    suny=np.cross(light,sunx)
    size = 640 if max(width,height)<=640 else 1024
    focus=float(np.linalg.norm(stage.eye-stage.target))
    extent=max(4.,1.35*focus*max(w,h)/focal)
    sun=(xyz-stage.target)@np.column_stack((sunx,suny,light))
    sun[:,:2]=sun[:,:2]*(size/extent)+size/2
    shadow,_ = _raster(sun,faces,size,size,True)
    view=stage.basis[:,2]
    fill=np.concatenate((view,unit(light+view)))
    frame=_shade(depth,ids,screen,normals,faces,colors,shadow,sun,light,fill,
                 np.asarray(stage.sky,dtype=F32),extent/size*1.2,focus)
    if (w,h)!=(width,height):
        return cv2.resize(frame,(width,height),interpolation=cv2.INTER_AREA)
    return frame

