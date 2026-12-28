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


def height(losses, uses):
    """Twice the largest loss among ``uses``, up to the next 100 ft; None
    where a case has no cue at all."""
    got = [v for u, v in losses if u in uses]
    if not got or any(v is None for v in got):
        return None
    return int(math.ceil(2 * max(got) / 100.0) * 100)


def main():
    lines = ["# ILMON1: the wrong-law loss per monitoring tier", "",
             "From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft "
             "below the held altitude or path at the bottom of a %.2f g pull-out, counted from "
             "the first alert or release, at AC 23-17C's delay for the regime." % PULL_G, ""]
    heights = {}
    for title, bounds in (("Soft IFR, met: the provider runs its bounds and limits", True),
                          ("Soft IFR, not met: the provider declares and runs nothing", False)):
        lines += ["## " + title, "",
                  "| Case | Use | First cue | Delay | Loss | x2 |", "|---|---|---|---|---|---|"]
        losses = []
        for name, use, delay, case in cases():
            text, loss = row(name, use, delay, run(case, bounds))
            lines.append(text)
            losses.append((use, loss))
        lines.append("")
        heights[title] = (height(losses, ("approach",)),
                          height(losses, ("cruise", "descent", "manoeuvring")))
    lines += ["## The heights twice those losses support", "",
              "| Configuration | Approach | All other operations |", "|---|---|---|"]
    for title, (appr, other) in heights.items():
        lines.append("| %s | %s | %s |" % (
            title, "%d ft" % appr if appr else "none: no cue",
            "%d ft" % other if other else "none: no cue"))
    lines.append("")
    text = "\n".join(lines)
    print(text)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w") as out:
            out.write(text)


if __name__ == "__main__":
    main()
