"""Animated, physically staged toy-world shots for the original What If series."""
from __future__ import annotations

from math import cos, exp, pi, sin, sqrt, tan, radians

from .whatif_models import Frame, actor, CREAM, GOLD, INK, unit

TAU = 2*pi


def ease(t, a=0., b=1.):
    u=max(0.,min(1.,(t-a)/(b-a)))
    return u*u*(3.-2.*u)


def bell(t, center, length):
    return exp(-((t-center)/length)**2)


def arc(t, start, end):
    x = (t-start)/(end-start)
    return max(0.,4.*x*(1.-x))


def _pose(shot, t, sec, yaw):
    """Curves are shot-relative; breathing, sway and eye movement use wall time."""
    action, place, strength = shot["action"],shot["place"],shot["strength"]
    power=.33+.67*strength
    airborne = jump = spin = squat = reach = shock = clap = step = 0.
    pitch = roll = 0.
    scale = 1.
    rise = shift = 0.
    if action == "float":
        if place=="rooftop":
            airborne=.8+.16*ease(t)
        elif place=="plaza" and strength<.5:
            airborne=1.-.65*ease(t)
        elif place=="room" and shot["camera"]!="medium":
            airborne=.53+.37*ease(t)
        else:
            clap=bell(t,.14,.092) if place=="room" else 0.
            airborne=ease(t,.21,.8)
        rise = airborne*power*(1.34+.13*sin(sec*3.1))
        roll = airborne*(.13+.10*sin(sec*2.1))
        pitch = -.22*airborne
        shift = .16*sin(sec*1.7)*airborne
        squat = .072*clap
        shock = bell(t,.47,.18)
    elif action in ("grow","shrink"):
        size = ease(t,.135,.76)
        if strength>.42:
            size=.67+.33*size
        if action=="shrink" and strength>.5:
            step=ease(t,.07,.19)*(1.-ease(t,.83,.95))
            shift=.42*(ease(t)-.5)
        bounce = sin(22*(t-.76))*exp(-12*max(t-.76,0)) if t>.76 else 0.
        change = power*(size+.078*bounce)
        scale = 1.+1.85*change if action=="grow" else 1.-.74*change
        reach = bell(t,.64,.35)
        squat = .12*bell(t,.13,.09)
        shock = bell(t,.55,.19)
    elif action in ("surprise","jump"):
        surprise=action=="surprise"
        jump = arc(t,.20,.78 if not surprise else .54)
        rise = (.335 if surprise else 1.76)*power*jump
        squat = .17*bell(t,.134,.06)+.158*bell(t,.84 if not surprise else .60,.07)
        shock = bell(t,.35,.22) if surprise else 0.
        pitch=.99*squat-.185*jump
        reach = jump*.98
        roll = -.075*jump
        if not surprise and place=="plaza" and strength<.35:
            clap=bell(t,.48,.11)
    elif action == "spin":
        spin=TAU*(1+round(2*strength))*ease(t,.12,.90)
        reach=ease(t,.04,.23)*(1-ease(t,.78,.98))
        roll=.138*sin(TAU*t)*reach
        squat = .065*bell(t,.10,.1)+.075*bell(t,.92,.09)
    elif action=="magnet":
        shift = -.25*ease(t,0,.36)
        roll = .105*ease(t,.22,.50)
        shock = bell(t,.68,.24)
    elif action=="freeze":
        shock=bell(t,.29,.13)
        reach=ease(t,.09,.34)
        squat=.052*reach
        roll=-.11*reach
    elif action=="normal":
        roll=.04*sin(sec*2.4)
    hip=.738-.012*cos(sec*3.4)-squat
    feet={}
    arms={}
    for s in (-1,1):
        swing=sin(sec*3.5+s*.64)
        kick=airborne*(.11+.27*s)+jump*(.33*s+.27)
        feet[s] = ((s*(.175+.066*jump+.084*airborne)+step*s*.106*cos(TAU*t),
                    .1375+jump*(.16+.069*s)+airborne*(.133+.061*swing)+step*.092*max(0,s*sin(TAU*t)),
                    .026*s + airborne*.23*s + jump*.195*s), kick)
        lift=airborne*(.70+.17*swing)+reach*.92
        bend=.092*sin(sec*2.7+s)
        angle=.263+bend+lift*1.24
        outer=.14+bend+lift*2.06 +.14*sin(sec*4)*lift
        u,l=(s*sin(angle),-cos(angle),.095),(s*sin(outer),-cos(outer),.44)
        if clap:
            u=unit(u)*(1-clap)+clap*unit((-.16*s,-.40,.80))
            l=unit(l)*(1-clap)+clap*unit((-.23*s,.37,.58))
        if action=="magnet" and s==1:
            forward=ease(t,.0,.36)
            u=(.32+forward*.44,-1.+.42*forward,.5)
            l=(.29,.21+.48*forward,.91)
        if action=="freeze" and s==-1:
            u,l=(s*.47,-.53,.6),(.14,.5,.74)
        if action=="normal" and s==1:
            u,l=(.79,-.57,.06),(.34+.31*sin(sec*5.8),1.,.33)
        if action=="spin":
            u,l=(s*.83,-.91+.98*reach,.12),(s*.84,-.8+.92*reach,.23)
        arms[s]=(u,l)
    tracking=0.26 if action=="magnet" else .105*sin(sec*1.51)
    nod=.065*sin(sec*3.06) - .092*shock
    if action=="grow": nod += .20*ease(t,.34,.86)
    if action=="shrink": nod -= .31*ease(t,.34,.86)
    return dict(scale=scale, shift=shift, rise=rise, spin=spin, hip=hip, feet=feet,arms=arms,
                lean=(pitch,0,roll), look=(nod,tracking+yaw*.38,-.47*roll+.044*cos(sec*1.88)),
                alarm=action=="freeze" and place=="room",
                magnet_angle=1.09 if shot["camera"]=="close" else .16,
                gaze=(tracking*2.,-nod*2.),surprise=shock)


def _camera(stage, shot, t, sec, motion):
    camera=shot["camera"]
    action=shot["action"]
    scale=motion["scale"]
    aspect=max(stage.aspect,.40)
    ease_t=ease(t)
    yaw = {"wide":-.16, "medium":.1, "close":-.10, "low":.24, "orbit":.96*(2*ease_t-1)}[camera]
    yaw += .12*(ease_t-.5)
    elevation={"low":-.16,"close":.03,"medium":.12,"wide":.19,"orbit":.13}[camera]
    if action in ("grow","shrink") and camera!="close":
        elevation += (.21 if action=="shrink" else -.15)*ease(t,.15,.9)
    h = {"wide":3.94,"medium":3.32,"close":1.76,"low":3.47,"orbit":3.58}[camera]
    h = max(h,(.81 if camera=="close" else 1.7)/aspect)
    if action in ("grow","shrink","spin","freeze") and camera!="close":
        h=max(h,2.11/aspect)
    center=.994 if camera!="close" else 1.682
    if action=="magnet" and camera!="close":
        h=max(h,2.39/aspect)
    extra = (.28 if action in ("float","jump") and camera!="close" else .0)
    x = motion['shift']*.92
    if action=="magnet":
        if camera=="close":
            x+=.198
            h=max(2.18,1.732/aspect)
            center=1.42
            yaw=.32-.18*ease_t
        else:
            x+=.33
    if action=="freeze" and camera=="close":
        x-=.096
        h=max(h,1.376/aspect)
        center=1.48
    y=(center+motion['hip']-.738)*scale+motion['rise']*(1.-extra)
    h = (h*scale+.47*motion['rise']*(camera!="close"))*(1.04-.07*ease_t)
    if action=="ball":
        y=.872-.37*ease_t
        x=0.
        h=max(3.72-1.25*ease_t,2./aspect)
        elevation=max(elevation,.08)+.07
    fov=40. if camera=="close" else 48.
    z=.14*scale
    distance=h*.5/tan(radians(fov*.5))
    dy=max(.26-y,distance*sin(elevation))
    radius=sqrt(max(.01,distance*distance-dy*dy))
    stage.camera((x+radius*sin(yaw),y+dy,z+radius*cos(yaw)), (x,y,z), fov)
    return yaw


def _floor(world):
    world.box("sub",(0,-.193,0),(32,.24,26),"#874a38")
    for i in range(-12,10):
        world.box("board"+str(i),(.0,-.041,i*.58),(30,.082,.578),
                  ("#cf8650","#dc9659","#db8a4a","#eaa368","#dc9452")[i%5],.006)


def _room(world, action, sec):
    _floor(world)
    # Fully modeled window with a miniature skyline.
    wall="#468e9c"
    world.box("wall", (0.,4.92,-3.6),(31,10,.19),wall)
    world.box("rail",(0,.107,-3.44),(31,.205,.11),"#ffe4af",.023)
    world.box("rail2",(0,.237,-3.42),(31,.067,.12),"#be7643",.019)
    window=world.part("w",(-2.52,2.05,-3.37))
    window.box("sky", (0,0,0), (3.44,2.64,.145),"#91e3ff",.055)
    window.egg("sun",(1.,.79,.076),(.323,.323,.034),"#fff6b9")
    for j in range(9):
        hei=.34+.32*(j%3)+.1*sin(j*.76)
        window.box(str(j),(-1.5+j*.37,-1.30+hei/2,.098),(.368,hei,.044),
                   ("#669bbd","#85bcce","#6eabd2")[j%3])
    for j,x in enumerate((-1.71,-.56,.56,1.71)):
        window.box("V"+str(j),(x,0,.152),(.086,2.73,.11),CREAM,.015)
    for j,y in enumerate((-1.31,.36,1.31)):
        window.box("H"+str(j),(0,y,.153),(3.51,.103,.12),CREAM,.017)
    window.box("sill",(0,-1.36,.201),(3.81,.125,.37),"#ffce82",.028)
    window.rod("bar",(-2.036,1.402,.277),(2.036,1.402,.277),.041,"#83432c")
    for s in (-1,1):
        window.egg("finial"+str(s),(2.041*s,1.402,.277),.079,GOLD)
        for j in range(3):
            window.box(f"cur{s}{j}",(s*(1.56+j*.143),-.126,.254),(.212,3.003,.178),
                       ("#f16445","#ef5745","#d5483a")[j],.082,(0,0,-.043*s))
    shelf=world.part("s",(1.92,0,-2.67))
    for i in range(4):
        shelf.box("sl"+str(i),(0,.15+.637*i,0),(2.13,.102,.67),"#d08143",.035)
    for s in (-1,1):
        shelf.box("side"+str(s),(s,1.04,0),(.127,2.08,.65),"#985339",.05)
    for row in range(3):
        for i in range(6):
            hei=.34+.158*abs(sin(2.3*i+row))
            p = shelf.part(f"b{row}{i}",(-.807+.171*i, .20+.637*row+hei*.5,.09))
            p.box("cov", (0,0,0),(.16,hei,.428),("#f9ab34","#296485","#c44245","#7b3767","#66c29a",CREAM)[(i+row*2)%6],.016)
            p.box("stripe",(0,hei*.26,.216),(.124,.031,.016),CREAM)
        shelf.box("box"+str(row),(.585,.408+.637*row,.05),(.573,.4,.51),
                  ("#396594","#f4774e","#ffa833")[row],.047)
        shelf.box("tab"+str(row),(.585,.441+.637*row,.309),(.196,.061,.016),INK)
    # Oversized brass wall clock.
    clock=world.part("clk",(1.47,3.09,-3.3))
    clock.rod("case",(0,0,-.19),(0,0,0),.496,GOLD)
    clock.rod("dial",(0,0,0),(0,0,.021),.436,CREAM)
    clock.rod("hand",(0,0,.045),(.282*sin(sec),.282*cos(sec),.045),.023,INK)
    clock.rod("min",(0,0,.046),(-.178,-.037,.046),.032,INK)
    clock.egg("center",(0,0,.074),.044,"#e05c43")
    _plant(world.part("pot",(-1.52,0,-1.49),scale=.9))
    if action=="grow":
        for j in range(5):
            world.box("br"+str(j),(0.,4.8+j*.47,-3.391),(29,.061,.081),"#367582")
    if action!="ball":
        world.box("rug",(0,-.015,.04),(2.86,.032,1.52),"#dd5148",.015)
        for j in range(-4,5):
            world.box("stripe"+str(j),(j*.317,.002,.04),(.08 if abs(j)==4 else .034,.002,1.5),"#ffd789")


def _plant(p):
    p.rod("pot",(0,0,0),(0,.405,0),.255,"#ef6941")
    p.rod("rim",(0,.352,0),(0,.454,0),.294,"#ffab68")
    p.rod("soil",(0,.451,0),(0,.462,0),.241,"#60342e")
    for i in range(9):
        a=i*2.4
        height=.315+.078*(i%3)
        p.egg("leaf"+str(i),(.207*sin(a),.487+height*.59,.207*cos(a)),
              (.134,height,.063),("#1c7356","#38b97d","#62cf77")[i%3],(.47+i*.060,a,.03))


def _city(world, rooftop, sec, action):
    # Truncated towers have a second, hazy layer of buildings beyond them.
    base=-8. if rooftop else -.12
    for i in range(-8,9):
        x=i*2.55
        top=(1.18 if rooftop else 3.39)+1.52*sin(i*9.73+.17)+.51*cos(i*7.2)
        tower=world.part(f"tower{i}_",(x,top,-9.6+.51*sin(i*3.3)))
        tower.box("body",(0,(base-top)*.5,0),(2.52,top-base,2.19),
                  ("#5591b2","#ef7d5b","#5488a0","#426c9d","#eba950")[i%5])
        tower.box("edge",(0,0,0),(2.57,.193,2.26),"#ffdbad")
        if abs(i)<5:
            for j in range(3):
                tower.box(str(j),(-.72+.72*j,-.57,1.109),(.41,.57,.049),
                          "#ffe39c" if (i+j)%4==0 else "#26506d")
        if i%2:
            tower.box("far",(0,-2.,-3.),(3.,9.17+.77*sin(i),2.),"#86b3cc")
    for i in range(5):
        cloud=world.part(f"cloud{i}_",(-13.+6*i+.21*sec,5.65+i%3,-12.))
        cloud.egg("bank",(0,0,0),(2.37,.58,.74),"#fff9ea")
        cloud.egg("cap",(-.33,.41,0),(.93,.86,.84),"#fff9ea")
    if rooftop:
        world.box("roof",(0,-.4,-.12),(11,.8,4.98),"#bca89a")
        world.box("parapet",(0,.17,-2.38),(11,.34,.45),"#ac7162")
        world.box("cap",(0,.36,-2.38),(11,.087,.51),"#ffe9ca")
        world.box("line",(0,.003,-1.87),(11,.006,.11),GOLD)
        for j in range(-3,4):
            world.rod("post"+str(j),(j*1.5,0,-2.39),(j*1.5,.92,-2.39),.04,INK)
        world.rod("rail",(-5,.92,-2.39),(5,.92,-2.39),.044,INK)
        for j in range(2):
            hvac=world.part("ac"+str(j),((1-2*j)*(1.89+j*.58),.436,-1.534))
            hvac.box("case",(0,0,0),(1.16,.878,.689),"#fff2ce",.03)
            hvac.rod("vent",(0,0,.335),(0,0,.37),.327,"#29506a")
            for k in range(3):
                hvac.egg(str(k),(0,0,.387),(.063,.309,.021),"#6496a6",(0,0,sec*2+k*pi/3))
            hvac.egg("hub",(0,0,.39),.087,CREAM)
        return
    world.box("square",(0,-.12,0),(42,.24,32),"#e3b18c")
    for j in range(-6,5):
        world.box("joint"+str(j),(0,.002,j*1.33),(28,.004,.019),"#cd9275")
        world.box("cross"+str(j),(j*1.33,.002,0),(.019,.004,16),"#cd9275")
    for s in (-1,1):
        tree=world.part("tree"+str(s),(s*2.16,0,-2.96+s*.38))
        tree.rod("trunk",(0,0,0),(0,2.24,0),.189,"#945034")
        tree.rod("planter",(0,0,0),(0,.282,0),.72,"#bd5c42")
        tree.rod("lip",(0,.282,0),(0,.36,0),.764,"#ffd087")
        for j in range(5):
            a=j*2.4
            tree.egg(str(j),(.6*cos(a),2.67+.48*sin(a),.5*cos(2*a)),
                     (.837,.88,.76),("#228578","#2da566","#79bf60")[j%3])
    bench=world.part("bn",(0,0,-4.14))
    for j in range(3):
        bench.box(str(j),(0,.558+.157*j,0),(2.41,.132,.061),"#b76936",.019)
    bench.box("seat",(0,.398,.245),(2.41,.117,.573),"#e89146",.03)
    for j in (-1,1):
        bench.box("leg"+str(j),(j,.437,0),(.093,.874,.112),INK)
    if action in ("normal","float","surprise","grow"):
        for i in range(4):
            x=(-1.57,-.97,1.,1.65)[i]
            c=world.part(f"fan{i}_",(x,0,-1.65-abs(x)*.24),scale=.92+.07*cos(i*2))
            skin=("#9c593a","#ffb582","#d07b53","#f1b582")[i]
            c.egg("coat",(0,.61,0),(.262,.47,.23),("#7c4ecd",GOLD,"#f55c52","#2dacc7")[i])
            c.box("legs",(0,.24,0),(.32,.48,.263),INK,.069)
            c.egg("head",(0,1.24,0),.31,skin)
            c.egg("hair",(0,1.418,-.061),(.33,.213,.292),("#784237",INK)[i%2])
            c.egg("mouth",(0,1.116,.282),(.042,.033,.014),"#683036")
            for s in (-1,1):
                c.egg("eye"+str(s),(s*.102,1.209,.285),(.024,.053,.018),INK)
                clap=abs(sin(sec*6.87+i*.28))
                hand=(s*(.076+.154*clap),.89+.046*clap,.31)
                c.rod("arm"+str(s),(s*.212,.731,.056),hand,.057,skin)
                c.egg("hand"+str(s),hand,.081,skin)


def _ball(world,t):
    edges=(0.,.24,.56,.772,.912,1.)
    heights=(1.969,.873,.385,.17,.064)
    i=next((i for i,n in enumerate(edges[1:]) if t<=n),4)
    s=(t-edges[i])/(edges[i+1]-edges[i])
    y=heights[i]*(1-s*s if i==0 else 4*s*(1-s))
    squash=max(bell(t,at,.013) * (.25-.048*j) for j,at in enumerate(edges[1:]))
    radius=.235
    ry=radius*(1-squash)
    rx=radius*sqrt(radius/ry)
    p=world.part("ball",(-.66+1.28*t, y+ry,.05))
    p.egg("rubber",(0,0,0),(rx,ry,rx),"#e62c32")
    # Recess-free white marker rotating with the rolling ball.
    a=.35-1.28*t/radius
    p.egg("patch",(rx*cos(a)*.53,ry*sin(a)*.53,rx*.833),(.049,.049,.019),CREAM,
          (-.55*sin(a),.55*cos(a),0))


def _homework(world, t, sec, shot):
    """Loose paper, a pencil and an apple leave the carpet at different times."""
    started=shot["camera"]!="medium"
    up=.58+.42*ease(t) if started else ease(t,.23,.85)
    y=(2.16+.23*sin(sec*3.2))*up
    page=world.part("page",(-.823+.097*sin(sec*2.),.023+y,.009),
                    (-1.57+1.41*up,.34*up,.39*sin(sec*2.48)*up))
    page.box("sheet",(0,0,0),(.42,.557,.012),CREAM,.004)
    page.box("rule",(-.157,0,.007),(.009,.55,.002),"#e74445")
    for i in range(5):
        page.box(str(i),(.024,-.209+.072*i,.007),(.338,.012,.002),"#669db9")
    for i,(x,y,w,h) in enumerate(((-.06,.149,.12,.026),(-.06,.149,.026,.12),
                                  (.103,.17,.087,.014),(.103,.126,.087,.014))):
        page.box("plus"+str(i),(x,y,.007),(w,h,.002),INK)
    p=world.part("pencil",(.826,.038+2.41*up+.19*up*sin(sec*3),-.35),
                 (.11*up,0,1.57+up*(-1.+.73*sin(sec*3.2))))
    p.rod("body",(0,-.242,0),(0,.207,0),.032,GOLD)
    p.rod("eraser",(0,.21,0),(0,.273,0),.032,"#f85255")
    p.rod("tip",(0,-.242,0),(0,-.314,0),.015,INK)
    apple=world.part("apple",(.846+.083*sin(sec),.134+1.52*up,.102),
                     (.51*up,-.24,.7*sin(sec*2.)*up))
    for i in (-1,1):
        apple.egg(str(i),(i*.045,0,0),(.119,.139,.141),"#ef2939")
    apple.rod("stem",(0,.081,0),(.037,.214,0),.012,"#602e22")
    apple.egg("leaf",(-.043,.182,.012),(.071,.033,.016),"#52b42d",(0,0,-.47))


def _magnet(p,t,shot):
    # Horseshoe with a grip at the palm and exposed steel tips.
    red,steel,blue="#ee2737","#dbeaf9","#6286a2"
    p.box("base",(0,0,0),(.124,.258,.115),red,.047)
    for s in (-1,1):
        p.box("arm"+str(s),(.098,.114*s,0),(.276,.109,.122),red,.039)
        p.box("pole"+str(s),(.254,.114*s,0),(.090,.109,.122),steel,.014)
    for i in range(5):
        strike=.51+i*.09
        pull=ease(t,strike-.36,strike)
        travel=1-pull
        s=1-2*(i%2)
        j=i//2
        # Arcs converge on the moving poles; a tiny overshoot settles on impact.
        x=.301+(1.09+.24*j)*travel
        y=s*(.11+.451*travel+.029*j)+.147*sin(2*pi*pull)
        z=.052*j-.04+.32*sin(pi*pull)
        tilt=s*(.09+.39*j)+travel*3.81+.16*bell(t,strike+.025,.023)
        item=p.part("metal"+str(i),(x,y,z),(.13*j,.078*i,tilt))
        if i==0 or (i==1 and shot["place"]=="plaza"):
            item.rod("shaft",(0,0,0),(.325,0,0),.022,blue)
            if i==0:
                item.egg("bowl",(.369,0,0),(.119,.078,.027),steel)
                item.egg("inner",(.373,0,.015),(.089,.052,.019),blue)
            else:
                item.box("fork",(.313,0,0),(.07,.105,.022),steel,.01)
                for k in range(-1,2):
                    item.rod("tine"+str(k),(.32,k*.041,0),(.447,k*.041,0),.011,steel)
        else:
            item.rod("head",(0,0,0),(.037,0,0),.047,blue)
            item.rod("shank",(.031,0,0),(.199,0,0),.022,steel)
            for k in range(3):
                item.rod("thread"+str(k),(.061+.04*k,0,0),(.079+.04*k,0,0),.028,blue)


def _effects(world,root,act,t,sec,shot):
    if act=="surprise":
        mark=root.part("mark",(.569,1.939,.209),(0,0,-.29),.006+1.06*ease(t,.25,.39))
        mark.box("bar",(0,.218,0),(.086,.237,.085),GOLD,.036)
        mark.egg("dot",(0,.028,0),.053,GOLD)
    if act=="freeze":
        # Flakes stop together, but the camera and performer are still moving.
        stop=min(.24,t)
        for i in range(22):
            a=i*2.4
            y=1.71+1.416*sin(i*8.46)-.52*stop
            x=1.45*cos(a)
            z=.837*sin(a)-.29
            if z>0 and abs(x)<.56:
                z=-.92
            snow=world.part("snow"+str(i),(x,y,z),(0,0,a+stop*3))
            if i%4:
                snow.egg("drop",(0,0,0),.022+.012*cos(a),"#effdff")
            else:
                for j in range(3):
                    snow.box(str(j),(0,0,0),(.016,.157,.019),"#d8f6ff",angles=(0,0,j*pi/3))
    if act=="jump":
        for i in range(9):
            r=.29+ease(t,.78,.99)*.49
            a=2.4*i
            size=.0005+.079*arc(t,.77,.99)
            world.egg("puff"+str(i),(r*sin(a),size,r*cos(a)),(1.73*size,size,size),"#ffe5ac")
    if act=="spin":
        for i in range(8):
            a=(i/4.-sec)*pi
            s=.001+.056*arc(t,.15,.90)
            world.egg("trail"+str(i),(1.008*sin(a),.978+.29*sin(a*2),1.008*cos(a)),(s,s,2.6*s),GOLD,(0,a+pi*.5,0))


def scene(stage, shot: dict, t: float, elapsed: float, hero: dict) -> None:
    t=max(0.,min(1.,float(t)))
    act=shot["action"]
    sec=elapsed
    yaw=0.94*(2*ease(t)-1) if shot["camera"]=="orbit" else .0
    pose=_pose(shot,t,sec,yaw)
    world=Frame(stage)
    angle=_camera(stage,shot,t,sec,pose)
    stage.background("#348ac8","#c7f2ff")
    if shot["place"]=="room" or act=="ball":
        _room(world,act,sec if act!="freeze" else min(sec,t*.8,.21))
    else:
        _city(world, shot["place"]=="rooftop", sec, act)
    if act=="ball":
        _ball(world,t)
        return
    root = world.part("a",(pose["shift"],pose["rise"],0.),(0.,angle*.43+pose["spin"],0.),pose["scale"])
    magnet=actor(root,hero,act,shot["emotion"],sec,pose)
    if magnet is not None:
        _magnet(magnet,t,shot)
    if act=="float" and shot["place"]=="room":
        _homework(world,t,sec,shot)
    _effects(world,root,act,t,sec,shot)
