#!/usr/bin/env python3
"""ILMON1 (fix-gateway#820): the provider monitoring contract on X-Plane's
SR22, through the X-Plane inner loop, commanded only as the panel commands
it: APCMD over netfix. The messages are read off the bus and framed on a
private pyEfis's Autopilot tab.

    python ilmon1_flight.py --out DIR --src SRC [--xp HOST] [--glass :28]

APMON1's kit (../../apmon1/): a private gateway on the Beelink (gateway.sh,
with inject.py's planted declaration and tier), an external-controller
session released by orchestrate.sh, truth at 20 Hz, the bus at 5 Hz. It
writes READY once the gateway offers AP with X-Plane's data fresh, waits for
DIR/GO, then, in the default setting (Soft IFR):

  settle     the yoke for 10 s after the air start.
  met        AP on the provider as built (BOUNDS, LIMITS, INERTIALV, SIM, a
             simulator's): engaged, nothing said. DISC; the yoke 8 s.
  none       DIR/PLANT "none": the provider declares nothing and is not a
             simulator's. AP: refused, "AP refused: servo controller has no
             limits of its own"; then LVL: "LVL refused: ...". The yoke 8 s.
  noatt      DIR/PLANT "noatt": bounds, limits and the inertial check, no
             attitude sensor of its own. AP: refused, "AP refused: servo
             controller has no attitude sensor of its own". The yoke 8 s.
  hard       the plant off, DIR/TIER "hard_ifr": AP engaged, and "AP on, not
             Hard IFR equipped: no backup computer, +2" (own attitude sensor
             and own air data: X-Plane's are the bus's). DISC.
  end

Each step records APENG, APMSG and ILMON, and frames the Autopilot tab.
It writes DONE at the end; DIR/STOP ends it early.
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "apmon1"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "vslim1"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "attx1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
from apmon1_flight import AP_TAB, MonFlight             # noqa: E402
from attx1_flight import Abort                          # noqa: E402

attx1_flight.KEYS = attx1_flight.KEYS + ("ILMON", "CASTOP")
EXPECT = {
    "met": (True, ""),
    "none": (False, "AP refused: servo controller has no limits of its own"),
    "none-lvl": (False, "LVL refused: servo controller has no limits of its own"),
    "noatt": (False, "AP refused: servo controller has no attitude sensor of its own"),
    "hard": (True, "AP on, not Hard IFR equipped: no backup computer, +2"),
}


class ContractFlight(MonFlight):
    def write(self, name, text):
        p = os.path.join(self.d, name)
        if text is None:
            if os.path.exists(p):
                os.remove(p)
            return
        with open(p, "w") as f:
            f.write(text + "\n")

    def level(self, seconds):
        """Hand-flown, wings level and the nose near level, between presses."""
        self.yoke(0.0, seconds)

    def press_and_read(self, step, verb):
        """Press ``verb``; wait for an engage or a message; frame the
        Autopilot tab; record what the bus says."""
        want_eng, want_msg = EXPECT[step]
        before = self.bus.get("APMSG") or ""
        self.press(verb)
        t0 = time.time()
        while time.time() - t0 < 6.0:
            self.v()
            eng = self.bus.get("APENG") == "True"
            msg = self.bus.get("APMSG") or ""
            if (want_eng and eng and (not want_msg or msg == want_msg)) or \
                    (not want_eng and msg == want_msg):
                break
            time.sleep(0.1)
        time.sleep(0.6)
        self.click(AP_TAB)
        time.sleep(0.8)
        self.frame("%s-autopilot-tab" % step)
        eng = self.bus.get("APENG") == "True"
        msg = self.bus.get("APMSG") or ""
        ok = eng == want_eng and msg == want_msg
        self.record(step, verb=verb, engaged=eng, apmsg=msg, ilmon=self.bus.get("ILMON"),
                    expected={"engaged": want_eng, "apmsg": want_msg}, ok=ok,
                    after_s=round(time.time() - t0, 1), apmsg_before=before)
        return ok

    def disc(self):
        if self.bus.get("APENG") == "True":
            self.press("DISC")
            self.wait(lambda: self.bus.get("APENG") != "True", 3.0, "disengaged")

    def ilmon_is(self, text, limit_s=4.0):
        return self.wait(lambda: (self.bus.get("ILMON") or "") == text, limit_s, "ILMON %r" % text)

    def run(self):
        try:
            self.hand.set()
            self.record_start()
            self.preflight()
            self.settle()
            self.tag("met")
            self.press_and_read("met", "AP")
            self.disc()
            self.level(8.0)
            self.tag("none")
            self.write("PLANT", "none")
            self.ilmon_is("")
            self.press_and_read("none", "AP")
            self.level(4.0)
            self.press_and_read("none-lvl", "LVL")
            self.level(8.0)
            self.tag("noatt")
            self.write("PLANT", "noatt")
            self.ilmon_is("BOUNDS,LIMITS,INERTIALV")
            self.press_and_read("noatt", "AP")
            self.level(8.0)
            self.tag("hard")
            self.write("PLANT", None)
            self.write("TIER", "hard_ifr")
            self.ilmon_is("BOUNDS,LIMITS,INERTIALV,SIM")
            self.press_and_read("hard", "AP")
            self.hold(5.0)
            self.disc()
            self.write("TIER", None)
            oks = [r.get("ok") for r in self.results if "ok" in r]
            self.record("end", result="FINISHED" if all(oks) else "MISMATCH", passed=sum(oks), of=len(oks))
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        finally:
            self.write("PLANT", None)
            self.write("TIER", None)
            try:
                self.disc()
            except Exception:
                pass
            self.tag("after")
            self.record_stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3491)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--glass", default=None, help="the private pyEfis's X display, e.g. :28")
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
    flight = ContractFlight(sim, fix, out, a.glass)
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
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "ilmon": flight.bus.get("ILMON"),
                              "sim": {k: sim.get().get(k) for k in ("alt", "ias", "pitch")}}))
    flight.log("READY", flight.bus.get("APCAPS"), flight.bus.get("ILMON"))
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
