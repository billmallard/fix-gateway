"""attw.py -- bench side of ATTWDOG1 (AER-9097, fix-gateway#773): a gateway
whose xplane_inner flies X-Plane's servos (ATTX1) dies, and
xplane-fpl-bridge 0.3.0 turns the servos off and clears the flight director
override.

Runs on the Beelink beside the bench's own fixgw. It starts a private gateway
(netfix 3598, xplane_inner, and the xplane plugin for its crossfill link in
cases B and C) from the tree in --fgw, writes ILCMD over netfix as the
guidance computer would (ENG, then ATT at 10 Hz), and logs X-Plane's own view
at 10 Hz (strip.csv): the three flight director overrides, the servos, the
flight director's pitch and bank, and the aircraft's pitch and roll.

  ready   (sim paused, before GO): the bench gateway kept off the bridge
          (XFILL 0, put back by bench.sh down from initial.json), so the
          private gateway's link is the plugin's only one. X-Plane's
          autopilot off; throttle 0.85 re-sent every second.
          Writes READY; orchestrate.sh releases the session and writes GO.
  A       crossfill off (no link, no heartbeat): engaged, then SIGKILL.
          Expected: the override and the servos stay on (the residual, and
          every gateway before ATTWDOG1). The kit then lets go itself.
  B       crossfill on, the gateway's hb says fd 1, then SIGSTOP: the link
          stays open and goes silent. Expected: the plugin turns the servos
          off and clears the override about watchdog_ms (2 s) after the
          last line.
  C       crossfill on, then SIGKILL: the link drops. Expected: at once.

The attitude commanded is the kit's (pitch PITCH, bank BANK), not the
guidance computer's; the watchdog is about the override, whoever wrote the
command.
"""
import argparse
import csv
import json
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
OVS = ("sim/operation/override/override_flightdir",
       "sim/operation/override/override_flightdir_ptch",
       "sim/operation/override/override_flightdir_roll")
DREFS = [
    ("ov", OVS[0]),
    ("ov_ptch", OVS[1]),
    ("ov_roll", OVS[2]),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("ap_mode", "sim/cockpit/autopilot/autopilot_mode"),
    ("fd_pitch", "sim/cockpit/autopilot/flight_director_pitch"),
    ("fd_roll", "sim/cockpit/autopilot/flight_director_roll"),
    ("pitch", "sim/flightmodel/position/true_theta"),
    ("roll", "sim/flightmodel/position/true_phi"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("elev_m", "sim/flightmodel/position/elevation"),
    ("paused", "sim/time/paused"),
    ("thr", "sim/cockpit2/engine/actuators/throttle_ratio_all"),
]
RREF_BASE = 9500
THROTTLE = 0.85         # XPNAV1 run 1: one write did not hold the SR22's speed
PITCH, BANK = 3.0, 12.0  # the held command: plainly not wings-level cruise
WATCH_S = 15.0          # after each kill or stop
SERVOS_OFF = "sim/autopilot/servos_fdir_off"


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
        self.gw_state = "-"
        self.commanding = False
        self.seq = int(time.time()) % 100000 * 10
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

    def held(self):
        """Any of the three overrides set, or the servos on."""
        return any((self.x(n) or 0) > 0.5 for n in ("ov", "ov_ptch", "ov_roll", "servos"))

    def let_go(self):
        """What the kit does when no one else will: servos off, overrides 0."""
        self.cmnd(SERVOS_OFF)
        for _ in range(3):
            for path in OVS:
                self.dref(path, 0)
            time.sleep(0.1)

    # --- the command ----------------------------------------------------------
    def ilcmd(self, what):
        self.seq += 1
        return self.gw.write("ILCMD", "%d %s" % (self.seq, what))

    def commands(self):
        """10 Hz: ATT to the private gateway, as the guidance computer sends it."""
        while not self.stopped():
            if self.commanding and self.proc is not None and self.proc.poll() is None \
                    and self.gw_state == "up":
                self.ilcmd("ATT %g %g" % (PITCH, BANK))
            time.sleep(0.1)

    # --- the strip ------------------------------------------------------------
    def strip(self):
        path = os.path.join(self.dir, "strip.csv")
        cols = ["t", "t_rel", "case", "event", "gw_pid", "gw_state"] + [n for n, _ in DREFS]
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
                row = ["%.3f" % time.time(), "%.2f" % (time.time() - t0), self.case, ev,
                       p.pid if p else "", st]
                row += ["" if self.x(n) is None else "%.4f" % self.x(n) for n, _ in DREFS]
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
        shutil.copy(os.path.join(HERE, "gw", "attw_netfix.yaml"), os.path.join(cfg, "connections"))
        raw = os.path.join(self.dir, "raw-%s.jsonl" % self.case)
        for name in ("attw_xplane.yaml", "attw_inner.yaml"):
            text = open(os.path.join(HERE, "gw", name)).read()
            text = text.replace("@XP@", self.a.xp).replace("@CROSSFILL@", "true" if crossfill else "false")
            text = text.replace("@RAWLOG@", raw)
            open(os.path.join(cfg, "connections", name), "w").write(text)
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
        ok = self.wait(lambda: self.gw.read("ILCAPS") not in ("", "ERR:OSError") and not
                       self.gw.read("ILCAPS").startswith("ERR"), 30, 0.5)
        if ok and crossfill:
            self.gw.write("XFILL", 1)
        return ok

    def gateway_signal(self, sig, name):
        os.kill(self.proc.pid, sig)
        self.gw_state = name
        self.mark(name)

    def gateway_reap(self):
        self.commanding = False
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    os.kill(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                self.proc.wait(5)
            self.log("GATEWAY", self.case, "pid", self.proc.pid, "gone, rc", self.proc.returncode)
        self.proc = None

    def gw_tail(self):
        try:
            return open(os.path.join(self.dir, "gw-" + self.case, "gateway.log")).read()[-600:]
        except OSError:
            return ""

    def raw(self):
        try:
            return open(os.path.join(self.dir, "raw-%s.jsonl" % self.case)).read()
        except OSError:
            return ""

    def hb_fd_seen(self):
        """The crossfill's raw log holds an hb to the plugin with fd 1."""
        return re.search(r'\\"op\\": \\"hb\\", \\"steer\\": [01], \\"fd\\": 1', self.raw()) is not None

    def hello(self):
        for line in self.raw().splitlines():
            try:
                r = json.loads(line)
                if r.get("dir") == "in" and '"hello"' in r.get("line", ""):
                    return json.loads(r["line"])
            except ValueError:
                pass
        return None

    def bench_guard(self):
        """The bench gateway off the bridge, so the private gateway's link is
        the plugin's only one (its newest peer wins). A fixgw restart would
        lose the write."""
        if not self.a.bench:
            return {}
        got = self.bench.read("XFILL")
        if num(got) != 0:
            self.log("bench guard: XFILL read", got, "-> write 0", self.bench.write("XFILL", 0))
        return got

    # --- the session ----------------------------------------------------------
    def ready(self):
        if not self.wait(lambda: self.xp_live() and self.x("pitch") is not None, 180, 0.5):
            return self.step("ready: X-Plane answers RREF", False)
        got, off = "", True
        if self.a.bench:
            init = {k: self.bench.read(k) for k in ("XFILL", "APENG")}
            if init["XFILL"].startswith("ERR"):
                return self.step("ready: the bench gateway answers netfix", False, initial=init)
            with open(os.path.join(self.dir, "initial.json"), "w") as f:
                json.dump(init, f)
            self.log("bench initial", json.dumps(init))
            self.log("bench write XFILL 0", self.bench.write("XFILL", 0))
            got = self.bench.read("XFILL")
            off = num(got) == 0
        if self.held():
            self.let_go()
        clear = self.wait(lambda: not self.held(), 10, 0.2)
        ok = self.step("ready: bench gateway off the bridge, X-Plane's servos off, no override",
                       bool(off and clear), bench_xfill=got,
                       **{n: self.x(n) for n in ("ov", "ov_ptch", "ov_roll", "servos")})
        open(os.path.join(self.dir, "READY"), "w").write(now() + "\n")
        return ok

    def go(self):
        if not self.a.dry:
            self.log("waiting for GO")
            if not self.wait(lambda: os.path.exists(os.path.join(self.dir, "GO")), 1200, 1.0):
                return self.step("GO", False, why="no GO in 20 min")
        ok = self.wait(lambda: self.x("paused") == 0, 30, 0.5)
        time.sleep(5.0)
        return self.step("GO: flying", ok, ias=self.x("ias"), pitch=self.x("pitch"), roll=self.x("roll"))

    def engage(self):
        """ENG through xplane_inner, then the held ATT, until X-Plane flies it."""
        self.log("ILCMD ENG", self.ilcmd("ENG"))
        self.commanding = True
        on = self.wait(lambda: (self.x("servos") or 0) > 0.5 and (self.x("ov") or 0) > 0.5, 10, 0.1)
        if not on:
            return self.step("%s: engaged through xplane_inner (servos on, override set)" % self.case,
                             False, ilmsg=self.gw.read("ILMSG"), servos=self.x("servos"), ov=self.x("ov"),
                             gw_log=self.gw_tail())
        # fly the command long enough to see it held
        self.wait(lambda: abs((self.x("roll") or 0) - BANK) < 2.0, 20, 0.2)
        time.sleep(3.0)
        return self.step("%s: engaged through xplane_inner (servos on, override set)" % self.case, True,
                         ileng=self.gw.read("ILENG"), servos=self.x("servos"), ov=self.x("ov"),
                         fd_pitch=self.x("fd_pitch"), fd_roll=self.x("fd_roll"),
                         pitch=self.x("pitch"), roll=self.x("roll"))

    def watch(self, expect_clear, limit_s):
        """After the signal: when do the override and the servos read off?"""
        t0 = time.time()
        cleared = self.wait(lambda: not self.held(), WATCH_S, 0.05)
        dt = time.time() - t0 if cleared else None
        if cleared:
            self.mark("override and servos off")
            time.sleep(max(0.0, WATCH_S - dt))
        ok = (cleared and dt <= limit_s) if expect_clear else not cleared
        return ok, dt

    def watch_after(self, sig, name, expect_clear, limit_s):
        self.gateway_signal(sig, name)
        return self.watch(expect_clear, limit_s if limit_s is not None else WATCH_S)

    def after(self):
        return dict(ov=self.x("ov"), ov_ptch=self.x("ov_ptch"), ov_roll=self.x("ov_roll"),
                    servos=self.x("servos"), ap_mode=self.x("ap_mode"),
                    pitch=self.x("pitch"), roll=self.x("roll"))

    def case_a(self):
        self.case = "A"
        self.bench_guard()
        if not self.gateway_up(crossfill=False):
            return self.step("A: private gateway up", False, gw_log=self.gw_tail())
        if not self.engage():
            return False
        ok, dt = self.watch_after(signal.SIGKILL, "SIGKILL", expect_clear=False, limit_s=None)
        self.step("A: crossfill off, SIGKILL: the override and the servos stay on (the residual)", ok,
                  cleared_after_s=dt, **self.after())
        self.gateway_reap()
        self.let_go()
        self.mark("kit let go")
        self.wait(lambda: not self.held(), 5, 0.1)
        time.sleep(5.0)
        return True

    def case_bc(self, case, sig, name, limit_s):
        self.case = case
        self.bench_guard()
        if not self.gateway_up(crossfill=True):
            return self.step("%s: private gateway up" % case, False, gw_log=self.gw_tail())
        if not self.engage():
            return False
        hello = self.hello()
        armed = self.wait(self.hb_fd_seen, 10, 0.2)
        good = bool(armed and hello and hello.get("watchdog_fd"))
        self.step("%s: the plugin offers the flight director watchdog and hears hb fd 1" % case, good,
                  plugin=(hello or {}).get("plugin"), watchdog_ms=(hello or {}).get("watchdog_ms"),
                  watchdog_fd=(hello or {}).get("watchdog_fd"), hb_fd_seen=armed)
        if not good:
            return False
        time.sleep(1.5)
        ok, dt = self.watch_after(sig, name, expect_clear=True, limit_s=limit_s)
        self.step("%s: %s: the override and the servos off within %.1f s" % (case, name, limit_s), ok,
                  cleared_after_s=None if dt is None else round(dt, 2), **self.after())
        self.gateway_reap()
        if self.held():
            self.let_go()
        time.sleep(5.0)
        return True

    def run(self):
        self.log("start pid", os.getpid(), "args", json.dumps(vars(self.a)))
        for fn in (self.rref, self.strip, self.commands):
            threading.Thread(target=fn, daemon=True).start()
        try:
            if self.ready() and self.go():
                if self.case_a():
                    # B: SIGSTOP. The last line was at most 1 s before (hb at 1 Hz),
                    # so the override must clear within watchdog_ms of the stop, plus
                    # the plugin's 10 Hz loop and X-Plane's RREF period.
                    if self.case_bc("B", signal.SIGSTOP, "SIGSTOP", 2.5):
                        self.case_bc("C", signal.SIGKILL, "SIGKILL", 1.0)
        except Exception as e:
            self.step("exception", False, why=repr(e))
        finally:
            self.gateway_reap()
            if self.held():
                self.let_go()
        self.case = "-"
        open(os.path.join(self.dir, "DONE"), "w").write(now() + "\n")
        self.log("done")
        while not self.stopped():
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--fgw", required=True, help="fix-gateway tree with src/ (holding fix-gateway#783)")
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
