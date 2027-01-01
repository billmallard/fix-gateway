#!/usr/bin/env python3
"""AER-8096 (BRF60): does X-Plane 12's autopilot, coupled in NAV to the GPS,
fly guidance written from outside the sim?  Runs on the Beelink, detached,
from session.sh start.  Stdlib only.

    xpgs60.py <dir> --xp <x-plane host> [--steps all|gps_dev,gps_crs,...]

The driver couples the SR22's autopilot in NAV with the HSI on GPS and flies
the route.  This script waits for a steady coupled straight leg, then takes
one step at a time.  Each step sets one of X-Plane's override flags, writes
the guidance it unlocks at 10 Hz for HOLD_S seconds, clears the flag, and
waits for the autopilot to settle back on X-Plane's own path:

  gps_dev    override_gps; gps_course_degtm held at the leg's course,
             gps_hdef_dot held at +DEV_DOTS (needle right: the course line
             is to the right).  The crossfill brief's route (section 6.3).
  gps_crs    override_gps; gps_course_degtm = leg + CRS_OFF, gps_hdef_dot 0.
  nav_steer  override_nav_heading; nav_steer_deg_mag = the magnetic heading
             at the step's start + STEER_OFF.  "Heading to fly in nav mode
             ... for a GPS that flies by roll commands" (DataRefs.txt).
  fd_roll    override_flightdir_roll; flight_director_roll = +FD_ROLL deg
             for FD_HOLD_S, then 0.  Roll steering in its rawest form.

Each step's verdict is computed from this script's own RREF socket, which is
independent of the driver and of every gateway:
  took      the written dataref read back at the written value (the write
            stuck: the sim did not overwrite it), and the flag reads 1.
  followed  roll moved toward the commanded side by at least FOLLOW_ROLL deg
            from its value at the step's start, and the magnetic track moved
            the same way by at least FOLLOW_TRK deg, while the autopilot
            stayed in NAV with the servos on.
A step that did not take says nothing about the autopilot, and is reported
as such, not as "not followed".

Outputs in <dir>: truth.jsonl (10 Hz, every subscribed value), steps.jsonl
(one record per step), xpgs60.log.  Every flag this script can set is
written back to 0 at the end of each step, on STOP, and on any error.
"""
import argparse
import json
import math
import os
import socket
import struct
import threading
import time

HOLD_S = 20.0        # guidance held per step
FD_HOLD_S = 8.0      # fd_roll: bank command time, then 0 for 4 s
DEV_DOTS = 1.5
CRS_OFF = 25.0
STEER_OFF = 25.0
FD_ROLL = 12.0
FOLLOW_ROLL = 5.0
FOLLOW_TRK = 5.0
MIN_DME_NM = 3.0     # never start a step closer than this to the active fix
SETTLE_S = 5.0
SETTLE_MAX_S = 120.0

FLAGS = {
    "gps": "sim/operation/override/override_gps",
    "nav_heading": "sim/operation/override/override_nav_heading",
    "fd_roll": "sim/operation/override/override_flightdir_roll",
}
DREFS = [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("roll", "sim/flightmodel/position/phi"),
    ("hdg_mag", "sim/flightmodel/position/mag_psi"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
    ("gs_ms", "sim/flightmodel/position/groundspeed"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("gpss", "sim/cockpit2/autopilot/gpss_status"),
    ("is_gpss", "sim/cockpit2/autopilot/heading_is_gpss"),
    ("hsi_src", "sim/cockpit2/radios/actuators/HSI_source_select_pilot"),
    ("dest", "sim/cockpit/gps/destination_index"),
    ("dme", "sim/cockpit2/radios/indicators/gps_dme_distance_nm"),
    ("xtk", "sim/cockpit2/radios/indicators/gps_xtk"),
    ("crs", "sim/cockpit/radios/gps_course_degtm"),
    ("hdef", "sim/cockpit/radios/gps_hdef_dot"),
    ("hdef_ind", "sim/cockpit2/radios/indicators/gps_hdef_dots_pilot"),
    ("hsi_hdef", "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot"),
    ("steer", "sim/cockpit/autopilot/nav_steer_deg_mag"),
    ("fd_roll", "sim/cockpit/autopilot/flight_director_roll"),
    ("fd_roll_ind", "sim/cockpit2/autopilot/flight_director_roll_deg"),
    ("ov_gps", FLAGS["gps"]),
    ("ov_nav_heading", FLAGS["nav_heading"]),
    ("ov_fd_roll", FLAGS["fd_roll"]),
]
NAMES = [n for n, _ in DREFS]
STEPS = ["gps_dev", "gps_crs", "nav_steer", "fd_roll"]


def wrap(a):
    return (a + 180.0) % 360.0 - 180.0


class Sim:
    """This script's own RREF subscription and DREF writes to X-Plane."""

    def __init__(self, host, out, port=49000):
        self.addr = (host, port)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("0.0.0.0", 0))
        self.s.settimeout(0.5)
        self.v, self.t, self.n = {}, 0.0, 0
        self.out = open(out, "a")
        self.lock = threading.Lock()
        self.subscribe()

    def subscribe(self, hz=10):
        for i, (_, d) in enumerate(DREFS):
            self.s.sendto(struct.pack("<5sii400s", b"RREF\0", hz, i, d.encode()), self.addr)

    def cmnd(self, name):
        self.s.sendto(b"CMND\0" + name.encode() + b"\0", self.addr)

    def dref(self, name, value):
        self.s.sendto(struct.pack("<5sf500s", b"DREF\0", float(value), name.encode()), self.addr)

    def run(self, stop):
        last_sub = time.time()
        while not stop.is_set():
            if time.time() - last_sub > 5.0:      # X-Plane drops subscribers across a restart
                self.subscribe()
                last_sub = time.time()
            try:
                data, _ = self.s.recvfrom(8192)
            except socket.timeout:
                continue
            if data[:4] != b"RREF":
                continue
            body = data[5:]
            vals = {}
            for k in range(len(body) // 8):
                i, f = struct.unpack("<if", body[8 * k:8 * k + 8])
                if 0 <= i < len(NAMES):
                    vals[NAMES[i]] = f
            now = time.time()
            with self.lock:
                self.v.update(vals)
                self.t, self.n = now, self.n + 1
                snap = dict(self.v)
            self.out.write(json.dumps({"t": round(now, 3), **{k: round(x, 5) for k, x in snap.items()}}) + "\n")
            self.out.flush()

    def get(self):
        with self.lock:
            return dict(self.v), self.t, self.n


class Run:
    def __init__(self, a):
        self.d = a.dir
        self.stop = threading.Event()
        self.sim = Sim(a.xp, os.path.join(a.dir, "truth.jsonl"), a.port)
        self.steps = STEPS if a.steps == "all" else a.steps.split(",")

    def log(self, *x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        with open(os.path.join(self.d, "xpgs60.log"), "a") as f:
            f.write(line + "\n")

    def record(self, rec):
        rec = {"t": round(time.time(), 3), **rec}
        with open(os.path.join(self.d, "steps.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        self.log(rec.get("step"), {k: v for k, v in rec.items() if k not in ("t", "step", "series")})

    def stopped(self):
        return os.path.exists(os.path.join(self.d, "STOP"))

    def fresh(self):
        v, t, _ = self.sim.get()
        return v if v and time.time() - t < 1.0 else None

    def clear_flags(self, why):
        for _ in range(3):
            for f in FLAGS.values():
                self.sim.dref(f, 0)
            time.sleep(0.1)
        self.log("flags cleared:", why)

    def coupled(self, v):
        return int(round(v.get("hmode", -1))) == 2 and int(round(v.get("servos", 0))) == 1 \
            and int(round(v.get("hsi_src", -1))) == 2

    def steady(self, v):
        return self.coupled(v) and abs(v.get("roll", 99)) < 4.0 and abs(v.get("hdef_ind", 9)) < 0.5 \
            and v.get("dme", 0) > MIN_DME_NM and v.get("ov_gps", 0) < 0.5 \
            and v.get("ov_nav_heading", 0) < 0.5 and v.get("ov_fd_roll", 0) < 0.5

    def wait_steady(self, secs, timeout):
        end, since = time.time() + timeout, None
        while time.time() < end and not self.stopped():
            v = self.fresh()
            if v and self.steady(v):
                since = since or time.time()
                if time.time() - since >= secs:
                    return True, v
            else:
                since = None
            time.sleep(0.1)
        return False, self.sim.get()[0]

    def hold(self, writes, flag, secs, series, phase):
        """Write `writes` (name -> value) at 10 Hz for secs with `flag` set.
        Append a 2 Hz sample to series.  Returns the last value seen."""
        end, last_s = time.time() + secs, 0.0
        v = {}
        while time.time() < end and not self.stopped():
            self.sim.dref(flag, 1)
            for name, val in writes.items():
                self.sim.dref(name, val)
            time.sleep(0.1)
            v = self.sim.get()[0]
            if time.time() - last_s >= 0.5:
                last_s = time.time()
                series.append({"phase": phase, "t": round(last_s, 2),
                               **{k: round(v[k], 3) for k in ("roll", "hdg_mag", "trk", "hmode", "servos",
                                                              "gpss", "crs", "hdef", "hdef_ind", "hsi_hdef",
                                                              "steer", "fd_roll", "fd_roll_ind", "ov_gps",
                                                              "ov_nav_heading", "ov_fd_roll", "dest", "dme")
                                  if k in v}})
        return v

    def step(self, name):
        ok, v0 = self.wait_steady(SETTLE_S, 600)
        if not ok:
            self.record({"step": name, "result": "NOT_RUN", "why": "no steady coupled leg",
                         "v": {k: round(x, 3) for k, x in v0.items()}})
            return False
        # X-Plane: magnetic = true + magnetic_variation (variation is east-negative)
        trk_mag0 = (v0["trk"] + v0.get("magvar", 0.0)) % 360.0
        crs0 = v0["crs"]
        series = []
        if name == "gps_dev":
            flag, field, want, side = FLAGS["gps"], "hdef", DEV_DOTS, +1
            writes = {"sim/cockpit/radios/gps_course_degtm": crs0, "sim/cockpit/radios/gps_hdef_dot": DEV_DOTS}
        elif name == "gps_crs":
            flag, field, want, side = FLAGS["gps"], "crs", (crs0 + CRS_OFF) % 360.0, +1
            writes = {"sim/cockpit/radios/gps_course_degtm": want, "sim/cockpit/radios/gps_hdef_dot": 0.0}
        elif name == "nav_steer":
            want = (v0["hdg_mag"] + STEER_OFF) % 360.0
            flag, field, side = FLAGS["nav_heading"], "steer", +1
            writes = {"sim/cockpit/autopilot/nav_steer_deg_mag": want}
        elif name == "fd_roll":
            flag, field, want, side = FLAGS["fd_roll"], "fd_roll", FD_ROLL, +1
            writes = {"sim/cockpit/autopilot/flight_director_roll": FD_ROLL}
        else:
            self.record({"step": name, "result": "NOT_RUN", "why": "unknown step"})
            return True
        self.log("step", name, "start", {"crs0": round(crs0, 2), "trk_mag0": round(trk_mag0, 2),
                                         "hdg_mag0": round(v0["hdg_mag"], 2), "roll0": round(v0["roll"], 2)})
        t0 = time.time()
        try:
            if name == "fd_roll":
                self.hold(writes, flag, FD_HOLD_S, series, "cmd")
                self.hold({"sim/cockpit/autopilot/flight_director_roll": 0.0}, flag, 4.0, series, "zero")
            else:
                self.hold(writes, flag, HOLD_S, series, "cmd")
        finally:
            self.clear_flags(name)
        t1 = time.time()
        renav = None
        time.sleep(1.0)
        va = self.sim.get()[0]
        if int(round(va.get("hmode", 2))) != 2 and int(round(va.get("servos", 0))) == 1:
            # the step knocked the autopilot out of NAV: put it back as the driver does
            self.sim.dref("sim/cockpit2/radios/actuators/HSI_source_select_pilot", 2)
            self.sim.cmnd("sim/autopilot/NAV")
            time.sleep(3.0)
            renav = {"hmode_before": va.get("hmode"), "hmode_after": self.sim.get()[0].get("hmode")}
            self.log("re-NAV", renav)
        cmd = [s for s in series if s["phase"] == "cmd"]
        # took: the written field read back at the written value on most samples, and the flag read 1
        def at(s):
            x = s.get(field)
            if x is None:
                return False
            return abs(wrap(x - want)) < 1.0 if field in ("crs", "steer") else abs(x - want) < 0.1
        # The field's read-back alone decides: without the override the sim
        # rewrites it every frame.  The flag's own read-back is reported beside.
        took_n = sum(1 for s in cmd[2:] if at(s))
        ov = "ov_" + {"hdef": "gps", "crs": "gps", "steer": "nav_heading", "fd_roll": "fd_roll"}[field]
        flag_n = sum(1 for s in cmd if s.get(ov, 0) > 0.5)
        took = len(cmd) > 4 and took_n >= 0.8 * (len(cmd) - 2)
        roll_max = max((side * s["roll"] for s in cmd if "roll" in s), default=0.0) - side * v0["roll"]
        trk_dev = [side * wrap(s["trk"] - v0["trk"]) for s in cmd if "trk" in s]
        trk_max = max(trk_dev, default=0.0)
        stayed = all(int(round(s.get("hmode", -1))) == 2 and int(round(s.get("servos", 0))) == 1 for s in cmd)
        followed = roll_max >= FOLLOW_ROLL and trk_max >= FOLLOW_TRK and stayed
        # recovery: back on X-Plane's own path
        ok_back, vb = self.wait_steady(SETTLE_S, SETTLE_MAX_S)
        rec = {"step": name, "result": "FOLLOWED" if took and followed else
               ("NOT_FOLLOWED" if took else "DID_NOT_TAKE"),
               "flag": flag, "field": field, "want": round(want, 3), "took_samples": took_n, "flag_samples": flag_n,
               "cmd_samples": len(cmd), "roll0": round(v0["roll"], 2), "roll_toward_max": round(roll_max, 2),
               "trk0": round(v0["trk"], 2), "trk_toward_max": round(trk_max, 2), "stayed_nav": stayed,
               "crs0": round(crs0, 2), "hdg_mag0": round(v0["hdg_mag"], 2), "gpss0": v0.get("gpss"),
               "is_gpss0": v0.get("is_gpss"), "t0": round(t0, 2), "t1": round(t1, 2),
               "renav": renav, "recovered": ok_back, "recover_s": round(time.time() - t1, 1), "series": series}
        self.record(rec)
        return True

    def main(self):
        threading.Thread(target=self.sim.run, args=(self.stop,), daemon=True).start()
        self.log("start; waiting for X-Plane; steps", self.steps)
        end = time.time() + 3600
        while time.time() < end and not self.stopped():
            v = self.fresh()
            if v and self.coupled(v):
                break
            time.sleep(0.5)
        else:
            self.record({"step": "live", "result": "NOT_RUN", "why": "never coupled"})
            return
        v = self.sim.get()[0]
        self.record({"step": "live", "result": "PASS", "v": {k: round(x, 3) for k, x in v.items()}})
        for name in self.steps:
            if self.stopped():
                break
            if not self.step(name):
                break
        open(os.path.join(self.d, "FINISHED"), "w").close()
        self.log("finished")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--xp", required=True, help="X-Plane host; no default (AER-5856)")
    ap.add_argument("--port", type=int, default=49000)
    ap.add_argument("--steps", default="all")
    a = ap.parse_args()
    r = Run(a)
    try:
        r.main()
    except Exception as e:
        r.record({"step": "error", "result": "ERROR", "error": f"{type(e).__name__}: {e}"})
    finally:
        r.clear_flags("exit")
    # keep logging truth until session.sh stop
    while not r.stopped():
        time.sleep(1)
    r.clear_flags("stop")
    r.stop.set()
