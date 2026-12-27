#!/usr/bin/env python3
"""ATTKEYS1: ATTX1's flight again (doc/evidence/attx1/attx1_flight.py, its
``Flight`` steps unchanged), with the attitude command on ILPCMD and ILRCMD,
run from the Beelink. ATTLAW1's runner (``../attlaw1/attlaw1_flight.py``) with
two changes:

- the bus log adds ILPCMD and ILRCMD, the command as the guidance computer
  wrote it, beside ILPITCH and ILROLL, the command as X-Plane's inner loop
  flew it;
- with ``--hold-throttle``, the throttle is held at ATTX1's 0.586 under
  override_throttles, once a second, and handed back at the end, for when the
  X-Plane machine's hardware axis sits at idle (AER-9147 s1, XPSYNC2's kit).
  k1 flew with it and ran about 30 kt slower than ATTX1 at the same throttle
  ratio: it also sets the mixture full rich, at 8,000 ft. ATTX1 and ATTLAW1
  flew on the hardware axis, so k2 does too.

    python attkeys1_flight.py --out DIR --src TREE/src [--hold-throttle] [--xp HOST]

It writes READY once the gateway offers AP with X-Plane's data fresh, waits
for DIR/GO (the session released), waits for the sim to run, flies the steps,
and writes DONE. DIR/STOP ends it early.
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
from attx1_flight import Flight                         # noqa: E402

attx1_flight.KEYS = attx1_flight.KEYS + ("ILPCMD", "ILRCMD")

THROTTLE = 0.586
OV_THR = "sim/operation/override/override_throttles"


def hand_on_throttle(sim, stop):
    while not stop.is_set():
        sim.dref(OV_THR, 1)
        sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
        stop.wait(1.0)
    for _ in range(3):
        sim.dref(OV_THR, 0)
        time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3491)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--hold-throttle", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.abspath(a.src))
    from fixgw import netfix

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    stop = threading.Event()
    fix = None
    for _ in range(90):                 # netfix may listen after the unit is up
        try:
            fix = netfix.Client("127.0.0.1", a.netfix_port)
            fix.connect()
            break
        except Exception:
            fix = None
            time.sleep(1.0)
    if fix is None:
        mark("FAILED", "no netfix on 127.0.0.1:%d" % a.netfix_port)
        return 1
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    flight = Flight(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    # READY: X-Plane answers (paused in the hold) and the gateway offers AP.
    t0 = time.time()
    while time.time() - t0 < 600:
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and "AP" in (flight.bus.get("APCAPS") or "").split(","):
            mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"),
                                      "ilcaps": flight.bus.get("ILCAPS"),
                                      "paused": v.get("paused")}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no READY in 600 s: %s" % json.dumps(flight.state()))
        return 1
    flight.log("READY", flight.bus.get("APCAPS"), flight.bus.get("ILCAPS"))
    while not os.path.exists(os.path.join(out, "GO")):
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    flight.log("GO", "throttle held" if a.hold_throttle else "hardware throttle")
    hand = threading.Event()
    thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
    if a.hold_throttle:
        thr.start()
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    try:
        flight.run()
    finally:
        flight.stop.set()
        hand.set()
        if a.hold_throttle:
            thr.join(3.0)
            flight.log("throttle handed back (%s 0)" % OV_THR)
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(flight.results[-1] if flight.results else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
