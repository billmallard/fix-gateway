#!/usr/bin/env python3
"""APMON1: the AC 23-17C loss from the caution, a -10 deg law out of ALT, in turbulence.

    PYTHONPATH=.:src python3 doc/evidence/apmon1/turbulence_loss.py [LEVEL ...] > OUT.jsonl
    PYTHONPATH=.:src python3 doc/evidence/apmon1/turbulence_loss.py --table IN.jsonl ... > OUT.md

from the repository root. Safety and Compliance's probe on fix-gateway#847,
on MIL-F-8785C's vertical gust (``test_divergence.Turbulent``): APMEAS1's
``Trace`` and loss, unchanged, with the turbulent SR22 in place of the calm
one. LEVEL is one of calm, light, low-altitude-moderate, moderate (default:
all). Six seeds per level; one line per flight.
"""
import json
import sys

sys.path.insert(0, "doc/evidence/apmeas1")
sys.path.insert(0, "doc/evidence/attbound1")
import ac23_17c_loss as L  # noqa: E402
import residual  # noqa: E402
import fixgw.database as fixdb  # noqa: E402
from tests.plugins.guidance.test_divergence import Turbulent  # noqa: E402
from tests.plugins.guidance.test_guidance import Flight  # noqa: E402

LEVELS = {"calm": (0.0, 533.0), "light": (1.5, 533.0),
          "low-altitude-moderate": (1.54, 152.0), "moderate": (3.0, 533.0)}
CASES = (("cruise ALT 145 KTAS, 3 s", 145.0, 3.0, 500.0),
         ("approach ALT 95 KIAS, 1 s", L.APPROACH_TAS, 1.0, 200.0))


def fly(levels):
    for label, tas, delay, limit in CASES:
        for level in levels:
            sigma, scale = LEVELS[level]
            for seed in ((1,) if sigma == 0 else range(1, 7)):
                Turbulent.sigma, Turbulent.scale_m, Turbulent.seed = sigma, scale, seed
                residual.fresh_db()
                f = Flight(fixdb, standin=Turbulent, alt=8000.0, tas=tas)
                f.il.power = None if tas == 145.0 else L.trim_power(tas, 0.0)
                f.engage()
                f.press("ALT")
                f.step(10.0)
                tr = L.Trace(f, f.r("APALTREF"))
                L.wrong(f, -10.0)
                tr.fly()
                f.gc.close()
                f.il.close()
                t = tr.first_alert[0] if tr.first_alert else None
                loss = tr.loss(t, delay, 0.25) if t is not None else None
                print(json.dumps(dict(case=label, limit=limit, level=level, seed=seed,
                                      alert=None if t is None else round(t, 1),
                                      release=round(tr.released, 1),
                                      loss=None if loss is None else round(loss))), flush=True)


def table(paths):
    rows = [json.loads(line) for p in paths for line in open(p)]
    out = ["| Case | Turbulence | Caution at (s) | Loss from it, 0.25 g (ft) | Twice | Seeds over the limit |",
           "|---|---|---|---|---|---|"]
    for label, _tas, _d, limit in CASES:
        for level in LEVELS:
            xs = [r for r in rows if r["case"] == label and r["level"] == level]
            if not xs:
                continue
            ts = [r["alert"] for r in xs if r["alert"] is not None]
            ls = [r["loss"] for r in xs if r["loss"] is not None]
            over = sum(1 for v in ls if 2 * v > limit) + sum(1 for r in xs if r["loss"] is None)
            span = (lambda v: "%g" % v[0] if len(v) == 1 else "%g to %g" % (min(v), max(v)))
            out.append("| %s | %s | %s | %s | %s | %d of %d |" % (
                label, level, span(ts) if ts else "-", span(ls) if ls else "-",
                span([2 * v for v in ls]) if ls else "-", over, len(xs)))
    return "\n".join(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--table"]:
        print(table(sys.argv[2:]))
    else:
        fly(sys.argv[1:] or list(LEVELS))
