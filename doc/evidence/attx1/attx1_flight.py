#!/usr/bin/env python3
"""ATTX1: the guidance computer flies X-Plane's SR22 through the X-Plane inner
loop (fixgw.plugins.xplane.inner), commanded only as the panel commands it:
APCMD, ALTSEL, VSSEL and HEADBUG over netfix.

    python attx1_flight.py --profile P.yaml --runs RUNS --driver DRIVER \
        --gateway-src SRC --gateway-home HOME

It starts a private gateway (xplane, guidance and xplane_inner on), then an
xplane-bench external-controller session, and flies the steps. Truth is this
script's own RREF socket at 20 Hz (attprobe.Sim), each row tagged with the
step; fix.jsonl is the bus at 5 Hz.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import attprobe                                         # noqa: E402

KEYS = ("APENG", "FDENG", "APLAT", "APLATARM", "APVERT", "APVERTARM", "APALTCAP", "APALTREF",
        "APMSG", "APCAPS", "APDISC", "APDISCSRC", "APMISTRK", "APMISCMP", "APLIMIT",
        "ILENG", "ILLAT", "ILVERT", "ILPITCH", "ILROLL", "ILCAPS", "ILMSG",
        "FDPITCH", "FDROLL", "ALT", "VS", "IAS", "TAS", "ROLL", "PITCH", "HEAD", "TRACK",
        "MAGVAR", "ALTSEL", "VSSEL", "HEADBUG")
VS = 196.850394


class Abort(Exception):
    pass


class Flight:
    def __init__(self, sim, fix, outdir):
        self.sim, self.fix, self.d = sim, fix, outdir
        self.bus = {}
        self.stop = threading.Event()
        self.results = []

    def log(self, *x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        print(line, flush=True)
        with open(os.path.join(self.d, "flight.log"), "a") as f:
            f.write(line + "\n")

    def tag(self, step, **kw):
        with self.sim.lock:
            self.sim.tag = {"step": step, **kw}

    # ---- the bus -------------------------------------------------------------
    def read(self, key):
        try:
            r = self.fix.read(key)
        except Exception:
            return None, "?"
        if not isinstance(r, tuple):
            return None, "!"
        return r[1], (r[2] if len(r) > 2 else "")

    def val(self, key, kind=str):
        v, flags = self.read(key)
        if v is None:
            return None
        if kind is bool:
            return str(v).lower() in ("true", "1")
        try:
            return kind(v)
        except (TypeError, ValueError):
            return None

    def poll_bus(self):
        with open(os.path.join(self.d, "fix.jsonl"), "a") as f:
            while not self.stop.is_set():
                row = {"t": round(time.time(), 3)}
                for k in KEYS:
                    v, flags = self.read(k)
                    row[k] = v
                    if flags:
                        row[k + "_f"] = "".join(sorted(flags)) if not isinstance(flags, str) else flags
                self.bus = row
                f.write(json.dumps(row) + "\n")
                f.flush()
                self.stop.wait(0.2)

    def press(self, verb):
        line = (self.val("APCMD") or "").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.fix.writeValue("APCMD", "%d %s" % (seq + 1, verb))
        self.log("press", verb)

    def set(self, key, value):
        self.fix.writeValue(key, value)
        self.log("set", key, value)

    # ---- the airplane --------------------------------------------------------
    def v(self):
        v = self.sim.get()
        if self.sim.age() > 3.0:
            raise Abort("no data from X-Plane for 3 s")
        if v.get("paused", 0) > 0.5:
            raise Abort("the sim is paused (a guard tripped, or the session ended)")
        return v

    def vs(self, v=None):
        return (v or self.v()).get("vy_ms", 0.0) * VS

    def wait(self, cond, limit_s, what):
        t0 = time.time()
        while time.time() - t0 < limit_s:
            self.v()
            if cond():
                return round(time.time() - t0, 1)
            time.sleep(0.1)
        self.log("NOT within", limit_s, "s:", what)
        return None

    def hold(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.v()
            time.sleep(0.1)

    def state(self):
        b = self.bus
        return {k: b.get(k) for k in ("APENG", "APLAT", "APVERT", "APVERTARM", "APALTCAP", "APMSG",
                                      "ILENG", "ILMSG", "APMISTRK", "APDISC", "APDISCSRC")}

    def record(self, step, **kw):
        v = self.sim.get()
        rec = {"t": round(time.time(), 3), "step": step, **kw,
               "air": {k: round(v.get(k, -99), 2) for k in ("pitch", "roll", "hdg_mag", "ias", "alt", "trim",
                                                           "servos", "ov_fd", "thr")},
               "vs": round(self.vs(v)), "state": self.state()}
        self.results.append(rec)
        with open(os.path.join(self.d, "steps.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        self.log("record", rec)

    # ---- the steps -----------------------------------------------------------
    def preflight(self):
        self.tag("preflight")
        ok = self.wait(lambda: "AP" in (self.bus.get("APCAPS") or ""), 30.0, "AP offered on APCAPS")
        inputs = {k: self.read(k) for k in ("ROLL", "PITCH", "TRACK", "ALT", "VS", "HEAD", "TAS", "IAS", "MAGVAR")}
        self.record("preflight", offered_after_s=ok, inputs={k: list(map(str, x)) for k, x in inputs.items()},
                    ilcaps=self.bus.get("ILCAPS"), apcaps=self.bus.get("APCAPS"))
        if ok is None:
            raise Abort("the autopilot was never offered: %s" % self.state())

    def lvl(self):
        self.tag("lvl")
        v0 = self.v()
        self.press("LVL")
        took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by LVL")
        if took is None:
            raise Abort("LVL did not engage: %s" % self.state())
        level = self.wait(lambda: abs(self.vs()) < 150 and abs(self.v().get("roll", 99)) < 3, 60.0, "level")
        self.hold(8.0)
        self.record("lvl", engaged_after_s=took, level_after_s=level,
                    from_pitch=round(v0.get("pitch", 0), 1), from_roll=round(v0.get("roll", 0), 1),
                    from_vs=round(self.vs(v0)))
        if took is None:
            raise Abort("LVL did not engage: %s" % self.state())

    def alt_hold(self, secs=30.0):
        self.tag("alt")
        self.press("ALT")
        took = self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
        ref = self.v().get("alt", 0)
        lo = hi = ref
        end = time.time() + secs
        while time.time() < end:
            a = self.v().get("alt", ref)
            lo, hi = min(lo, a), max(hi, a)
            time.sleep(0.1)
        self.record("alt", taken_after_s=took, at_press_ft=round(ref), low_ft=round(lo), high_ft=round(hi),
                    altref=self.bus.get("APALTREF"))

    def vs_capture(self, step, delta_ft, rate, limit_s=170.0):
        """VS at ``rate`` toward an ALTSEL ``delta_ft`` away, then the capture."""
        self.tag(step, vs_cmd=rate)
        a0 = self.v().get("alt", 0)
        sel = int(round((a0 + delta_ft) / 100.0)) * 100
        self.set("ALTSEL", sel)
        self.set("VSSEL", int(rate))
        time.sleep(0.5)
        self.press("VS")
        took = self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken")
        t90 = self.wait(lambda: self.vs() / rate >= 0.9, 40.0, "90% of the rate")
        rates = []
        cap_at = None
        t0 = time.time()
        while time.time() - t0 < limit_s:
            v = self.v()
            if self.bus.get("APALTCAP") == "True" and cap_at is None:
                cap_at = (round(time.time() - t0, 1), round(v.get("alt", 0)))
            if cap_at is None and t90 is not None:
                rates.append(self.vs(v))
            if self.bus.get("APVERT") == "ALT":
                break
            time.sleep(0.1)
        captured = self.bus.get("APVERT") == "ALT"
        self.tag(step + "_hold", alt_sel=sel)
        peak = 0.0
        end = time.time() + 25.0
        while time.time() < end:
            a = self.v().get("alt", sel)
            peak = max(peak, (a - sel) * (1 if rate > 0 else -1))
            time.sleep(0.1)
        rates = rates[len(rates) // 4:] or [0.0]
        self.record(step, altsel=sel, from_ft=round(a0), rate=rate, taken_after_s=took, t90_s=t90,
                    rate_mean=round(sum(rates) / len(rates)), rate_min=round(min(rates)), rate_max=round(max(rates)),
                    capture_started=cap_at, captured=captured, overshoot_ft=round(peak),
                    end_ft=round(self.v().get("alt", 0)))

    def hdg(self, step, delta):
        self.tag(step)
        h0 = self.val("HEAD", float)
        if h0 is None:
            self.record(step, result="NOT_RUN", why="no HEAD on the bus")
            return
        bug = round((h0 + delta) % 360.0)
        self.set("HEADBUG", bug)
        time.sleep(0.5)
        if self.bus.get("APLAT") != "HDG":
            self.press("HDG")
        took = self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")
        most = [0.0]

        def there():
            v = self.v()
            most[0] = max(most[0], abs(v.get("roll", 0)))
            h = self.val("HEAD", float)
            return h is not None and abs((h - bug + 180) % 360 - 180) < 2.0 and abs(v.get("roll", 99)) < 3.0
        on = self.wait(there, 100.0, "on the bug")
        a = [self.v().get("alt", 0)]
        self.hold(6.0)
        h1 = self.val("HEAD", float)
        self.record(step, from_hdg=round(h0, 1), bug=bug, taken_after_s=took, on_bug_after_s=on,
                    most_bank=round(most[0], 1), end_hdg=h1)

    def vs_only(self, step, rate, secs):
        """VS with ALTSEL far away: the rate alone."""
        self.tag(step, vs_cmd=rate)
        a0 = self.v().get("alt", 0)
        self.set("ALTSEL", int(round((a0 + (4000 if rate > 0 else -4000)) / 100.0)) * 100)
        self.set("VSSEL", int(rate))
        time.sleep(0.5)
        self.press("VS")
        took = self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken")
        t90 = self.wait(lambda: self.vs() / rate >= 0.9, 40.0, "90% of the rate")
        rates, ias0 = [], self.v().get("ias", 0)
        end = time.time() + secs
        while time.time() < end:
            v = self.v()
            rates.append(self.vs(v))
            if v.get("ias", 120) > 185 or v.get("ias", 120) < 90:
                self.log(step, "ended early: IAS", round(v["ias"]))
                break
            time.sleep(0.1)
        rates = rates[len(rates) // 3:] or [0.0]
        self.record(step, rate=rate, taken_after_s=took, t90_s=t90, rate_mean=round(sum(rates) / len(rates)),
                    rate_min=round(min(rates)), rate_max=round(max(rates)), ias_from=round(ias0),
                    ias_to=round(self.v().get("ias", 0)))

    def disconnect(self, step, verb):
        self.tag(step)
        self.press(verb)
        off = self.wait(lambda: self.bus.get("APENG") == "False", 5.0, "disengaged")
        cleared = self.wait(lambda: self.v().get("ov_fd", 1) < 0.5 and self.v().get("servos", 1) < 0.5, 5.0,
                            "override cleared and X-Plane's servos off")
        self.hold(2.0)
        self.record(step, verb=verb, disengaged_after_s=off, sim_released_after_s=cleared)

    def run(self):
        try:
            self.preflight()
            self.lvl()
            self.alt_hold()
            self.vs_capture("descend_500", -500, -500)
            self.vs_capture("climb_500", +400, +500)
            self.hdg("hdg_right", +60)
            self.hdg("hdg_left", -90)
            self.vs_only("descend_1000", -1000, 35.0)
            self.alt_hold(15.0)
            self.disconnect("disc_ap", "AP")
            self.tag("reengage")
            self.press("AP")
            took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
            self.hold(10.0)
            self.record("reengage", engaged_after_s=took)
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
    ap.add_argument("--profile", required=True)
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--driver", required=True)
    ap.add_argument("--gateway-src", required=True)
    ap.add_argument("--gateway-home", required=True)
    a = ap.parse_args()

    sys.path.insert(0, a.driver)
    sys.path.insert(0, a.gateway_src)
    from xpbench.session import Session
    from fixgw import netfix

    s = Session(a.profile, "sr22", a.runs,
                controller={"kind": "external", "data_out": "127.0.0.1:49001", "hold_s": 120})
    outdir = os.path.join(s.dir, "attx1")
    os.makedirs(outdir, exist_ok=True)

    env = dict(os.environ, SNAP_REAL_HOME=a.gateway_home, PYTHONPATH=a.gateway_src)
    gw_log = open(os.path.join(outdir, "gateway.log"), "w")
    gw = subprocess.Popen([sys.executable, "-c", "import fixgw.server as s; s.main()"],
                          env=env, stdout=gw_log, stderr=subprocess.STDOUT)

    phase, done = {}, threading.Event()
    s.on_phase = lambda ph: phase.setdefault(ph, time.time())
    s.should_release = lambda: "holding" in phase and time.time() - phase["holding"] >= 10.0
    s.should_stop = done.is_set
    stop = threading.Event()

    def fly():
        while "flying" not in phase:
            time.sleep(0.2)
        flight = None
        try:
            fix = netfix.Client("127.0.0.1", 3490)
            fix.connect()
            sim = attprobe.Sim("127.0.0.1", 49000, os.path.join(outdir, "truth.jsonl"))
            threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
            flight = Flight(sim, fix, outdir)
            threading.Thread(target=flight.poll_bus, daemon=True).start()
            end = time.time() + 60
            while time.time() < end:
                v = sim.get()
                if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
                    break
                time.sleep(0.1)
            flight.run()
        except Exception as e:
            print("flight thread:", type(e).__name__, e, flush=True)
        finally:
            if flight is not None:
                flight.stop.set()
            time.sleep(2.0)
            done.set()

    threading.Thread(target=fly, daemon=True).start()
    try:
        r = s.run()
    finally:
        stop.set()
        gw.terminate()
        try:
            gw.wait(10)
        except Exception:
            gw.kill()
        gw_log.close()
    print(json.dumps({k: r.get(k) for k in ("outcome", "reason", "duration_s")}, indent=2))
    print("ATTX1_OUT", outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
