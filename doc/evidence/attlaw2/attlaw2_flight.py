#!/usr/bin/env python3
"""ATTLAW2 (AER-9183): LVL from 45 deg of bank, nose low, on X-Plane's SR22,
through the guidance computer's flight-path law and X-Plane's inner loop
(xplane_inner), run from the Beelink beside a private gateway. ATTKEYS1's
runner (``../attkeys1/attkeys1_flight.py``), with ATTX1's ``Flight`` for the
bus, the presses and the records, and these steps:

  preflight  AP offered.
  lvl0       LVL from the release, as ATTX1's first step: level, then 8 s.
  disc0      DISC: X-Plane's servos off and the override cleared.
  bank       this script rolls the SR22 to 45 deg on the yoke
             (override_joystick, X-Plane's servos off) and leaves the
             elevator where it is, so the nose drops as in a spiral's entry,
             until the bank reads 44 deg or more, the pitch -3 deg or less and
             the descent 1,000 fpm or more (at most 25 s).
  lvl45      it lets go of the yoke and presses LVL in the same pass; then
             level (|VS| under 150 fpm, bank under 3 deg), then 10 s.
  disc       DISC.

Truth is this script's own RREF socket at 20 Hz (``attprobe.Sim``), with
X-Plane's normal load factor added (``g_nrml``), each row tagged with the
step; the bus is logged at 5 Hz with ILPCMD and ILRCMD.

    python attlaw2_flight.py --out DIR --src TREE/src [--xp HOST]

It writes READY once the gateway offers AP with X-Plane's data fresh, waits
for DIR/GO (the session released), waits for the sim to run, flies the steps,
and writes DONE. DIR/STOP ends it early. Every override this script sets is
written back to 0 on any exit.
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

attx1_flight.KEYS = attx1_flight.KEYS + ("ILPCMD", "ILRCMD")
attprobe.DREFS.append(("g_nrml", "sim/flightmodel/forces/g_nrml"))
attprobe.NAMES.append("g_nrml")

OV_JOY = "sim/operation/override/override_joystick"
YOKE_P = "sim/joystick/yoke_pitch_ratio"
YOKE_R = "sim/joystick/yoke_roll_ratio"
BANK_DEG = 45.0
ROLL_K = 0.015          # yoke per deg of bank error
ROLL_D = 0.01           # yoke per deg/s of roll rate
ROLL_MOST = 0.3         # the most yoke the roll loop uses
IAS_MOST = 180.0        # the set-up ends here, whatever the bank


class Lvl45(Flight):

    def yoke(self, on, roll=0.0, pitch=0.0):
        self.sim.dref(OV_JOY, 1 if on else 0)
        if on:
            self.sim.dref(YOKE_R, roll)
            self.sim.dref(YOKE_P, pitch)

    def let_go(self):
        for _ in range(3):
            self.sim.dref(YOKE_R, 0.0)
            self.sim.dref(OV_JOY, 0)
            time.sleep(0.05)

    def bank(self):
        """The set-up: X-Plane's servos off, the bank held at 45 deg on the
        yoke, the elevator left alone."""
        self.tag("bank")
        t0 = time.time()
        reached = None
        v = self.v()
        pitch = v.get("yoke_p", 0.0)    # the elevator where the hand-over left it
        while time.time() - t0 < 25.0:
            v = self.v()
            roll, p = v.get("roll", 0.0), v.get("p", 0.0)
            cmd = max(-ROLL_MOST, min(ROLL_MOST, ROLL_K * (BANK_DEG - roll) - ROLL_D * p))
            self.yoke(True, cmd, pitch)
            if roll >= BANK_DEG - 1.0 and v.get("pitch", 0.0) <= -3.0 and self.vs(v) <= -1000.0:
                reached = round(time.time() - t0, 1)
                break
            if v.get("ias", 0.0) > IAS_MOST:
                break
            time.sleep(0.05)
        self.record("bank", reached_after_s=reached, g=round(v.get("g_nrml", -99), 2))
        return reached

    def lvl45(self):
        """Let go and press LVL in the same pass."""
        v0 = self.v()
        self.let_go()
        self.press("LVL")
        self.tag("lvl45")
        took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by LVL")
        if took is None:
            raise Abort("LVL did not engage: %s" % self.state())
        level = self.wait(lambda: abs(self.vs()) < 150 and abs(self.v().get("roll", 99)) < 3, 60.0, "level")
        self.hold(10.0)
        self.record("lvl45", engaged_after_s=took, level_after_s=level,
                    from_pitch=round(v0.get("pitch", 0), 1), from_roll=round(v0.get("roll", 0), 1),
                    from_vs=round(self.vs(v0)), from_ias=round(v0.get("ias", 0), 1),
                    from_alt=round(v0.get("alt", 0)), from_g=round(v0.get("g_nrml", -99), 2))

    def run(self):
        try:
            self.preflight()
            self.lvl()
            self.disconnect("disc0", "DISC")
            if self.bank() is None:
                raise Abort("the set-up did not reach 45 deg nose low: %s" % json.dumps(
                    {k: round(self.v().get(k, -99), 1) for k in ("roll", "pitch", "ias")}))
            self.lvl45()
            self.disconnect("disc", "DISC")
            self.record("end", result="FINISHED")
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        finally:
            try:
                self.let_go()
                if self.bus.get("APENG") == "True":
                    self.press("DISC")
            except Exception:
                pass
            self.tag("after")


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
    flight = Lvl45(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    t0 = time.time()
    while time.time() - t0 < 600:
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and "AP" in (flight.bus.get("APCAPS") or "").split(","):
            mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"),
                                      "ilcaps": flight.bus.get("ILCAPS"),
                                      "paused": v.get("paused"), "thr": v.get("thr")}))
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
