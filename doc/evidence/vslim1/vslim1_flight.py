#!/usr/bin/env python3
"""VSLIM1 (fix-gateway#813): a VS selection at the descent limit and one past
it, flown on X-Plane's SR22 by the guidance computer through the X-Plane
inner loop, commanded only as the panel commands it: APCMD, ALTSEL and VSSEL
over netfix.

    python vslim1_flight.py --out DIR --src SRC [--xp HOST] [--glass :28]

VORNAV1's pattern (../aer-9148-vornav1/vornav1_flight.py): a private gateway
on the Beelink (gateway.sh), an external-controller session released by
orchestrate.sh, truth from this script's own RREF socket at 20 Hz
(../attx1/attprobe.Sim), the bus at 5 Hz. It writes READY once the gateway
offers AP with X-Plane's data fresh, waits for DIR/GO (the session released),
then:

  ap         AP pressed at the air start's hand-over (-9 deg, about -1,900
             fpm): ROL and VS at the current rate, no recovery pull. (LVL
             there was released by "Air data lost" in s1 and s2, on dev as
             on the branch: see the README.)
  at         VSSEL -2,500 (the limit) toward an ALTSEL 1,500 ft below, VS
             pressed, flown to the capture and 15 s of ALT.
  past       VSSEL entered at -6,000: the guidance computer writes it back
             at -2,500 and says so on APMSG. VS pressed, flown the same way.
  disc       DISC.

The throttle is held by DREF every second (the workstation's hardware axis
otherwise sets it): THROTTLE level, DESCENT_THROTTLE in the descents. Frames
of the private pyEfis (glass.sh) are grabbed at each step with ``--glass``,
and the whole flight is recorded from that display at 2 fps (frames/
flight.mp4). It writes DONE at the end; DIR/STOP ends it early.
"""
import argparse
import json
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

THROTTLE = 0.62
DESCENT_THROTTLE = 0.45
LIMIT = -2500
PAST = -6000
DROP_FT = 1500
FAR_FT = 4000           # --no-capture: ALTSEL this far below, never reached
FLOWN_S = 25.0          # --no-capture: this long in VS, then ALT
CAPTURE = True
PRE_ENGAGE_S = 10.0
SETTLE_PITCH = -3.0
OV_JOY = "sim/operation/override/override_joystick"
YOKE_P = "sim/joystick/yoke_pitch_ratio"
YOKE_R = "sim/joystick/yoke_roll_ratio"
IAS_MAX = 180.0         # the SR22's Vne is 200 KIAS: ALT is pressed past this

attx1_flight.KEYS = attx1_flight.KEYS + ("GS",)


class LimitFlight(Flight):
    def __init__(self, sim, fix, outdir, glass=None):
        super().__init__(sim, fix, outdir)
        self.glass = glass
        self.thr = THROTTLE
        self.hand = threading.Event()
        self.video = None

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
                 self.bus.get("APVERT"), self.bus.get("VSSEL"), self.bus.get("APMSG"))

    def record_start(self):
        if not self.glass:
            return
        d = os.path.join(self.d, "frames")
        os.makedirs(d, exist_ok=True)
        self.video = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-framerate", "2",
             "-video_size", "1920x1080", "-i", self.glass, "-vf", "scale=960:540",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "30",
             os.path.join(d, "flight.mp4")], stdin=subprocess.PIPE)
        self.log("recording", os.path.join(d, "flight.mp4"))

    def record_stop(self):
        if self.video is None:
            return
        try:
            self.video.communicate(b"q", timeout=20)
        except Exception:
            self.video.kill()
        self.log("recording stopped", self.video.returncode)

    def throttle_loop(self):
        """Throttle and mixture once a second, as a pilot holds them."""
        self.hand.wait()
        s = self.sim
        while not self.stop.is_set():
            s.dref("sim/operation/override/override_throttles", 1)
            s.dref("sim/flightmodel/engine/ENGN_thro_use[0]", self.thr)
            s.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", self.thr)
            s.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
            self.stop.wait(1.0)
        for _ in range(3):
            s.dref("sim/operation/override/override_throttles", 0)
            time.sleep(0.2)

    def settle(self):
        """The hand on the yoke for PRE_ENGAGE_S after the air start: pitch to
        SETTLE_PITCH and wings level by a P-D loop (the ATTLAW2 kit's roll
        loop), so X-Plane's VSI catches up (AIRLAG1) without the SR22 diving
        into a bench guard (s4). The yoke is let go in the pass that presses AP."""
        self.tag("settle")
        s = self.sim
        prev, t_prev = None, None
        end = time.time() + PRE_ENGAGE_S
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
                yp = max(-0.5, min(0.5, -0.03 * (p - SETTLE_PITCH) - 0.03 * q))
                yr = max(-0.3, min(0.3, -0.015 * r - 0.01 * pr))
                s.dref(OV_JOY, 1)
                s.dref(YOKE_P, yp)
                s.dref(YOKE_R, yr)
                time.sleep(0.05)
        finally:
            for _ in range(3):
                s.dref(YOKE_P, 0.0)
                s.dref(YOKE_R, 0.0)
                s.dref(OV_JOY, 0)
        v = self.v()
        self.record("settle", pitch=round(v.get("pitch", 0), 1), roll=round(v.get("roll", 0), 1),
                    vs_true=round(self.vs(v)), vsi=self.bus.get("VS"))

    # ---- the steps -----------------------------------------------------------
    def descend(self, step, entered):
        """VSSEL ``entered`` toward an ALTSEL DROP_FT below, VS pressed, to
        the capture and 15 s of ALT; with ``--no-capture``, toward an ALTSEL
        far below for FLOWN_S at the rate, then ALT."""
        self.tag(step, vs_entered=entered)
        a0 = self.v().get("alt", 0)
        sel = int(round((a0 - (DROP_FT if CAPTURE else FAR_FT)) / 100.0)) * 100
        self.set("ALTSEL", sel)
        self.set("VSSEL", entered)
        time.sleep(1.5)
        held, said = self.val("VSSEL", float), self.bus.get("APMSG")
        self.log(step, "VSSEL entered", entered, "on the bus", held, "APMSG", said)
        if entered != LIMIT:
            self.frame("%s-1-entered" % step)
        self.thr = DESCENT_THROTTLE
        if self.bus.get("APVERT") != "VS":
            self.press("VS")     # in VS already, a press would reset VSSEL to the rate flown
        took = self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken")
        if took is None:
            raise Abort("VS not taken: %s" % self.state())
        t90 = self.wait(lambda: self.vs() <= 0.9 * LIMIT, 40.0, "90% of the limit")
        rows, cap_at, framed, fast = [], None, False, False
        t0 = time.time()
        while time.time() - t0 < 120.0:
            v = self.v()
            b = self.bus
            rows.append({"t": round(time.time() - t0, 1), "vs": round(self.vs(v)),
                         "VS": b.get("VS"), "VSSEL": b.get("VSSEL"), "ILVERT": b.get("ILVERT"),
                         "APMSG": b.get("APMSG"), "ILMSG": b.get("ILMSG"), "ias": round(v.get("ias", 0), 1),
                         "pitch": round(v.get("pitch", 0), 2), "alt": round(v.get("alt", 0))})
            if t90 is not None and not framed and time.time() - t0 > 8.0:
                framed = True
                self.frame("%s-2-flown" % step)
            if b.get("APALTCAP") == "True" and cap_at is None:
                cap_at = (round(time.time() - t0, 1), round(v.get("alt", 0)))
            if b.get("APVERT") == "ALT":
                break
            if not CAPTURE and t90 is not None and time.time() - t0 > FLOWN_S and b.get("APVERT") == "VS":
                self.press("ALT")
                self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
            if v.get("ias", 0) > IAS_MAX and not fast:
                fast = True
                self.log(step, "IAS", round(v["ias"]), "past", IAS_MAX, ": ALT")
                self.press("ALT")
            if b.get("APENG") != "True":
                raise Abort("disengaged in %s: %s" % (step, self.state()))
            time.sleep(0.2)
        self.thr = THROTTLE
        with open(os.path.join(self.d, step + ".jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        flown = [r for r in rows if cap_at is None or r["t"] < cap_at[0]][len(rows) // 5:] or rows
        self.tag(step + "_hold", alt_sel=sel)
        peak, end = 0.0, time.time() + 15.0
        while time.time() < end:
            peak = max(peak, sel - self.v().get("alt", sel))
            time.sleep(0.1)
        self.record(step, entered=entered, vssel_on_bus=held, apmsg_after_entry=said, altsel=sel,
                    from_ft=round(a0), taken_after_s=took, t90_s=t90,
                    rate_min=min(r["vs"] for r in flown), rate_max=max(r["vs"] for r in flown),
                    rate_mean=round(sum(r["vs"] for r in flown) / len(flown)),
                    ilvert=sorted({r["ILVERT"] for r in rows if r["ILVERT"]}),
                    apmsgs=sorted({r["APMSG"] for r in rows if r["APMSG"]}),
                    ilmsgs=sorted({r["ILMSG"] for r in rows if r["ILMSG"]}),
                    ias_max=max(r["ias"] for r in rows), capture_started=cap_at,
                    captured=self.bus.get("APVERT") == "ALT", undershoot_ft=round(peak),
                    alt_pressed_for_speed=fast)
        self.frame("%s-3-captured" % step)

    def run(self):
        try:
            self.hand.set()
            self.record_start()
            self.preflight()
            # X-Plane's VSI starts far behind the path at the air start, and
            # an engage then is released "Air data lost" (AIRLAG1; s3): let it
            # catch up first.
            self.settle()
            self.tag("ap")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.record("ap", engaged_after_s=took, apvert=self.bus.get("APVERT"),
                        vssel=self.bus.get("VSSEL"), apmsg=self.bus.get("APMSG"))
            if self.bus.get("APENG") != "True":
                raise Abort("not engaged after the hand-over: %s" % self.state())
            self.frame("0-ap")
            self.descend("at", LIMIT)
            self.descend("past", PAST)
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
            self.record_stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3491)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--glass", default=None, help="the private pyEfis's X display, e.g. :28")
    ap.add_argument("--no-capture", action="store_true",
                    help="each VS step ends with ALT, not a capture at ALTSEL")
    a = ap.parse_args()
    global CAPTURE
    CAPTURE = not a.no_capture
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
    flight = LimitFlight(sim, fix, out, a.glass)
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
