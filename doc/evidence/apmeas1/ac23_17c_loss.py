#!/usr/bin/env python3
"""APMEAS1: 9.11's wrong-law cases, counted by AC 23-17C's method.

    PYTHONPATH=.:src python3 doc/evidence/apmeas1/ac23_17c_loss.py [OUT.md]

from the repository root. ``doc/evidence/attbound1/residual.py`` lets a
wrong law fly until a bound releases it, and only then adds the pilot's
recognition time. AC 23-17C counts from the pilot's recognition of the
malfunction, "through a deviation of the airplane from the intended flight
path, abnormal control movements, or by a reliable failure warning system",
plus a delay: 3 s in climb, cruise and descent, 1 s in manoeuvring and
approach. This script flies the same cases on the same model
(``tests/sr22_model.py``), keeps the whole time history, and gives the loss
from each moment a recognition could be claimed:

- **alert**: the first thing the system itself says (``APMISTRK``, a
  mistrack on the status, or a message on ``APMSG``), while still engaged;
- **release**: the bound or check that lets go, which is what residual.py
  counts from (its numbers are reproduced here as a check);
- **VSI 500**: the VSI 500 fpm from the rate the mode should fly. An
  assumption about a monitoring pilot, not a measurement;
- **pitch 5**: the pitch 5 deg from where it was when the law went wrong.
  An assumption, as above;
- **alt 100**: 100 ft from the held altitude or the path. An assumption;
- for LVL, **no recovery 3 s**: 3 s after the press with the descent not
  reduced by 200 fpm. An assumption.

From the recognition the fault goes on for the delay: the wrong law still
flying if the autopilot is still engaged, the last command held if it has
let go (X-Plane holds what it was last written). Then a pull-out at a
constant load factor from the rate reached, ``vs^2 / (2 n g)``, at 0.25 g
(residual.py's) and at 0.5 g (AC 25.1329-1C: "an incremental normal
acceleration in the order of 0.5 g is considered the maximum for this type
of maneuver").

The approach stand-ins (7 and 8) fly at 95 KIAS on the model's own
conversion, on the throttle that trims each case (level for ALT, -500 fpm
for VS) from the model's speed equation, as AERO re-ran them. The cruise
and descent cases keep the fit's 0.58.

Nothing here changes a bound, a law or a caution. No simulator was flown.
"""

import math
import sys

import fixgw.database as fixdb  # noqa: E402
from tests.plugins.guidance.test_guidance import DT, Flight  # noqa: E402
from tests.sr22_model import (DRAG_B, DRAG_C, IDLE_THRUST_A, TAS_PER_IAS,  # noqa: E402
                              THROTTLE_FIT, THRUST_A, SR22Fitted)
from tests.standin_inner_loop import G_MPS2, KT_TO_MPS  # noqa: E402

sys.path.insert(0, "doc/evidence/attbound1")
import residual  # noqa: E402

G_FPS2 = 32.174
WRONG_PITCH = -10.0
TAIL_S = 3.5            # flown past the release, for the 3 s delay
DELAYS = (1.0, 3.0)
PULLS = (0.25, 0.5)
APPROACH_KIAS = 95.0    # X-Plane's IAS at ATTX1's hand-over
APPROACH_TAS = APPROACH_KIAS * TAS_PER_IAS      # on the model at its fitted 8,000 ft


def trim_power(tas, vs_fpm):
    """The throttle that holds ``tas`` on ``vs_fpm`` at 1 g along the path,
    from the model's speed equation. The line from idle to the fit's 0.58 is
    the model's assumption, not a fit."""
    v = tas * KT_TO_MPS
    gamma = math.asin(vs_fpm * 0.3048 / 60.0 / v)
    n = math.cos(gamma)
    thrust = v * (DRAG_B * v * v + DRAG_C * n * n / (v * v) + G_MPS2 * math.sin(gamma))
    return (thrust - IDLE_THRUST_A) / (THRUST_A - IDLE_THRUST_A) * THROTTLE_FIT


def pull_out_ft(vs_fpm, g):
    v = abs(vs_fpm) / 60.0
    return v * v / (2.0 * g * G_FPS2)


def alert(f):
    """What the system is saying, or None."""
    try:
        if f.r("APMISTRK"):
            return "AP MISTRACK"
    except Exception:
        pass
    if f.gc.status["mistracks"]:
        return f.gc.status["mistracks"][0]
    return None


class Trace:
    """The flight from the moment the law goes wrong: one row per step."""

    def __init__(self, f, ref, rate=0.0):
        self.f, self.rows, self.t = f, [], 0.0
        self.ref0, self.rate = ref, rate     # the path: ref0 + rate x t
        self.pitch0 = f.il.air.pitch
        self.first_alert = None
        self.released = None
        self.why = None

    def path(self, t):
        return self.ref0 + self.rate / 60.0 * t

    def note(self):
        f = self.f
        self.rows.append(dict(t=self.t, below=self.path(self.t) - f.il.air.alt_ft,
                              vs=f.il.air.vs_fpm, vsi=f.il.vs_fpm, pitch=f.il.air.pitch,
                              ias=f.il.air.ias_kt))

    def fly(self):
        f = self.f
        self.note()
        while f.r("APENG"):
            f.step()
            self.t += DT
            self.note()
            if self.first_alert is None and f.r("APENG") and alert(f):
                self.first_alert = (self.t, alert(f))
            assert self.t < 120.0, "never released"
        self.released, self.why = self.t, f.r("APMSG")
        for _ in range(int(round(TAIL_S / DT))):
            f.il.step(DT)
            self.t += DT
            self.note()

    def first(self, cond):
        for r in self.rows:
            if cond(r):
                return r["t"]
        return None

    def at(self, t):
        return min(self.rows, key=lambda r: abs(r["t"] - t))

    def loss(self, t_rec, delay, g):
        """Below the path at the bottom of the pull-out, or None when the
        history does not reach that far."""
        t = t_rec + delay
        if t > self.rows[-1]["t"] + 1e-6:
            return None
        r = self.at(t)
        return r["below"] + pull_out_ft(r["vs"], g)


def wrong(f, pitch=WRONG_PITCH):
    f.gc._pitch = lambda inp, w: pitch


def case_alt(tas, power=None):
    residual.fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=8000.0, tas=tas)
    f.il.power = power
    f.engage()
    f.press("ALT")
    f.step(10.0)
    tr = Trace(f, f.r("APALTREF"))
    wrong(f)
    tr.fly()
    f.gc.close()
    f.il.close()
    return tr


def case_vs(rate, tas, power=None):
    residual.fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=8000.0, tas=tas)
    f.il.power = power
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", rate)
    f.step(30.0)
    tr = Trace(f, f.il.air.alt_ft, rate)
    wrong(f)
    tr.fly()
    f.gc.close()
    f.il.close()
    return tr


def case_lvl(pitch, bounds_alone=False):
    residual.fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    wrong(f, pitch)
    if bounds_alone:
        f.gc._watch_air_data = lambda inp, now: None
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    tr = Trace(f, f.gc.lvl_from)
    tr.fly()
    f.gc.close()
    f.il.close()
    return tr


def events(tr, kind):
    """(name, time or None, note) for each recognition that could be claimed."""
    ev = []
    if tr.first_alert:
        ev.append(("alert: %s" % tr.first_alert[1], tr.first_alert[0]))
    else:
        ev.append(("alert: none before the release", None))
    ev.append(("release: %s" % tr.why, tr.released))
    if kind == "lvl":
        vs0 = tr.rows[0]["vsi"]
        t = 3.0 if tr.at(3.0)["vsi"] < vs0 + 200.0 else None
        ev.append(("assumed: no recovery 3 s after the press", t))
    else:
        ev.append(("assumed: VSI 500 fpm off the mode's rate",
                   tr.first(lambda r: abs(r["vsi"] - tr.rate) > 500.0)))
        ev.append(("assumed: pitch 5 deg from where it was",
                   tr.first(lambda r: abs(r["pitch"] - tr.pitch0) > 5.0)))
        ev.append(("assumed: 100 ft off the altitude or path",
                   tr.first(lambda r: abs(r["below"]) > 100.0)))
    return ev


def table(title, tr, kind, regime):
    out = ["## %s" % title, "",
           "AC 23-17C delay for this regime: **%s**. Loss is below %s, in ft, at the bottom "
           "of the pull-out." % (regime, "the altitude at the press" if kind == "lvl"
                                 else "the held altitude or the path it should have flown"), "",
           "%.0f model KIAS when the law goes wrong." % tr.rows[0]["ias"], "",
           "| Recognition | at | then | 1 s, 0.25 g | 1 s, 0.5 g | 3 s, 0.25 g | 3 s, 0.5 g |",
           "|---|---|---|---|---|---|---|"]
    for name, t in events(tr, kind):
        if t is None:
            out.append("| %s | - | - | - | - | - | - |" % name)
            continue
        r = tr.at(t)
        cells = []
        for d in DELAYS:
            for g in PULLS:
                v = tr.loss(t, d, g)
                cells.append("-" if v is None else "%.0f" % v)
        out.append("| %s | %.1f s | %.0f ft, %.0f fpm, %.1f deg | %s |"
                   % (name, t, r["below"], r["vs"], r["pitch"], " | ".join(cells)))
    out.append("")
    return out


def main():
    lines = ["# APMEAS1: 9.11's wrong-law cases by AC 23-17C's method", "",
             "From `doc/evidence/apmeas1/ac23_17c_loss.py`, on ATTSIM1's fitted SR22 "
             "(`tests/sr22_model.py`). The pitch law is replaced by one asking %g deg, as in "
             "`doc/evidence/attbound1/residual.py`. Each row is a moment the pilot's "
             "recognition could be claimed; the fault flies on for the delay, then a "
             "constant-g pull-out. Rows marked *assumed* are assumptions about a monitoring "
             "pilot for Safety and Compliance to accept or change, not measurements. The "
             "*release* rows at 0.25 g are residual.py's own figures." % WRONG_PITCH, ""]
    lines += table("1. Out of ALT hold, 145 KTAS (cruise)", case_alt(145.0), "alt", "3 s")
    lines += table("2. VS -500 toward 3,000 ft, 145 KTAS (descent)",
                   case_vs(-500, 145.0), "vs", "3 s")
    lines += table("3. VS -1,000 toward 3,000 ft, 145 KTAS (descent)",
                   case_vs(-1000, 145.0), "vs", "3 s")
    lines += table("4. LVL from ATTX1's hand-over, the law asking -10 deg",
                   case_lvl(WRONG_PITCH), "lvl", "1 s (manoeuvring)")
    lines += table("5. The same, the provider's bounds alone (the guidance computer's "
                   "air-data check stubbed)", case_lvl(WRONG_PITCH, True), "lvl",
                   "1 s (manoeuvring)")
    lines += table("6. LVL from ATTX1's hand-over, the law asking -2.5 deg",
                   case_lvl(-2.5), "lvl", "1 s (manoeuvring)")
    p_alt, p_vs = trim_power(APPROACH_TAS, 0.0), trim_power(APPROACH_TAS, -500.0)
    lines += table("7. Approach stand-in: ALT hold at %g KIAS, as at an MDA, throttle %.2f"
                   % (APPROACH_KIAS, p_alt),
                   case_alt(APPROACH_TAS, p_alt), "alt", "1 s (approach)")
    lines += table("8. Approach stand-in: VS -500 at %g KIAS, as on a path, throttle %.2f"
                   % (APPROACH_KIAS, p_vs),
                   case_vs(-500, APPROACH_TAS, p_vs), "vs", "1 s (approach)")
    text = "\n".join(lines)
    print(text)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w") as out:
            out.write(text)


if __name__ == "__main__":
    main()
