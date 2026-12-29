#!/usr/bin/env python3
"""CALEG1 (fix-gateway#849): the missed approach flown, as the engine's state file.

The KSVH RNAV (GPS) RWY 10 from ALDOH, with its missed approach: the bench
engine's own slots (``../attexit1/ksvh_r10_aldoh_2612.json``, cycle 2612).
The missed approach is a CA on 104.8 to +1,440, then a DF to SANFI turning
left, then a hold at SANFI. +1,440 is about 500 ft above the field, too low
for an X-Plane air start (the hand-over noses the SR22 over 12-15 deg), so
every coded altitude is raised by SHIFT_FT: the CA ends at +4,940. The
lateral legs are the procedure's. The plan is written active on the CA, in
the missed approach, as the engine holds it after RESUME at the MAP.

    python plan.py OUT.json                  # write the state file
    python plan.py --check TREE/src [SHORT]  # load it into that tree's engine
        and fly the CA at 600 fpm into a capture that levels SHORT ft below
        its altitude (default 15): prints whether the leg ended
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHIFT_FT = 3500
CA_SLOT = 5


def shifted(alt):
    if not alt:
        return alt
    sign, rest = alt[0], alt[1:]
    return sign + ",".join(str(int(float(x)) + SHIFT_FT) for x in rest.split(","))


def build():
    with open(os.path.join(HERE, "..", "attexit1", "ksvh_r10_aldoh_2612.json")) as f:
        src = json.load(f)
    route = [dict(w, alt=shifted(w["alt"])) for w in src["route"]]
    rw10, ca = route[CA_SLOT - 2], route[CA_SLOT - 1]
    assert (rw10["id"], ca["pt"]) == ("RW10", "CA"), (rw10["id"], ca["pt"])
    return {
        "route": route, "segments": src["segments"], "name": "KSVH-R10-MISSED", "seq": 1,
        "aprtype": src["aprtype"], "dbcyc": "2613", "rules": 2, "altn": None,
        "mode": "LEG", "suspended": False, "obs_crs": None, "act_leg": CA_SLOT,
        "from_point": {"lat": rw10["lat"], "lon": rw10["lon"], "id": "RW10"},
        "to_point": {"lat": ca["lat"], "lon": ca["lon"], "id": ""},
        "scale_manual": None, "apr": 0, "map_suspended": False, "missed": True,
        "approach_suppressed": False, "integrity_msg_posted": True, "leg_phase": None,
        "hold_exit_requested": False, "hold_entry": None, "hold_r_nm": None, "hold_entry_nm": None,
        "turning": False, "turn_arc": None, "df_turn": None, "vlevel_held": None,
    }


def check(src_dir, short_ft):
    """Restore the plan and fly it: 1 s steps at 120 kt from about the air
    start, climbing at 600 fpm into a 10 s capture that levels ``short_ft``
    below the CA's altitude, steering onto the engine's cross-track."""
    sys.path.insert(0, os.path.abspath(src_dir))
    from fixgw.plugins.flightplan.engine import Engine
    e = Engine()
    e.restore_from_dict(build())
    target = float(e.route[CA_SLOT - 1].alt[1:]) - short_ft
    lat, lon = 35.7774, -81.0758          # about 0.5 nm before TEMKY on 103.6
    trk, gs, alt = 104.0, 120.0, 4000.0
    last = None
    for t in range(0, 900):
        out = e.update(lat, lon, gs, -7.5, True, None, 0.05, float(t), alt_ft=alt)
        key = (e.act_leg, out.get("phase"))
        if key != last or out.get("msg"):
            print(t, "leg", e.act_leg, e.route[e.act_leg - 1].id or e.route[e.act_leg - 1].pt,
                  "alt %.0f" % alt, {k: out.get(k) for k in ("state", "phase", "crs", "xtk", "msg")})
            last = key
        if e.act_leg != CA_SLOT and t > 0:
            print("the CA ended at %.0f ft (coded %s, leveling at %.0f)" % (alt, e.route[CA_SLOT - 1].alt, target))
            return 0
        alt = alt + 10.0 if alt < target - 100 else target + (alt - target) * math.exp(-0.1)
        crs_true = (out.get("crs") or trk) - 7.5
        xtk = out.get("xtk") or 0.0
        want = crs_true - max(-30.0, min(30.0, xtk * 25.0))
        d = (want - trk + 180) % 360 - 180
        trk = (trk + max(-3.0, min(3.0, d))) % 360
        step = gs / 3600.0 / 60.0
        lat += step * math.cos(math.radians(trk))
        lon += step * math.sin(math.radians(trk)) / math.cos(math.radians(lat))
    print("the CA never ended: level at %.0f ft, coded %s" % (alt, e.route[CA_SLOT - 1].alt))
    return 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        sys.exit(check(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 15.0))
    with open(sys.argv[1], "w") as f:
        json.dump(build(), f)
