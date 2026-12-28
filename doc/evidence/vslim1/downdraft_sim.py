"""AERO's downdraft sim from the review of fix-gateway#827 (AER-9280), unchanged
but for this docstring: a point-mass SR22-like airframe at idle (8.8:1) holding
95 KTAS by a speed-on-pitch law, through ``fixgw.inner_loop.Bounds``, in a
sustained downdraft from t = 10 s. A sketch of the rule's logic, not a flight
model: no stall model.

    python3 downdraft_sim.py <a fix-gateway tree>/src
"""
import math, random, sys
sys.path.insert(0, sys.argv[1])
from fixgw import inner_loop as il
from fixgw.inner_loop import Bounds, Own
G=9.80665; KT=0.514444; FPM=196.85
def run(w_fpm, yield_on=True, vmin=95.0, secs=120, dt=0.1, alpha_ref=6.0):
    if not yield_on: il.SPEED_YIELD_KT = 1e9
    else: il.SPEED_YIELD_KT = 1.0
    V=vmin+3; gl=-math.degrees(math.atan(1/8.8))
    th=gl+alpha_ref*(vmin/V)**2; thc=th
    b=Bounds(th,0,0); vmn=V; said=0; prev=(); yields=0; lastyield=False; thmax=th; nmax=1
    for i in range(1,int(secs/dt)):
        t=i*dt
        w = w_fpm if t>10 else 0.0
        a=alpha_ref*(vmin/V)**2
        gam=th-a
        vs_i=V*KT*math.sin(math.radians(gam))*FPM + w
        dV=-G*(math.sin(math.radians(gam))-math.sin(math.radians(gl)))/KT
        # speed-on-pitch law (PD): nose down when slow
        thc += (0.25*(V-vmin) + 1.5*dV)*dt*1.0
        thc=max(-10,min(15,thc))
        out=b.fly(thc,0.0,None,None,Own(8000,vs_i,0,0,th,0.0,V,vs_i),t)
        p=out.pitch
        y="descent rate, yielding to the speed" in out.clipped
        if y and not lastyield: yields+=1
        lastyield=y
        fresh=[c for c in out.clipped if c not in prev and c in il.LIMIT_CLIPS]; said+=len(fresh); prev=out.clipped
        dth=(p-th)/0.7*dt; th+=dth
        V+=dV*dt; vmn=min(vmn,V)
        if t>10: thmax=max(thmax,th)
    return dict(w=w_fpm,yield_on=yield_on,min_tas=round(vmn,1),below_vmin=round(vmin-vmn,1),yield_onsets=yields,said=said,final_tas=round(V,1))
for w in (0,-2000,-2500,-3500):
    for y in (True,False):
        print(run(w,y))
