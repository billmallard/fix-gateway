#!/usr/bin/env python3
"""ATTLAW1: ATTX1's flight again (doc/evidence/attx1/attx1_flight.py, its
``Flight`` steps unchanged), on this branch's vertical law, run from the
Beelink.

ATTX1 ran the gateway and the xplane-bench session on the X-Plane machine.
Here the session is an external-controller session on the bench service
(orchestrate.sh, from the agent container), and this script and the gateway
(gateway.sh) run on the Beelink, talking to X-Plane across the bench LAN. The
steps, the truth reader (attprobe.Sim, its own RREF socket at 20 Hz) and the
bus log are ATTX1's.

    python attlaw1_flight.py --out DIR [--xp HOST] [--netfix-port N]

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
from attx1_flight import Flight                         # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3491)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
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
    flight.log("READY", flight.bus.get("APCAPS"))
    while not os.path.exists(os.path.join(out, "GO")):
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    flight.log("GO")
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
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(flight.results[-1] if flight.results else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
