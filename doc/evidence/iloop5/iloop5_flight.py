#!/usr/bin/env python3
"""ILOOP5 (fix-gateway#761): IAS on our pitch loop, flown on X-Plane's SR22
by the guidance computer through the X-Plane inner loop, commanded only as
the panel commands it: APCMD, ALTSEL and IASSEL over netfix.

    python iloop5_flight.py --out DIR --src SRC [--xp HOST]

VSLIM1's pattern (../vslim1/vslim1_flight.py, whose settle it uses): a
private gateway on the Beelink (gateway.sh), an external-controller session
released by orchestrate.sh, truth from this script's own RREF socket at 20
Hz (../attx1/attprobe.Sim), the bus at 5 Hz. It writes READY once the
gateway offers AP with X-Plane's data fresh, waits for DIR/GO (the session
released), then:

  ap      the yoke held 10 s (AIRLAG1), let go, AP pressed: ROL and VS at
          the current rate. ALTSEL set far above, so ALT is armed and IAS
          never descends.
  hold    IASSEL 110 (120 in f3), IAS pressed: 45 s to settle, 30 s judged.
  up      10 kt more: 30 s, then 30 s judged.
  down    10 kt less: 30 s, then 30 s judged.
  climb   the throttle to full, IASSEL 110: 30 s, then 60 s judged.
  cut     the throttle back to 0.60, still IAS 110: 60 s, its lowest
          speed recorded (AERO's case (a), from f5).
  disc    ALT, the throttle back, DISC.

"Judged" is the most X-Plane's indicated airspeed is off IASSEL over the
window, with the bus's IAS beside it. The throttle is held by DREF every
second (the workstation's hardware axis otherwise sets it), the mixture left
alone (a full-rich hold at 8,000 ft cost about 30 kt: AER-9145). It writes
DONE at the end; DIR/STOP ends it early.
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
sys.path.insert(0, os.path.join(HERE, "..", "vslim1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
import vslim1_flight                                    # noqa: E402
from attx1_flight import Abort                          # noqa: E402

THROTTLE = 0.70         # held: 140-167 KIAS through ILOOP2's steps (AER-9184)
FULL = 1.0
# f3 flew 120, 130, 120: at 0.70 the SR22 levels near 127 kt, and with ALT SEL
# above IAS never descends (by design), so 130 held level at 126. From f4 the
# steps are 110, 120, 110, each a climb at this power.
HOLD_KT = int(os.environ.get("ILOOP5_HOLD_KT", 110))
UP_KT = HOLD_KT + 10
CLIMB_KT = 110
FIRST_SETTLE_S = 45.0
SETTLE_S = 30.0         # the done-when: within 2 kt after 30 s
JUDGE_S = 30.0
CLIMB_JUDGE_S = 60.0
CUT = 0.60              # AERO's case (a): the throttle after the climb
CUT_S = 60.0
ABOVE_FT = 6000         # ALTSEL this far above the start: armed, never reached
IAS_LOW = 95.0          # the bench's guard is 78 KIAS: give up before it

attx1_flight.KEYS = tuple(dict.fromkeys(attx1_flight.KEYS + ("GS", "IASSEL", "APSPD")))


class IasFlight(vslim1_flight.LimitFlight):
    def __init__(self, sim, fix, outdir):
        super().__init__(sim, fix, outdir, glass=None)
        self.thr = THROTTLE

    def throttle_loop(self):
        """The throttle once a second, as a pilot holds it; not the mixture."""
        self.hand.wait()
        s = self.sim
        while not self.stop.is_set():
            s.dref("sim/operation/override/override_throttles", 1)
            s.dref("sim/flightmodel/engine/ENGN_thro_use[0]", self.thr)
            s.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", self.thr)
            self.stop.wait(1.0)
        for _ in range(3):
            s.dref("sim/operation/override/override_throttles", 0)
            time.sleep(0.2)

    def coupled(self):
        """The autopilot flying ours: engaged, X-Plane's servos on and the
        flight director override set (AER-9147: never judge a step without)."""
        v = self.v()
        return (self.bus.get("APENG") == "True" and v.get("servos", 0) > 0.5
                and v.get("ov_fd", 0) > 0.5)

    def fly(self, step, kt, settle_s, judge_s):
        """IASSEL ``kt``; ``settle_s`` flown, then ``judge_s`` judged."""
        self.tag(step, iassel=kt)
        self.set("IASSEL", kt)
        if self.bus.get("APVERT") != "IAS":
            time.sleep(0.5)
            self.press("IAS")
            took = self.wait(lambda: self.bus.get("APVERT") == "IAS", 5.0, "IAS taken")
            if took is None:
                raise Abort("IAS not taken: %s" % self.state())
        rows = []
        t0 = time.time()
        while time.time() - t0 < settle_s + judge_s:
            v = self.v()
            b = self.bus
            t = round(time.time() - t0, 1)
            rows.append({"t": t, "judged": t >= settle_s, "ias": round(v.get("ias", 0), 2),
                         "IAS": b.get("IAS"), "IASSEL": b.get("IASSEL"), "ILVERT": b.get("ILVERT"),
                         "APVERT": b.get("APVERT"), "APMSG": b.get("APMSG"), "APSPD": b.get("APSPD"),
                         "vs": round(self.vs(v)), "VS": b.get("VS"), "pitch": round(v.get("pitch", 0), 2),
                         "alt": round(v.get("alt", 0)), "thr": round(v.get("thr", -1), 3),
                         "coupled": self.coupled()})
            if b.get("APENG") != "True":
                raise Abort("disengaged in %s: %s" % (step, self.state()))
            if b.get("APVERT") != "IAS":
                raise Abort("IAS left in %s: %s" % (step, self.state()))
            if v.get("ias", 999) < IAS_LOW:
                raise Abort("IAS %.1f under %.0f in %s" % (v["ias"], IAS_LOW, step))
            time.sleep(0.2)
        with open(os.path.join(self.d, step + ".jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        judged = [r for r in rows if r["judged"]]

        def num(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        bus = [num(r["IAS"]) for r in judged if num(r["IAS"]) is not None]
        self.record(step, iassel=kt, settle_s=settle_s, judge_s=judge_s,
                    worst_off_kt=round(max(abs(r["ias"] - kt) for r in judged), 2),
                    mean_kt=round(sum(r["ias"] for r in judged) / len(judged), 2),
                    bus_worst_off_kt=round(max(abs(x - kt) for x in bus), 2) if bus else None,
                    settle_worst_kt=round(max([abs(r["ias"] - kt) for r in rows if not r["judged"]] or [0.0]), 2),
                    vs_min=min(r["vs"] for r in judged), vs_max=max(r["vs"] for r in judged),
                    pitch_max=max(r["pitch"] for r in judged),
                    ias_min=min(r["ias"] for r in judged),
                    pitch_at_clamp_s=round(0.2 * sum(r["pitch"] >= 14.9 for r in rows), 1),
                    alt_from=rows[0]["alt"], alt_to=rows[-1]["alt"],
                    thr=sorted({r["thr"] for r in judged}),
                    all_coupled=all(r["coupled"] for r in judged),
                    ilvert=sorted({r["ILVERT"] for r in rows if r["ILVERT"]}),
                    apmsgs=sorted({r["APMSG"] for r in rows if r["APMSG"]}))

    def run(self):
        try:
            self.hand.set()
            self.preflight()
            self.settle()
            self.tag("ap")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.record("ap", engaged_after_s=took, apvert=self.bus.get("APVERT"),
                        apcaps=self.bus.get("APCAPS"), apmsg=self.bus.get("APMSG"))
            if self.bus.get("APENG") != "True":
                raise Abort("not engaged after the hand-over: %s" % self.state())
            if "IAS" not in (self.bus.get("APCAPS") or "").split(","):
                raise Abort("IAS not offered: %s" % self.bus.get("APCAPS"))
            sel = int(round((self.v().get("alt", 0) + ABOVE_FT) / 100.0)) * 100
            self.set("ALTSEL", sel)
            self.fly("hold", HOLD_KT, FIRST_SETTLE_S, JUDGE_S)
            self.fly("up", UP_KT, SETTLE_S, JUDGE_S)
            self.fly("down", HOLD_KT, SETTLE_S, JUDGE_S)
            self.thr = FULL
            self.fly("climb", CLIMB_KT, SETTLE_S, CLIMB_JUDGE_S)
            # AERO on fix-gateway#856, case (a): the power back after the
            # climb, still in IAS with ALT armed: an integral wound in the
            # climb would take the speed under the selection here.
            self.thr = CUT
            self.fly("cut", CLIMB_KT, 0.0, CUT_S)
            self.tag("alt")
            self.press("ALT")
            self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
            self.thr = THROTTLE
            self.hold(10.0)
            self.disconnect("disc", "DISC")
            self.record("end", result="FINISHED")
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        finally:
            try:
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

    def stopped():
        return os.path.exists(os.path.join(out, "STOP"))

    stop = threading.Event()
    fix = None
    for _ in range(90):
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
    flight = IasFlight(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()
    threading.Thread(target=flight.throttle_loop, daemon=True).start()

    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and "AP" in (flight.bus.get("APCAPS") or "").split(","):
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no AP offered in 600 s: %s" % json.dumps(flight.state()))
        return 1
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"),
                              "sim": {k: sim.get().get(k) for k in ("alt", "ias", "pitch")}}))
    flight.log("READY", flight.bus.get("APCAPS"))
    while not os.path.exists(os.path.join(out, "GO")):
        if stopped():
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.1)
    flight.log("GO")
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.05)
    try:
        flight.run()
    finally:
        flight.stop.set()
        time.sleep(1.5)
        stop.set()
        mark("DONE", json.dumps(flight.results[-1] if flight.results else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
