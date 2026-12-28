#!/usr/bin/env python3
"""APMON1 (fix-gateway#815): the early divergence caution, flown on X-Plane's
SR22 by the guidance computer through the X-Plane inner loop, commanded only
as the panel commands it: APCMD, ALTSEL and VSSEL over netfix.

    python apmon1_flight.py --out DIR --src SRC [--xp HOST] [--glass :28]

VSLIM1's pattern (../vslim1/vslim1_flight.py): a private gateway on the
Beelink (gateway.sh, with inject.py's planted law), an external-controller
session released by orchestrate.sh, truth from this script's own RREF socket
at 20 Hz (../attx1/attprobe.Sim), the bus at 5 Hz. It writes READY once the
gateway offers AP with X-Plane's data fresh, waits for DIR/GO, then:

  settle     the yoke for 10 s after the air start (VSLIM1's AIRLAG1 settle).
  ap         AP: ROL and VS at the current rate.
  alt        ALT pressed in that descent, held 25 s.          (nuisance)
  slow       in ALT, the throttle to 0.30 until 115 KIAS, then held near
             110 KIAS by the throttle.                          (nuisance)
  flaps      flaps 50% for 30 s, then up for 20 s.              (nuisance)
  power      the throttle back to cruise for 20 s.              (nuisance)
  vs         ALTSEL 4,000 ft below; VS -500 for 20 s, -1,500 for 20 s,
             -500 for 15 s; then ALT for 20 s.                  (nuisance)
  wrong      in ALT, the pitch law replaced by one asking -10 deg
             (DIR/WRONG, read by inject.py). The caution is waited for,
             frames of the glass taken on another thread (the PFD, the CAS
             tab, the Autopilot tab), and 3 s later (AC 23-17C's delay in
             cruise) the law is put back and DISC pressed; then the yoke
             pulls out to +2 deg for 15 s.
  end

In each nuisance step every APMSG that names the divergence rows
("diverging", "not reducing") is a failure of the step, recorded. Frames of
the private pyEfis (glass.sh) are grabbed at each step with ``--glass`` and
the whole flight is recorded at 2 fps (frames/flight.mp4). It writes DONE at
the end; DIR/STOP ends it early.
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
from attx1_flight import Abort                          # noqa: E402
from vslim1_flight import LimitFlight                   # noqa: E402

THROTTLE = 0.62
SLOW_THROTTLE = 0.30
SLOW_KIAS = 115.0
HOLD_KIAS = 110.0
FLAP = "sim/cockpit2/controls/flap_ratio"
WRONG_PITCH = -10.0
CAUTION_S = 8.0         # waited for; APMON1's target is 4 s
DELAY_S = 3.0           # AC 23-17C's recognition delay in cruise
PULL_PITCH = 2.0
DIVERGENCE = ("diverging", "not reducing")
# The private pyEfis's right-hand tabs (1920x1080): CAS lists the line,
# Autopilot shows APMSG on its message line.
CAS_TAB = (1622, 13)
AP_TAB = (1558, 13)

attx1_flight.KEYS = attx1_flight.KEYS + ("CASTOP", "CASCNT")      # GS: vslim1_flight's
attprobe.DREFS = attprobe.DREFS + [("flap", FLAP)]
attprobe.NAMES = [n for n, _ in attprobe.DREFS]


class MonFlight(LimitFlight):
    def __init__(self, sim, fix, outdir, glass=None):
        super().__init__(sim, fix, outdir, glass)
        self.said = []          # (step, t, APMSG) for every divergence message

    def watch(self, step, seconds, each=None):
        """Fly ``seconds``, noting every APMSG of the divergence rows."""
        end = time.time() + seconds
        while time.time() < end:
            self.v()
            msg = self.bus.get("APMSG") or ""
            if any(w in msg for w in DIVERGENCE) and not any(s[2] == msg for s in self.said):
                self.said.append((step, round(time.time(), 1), msg))
                self.log(step, "DIVERGENCE SAID", msg)
            if self.bus.get("APENG") != "True":
                raise Abort("disengaged in %s: %s" % (step, self.state()))
            if each:
                each()
            time.sleep(0.1)

    def click(self, xy):
        if self.glass:
            os.system("DISPLAY=%s xdotool mousemove %d %d click 1" % (self.glass, xy[0], xy[1]))

    def caution_frames(self):
        """The glass at the caution, off the flight's thread: the PFD, then
        the CAS tab's line and the Autopilot tab's message."""
        time.sleep(0.5)
        self.frame("3-caution")
        self.click(CAS_TAB)
        time.sleep(0.7)
        self.frame("3b-cas-tab")
        self.click(AP_TAB)
        time.sleep(0.7)
        self.frame("3c-autopilot-tab")

    def quiet(self, step):
        return [s for s in self.said if s[0] == step]

    def ias_hold(self):
        """The throttle nudged toward HOLD_KIAS, as a pilot holds a speed."""
        ias = self.v().get("ias", HOLD_KIAS)
        self.thr = max(0.2, min(0.9, self.thr + 0.002 * (HOLD_KIAS - ias)))

    def yoke(self, pitch_to, seconds):
        """The hand on the yoke: pitch to ``pitch_to`` and wings level (the
        settle's P-D loop)."""
        s, prev, t_prev = self.sim, None, None
        end = time.time() + seconds
        try:
            while time.time() < end:
                v = self.v()
                now = time.time()
                p, r = v.get("pitch", 0.0), v.get("roll", 0.0)
                if prev is None:
                    q = pr = 0.0
                else:
                    dt = max(now - t_prev, 1e-3)
                    q, pr = (p - prev[0]) / dt, (r - prev[1]) / dt
                prev, t_prev = (p, r), now
                s.dref("sim/operation/override/override_joystick", 1)
                s.dref("sim/joystick/yoke_pitch_ratio", max(-0.5, min(0.5, -0.03 * (p - pitch_to) - 0.03 * q)))
                s.dref("sim/joystick/yoke_roll_ratio", max(-0.3, min(0.3, -0.015 * r - 0.01 * pr)))
                time.sleep(0.05)
        finally:
            for _ in range(3):
                s.dref("sim/joystick/yoke_pitch_ratio", 0.0)
                s.dref("sim/joystick/yoke_roll_ratio", 0.0)
                s.dref("sim/operation/override/override_joystick", 0)

    # ---- the steps -----------------------------------------------------------
    def alt(self):
        self.tag("alt")
        v0 = self.v()
        self.press("ALT")
        took = self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
        self.watch("alt", 25.0)
        self.record("alt", taken_after_s=took, from_vs=round(self.vs(v0)), altref=self.bus.get("APALTREF"),
                    divergence=self.quiet("alt"))
        self.frame("1-alt")

    def slow_and_flaps(self):
        self.tag("slow")
        self.thr = SLOW_THROTTLE
        t0 = time.time()
        while self.v().get("ias", 999) > SLOW_KIAS and time.time() - t0 < 90.0:
            self.watch("slow", 0.5)
        self.watch("slow", 10.0, self.ias_hold)
        self.record("slow", after_s=round(time.time() - t0, 1), ias=round(self.v().get("ias", 0)),
                    divergence=self.quiet("slow"))
        self.tag("flaps")
        self.sim.dref(FLAP, 0.5)
        self.watch("flaps", 30.0, self.ias_hold)
        self.frame("2-flaps")
        self.sim.dref(FLAP, 0.0)
        self.watch("flaps", 20.0, self.ias_hold)
        self.record("flaps", flap=round(self.v().get("flap", -1), 2), divergence=self.quiet("flaps"))
        self.tag("power")
        self.thr = THROTTLE
        self.watch("power", 20.0)
        self.record("power", ias=round(self.v().get("ias", 0)), divergence=self.quiet("power"))

    def vs_changes(self):
        self.tag("vs")
        a0 = self.v().get("alt", 0)
        self.set("ALTSEL", int(round((a0 - 4000) / 100.0)) * 100)
        self.set("VSSEL", -500)
        time.sleep(0.5)
        self.press("VS")
        if self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken") is None:
            raise Abort("VS not taken: %s" % self.state())
        for rate, secs in ((-500, 20.0), (-1500, 20.0), (-500, 15.0)):
            self.set("VSSEL", rate)
            self.watch("vs", secs)
        self.press("ALT")
        self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
        self.watch("vs", 20.0)
        self.record("vs", divergence=self.quiet("vs"))

    def wrong(self):
        self.tag("wrong")
        ref = self.val("APALTREF", float)
        wrong = os.path.join(self.d, "WRONG")
        with open(wrong, "w") as f:
            f.write("%g\n" % WRONG_PITCH)
        t0 = time.time()
        self.log("wrong: planted", WRONG_PITCH, "deg at", ref, "ft")
        caution = said = None
        try:
            while time.time() - t0 < CAUTION_S:
                v = self.v()
                if caution is None and self.bus.get("APMISTRK") == "True":
                    caution = (round(time.time() - t0, 1), round((ref or 0) - v.get("alt", 0)), round(self.vs(v)),
                               self.bus.get("APMSG"))
                    self.log("wrong: AP MISTRACK", caution)
                    said = time.time()
                    threading.Thread(target=self.caution_frames, daemon=True).start()
                if said is not None and time.time() - said >= DELAY_S:
                    break
                if self.bus.get("APENG") != "True":
                    break
                time.sleep(0.05)
        finally:
            os.remove(wrong)
        self.frame("4-recognised")
        eng = self.bus.get("APENG") == "True"
        if eng:
            self.press("DISC")
        t1 = time.time()
        lowest = ref
        self.tag("pull")
        stop = threading.Event()

        def track():
            nonlocal lowest
            while not stop.is_set():
                lowest = min(lowest, self.sim.get().get("alt", lowest))
                time.sleep(0.05)
        th = threading.Thread(target=track, daemon=True)
        th.start()
        self.yoke(PULL_PITCH, 15.0)
        stop.set()
        th.join(1.0)
        self.record("wrong", planted=WRONG_PITCH, altref=ref, caution=caution,
                    engaged_at_recognition=eng, released_by=None if eng else self.bus.get("APMSG"),
                    disc_after_s=round(t1 - t0, 1), lowest_below_ft=round((ref or 0) - lowest),
                    apmsg=self.bus.get("APMSG"))

    def run(self):
        try:
            self.hand.set()
            self.record_start()
            self.preflight()
            self.settle()
            self.tag("ap")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.record("ap", engaged_after_s=took, apvert=self.bus.get("APVERT"),
                        vssel=self.bus.get("VSSEL"), apmsg=self.bus.get("APMSG"))
            if self.bus.get("APENG") != "True":
                raise Abort("not engaged after the hand-over: %s" % self.state())
            self.frame("0-ap")
            self.alt()
            self.slow_and_flaps()
            self.vs_changes()
            self.wrong()
            nuisance = [s for s in self.said if s[0] != "wrong"]
            self.record("end", result="FINISHED", nuisance=nuisance)
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        finally:
            if os.path.exists(os.path.join(self.d, "WRONG")):
                os.remove(os.path.join(self.d, "WRONG"))
            try:
                if self.bus.get("APENG") == "True":
                    self.press("DISC")
            except Exception:
                pass
            self.sim.dref(FLAP, 0.0)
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
    flight = MonFlight(sim, fix, out, a.glass)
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
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"),
                              "sim": {k: sim.get().get(k) for k in ("alt", "ias", "pitch")}}))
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
