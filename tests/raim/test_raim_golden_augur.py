"""Golden tests against EUROCONTROL AUGUR outage predictions (RAIM2, AER-6756).

Bill's ruling on AER-6756 (2026-12-01), with its conditions:

- RAIM2 never misses an AUGUR outage: every AUGUR outage contains at least
  one step RAIM2 marks unavailable, so a pilot planning on RAIM2 is warned
  for every window AUGUR warns for. The misses left are pinned by name and
  recorded in the FHA (pyEfis docs/safety/fha_avionics_stack.md, beside O12).
- Over-warning is capped as well, since a predictor that always says
  "unavailable" would pass a never-miss test: a ceiling on RAIM2's
  unavailable minutes outside every AUGUR outage, and a floor on edge
  agreement within one step.

SAPT, the FAA reference the item first named, is offline, and AUGUR serves
no US airport, so these cases are European. The live SAPT check at KSMX is
fix-gateway#272 (RAIM2b), and the SAPT gap stays open as FHA open item O12.

Two AUGUR runs at 60 locations, each at a 10 and a 12.5 deg mask (at 5 deg
neither tool predicts any outage with a full constellation), FD, SA on, no
baro, RNP 0.3:

- 2026-11-28 to 12-01, no NANU in force.
- 2026-11-22 to 11-25, with NANU 2026103 (PRN 21 unusable) in force.
  Without that exclusion RAIM2 misses 236 of the 12.5 deg outages, so this
  case tests the NANU handling.

RAIM2 runs over each whole window on AUGUR's grid (whole GPS minutes, UTC
+ 18 s). Each case takes 35-45 s; CI's `-n auto` spreads them over workers.
"""

import datetime as dt
import json
import math
import pathlib

import pytest

from fixgw.raim import Exclusion, parse_yuma, predict

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "raim" / "augur"
STEP = 60.0
GPS_UTC = 18.0  # AUGUR reports outages on whole GPS minutes
MIN_OUTAGE = 5 * 60.0  # AUGUR does not report an outage shorter than 5 min

# The AUGUR outages RAIM2 does not flag. Each is a failure in the misleading
# direction, kept open in the FHA. In each, one satellite (PRN 26 at EDFY,
# PRN 27 at LTCC) culminates 0.2 to 0.4 deg above the 10 deg mask: RAIM2
# uses it, as the mask is defined, and AUGUR does not. Tried on 2026-12-01:
# a uniform mask margin of 0.25 deg closes all four, but raises the minutes
# over-warned in that case from 877 to 1324 and drops edges within one step
# from 170 to 153; 0.5 deg gives 1890 and 100. Both break the caps below.
# (run, mask, location, AUGUR outage start)
KNOWN_MISSES = {
    ("2026-11-22", "10.0", "EDFY", "2026-11-23T04:35:18Z"),
    ("2026-11-22", "10.0", "EDFY", "2026-11-24T04:31:18Z"),
    ("2026-11-22", "10.0", "LTCC", "2026-11-23T07:04:18Z"),
    ("2026-11-22", "10.0", "LTCC", "2026-11-24T07:00:18Z"),
}

# Measured 2026-12-01, per case: AUGUR outages; outages with both edges
# within one step, and within two (RAIM2's fragments split by one available
# step merged, AUGUR's 5-minute minimum applied); RAIM2-unavailable minutes
# outside every AUGUR outage. Edge counts are floors (1200 of 1655 outages
# within one step, 72.5%). Over-warned minutes are a ceiling: the measured
# value plus OVERWARN_ALLOWANCE.
MEASURED = {
    ("2026-11-28", "10.0"): (129, 89, 113, 615),
    ("2026-11-28", "12.5"): (517, 374, 475, 1593),
    ("2026-11-22", "10.0"): (235, 170, 206, 877),
    ("2026-11-22", "12.5"): (774, 567, 709, 1836),
}
OVERWARN_ALLOWANCE = 0.05

CASES = sorted(MEASURED)


def _t(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _load(run):
    d = json.loads((FIXTURE / f"augur_{run}.json").read_text())
    d["start"] = _t(d["window"][0]) + GPS_UTC
    d["end"] = _t(d["window"][1])
    d["entries"] = parse_yuma((FIXTURE / d["almanac"]).read_text(), d["start"])
    d["excl"] = [
        Exclusion(x["prn"], _t(x["start"]), _t(x["end"]) if x["end"] else None)
        for x in d["exclusions"]
    ]
    return d


def _overlaps(c, e, a, b):
    return c <= b + 1 and e >= a - 1


def _compare(d, mask, spans=None):
    """Score RAIM2 against AUGUR for one mask.

    Returns the rows (location, AUGUR start, flagged, worst edge error in s
    or None) and the RAIM2-unavailable minutes outside every AUGUR outage.
    `spans`, if given, maps a location to the (start, end) ranges to predict
    over instead of the whole window.
    """
    rows = []
    overwarned = 0
    s = d["settings"]
    for loc in d["masks_deg"][mask]:
        theirs = [(_t(a), _t(b)) for a, b in loc["outages"]]
        raw = []
        for a0, b0 in (spans or {}).get(loc["code"], [(d["start"], d["end"])]):
            p = predict(
                d["entries"], loc["lat"], loc["lon"], s["altitude_m"], a0, b0,
                s["hal_m"], step_s=STEP, mask_deg=float(mask), exclusions=d["excl"],
            )
            raw += [(o.start_unix, o.end_unix) for o in p.outages]
            overwarned += sum(
                not st.available
                and not any(a - 1 <= st.unix <= b + 1 for a, b in theirs)
                for st in p.steps
            )
        merged = []
        for c, e in raw:
            if merged and c - merged[-1][1] <= 2 * STEP + 1:
                merged[-1][1] = e
            else:
                merged.append([c, e])
        ours = [(c, e) for c, e in merged if e - c + STEP >= MIN_OUTAGE - 1]
        for (a, b), (sa, _) in zip(theirs, loc["outages"]):
            flagged = any(_overlaps(c, e, a, b) for c, e in raw)
            near = [(c, e) for c, e in ours if _overlaps(c, e, a, b)]
            err = max(abs(near[0][0] - a), abs(near[-1][1] - b)) if near else None
            rows.append((loc["code"], sa, flagged, err))
    return rows, overwarned


@pytest.mark.parametrize("run,mask", CASES)
def test_golden_case_against_augur(run, mask):
    rows, overwarned = _compare(_load(run), mask)
    total, within1, within2, overwarn = MEASURED[(run, mask)]
    assert len(rows) == total

    missed = {(run, mask, code, sa) for code, sa, flagged, _ in rows if not flagged}
    assert missed == {k for k in KNOWN_MISSES if k[:2] == (run, mask)}

    errs = [e for *_, e in rows if e is not None]
    assert sum(e <= STEP + 1 for e in errs) >= within1
    assert sum(e <= 2 * STEP + 1 for e in errs) >= within2

    ceiling = math.ceil(overwarn * (1 + OVERWARN_ALLOWANCE))
    assert overwarned <= ceiling, f"{overwarned} minutes over-warned, ceiling {ceiling}"


def test_the_nanu_case_depends_on_the_exclusion():
    d = _load("2026-11-22")
    d["excl"] = []
    spans = {}  # each AUGUR outage +-30 min is enough to see a miss
    for loc in d["masks_deg"]["12.5"]:
        spans[loc["code"]] = [
            (d["start"] + ((_t(a) - 1800 - d["start"]) // STEP) * STEP, _t(b) + 1800)
            for a, b in loc["outages"]
        ]
    rows, _ = _compare(d, "12.5", spans)
    assert sum(not flagged for _, _, flagged, _ in rows) == 236
