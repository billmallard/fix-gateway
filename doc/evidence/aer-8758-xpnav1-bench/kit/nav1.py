#!/usr/bin/env python3
"""nav1.py -- bench side of XPNAV1 (AER-8758, fix-gateway#661): NAV pressed on
the Tessera while the steer adapter flies our needle and X-Plane's own GPS has
no plan.

Runs ON the Beelink in an external-controller sim-bench session, after
bench.sh up has staged the XPNAV1 branch on the bench's own fixgw and put the
Tessera's autopilot page first.  An external session loads no plan into
X-Plane, so X-Plane's navigator is empty in flight, as in Bill's report: its
HSI flag (hsi_display_horizontal_pilot) reads 0 on GPS.  Everything goes the
real way: the plan through pyEfis's FixBridge (the FPL page's writer) and an
FPLCMD activation, GPSSRC and NAVSRC as pyEfis's buttons write them, HEADBUG
as the knob writes it, and each mode press as the firmware's synthetic key
press (AD_PRESS) on /dev/tessera, so it takes panel -> tessera plugin ->
APCMD -> the xplane adapter's guard -> X-Plane.

  ready   (sim paused, before GO): XFILL 1 (the crossfill on, as on Bill's
          flights), GPSSRC 1, NAVSRC 2 (HSI on GPS); X-Plane's autopilot
          coupled in HDG and ALT hold at the air-start heading, throttle 0.85, re-sent every second.
          Writes READY; orchestrate.sh releases the session and writes GO.
  panel   the Tessera connected on the AUTOPILOT page (@xstatus).
  plan    KSBA RZS GVO V27 AVOLS KSMX committed, our engine activated on
          DEANO.  The crossfill's message is recorded (in flight it holds
          X-Plane's plan: XP HELD IN FLIGHT).
  A       the real no-signal case, kept: GPSSRC 1, X-Plane's flag 0, no
          override.  NAV pressed: APMSG "NAV refused: no signal on GPS",
          nav_status stays 0.
  B       GPSSRC 0: within 5 s the steer adapter steers (override_gps 1,
          X-Plane's GPS course on FPLCRS) and X-Plane's flag still reads 0.
          This is the state Bill reported.
  C       HEADBUG 30 deg right of the leg, until |FPLCDI| >= 0.35 (at most
          150 s), so the capture below is an intercept, not a no-op.
  D       HEADBUG 30 deg left of the leg (an intercept back toward it), then
          NAV pressed: within 5 s X-Plane's nav_status (or gpss_status) is
          1 or 2 and APLAT/APLATARM name GPS, no refusal on APMSG.
  E       the capture: within 300 s nav_status 2, |FPLCDI| < 0.1 and the
          magnetic track within 10 deg of FPLCRS, held 10 s.
Then 60 s more of strip, and DONE.

Files in --dir: events.log, steps.jsonl (PASS/FAIL per step), strip.csv
(5 Hz: the adapter's state keys, X-Plane's lateral mode statuses, its HSI
flag and source, override_gps and the GPS course and deviation it holds,
our FPLCRS/FPLCDI/FPLSTATE/GPSSRC, the track, roll, the crossfill's state),
initial.json (GPSSRC, NAVSRC, XFILL before the run, for bench.sh down).

    python nav1.py --dir D --xp 10.110.10.167            # in the session
    python nav1.py --dir D --xp 127.0.0.1 --xp-port 49120 --nfx-port 3598 --tessera netfix --dry
"""
import argparse
import csv
import json
import os
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xf5f  # noqa: E402
from nfx import NFX  # noqa: E402

KEY = {"AP": 5, "HDG": 7, "ALT": 8, "NAV": 13}      # src/fixgw/config/tessera/autopilot.yaml
REFUSAL = "NAV refused: no signal on GPS"
DREFS = [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
    ("roll", "sim/flightmodel/position/true_phi"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("heading_status", "sim/cockpit2/autopilot/heading_status"),
    ("nav_status", "sim/cockpit2/autopilot/nav_status"),
    ("gpss_status", "sim/cockpit2/autopilot/gpss_status"),
    ("alt_status", "sim/cockpit2/autopilot/altitude_hold_status"),
    ("hsi_signal", "sim/cockpit2/radios/indicators/hsi_display_horizontal_pilot"),
    ("hsi_source", "sim/cockpit2/radios/actuators/HSI_source_select_pilot"),
    ("ov", "sim/operation/override/override_gps"),
    ("gps_crs", "sim/cockpit/radios/gps_course_degtm"),
    ("gps_hdef", "sim/cockpit/radios/gps_hdef_dot"),
    ("hsi_hdef", "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot"),
    ("paused", "sim/time/paused"),
    ("thr", "sim/cockpit2/engine/actuators/throttle_ratio_all"),
    ("rpm", "sim/cockpit2/engine/indicators/engine_speed_rpm[0]"),
    ("fromto", "sim/cockpit/radios/gps_fromto"),
]
# run 1 (session a5fc29d01d72) bled from 128 to 78 KIAS and tripped the low-airspeed
# guard: one throttle write at READY did not hold, so the strip loop re-sends it
THROTTLE = 0.85
XP_COLS = [n for n, _ in DREFS]
BUS = ["APENG", "APLAT", "APLATARM", "APMSG", "APCMD", "GPSSRC", "NAVSRC", "XPHSISRC", "XFILL",
       "FPLSTATE", "FPLACTLEG", "FPLCRS", "FPLCDI", "FPLMSG", "XFSTAT", "XFMSG", "HEADBUG", "LAT"]
RREF_BASE = 9300


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def wrap(a):
    return (a + 180.0) % 360.0 - 180.0


class LockedNFX(NFX):
    """One command at a time: NFX drops replies that are not its own."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.lock = threading.Lock()

    def cmd(self, line):
        with self.lock:
            return super().cmd(line)


class Nav1:
    def __init__(self, a):
        self.a = a
        self.fromto_on = False
        a.mode = "en0"              # xf5f.Run.plan's en route
        self.dir = os.path.abspath(a.dir)
        self.c = LockedNFX(port=a.nfx_port)
        self.v, self.v_t = {}, 0.0
        self.bus, self.flags = {}, {}
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", a.rref_port))
        self.sock.settimeout(0.5)
        self.apmsgs = []            # (t, text) of every APMSG seen
        self.steps = open(os.path.join(self.dir, "steps.jsonl"), "a")

    # --- records --------------------------------------------------------------
    def log(self, *parts):
        line = "%s nav1 %s" % (now(), " ".join(str(p) for p in parts))
        print(line, flush=True)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")

    def step(self, name, ok, **detail):
        row = {"t": now(), "step": name, "result": "PASS" if ok else "FAIL"}
        row.update(detail)
        row["snap"] = self.snap()
        self.steps.write(json.dumps(row) + "\n")
        self.steps.flush()
        self.log("STEP", name, row["result"], json.dumps(detail)[:500])
        return ok

    def stopped(self):
        return os.path.exists(os.path.join(self.dir, "STOP"))

    def wait(self, cond, timeout, every=0.2):
        end = time.time() + timeout
        while time.time() < end and not self.stopped():
            got = cond()
            if got:
                return got
            time.sleep(every)
        return cond()

    # --- X-Plane --------------------------------------------------------------
    def send(self, pkt):
        self.sock.sendto(pkt, (self.a.xp, self.a.xp_port))

    def dref(self, path, value):
        self.send(struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii")))

    def cmnd(self, path):
        self.send(struct.pack("<4sx500s", b"CMND", path.encode("ascii")))

    def rref(self):
        last = 0.0
        while not self.stopped():
            if time.time() - last > 5:
                for i, (_n, path) in enumerate(DREFS):
                    self.send(struct.pack("<4sxii400s", b"RREF", 10, RREF_BASE + i, path.encode()))
                last = time.time()
            try:
                data, _ = self.sock.recvfrom(8192)
            except (socket.timeout, OSError):
                continue
            if not data.startswith(b"RREF"):
                continue
            body = data[5:]
            for k in range(len(body) // 8):
                idx, val = struct.unpack_from("<if", body, k * 8)
                if RREF_BASE <= idx < RREF_BASE + len(DREFS):
                    self.v[DREFS[idx - RREF_BASE][0]] = val
            self.v_t = time.time()
        for i, (_n, path) in enumerate(DREFS):
            self.send(struct.pack("<4sxii400s", b"RREF", 0, RREF_BASE + i, path.encode()))

    def x(self, name):
        return self.v.get(name)

    def xp_live(self):
        return time.time() - self.v_t < 2.0

    def trk_mag(self):
        trk, var = self.x("trk"), self.x("magvar")
        return None if trk is None or var is None else (trk + var) % 360.0

    # --- the bus --------------------------------------------------------------
    def buspoll(self):
        last = ""
        while not self.stopped():
            row, flags = {}, {}
            for k in BUS:
                row[k], flags[k] = self.c.read(k)
            with self.lock:
                self.bus, self.flags = row, flags
            # every new message, a repeat after a clear included
            if row["APMSG"] and row["APMSG"] != last:
                self.apmsgs.append((time.time(), row["APMSG"]))
            last = row["APMSG"]
            time.sleep(0.1)

    def b(self, key):
        with self.lock:
            return self.bus.get(key)

    def fresh(self, key):
        with self.lock:
            f = self.flags.get(key) or ""
        return f[1:2] == "0" and f[3:4] == "0"      # netfix aobfs: not old, not failed

    def snap(self):
        with self.lock:
            bus = dict(self.bus)
        return {"xp": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.v.items()},
                "bus": bus}

    def strip(self):
        path = os.path.join(self.dir, "strip.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["t", "trk_mag"] + ["xp_" + k for k in XP_COLS] + BUS)
            while not self.stopped():
                t = time.time()
                tm = self.trk_mag()
                with self.lock:
                    bus = [self.bus.get(k) for k in BUS]
                w.writerow([round(t, 2), None if tm is None else round(tm, 1)]
                           + [self.x(k) for k in XP_COLS] + bus)
                f.flush()
                if int(t) != int(t - 0.2):
                    self.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
                    self.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
                # run 4 (2026-12-25): under override_gps an armed NAV flew
                # through our needle; the steer adapter writes no TO/FROM, so
                # --fromto writes TO while the override is set, to test that,
                # from step D's press on (run 5: written from B, it set
                # X-Plane's flag to 1, so B no longer held Bill's state)
                if self.fromto_on and self.x("ov") == 1:
                    self.dref("sim/cockpit/radios/gps_fromto", 1)
                time.sleep(max(0.0, 0.2 - (time.time() - t)))

    # --- the pilot ------------------------------------------------------------
    def press(self, mode):
        if self.a.tessera == "netfix":
            # the dry run's private gateway has no panel: the tessera
            # plugin's own write, "<seq> VERB" one past the line on the bus
            line = (self.c.read("APCMD")[0] or "").split()
            seq = int(line[0]) if line and line[0].isdigit() else 0
            self.write("APCMD", "%d %s" % (seq + 1, mode))
            return
        fd = os.open(self.a.tessera, os.O_WRONLY | os.O_NOCTTY)
        try:
            os.write(fd, ("AD_PRESS %d\n" % KEY[mode]).encode())
        finally:
            os.close(fd)
        self.log("PRESS", mode, "key", KEY[mode], "APCMD before", self.b("APCMD"))

    def write(self, key, value):
        r = self.c.write(key, value)
        self.log("WRITE", key, value, r)
        return r

    def panel(self):
        r = self.c.cmd("@xstatus")
        try:
            return json.loads(r[len("@xstatus;"):]).get("Connection: tessera", {})
        except ValueError:
            return {}

    def commit_plan(self):
        plan = xf5f.Run.plan(self)          # xf5f's en route, KSBA..KSMX
        self.log("our plan:", " ".join(w.id or "-" for w in plan.waypoints))
        seq0 = int(num(self.c.read("FPLLDSEQ")[0]) or 0)
        xf5f.Run.publish(self, plan)
        loaded = self.wait(lambda: (num(self.c.read("FPLLDSEQ")[0]) or 0) > seq0, 15, 0.5)
        slot = xf5f.Run.our_slot(self, "DEANO")
        xf5f.Run.pilot_cmd(self, "ACT %d" % (slot or 0))
        active = self.wait(lambda: self.b("FPLSTATE") not in (None, "", "0")
                           and self.fresh("FPLCRS") and self.fresh("FPLCDI"), 15, 0.5)
        return self.step("plan: committed and our engine active on DEANO", bool(loaded and active),
                         slot=slot, fplmsg=self.b("FPLMSG"), xfstat=self.b("XFSTAT"), xfmsg=self.b("XFMSG"))

    # --- the session ----------------------------------------------------------
    def ready(self):
        if not self.wait(lambda: self.xp_live() and self.x("lat") is not None, 120, 0.5):
            self.step("ready: X-Plane answers RREF", False)
            return False
        init = {k: self.c.read(k)[0] for k in ("GPSSRC", "NAVSRC", "XFILL")}
        with open(os.path.join(self.dir, "initial.json"), "w") as f:
            json.dump(init, f)
        self.log("initial", json.dumps(init))
        self.write("XFILL", 1)
        self.write("GPSSRC", 1)
        self.write("NAVSRC", 2)
        hdg = (self.x("trk") or 0.0) + (self.x("magvar") or 0.0)
        self.cmnd("sim/autopilot/servos_on")
        self.cmnd("sim/autopilot/heading_sync")
        time.sleep(0.5)
        if self.x("hmode") != 1:
            self.cmnd("sim/autopilot/heading")
        self.dref("sim/cockpit2/autopilot/altitude_dial_ft", 7000)
        if self.x("alt_status") != 2:
            self.cmnd("sim/autopilot/altitude_hold")
        self.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        ok = self.wait(lambda: self.x("servos") == 1 and self.x("hsi_source") == 2, 20, 0.5)
        self.step("ready: coupled HDG/ALT, HSI on GPS, GPSSRC 1", bool(ok), hdg_mag=round(hdg, 1))
        open(os.path.join(self.dir, "READY"), "w").write(now() + "\n")
        return True

    def go(self):
        if not self.a.dry:
            self.log("waiting for GO")
            if not self.wait(lambda: os.path.exists(os.path.join(self.dir, "GO")), 1200, 1.0):
                self.step("GO", False, why="no GO in 20 min")
                return False
        self.wait(lambda: self.x("paused") == 0, 30, 0.5)
        time.sleep(10)
        tess = self.panel()
        ok = tess.get("Page") == "AUTOPILOT" and bool(tess.get("Connected"))
        self.step("panel: the Tessera connected on the AUTOPILOT page", ok, page=tess.get("Page"),
                  connected=tess.get("Connected"), presses=tess.get("Presses"))
        return ok or self.a.tessera == "netfix"

    def case_a(self):
        """The refusal the guard keeps: no steering, X-Plane's flag 0."""
        pre = self.x("hsi_signal") == 0 and self.x("ov") == 0 and self.b("GPSSRC") == "1"
        if not pre:
            # run 1: X-Plane's own GPS read a signal here, the press went through and
            # dropped X-Plane out of HDG into ROL. Not Bill's state: do not press.
            return self.step("A: no steering, flag 0: NAV refused", False, precondition=False,
                             pressed=False, hsi_signal=self.x("hsi_signal"), ov=self.x("ov"),
                             GPSSRC=self.b("GPSSRC"))
        t0 = time.time()
        cmd0 = self.b("APCMD")
        self.press("NAV")
        time.sleep(5)
        msgs = [m for t, m in self.apmsgs if t >= t0]
        nav = self.x("nav_status")
        return self.step("A: no steering, flag 0: NAV refused", pre and REFUSAL in msgs and not nav,
                         precondition=pre, apcmd=[cmd0, self.b("APCMD")], apmsgs=msgs, nav_status=nav,
                         hsi_signal=self.x("hsi_signal"),
                         ov=self.x("ov"))

    def case_b(self):
        self.write("GPSSRC", 0)

        def steering():
            crs, fcrs = self.x("gps_crs"), num(self.b("FPLCRS"))
            return (self.x("ov") == 1 and crs is not None and fcrs is not None
                    and abs(wrap(crs - fcrs)) < 0.5)
        ok = self.wait(steering, 5)
        flag0 = self.x("hsi_signal") == 0
        if self.a.steer_fromto:
            # run 8 (2026-12-25): the follow-up's steer writes gps_fromto,
            # so X-Plane's flag reads 1 while steering; Bill's state is gone
            flag1 = self.wait(lambda: self.x("hsi_signal") == 1, 5)
            return self.step("B: GPSSRC 0: steering, X-Plane's flag 1 (steer writes TO/FROM)",
                             bool(ok) and bool(flag1),
                             steering=bool(ok), hsi_signal=self.x("hsi_signal"), ov=self.x("ov"),
                             fromto=self.x("fromto"), gps_crs=self.x("gps_crs"), FPLCRS=self.b("FPLCRS"),
                             FPLCDI=self.b("FPLCDI"), xfmsg=self.b("XFMSG"))
        return self.step("B: GPSSRC 0: steering, X-Plane's flag still 0", bool(ok) and flag0,
                         steering=bool(ok), hsi_signal=self.x("hsi_signal"), ov=self.x("ov"),
                         gps_crs=self.x("gps_crs"), FPLCRS=self.b("FPLCRS"), FPLCDI=self.b("FPLCDI"),
                         xfmsg=self.b("XFMSG"))

    def case_c(self):
        fcrs = num(self.b("FPLCRS")) or 0.0
        if self.x("hmode") != 1:
            self.cmnd("sim/autopilot/heading")
        self.write("HEADBUG", "%.0f" % ((fcrs + 30.0) % 360.0))
        t0 = time.time()
        got = self.wait(lambda: abs(num(self.b("FPLCDI")) or 0.0) >= 0.35, 150, 0.5)
        return self.step("C: offset 30 deg in HDG", True, reached=bool(got),
                         after_s=round(time.time() - t0, 1), FPLCDI=self.b("FPLCDI"),
                         heading_status=self.x("heading_status"))

    def case_d(self):
        # run 3 (2026-12-25): left on case_c's heading, the aircraft flew away
        # from the leg and an armed NAV never captured; turn to a 30 deg
        # intercept back toward it first, as a pilot sets one before arming
        fcrs = num(self.b("FPLCRS")) or 0.0
        self.write("HEADBUG", "%.0f" % ((fcrs - 30.0) % 360.0))
        t0 = time.time()
        cmd0 = self.b("APCMD")
        self.press("NAV")
        ok = self.wait(lambda: ((self.x("nav_status") or 0) >= 1 or (self.x("gpss_status") or 0) >= 1)
                       and "GPS" in ((self.b("APLAT") or "") + (self.b("APLATARM") or "")), 5)
        msgs = [m for t, m in self.apmsgs if t >= t0]
        refused = any("refused" in m for m in msgs)
        self.fromto_on = self.a.fromto
        return self.step("D: steering, flag 0: NAV accepted", bool(ok) and not refused,
                         after_s=round(time.time() - t0, 1), apcmd=[cmd0, self.b("APCMD")], apmsgs=msgs,
                         nav_status=self.x("nav_status"),
                         gpss_status=self.x("gpss_status"), APLAT=self.b("APLAT"), APLATARM=self.b("APLATARM"),
                         hsi_signal=self.x("hsi_signal"), ov=self.x("ov"))

    def case_e(self):
        t0 = time.time()
        since = [None]

        def on():
            tm, fcrs, cdi = self.trk_mag(), num(self.b("FPLCRS")), num(self.b("FPLCDI"))
            good = (self.x("nav_status") == 2 and cdi is not None and abs(cdi) < 0.1
                    and tm is not None and fcrs is not None and abs(wrap(tm - fcrs)) < 10.0)
            if not good:
                since[0] = None
                return False
            since[0] = since[0] or time.time()
            return time.time() - since[0] >= 10.0
        ok = self.wait(on, 300, 0.2)
        tm = self.trk_mag()
        return self.step("E: NAV captures our needle", bool(ok), after_s=round(time.time() - t0, 1),
                         FPLCDI=self.b("FPLCDI"), FPLCRS=self.b("FPLCRS"),
                         trk_mag=None if tm is None else round(tm, 1), nav_status=self.x("nav_status"),
                         APLAT=self.b("APLAT"), hsi_signal=self.x("hsi_signal"), ov=self.x("ov"))

    def run(self):
        self.log("start pid", os.getpid(), "args", vars(self.a))
        for fn in (self.rref, self.buspoll, self.strip):
            threading.Thread(target=fn, daemon=True).start()
        try:
            if self.ready() and self.go() and self.commit_plan():
                self.case_a()
                if self.case_b():
                    self.case_c()
                    if self.case_d():
                        self.case_e()
                time.sleep(60)
        except Exception as e:
            self.step("exception", False, why=repr(e))
        open(os.path.join(self.dir, "DONE"), "w").write(now() + "\n")
        self.log("done")
        while not self.stopped():
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--rref-port", type=int, default=49097)
    ap.add_argument("--nfx-port", type=int, default=3490)
    ap.add_argument("--tessera", default="/dev/tessera")
    ap.add_argument("--dry", action="store_true", help="no GO wait")
    ap.add_argument("--steer-fromto", action="store_true",
                    help="the gateway's steer writes gps_fromto: expect X-Plane's flag 1 at B")
    ap.add_argument("--fromto", action="store_true", help="write gps_fromto 1 (TO) while override_gps is set")
    Nav1(ap.parse_args()).run()


if __name__ == "__main__":
    main()
