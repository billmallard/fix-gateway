#!/usr/bin/env python3
"""VORNAV1 (fix-gateway#717): NAV on a VOR, flown on X-Plane's SR22 by the
guidance computer through the X-Plane inner loop, commanded only as the
panel commands it: APCMD, HEADBUG, NAVSRC, NAV1CRS and NAV1FREQSET over
netfix.

    python vornav1_flight.py --out DIR --src SRC [--xp HOST] [--glass :27]

ATTLAW1's pattern (../attlaw1/attlaw1_flight.py): a private gateway on the
Beelink (gateway.sh), an external-controller session released by
orchestrate.sh, truth from this script's own RREF socket at 20 Hz
(../attx1/attprobe.Sim, with NAV1 and position rows added), the bus at 5 Hz.

In the hold (the sim paused) NAV1 is tuned to San Marcus (RZS, 114.90) on
NAV1FREQSET and NAVSRC is set to NAV1. It writes READY once the gateway
offers AP with X-Plane's data fresh, waits for DIR/GO (the session
released), then:

  lvl, alt   LVL, then ALT: the air start's hand-over.
  setup      with the VOR received, the OBS course 6 deg right of the
             airplane's bearing to the station (so the airplane is 6 deg
             right of the course, inbound), by DREF to the sim and on NAV1CRS
             to the bus, and a 20 kt wind from 90 deg right of the course.
  hdg        HDG to the course less 30 deg: a 30 deg intercept from the right.
  nav        NAV pressed in HDG: armed or engaged, then VOR.
  track      the radial in, the station, the radial out to 5 nm DME.
  disc       DISC.

The cross-track is truth: the DME distance x sin(course - bearing to the
station), nm right of the course, inbound and outbound alike. The throttle is
held by DREF every second (the workstation's hardware axis otherwise sets it).
Frames of the private pyEfis (glass.sh) are grabbed at each step with
``--glass``. It writes DONE at the end; DIR/STOP ends it early.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
from attx1_flight import Abort, Flight                  # noqa: E402

RZS_KHZ = 114900
OFFSET_DEG = 6.0        # the course this far right of the bearing to the station
CUT_DEG = 30.0          # the intercept heading, course less this
WIND_KT = 20.0
THROTTLE = 0.70
OUT_NM = 5.0

attprobe.DREFS += [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("psi", "sim/flightmodel/position/psi"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("gs_ms", "sim/flightmodel/position/groundspeed"),
    ("dme", "sim/cockpit2/radios/indicators/nav1_dme_distance_nm"),
    ("brg", "sim/cockpit2/radios/indicators/nav1_bearing_deg_mag"),
    ("hdef", "sim/cockpit/radios/nav1_hdef_dot"),
    ("fromto", "sim/cockpit/radios/nav1_fromto"),
    ("dh", "sim/cockpit2/radios/indicators/nav1_display_horizontal"),
    ("obs", "sim/cockpit/radios/nav1_obs_degm"),
    ("navtype", "sim/cockpit/radios/nav_type[0]"),
    ("nav1hz", "sim/cockpit/radios/nav1_freq_hz"),
    ("wind_kt", "sim/weather/aircraft/wind_speed_kts[0]"),
    ("wind_dir", "sim/weather/aircraft/wind_direction_degt[0]"),
]
attprobe.NAMES[:] = [n for n, _ in attprobe.DREFS]
attx1_flight.KEYS = attx1_flight.KEYS + (
    "NAVSRC", "COURSE", "CDI", "CDIV", "TOFROM", "NAVTYPE", "NAV1FREQ", "NAV1CRS",
    "NAV1CDI", "NAV1TF", "NAV1TYPE", "NAV1CDIV", "VOR1BRG", "GS", "LAT", "LONG")


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


class VorFlight(Flight):
    def __init__(self, sim, fix, outdir, glass=None):
        super().__init__(sim, fix, outdir)
        self.glass = glass
        self.course = None          # OBS, magnetic
        self.wind_from = None       # true
        self.hand = threading.Event()

    # ---- the glass -----------------------------------------------------------
    def frame(self, name):
        if not self.glass:
            return
        d = os.path.join(self.d, "frames")
        os.makedirs(d, exist_ok=True)
        rc = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                             "-video_size", "1920x1080", "-i", self.glass, "-frames:v", "1",
                             os.path.join(d, name + ".png")], timeout=20).returncode
        self.log("FRAME", name, "ok" if rc == 0 else "ffmpeg %d" % rc,
                 self.bus.get("APLAT"), self.bus.get("APLATARM"), self.bus.get("APMSG"))

    # ---- the sim's side ------------------------------------------------------
    def xtk(self, v=None):
        """nm right of the course, from DME and the bearing to the station."""
        v = v or self.sim.get()
        if "dme" not in v or "brg" not in v or self.course is None:
            return None
        return v["dme"] * math.sin(math.radians(wrap180(self.course - v["brg"])))

    def weather(self):
        s = self.sim
        s.dref("sim/weather/region/update_immediately", 1)
        for i in range(13):
            s.dref("sim/weather/region/wind_direction_degt[%d]" % i, self.wind_from)
            s.dref("sim/weather/region/wind_speed_msc[%d]" % i, WIND_KT * 0.514444)
            s.dref("sim/weather/region/turbulence[%d]" % i, 0.0)

    def weather_loop(self):
        while not self.stop.is_set():
            if self.wind_from is not None:
                self.weather()
            self.stop.wait(60.0)

    def throttle_loop(self):
        """Throttle and mixture once a second, as a pilot holds them
        (aer-8909-stallprof1/drive.py)."""
        self.hand.wait()
        s = self.sim
        while not self.stop.is_set():
            s.dref("sim/operation/override/override_throttles", 1)
            s.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
            s.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
            s.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
            self.stop.wait(1.0)
        for _ in range(3):
            s.dref("sim/operation/override/override_throttles", 0)
            time.sleep(0.2)

    # ---- in the hold ---------------------------------------------------------
    def tune(self):
        self.set("NAVSRC", 0)
        self.set("NAV1FREQSET", RZS_KHZ)
        self.sim.dref("sim/cockpit/radios/nav1_freq_hz", RZS_KHZ // 10)

    def setup(self):
        """The OBS and the wind, once the VOR is received. True when the
        bus has it."""
        self.tag("setup")
        self.tune()
        t0 = time.time()
        while time.time() - t0 < 30.0:
            v = self.sim.get()
            if v.get("nav1hz") == RZS_KHZ // 10 and v.get("dme", 0) > 0.5 and "brg" in v:
                break
            time.sleep(0.5)
        v = self.sim.get()
        self.course = round(v.get("brg", 0.0) + OFFSET_DEG) % 360
        var = wrap180(v.get("hdg_mag", 0.0) - v.get("psi", 0.0))    # mag - true
        self.wind_from = (self.course - var + 90.0) % 360.0
        for _ in range(3):
            self.sim.dref("sim/cockpit/radios/nav1_obs_degm", self.course)
            time.sleep(0.2)
        self.set("NAV1CRS", float(self.course))
        self.weather()
        t0 = time.time()
        ok = False
        while time.time() - t0 < 30.0:
            b = self.bus
            if b.get("NAVTYPE") in ("1", "1.0") and b.get("CDIV") in ("1", "1.0") \
                    and b.get("TOFROM") in ("1", "1.0"):
                ok = True
                break
            time.sleep(0.5)
        v = self.sim.get()
        self.record("setup", course=self.course, wind_from_true=round(self.wind_from),
                    wind_kt=WIND_KT, var=round(var, 1), received=ok,
                    sim={k: v.get(k) for k in ("nav1hz", "navtype", "dme", "brg", "obs", "hdef",
                                               "fromto", "dh", "wind_kt", "wind_dir")},
                    bus={k: self.bus.get(k) for k in ("NAVSRC", "COURSE", "CDI", "CDIV", "TOFROM",
                                                      "NAVTYPE", "NAV1FREQ")})
        return ok

    # ---- the steps -----------------------------------------------------------
    def intercept(self):
        self.tag("hdg")
        bug = round((self.course - CUT_DEG) % 360.0)
        self.set("HEADBUG", bug)
        time.sleep(0.5)
        self.press("HDG")
        took = self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")
        self.record("hdg", bug=bug, taken_after_s=took, xtk=self.xtk())
        if took is None:
            raise Abort("HDG not taken: %s" % self.state())
        self.wait(lambda: abs(wrap180(self.v().get("hdg_mag", 0) - bug)) < 5.0, 40.0, "on the bug")
        self.tag("nav")
        self.press("NAV")
        time.sleep(1.0)
        armed = self.bus.get("APLATARM") == "VOR"
        self.record("nav_press", armed=armed, aplat=self.bus.get("APLAT"), apmsg=self.bus.get("APMSG"),
                    cdi=self.bus.get("CDI"), xtk=self.xtk())
        if armed:
            self.frame("1-vor-armed")
        took = self.wait(lambda: self.bus.get("APLAT") == "VOR", 150.0, "VOR captured")
        v = self.sim.get()
        self.record("captured", after_s=took, xtk=self.xtk(v), dme=v.get("dme"), cdi=self.bus.get("CDI"))
        if took is None:
            raise Abort("NAV never captured: %s" % self.state())
        self.frame("2-vor-captured")

    def track(self):
        """Inbound, the station, outbound to OUT_NM: one row a second."""
        self.tag("track")
        rows, passed, framed = [], None, set()
        t0 = time.time()
        while time.time() - t0 < 600.0:
            v = self.v()
            b = self.bus
            row = {"t": round(time.time() - t0, 1), "xtk": self.xtk(v), "dme": v.get("dme"),
                   "fromto": v.get("fromto"), "dh": v.get("dh"), "hdef": v.get("hdef"),
                   "trk": v.get("trk"), "hdg_mag": v.get("hdg_mag"), "roll": v.get("roll"),
                   "wind_kt": v.get("wind_kt"), "wind_dir": v.get("wind_dir"),
                   "APLAT": b.get("APLAT"), "APMSG": b.get("APMSG"), "ILLAT": b.get("ILLAT"),
                   "CDI": b.get("CDI"), "CDIV": b.get("CDIV"), "TOFROM": b.get("TOFROM")}
            rows.append(row)
            with open(os.path.join(self.d, "track.jsonl"), "a") as f:
                f.write(json.dumps(row) + "\n")
            if passed is None and v.get("fromto") == 2.0:
                passed = row["t"]
                self.log("station passage (sim FROM) at", passed, "s, dme", v.get("dme"))
            if passed is None and v.get("dme", 9) < 1.2 and "near" not in framed:
                framed.add("near")
                self.frame("3-near-station")
            if passed is not None and row["t"] - passed > 20 and "out" not in framed:
                framed.add("out")
                self.frame("4-outbound")
            if b.get("APLAT") != "VOR":
                self.log("APLAT left VOR:", b.get("APLAT"), b.get("APMSG"))
                self.frame("x-left-vor")
                break
            if passed is not None and v.get("dme", 0) >= OUT_NM:
                break
            time.sleep(1.0)
        self.frame("5-end")
        self.summarise(rows, passed)

    def summarise(self, rows, passed):
        def peak(sel):
            xs = [abs(r["xtk"]) for r in rows if r["xtk"] is not None and sel(r)]
            return round(max(xs), 3) if xs else None
        settled = rows[0]["t"] + 60.0 if rows else 0.0
        inbound = (lambda r: passed is None or r["t"] < passed)
        self.record("track", passed_at_s=passed, rows=len(rows),
                    left_vor=rows[-1]["APLAT"] != "VOR" if rows else None,
                    peak_xtk_after_capture=peak(inbound),
                    peak_xtk_inbound_settled=peak(lambda r: inbound(r) and r["t"] >= settled
                                                  and (r["dme"] or 0) > 1.5),
                    peak_xtk_station=peak(lambda r: (r["dme"] or 9) < 1.5),
                    peak_xtk_outbound=peak(lambda r: passed is not None and r["t"] > passed
                                           and (r["dme"] or 0) > 1.5),
                    end_xtk=rows[-1]["xtk"] if rows else None, end_dme=rows[-1]["dme"] if rows else None,
                    apmsgs=sorted({r["APMSG"] for r in rows if r["APMSG"]}))

    def run(self):
        try:
            self.hand.set()
            self.preflight()
            self.lvl()
            self.alt_hold(10.0)
            if not self.setup():
                raise Abort("the VOR is not received on the bus")
            self.frame("0-setup")
            self.intercept()
            self.track()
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
    ap.add_argument("--glass", default=None, help="the private pyEfis's X display, e.g. :27")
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
    flight = VorFlight(sim, fix, out, a.glass)
    threading.Thread(target=flight.poll_bus, daemon=True).start()
    threading.Thread(target=flight.weather_loop, daemon=True).start()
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
    flight.tune()
    time.sleep(2.0)
    flight.hand.set()
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"),
                              "sim": {k: sim.get().get(k) for k in ("nav1hz", "navtype", "dme", "brg")},
                              "bus": {k: flight.bus.get(k) for k in ("NAVSRC", "NAV1FREQ", "NAVTYPE")}}))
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
