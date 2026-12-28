#!/usr/bin/env python3
"""ATTBOUND1: the two worst cases of 9.11's residual, measured on ATTSIM1.

    PYTHONPATH=.:src python3 doc/evidence/attbound1/residual.py [OUT.md]

from the repository root. A wrong law that stays inside the bounds and
limits is flown until a bound lets go (doc/flight_guidance.md 9.11, "What
is left"). The reviews on fix-gateway#777 estimated the two worst cases;
this flies them on ``tests/sr22_model.py`` with this branch's guidance
computer and the provider's bounds (``fixgw.inner_loop.Bounds``), so the
numbers are measured on the model, not estimated:

1. **Out of ALT hold** at 145 KTAS and 8,000 ft, the pitch law replaced by
   one that asks -10 deg. The provider slews it at the 0.2 g band and lets
   go at the altitude bound.
2. **In VS toward a distant ALTSEL** (3,000 ft), at -500 and -1,000 fpm,
   the same law. The rate bound lets go.
3. **LVL from ATTX1's hand-over**, the law going wrong at the press, at -10
   deg and at -2.5 deg (under the rate bound): Safety and Compliance's C1
   on AER-9203, the worst case of the three.

After the release the model flies the last command through the pilot's
recognition time (1 s and 3 s): X-Plane holds the last command it was
written, and nothing on the model trims it away, so this is the long end.
The pull-out is then a constant 0.25 g from the vertical speed reached,
``h = vs^2 / (2 x 0.25 g)``, as the estimates took it. The throttle is the
recordings' 0.58 throughout: the speed rises on the pilot's power, past the
fit's 7,200 to 8,100 ft and 140 KIAS, which the table says.
"""

import importlib
import sys

import fixgw.database as fixdb  # noqa: E402
from fixgw import quorum  # noqa: E402
from tests.plugins.guidance.test_guidance import DT, Flight  # noqa: E402
from tests.sr22_model import SR22Fitted  # noqa: E402

G_FPS2 = 32.174
PULL_G = 0.25
WRONG_PITCH = -10.0


def fresh_db():
    importlib.reload(fixdb)
    importlib.reload(quorum)
    quorum.nodeid = 1
    quorum.vote_key = "QVOTE1"
    fixdb.init("src/fixgw/config/database.yaml")
    for _ in range(300):
        try:
            if fixdb.get_raw_item("ZZLOADER") is not None:
                break
        except Exception:
            pass
    return fixdb


def pull_out_ft(vs_fpm):
    v = abs(vs_fpm) / 60.0
    return v * v / (2.0 * PULL_G * G_FPS2)


def after_release(f, seconds):
    """The model flying the last command for ``seconds``: (alt, vs)."""
    for _ in range(int(round(seconds / DT))):
        f.il.step(DT)
    return f.il.air.alt_ft, f.il.air.vs_fpm


def go_wrong(f):
    """The law goes wrong now; step until the provider lets go. Returns
    (seconds, when the rate error first passed 1,000 fpm, or None)."""
    want = f.il.vert
    f.gc._pitch = lambda inp, w: WRONG_PITCH
    t, passed = 0.0, None
    while f.r("APENG"):
        f.step()
        t += DT
        if passed is None and want is not None and want.verb == "VS" \
                and abs(f.il.vs_fpm - want.values[0]) > 1000.0:
            passed = t
        assert t < 120.0, "never released"
    return t, passed


def case_alt(rec_s):
    fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=8000.0, tas=145.0)
    f.engage()
    f.press("ALT")
    f.step(10.0)
    ref = f.r("APALTREF")
    t, _passed = go_wrong(f)
    at = dict(t=t, why=f.r("APMSG"), below=ref - f.il.alt_ft, vs=f.il.vs_fpm,
              vs_true=f.il.air.vs_fpm, ias=f.il.air.ias_kt, pitch=f.il.air.pitch)
    alts, last = [], 0.0
    for r in sorted(rec_s):
        alt, vs = after_release(f, r - last)
        last = r
        alts.append((r, ref - alt + pull_out_ft(vs), vs))
    f.gc.close()
    f.il.close()
    return at, alts


def case_vs(rate, rec_s):
    fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=8000.0, tas=145.0)
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", rate)
    f.step(30.0)
    alt0 = f.il.alt_ft
    t, passed = go_wrong(f)
    path = alt0 + rate / 60.0 * t
    at = dict(t=t, passed=passed, why=f.r("APMSG"), below=path - f.il.alt_ft,
              vs=f.il.vs_fpm, vs_true=f.il.air.vs_fpm, ias=f.il.air.ias_kt,
              pitch=f.il.air.pitch)
    alts, last = [], 0.0
    for r in sorted(rec_s):
        alt, vs = after_release(f, r - last)
        last = r
        path_then = alt0 + rate / 60.0 * (t + r)
        alts.append((r, path_then - alt + pull_out_ft(vs), vs))
    f.gc.close()
    f.il.close()
    return at, alts


def case_lvl(wrong, rec_s):
    """LVL pressed at ATTX1's hand-over (7,984 ft, -9.4 deg, -1,946 fpm,
    95 KIAS), the pitch law asking ``wrong`` from the press: below the
    altitude at the press (Safety and Compliance on AER-9203, C1)."""
    fresh_db()
    f = Flight(fixdb, standin=SR22Fitted, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    f.gc._pitch = lambda inp, w: wrong
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    press, t = f.gc.lvl_from, 0.0
    while f.r("APENG"):
        f.step()
        t += DT
        assert t < 120.0, "never released"
    at = dict(t=t, why=f.r("APMSG"), below=press - f.il.alt_ft, vs=f.il.vs_fpm,
              vs_true=f.il.air.vs_fpm, ias=f.il.air.ias_kt, pitch=f.il.air.pitch)
    alts, last = [], 0.0
    for r in sorted(rec_s):
        alt, vs = after_release(f, r - last)
        last = r
        alts.append((r, press - alt + pull_out_ft(vs), vs))
    f.gc.close()
    f.il.close()
    return at, alts


def main():
    rec = (1.0, 3.0)
    lines = ["# ATTBOUND1: 9.11's residual, measured on ATTSIM1", "",
             "From `doc/evidence/attbound1/residual.py`. The pitch law is replaced by one "
             "that asks %g deg; the provider's 0.2 g band slews it; the bound named lets go. "
             "Recognition flies the last command; the pull-out is %.2f g from the rate "
             "reached." % (WRONG_PITCH, PULL_G), ""]
    at, alts = case_alt(rec)
    lines += ["## 1. Out of ALT hold, 145 KTAS, 8,000 ft", "",
              "| | |", "|---|---|",
              "| released by | %s |" % at["why"],
              "| after | %.1f s |" % at["t"],
              "| below the held altitude | %.0f ft |" % at["below"],
              "| VSI then (height's rate) | %.0f fpm (%.0f) |" % (at["vs"], at["vs_true"]),
              "| IAS, pitch then | %.0f kt, %.1f deg |" % (at["ias"], at["pitch"])]
    for r, loss, vs in alts:
        lines.append("| total loss, %g s recognition, then the pull-out | %.0f ft (from %.0f fpm) |"
                     % (r, loss, vs))
    lines.append("")
    for rate in (-500, -1000):
        at, alts = case_vs(rate, rec)
        lines += ["## 2. VS %d toward 3,000 ft, 145 KTAS, from 8,000 ft" % rate, "",
                  "| | |", "|---|---|",
                  "| released by | %s |" % at["why"],
                  "| after | %.1f s |" % at["t"],
                  "| the rate error past 1,000 fpm after | %s |" % (
                      "%.1f s" % at["passed"] if at["passed"] is not None else "never"),
                  "| below the path it should have flown | %.0f ft |" % at["below"],
                  "| VSI then (height's rate) | %.0f fpm (%.0f) |" % (at["vs"], at["vs_true"]),
                  "| IAS, pitch then | %.0f kt, %.1f deg |" % (at["ias"], at["pitch"])]
        for r, loss, vs in alts:
            lines.append("| below the path, %g s recognition, then the pull-out | %.0f ft "
                         "(from %.0f fpm) |" % (r, loss, vs))
        lines.append("")
    for wrong in (WRONG_PITCH, -2.5):
        at, alts = case_lvl(wrong, rec)
        lines += ["## 3. LVL from ATTX1's hand-over, the law asking %g deg" % wrong, "",
                  "| | |", "|---|---|",
                  "| released by | %s |" % at["why"],
                  "| after | %.1f s |" % at["t"],
                  "| below the altitude at the press | %.0f ft |" % at["below"],
                  "| VSI then (height's rate) | %.0f fpm (%.0f) |" % (at["vs"], at["vs_true"]),
                  "| IAS, pitch then | %.0f kt, %.1f deg |" % (at["ias"], at["pitch"])]
        for r, loss, vs in alts:
            lines.append("| below the press, %g s recognition, then the pull-out | %.0f ft "
                         "(from %.0f fpm) |" % (r, loss, vs))
        lines.append("")
    text = "\n".join(lines)
    print(text)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w") as out:
            out.write(text)


if __name__ == "__main__":
    main()
