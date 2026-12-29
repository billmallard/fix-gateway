#!/usr/bin/env python3
"""CALEG1 (fix-gateway#849): a missed approach's climb leg flown on X-Plane's
SR22, coupled in NAV, with the leg's own altitude selected. Commanded only as
the panel commands it: APCMD, ALTSEL and VSSEL over netfix.

    python caleg1_flight.py --out DIR --src SRC [--xp HOST]

VSLIM1's pattern (../vslim1/vslim1_flight.py, whose settle and throttle loop
it reuses): a private gateway on the Beelink (gateway.sh) with the flight plan
engine active on the KSVH RNAV 10 missed approach's CA (plan.py: 104.8 to
+4,940, then a DF to SANFI turning left). It writes READY once the gateway
offers AP with X-Plane's data fresh and the plan is on the CA, waits for
DIR/GO, then:

  ap     the yoke held SETTLE_S, then AP: ROL and VS at the current rate.
  climb  ALTSEL the CA's altitude, VSSEL CLIMB_FPM, NAV pressed (GPSSRC 0
         written first, as the bench's state_persist restores it). Flown until
         the CA ends, or LEVEL_WAIT_S after ALT captures (the bug: it never
         ends), then until the track has turned TURNED_DEG toward SANFI.
  disc   DISC.

It writes DONE at the end; DIR/STOP ends it early.
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "vslim1"))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
import vslim1_flight                                    # noqa: E402
from attx1_flight import Abort                          # noqa: E402
import plan                                             # noqa: E402

CA_SLOT = plan.CA_SLOT
CA_ALT = int(plan.build()["route"][CA_SLOT - 1]["alt"][1:])
CLIMB_FPM = 700
THROTTLE = 0.62
CLIMB_THROTTLE = 0.9
LEVEL_WAIT_S = 90.0     # ALT captured this long with the CA still active: it never ended
TURNED_DEG = 60.0       # the track this far left of the CA's: the turn to SANFI is flown
TURN_WAIT_S = 120.0
IAS_MIN = 95.0          # VSSEL halves below this

attx1_flight.KEYS = attx1_flight.KEYS + ("GS", "LAT", "LONG", "FPLACTLEG", "FPLMSG", "FPLSTATE", "FPLCRS",
                                         "FPLXTK", "FPLTURN", "FPLPHASE", "GPSSRC", "GPSCRS", "XTRACK")
vslim1_flight.SETTLE_PITCH = 2.0


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


class MissedFlight(vslim1_flight.LimitFlight):
    def leg(self):
        try:
            return int(float(self.bus.get("FPLACTLEG")))
        except (TypeError, ValueError):
            return None

    def climb(self):
        self.tag("climb", altsel=CA_ALT)
        self.set("ALTSEL", CA_ALT)
        self.set("VSSEL", CLIMB_FPM)
        self.thr = CLIMB_THROTTLE
        if self.bus.get("APVERT") != "VS":
            self.press("VS")
        self.press("NAV")
        rows, cap_t, seq, trk0, turned, slow, nav_t = [], None, None, None, None, False, None
        t0 = time.time()
        while True:
            v = self.v()
            b = self.bus
            now = round(time.time() - t0, 1)
            alt_bus = self.val("ALT", float)
            rows.append({"t": now, "alt": round(v.get("alt", 0), 1), "ALT": alt_bus, "vs": round(self.vs(v)),
                         "APVERT": b.get("APVERT"), "APLAT": b.get("APLAT"), "leg": self.leg(),
                         "FPLMSG": b.get("FPLMSG"), "FPLCRS": b.get("FPLCRS"), "FPLXTK": b.get("FPLXTK"),
                         "FPLTURN": b.get("FPLTURN"), "TRACK": b.get("TRACK"), "ROLL": b.get("ROLL"),
                         "ias": round(v.get("ias", 0), 1), "LAT": b.get("LAT"), "LONG": b.get("LONG")})
            if b.get("APENG") != "True":
                raise Abort("disengaged in the climb: %s" % self.state())
            if v.get("ias", 999) < IAS_MIN and not slow:
                slow = True
                self.set("VSSEL", CLIMB_FPM // 2)
            if nav_t is None and b.get("APLAT") == "GPS":      # NAV on the GPS
                nav_t = now
                self.log("NAV captured at", now, "s, xtk", b.get("FPLXTK"))
            if cap_t is None and b.get("APVERT") == "ALT":
                cap_t = now
                self.thr = THROTTLE
                self.log("ALT captured at", alt_bus, "leg", self.leg())
            if seq is None and self.leg() is not None and self.leg() != CA_SLOT:
                seq = {"t": now, "ALT": alt_bus, "alt_truth": round(v.get("alt", 0), 1),
                       "short_ft": None if alt_bus is None else round(CA_ALT - alt_bus, 1),
                       "msg": b.get("FPLMSG"), "apvert": b.get("APVERT"), "leg": self.leg()}
                trk0 = float(b.get("TRACK") or 0)
                self.log("CA ended", seq)
                self.thr = THROTTLE
            if seq is not None and turned is None:
                d = wrap180(float(b.get("TRACK") or trk0) - trk0)
                if d <= -TURNED_DEG:
                    turned = {"t": now, "after_seq_s": round(now - seq["t"], 1), "track": b.get("TRACK")}
                    self.log("turned left", turned)
            if turned is not None and now - turned["t"] > 15.0:
                break
            if seq is None and cap_t is not None and now - cap_t > LEVEL_WAIT_S:
                self.log("the CA never ended:", LEVEL_WAIT_S, "s in ALT")
                break
            if seq is not None and turned is None and now - seq["t"] > TURN_WAIT_S:
                self.log("no turn to SANFI in", TURN_WAIT_S, "s")
                break
            if now > 420.0:
                self.log("climb step timed out")
                break
            time.sleep(0.2)
        with open(os.path.join(self.d, "climb.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        before = [r for r in rows if seq is None or r["t"] < seq["t"]]
        level = [r for r in before if r["APVERT"] == "ALT" and r["ALT"] is not None]
        self.record("climb", ca_alt=CA_ALT, nav_captured_at_s=nav_t, alt_captured_at_s=cap_t, ca_ended=seq, turned=turned,
                    level_alt_min=min((r["ALT"] for r in level), default=None),
                    level_alt_max=max((r["ALT"] for r in level), default=None),
                    level_s_before_end=round(len(level) * 0.2, 1),
                    bank_min_after=min((float(r["ROLL"]) for r in rows if seq and r["t"] >= seq["t"]
                                        and r["ROLL"] is not None), default=None),
                    turns=sorted({r["FPLTURN"] for r in rows if r["FPLTURN"]}),
                    msgs=sorted({r["FPLMSG"] for r in rows if r["FPLMSG"]}),
                    slowed=slow, result="PASS" if seq and turned and nav_t is not None else "FAIL")
        self.verdict = "PASS" if seq and turned and nav_t is not None else "FAIL"

    def run(self):
        try:
            self.hand.set()
            # GPSSRC 0, the internal plan: the bench's state_persist restores
            # it, and this gateway has none. Unwritten, compute's GPS select
            # never routes FPLCRS to GPSCRS and NAV is refused "no GPS
            # guidance" (c2).
            self.set("GPSSRC", 0)
            self.preflight()
            self.record("plan", leg=self.leg(), state=self.bus.get("FPLSTATE"), msg=self.bus.get("FPLMSG"),
                        crs=self.bus.get("FPLCRS"), xtk=self.bus.get("FPLXTK"))
            if self.leg() != CA_SLOT:
                raise Abort("the plan is not on the CA: leg %s" % self.leg())
            self.settle()
            self.tag("ap")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.record("ap", engaged_after_s=took, apvert=self.bus.get("APVERT"))
            if self.bus.get("APENG") != "True":
                raise Abort("not engaged after the hand-over: %s" % self.state())
            self.climb()
            self.disconnect("disc", "DISC")
            self.record("end", result=self.verdict)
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
    flight = MissedFlight(sim, fix, out)
    flight.thr = THROTTLE
    threading.Thread(target=flight.poll_bus, daemon=True).start()
    threading.Thread(target=flight.throttle_loop, daemon=True).start()

    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if (v and sim.age() < 2.0 and "AP" in (flight.bus.get("APCAPS") or "").split(",")
                and flight.leg() == CA_SLOT):
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no AP offered or plan not on the CA in 600 s: %s leg %s"
             % (json.dumps(flight.state()), flight.leg()))
        return 1
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "leg": flight.leg(),
                              "sim": {k: sim.get().get(k) for k in ("alt", "ias", "pitch")}}))
    flight.log("READY", flight.bus.get("APCAPS"), "leg", flight.leg())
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
