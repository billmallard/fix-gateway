#!/usr/bin/env python3
"""ATTEXIT1: Bill's 2026-12-25 flight flown again on the attitude path, by the
bench's own gateway, commanded only as the panel commands it (APCMD, ALTSEL,
VSSEL, HEADBUG over netfix) with the flight plan engine holding ``plan.py``.

    python attexit1_flight.py --out DIR [--netfix-port 3490] [--xp HOST]

Runs on the Beelink. Truth is attprobe.Sim, this script's own RREF socket at
20 Hz, with X-Plane's dials, its GPS course and needle, and the position
added. The bus is logged at 5 Hz. A second thread compares the panel's
settings with X-Plane's dials once a second (``sync.jsonl``).

Steps, as Bill flew them on 2026-12-25 (the journal of that flight):
  preflight   AP offered; GPSSRC 0; the plan's leg active (FPLSTATE 1)
  lvl         LVL engages the autopilot from the released airplane
  hdg         HDG to an intercept 45 deg onto the active leg's course
  nav         NAV armed, then the capture
  vs1000      VS -1,000 to an ALTSEL 1,000 ft down, while NAV flies; the capture
  level       at least 60 s level in ALT
  vs500       VS -500 to an ALTSEL 1,000 ft down; the capture
  legs        NAV along the plan: ALDOH, the fly-by at UVAXE, TEMKY, until
              2 nm before RW10 (the MAP, where the engine suspends)
  disc_ap     the AP key disconnects; AP engages again; DISC disconnects

It writes READY once X-Plane answers (paused in the hold), waits for DIR/GO
(the session released), flies the steps and writes DONE. DIR/STOP ends it.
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

attx1_flight.KEYS = attx1_flight.KEYS + (
    "ILPCMD", "ILRCMD", "FPLSTATE", "FPLACTLEG", "FPLCRS", "FPLXTK", "FPLCDI", "FPLAPR", "FPLPHASE",
    "WPDIS", "FPLMSG", "NAV1CRS", "BARO", "GPSSRC", "CDISCALE", "LAT", "LONG", "GS")

EXTRA = [
    ("hdg_dial", "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot"),
    ("nav1_obs", "sim/cockpit2/radios/actuators/nav1_obs_deg_mag_pilot"),
    ("baro", "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"),
    ("vvi_dial", "sim/cockpit2/autopilot/vvi_dial_fpm"),
    ("gps_crs", "sim/cockpit/radios/gps_course_degtm"),
    ("gps_hdef", "sim/cockpit/radios/gps_hdef_dot"),
    ("ov_gps", "sim/operation/override/override_gps"),
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("gs_ms", "sim/flightmodel/position/groundspeed"),
]
for _n, _d in EXTRA:
    attprobe.DREFS.append((_n, _d))
    attprobe.NAMES.append(_n)

# panel key -> (X-Plane truth name, tolerance, angle). FPLCRS is the engine's
# desired track, written to X-Plane's GPS course while the gateway steers
# (plugins/xplane/steer.py); it moves through a turn, so it gets 1 deg.
SYNC = {
    "HEADBUG": ("hdg_dial", 0.6, True),
    "ALTSEL": ("alt_dial", 1.0, False),
    "NAV1CRS": ("nav1_obs", 0.6, True),
    "BARO": ("baro", 0.006, False),
    "FPLCRS": ("gps_crs", 1.0, True),
}
# NAV on the GPS source annunciates GPS on APLAT and APLATARM (flight_guidance.md
# 4, "Engage and arm"); e1 waited for "NAV" and missed a capture it had.
NAV = "GPS"
SYNC_GRACE_S = 3.0          # a setting just written may take this long to reach the dial
THROTTLE = 0.586
OV_THR = "sim/operation/override/override_throttles"
RW10_SLOT = 5               # plan.py: 1 JOBOT, 2 ALDOH, 3 UVAXE, 4 TEMKY, 5 RW10


def diff(a, b, angle):
    d = a - b
    return (d + 180.0) % 360.0 - 180.0 if angle else d


def hand_on_throttle(sim, stop):
    """The hardware axis at a stop: hold ATTX1's throttle, mixture left alone
    (ATTKEYS1 k1: full rich at 8,000 ft cost about 30 kt)."""
    while not stop.is_set():
        sim.dref(OV_THR, 1)
        sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        stop.wait(1.0)
    for _ in range(3):
        sim.dref(OV_THR, 0)
        time.sleep(0.2)


class Exit(Flight):
    def __init__(self, sim, fix, outdir):
        super().__init__(sim, fix, outdir)
        self.sync_rows = []
        self.sync_bad = {}          # key -> first time out of tolerance, while it stays out
        self.sync_fail = []         # (key, start, end, worst) beyond the grace
        self.set_at = {}

    # ---- the panel against X-Plane --------------------------------------------
    def set(self, key, value):
        self.set_at[key] = time.time()
        super().set(key, value)

    def sync_watch(self):
        with open(os.path.join(self.d, "sync.jsonl"), "a") as f:
            while not self.stop.is_set():
                v, b, now = self.sim.get(), self.bus, time.time()
                row = {"t": round(now, 3), "step": self.sim.tag.get("step")}
                for k, (n, tol, ang) in SYNC.items():
                    pv, xv = b.get(k), v.get(n)
                    try:
                        pv = float(pv)
                    except (TypeError, ValueError):
                        pv = None
                    if k == "FPLCRS" and (v.get("ov_gps", 0) < 0.5 or b.get("FPLSTATE") not in ("1", 1)):
                        row[k] = {"panel": pv, "xplane": xv, "judged": False}
                        self.sync_bad.pop(k, None)
                        continue
                    d = None if pv is None or xv is None else diff(xv, pv, ang)
                    ok = d is not None and abs(d) <= tol
                    row[k] = {"panel": pv, "xplane": None if xv is None else round(xv, 3),
                              "d": None if d is None else round(d, 3), "ok": ok}
                    if ok or now - self.set_at.get(k, 0) < SYNC_GRACE_S:
                        start = self.sync_bad.pop(k, None)
                        if start and start[0] < now - SYNC_GRACE_S:
                            self.sync_fail.append({"key": k, "from": round(start[0], 1), "to": round(now, 1),
                                                   "worst": start[1], "step": start[2]})
                    else:
                        s = self.sync_bad.setdefault(k, [now, d, row["step"]])
                        if d is not None and (s[1] is None or abs(d) > abs(s[1])):
                            s[1] = round(d, 3)
                f.write(json.dumps(row) + "\n")
                f.flush()
                self.stop.wait(1.0)

    # ---- helpers ----------------------------------------------------------------
    def engaged(self, step):
        """A step is judged only with this autopilot flying (XPSYNC2 s2)."""
        v = self.sim.get()
        if self.bus.get("APENG") != "True" or v.get("servos", 0) < 0.5 or v.get("ov_fd", 0) < 0.5:
            raise Abort("%s: the autopilot is not flying: %s servos=%s ov_fd=%s"
                        % (step, self.state(), v.get("servos"), v.get("ov_fd")))

    def fnum(self, key):
        try:
            return float(self.bus.get(key))
        except (TypeError, ValueError):
            return None

    def leg(self):
        try:
            return int(float(self.bus.get("FPLACTLEG")))
        except (TypeError, ValueError):
            return None

    def state(self):
        s = super().state()
        s.update({k: self.bus.get(k) for k in ("APLATARM", "FPLSTATE", "FPLACTLEG", "FPLXTK", "FPLAPR")})
        return s

    # ---- the steps --------------------------------------------------------------
    def preflight(self):
        super().preflight()
        gpssrc, st = self.bus.get("GPSSRC"), self.bus.get("FPLSTATE")
        self.log("preflight: GPSSRC", gpssrc, "FPLSTATE", st, "leg", self.bus.get("FPLACTLEG"),
                 "thr", self.sim.get().get("thr"))
        if str(st) not in ("1", "1.0"):
            raise Abort("no active leg on the plan: FPLSTATE %s" % st)

    def hdg_intercept(self):
        self.tag("hdg")
        crs = self.fnum("FPLCRS")
        xtk = self.fnum("FPLXTK")
        if crs is None or xtk is None:
            raise Abort("no FPLCRS/FPLXTK for the intercept")
        # FPLXTK positive = right of track: turn left of the course to close.
        bug = round((crs + (-45 if xtk > 0 else 45)) % 360.0)
        self.set("HEADBUG", bug)
        time.sleep(0.5)
        self.press("HDG")
        took = self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")
        most = [0.0]

        def there():
            v = self.v()
            self.engaged("hdg")
            most[0] = max(most[0], abs(v.get("roll", 0)))
            h = self.val("HEAD", float)
            return h is not None and abs((h - bug + 180) % 360 - 180) < 2.0 and abs(v.get("roll", 99)) < 3.0
        on = self.wait(there, 100.0, "on the bug")
        self.record("hdg", course=crs, xtk_nm=xtk, bug=bug, taken_after_s=took, on_bug_after_s=on,
                    most_bank=round(most[0], 1))

    def nav_capture(self):
        self.tag("nav")
        xtk0 = self.fnum("FPLXTK")
        self.press("NAV")
        armed = self.wait(lambda: self.bus.get("APLATARM") == NAV or self.bus.get("APLAT") == NAV,
                          5.0, "NAV armed")
        most = [0.0]

        def cap():
            v = self.v()
            self.engaged("nav")
            most[0] = max(most[0], abs(v.get("roll", 0)))
            return self.bus.get("APLAT") == NAV
        took = self.wait(cap, 420.0, "NAV captured")
        if took is None:
            raise Abort("NAV did not capture: %s" % self.state())
        xs = []
        end = time.time() + 30.0
        while time.time() < end:
            self.v()
            self.engaged("nav")
            x = self.fnum("FPLXTK")
            if x is not None:
                xs.append(x)
            time.sleep(0.2)
        self.record("nav", xtk_at_press_nm=xtk0, armed_after_s=armed, captured_after_s=took,
                    most_bank=round(most[0], 1), xtk_30s_after=[round(min(xs or [0]), 3), round(max(xs or [0]), 3)],
                    leg=self.leg())

    def vs_step(self, step, rate, delta_ft=1000, limit_s=200.0):
        """VS at ``rate`` toward an ALTSEL ``delta_ft`` below, with NAV flying;
        then the capture and 25 s of ALT. The rate is judged on the bus (the
        panel's VS, what the law holds) and reported from the truth too."""
        self.tag(step, vs_cmd=rate)
        self.engaged(step)
        a0 = self.v().get("alt", 0)
        sel = int(round((a0 - delta_ft) / 100.0)) * 100
        self.set("ALTSEL", sel)
        self.set("VSSEL", int(rate))
        time.sleep(0.5)
        self.press("VS")
        took = self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken")
        t90 = self.wait(lambda: self.vs() / rate >= 0.9, 40.0, "90% of the rate")
        # the window opens 5 s after the bus VS reaches 90%: it lags the truth
        # by about a second (e3's -500 window opened on the bus still at -419)
        b90 = self.wait(lambda: (self.fnum("VS") or 0.0) / rate >= 0.9, 20.0, "90% of the rate on the bus")
        settle_at = time.time() + 5.0
        bus_rates, truth_rates, cap_at = [], [], None
        t0 = time.time()
        while time.time() - t0 < limit_s:
            v = self.v()
            self.engaged(step)
            if self.bus.get("APLAT") != NAV:
                raise Abort("%s: NAV dropped to %s" % (step, self.bus.get("APLAT")))
            if self.bus.get("APALTCAP") == "True" and cap_at is None:
                cap_at = (round(time.time() - t0, 1), round(v.get("alt", 0)))
            if cap_at is None and t90 is not None and time.time() > settle_at:
                bv = self.fnum("VS")
                if bv is not None:
                    bus_rates.append(bv)
                truth_rates.append(self.vs(v))
            if self.bus.get("APVERT") == "ALT":
                break
            time.sleep(0.2)
        captured = self.bus.get("APVERT") == "ALT"
        self.tag(step + "_hold", alt_sel=sel)
        peak = 0.0
        end = time.time() + 25.0
        while time.time() < end:
            a = self.v().get("alt", sel)
            self.engaged(step)
            peak = max(peak, sel - a)
            time.sleep(0.1)
        br = bus_rates or [0.0]
        tr = truth_rates or [0.0]
        lo, hi = sorted((rate * 0.9, rate * 1.1))
        within = bool(bus_rates) and all(lo <= x <= hi for x in bus_rates)
        self.record(step, altsel=sel, from_ft=round(a0), rate=rate, taken_after_s=took, t90_s=t90, bus_t90_after_s=b90,
                    bus_mean=round(sum(br) / len(br)), bus_min=round(min(br)), bus_max=round(max(br)),
                    bus_n=len(bus_rates), within_10pct=within,
                    truth_mean=round(sum(tr) / len(tr)), truth_min=round(min(tr)), truth_max=round(max(tr)),
                    capture_started=cap_at, captured=captured, overshoot_ft=round(peak, 1),
                    end_ft=round(self.v().get("alt", 0)), leg=self.leg())

    def level(self, secs=70.0):
        self.tag("level")
        ref = self.v().get("alt", 0)
        lo = hi = ref
        end = time.time() + secs
        while time.time() < end:
            a = self.v().get("alt", ref)
            self.engaged("level")
            lo, hi = min(lo, a), max(hi, a)
            time.sleep(0.1)
        self.record("level", secs=secs, at_ft=round(ref), low_ft=round(lo), high_ft=round(hi),
                    altsel=self.bus.get("ALTSEL"), apvert=self.bus.get("APVERT"), leg=self.leg())

    def legs(self, limit_s=1200.0):
        """NAV along the plan until 2 nm before RW10 (slot 5), each leg's
        worst cross-track and bank recorded. The fly-by at UVAXE (slot 3 to
        slot 4) is in it."""
        self.tag("legs")
        per = {}
        seqs = []
        t0 = time.time()
        last_leg = self.leg()
        while time.time() - t0 < limit_s:
            v = self.v()
            self.engaged("legs")
            if self.bus.get("APLAT") != NAV:
                raise Abort("legs: NAV dropped to %s: %s" % (self.bus.get("APLAT"), self.state()))
            lg, x = self.leg(), self.fnum("FPLXTK")
            if lg != last_leg:
                seqs.append({"t": round(time.time() - t0, 1), "from": last_leg, "to": lg,
                             "msg": self.bus.get("FPLMSG")})
                self.log("sequenced", last_leg, "->", lg, self.bus.get("FPLMSG"))
                last_leg = lg
            p = per.setdefault(str(lg), {"xtk_max_nm": 0.0, "bank_max": 0.0, "n": 0})
            if x is not None:
                p["xtk_max_nm"] = round(max(p["xtk_max_nm"], abs(x)), 3)
            p["bank_max"] = round(max(p["bank_max"], abs(v.get("roll", 0))), 1)
            p["n"] += 1
            wpd = self.fnum("WPDIS")
            if lg == RW10_SLOT and wpd is not None and wpd < 2.0:
                break
            if self.bus.get("FPLSTATE") not in ("1", 1):
                raise Abort("legs: the engine left LEG: %s" % self.state())
            time.sleep(0.2)
        self.record("legs", per_leg=per, sequenced=seqs, end_leg=self.leg(), wpdis=self.bus.get("WPDIS"),
                    apr=self.bus.get("FPLAPR"), phase=self.bus.get("FPLPHASE"))

    def run(self):
        try:
            self.preflight()
            self.lvl()
            self.hdg_intercept()
            self.nav_capture()
            self.vs_step("vs1000", -1000)
            self.level(70.0)
            self.vs_step("vs500", -500)
            self.legs()
            self.disconnect("disc_ap", "AP")
            self.tag("reengage")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.hold(10.0)
            self.record("reengage", engaged_after_s=took, aplat=self.bus.get("APLAT"),
                        apvert=self.bus.get("APVERT"))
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
            for k, s in list(self.sync_bad.items()):
                if s[0] < time.time() - SYNC_GRACE_S:
                    self.sync_fail.append({"key": k, "from": round(s[0], 1), "to": round(time.time(), 1),
                                           "worst": s[1], "step": s[2], "open": True})
            self.record("sync", failures=self.sync_fail,
                        result="PASS" if not self.sync_fail else "FAIL")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3490)
    ap.add_argument("--src", required=True, help="a fix-gateway tree's src (netfix client)")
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
    flight = Exit(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    # READY: X-Plane answers (paused in the hold). AP may not be offered until
    # the sim runs (no altitude datum while paused), so it is waited for after GO.
    t0 = time.time()
    while time.time() - t0 < 600:
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        if v and sim.age() < 2.0 and "APCAPS" in flight.bus and "PATT" not in (flight.bus.get("ILCAPS") or ""):
            if time.time() - t0 > 60:
                # e2: the gateway in the xplane position, X-Plane's own autopilot
                mark("FAILED", "the inner loop offers no attitude level (ILCAPS %r, APCAPS %r): "
                     "the bench is not in attitude" % (flight.bus.get("ILCAPS"), flight.bus.get("APCAPS")))
                return 1
        elif v and sim.age() < 2.0 and flight.bus.get("FPLSTATE") is not None:
            mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "ilcaps": flight.bus.get("ILCAPS"),
                                      "fplstate": flight.bus.get("FPLSTATE"), "leg": flight.bus.get("FPLACTLEG"),
                                      "gpssrc": flight.bus.get("GPSSRC"), "paused": v.get("paused"),
                                      "thr": v.get("thr")}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no READY in 600 s: %s" % json.dumps(flight.state()))
        return 1
    flight.log("READY", flight.bus.get("APCAPS"), flight.bus.get("ILCAPS"))
    threading.Thread(target=flight.sync_watch, daemon=True).start()
    while not os.path.exists(os.path.join(out, "GO")):
        if os.path.exists(os.path.join(out, "STOP")):
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    # The hardware axis at a stop is no pilot's setting: idle slowed XPSYNC2 s1
    # into the low-speed guard, and full (1.0, e3) ran the SR22 into the speed
    # protection's 195 kt in the -1,000 descent. Then ATTX1's 0.586 is held.
    thr0 = sim.get().get("thr") or 0.0
    hold = thr0 < 0.3 or thr0 > 0.8
    flight.log("GO", "thr %.3f" % (sim.get().get("thr") or -1), "throttle held" if hold else "hardware throttle")
    hand = threading.Event()
    thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
    if hold:
        thr.start()
    try:
        flight.run()
    finally:
        flight.stop.set()
        hand.set()
        if hold:
            thr.join(3.0)
            flight.log("throttle handed back (%s 0)" % OV_THR)
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(flight.results[-2] if len(flight.results) > 1 else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
