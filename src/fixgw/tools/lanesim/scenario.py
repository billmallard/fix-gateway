#  Copyright (c) 2026 MakerPlane contributors
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""Scenario files for the lane rig, and the judge that scores a run.

A scenario names the truth, each lane's protocol, the faults, the timing,
and the pass criteria.  The criteria are in the file, so they are written
before the run and the judge only applies them:

    name: roll-drift
    duration: 90            # s
    rate: 10                # emulator cycles per second
    settle: 10              # s before t = 0 for the gateways to start
    truth: {source: synthetic, profile: gentle}
    lanes:
      1: {protocol: mavlink}
      2: {protocol: onspeed}
    faults:
      - {lane: 2, type: drift, channel: roll, rate: 0.1, start: 20}
    criteria:
      - {type: valid, lane: 2, key: ROLL, window: [5, 90]}
      - {type: track, lane: 1, key: ROLL, channel: roll, window: [5, 90], tol: 0.5}
      - {type: difference, key: ROLL, lanes: [2, 1], at: [80, 85],
         expect: scripted, channel: roll, tol: 0.5}

Times are seconds from t = 0, the instant the emulators start.

Criteria:

    valid       every sample of the key in the window is good (flags all 0)
                and no gap between writes exceeds tol_ms (default: the key's
                own TOL_MS below)
    flagged     some sample in the window carries the flag (old, bad, fail)
    track       the key follows the truth channel within tol, compared after
                ``lag`` seconds (default 0.3) for the gateway path
    departs     the opposite: somewhere in the window the key is more than
                ``min`` from the truth channel (after ``lag``), so a lane that
                is meant to be wrong is shown to be wrong
    difference  the mean of lane a minus lane b over the ``at`` window is
                ``expect`` within tol.  ``expect: scripted`` takes the
                difference of the two lanes' drift and bias on ``channel``
                at the middle of the window, from the faults above.
"""

import bisect
import os

import yaml

from fixgw.tools.lanesim.faults import FaultSet
from fixgw.tools.lanesim.wire import ENCODERS

HERE = os.path.dirname(os.path.abspath(__file__))
DRONECAN_MAP = os.path.join(HERE, "dronecan_air_data.yaml")

# The key's tol in database.yaml, ms.
TOL_MS = {"PITCH": 300, "ROLL": 300, "AOA": 300, "ALAT": 300, "IAS": 2000,
          "TAS": 2000, "ALT": 2000, "VS": 2000, "AIRPRESS": 2000, "OAT": 2000,
          "HEAD": 2000, "AGL": 2000}

CRITERIA = {"valid", "flagged", "track", "departs", "difference"}


class Scenario:
    def __init__(self, doc, path=None):
        self.path = path
        self.name = doc.get("name") or (os.path.basename(path) if path else "scenario")
        self.duration = float(doc["duration"])
        self.rate = float(doc.get("rate", 10))
        self.settle = float(doc.get("settle", 10))
        self.truth = dict(doc.get("truth") or {"source": "synthetic"})
        self.lanes = {}
        for n, lane in (doc.get("lanes") or {}).items():
            protocol = lane.get("protocol")
            if protocol not in ENCODERS:
                raise ValueError("lane {}: unknown protocol '{}'".format(n, protocol))
            self.lanes[int(n)] = dict(lane)
        if not self.lanes:
            raise ValueError("a scenario needs at least one lane")
        self.faults = {n: [] for n in self.lanes}
        for f in doc.get("faults") or []:
            lane = int(f.get("lane", 0))
            if lane not in self.lanes:
                raise ValueError("fault on lane {}, which the scenario lacks".format(lane))
            self.faults[lane].append({k: v for k, v in f.items() if k != "lane"})
        for n, specs in self.faults.items():
            FaultSet(specs)  # validate now, so a bad file fails before a run
            if self.lanes[n]["protocol"] == "onspeed" and any(
                s.get("type") == "health" for s in specs
            ):
                raise ValueError("lane {}: the ONSPEED sentence has no health flag".format(n))
        self.criteria = list(doc.get("criteria") or [])
        for c in self.criteria:
            if c.get("type") not in CRITERIA:
                raise ValueError("unknown criterion type '{}'".format(c.get("type")))

    def fault_set(self, lane):
        return FaultSet(self.faults[lane])


def load(path):
    with open(path) as f:
        return Scenario(yaml.safe_load(f), path)


def lane_connection(protocol, port, options=None):
    """The gateway connection block that reads a lane's emulator on
    ``port``, configured as the aircraft would be for that source."""
    options = dict(options or {})
    if protocol == "mavlink":
        conn = {
            "load": True,
            "module": "fixgw.plugins.mavlink",
            "type": "serial",
            "port": port,
            "baud": 115200,
            "options": {
                "airspeed": True,
                "groundspeed": False,
                "gps": False,
                "ahrs": True,
                "accel": True,
                "pressure": True,
                "autopilot": False,
            },
        }
        conn["options"].update(options)
        return "mavlink", conn
    if protocol == "onspeed":
        conn = {
            "load": True,
            "module": "fixgw.plugins.onspeed",
            "port": port,
            "baud": 115200,
            "attitude": True,
            "airspeed": True,
            "altitude": True,
        }
        conn.update(options)
        return "onspeed", conn
    if protocol == "dronecan":
        conn = {
            "load": True,
            "module": "fixgw.plugins.dronecan",
            "interface": "serial",
            "channel": port,
            "mapfile": DRONECAN_MAP,
        }
        conn.update(options)
        return "dronecan", conn
    raise ValueError("unknown protocol '{}'".format(protocol))


# -- judging ------------------------------------------------------------


class Record:
    """A run's record: key samples and truth rows, both on the run clock.

    samples[(lane, key)] = sorted [(t, value, flags)] with flags as the
    recorder's 5-character string (annunciate, old, bad, fail, secfail).
    truth = sorted [(t, {channel: value})].
    """

    def __init__(self, samples, truth):
        self.samples = {k: sorted(v) for k, v in samples.items()}
        self.truth = sorted(truth, key=lambda r: r[0])
        self._tt = [r[0] for r in self.truth]

    def truth_at(self, channel, t):
        i = bisect.bisect_right(self._tt, t)
        if i == 0:
            return None
        return self.truth[i - 1][1].get(channel)

    def window(self, lane, key, lo, hi):
        return [s for s in self.samples.get((lane, key), []) if lo <= s[0] < hi]

    def value_at(self, lane, key, t):
        s = self.samples.get((lane, key), [])
        i = bisect.bisect_right([x[0] for x in s], t)
        return None if i == 0 else s[i - 1]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def judge(scenario, record):
    """[(criterion, passed, detail)] for every criterion in the scenario."""
    out = []
    for c in scenario.criteria:
        kind = c["type"]
        if kind == "valid":
            out.append(_valid(c, record))
        elif kind == "flagged":
            out.append(_flagged(c, record))
        elif kind == "track":
            out.append(_track(c, record))
        elif kind == "departs":
            out.append(_departs(c, record))
        else:
            out.append(_difference(scenario, c, record))
    return out


def _valid(c, record):
    lane, key = int(c["lane"]), c["key"]
    lo, hi = c["window"]
    tol = c.get("tol_ms", TOL_MS.get(key, 2000))
    ws = record.window(lane, key, lo, hi)
    bad = [s for s in ws if s[2].strip("0")]
    times = [lo] + [s[0] for s in ws if not s[2].strip("0")] + [hi]
    gap = max(b - a for a, b in zip(times, times[1:])) * 1000
    ok = bool(ws) and not bad and gap <= tol
    return c, ok, "{} samples, {} flagged, max gap {:.0f} ms (tol {})".format(
        len(ws), len(bad), gap, tol
    )


FLAG_POS = {"annunciate": 0, "old": 1, "bad": 2, "fail": 3, "secfail": 4}


def _flagged(c, record):
    lane, key, flag = int(c["lane"]), c["key"], c["flag"]
    lo, hi = c["window"]
    ws = record.window(lane, key, lo, hi)
    hits = [s for s in ws if len(s[2]) > FLAG_POS[flag] and s[2][FLAG_POS[flag]] == "1"]
    first = "first at {:.2f} s".format(hits[0][0]) if hits else "never"
    return c, bool(hits), "{} of {} samples {}, {}".format(len(hits), len(ws), flag, first)


def _worst_error(c, record):
    lane, key, ch = int(c["lane"]), c["key"], c["channel"]
    lo, hi = c["window"]
    lag = float(c.get("lag", 0.3))
    worst, n = 0.0, 0
    for t, value, _flags in record.window(lane, key, lo, hi):
        truth = record.truth_at(ch, t - lag)
        v = _num(value)
        if truth is None or v is None:
            continue
        err = v - truth
        if ch == "heading":
            err = (err + 180.0) % 360.0 - 180.0
        worst = max(worst, abs(err))
        n += 1
    return worst, n


def _track(c, record):
    tol = float(c["tol"])
    worst, n = _worst_error(c, record)
    return c, n > 0 and worst <= tol, "{} samples, worst |error| {:.3f} (tol {})".format(
        n, worst, tol
    )


def _departs(c, record):
    least = float(c["min"])
    worst, n = _worst_error(c, record)
    return c, n > 0 and worst > least, "{} samples, worst |error| {:.3f} (must exceed {})".format(
        n, worst, least
    )


def _difference(scenario, c, record):
    a, b = (int(x) for x in c["lanes"])
    key = c["key"]
    lo, hi = c["at"]
    tol = float(c["tol"])
    expect = c["expect"]
    if expect == "scripted":
        mid = (lo + hi) / 2.0
        ch = c["channel"]
        expect = scenario.fault_set(a).expected_deviation(ch, mid) - scenario.fault_set(
            b
        ).expected_deviation(ch, mid)
    expect = float(expect)
    diffs = []
    for t, value, _flags in record.window(a, key, lo, hi):
        other = record.value_at(b, key, t)
        va, vb = _num(value), _num(other[1]) if other else None
        if va is not None and vb is not None:
            diffs.append(va - vb)
    if not diffs:
        return c, False, "no paired samples"
    mean = sum(diffs) / len(diffs)
    return c, abs(mean - expect) <= tol, "mean {:+.3f} over {} pairs, expected {:+.3f} (tol {})".format(
        mean, len(diffs), expect, tol
    )


def summary(scenario, results):
    lines = ["# {}".format(scenario.name), "",
             "| Criterion | Pass | Detail |", "|---|---|---|"]
    for c, ok, detail in results:
        spec = ", ".join("{}: {}".format(k, v) for k, v in c.items())
        lines.append("| {} | {} | {} |".format(spec, "yes" if ok else "NO", detail))
    lines.append("")
    lines.append("Overall: {}".format("PASS" if all(r[1] for r in results) else "FAIL"))
    return "\n".join(lines) + "\n"
