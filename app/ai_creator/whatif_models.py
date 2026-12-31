"""Procedural solid models for What If. Distances in metres, Y up, face +Z."""
from __future__ import annotations

from math import cos, sin, sqrt
import numpy as np

ZERO = (0., 0., 0.)
IDENTITY = np.eye(3)
CREAM, GOLD, INK = "#fff3d7", "#ffb92c", "#202139"


def tint(c, scale=1., lift=0):
    if isinstance(c, str):
        c = bytes.fromhex(c.lstrip('#'))
    return tuple(min(255, max(0, round(v*scale + lift))) for v in c)


def rot(rx=0., ry=0., rz=0.):
    """Local XYZ Euler rotation, suitable for nesting any primitive."""
    a, b, c, d, e, f = cos(rx), sin(rx), cos(ry), sin(ry), cos(rz), sin(rz)
    return np.array(((e*c, e*d*b - f*a, e*d*a + f*b),
                     (f*c, f*d*b + e*a, f*d*a - e*b),
                     (-d, c*b, c*a)))


def unit(vector):
    v = np.asarray(vector, dtype=float)
    return v / max(1.e-8, sqrt(v @ v))


class Frame:
    """A local coordinate system. Parts keep deterministic, shot-stable names."""
    __slots__ = "stage", "name", "pos", "r", "scale", "m"

    def __init__(self, stage, key="", pos=ZERO, r=IDENTITY, scale=1.):
        self.stage, self.name, self.pos = stage, key, np.asarray(pos)
        self.r, self.scale, self.m = r, scale, r * scale

    def point(self, p):
        return self.pos + self.m @ p

    def part(self, key, p=ZERO, angles=ZERO, scale=1.):
        return Frame(self.stage, self.name+key, self.point(p), self.r @ rot(*angles), self.scale*scale)

    def box(self, key, p, dims, color, bevel=0., angles=None):
        self.stage.box(self.name+key, tuple(self.point(p)), tuple(x*self.scale for x in dims),
                       color, self.r if angles is None else self.r @ rot(*angles), bevel*self.scale)

    def egg(self, key, p, dims, color, angles=None):
        r = (dims,)*3 if isinstance(dims, (int, float)) else dims
        self.stage.ellipsoid(self.name+key, tuple(self.point(p)), tuple(x*self.scale for x in r),
                             color, self.r if angles is None else self.r @ rot(*angles))

    def rod(self, key, a, b, radius, color):
        self.stage.rod(self.name+key, tuple(self.point(a)), tuple(self.point(b)), radius*self.scale, color)


def _face(h, hero, mood, sec, gaze, surprise):
    skin, hair = hero['skin'], hero['hair']
    pink, warm = tint(skin, .65, 18), tint(skin, .86, 12)
    rouge = (min(255, warm[0]+29), max(20, warm[1]-15), warm[2])
    h.egg("face", ZERO, (.42, .437, .388), skin)
    h.egg("nose", (0,-.050,.386), (.051,.044,.052), tint(skin, .94, 5))
    # Close all layers of the eyes together. Use a minimum height so animated
    # meshes stay invertible in an exported glTF, even mid-blink.
    blink = max(.061, min(1., abs((sec+.71) % 3.18 - 1.59)/.078))
    startled = max(float(mood=="wow"), surprise)
    worry = float(mood=="worried")
    smile = float(mood in ("happy","proud")) * (1.-startled)
    k = blink * (1. + startled*.11 - .12*smile)
    for sign, prefix in [(-1, "L"),(1, "R")]:
        e = h.part(prefix, (sign*.152,.012,.36), (0.,sign*.19,0.))
        h.egg(prefix+"ear",(sign*.408,-.026,-.003),(.079,.112,.085),skin)
        h.egg(prefix+"earin",(sign*.433,-.029,.061),(.036,.063,.029),rouge)
        h.egg(prefix+"blush",(sign*.25,-.097,.297),(.066,.029,.014),rouge,(.15,sign*.63,0.))
        for i in range(2):
            h.egg(prefix+"freckle"+str(i), (sign*(.222+i*.033),-.093-.009*i,.322-i*.024),.008,pink)
        e.egg("lash",(0,.009*k,-.002),(.123,.152*k,.069),tint(hair,.6))
        e.egg("white",(0,0.,.006),(.122,.147*k,.074),"#fffefa")
        x = .034*gaze[0] - .013*sign
        y = (.025*gaze[1] + .004)*k
        e.egg("iris",(x,y,.073),(.073,.095*k,.028),"#332438")
        e.egg("iris2",(x,y-.012*k,.083),(.064,.077*k,.023),"#975136")
        e.egg("pupil",(x,y+.008*k,.092),(.05,.067*k,.021),"#181529")
        e.egg("catch",(x-.024,y+.042*k,.108),(.022,.024*k,.009),"#fffdf6")
        e.egg("reflex",(x+.027,y-.032*k,.108),(.009,.010*k,.005),"#ffd889")
        rise = .195+.027*startled+.009*sin(sec*3.1+sign)
        tilt = sign*(.05 - worry*.44 - .23*startled)
        e.egg("brow",(0,rise,-.004),(.107,.025,.036),hair,(0,0,tilt))
    # Upturned corners and a curved row of teeth for a happy expression.
    wide = .056 + .061*smile + .032*worry
    gap = .03 + .041*startled + .018*smile
    mouth = h.part("M", (0,-.167,.353), (.38,0,0))
    if mood=="proud":
        def point(j):
            return .036*j,.0046*j*j-.019,.011-.0012*j*j
        for i in range(-3,3):
            mouth.rod(str(i),point(i),point(i+1),.0085,"#581e31")
    else:
        mouth.egg("open",ZERO,(wide,gap,.021),"#581e31")
        mouth.egg("tongue",(0,-gap*.5,.017),(.61*wide,gap*.36,.009),"#ff7680")
        if mood=="happy":
            mouth.egg("teeth",(0,gap*.42,.017),(.86*wide,gap*.39,.007),CREAM)
            for sign in (-1,1):
                mouth.egg("corner"+str(sign),(sign*.103*smile,.021*smile,.004),
                          (.034*smile+.001,.009,.008),"#581e31",(0,0,.618*sign))
    # Sculpted asymmetrical fringe and swept quiff, with a lighter crest.
    h.egg("mane",(0,.175,-.106),(.457,.38,.385),hair)
    for s, l in ((-1,"L"),(1,"R")):
        h.egg(l+"lock",(s*.37,.176,.089),(.083,.222,.149),hair,(.11,0,.25*s))
    bounce=.02*sin(sec*4.8)
    h.egg("swoop",(-.113,.354,.207),(.319,.146,.207),hair,(.10,-.09,.30+bounce))
    h.egg("curl",(.206,.363,.20),(.225,.139,.185),hair,(.06,.12,-.46-bounce))
    h.egg("tuft",(.064,.477,.072),(.313,.117,.162),hair,(0.,-.1,-.14+bounce))
    h.egg("top",(-.111,.514,.051),(.218,.083,.125),hair,(0,.05,.51+bounce))
    h.egg("glint",(-.143,.407,.384),(.145,.012,.011),tint(hair,1.18,15),(.14,0,.30))


def _leg(p, side, foot, kick, leg_color, shoe):
    """Two-bone knee solve in local space. Toes stay planted through squats."""
    hip = np.array([side*.134,0.,0.])
    ankle = np.array(foot)
    direction = ankle-hip
    bend = np.array([side*.26, .02, 1.])
    axis = unit(direction)
    knee = (ankle+hip)*.5 + unit(bend-axis*(axis@bend))*sqrt(max(.0,.323**2 - .25*(direction@direction)))
    p.rod("thigh",hip,knee,.115,leg_color)
    p.egg("knee",knee,.115,leg_color)
    p.rod("calf",knee,ankle,.094,leg_color)
    p.rod("rib",.25*knee+.75*ankle,.12*knee+.88*ankle,.102,tint(leg_color,.8))
    boot = p.part("s",ankle,(kick,side*.14,0))
    boot.box("sole",(0,-.097,.05),(.254,.081,.407),CREAM,.038)
    boot.box("boot",(0,-.013,.045),(.245,.147,.381),shoe,.061)
    boot.egg("ankle",(0,.029,-.014),(.12,.088,.122),shoe)
    boot.box("toe",(0,-.015,.183),(.232,.111,.148),CREAM,.051)
    for i in range(2):
        z=.054+i*.054
        boot.rod("lace"+str(i),(-.076,.065,z),(.076,.065,z),.013,CREAM)


def _arm(p, side, pose, skin, fabric, sleeve):
    shoulder = np.array([side*.252,.462,0.])
    upper, lower = pose
    elbow = shoulder + unit(upper)*.293
    wrist = elbow + unit(lower)*.285
    p.egg("shoulder",shoulder,.116,fabric)
    p.rod("bicep",shoulder,elbow,.111,fabric)
    p.egg("elbow",elbow,.111,fabric)
    p.rod("sleeve",elbow,wrist,.099,fabric)
    p.rod("trim",.25*elbow+.75*wrist,.11*elbow+.89*wrist,.104,sleeve)
    p.rod("rib",.12*elbow+.88*wrist,wrist,.092,tint(fabric,.75))
    palm = wrist + unit(lower)*.092
    p.egg("palm",palm,(.096,.109,.081),skin)
    p.egg("thumb",palm + np.array([-side*.061,.004,.056]),(.042,.056,.039),skin,(0,0,side*.43))
    return palm


def actor(root, hero, action, mood, sec, motion):
    """Model an original hoodie-wearing explorer, in a body-relative rig."""
    fabric, skin = hero["shirt"], hero["skin"]
    seam, dark = tint(fabric,.69,7), "#283456"
    height = motion["hip"]
    hips = root.part("p",(0,height,0))
    hips.egg("seat",(0,.013,0),(.263,.155,.183),dark)
    for side, tag in [(-1,'l'),(1,'r')]:
        foot, kick = motion["feet"][side]
        _leg(hips.part(tag),side,(foot[0],foot[1]-height,foot[2]),kick,dark,"#e5463f")
    chest = hips.part("t",ZERO,motion["lean"])
    chest.egg("body",(0,.292,0),(.308,.388,.201),fabric)
    chest.rod("hem",(0,.023,0),(0,.085,0),.248,seam)
    chest.egg("hem2",(0,.107,0),(.279,.131,.202),fabric)
    chest.egg("pocket",(0,.131,.157),(.189,.083,.052),seam)
    chest.egg("hood",(0,.542,-.108),(.358,.134,.243),seam)
    chest.egg("cowl",(0,.512,.021),(.268,.098,.203),tint(fabric,1.,13))
    chest.rod("neck",(0,.54,0),(0,.738,0),.131,skin)
    for s, l in [(-1,'L'),(1,'R')]:
        a=(s*.092,.523,.216)
        b=(s*(.088+.021*sin(sec*2.3+s)),.355+.03*s,.218)
        chest.rod(l+"cord",a,b,.011,CREAM)
        chest.egg(l+"stop",b,(.017,.026,.017),GOLD)
    head = chest.part("h",(0,1.017,0),motion["look"])
    _face(head,hero,mood,sec,motion['gaze'],motion["surprise"])
    for s,l in [(-1,'L'),(1,'R')]:
        palm = _arm(chest.part(l),s,motion["arms"][s],skin,fabric,GOLD)
        if s==1 and action=="magnet":
            return chest.part("mg",palm+np.array([.052,.0,.094]),(0,0,motion["magnet_angle"]))
        if s==-1 and motion.get("alarm"):
            clock=chest.part("alarm",palm+np.array([.01,.127,.086]),(0,0,-.087))
            clock.rod("case",(0,0,-.064),(0,0,.053),.171,"#dc2638")
            clock.rod("dial",(0,0,.053),(0,0,.057),.142,CREAM)
            clock.rod("hour",(0,0,.063),(-.074,.033,.063),.013,INK)
            clock.rod("min",(0,0,.064),(.047,.093,.064),.01,INK)
            clock.egg("hub",(0,0,.07),.017,"#e5442a")
            for i in (-1,1):
                clock.egg("bell"+str(i),(.119*i,.136,0),(.075,.046,.053),GOLD,(0,0,-.63*i))
