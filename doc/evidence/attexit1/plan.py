#!/usr/bin/env python3
"""ATTEXIT1: the flight plan flown, as the engine's state file.

The 2026-12-25 route is not recoverable: the bench gateway's journal names no
plan and its flight recorder holds nothing after 2026-10-29. So this is the
brief's fallback, a plan of at least three legs that ends with the approach
Bill flew at KSVH: one en-route leg, JOBOT to ALDOH (19.5 nm, course 048),
then the RNAV (GPS) RWY 10 from the ALDOH transition, ALDOH - UVAXE - TEMKY -
RW10, with its missed approach. UVAXE is the fly-by turn (050 to 097).

The approach slots are the bench engine's own, from the KSVH plan it last
held (``ksvh_r10_aldoh_2612.json``, the bench's state file of 2026-12-19,
cycle 2612); the bench's 2613 procedures pack codes the same legs at the
same fixes, so the plan carries 2613. JOBOT is from the bench's navaids pack. The plan is written
active on the JOBOT - ALDOH leg (TO = ALDOH).

    python plan.py OUT.json            # write the state file
    python plan.py --check TREE/src    # load it into that tree's engine and
                                       # walk the ideal path through every leg
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
JOBOT = {"id": "JOBOT", "lat": 35.49024444, "lon": -81.59401388}


def build():
    with open(os.path.join(HERE, "ksvh_r10_aldoh_2612.json")) as f:
        src = json.load(f)
    first = {"id": JOBOT["id"], "lat": JOBOT["lat"], "lon": JOBOT["lon"], "type": 4, "pt": "TF",
             "crs": 0.0, "dst": 0.0, "alt": "", "spd": 0, "sgi": 1, "flags": 0,
             "ctrlat": 0.0, "ctrlon": 0.0, "turn": ""}
    route = [first]
    for w in src["route"]:
        route.append(dict(w, sgi=w["sgi"] + 1))
    segs = [{"kind": 0, "id": "", "ent": "JOBOT", "ext": "JOBOT", "first": 1, "last": 1,
             "pid": "", "trn": "", "rwy": ""}]
    for s in src["segments"]:
        segs.append(dict(s, first=s["first"] + 1, last=s["last"] + 1))
    aldoh = route[1]
    return {
        "route": route, "segments": segs, "name": "JOBOT-KSVH", "seq": 1,
        "aprtype": src["aprtype"], "dbcyc": "2613", "rules": 2, "altn": None,
        "mode": "LEG", "suspended": False, "obs_crs": None, "act_leg": 2,
        "from_point": {"lat": JOBOT["lat"], "lon": JOBOT["lon"], "id": "JOBOT"},
        "to_point": {"lat": aldoh["lat"], "lon": aldoh["lon"], "id": "ALDOH"},
        "scale_manual": None, "apr": 0, "map_suspended": False, "missed": False,
        "approach_suppressed": False, "integrity_msg_posted": True, "leg_phase": None,
        "hold_exit_requested": False, "hold_entry": None, "hold_r_nm": None, "hold_entry_nm": None,
        "turning": False, "turn_arc": None, "df_turn": None, "vlevel_held": None,
    }


def check(src_dir):
    """Restore the plan into the engine and walk the ideal path, 1 s at a time
    at 150 kt, steering onto the engine's own cross-track."""
    sys.path.insert(0, os.path.abspath(src_dir))
    from fixgw.plugins.flightplan.engine import Engine
    e = Engine()
    e.restore_from_dict(build())
    lat, lon = 35.4589, -81.6922          # about the air start, 6 nm before JOBOT on 102
    trk, gs = 102.0, 150.0               # true track and ground speed
    last = None
    for t in range(0, 1500):
        out = e.update(lat, lon, gs, -7.5, True, None, 0.05, float(t), alt_ft=4000.0)
        key = (e.act_leg, out.get("phase"), out.get("apr"), out.get("state"))
        if key != last or out.get("msg"):
            print(t, "leg", e.act_leg, e.route[e.act_leg - 1].id if e.act_leg else "-",
                  {k: out.get(k) for k in ("state", "phase", "apr", "crs", "xtk", "msg")})
            last = key
        if out.get("state") not in (1, None) and t > 5:
            break
        crs_true = (out.get("crs") or trk) - 7.5
        xtk = out.get("xtk") or 0.0
        want = crs_true - max(-30.0, min(30.0, xtk * 25.0)) if t > 20 else 90.0
        d = (want - trk + 180) % 360 - 180
        trk = (trk + max(-3.0, min(3.0, d))) % 360
        step = gs / 3600.0 / 60.0
        lat += step * math.cos(math.radians(trk))
        lon += step * math.sin(math.radians(trk)) / math.cos(math.radians(lat))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        check(sys.argv[2])
    else:
        with open(sys.argv[1], "w") as f:
            json.dump(build(), f)
