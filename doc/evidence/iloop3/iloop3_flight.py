#!/usr/bin/env python3
"""ILOOP3: X-Plane's SR22 tuned from scratch by the tune sequence, then
section 8's steps flown on the sequence's gains, in one xplane-bench session,
run from the Beelink.

ILOOP2's two private gateways (``../iloop2/gateway.sh``): ``attitude``
(xplane_inner, netfix 3491) and ``core`` (no inner loop in the gateway,
netfix 3492). The attitude side is the pilot's hands here, not a comparison:

1. **Trim.** The attitude side engages (LVL, then ALT for ``TRIM_S`` and
   until the speed settles), so that X-Plane's electric trim runs with its
   servos (XPB-036).
2. **Tune.** ``python -m fixgw.ilbox --tune`` takes the airplane from X-Plane's
   servos (it turns them off; the attitude side lets go by itself) and flies
   the sequence through X-Plane's servo entry, from no gains, and writes its record
   (``tune.json``). Its speeds are the SR22's: Vy 101 KIAS, the core's
   lowest 90 (1.3 Vs1) and Vno 177.
3. **Catch.** Once the record is written the box holds the airplane at Vy
   on the sequence's gains (``--hold``) until X-Plane's servos come on: the
   attitude side takes it (LVL), so it is never left with no one flying it.
   The attitude side holds ALT while the box starts on the record
   (``--params``) beside the core side's gateway, and the core side's LVL
   takes the airplane from it with no gap (``CoreSide``).
4. **The steps** on the core side, the box flying the sequence's gains:
   ILOOP2's (``../iloop2/iloop2_flight.py``): LVL, ALT 20 s, VS -1,000 and
   its capture from above, ALT 60 s, VS -500 and its capture, VS +500 and its
   capture from below, HDG +60, -90, +90, ALT 20 s, DISC.

Truth is one RREF socket at 20 Hz (``attprobe.Sim``), each row tagged with
its step; each side's bus goes to its own ``fix.jsonl`` at 5 Hz.

    python iloop3_flight.py --out DIR --src TREE/src [--xp HOST] [--short]

READY once the attitude side offers AP with X-Plane's data fresh; then it
waits for DIR/GO (the session released), flies, and writes DONE. DIR/STOP
ends it early. The throttle as in ILOOP2: the pilot's axis when it reads
0.55 to 0.62 at GO, otherwise held at 0.70. ``--short`` is a rehearsal's:
the core side flies LVL, ALT 5 s and DISC only.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "iloop2"))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
import iloop2_flight                                    # noqa: E402
from attx1_flight import Abort                          # noqa: E402
from iloop2_flight import AXIS_OK, THROTTLE, Side, connect, hand_on_throttle  # noqa: E402

TRIM_S = 40.0               # ALT on X-Plane's servos: its electric trim runs,
TRIM_MAX_S = 180.0          # and on until the speed has settled (the tune's reference),
STEADY_S, STEADY_KT = 15.0, 1.5     # under 1.5 kt in 15 s, or this long at most
SPEEDS = ("--vy", "101", "--v-low", "90", "--v-fast", "177")   # SR22 POH, KIAS
TUNE_LIMIT_S = 600.0
HOLD_S = 60.0               # the box holds after the sequence until X-Plane's servos take it
BOX_READY_S = 60.0
PORTS = iloop2_flight.PORTS


def trim(a, tries=3):
    """The attitude side holds the airplane level on X-Plane's servos for
    ``TRIM_S`` without a break, so X-Plane's electric trim runs, and on until
    the speed has settled at the power held, and stays engaged: the tune
    takes the airplane from it with no gap, as the core side does. An LVL
    pressed at the air start's hand-over can be released "Air data lost" a
    few seconds in (AIRLAG1): then it is pressed again, on an
    airplane by then flying steadier."""
    for n in range(1, tries + 1):
        a.lvl()
        if a.bus.get("APVERT") != "ALT":
            a.press("ALT")
        t0, held, ias = time.time(), True, []
        while True:
            v = a.v()
            if a.bus.get("APENG") != "True":
                held = False
                break
            now = time.time()
            ias.append((now, v.get("ias", 0.0)))
            ias = [x for x in ias if now - x[0] <= STEADY_S]
            steady = now - t0 >= STEADY_S and abs(ias[-1][1] - ias[0][1]) < STEADY_KT
            if now - t0 >= TRIM_S and (steady or now - t0 >= TRIM_MAX_S):
                break
            time.sleep(0.2)
        a.record("trim", attempt=n, held=held, apmsg=a.bus.get("APMSG"),
                 held_s=round(time.time() - t0, 1), ias_steady=held and steady)
        if held:
            return n            # still engaged: the tune takes the airplane from it
        a.log("trim: let go (%s); again" % a.bus.get("APMSG"))
    raise Abort("the attitude side could not hold the airplane for %.0f s" % TRIM_S)


class CoreSide(Side):
    """The core side, which takes the airplane from the attitude side with no
    gap: its LVL engages the box while X-Plane's servos still fly, the box
    turns them off as it takes the servo entry, and the attitude side lets go
    by itself ("X-Plane autopilot disconnected"), or is disconnected here.
    Engaged on an airplane flown steadily, the guidance computer's air-data
    check starts clean: one engaged in a transient trips on the indicator's
    lag (AIRLAG1, maos-workspace BACKLOG)."""

    handing = None              # the attitude side, until the hand-over is done

    def lvl(self):
        super().lvl()
        a, self.handing = self.handing, None
        if a is not None:
            a.record("handed_over", apeng=a.bus.get("APENG"), apmsg=a.bus.get("APMSG"))
            if a.bus.get("APENG") == "True":
                a.press("DISC")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--home", required=True, help="the core side's home (box.log, box.pid, ilcore)")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--short", action="store_true")
    a = ap.parse_args()
    out, home, src = (os.path.abspath(p) for p in (a.out, a.home, a.src))
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, src)
    from fixgw import netfix
    env = dict(os.environ, PYTHONPATH=src, ILCORE_CACHE=os.path.join(home, "ilcore"))
    box_cmd = [a.python, "-m", "fixgw.ilbox", "--xplane", a.xp, "--xplane-port", str(a.xp_port)]

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    def stopped():
        return os.path.exists(os.path.join(out, "STOP"))

    stop = threading.Event()
    fixes = {}
    for name, side, port in PORTS:
        fixes[name] = connect(netfix, port)
        if fixes[name] is None:
            mark("FAILED", "no netfix for the %s side on 127.0.0.1:%d" % (side, port))
            return 1
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    (na, sa, _pa), (nb, sb, _pb) = PORTS
    A = Side(sim, fixes[na], os.path.join(out, sa), na)
    B = CoreSide(sim, fixes[nb], os.path.join(out, sb), nb)
    for s in (A, B):
        threading.Thread(target=s.poll_bus, daemon=True).start()

    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and "AP" in (A.bus.get("APCAPS") or "").split(","):
            mark("READY", json.dumps({"A": {"apcaps": A.bus.get("APCAPS"), "ilcaps": A.bus.get("ILCAPS")},
                                      "paused": v.get("paused")}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no READY in 600 s: %s" % json.dumps(A.state()))
        return 1
    while not os.path.exists(os.path.join(out, "GO")):
        if stopped():
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    thr0 = sim.get().get("thr", 0.0)
    held = not AXIS_OK[0] <= thr0 <= AXIS_OK[1]
    hand = threading.Event()
    thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
    if held:
        thr.start()
    A.log("GO", "throttle axis %.3f: %s" % (thr0, "held at %.3f" % THROTTLE if held else "the pilot's"))
    result = {"throttle_axis": round(thr0, 3), "held": held}
    box = None
    try:
        # 1. Trim, on X-Plane's servos.
        A.preflight()
        result["trim_attempts"] = trim(A)
        # 2. Tune, from no gains, through X-Plane's servo entry.
        A.tag("tune")
        A.log("tune: starting")
        rec_path = os.path.join(out, "tune.json")
        with open(os.path.join(out, "tune.log"), "w") as log:
            tune = subprocess.Popen(box_cmd + ["--tune", rec_path, *SPEEDS, "--hold", str(HOLD_S)],
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
            with open(os.path.join(home, "tune.pid"), "w") as f:
                f.write("%d\n" % tune.pid)
            # The box turns X-Plane's servos off as it takes the servo entry,
            # and the attitude side lets go by itself.
            if A.wait(lambda: A.bus.get("APENG") != "True", 10.0, "the attitude side let go") is None:
                A.press("DISC")
            A.record("trimmed", apmsg=A.bus.get("APMSG"))
            # The record comes first; the box then holds the airplane until
            # X-Plane's servos take it (the catch below), or exits if it stopped.
            deadline = time.time() + TUNE_LIMIT_S
            while tune.poll() is None and not os.path.exists(rec_path):
                if stopped() or time.time() > deadline:
                    tune.terminate()
                    tune.wait(10)
                    break
                time.sleep(0.2)
            rec = json.load(open(rec_path)) if os.path.exists(rec_path) else {"status": "none"}
            # 3. Catch: X-Plane's servos take it from the box's hold.
            A.tag("catch")
            A.lvl()
            try:
                tune.wait(15)
            except subprocess.TimeoutExpired:
                tune.terminate()
                tune.wait(10)
        rec = json.load(open(rec_path)) if os.path.exists(rec_path) else rec
        result["tune"] = {k: rec.get(k) for k in ("status", "why", "seconds", "params", "fit_seconds",
                                                  "hand_over")}
        A.record("tune", exit=tune.returncode, **result["tune"])
        if rec.get("status") != "done":
            A.alt_hold(10.0)
            A.disconnect("disc", "DISC")
            raise Abort("the tune stopped short: %s" % rec.get("why"))
        A.press("ALT")
        box = subprocess.Popen(box_cmd + ["--gateway", "127.0.0.1:3492", "--params", rec_path], env=env,
                               stdout=open(os.path.join(home, "box.log"), "w"), stderr=subprocess.STDOUT)
        with open(os.path.join(home, "box.pid"), "w") as f:
            f.write("%d\n" % box.pid)
        if A.wait(lambda: "AP" in (B.bus.get("APCAPS") or "").split(",")
                  and "PATT" in (B.bus.get("ILCAPS") or ""), BOX_READY_S, "the box on the core side") is None:
            raise Abort("the box did not come up: %s" % B.state())
        # 4. The steps, on the sequence's gains: B's LVL takes the airplane from A.
        B.handing = A
        B.preflight()
        result["core"] = B.fly(a.short)
    except Abort as e:
        result["abort"] = str(e)
        A.log("abort", e)
    except Exception as e:
        result["error"] = "%s: %s" % (type(e).__name__, e)
        A.log("error", result["error"])
    finally:
        for s in (A, B):
            try:
                if s.bus.get("APENG") == "True":
                    s.press("DISC")
            except Exception:
                pass
        time.sleep(2.0)
        if box is not None and box.poll() is None:
            box.terminate()             # it lets go as it stops
            try:
                box.wait(10)
            except subprocess.TimeoutExpired:
                box.kill()
        for s in (A, B):
            s.stop.set()
        hand.set()
        if held:
            thr.join(3.0)
            A.log("throttle handed back")
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
