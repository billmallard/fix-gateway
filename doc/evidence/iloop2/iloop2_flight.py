#!/usr/bin/env python3
"""ILOOP2: the same steps on X-Plane's own servos and then on our own inner
loop, in one xplane-bench session, run from the Beelink.

Two private gateways of this tree run beside the bench's own fixgw
(``gateway.sh``): ``attitude`` (xplane_inner, netfix 3491) and ``core`` (no
inner loop in the gateway; the box, ``box.sh``, over netfix 3492). This script
talks to both, as the panel does, with ATTX1's ``Flight`` steps
(``../attx1/attx1_flight.py``): APCMD, ALTSEL, VSSEL and HEADBUG. It flies
the steps on the attitude side, disconnects it, engages the core side at once,
and flies the same steps again. Truth is one RREF socket at 20 Hz
(``attprobe.Sim``), each row tagged ``A:<step>`` or ``B:<step>``; each side's
bus goes to its own ``fix.jsonl`` at 5 Hz.

The steps, on each side (doc/own_inner_loop.md section 8; ILOOP2's
definition of done): LVL, ALT for 20 s; VS -1,000 for 1,000 ft and its
capture from above; ALT for 60 s, then VS -500 for 500 ft (the descent after
60 s level, THR0's failure) and its capture from above; VS +500 for 1,000 ft
and its capture from below; three HDG turns, +60, -90 and +90 deg; ALT for
20 s; DISC. Net, each side loses 500 ft, so the core side flies about 500 ft
lower.

    python iloop2_flight.py --out DIR --src TREE/src [--xp HOST] [--short]

It writes READY once both gateways offer AP with X-Plane's data fresh,
waits for DIR/GO (the session released), flies, and writes DONE. DIR/STOP
ends it early. The throttle is the pilot's hardware axis when it reads 0.55
to 0.62 at GO, where ATTX1 flew it; otherwise it is held at 0.70 under
override_throttles, the mixture left alone, and handed back at the end. The
axis has read idle (AER-9147) and full (session s1, 207 KIAS in VS -1,000). ``--short`` is a rehearsal's:
LVL, ALT 5 s and DISC on each side.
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
from attx1_flight import Abort, Flight                  # noqa: E402

attx1_flight.KEYS = attx1_flight.KEYS + ("ILPCMD", "ILRCMD", "ILPEFF", "APTRIM", "ILAPITCH",
                                         "ILAROLL")

THROTTLE = 0.70             # held: 0.586 held gave about 125 KIAS level (s2), 0.586 on the axis 150-160
AXIS_OK = (0.55, 0.62)      # the axis where ATTX1 flew it; else the throttle is held
OV_THR = "sim/operation/override/override_throttles"
PORTS = (("A", "attitude", 3491), ("B", "core", 3492))


class Side(Flight):
    """ATTX1's steps on one gateway; its steps tagged with the side."""

    def __init__(self, sim, fix, outdir, name):
        os.makedirs(outdir, exist_ok=True)
        super().__init__(sim, fix, outdir)
        self.name = name

    def tag(self, step, **kw):
        super().tag("%s:%s" % (self.name, step), **kw)

    def disconnect(self, step, verb):
        """The attitude side lets go of X-Plane's servos and flight director
        (ATTX1's check); the core side lets go of the servo entry."""
        if self.name == "A":
            return super().disconnect(step, verb)
        self.tag(step)
        self.press(verb)
        off = self.wait(lambda: self.bus.get("APENG") == "False", 5.0, "disengaged")
        cleared = self.wait(lambda: self.v().get("ov_ap", 1) < 0.5, 5.0, "override_autopilot cleared")
        self.hold(2.0)
        self.record(step, verb=verb, disengaged_after_s=off, sim_released_after_s=cleared)

    def alt_hold(self, secs=30.0):
        """ATTX1's ALT step, without pressing ALT while ALT is active: a press
        of the active mode cancels it to the engage default, VS 0 (session
        s1 lost its -500 and +500 steps to that)."""
        if self.bus.get("APVERT") != "ALT":
            return super().alt_hold(secs)
        self.tag("alt")
        ref = self.v().get("alt", 0)
        lo = hi = ref
        end = time.time() + secs
        while time.time() < end:
            a = self.v().get("alt", ref)
            lo, hi = min(lo, a), max(hi, a)
            time.sleep(0.1)
        self.record("alt", taken_after_s=0.0, at_press_ft=round(ref), low_ft=round(lo), high_ft=round(hi),
                    altref=self.bus.get("APALTREF"))

    def steps(self, short=False):
        self.lvl()
        if short:
            self.alt_hold(5.0)
            return
        self.alt_hold(20.0)
        self.vs_capture("descend_1000", -1000, -1000)
        self.alt_hold(60.0)
        self.vs_capture("descend_500_after_level", -500, -500)
        self.vs_capture("climb_500", +1000, +500, limit_s=240.0)
        self.hdg("turn_right_60", +60)
        self.hdg("turn_left_90", -90)
        self.hdg("turn_right_90", +90)
        self.alt_hold(20.0)

    def fly(self, short=False):
        """The steps, then DISC. True when it got to the end."""
        try:
            self.steps(short)
            self.disconnect("disc", "DISC")
            self.record("end", result="FINISHED")
            return True
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        try:
            if self.bus.get("APENG") == "True":
                self.press("DISC")
        except Exception:
            pass
        return False


def hand_on_throttle(sim, stop):
    while not stop.is_set():
        sim.dref(OV_THR, 1)
        sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        stop.wait(1.0)
    for _ in range(3):
        sim.dref(OV_THR, 0)
        time.sleep(0.2)


def connect(netfix, port, tries=90):
    for _ in range(tries):
        try:
            fix = netfix.Client("127.0.0.1", port)
            if fix.connect():
                return fix
        except Exception:
            pass
        time.sleep(1.0)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--short", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.abspath(a.src))
    from fixgw import netfix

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
    sides = [Side(sim, fixes[name], os.path.join(out, side), name) for name, side, _p in PORTS]
    for s in sides:
        threading.Thread(target=s.poll_bus, daemon=True).start()

    # READY: X-Plane answers (paused in the hold) and both gateways offer AP.
    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and all("AP" in (s.bus.get("APCAPS") or "").split(",") for s in sides):
            mark("READY", json.dumps({s.name: {"apcaps": s.bus.get("APCAPS"), "ilcaps": s.bus.get("ILCAPS")}
                                      for s in sides} | {"paused": v.get("paused")}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no READY in 600 s: %s" % json.dumps({s.name: s.state() for s in sides}))
        return 1
    for s in sides:
        s.log("READY", s.name, s.bus.get("APCAPS"), s.bus.get("ILCAPS"))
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
    for s in sides:
        s.log("GO", "throttle axis %.3f: %s" % (thr0, "held at %.3f" % THROTTLE if held else "the pilot's"))
    results = {}
    try:
        for s in sides:
            if stopped():
                break
            s.preflight()
            results[s.name] = s.fly(a.short)
            if stopped():
                break
    except Abort as e:
        results["abort"] = str(e)
    finally:
        for s in sides:
            s.stop.set()
        hand.set()
        if held:
            thr.join(3.0)
            sides[0].log("throttle handed back (%s 0)" % OV_THR)
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps({"finished": results, "throttle_axis": round(thr0, 3), "held": held}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
