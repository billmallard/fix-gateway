#!/usr/bin/env python3
"""APMON1: the divergence row priced against turbulence and against wrong laws.

    PYTHONPATH=.:src python3 doc/evidence/apmon1/sweep.py record CACHE [JOB ...]
    PYTHONPATH=.:src python3 doc/evidence/apmon1/sweep.py table CACHE [OUT.md]

from the repository root. ``record`` flies each job on ATTSIM1's fitted SR22
(``tests/sr22_model.py``) with ``dev``'s guidance computer and writes the bus
at 10 Hz to ``CACHE/<job>.jsonl``: a job is ``turb:<sigma m/s>:<scale m>:<name>``
(ALT and VS -500 at 145 KTAS and 95 KIAS, two seeds, 600 s each, in
``test_divergence.Turbulent``'s gust) or ``wrong`` (the pitch law replaced by
one asking -10 to -1.5 deg, out of ALT and in VS, as APMEAS1's cases) or
``wrongturb:<sigma>:<scale>:<name>`` (the -10 and -3 deg laws out of ALT in
that turbulence, six seeds: the case both reviews of fix-gateway#847 probed). Run
the jobs in parallel, one process each; about 30 min.

``table`` replays every recorded flight through ``monitor.Diverge`` itself,
the class the guidance computer runs, at the shipped constants and at the
variants below, and counts the trips in turbulence and the time to the first
in each wrong-law case. A replay is the row alone: the window rows of 7.2 are
not counted, and nothing the row says feeds back into the flight, which is
why a replay is the same as a flight with the row in.
"""

import collections
import glob
import json
import math
import os
import sys

DT = 0.1
VARIANTS = [
    ("shipped", {}),
    ("no pitch gate", {"DIVERGE_PITCH_DEG": math.inf}),
    ("250 fpm, 0.5 s", {"DIVERGE_FPM": 250.0, "DIVERGE_S": 0.5}),
    ("0.5 deg gate", {"DIVERGE_PITCH_DEG": 0.5}),
    ("pause 0.5 s", {"DIVERGE_GAP_S": 0.5}),
    ("pause 1 s", {"DIVERGE_GAP_S": 1.0}),
]
TURBS = ["0.77:152:low-altitude light", "1.5:533:light", "1.54:152:low-altitude moderate",
         "3.0:533:moderate"]
JOBS = ["turb:" + t for t in TURBS] + ["wrong"] + ["wrongturb:" + t for t in TURBS[1:]]


def record(cache, job):
    sys.path.insert(0, "doc/evidence/attbound1")
    import residual
    import fixgw.database as fixdb
    from tests.plugins.guidance.test_divergence import APPROACH_TAS, Turbulent, trim_power
    from tests.plugins.guidance.test_guidance import Flight
    from tests.sr22_model import SR22Fitted

    def fly(f, secs, out, meta):
        rows, t = [], 0.0
        while t < secs and f.r("APENG"):
            f.step()
            t += DT
            rows.append((round(t, 2), f.r("ALT"), f.r("VS"), f.r("PITCH"), f.r("APVERT"),
                         f.r("APALTREF"), f.r("VSSEL"), bool(f.r("APENG")), round(f.il.load, 3)))
        out.write(json.dumps(dict(meta, rows=rows)) + "\n")
        out.flush()
        f.gc.close()
        f.il.close()

    def flight(tas, power, standin):
        residual.fresh_db()
        f = Flight(fixdb, standin=standin, alt=8000.0, tas=tas)
        f.il.power = power
        f.engage()
        return f

    name = job.replace(":", "_").replace(" ", "-")
    with open(os.path.join(cache, name + ".jsonl"), "w") as out:
        if job.startswith("turb:"):
            _, sigma, scale, label = job.split(":")
            for mode in ("ALT", "VS"):
                for tas in (145.0, APPROACH_TAS):
                    power = None if tas == 145.0 else trim_power(tas, 0.0 if mode == "ALT" else -500)
                    for seed in (1, 2):
                        Turbulent.sigma, Turbulent.scale_m, Turbulent.seed = (
                            float(sigma), float(scale), seed)
                        f = flight(tas, power, Turbulent)
                        if mode == "ALT":
                            f.press("ALT")
                        else:
                            f.set("ALTSEL", 2000)
                            f.set("VSSEL", -500)
                        f.step(20.0)
                        fly(f, 600.0, out, dict(kind="turb", label=label, mode=mode,
                                                tas=round(tas), seed=seed))
        elif job.startswith("wrongturb:"):
            _, sigma, scale, label = job.split(":")
            for law in (-10.0, -3.0):
                for case, tas in (("ALT 145 KTAS", 145.0), ("ALT 95 KIAS", APPROACH_TAS)):
                    for seed in range(1, 7):
                        Turbulent.sigma, Turbulent.scale_m, Turbulent.seed = (
                            float(sigma), float(scale), seed)
                        f = flight(tas, None if tas == 145.0 else trim_power(tas, 0.0), Turbulent)
                        f.press("ALT")
                        f.step(10.0)
                        f.gc._pitch = lambda inp, want, p=law: p
                        fly(f, 40.0, out, dict(kind="wrongturb", label=label, case=case, law=law,
                                               seed=seed))
        else:
            for law in (-10.0, -5.0, -3.0, -2.0, -1.5):
                for label, mode, tas, rate in (("ALT 145 KTAS", "ALT", 145.0, 0),
                                               ("ALT 95 KIAS", "ALT", APPROACH_TAS, 0),
                                               ("VS -500 145 KTAS", "VS", 145.0, -500),
                                               ("VS -1000 145 KTAS", "VS", 145.0, -1000),
                                               ("VS -500 95 KIAS", "VS", APPROACH_TAS, -500)):
                    power = None if tas == 145.0 else trim_power(tas, rate)
                    f = flight(tas, power, SR22Fitted)
                    if mode == "ALT":
                        f.press("ALT")
                        f.step(10.0)
                    else:
                        f.set("ALTSEL", 3000)
                        f.set("VSSEL", rate)
                        f.step(30.0)
                    trim = f.il.air.pitch
                    f.gc._pitch = lambda inp, want, p=law: p
                    fly(f, 60.0, out, dict(kind="wrong", label=label, law=law, trim=round(trim, 1)))


def replay(rows, overrides):
    """(first trip time, trips) of monitor.Diverge over one recorded flight."""
    from fixgw.plugins.guidance import monitor
    saved = {k: getattr(monitor, k) for k in overrides}
    for k, v in overrides.items():
        setattr(monitor, k, v)
    try:
        d, target, first, trips, was = None, None, None, 0, False
        for t, alt, vs, pitch, vert, ref, vssel, eng, _load in rows:
            if not eng:
                break
            want = ("ALT", ref) if vert == "ALT" else ("VS", vssel or 0) if vert == "VS" else None
            if want != target:
                target = want
                v = None if want is None else (
                    monitor.Vertical(None, ref, t) if vert == "ALT" else monitor.Vertical(want[1], None, t))
                d = None if v is None else v.diverge
            if d is None:
                continue
            sense = v.sense(alt, vs)
            on = d.check(sense * (vs - (v.rate if v.alt is None else 0.0)), sense, pitch, t)
            if on and not was:
                trips += 1
                first = t if first is None else first
            was = on
        return first, trips
    finally:
        for k, v in saved.items():
            setattr(monitor, k, v)


def table(cache):
    flights = []
    for fn in sorted(glob.glob(os.path.join(cache, "*.jsonl"))):
        with open(fn) as f:
            flights += [json.loads(line) for line in f]
    turb = [x for x in flights if x["kind"] == "turb"]
    wrong = [x for x in flights if x["kind"] == "wrong"]
    wturb = [x for x in flights if x["kind"] == "wrongturb"]
    out = ["# APMON1: the divergence row against turbulence and wrong laws", "",
           "From `doc/evidence/apmon1/sweep.py`, on ATTSIM1's fitted SR22. Each count is the "
           "row alone (`monitor.Diverge`), replayed over the recorded flight.", ""]
    if turb:
        minutes = sum(len(x["rows"]) for x in turb) * DT / 60.0
        out += ["## Turbulence: trips", "",
                "%d flights, %.0f min in all; two seeds of 600 s per cell. The load is the "
                "99th percentile of |n - 1| over the cell." % (len(turb), minutes), "",
                "| Turbulence | Mode | Speed | p99 load | %s |" % " | ".join(n for n, _ in VARIANTS),
                "|---|---|---|---|%s" % ("---|" * len(VARIANTS))]
        cells = collections.OrderedDict()
        for x in turb:
            cells.setdefault((x["label"], x["mode"], x["tas"]), []).append(x)
        for (label, mode, tas), xs in cells.items():
            loads = sorted(abs(r[8] - 1.0) for x in xs for r in x["rows"])
            counts = [sum(replay(x["rows"], o)[1] for x in xs) for _, o in VARIANTS]
            out.append("| %s | %s | %s | %.2f g | %s |" % (
                label, mode, "145 KTAS" if tas == 145 else "95 KIAS",
                loads[int(0.99 * len(loads))], " | ".join(str(c) for c in counts)))
        out.append("")
    if wrong:
        out += ["## Wrong laws: the first trip, s after the law goes wrong", "",
                "The law's pitch, and in brackets the pitch that trimmed the case before it. "
                "`-`: no trip in the 60 s flown or before the release.", "",
                "| Case | Law (trim) | %s |" % " | ".join(n for n, _ in VARIANTS),
                "|---|---|%s" % ("---|" * len(VARIANTS))]
        for x in wrong:
            cells = []
            for _, o in VARIANTS:
                first, _ = replay(x["rows"], o)
                cells.append("-" if first is None else "%.1f" % first)
            out.append("| %s | %+.1f (%+.1f) | %s |" % (x["label"], x["law"], x["trim"], " | ".join(cells)))
        out.append("")
    if wturb:
        out += ["## Wrong laws in turbulence: the first trip, s after the law goes wrong", "",
                "Out of ALT, six seeds per cell, 40 s flown or to the release. Each cell is the "
                "median and the latest of the seeds that tripped, and how many did not trip "
                "before the release.", "",
                "| Case | Law | Turbulence | %s |" % " | ".join(n for n, _ in VARIANTS),
                "|---|---|---|%s" % ("---|" * len(VARIANTS))]
        cells = collections.OrderedDict()
        for x in wturb:
            cells.setdefault((x["case"], x["law"], x["label"]), []).append(x)
        for (case, law, label), xs in cells.items():
            row = []
            for _, o in VARIANTS:
                ts = sorted(t for t in (replay(x["rows"], o)[0] for x in xs) if t is not None)
                missed = len(xs) - len(ts)
                row.append(("%.1f, %.1f" % (ts[len(ts) // 2], ts[-1]) if ts else "-")
                           + (", %d missed" % missed if missed else ""))
            out.append("| %s | %+.0f | %s | %s |" % (case, law, label, " | ".join(row)))
        out.append("")
    return "\n".join(out)


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("record", "table"):
        sys.exit(__doc__)
    cache = sys.argv[2]
    os.makedirs(cache, exist_ok=True)
    if sys.argv[1] == "record":
        for job in sys.argv[3:] or JOBS:
            record(cache, job)
        return
    text = table(cache)
    print(text)
    if len(sys.argv) > 3:
        with open(sys.argv[3], "w") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
