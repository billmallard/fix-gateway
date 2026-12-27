#!/usr/bin/env python3
"""ATTPROBE1 (fix-gateway#756): does X-Plane 12 fly a commanded pitch and bank
written from outside the sim, and does its servo entry add to the yoke?

    python attprobe.py --profile P.yaml --runs RUNS          the flight
    python attprobe.py --rehearse PORT --out DIR             against fake_xp.py

The flight is an xplane-bench external-controller session (X-Plane's own
autopilot left off at the air start, the throttle hold released, the guards
on).  Once the sim is released this script engages X-Plane's autopilot itself
and takes one step at a time.  Its own RREF socket (20 Hz) is the truth; every
row carries the step, the phase and what was commanded.  Every override this
script can set is written back to 0 after each step and on any exit.

Steps:
  base        X-Plane's autopilot in ALT and HDG; level pitch, trim, throttle.
  fd_alt      override_flightdir_ptch, flight_director_pitch = level +3, -3, 0
              with X-Plane's vertical mode in ALT hold.
  fd_vs       the same steps with X-Plane's vertical mode in VS.
  fd_pit      the same steps with X-Plane's vertical mode in pitch sync.
  fd_only     servos off, flight director on: pitch +3 written, 8 s.
  fd_both     override_flightdir (both axes): bank +15/-15 with pitch +2/-2.
  vs_loop     a vertical speed held by a loop in this script through the
              flight director pitch: -500 fpm 60 s, level, -1000 fpm 40 s,
              level, +500 fpm 30 s, level.  The throttle is not touched.
  loss        pitch level -2 written for 5 s, then nothing written for 20 s
              with the override flag left set.
  servo       override_autopilot: servo_pitch_ratio pulses; the same with a
              yoke deflection written at the same time; then servos off.
"""
import argparse
import json
import math
import os
import socket
import struct
import sys
import threading
import time

OV = "sim/operation/override/"
FD_P = "sim/cockpit/autopilot/flight_director_pitch"
FD_R = "sim/cockpit/autopilot/flight_director_roll"
SERVO_P = "sim/joystick/servo_pitch_ratio"
SERVO_R = "sim/joystick/servo_roll_ratio"
YOKE_P = "sim/joystick/yoke_pitch_ratio"
FLAGS = [OV + "override_flightdir", OV + "override_flightdir_ptch", OV + "override_flightdir_roll",
         OV + "override_autopilot"]

DREFS = [
    ("pitch", "sim/flightmodel/position/theta"),
    ("roll", "sim/flightmodel/position/phi"),
    ("hdg_mag", "sim/flightmodel/position/mag_psi"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("tas_ms", "sim/flightmodel/position/true_airspeed"),
    ("alt", "sim/flightmodel/misc/h_ind"),
    ("vs_ind", "sim/flightmodel/position/vh_ind_fpm"),
    ("vy_ms", "sim/flightmodel/position/local_vy"),
    ("fd_p", FD_P),
    ("fd_r", FD_R),
    ("fd_p_ind", "sim/cockpit2/autopilot/flight_director_pitch_deg"),
    ("fd_r_ind", "sim/cockpit2/autopilot/flight_director_roll_deg"),
    ("ap_mode", "sim/cockpit/autopilot/autopilot_mode"),
    ("fd_mode", "sim/cockpit2/autopilot/flight_director_mode"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("amode", "sim/cockpit2/autopilot/altitude_mode"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("alt_dial", "sim/cockpit2/autopilot/altitude_dial_ft"),
    ("trim", "sim/cockpit2/controls/elevator_trim"),
    ("mistrim", "sim/cockpit2/autopilot/pitch_mistrim"),
    ("etrim_on", "sim/cockpit2/autopilot/electric_trim_on"),
    ("yoke_p", YOKE_P),
    ("yoke_r", "sim/joystick/yoke_roll_ratio"),
    ("servo_p", SERVO_P),
    ("servo_r", SERVO_R),
    ("total_p", "sim/cockpit2/controls/total_pitch_ratio"),
    ("total_r", "sim/cockpit2/controls/total_roll_ratio"),
    ("fm_p", "sim/flightmodel2/controls/pitch_ratio"),
    ("fm_r", "sim/flightmodel2/controls/roll_ratio"),
    ("thr", "sim/cockpit2/engine/actuators/throttle_ratio_all"),
    ("ov_fd", FLAGS[0]),
    ("ov_fd_p", FLAGS[1]),
    ("ov_fd_r", FLAGS[2]),
    ("ov_ap", FLAGS[3]),
    ("ov_joy", OV + "override_joystick"),
    ("paused", "sim/time/paused"),
    ("simt", "sim/time/total_flight_time_sec"),
    ("q", "sim/flightmodel/position/Q"),
    ("p", "sim/flightmodel/position/P"),
]
NAMES = [n for n, _ in DREFS]
HZ = 20
DT = 0.1            # write period
IAS_LOW, IAS_HIGH, ALT_LOW = 88.0, 185.0, 5200.0


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Abort(Exception):
    pass


class Sim:
    """This script's own RREF subscription, and its DREF and CMND writes."""

    def __init__(self, host, port, out):
        self.addr = (host, port)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("0.0.0.0", 0))
        self.s.settimeout(0.5)
        self.v, self.t, self.n = {}, 0.0, 0
        self.tag = {}                      # step, phase and commands, copied into each truth row
        self.out = open(out, "a")
        self.lock = threading.Lock()
        self.subscribe()

    def subscribe(self, hz=HZ):
        for i, (_, d) in enumerate(DREFS):
            self.s.sendto(struct.pack("<5sii400s", b"RREF\0", hz, i, d.encode()), self.addr)

    def cmnd(self, name):
        self.s.sendto(b"CMND\0" + name.encode() + b"\0", self.addr)

    def dref(self, name, value):
        self.s.sendto(struct.pack("<5sf500s", b"DREF\0", float(value), name.encode()), self.addr)

    def run(self, stop):
        last_sub = time.time()
        while not stop.is_set():
            if time.time() - last_sub > 5.0:
                self.subscribe()
                last_sub = time.time()
            try:
                data, _ = self.s.recvfrom(16384)
            except (socket.timeout, ConnectionResetError):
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
                row = {"t": round(now, 3), **{k: round(x, 5) for k, x in self.v.items()}, **self.tag}
            self.out.write(json.dumps(row) + "\n")
        self.out.flush()

    def get(self):
        with self.lock:
            return dict(self.v)

    def age(self):
        return time.time() - self.t


class Probe:
    def __init__(self, sim, outdir, steps):
        self.sim, self.d, self.steps = sim, outdir, steps
        self.theta0 = 0.0
        self.gcmd = 0.0
        self.integ = 0.0

    # ---- records -------------------------------------------------------------
    def log(self, *x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        print(line, flush=True)
        with open(os.path.join(self.d, "attprobe.log"), "a") as f:
            f.write(line + "\n")

    def record(self, **rec):
        rec = {"t": round(time.time(), 3), **rec}
        with open(os.path.join(self.d, "steps.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        self.log("record", rec)

    def tag(self, **kw):
        with self.sim.lock:
            self.sim.tag = dict(kw)

    # ---- helpers -------------------------------------------------------------
    def v(self):
        v = self.sim.get()
        if self.sim.age() > 3.0:
            raise Abort("no data from X-Plane for 3 s")
        if v.get("paused", 0) > 0.5:
            raise Abort("the sim is paused (a guard tripped, or the session ended)")
        return v

    def vs(self, v):
        return v.get("vy_ms", 0.0) * 196.850394

    def clear(self, why):
        for _ in range(3):
            for f in FLAGS:
                self.sim.dref(f, 0)
            time.sleep(0.05)
        self.log("overrides cleared:", why)

    def hold(self, secs, writes, phase, step, limits=True, **cmd):
        """Write `writes` (a dict, or a function of the current values that
        returns one) every DT for secs.  Returns the last values seen."""
        end = time.time() + secs
        v = self.v()
        while time.time() < end:
            v = self.v()
            w = writes(v) if callable(writes) else writes
            tag = {"step": step, "phase": phase}
            tag.update({k: round(x, 4) for k, x in cmd.items()})
            tag.update({"w_" + k.rsplit("/", 1)[1]: round(x, 4) for k, x in w.items()})
            self.tag(**tag)
            for name, val in w.items():
                self.sim.dref(name, val)
            if limits:
                if v.get("ias", 120) < IAS_LOW:
                    self.log(step, phase, "ended early: IAS", round(v["ias"], 1))
                    break
                if v.get("ias", 120) > IAS_HIGH:
                    self.log(step, phase, "ended early: IAS", round(v["ias"], 1))
                    break
                if v.get("alt", 8000) < ALT_LOW:
                    self.log(step, phase, "ended early: altitude", round(v["alt"]))
                    break
            time.sleep(DT)
        return v

    def level(self, why, timeout=45.0):
        """X-Plane's own autopilot: servos on, HDG at the present heading, ALT
        hold at the present altitude.  Waits for a steady aircraft."""
        self.clear(why)
        self.tag(step="level", phase=why)
        v = self.v()
        if v.get("servos", 0) < 0.5:
            self.sim.cmnd("sim/autopilot/servos_on")
            time.sleep(0.5)
        self.sim.dref("sim/cockpit2/autopilot/altitude_dial_ft", round(v.get("alt", 8000), -1))
        self.sim.cmnd("sim/autopilot/heading_sync")
        time.sleep(0.3)
        if int(round(self.v().get("hmode", -1))) != 1:
            self.sim.cmnd("sim/autopilot/heading")
        time.sleep(0.3)
        if int(round(self.v().get("amode", -1))) != 6:
            self.sim.cmnd("sim/autopilot/altitude_hold")
        end, since = time.time() + timeout, None
        while time.time() < end:
            v = self.v()
            ok = abs(self.vs(v)) < 150 and abs(v.get("roll", 99)) < 3 and v.get("servos", 0) > 0.5
            since = (since or time.time()) if ok else None
            if since and time.time() - since >= 4.0:
                break
            time.sleep(0.1)
        v = self.v()
        self.log("level:", why, {k: round(v.get(k, -1), 2) for k in
                                 ("pitch", "roll", "ias", "alt", "servos", "amode", "hmode", "trim", "thr")},
                 "steady" if since else "NOT steady")
        return v

    def modes(self, v):
        return {k: int(round(v.get(k, -1))) for k in ("ap_mode", "fd_mode", "servos", "amode", "hmode")}

    # ---- steps ---------------------------------------------------------------
    def base(self):
        v = self.level("base")
        self.tag(step="base", phase="steady")
        acc, n = 0.0, 0
        end = time.time() + 6.0
        while time.time() < end:
            acc, n = acc + self.v().get("pitch", 0.0), n + 1
            time.sleep(0.1)
        self.theta0 = acc / max(n, 1)
        v = self.v()
        self.record(step="base", theta0=round(self.theta0, 2), modes=self.modes(v),
                    **{k: round(v.get(k, -1), 4) for k in ("ias", "alt", "trim", "thr", "ov_joy", "etrim_on",
                                                           "servo_p", "total_p", "fm_p", "fd_p", "fd_p_ind")})

    def fd_pitch(self, step, mode_cmd, want_amode, secs=12.0):
        self.level(step)
        if mode_cmd:
            self.sim.cmnd(mode_cmd)
            time.sleep(1.5)
        v0 = self.v()
        m0 = self.modes(v0)
        flag = OV + "override_flightdir_ptch"
        out = []
        try:
            for name, off, s in (("up", 3.0, secs), ("down", -3.0, secs), ("zero", 0.0, 8.0)):
                want = self.theta0 + off
                v = self.hold(s, {flag: 1, FD_P: want}, name, step, fd_p_cmd=want)
                out.append({"phase": name, "want": round(want, 2), "fd_p": round(v.get("fd_p", -99), 2),
                            "pitch": round(v.get("pitch", -99), 2), "trim": round(v.get("trim", 0), 4),
                            "vs": round(self.vs(v)), "ias": round(v.get("ias", 0), 1), "modes": self.modes(v)})
        finally:
            self.clear(step)
        self.record(step=step, modes0=m0, want_amode=want_amode, trim0=round(v0.get("trim", 0), 4), ends=out)

    def fd_only(self):
        step = "fd_only"
        self.level(step)
        self.sim.cmnd("sim/autopilot/servos_fdir_off")
        time.sleep(0.5)
        self.sim.cmnd("sim/autopilot/fdir_on")
        time.sleep(1.0)
        v0 = self.v()
        want = self.theta0 + 3.0
        try:
            v = self.hold(8.0, {OV + "override_flightdir_ptch": 1, FD_P: want}, "up", step, fd_p_cmd=want)
        finally:
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), want=round(want, 2), fd_p=round(v.get("fd_p", -99), 2),
                    fd_p_ind=round(v.get("fd_p_ind", -99), 2), pitch0=round(v0.get("pitch", 0), 2),
                    pitch=round(v.get("pitch", -99), 2), modes=self.modes(v))

    def fd_both(self):
        step = "fd_both"
        self.level(step)
        v0 = self.v()
        flag = OV + "override_flightdir"
        out = []
        try:
            for name, roll, off, s in (("right_up", 15.0, 2.0, 12.0), ("left_down", -15.0, -2.0, 12.0),
                                       ("zero", 0.0, 0.0, 8.0)):
                want = self.theta0 + off
                v = self.hold(s, {flag: 1, FD_P: want, FD_R: roll}, name, step, fd_p_cmd=want, fd_r_cmd=roll)
                out.append({"phase": name, "want_p": round(want, 2), "want_r": roll,
                            "fd_p": round(v.get("fd_p", -99), 2), "fd_r": round(v.get("fd_r", -99), 2),
                            "pitch": round(v.get("pitch", -99), 2), "roll": round(v.get("roll", -99), 2),
                            "modes": self.modes(v)})
        finally:
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), ends=out)

    def vs_writes(self, vs_cmd):
        """A flight path loop on the flight director pitch.  Flight path
        angle from true vertical speed and true airspeed; a rate-limited
        command, a feed-forward of the level pitch, and a PI term."""
        kp, ki, ramp = 0.6, 0.25, 0.6

        def w(v):
            tas_fpm = max(v.get("tas_ms", 55.0), 30.0) * 196.850394
            gam = math.degrees(math.asin(clamp(self.vs(v) / tas_fpm, -0.5, 0.5)))
            gtgt = math.degrees(math.asin(clamp(vs_cmd / tas_fpm, -0.5, 0.5)))
            self.gcmd += clamp(gtgt - self.gcmd, -ramp * DT, ramp * DT)
            err = self.gcmd - gam
            self.integ = clamp(self.integ + ki * err * DT, -5.0, 5.0)
            th = clamp(self.theta0 + self.gcmd + kp * err + self.integ, self.theta0 - 10.0, self.theta0 + 10.0)
            return {OV + "override_flightdir_ptch": 1, FD_P: th}
        return w

    def vs_loop(self):
        step = "vs_loop"
        v0 = self.level(step)
        self.gcmd, self.integ = 0.0, 0.0
        out = []
        try:
            for name, vs_cmd, s in (("d500", -500.0, 60.0), ("lvl1", 0.0, 20.0), ("d1000", -1000.0, 40.0),
                                    ("lvl2", 0.0, 20.0), ("c500", 500.0, 30.0), ("lvl3", 0.0, 15.0)):
                v = self.hold(s, self.vs_writes(vs_cmd), name, step, vs_cmd=vs_cmd)
                out.append({"phase": name, "vs_cmd": vs_cmd, "vs_end": round(self.vs(v)),
                            "ias": round(v.get("ias", 0), 1), "alt": round(v.get("alt", 0)),
                            "pitch": round(v.get("pitch", 0), 2), "trim": round(v.get("trim", 0), 4),
                            "thr": round(v.get("thr", 0), 3), "modes": self.modes(v)})
        finally:
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), thr0=round(v0.get("thr", 0), 3), ends=out)

    def loss(self):
        step = "loss"
        self.level(step)
        v0 = self.v()
        want = self.theta0 - 2.0
        try:
            v1 = self.hold(5.0, {OV + "override_flightdir_ptch": 1, FD_P: want}, "written", step, fd_p_cmd=want)
            v2 = self.hold(20.0, {}, "silent", step, fd_p_cmd=want)
        finally:
            self.clear(step)
        self.record(step=step, want=round(want, 2), modes0=self.modes(v0),
                    written={k: round(v1.get(k, -99), 2) for k in ("fd_p", "pitch", "ov_fd_p")},
                    silent_end={k: round(v2.get(k, -99), 2) for k in ("fd_p", "pitch", "ov_fd_p", "alt")},
                    vs_end=round(self.vs(v2)), modes=self.modes(v2))

    def servo(self):
        step = "servo"
        self.level(step)
        v0 = self.v()
        sp0 = v0.get("servo_p", 0.0)
        flag = OV + "override_autopilot"
        self.sim.dref(OV + "override_joystick", 1)
        out = []

        def w(dp, yoke=None):
            def f(v):
                d = {flag: 1, SERVO_P: clamp(sp0 + dp, -1, 1),
                     SERVO_R: clamp(-0.02 * v.get("roll", 0.0), -0.15, 0.15)}
                if yoke is not None:
                    d[YOKE_P] = yoke
                return d
            return f

        def end(name, v, **kw):
            out.append({"phase": name, **kw, **{k: round(v.get(k, -99), 4) for k in
                        ("servo_p", "yoke_p", "total_p", "fm_p", "pitch", "roll", "trim", "ov_ap", "servos")}})
        try:
            end("hold", self.hold(3.0, w(0.0), "hold", step, servo_cmd=sp0), want=round(sp0, 4))
            end("up", self.hold(4.0, w(0.04), "up", step, servo_cmd=sp0 + 0.04), want=round(sp0 + 0.04, 4))
            end("down", self.hold(4.0, w(-0.04), "down", step, servo_cmd=sp0 - 0.04), want=round(sp0 - 0.04, 4))
            end("hold2", self.hold(3.0, w(0.0), "hold2", step, servo_cmd=sp0), want=round(sp0, 4))
            end("yoke_only", self.hold(3.0, w(0.0, 0.04), "yoke_only", step, servo_cmd=sp0, yoke_cmd=0.04),
                want=round(sp0, 4), yoke=0.04)
            end("yoke_against", self.hold(3.0, w(-0.04, 0.04), "yoke_against", step, servo_cmd=sp0 - 0.04,
                                         yoke_cmd=0.04), want=round(sp0 - 0.04, 4), yoke=0.04)
            end("yoke_zero", self.hold(2.0, w(0.0, 0.0), "yoke_zero", step, servo_cmd=sp0, yoke_cmd=0.0),
                want=round(sp0, 4), yoke=0.0)
            # servos off, the override still set: does a written servo ratio move the elevator?
            self.sim.cmnd("sim/autopilot/servos_fdir_off")
            time.sleep(0.3)
            end("off_up", self.hold(3.0, w(0.04), "off_up", step, servo_cmd=sp0 + 0.04), want=round(sp0 + 0.04, 4))
            end("off_hold", self.hold(2.0, w(0.0), "off_hold", step, servo_cmd=sp0), want=round(sp0, 4))
        finally:
            self.sim.dref(YOKE_P, 0.0)
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), sp0=round(sp0, 4), trim0=round(v0.get("trim", 0), 4),
                    ends=out)

    def servo2(self):
        """Servos off, override_autopilot set: an attitude loop of this
        script's own on the servo ratios, then the servo ratio and a yoke
        deflection written together (open loop), then a trim write."""
        step = "servo2"
        self.level(step)
        v0 = self.v()
        th0 = v0.get("pitch", 0.0)
        flag = OV + "override_autopilot"
        TRIM = "sim/cockpit2/controls/elevator_trim"
        self.sim.dref(OV + "override_joystick", 1)
        self.sim.cmnd("sim/autopilot/servos_fdir_off")
        st = {"i": 0.0, "last": 0.0}
        out = []

        def att(th_cmd, extra=None):
            def f(v):
                err = th_cmd - v.get("pitch", 0.0)
                if abs(v.get("pitch", 0.0) - th0) > 12.0:
                    raise Abort("servo2: pitch left the 12 deg band")
                st["i"] = clamp(st["i"] + 0.008 * err * DT, -0.2, 0.2)
                sp = clamp(0.02 * err - 0.015 * v.get("q", 0.0) + st["i"], -0.3, 0.3)
                st["last"] = sp
                d = {flag: 1, SERVO_P: sp,
                     SERVO_R: clamp(-0.02 * v.get("roll", 0.0) - 0.01 * v.get("p", 0.0), -0.2, 0.2), YOKE_P: 0.0}
                d.update(extra or {})
                return d
            return f

        def opn(ds, yoke):
            base = st["last"]

            def f(v):
                return {flag: 1, SERVO_P: clamp(base + ds, -1, 1), YOKE_P: yoke,
                        SERVO_R: clamp(-0.02 * v.get("roll", 0.0) - 0.01 * v.get("p", 0.0), -0.2, 0.2)}
            return f

        def end(name, v, **kw):
            out.append({"phase": name, **kw, **{k: round(v.get(k, -99), 4) for k in
                        ("servo_p", "yoke_p", "total_p", "fm_p", "pitch", "roll", "trim", "ov_ap", "servos")}})
        try:
            end("att_hold", self.hold(8.0, att(th0), "att_hold", step, pitch_cmd=th0))
            end("att_up", self.hold(10.0, att(th0 + 3), "att_up", step, pitch_cmd=th0 + 3))
            end("att_down", self.hold(10.0, att(th0 - 3), "att_down", step, pitch_cmd=th0 - 3))
            end("att_zero", self.hold(8.0, att(th0), "att_zero", step, pitch_cmd=th0))
            for name, ds, yoke in (("s_up", 0.03, 0.0), ("y_down", 0.0, -0.03), ("y_up_s_down", -0.03, 0.03),
                                   ("both_up", 0.02, 0.02), ("both_down", -0.02, -0.02)):
                end(name, self.hold(2.0, opn(ds, yoke), name, step, servo_d=ds, yoke_cmd=yoke), ds=ds, yoke=yoke,
                    base=round(st["last"], 4))
            end("att_again", self.hold(8.0, att(th0), "att_again", step, pitch_cmd=th0))
            t0 = self.v().get("trim", 0.0)
            end("trim_up", self.hold(6.0, att(th0, {TRIM: t0 + 0.02}), "trim_up", step, pitch_cmd=th0,
                                     trim_cmd=t0 + 0.02), trim_want=round(t0 + 0.02, 4))
            end("trim_back", self.hold(4.0, att(th0, {TRIM: t0}), "trim_back", step, pitch_cmd=th0, trim_cmd=t0),
                trim_want=round(t0, 4))
        finally:
            self.sim.dref(YOKE_P, 0.0)
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), th0=round(th0, 2), ends=out)

    def yoke_fd(self):
        """Servos on, the flight director pitch held by the override: a yoke
        deflection written against it.  What a pilot's hand would meet."""
        step = "yoke_fd"
        self.level(step)
        v0 = self.v()
        want = v0.get("pitch", 0.0)
        flag = OV + "override_flightdir_ptch"
        self.sim.dref(OV + "override_joystick", 1)
        out = []
        try:
            for name, yoke, s in (("free", 0.0, 4.0), ("yoke_up", 0.04, 5.0), ("released", 0.0, 6.0)):
                v = self.hold(s, {flag: 1, FD_P: want, YOKE_P: yoke}, name, step, fd_p_cmd=want, yoke_cmd=yoke)
                out.append({"phase": name, "yoke": yoke, **{k: round(v.get(k, -99), 4) for k in
                            ("pitch", "trim", "total_p", "fm_p", "yoke_p", "servo_p", "servos", "mistrim")}})
        finally:
            self.sim.dref(YOKE_P, 0.0)
            self.clear(step)
        self.record(step=step, modes0=self.modes(v0), want=round(want, 2), trim0=round(v0.get("trim", 0), 4), ends=out)

    def main(self):
        table = {"servo2": self.servo2, "yoke_fd": self.yoke_fd,
                 "fd_alt": lambda: self.fd_pitch("fd_alt", None, 6),
                 "fd_vs": lambda: self.fd_pitch("fd_vs", "sim/autopilot/vertical_speed", 4, secs=10.0),
                 "fd_pit": lambda: self.fd_pitch("fd_pit", "sim/autopilot/pitch_sync", 3, secs=10.0),
                 "fd_only": self.fd_only, "fd_both": self.fd_both, "vs_loop": self.vs_loop,
                 "loss": self.loss, "servo": self.servo}
        try:
            self.base()
            for name in self.steps:
                try:
                    table[name]()
                except Abort:
                    raise
                except Exception as e:                      # one broken step must not end the flight
                    self.record(step=name, result="ERROR", error=f"{type(e).__name__}: {e}")
            self.level("end")
            self.record(step="end", result="FINISHED")
        except Abort as e:
            self.record(step="abort", result="ABORTED", why=str(e))
        finally:
            self.sim.dref(YOKE_P, 0.0)
            self.clear("exit")
            self.tag(step="after")


STEPS = ["fd_alt", "fd_vs", "fd_pit", "fd_only", "fd_both", "vs_loop", "loss", "servo"]


def fly(sim, outdir, steps, stop):
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    p = Probe(sim, outdir, steps)
    end = time.time() + 120
    while time.time() < end:                              # wait for an unpaused, live sim
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v and "tas_ms" in v:
            break
        time.sleep(0.2)
    else:
        p.record(step="live", result="NOT_RUN", why="no unpaused data from X-Plane",
                 have=sorted(sim.get()))
        return
    time.sleep(1.0)
    p.log("live; missing datarefs:", [n for n in NAMES if n not in sim.get()])
    p.main()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile")
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--driver", help="path to xplane-bench/driver")
    ap.add_argument("--steps", default="all")
    ap.add_argument("--rehearse", type=int, metavar="PORT")
    ap.add_argument("--out")
    a = ap.parse_args()
    steps = STEPS if a.steps == "all" else a.steps.split(",")
    stop = threading.Event()
    if a.rehearse:
        os.makedirs(a.out, exist_ok=True)
        fly(Sim("127.0.0.1", a.rehearse, os.path.join(a.out, "truth.jsonl")), a.out, steps, stop)
        stop.set()
        return 0
    sys.path.insert(0, a.driver)
    from xpbench.session import Session
    s = Session(a.profile, "sr22", a.runs,
                controller={"kind": "external", "data_out": "127.0.0.1:49005", "hold_s": 120})
    outdir = os.path.join(s.dir, "attprobe")
    os.makedirs(outdir, exist_ok=True)
    phase, done = {}, threading.Event()
    s.on_phase = lambda ph: phase.setdefault(ph, time.time())
    s.should_release = lambda: "holding" in phase and time.time() - phase["holding"] >= 8.0
    s.should_stop = done.is_set

    def probe():
        while "flying" not in phase:
            time.sleep(0.2)
        try:
            fly(Sim("127.0.0.1", 49000, os.path.join(outdir, "truth.jsonl")), outdir, steps, stop)
        finally:
            time.sleep(3.0)
            done.set()

    threading.Thread(target=probe, daemon=True).start()
    r = s.run()
    stop.set()
    print(json.dumps({k: r.get(k) for k in ("outcome", "reason", "run_dir", "duration_s")}, indent=2))
    print("ATTPROBE_OUT", outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
