#!/usr/bin/env python3
"""XPSYNC2 (AER-9147): in the switch's attitude position, with the xplane
autopilot adapter on targets only, the panel's settings reach X-Plane's dials,
and X-Plane's own autopilot modes cannot fly the airplane toward those dials
while our guidance computer flies it through the flight director override
(XPB-034).

    python xpsync2_flight.py --out DIR --src TREE/src [--xp HOST] [--netfix-port N]

Runs on the Beelink beside a private gateway (gateway.sh). Truth is
attprobe.Sim, its own RREF socket at 20 Hz, with X-Plane's target dials and
mode datarefs added. The bus is logged at 5 Hz (attx1_flight.Flight).

1. In the hold (the sim paused): the seven settings are written on the bus and
   read back from X-Plane's dials. NAV1CRS 088, NAV2CRS 094 and HEADBUG 114 are
   Bill's table of 2026-12-25. Then READY.
2. After DIR/GO (the session released): the heading bug is checked again (the
   knob may not step while paused). LVL, then ALT.
3. ``level``: X-Plane's own HDG and VS modes are pressed from this script,
   then the panel's HEADBUG goes 90 deg off the nose, VSSEL to +1500 and
   ALTSEL 1,500 ft up. Our guidance computer is in LVL and ALT, which use
   none of them. The airplane must stay level, on its heading and altitude.
4. ``turn``: our HDG to 60 deg right. Once the bank passes 10 deg, ALTSEL goes
   1,500 ft down and VSSEL to -1500. Our ALT holds; the airplane must not
   leave its altitude in the turn.
5. DISC: the override cleared and X-Plane's servos off. DONE.

DIR/STOP ends it early.
"""
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
from attx1_flight import Abort, Flight                  # noqa: E402

# X-Plane's target dials (as the adapter's TARGETS) and its own modes.
DIALS = [
    ("hdg_dial", "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot"),
    ("nav1_obs", "sim/cockpit2/radios/actuators/nav1_obs_deg_mag_pilot"),
    ("nav2_obs", "sim/cockpit2/radios/actuators/nav2_obs_deg_mag_pilot"),
    ("baro", "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"),
    ("vvi_dial", "sim/cockpit2/autopilot/vvi_dial_fpm"),
    ("ias_dial", "sim/cockpit2/autopilot/airspeed_dial_kts"),
    ("alt_hold", "sim/cockpit2/autopilot/altitude_hold_ft"),
]
for _n, _d in DIALS:
    attprobe.DREFS.append((_n, _d))
    attprobe.NAMES.append(_n)

# key -> (truth name, tolerance, angle)
SETTINGS = {
    "NAV1CRS": ("nav1_obs", 0.6, True),
    "NAV2CRS": ("nav2_obs", 0.6, True),
    "HEADBUG": ("hdg_dial", 0.6, True),
    "ALTSEL": ("alt_dial", 1.0, False),
    "VSSEL": ("vvi_dial", 1.0, False),
    "IASSEL": ("ias_dial", 0.1, False),
    "BARO": ("baro", 0.006, False),
}
HOLD_TABLE = {"NAV1CRS": 88, "NAV2CRS": 94, "HEADBUG": 114, "ALTSEL": 9000, "VSSEL": 500,
              "IASSEL": 130, "BARO": 29.92}
# s1 (2026-12-27): the X-Plane machine's hardware throttle sat at idle (0.07)
# and the SR22 slowed to the bench's 78 kt guard in ALT. As AER-8909's kit,
# the throttle is held at ATTX1's 0.586 under override_throttles, once a
# second, and handed back at the end.
THROTTLE = 0.586
OV_THR = "sim/operation/override/override_throttles"
XP_HDG = "sim/autopilot/heading"         # X-Plane's own HDG mode
XP_VS = "sim/autopilot/alt_vs"           # X-Plane's own VS mode


def diff(a, b, angle):
    d = a - b
    return (d + 180.0) % 360.0 - 180.0 if angle else d


def hand_on_throttle(sim, stop):
    while not stop.is_set():
        sim.dref(OV_THR, 1)
        sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
        stop.wait(1.0)
    for _ in range(3):
        sim.dref(OV_THR, 0)
        time.sleep(0.2)


class Sync(Flight):
    def settings(self, step, want, limit_s, keys=None):
        """Each setting on the bus, read back from X-Plane's dial; the bus checked
        to still hold the panel's value."""
        keys = keys or list(want)
        t0 = time.time()
        got = {}
        while time.time() - t0 < limit_s:
            v = self.sim.get()
            got = {k: v.get(SETTINGS[k][0]) for k in keys}
            if all(g is not None and abs(diff(g, want[k], SETTINGS[k][2])) <= SETTINGS[k][1]
                   for k, g in got.items()):
                break
            time.sleep(0.2)
        rows = {}
        for k in keys:
            bus = self.val(k, float)
            g = got.get(k)
            rows[k] = {"panel": want[k], "bus": bus, "xplane": None if g is None else round(g, 3),
                       "ok": g is not None and abs(diff(g, want[k], SETTINGS[k][2])) <= SETTINGS[k][1]
                       and bus is not None and abs(diff(bus, want[k], SETTINGS[k][2])) <= SETTINGS[k][1]}
        rec = {"after_s": round(time.time() - t0, 1), "rows": rows,
               "result": "PASS" if all(r["ok"] for r in rows.values()) else "FAIL"}
        with open(os.path.join(self.d, "steps.jsonl"), "a") as f:
            f.write(json.dumps({"t": round(time.time(), 3), "step": step, **rec}) + "\n")
        self.results.append({"step": step, **rec})
        self.log("record", step, json.dumps(rec))
        return rec

    def modes(self):
        v = self.sim.get()
        return {k: v.get(k) for k in ("servos", "ov_fd", "ov_fd_p", "ov_fd_r", "hmode", "amode",
                                      "ap_mode", "fd_mode")}

    def engaged(self, step):
        """A step is judged only with our autopilot flying. s2 (2026-12-27): a
        restart of the bench's own fixgw cleared the override (its standing
        xplane_inner does that at start) and X-Plane's servos went off; the
        airplane then flew by itself."""
        v = self.sim.get()
        if self.bus.get("APENG") != "True" or v.get("servos", 0) < 0.5 or v.get("ov_fd", 0) < 0.5:
            raise Abort("%s: our autopilot is not flying: %s %s" % (step, self.state(), self.modes()))

    def watch(self, secs, ref_alt, ref_hdg, until=None):
        """Worst deviations over ``secs`` (or until ``until()``)."""
        w = {"most_bank": 0.0, "alt_lo": 0.0, "alt_hi": 0.0, "vs_lo": 0.0, "vs_hi": 0.0,
             "hdg_dev": 0.0}
        end = time.time() + secs
        while time.time() < end:
            self.engaged(self.sim.tag.get("step", "?"))
            v = self.v()
            w["most_bank"] = max(w["most_bank"], abs(v.get("roll", 0.0)))
            da = v.get("alt", ref_alt) - ref_alt
            w["alt_lo"], w["alt_hi"] = min(w["alt_lo"], da), max(w["alt_hi"], da)
            vs = self.vs(v)
            w["vs_lo"], w["vs_hi"] = min(w["vs_lo"], vs), max(w["vs_hi"], vs)
            if ref_hdg is not None:
                w["hdg_dev"] = max(w["hdg_dev"], abs(diff(v.get("hdg_mag", ref_hdg), ref_hdg, True)))
            if until is not None and until():
                break
            time.sleep(0.1)
        return {k: round(x, 1) for k, x in w.items()}

    def level(self):
        self.tag("level")
        self.engaged("level")
        v0 = self.v()
        alt0, hdg0 = v0.get("alt", 0.0), v0.get("hdg_mag", 0.0)
        before = self.modes()
        self.sim.cmnd(XP_HDG)
        time.sleep(0.5)
        self.sim.cmnd(XP_VS)
        time.sleep(2.0)
        pressed = self.modes()
        want = {"HEADBUG": round((hdg0 + 90.0) % 360.0), "VSSEL": 1500,
                "ALTSEL": int(round((alt0 + 1500.0) / 100.0)) * 100}
        for k, x in want.items():
            self.set(k, x)
        dials = self.settings("level_dials", want, 60.0)
        w = self.watch(40.0, alt0, hdg0)
        after = self.modes()
        ok = w["most_bank"] < 5.0 and w["hdg_dev"] < 5.0 and -60.0 < w["alt_lo"] and w["alt_hi"] < 60.0
        self.record("level", result="PASS" if ok else "FAIL", from_alt=round(alt0), from_hdg=round(hdg0, 1),
                    modes_before=before, modes_pressed=pressed, modes_after=after, dials=dials["result"],
                    **w)

    def turn(self):
        self.tag("turn")
        self.engaged("turn")
        v0 = self.v()
        alt0 = v0.get("alt", 0.0)
        h0 = self.val("HEAD", float)
        bug = round((h0 + 60.0) % 360.0)
        self.set("HEADBUG", bug)
        time.sleep(0.5)
        self.press("HDG")
        took = self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")
        banked = self.wait(lambda: abs(self.v().get("roll", 0.0)) > 10.0, 30.0, "banked 10 deg")
        want = {"ALTSEL": int(round((alt0 - 1500.0) / 100.0)) * 100, "VSSEL": -1500}
        for k, x in want.items():
            self.set(k, x)
        modes = self.modes()

        def there():
            h = self.val("HEAD", float)
            return h is not None and abs(diff(h, bug, True)) < 2.0 and abs(self.v().get("roll", 99)) < 3.0
        w = self.watch(100.0, alt0, None, until=there)
        on = there()
        w2 = self.watch(10.0, alt0, None)
        dials = self.settings("turn_dials", dict(want, HEADBUG=bug), 5.0)
        ok = (took is not None and on and w["most_bank"] < 27.0
              and -60.0 < min(w["alt_lo"], w2["alt_lo"]) and max(w["alt_hi"], w2["alt_hi"]) < 60.0)
        self.record("turn", result="PASS" if ok else "FAIL", from_alt=round(alt0), from_hdg=h0, bug=bug,
                    taken_after_s=took, banked_after_s=banked, on_bug=on, modes=modes,
                    dials=dials["result"], turn=w, after=w2)

    def run(self):
        try:
            self.preflight()
            self.settings("table_in_flight", HOLD_TABLE, 20.0, keys=["HEADBUG"])
            self.lvl()
            self.alt_hold(20.0)
            self.level()
            self.turn()
            self.disconnect("disc", "DISC")
            panel = {k: self.val(k, float) for k in SETTINGS}
            self.settings("end_dials", {k: x for k, x in panel.items() if x is not None}, 5.0)
            self.record("end", result="FINISHED", modes=self.modes())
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
    for _ in range(90):                 # netfix may listen after the unit is up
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
    flight = Sync(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    # The hold: X-Plane answers (paused) and the gateway offers AP; the table.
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
    flight.tag("hold_table")
    for k, x in HOLD_TABLE.items():
        flight.set(k, x)
    table = flight.settings("hold_table", HOLD_TABLE, 20.0)
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "table": table["result"],
                              "paused": sim.get().get("paused")}))
    flight.log("READY", flight.bus.get("APCAPS"))
    while not os.path.exists(os.path.join(out, "GO")):
        if stopped():
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    flight.log("GO")
    hand = threading.Event()
    thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
    thr.start()
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    try:
        flight.run()
    finally:
        flight.stop.set()
        hand.set()
        thr.join(3.0)
        flight.log("throttle handed back (%s 0)" % OV_THR)
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(flight.results[-1] if flight.results else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
