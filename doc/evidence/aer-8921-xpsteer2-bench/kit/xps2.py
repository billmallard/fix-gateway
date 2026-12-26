"""xps2.py -- bench side of XPSTEER2 (AER-8921, fix-gateway#627): a gateway
that steers X-Plane's needle (XPSTEER1) dies, and xplane-fpl-bridge 0.2.0
clears override_gps.

Runs on the Beelink beside the bench's own fixgw. It starts a private gateway
(netfix 3598, the xplane plugin with its steer adapter, and the crossfill in
cases B and C) from the tree in --fgw, writes the guidance keys the steer
adapter flies (FPLSTATE, FPLCRS, FPLCDI, FPLTF, GPSSRC 0) over netfix at
5 Hz, couples X-Plane's autopilot by CMND, and logs X-Plane's own view at
10 Hz (strip.csv): override_gps, the GPS course and deviation, roll, the
autopilot's modes.

  ready   (sim paused, before GO): the bench gateway kept off X-Plane's
          needle and off the bridge: GPSSRC 1, XFILL 0, NAVSRC 2 (put back by
          bench.sh down from initial.json). X-Plane's autopilot coupled in
          HDG and ALT, HSI on GPS, throttle 0.85 re-sent every second.
          Writes READY; orchestrate.sh releases the session and writes GO.
  A       crossfill off (no link, no heartbeat): steering, NAV on our
          needle, then SIGKILL. Expected: override_gps stays 1 (the
          residual, and every gateway before XPSTEER2). The kit then clears
          it itself.
  B       crossfill on, the gateway's hb says steer 1, then SIGSTOP: the
          link stays open and goes silent. Expected: the plugin clears
          override_gps about watchdog_ms (2 s) after the last line.
  C       crossfill on, then SIGKILL: the link drops. Expected: cleared at
          once.

The needle is a straight leg through a point 0.3 nm right of the aircraft
at the case's start, on its track, 1 nm full scale: what the engine would
write for such a leg. It is the kit's, not the flight plan engine's; the
watchdog is about the flag, whoever computed the needle.
"""
import argparse
import csv
import json
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DREFS = [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
    ("roll", "sim/flightmodel/position/true_phi"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("nav_status", "sim/cockpit2/autopilot/nav_status"),
    ("alt_status", "sim/cockpit2/autopilot/altitude_hold_status"),
    ("hsi_source", "sim/cockpit2/radios/actuators/HSI_source_select_pilot"),
    ("hsi_signal", "sim/cockpit2/radios/indicators/hsi_display_horizontal_pilot"),
    ("ov", "sim/operation/override/override_gps"),
    ("gps_crs", "sim/cockpit/radios/gps_course_degtm"),
    ("gps_hdef", "sim/cockpit/radios/gps_hdef_dot"),
    ("fromto", "sim/cockpit/radios/gps_fromto"),
    ("paused", "sim/time/paused"),
    ("thr", "sim/cockpit2/engine/actuators/throttle_ratio_all"),
]
RREF_BASE = 9400
THROTTLE = 0.85         # XPNAV1 run 1: one write did not hold the SR22's speed
OFFSET_NM = 0.3         # the leg starts this far right of the aircraft
FULL_SCALE_NM = 1.0
WATCH_S = 15.0          # after each kill or stop


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class NFX:
    """Netfix line client; a fresh socket after any error, short timeouts so a
    stopped gateway never stalls the caller for long."""

    def __init__(self, port, host="127.0.0.1", timeout=1.0):
        self.addr, self.timeout = (host, port), timeout
        self.f = self.s = None
        self.lock = threading.Lock()

    def cmd(self, line):
        with self.lock:
            try:
                if self.f is None:
                    self.s = socket.create_connection(self.addr, timeout=self.timeout)
                    self.f = self.s.makefile("rwb")
                self.f.write((line + "\n").encode())
                self.f.flush()
                while True:
                    r = self.f.readline().decode()
                    if not r:
                        raise OSError("closed")
                    if r.startswith(line[:2]):
                        return r.strip()
            except Exception as e:
                try:
                    self.s.close()
                except Exception:
                    pass
                self.f = self.s = None
                return "ERR:%s" % type(e).__name__

    def read(self, key):
        p = self.cmd("@r" + key).split(";")
        return p[1] if len(p) > 1 else p[0]

    def write(self, key, value):
        return self.cmd("@w%s;%s" % (key, value))


class Probe:
    def __init__(self, a):
        self.a = a
        self.dir = os.path.abspath(a.dir)
        self.v, self.v_t = {}, 0.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", a.rref_port))
        self.sock.settimeout(0.5)
        self.bench = NFX(a.bench_port, timeout=3.0)
        self.gw = NFX(a.gw_port)
        self.case = "-"
        self.event = ""
        self.proc = None
        self.leg = None             # (lat0, lon0, course_true)
        self.written = (None, None)
        self.steer_on = False
        self.lock = threading.Lock()

    # --- logging --------------------------------------------------------------
    def log(self, *parts):
        line = "%s %s" % (now(), " ".join(str(p) for p in parts))
        print(line, flush=True)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")

    def step(self, name, ok, **detail):
        rec = {"t": now(), "step": name, "ok": bool(ok)}
        rec.update(detail)
        with open(os.path.join(self.dir, "steps.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        self.log("STEP", "PASS" if ok else "FAIL", name, json.dumps(detail))
        return ok

    def mark(self, event):
        with self.lock:
            self.event = event
        self.log("EVENT", self.case, event)

    def stopped(self):
        return os.path.exists(os.path.join(self.dir, "STOP"))

    def wait(self, cond, timeout, every=0.1):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.stopped():
                return False
            if cond():
                return True
            time.sleep(every)
        return False

    # --- X-Plane --------------------------------------------------------------
    def send(self, pkt):
        self.sock.sendto(pkt, (self.a.xp, self.a.xp_port))

    def dref(self, path, value):
        self.send(struct.pack("<4sxf500s", b"DREF", float(value), path.encode()))

    def cmnd(self, path):
        self.send(b"CMND\x00" + path.encode() + b"\x00")
        self.log("CMND", path)

    def rref(self):
        last = 0.0
        while not self.stopped():
            if time.time() - last > 5.0:
                for i, (_n, path) in enumerate(DREFS):
                    self.send(struct.pack("<4sxii400s", b"RREF", 10, RREF_BASE + i, path.encode()))
                last = time.time()
            try:
                data, _ = self.sock.recvfrom(8192)
            except socket.timeout:
                continue
            if not data.startswith(b"RREF"):
                continue
            for off in range(5, len(data) - 7, 8):
                idx, val = struct.unpack("<if", data[off:off + 8])
                if RREF_BASE <= idx < RREF_BASE + len(DREFS):
                    self.v[DREFS[idx - RREF_BASE][0]] = val
            self.v_t = time.time()
        for i, (_n, path) in enumerate(DREFS):
            self.send(struct.pack("<4sxii400s", b"RREF", 0, RREF_BASE + i, path.encode()))

    def x(self, name):
        return self.v.get(name)

    def xp_live(self):
        return time.time() - self.v_t < 2.0

    # --- the needle -----------------------------------------------------------
    def set_leg(self):
        lat, lon, trk = self.x("lat"), self.x("lon"), self.x("trk")
        c = math.radians(trk)
        # OFFSET_NM to the right of the aircraft, across its track
        de, dn = OFFSET_NM * math.cos(c), -OFFSET_NM * math.sin(c)
        lat0 = lat + dn / 60.0
        lon0 = lon + de / (60.0 * math.cos(math.radians(lat)))
        self.leg = (lat0, lon0, trk)
        self.log("LEG", "through %.5f %.5f, true course %.1f, mag %.1f"
                 % (lat0, lon0, trk, (trk + (self.x("magvar") or 0.0)) % 360.0))

    def needle(self):
        """(course mag, CDI +/-1, + = needle right) for the kit's leg, now."""
        if self.leg is None or self.x("lat") is None:
            return None, None
        lat0, lon0, crs = self.leg
        dn = (self.x("lat") - lat0) * 60.0
        de = (self.x("lon") - lon0) * 60.0 * math.cos(math.radians(lat0))
        c = math.radians(crs)
        xtk_right = de * math.cos(c) - dn * math.sin(c)
        cdi = max(-1.0, min(1.0, -xtk_right / FULL_SCALE_NM))
        return (crs + (self.x("magvar") or 0.0)) % 360.0, cdi

    def guidance(self):
        """5 Hz: the keys the steer adapter flies, to the private gateway."""
        while not self.stopped():
            if self.steer_on and self.proc is not None and self.proc.poll() is None:
                crs, cdi = self.needle()
                if crs is not None:
                    self.gw.write("GPSSRC", 0)
                    self.gw.write("FPLSTATE", 3)
                    self.gw.write("FPLTF", 1)
                    self.gw.write("FPLCRS", "%.2f" % crs)
                    self.gw.write("FPLCDI", "%.4f" % cdi)
                    self.written = (crs, cdi)
            time.sleep(0.2)

    # --- the strip ------------------------------------------------------------
    def strip(self):
        path = os.path.join(self.dir, "strip.csv")
        cols = ["t", "t_rel", "case", "event", "gw_pid", "gw_state"] + [n for n, _ in DREFS] + \
               ["written_crs", "written_cdi", "true_cdi"]
        new = not os.path.exists(path)
        t0 = time.time()
        last_thr = 0.0
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(cols)
            while not self.stopped():
                if time.time() - last_thr >= 1.0 and self.a.throttle:
                    self.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
                    self.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
                    last_thr = time.time()
                with self.lock:
                    ev, self.event = self.event, ""
                p = self.proc
                if p is None:
                    st = "-"
                elif p.poll() is not None:
                    st = "dead"
                else:
                    st = self.gw_state
                _c, tcdi = self.needle()
                row = ["%.3f" % time.time(), "%.2f" % (time.time() - t0), self.case, ev,
                       p.pid if p else "", st]
                row += ["" if self.x(n) is None else "%.4f" % self.x(n) for n, _ in DREFS]
                row += ["" if self.written[0] is None else "%.2f" % self.written[0],
                        "" if self.written[1] is None else "%.4f" % self.written[1],
                        "" if tcdi is None else "%.4f" % tcdi]
                w.writerow(row)
                f.flush()
                time.sleep(0.1)

    # --- the private gateway --------------------------------------------------
    def gateway_up(self, crossfill):
        w = os.path.join(self.dir, "gw-" + self.case)
        shutil.rmtree(w, ignore_errors=True)
        shutil.copytree(os.path.join(self.a.fgw, "src", "fixgw", "config"), os.path.join(w, "config"))
        cfg = os.path.join(w, "config")
        shutil.copy(os.path.join(HERE, "gw", "preferences.yaml.custom"), cfg)
        shutil.copy(os.path.join(HERE, "gw", "xps2_netfix.yaml"), os.path.join(cfg, "connections"))
        raw = os.path.join(self.dir, "raw-%s.jsonl" % self.case)
        text = open(os.path.join(HERE, "gw", "xps2_xplane.yaml")).read()
        text = text.replace("@XP@", self.a.xp).replace("@CROSSFILL@", "true" if crossfill else "false")
        text = text.replace("@RAWLOG@", raw)
        open(os.path.join(cfg, "connections", "xps2_xplane.yaml"), "w").write(text)
        for f in ("flightplan_state.json",):
            if os.path.exists(os.path.join(cfg, f)):
                os.remove(os.path.join(cfg, f))
        env = dict(os.environ, PYTHONPATH=os.path.join(self.a.fgw, "src"))
        env.pop("INVOCATION_ID", None)
        out = open(os.path.join(w, "gateway.log"), "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-c", "import sys; from fixgw.server import main; sys.exit(main())",
             "--config-file", os.path.join(cfg, "default.yaml")],
            cwd=w, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True)
        self.gw_state = "up"
        with open(os.path.join(self.dir, "gateway.pid"), "w") as f:
            f.write("%d\n" % self.proc.pid)
        self.log("GATEWAY", self.case, "pid", self.proc.pid, "crossfill", crossfill)
        ok = self.wait(lambda: self.gw.read("GPSSRC") not in ("",) and not
                       self.gw.read("GPSSRC").startswith("ERR"), 30, 0.5)
        if ok and crossfill:
            self.gw.write("XFILL", 1)
        return ok

    def gateway_signal(self, sig, name):
        os.kill(self.proc.pid, sig)
        self.gw_state = name
        self.mark(name)

    def gateway_reap(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    os.kill(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                self.proc.wait(5)
            self.log("GATEWAY", self.case, "pid", self.proc.pid, "gone, rc", self.proc.returncode)
        self.steer_on = False
        self.proc = None

    def hb_steer_seen(self):
        """The crossfill's raw log holds an hb to the plugin with steer 1."""
        path = os.path.join(self.dir, "raw-%s.jsonl" % self.case)
        try:
            text = open(path).read()
        except OSError:
            return False
        return re.search(r'\\"op\\": \\"hb\\", \\"steer\\": 1', text) is not None

    def hello_watchdog(self):
        path = os.path.join(self.dir, "raw-%s.jsonl" % self.case)
        try:
            for line in open(path):
                r = json.loads(line)
                if r.get("dir") == "in" and '"hello"' in r.get("line", ""):
                    return json.loads(r["line"])
        except (OSError, ValueError):
            pass
        return None

    def bench_guard(self):
        """The bench gateway off the needle and the bridge. A fixgw restart
        (sitlbench's switch at the session's start) would lose the writes."""
        if not self.a.bench:
            return {}
        got = {k: self.bench.read(k) for k in ("GPSSRC", "XFILL", "NAVSRC")}
        want = {"GPSSRC": 1, "XFILL": 0, "NAVSRC": 2}
        for k, v in want.items():
            if num(got[k]) != v:
                self.log("bench guard:", k, "read", got[k], "-> write", v, self.bench.write(k, v))
        return got

    # --- the session ----------------------------------------------------------
    def ready(self):
        if not self.wait(lambda: self.xp_live() and self.x("lat") is not None, 180, 0.5):
            return self.step("ready: X-Plane answers RREF", False)
        got, held = {}, True
        if self.a.bench:
            init = {k: self.bench.read(k) for k in ("GPSSRC", "NAVSRC", "XFILL", "FPLSTATE")}
            bad = [k for k, v in init.items() if v.startswith("ERR")]
            if bad:
                return self.step("ready: the bench gateway answers netfix", False, initial=init)
            with open(os.path.join(self.dir, "initial.json"), "w") as f:
                json.dump(init, f)
            self.log("bench initial", json.dumps(init))
            for k, v in (("GPSSRC", 1), ("XFILL", 0), ("NAVSRC", 2)):
                self.log("bench write", k, v, self.bench.write(k, v))
            got = {k: self.bench.read(k) for k in ("GPSSRC", "XFILL", "NAVSRC")}
            held = num(got["GPSSRC"]) == 1 and num(got["XFILL"]) == 0 and num(got["NAVSRC"]) == 2
        self.dref("sim/cockpit2/radios/actuators/HSI_source_select_pilot", 2)
        self.cmnd("sim/autopilot/servos_on")
        self.cmnd("sim/autopilot/heading_sync")
        time.sleep(0.5)
        if self.x("hmode") != 1:
            self.cmnd("sim/autopilot/heading")
        self.dref("sim/cockpit2/autopilot/altitude_dial_ft", 7000)
        if self.x("alt_status") != 2:
            self.cmnd("sim/autopilot/altitude_hold")
        ok = self.wait(lambda: self.x("servos") == 1 and self.x("hsi_source") == 2, 20, 0.5)
        self.step("ready: bench gateway off the needle and the bridge, X-Plane coupled HDG/ALT, HSI on GPS",
                  bool(ok and held), bench_now=got, ov=self.x("ov"), servos=self.x("servos"),
                  hsi_source=self.x("hsi_source"))
        open(os.path.join(self.dir, "READY"), "w").write(now() + "\n")
        return bool(ok and held)

    def go(self):
        if not self.a.dry:
            self.log("waiting for GO")
            if not self.wait(lambda: os.path.exists(os.path.join(self.dir, "GO")), 1200, 1.0):
                return self.step("GO", False, why="no GO in 20 min")
        ok = self.wait(lambda: self.x("paused") == 0, 30, 0.5)
        time.sleep(8.0)           # let the air start settle under HDG/ALT
        return self.step("GO: flying", ok, ias=self.x("ias"), roll=self.x("roll"))

    def steer_and_couple(self):
        """Private gateway up and steering, X-Plane's NAV on our needle."""
        self.set_leg()
        self.steer_on = True
        steering = self.wait(lambda: self.x("ov") == 1, 15, 0.1)
        if not steering:
            return self.step("%s: the private gateway steers (override_gps 1)" % self.case, False,
                             ov=self.x("ov"), gw_log=self.gw_tail())
        if (self.x("nav_status") or 0) < 1:
            self.cmnd("sim/autopilot/NAV")
        captured = self.wait(lambda: self.x("nav_status") == 2, 90, 0.2)
        time.sleep(10.0)
        return self.step("%s: steering, NAV on our needle" % self.case, True, captured=bool(captured),
                         nav_status=self.x("nav_status"), ov=self.x("ov"), gps_hdef=self.x("gps_hdef"),
                         written_cdi=self.written[1], roll=self.x("roll"))

    def gw_tail(self):
        try:
            return open(os.path.join(self.dir, "gw-" + self.case, "gateway.log")).read()[-600:]
        except OSError:
            return ""

    def watch(self, expect_clear, limit_s):
        """After the signal: when does X-Plane's override_gps read 0?"""
        t0 = time.time()
        cleared = self.wait(lambda: self.x("ov") == 0, WATCH_S, 0.05)
        dt = time.time() - t0 if cleared else None
        if cleared:
            self.mark("override_gps 0")
            time.sleep(max(0.0, WATCH_S - dt))
        ok = (cleared and dt <= limit_s) if expect_clear else not cleared
        return ok, dt

    def case_a(self):
        self.case = "A"
        self.bench_guard()
        if not self.gateway_up(crossfill=False):
            return self.step("A: private gateway up", False, gw_log=self.gw_tail())
        if not self.steer_and_couple():
            return False
        ok, dt = self.watch_after(signal.SIGKILL, "SIGKILL", expect_clear=False, limit_s=None)
        self.step("A: crossfill off, SIGKILL: override_gps stays 1 (the residual)", ok,
                  cleared_after_s=dt, ov=self.x("ov"), gps_hdef=self.x("gps_hdef"),
                  nav_status=self.x("nav_status"), roll=self.x("roll"))
        self.gateway_reap()
        for _ in range(3):
            self.dref("sim/operation/override/override_gps", 0)
        self.mark("kit wrote override_gps 0")
        self.wait(lambda: self.x("ov") == 0, 5, 0.1)
        return True

    def watch_after(self, sig, name, expect_clear, limit_s):
        self.gateway_signal(sig, name)
        return self.watch(expect_clear, limit_s if limit_s is not None else WATCH_S)

    def case_bc(self, case, sig, name, limit_s):
        self.case = case
        self.bench_guard()
        if not self.gateway_up(crossfill=True):
            return self.step("%s: private gateway up" % case, False, gw_log=self.gw_tail())
        if not self.steer_and_couple():
            return False
        hello = self.hello_watchdog()
        armed = self.wait(self.hb_steer_seen, 10, 0.2)
        if not (armed and hello and hello.get("watchdog_ms")):
            self.step("%s: the plugin offers the watchdog and hears hb steer 1" % case, False,
                      hello=hello, hb_steer_seen=armed)
            return False
        self.step("%s: the plugin offers the watchdog and hears hb steer 1" % case, True,
                  plugin=hello.get("plugin"), watchdog_ms=hello.get("watchdog_ms"))
        time.sleep(1.5)
        ok, dt = self.watch_after(sig, name, expect_clear=True, limit_s=limit_s)
        self.step("%s: %s: override_gps 0 within %.1f s" % (case, name, limit_s), ok,
                  cleared_after_s=None if dt is None else round(dt, 2), ov=self.x("ov"),
                  gps_hdef=self.x("gps_hdef"), nav_status=self.x("nav_status"), roll=self.x("roll"))
        self.gateway_reap()
        return True

    def run(self):
        self.log("start pid", os.getpid(), "args", json.dumps(vars(self.a)))
        self.gw_state = "-"
        for fn in (self.rref, self.strip, self.guidance):
            threading.Thread(target=fn, daemon=True).start()
        try:
            if self.ready() and self.go():
                if self.case_a():
                    # B: SIGSTOP. The last line was at most 1 s before (hb at 1 Hz),
                    # so the flag must clear within watchdog_ms of the stop, plus
                    # the plugin's 10 Hz loop and X-Plane's RREF period.
                    if self.case_bc("B", signal.SIGSTOP, "SIGSTOP", 2.5):
                        self.case_bc("C", signal.SIGKILL, "SIGKILL", 1.0)
        except Exception as e:
            self.step("exception", False, why=repr(e))
        finally:
            self.gateway_reap()
            for _ in range(3):
                self.dref("sim/operation/override/override_gps", 0)
            if (self.x("nav_status") or 0) >= 1:
                self.cmnd("sim/autopilot/heading")      # out of NAV, back to HDG
        self.case = "-"
        open(os.path.join(self.dir, "DONE"), "w").write(now() + "\n")
        self.log("done")
        while not self.stopped():
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--fgw", required=True, help="fix-gateway tree with src/ (dev with #700)")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--rref-port", type=int, default=49097)
    ap.add_argument("--gw-port", type=int, default=3598)
    ap.add_argument("--bench-port", type=int, default=3490)
    ap.add_argument("--no-bench", dest="bench", action="store_false",
                    help="dry run: leave the bench gateway alone")
    ap.add_argument("--no-throttle", dest="throttle", action="store_false")
    ap.add_argument("--dry", action="store_true", help="no GO wait")
    Probe(ap.parse_args()).run()


if __name__ == "__main__":
    main()
