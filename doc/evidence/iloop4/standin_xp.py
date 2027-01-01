#!/usr/bin/env python3
"""ILOOP4: ILOOP3's stand-in X-Plane (``../iloop3/standin_xp.py``), with a
position that moves, for rehearsing NAV. ILOOP3's text follows.

ILOOP3: a stand-in X-Plane for rehearsing the box's --tune over UDP.

ATTSIM1's SR22 flown from its surfaces (``tests/sr22_surface.py``), in real
time at 50 Hz, behind X-Plane's RREF, DREF and CMND on one UDP port. It keeps
each client's subscriptions apart, so the box, a truth logger and both private
gateways can all read it at once. The surfaces are the servo ratios while
``override_autopilot`` is set and X-Plane's servos are off, as XPB-036 says.
X-Plane's own servos (``servos_on``) fly the flight director's pitch and bank
(``xplane_inner`` writes them), here with our core on ILOOP2's gains standing
in for X-Plane's autopilot, and its electric trim runs: when they go off, the
airplane is left trimmed in pitch where it was, and rolling away at about
1.5 deg/s, as X-Plane's SR22 did in session t1. A rehearsal's stand-in,
nothing more.

    PYTHONPATH=<tree>:<tree>/src python3 standin_xp.py PORT [TAS_KT]
"""
import socket
import struct
import sys
import time

import math

from fixgw.ilbox.core import Core
from tests.sr22_surface import SurfaceAirframe
from tests.standin_inner_loop import KT_TO_MPS

port = int(sys.argv[1])
air = SurfaceAirframe(tas_kt=float(sys.argv[2]) if len(sys.argv) > 2 else 160.0, alt_ft=8000.0)
d = {"sim/cockpit2/autopilot/servos_on": 0.0, "sim/time/paused": 0.0,
     "sim/cockpit2/engine/actuators/throttle_ratio_all": 0.6,
     "sim/flightmodel/position/latitude": 34.51, "sim/flightmodel/position/longitude": -120.09,
     "sim/flightmodel/position/magnetic_variation": 0.0, "sim/cockpit2/autopilot/electric_trim_on": 1.0}
ap = Core()                 # X-Plane's autopilot, standing in
OV = "sim/operation/override/"
subs = {}                   # client -> {index: (name, hz)}
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", port))
s.setblocking(False)
simt, step, sent = 0.0, 0.02, {}
nxt = time.monotonic()


def value(name):
    return {"sim/flightmodel/position/theta": air.pitch, "sim/flightmodel/position/phi": air.bank,
            "sim/flightmodel/position/true_theta": air.pitch, "sim/flightmodel/position/true_phi": air.bank,
            "sim/flightmodel/position/mag_psi": air.heading, "sim/flightmodel/position/psi": air.heading,
            "sim/flightmodel/position/hpath": air.heading,
            "sim/flightmodel/position/vpath": math.degrees(air.gamma),
            "sim/flightmodel/position/groundspeed": air.tas_kt * KT_TO_MPS,
            "sim/flightmodel/position/local_vy": air.vs_fpm / 196.85,
            "sim/flightmodel/forces/g_nrml": air.load,
            "sim/cockpit2/gauges/indicators/altitude_ft_pilot": air.alt_ind,
            "sim/flightmodel/position/elevation": air.alt_ft * 0.3048,
            "sim/cockpit2/autopilot/flight_director_pitch_deg": d.get("sim/cockpit/autopilot/flight_director_pitch", 0.0),
            "sim/cockpit2/autopilot/flight_director_roll_deg": d.get("sim/cockpit/autopilot/flight_director_roll", 0.0),
            "sim/flightmodel/position/Q": air.q, "sim/flightmodel/position/P": air.p,
            "sim/flightmodel/position/indicated_airspeed": air.ias_kt,
            "sim/flightmodel/position/true_airspeed": air.tas_kt * KT_TO_MPS,
            "sim/flightmodel/misc/h_ind": air.alt_ind, "sim/flightmodel/position/vh_ind_fpm": air.vsi_fpm,
            "sim/time/total_flight_time_sec": simt}.get(name, d.get(name, 0.0))


while True:
    while True:
        try:
            data, addr = s.recvfrom(2048)
        except BlockingIOError:
            break
        if data[:4] == b"RREF":
            hz, i = struct.unpack("<ii", data[5:13])
            name = data[13:].split(b"\0")[0].decode()
            mine = subs.setdefault(addr, {})
            if hz:
                mine[i] = (name, hz)
            else:
                mine.pop(i, None)
        elif data[:4] == b"DREF":
            val, = struct.unpack("<f", data[5:9])
            d[data[9:].split(b"\0")[0].decode()] = val
        elif data[:4] == b"CMND":
            c = data[5:].split(b"\0")[0]
            if c.endswith(b"servos_on"):
                d["sim/cockpit2/autopilot/servos_on"] = 1.0
                d["sim/cockpit/autopilot/autopilot_mode"] = 2.0
            elif c.endswith(b"servos_fdir_off") or c.endswith(b"servos_off_any"):
                if d["sim/cockpit2/autopilot/servos_on"] > 0.5:
                    air.trim_here()         # the electric trim ran with the servos
                    # and it rolls away hands off, as X-Plane's SR22 did (t1)
                    u = air.v / 70.0
                    air.l_0 = 2.368 * u * 1.5 / (u * u)
                d["sim/cockpit2/autopilot/servos_on"] = 0.0
                d["sim/cockpit/autopilot/autopilot_mode"] = 0.0
    servos = d["sim/cockpit2/autopilot/servos_on"] > 0.5
    on = d.get(OV + "override_autopilot", 0) > 0.5 and not servos
    if servos:
        fd = d.get(OV + "override_flightdir", 0) > 0.5
        out = ap.step(dt=step, engage=1,
                      pitch_cmd=d.get("sim/cockpit/autopilot/flight_director_pitch", air.pitch) if fd else air.pitch,
                      bank_cmd=d.get("sim/cockpit/autopilot/flight_director_roll", 0.0) if fd else 0.0,
                      theta=air.pitch, phi=air.bank, att_age=0.0, q=air.q, p=air.p, rate_age=0.0,
                      ias_kt=air.ias_kt, tas_kt=air.tas_kt, airspeed_age=0.0, alt_ft=air.alt_ind,
                      vs_fpm=air.vsi_fpm, air_age=0.0, aoa=0.0, aoa_age=-1.0, aoa_agrees=0,
                      de_now=air.de, da_now=air.da, override=0)
        air.surfaces(out.de, out.da)
    else:
        ap.step(engage=0)
        air.surfaces(d.get("sim/joystick/servo_pitch_ratio", 0.0) if on else 0.0,
                     d.get("sim/joystick/servo_roll_ratio", 0.0) if on else 0.0)
    air.step(step)
    simt += step
    # ILOOP4: the position moves along the heading at the true airspeed
    la = d["sim/flightmodel/position/latitude"]
    dist = air.tas_kt * KT_TO_MPS * step / 1852.0 / 60.0
    d["sim/flightmodel/position/latitude"] = la + dist * math.cos(math.radians(air.heading))
    d["sim/flightmodel/position/longitude"] += dist * math.sin(math.radians(air.heading)) / math.cos(math.radians(la))
    for addr, mine in subs.items():
        if mine:
            body = b"".join(struct.pack("<if", i, float(value(n))) for i, (n, _hz) in sorted(mine.items()))
            s.sendto(b"RREF," + body, addr)
    nxt += step
    time.sleep(max(0.0, nxt - time.monotonic()))
