#!/usr/bin/env python3
"""ILMON1: the wrong-law loss per monitoring tier, by AC 23-17C's method.

    PYTHONPATH=.:src python3 doc/evidence/ilmon1/tier_loss.py [OUT.md]

from the repository root. APMEAS1's cases (``doc/evidence/apmeas1/``), on
the same model (ATTSIM1's fitted SR22, ``tests/sr22_model.py``), re-run for
each tier configuration that can be flown today:

- **Soft IFR, met**: one gateway, and a provider that runs 9.11's bounds and
  limits (``BOUNDS``, ``LIMITS``), as every gateway-hosted attitude-level
  provider does. APMEAS1's own configuration.
- **Soft IFR, not met**: one gateway, and a provider that declares nothing
  and runs nothing: its bounds and limits taken out, the command flown as
  sent. What a provider that brings nothing costs.

Hard IFR's second lane is not modelled: the lanes are CERT13b to CERT13e's,
and ILMON1 adds no lane mechanism. Sim has no height.

Each case counts from **the first thing the system says or does**, an alert
(``AP MISTRACK``) or a release, whichever comes first, and not from a pilot's
scan: a single pilot in instrument conditions is the last monitor in Soft
IFR, and 9.12 credits no scan to one. Then AC 23-17C's delay for the regime
(3 s in cruise and descent, 1 s on approach and in manoeuvring), the fault
flying on (the last command held after a release), and a 0.25 g pull-out.
Twice the loss is AC 25.1329-1C para 101b(4)(d)4(bb)'s rule for a system
"not failure protected", a transport rule taken for scale as in 9.12.

With no bounds a wrong law is never released by the provider. The flight
is cut 60 s after the law goes wrong, or at the recognition plus 3.5 s.

Nothing here changes a bound, a law or a caution. No simulator was flown.
"""

import math
import sys

sys.path.insert(0, "doc/evidence/apmeas1")
import ac23_17c_loss as ap  # noqa: E402
from ac23_17c_loss import (APPROACH_KIAS, APPROACH_TAS, DT, TAIL_S, WRONG_PITCH,  # noqa: E402
                           Trace, alert, trim_power)

HORIZON_S = 60.0
PULL_G = 0.25


class Cut(Trace):
    """APMEAS1's trace, cut at a horizon when nothing releases it."""

    def fly(self):
        f = self.f
        self.note()
        while f.r("APENG") and self.t < HORIZON_S:
            f.step()
            self.t += DT
            self.note()
            if self.first_alert is None and f.r("APENG") and alert(f):
                self.first_alert = (self.t, alert(f))
            if self.first_alert is not None and self.t > self.first_alert[0] + TAIL_S:
                break
        if not f.r("APENG"):
            self.released, self.why = self.t, f.r("APMSG")
            for _ in range(int(round(TAIL_S / DT))):
                f.il.step(DT)
                self.t += DT
                self.note()


def unbounded(il):
    """The provider's bounds and limits out: the command flown as sent."""
    il._bounded = lambda a, lat, vert, own, now: (a.pitch, a.bank, "")


def run(case, bounds):
    """APMEAS1's case functions with the trace cut and, for a provider that
    brings nothing, its bounds out. They build the flight inside, so the
    trace class and the stand-in are swapped for the call."""
    ap.Trace = Cut
    made = []
    flight = ap.Flight

    def make(*a, **kw):
        f = flight(*a, **kw)
        if not bounds:
            unbounded(f.il)
        made.append(f)
        return f
    ap.Flight = make
    try:
        return case()
    finally:
        ap.Flight, ap.Trace = flight, Trace


def first_cue(tr):
    """(time, what) of the first alert or release, or (None, ...)."""
    cues = []
    if tr.first_alert:
        cues.append((tr.first_alert[0], tr.first_alert[1]))
    if tr.released is not None:
        cues.append((tr.released, "release: %s" % (tr.why or "?")))
    return min(cues) if cues else (None, "nothing within %g s" % HORIZON_S)


def row(name, use, delay, tr):
    t, what = first_cue(tr)
    if t is None:
        r = tr.rows[-1]
        return ("| %s | %s | %s | - | more than %.0f ft at %.0f s, at %.0f fpm | - |"
                % (name, use, what, r["below"], r["t"], r["vs"])), None
    loss = tr.loss(t, delay, PULL_G)
    return ("| %s | %s | %s at %.1f s | %g s | %.0f | %.0f |"
            % (name, use, what, t, delay, loss, 2 * loss)), loss


def cases():
    p_alt, p_vs = trim_power(APPROACH_TAS, 0.0), trim_power(APPROACH_TAS, -500.0)
    return (
        ("ALT hold, 145 KTAS", "cruise", 3.0, lambda: ap.case_alt(145.0)),
        ("VS -500 toward 3,000 ft, 145 KTAS", "descent", 3.0, lambda: ap.case_vs(-500, 145.0)),
        ("VS -1,000 toward 3,000 ft, 145 KTAS", "descent", 3.0,
         lambda: ap.case_vs(-1000, 145.0)),
        ("ALT at %g KIAS, as at an MDA" % APPROACH_KIAS, "approach", 1.0,
         lambda: ap.case_alt(APPROACH_TAS, p_alt)),
        ("VS -500 at %g KIAS, as on a path" % APPROACH_KIAS, "approach", 1.0,
         lambda: ap.case_vs(-500, APPROACH_TAS, p_vs)),
        # Bounds alone, the guidance computer's air-data check stubbed: its
        # release at 6.1 s reads a held-pitch dive as healthy air data gone
        # wrong, and Safety and Compliance plans on the bounds' figure (9.11).
        ("LVL from ATTX1's hand-over, law at %g deg, air-data check out" % WRONG_PITCH,
         "manoeuvring", 1.0, lambda: ap.case_lvl(WRONG_PITCH, True)),
    )


# Turbulence (Safety and Compliance on fix-gateway#850): MIL-F-8785C's
# vertical gust as merged by APMON1 (tests/plugins/guidance/test_divergence.py
# ``Turbulent``), at turbulence_loss.py's levels, SEEDS seeds a level. A
# figure is the worst seed of every case it covers, at every level.
LEVELS = (("calm", 0.0, 533.0), ("light", 1.5, 533.0),
          ("low-altitude moderate", 1.54, 152.0), ("moderate", 3.0, 533.0))
SEEDS = 20
# Which figure each case sets: approach (ALT and VS coupled), all other
# operations (ALT and VS), and LVL on its own (a pilot presses it in an upset).
FIGURE = {"approach": "approach", "cruise": "otherwise", "descent": "otherwise",
          "manoeuvring": "LVL"}


def flown(case, bounds, level):
    """[(seed, first cue time, what, loss)] for ``case`` at ``level``."""
    from tests.plugins.guidance.test_divergence import Turbulent
    _name, sigma, scale = level
    model, out = ap.SR22Fitted, []
    ap.SR22Fitted = Turbulent
    try:
        for seed in ((1,) if sigma == 0 else range(1, SEEDS + 1)):
            Turbulent.sigma, Turbulent.scale_m, Turbulent.seed = sigma, scale, seed
            tr = run(case, bounds)
            out.append((seed,) + first_cue(tr) + (tr,))
    finally:
        ap.SR22Fitted = model
    return out


def worst(results, delay):
    """(twice the worst loss, its seed, cues range) or None if any seed has
    no cue."""
    losses, cues = [], []
    for seed, t, _what, tr in results:
        if t is None:
            return None
        losses.append((tr.loss(t, delay, PULL_G), seed))
        cues.append(t)
    loss, seed = max(losses)
    return 2 * loss, seed, min(cues), max(cues)


def up100(ft):
    return int(math.ceil(ft / 100.0) * 100)


def main():
    lines = ["# ILMON1: the wrong-law loss per monitoring tier", "",
             "From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft "
             "below the held altitude or path at the bottom of a %.2f g pull-out, counted from "
             "the first alert or release (APMON1's caution is `AP MISTRACK`), at AC 23-17C's "
             "delay for the regime. Turbulence is MIL-F-8785C's vertical gust (APMON1's "
             "`Turbulent`), **%d seeds a level**; calm is one flight." % (PULL_G, SEEDS), "",
             "## Soft IFR, met: the provider runs its bounds and limits", "",
             "Twice the loss, worst seed, and the first cue's range over the seeds.", "",
             "| Case | Use | Delay | " + " | ".join(n for n, _s, _l in LEVELS) + " |",
             "|---|---|---|" + "---|" * len(LEVELS)]
    figures = {}
    for name, use, delay, case in cases():
        cells = []
        for level in LEVELS:
            w = worst(flown(case, True, level), delay)
            if w is None:
                cells.append("no cue")
                figures.setdefault(FIGURE[use], []).append(None)
                continue
            x2, seed, lo, hi = w
            cue = "%.1f s" % lo if lo == hi else "%.1f to %.1f s" % (lo, hi)
            cells.append("%.0f (cue %s)" % (x2, cue))
            figures.setdefault(FIGURE[use], []).append(x2)
        lines.append("| %s | %s | %g s | %s |" % (name, use, delay, " | ".join(cells)))
    lines += ["", "## The heights those losses support (worst of %d seeds a level, up to the "
              "next 100 ft)" % SEEDS, "", "| Figure | Worst twice the loss | Height AGL |",
              "|---|---|---|"]
    for fig, label in (("approach", "Approach, ALT or VS coupled"),
                       ("otherwise", "All other operations, ALT and VS"),
                       ("LVL", "LVL (from a steep descent)")):
        got = figures.get(fig, [])
        if not got or any(v is None for v in got):
            lines.append("| %s | a case with no cue | none established |" % label)
        else:
            lines.append("| %s | %.0f ft | %d ft |" % (label, max(got), up100(max(got))))
    lines += ["", "## Soft IFR, not met: the provider declares and runs nothing (calm air)", "",
              "**A cost, not a minimum**: such a provider is refused at attitude level "
              "(design 9.13), so no height is given for it.", "",
              "| Case | Use | First cue | Delay | Loss | x2 |", "|---|---|---|---|---|---|"]
    for name, use, delay, case in cases():
        text, _loss = row(name, use, delay, run(case, False))
        lines.append(text)
    lines.append("")
    text = "\n".join(lines)
    print(text)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w") as out:
            out.write(text)


if __name__ == "__main__":
    main()
