#!/usr/bin/env python3
"""AER-7864 (BRF58): put X-Plane's GPS into OBS through VTU and back out,
and log both sides.  Runs on the Beelink, detached, from session.sh start.
Stdlib only.

    obs58.py <dir> --xp <x-plane host>

Three outputs in <dir>:
  truth.jsonl  X-Plane's own values from this script's RREF socket (10 Hz),
               independent of the gateway under test.
  bus.csv      the private gateway's keys (netfix 3493) at 5 Hz, value and
               flags: what the xplane plugin made of the same datarefs.
  steps.jsonl  each pilot step, PASS or FAIL, with what was seen.

The pilot steps, each armed after the one before it:
  arm      on V27 HENER->VTU, TO VTU, within ARM_NM of it, sequencing normal,
           for 5 s running.
  obs_on   the G1000 PFD softkey that sets gps_sequencing to 1, probed (see
           set_obs): X-Plane has no G1000 OBS command.
  obs_crs  step the OBS course to OBS_CRS with g1000n1_crs_up/down, one press
           per read-back; DREF gps_obs_degm only if the presses do nothing.
  from     gps_fromto reads 2 (FROM) for 2 s with OBS still on.
  obs_off  FROM_HOLD_S later, the same OBS command again, until
           gps_sequencing reads 0.  The driver aborts a coupled flight that
           opens from its active fix by 1 nm over 60 s, so this must come
           well inside that.
  after    60 s of what X-Plane does next.
"""
import argparse
import json
import math
import os
import socket
import struct
import threading
import time

VTU = (34.11506389, -119.0495)
HENER = (34.33106389, -119.22768889)
LEG_CRS = 134.2          # HENER->VTU, magnetic, from the route block
OBS_CRS = 144.0          # 10 deg off the leg, so both CDIs carry a deflection
ARM_NM = 6.0
FROM_HOLD_S = 3.0      # night 3: cancel early, to watch what X-Plane does next before the driver guard

DREFS = [
    "sim/flightmodel/position/latitude",
    "sim/flightmodel/position/longitude",
    "sim/cockpit/radios/gps_sequencing",
    "sim/cockpit/radios/gps_obs_degm",
    "sim/cockpit/radios/gps_course_degtm",
    "sim/cockpit/radios/gps_hdef_dot",
    "sim/cockpit/radios/gps_fromto",
    "sim/flightmodel/position/groundspeed",
    "sim/flightmodel/position/magnetic_variation",
    "sim/cockpit2/radios/actuators/HSI_source_select_pilot",
    "sim/cockpit/gps/destination_index",
    "sim/cockpit2/autopilot/heading_mode",
    "sim/cockpit2/radios/indicators/gps_dme_distance_nm",
    "sim/cockpit2/radios/indicators/gps_xtk",
    "sim/flightmodel/position/hpath",
]
NAMES = ["lat", "lon", "seq", "obs_crs", "crs", "hdef", "fromto", "gs_ms", "magvar", "hsi_src",
         "dest", "hmode", "dme", "xtk", "trk"]
BUS_KEYS = ["LAT", "LONG", "GS", "TRACK", "MAGVAR", "ALT", "EXTCRS", "EXTCDI", "EXTTF", "EXTSEQ", "EXTOBSCRS"]


def nm(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(min(1.0, h)))


class Sim:
    """This script's own RREF subscription, CMND and DREF to X-Plane."""

    def __init__(self, host, out):
        self.addr = (host, 49000)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("0.0.0.0", 0))
        self.s.settimeout(0.5)
        self.v = {}
        self.t = 0.0          # time of the last reply
        self.n = 0            # replies so far
        self.out = open(out, "a")
        self.lock = threading.Lock()
        self.subscribe()

    def subscribe(self, hz=10):
        for i, d in enumerate(DREFS):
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
                data, _ = self.s.recvfrom(4096)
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
            self.out.write(json.dumps({"t": round(now, 3), **{k: round(x, 6) for k, x in snap.items()}}) + "\n")
            self.out.flush()

    def get(self):
        with self.lock:
            return dict(self.v), self.t, self.n


def bus_logger(path, stop, port=3493):
    """Poll the private gateway's keys at 5 Hz; reconnect on any error."""
    sock = f = None
    with open(path, "a") as out:
        if out.tell() == 0:
            out.write("t," + ",".join(f"{k},{k}_f" for k in BUS_KEYS) + "\n")
        while not stop.is_set():
            t0 = time.time()
            try:
                if f is None:
                    sock = socket.create_connection(("127.0.0.1", port), timeout=3)
                    f = sock.makefile("rwb")
                cells = []
                for k in BUS_KEYS:
                    f.write(f"@r{k}\n".encode())
                    f.flush()
                    while True:
                        r = f.readline().decode()
                        if not r:
                            raise OSError("closed")
                        if r.startswith("@r"):
                            break
                    p = r.strip().split(";")
                    cells += [p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else ""]
                out.write("%.3f," % t0 + ",".join(cells) + "\n")
                out.flush()
            except Exception:
                try:
                    sock.close()
                except Exception:
                    pass
                sock = f = None
                time.sleep(1.0)
            time.sleep(max(0.0, 0.2 - (time.time() - t0)))


class Run:
    def __init__(self, a):
        self.d = a.dir
        self.stop = threading.Event()
        self.sim = Sim(a.xp, os.path.join(a.dir, "truth.jsonl"))
        self.obs_cmd = None

    def log(self, *x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        with open(os.path.join(self.d, "obs58.log"), "a") as f:
            f.write(line + "\n")

    def step(self, name, ok, **kw):
        rec = {"t": round(time.time(), 3), "step": name, "result": "PASS" if ok else "FAIL", **kw}
        with open(os.path.join(self.d, "steps.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        self.log(name, rec["result"], kw)
        return ok

    def stopped(self):
        return os.path.exists(os.path.join(self.d, "STOP"))

    def wait(self, cond, timeout, fresh=True):
        """Poll cond(v) on each new reply until True or timeout -> (ok, v)."""
        end = time.time() + timeout
        n0 = -1
        v = {}
        while time.time() < end and not self.stopped():
            v, t, n = self.sim.get()
            if n != n0 and v and (not fresh or time.time() - t < 1.0):
                n0 = n
                if cond(v):
                    return True, v
            time.sleep(0.02)
        return False, v

    def held(self, cond, secs, timeout):
        """cond true on every reply for secs running, within timeout."""
        end = time.time() + timeout
        since = None
        while time.time() < end and not self.stopped():
            ok, v = self.wait(cond, 1.0)
            if ok:
                since = since or time.time()
                if time.time() - since >= secs:
                    return True, v
            else:
                since = None
        return False, self.sim.get()[0]

    def snap(self, v):
        keys = ("seq", "obs_crs", "crs", "hdef", "fromto", "dest", "hmode", "hsi_src", "dme", "xtk")
        out = {k: round(v[k], 3) for k in keys if k in v}
        if "probe" in v:
            out["probe"] = v["probe"]
        if "lat" in v and "lon" in v:
            out["vtu_nm"] = round(nm((v["lat"], v["lon"]), VTU), 3)
        return out

    def set_obs(self, on):
        """OBS on or off.  Off presses whatever turned it on.  On: night 1
        (2026-12-12) showed neither sim/GPS/g1000n1_obs nor g430n1_obs moves
        gps_sequencing on the bench SR22 (it has no GNS, and the G1000's OBS
        is a PFD softkey), so probe the softkeys: 5 (OBS on the classic
        G1000), 4 (OBS on the NXi), 6.  A key that moves the HSI source is the
        CDI key: press it round back to GPS (2) and try the key to its left,
        which is OBS on both layouts.  At most PROBE_PRESSES presses in all."""
        want = 1 if on else 0
        if self.obs_cmd:
            self.sim.cmnd(self.obs_cmd)
            ok, v = self.wait(lambda v: int(round(v.get("seq", -1))) == want, 5.0)
            return ok, self.obs_cmd, v
        queue, tried, presses, probe = [5, 4, 6], set(), 0, []
        while queue and presses < 8 and not self.stopped():
            k = queue.pop(0)
            if k in tried:
                continue
            tried.add(k)
            cmd = "sim/GPS/g1000n1_softkey%d" % k
            v0 = self.sim.get()[0]
            self.sim.cmnd(cmd)
            presses += 1
            ok, v = self.wait(lambda v: int(round(v.get("seq", -1))) == want
                              or int(round(v.get("hsi_src", 2))) != 2, 4.0)
            seen = {"key": k, "seq": v.get("seq"), "hsi_src": v.get("hsi_src"), "hmode": v.get("hmode")}
            probe.append(seen)
            self.log("probe", seen)
            if int(round(v.get("seq", -1))) == want:
                self.obs_cmd = cmd
                return True, cmd, dict(v, probe=probe)
            if int(round(v.get("hsi_src", 2))) != 2:
                # the CDI key: round to GPS again, then the key to its left
                for _ in range(3):
                    before = v.get("hsi_src")
                    self.sim.cmnd(cmd)
                    presses += 1
                    ok, v = self.wait(lambda w: w.get("hsi_src") != before, 3.0)
                    if int(round(v.get("hsi_src", -1))) == 2:
                        break
                self.log("probe: CDI key", k, "restored hsi_src", v.get("hsi_src"))
                probe.append({"cdi_key": k, "hsi_src_after": v.get("hsi_src")})
                if int(round(v.get("hsi_src", -1))) != 2:
                    return False, cmd, dict(v, probe=probe)
                queue.insert(0, k - 1)
        return False, "softkeys %s" % sorted(tried), dict(self.sim.get()[0], probe=probe)

    def set_course(self, target):
        def diff(v):
            return (target - v["obs_crs"] + 180.0) % 360.0 - 180.0
        presses, unmoved = 0, 0
        end = time.time() + 40
        v = self.sim.get()[0]
        while time.time() < end and not self.stopped():
            v = self.sim.get()[0]
            d = diff(v)
            if abs(d) < 0.5:
                return True, presses, "presses", v
            before = v["obs_crs"]
            self.sim.cmnd("sim/GPS/g1000n1_crs_up" if d > 0 else "sim/GPS/g1000n1_crs_down")
            presses += 1
            ok, v = self.wait(lambda w: abs(w["obs_crs"] - before) > 0.05, 1.5)
            unmoved = 0 if ok else unmoved + 1
            if unmoved >= 3:
                self.log("obs_crs: presses do not move gps_obs_degm; DREF", target)
                self.sim.dref("sim/cockpit/radios/gps_obs_degm", target)
                ok, v = self.wait(lambda w: abs(diff(w)) < 0.5, 3.0)
                return ok, presses, "dref", v
        return False, presses, "timeout", v

    def main(self):
        threading.Thread(target=self.sim.run, args=(self.stop,), daemon=True).start()
        threading.Thread(target=bus_logger, args=(os.path.join(self.d, "bus.csv"), self.stop), daemon=True).start()
        self.log("start; waiting for X-Plane")
        ok, v = self.wait(lambda v: all(k in v for k in NAMES[:7]), 1800)
        if not self.step("live", ok, **self.snap(v)):
            return
        # arm: past HENER, TO VTU within ARM_NM, sequencing normal, 5 s running
        def armed(v):
            p = (v["lat"], v["lon"])
            return (nm(p, VTU) <= ARM_NM and nm(p, HENER) > 5.0 and int(round(v["fromto"])) == 1
                    and int(round(v["seq"])) == 0)
        ok, v = self.held(armed, 5.0, 1800)
        if not self.step("arm", ok, **self.snap(v)):
            return
        ok, cmd, v = self.set_obs(True)
        if not self.step("obs_on", ok, cmd=cmd, **self.snap(v)):
            return
        ok, presses, how, v = self.set_course(OBS_CRS)
        self.step("obs_crs", ok, target=OBS_CRS, presses=presses, how=how, **self.snap(v))
        ok, v = self.held(lambda v: int(round(v["fromto"])) == 2 and int(round(v["seq"])) == 1, 2.0, 600)
        self.step("from", ok, **self.snap(v))
        t_from = time.time()
        while time.time() - t_from < FROM_HOLD_S and not self.stopped():
            time.sleep(0.2)
        v = self.sim.get()[0]
        self.log("before obs_off", self.snap(v))
        ok, cmd, v = self.set_obs(False)
        self.step("obs_off", ok, cmd=cmd, **self.snap(v))
        t_off = time.time()
        marks = []
        while time.time() - t_off < 120 and not self.stopped():
            time.sleep(2)
            marks.append(self.snap(self.sim.get()[0]))
        self.step("after", True, marks=marks)
        open(os.path.join(self.d, "FINISHED"), "w").close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--xp", required=True, help="X-Plane host; no default (AER-5856)")
    a = ap.parse_args()
    r = Run(a)
    try:
        r.main()
    except Exception as e:
        r.step("error", False, error=f"{type(e).__name__}: {e}")
    # keep logging until session.sh stop
    while not r.stopped():
        time.sleep(1)
    r.stop.set()
