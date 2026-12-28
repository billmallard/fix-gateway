#!/usr/bin/env python3
"""ILOOP2: the SR22's minimum-drag speed, from a fixed-power glide sweep in
X-Plane (doc/own_inner_loop.md section 3, AERO 5: FGCSPD's floor in VS, ALT
and the capture must be no lower than it).

At idle, held under override_throttles, X-Plane's own servos fly a series of
fixed pitch attitudes through the flight director entry (XPB-034), wings
level. At each, once the speed has settled, the glide's IAS, TAS and
geometric vertical speed are averaged. The minimum-drag speed is the IAS of
the flattest glide (the least |vertical speed| / TAS): a parabola is fitted
to the glide angle against IAS, and its vertex is the answer. The power is
fixed (idle), so this is the speed of least drag at that power, which is
what pitch-only path control needs above it.

    python glide.py --out DIR [--xp HOST] [--pitches 0,0.5,-1]

It writes READY once X-Plane answers, waits for DIR/GO (the session
released), flies, and writes DONE with the result. DIR/STOP ends it early.
"""
import argparse
import json
import math
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402

OV = "sim/operation/override/"
FD_P = "sim/cockpit/autopilot/flight_director_pitch"
FD_R = "sim/cockpit/autopilot/flight_director_roll"
OV_THR = OV + "override_throttles"
FPM = 196.850394
KT = 1.943844
PITCHES = (-1.0, -2.5, -4.0, -5.5, -7.0)   # deg, flown in this order
SETTLE_S, AVERAGE_S = 35.0, 15.0
LOW_FT = 5600.0                             # the area's terrain is below 4,700 ft


def fit_vertex(xs, ys):
    """The vertex of the least-squares parabola through (xs, ys)."""
    n = len(xs)
    sx = [sum(x ** k for x in xs) for k in range(5)]
    sy = [sum(y * x ** k for x, y in zip(xs, ys)) for k in range(3)]
    m = [[sx[i + j] for j in range(3)] for i in range(3)]
    # Solve m a = sy (3x3, Cramer).

    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    coef = []
    for k in range(3):
        mk = [row[:] for row in m]
        for i in range(3):
            mk[i][k] = sy[i]
        coef.append(det(mk) / d)
    c, b, a = coef
    _ = n
    return (-b / (2 * a)) if a > 0 else None, (a, b, c)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--pitches", default=",".join(str(p) for p in PITCHES),
                    help="deg, flown in this order (the bench's 78 kt guard ends a session)")
    a = ap.parse_args()
    pitches = [float(x) for x in a.pitches.split(",")]
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    def log(*x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        print(line, flush=True)
        with open(os.path.join(out, "glide.log"), "a") as f:
            f.write(line + "\n")

    stop = threading.Event()
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < 600:
        v = sim.get()
        if v and sim.age() < 2.0:
            mark("READY", json.dumps({"paused": v.get("paused"), "alt": v.get("alt")}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no X-Plane in 600 s")
        return 1
    while not os.path.exists(os.path.join(out, "GO")):
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    end = time.time() + 60                  # the release unpauses the sim a moment after GO
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5:
            break
        time.sleep(0.1)
    points, why = [], "finished"
    hand = threading.Event()

    def hold(pitch):
        while not hand.is_set():
            sim.dref(OV_THR, 1)
            sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", 0.0)
            sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", 0.0)
            sim.dref(OV + "override_flightdir", 1)
            sim.dref(FD_P, pitch[0])
            sim.dref(FD_R, 0.0)
            v = sim.get()
            if v.get("servos", 0) < 0.5:
                sim.cmnd("sim/autopilot/servos_on")
            hand.wait(0.1)
    pitch = [pitches[0]]
    th = threading.Thread(target=hold, args=(pitch,), daemon=True)
    th.start()
    try:
        for p in pitches:
            pitch[0] = p
            with sim.lock:
                sim.tag = {"step": "glide", "pitch_cmd": p}
            log("pitch", p)
            end = time.time() + SETTLE_S + AVERAGE_S
            rows = []
            while time.time() < end:
                v = sim.get()
                if sim.age() > 3.0 or v.get("paused", 0) > 0.5:
                    raise RuntimeError("X-Plane stopped or paused")
                if v.get("alt", 1e9) < LOW_FT:
                    raise RuntimeError("below %d ft" % LOW_FT)
                if time.time() > end - AVERAGE_S:
                    rows.append(v)
                time.sleep(0.05)
            ias = sum(r["ias"] for r in rows) / len(rows)
            tas = sum(r["tas_ms"] for r in rows) / len(rows)
            vy = sum(r["vy_ms"] for r in rows) / len(rows)
            pt = {"pitch_cmd": p, "pitch": round(sum(r["pitch"] for r in rows) / len(rows), 2),
                  "ias": round(ias, 1), "tas_kt": round(tas * KT, 1), "vs_fpm": round(vy * FPM),
                  "gamma_deg": round(math.degrees(math.asin(vy / tas)), 3),
                  "ias_spread": round(max(r["ias"] for r in rows) - min(r["ias"] for r in rows), 1),
                  "thr": round(rows[-1].get("thr", -1), 3), "alt": round(rows[-1]["alt"])}
            points.append(pt)
            log("point", json.dumps(pt))
    except Exception as e:
        why = "%s: %s" % (type(e).__name__, e)
        log("ended:", why)
    finally:
        hand.set()
        th.join(2.0)
        for _ in range(3):
            sim.dref(OV + "override_flightdir", 0)
            sim.dref(OV_THR, 0)
            time.sleep(0.2)
        sim.cmnd("sim/autopilot/servos_fdir_off")
        stop.set()
    result = {"points": points, "ended": why}
    if len(points) >= 3:
        vertex, coef = fit_vertex([p["ias"] for p in points], [abs(p["gamma_deg"]) for p in points])
        result["min_drag_kias"] = None if vertex is None else round(vertex, 1)
        result["fit"] = [round(c, 6) for c in coef]
        flattest = min(points, key=lambda p: abs(p["gamma_deg"]))
        result["flattest_point"] = flattest
    mark("DONE", json.dumps(result))
    log("DONE", json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
