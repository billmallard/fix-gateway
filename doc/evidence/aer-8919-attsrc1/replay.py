#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ATTSRC1 (AER-8919, fix-gateway#694): the proposed source comparison,
#  replayed over a recorded flight with planted faults.
#  doc/attitude_source.md section 5 is the rule this implements.

"""Replay the proposed comparison over FGCMON's X-Plane run xp3.

The input is ``doc/evidence/aer-8623-fgcmon/xplane/xp3/keys.csv.gz``: the
gateway's keys sampled every 0.2 s through 30 minutes of coupled flight in
the X-Plane SR22, wind 270/15 and region turbulence 0.3, HDG, VS, ALT and
NAV, banks to 24 deg. Two attitude estimates are in it:

- ``ROLL`` / ``PITCH``: X-Plane's attitude, as the xplane plugin wrote it.
- ``ILAROLL`` / ``ILAPITCH``: ArduPlane 4.7.2 SITL's own EKF attitude, from
  its ``ATTITUDE`` message, estimated from the simulated IMU X-Plane sends it.

They are not independent sensors: both come from one simulator, so their
agreement says nothing about real sensor error (record section 4). What they
do have is everything else a real pair has: two filters, two update rates
(X-Plane 5 Hz here, SITL about 2.5 Hz), two transport delays, in turbulence
and turns. So the replay shows what the rule does with an honest pair's
normal disagreement, and that a planted fault on top of it is caught.

The run had no second heading source. The heading cases use a synthetic
second heading: ``HEAD`` delayed by 0.6 s, with seeded noise (sd 0.5 deg).
That is a stand-in, said so in every heading row.

Usage: python3 replay.py [path to keys.csv.gz]  -> prints results.md
"""

import csv
import gzip
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = os.path.join(HERE, "..", "aer-8623-fgcmon", "xplane", "xp3", "keys.csv.gz")
SOAK = (177.0, 1988.0)   # the run's soak: AP engaged, before its own plants

# The compare states (record section 5.3).
NONE, AGREE, MISCOMPARE, UNAVAILABLE, NOT_INDEPENDENT = 0, 1, 2, 3, 4
NAMES = {NONE: "none", AGREE: "agree", MISCOMPARE: "MISCOMPARE",
         UNAVAILABLE: "unavailable", NOT_INDEPENDENT: "not independent"}

FILTER_S = 1.0    # each source's mean over the last second (section 5.2)
CLEAR_S = 2.0     # back within the threshold this long to clear


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


class Axis:
    """One compared quantity: its threshold and persistence."""

    def __init__(self, name, threshold, persist, angle=False):
        self.name, self.threshold, self.persist, self.angle = name, threshold, persist, angle


# Pitch and roll: Garmin 190-00494-01 Rev. B, page A-2 (PIT > 5 deg,
# ROLL > 6 deg). Persistence 2 s: FGCMON's AP MISCOMPARE, decision D5.
PITCH = Axis("pitch", lambda bank: 5.0, lambda turned: 2.0)
ROLL = Axis("roll", lambda bank: 6.0, lambda turned: 2.0, angle=True)


def head_threshold(bank):
    """AC 23.1311-1C para 8.8.4a: 6 deg plus half the bank; off past 20 deg."""
    if abs(bank) > 20.0:
        return None
    return 6.0 + abs(bank) / 2.0


# AC 23.1311-1C para 8.8.4a(5): 60 s, two minutes for a turn error.
HEAD = Axis("heading", head_threshold, lambda turned: 120.0 if turned else 60.0, angle=True)


class Mean:
    """A source's mean over the last FILTER_S, by its own samples."""

    def __init__(self, angle):
        self.angle = angle
        self.samples = []

    def add(self, t, v):
        if self.samples and self.angle:
            v = self.samples[-1][1] + wrap180(v - self.samples[-1][1])
        self.samples.append((t, v))
        while self.samples and self.samples[0][0] < t - FILTER_S:
            self.samples.pop(0)

    def reset(self):
        self.samples = []

    def value(self):
        if not self.samples:
            return None
        return sum(v for _, v in self.samples) / len(self.samples)


class Compare:
    """The one rule: two sources, filtered alike, compared on a tick."""

    def __init__(self, axis, filter_on=True, persist_on=True):
        self.axis = axis
        self.filter_on, self.persist_on = filter_on, persist_on
        self.a, self.b = Mean(axis.angle), Mean(axis.angle)
        self.over_since = None
        self.under_since = None
        self.turned = False
        self.last_t = None
        self.state = AGREE

    def step(self, t, a, a_ok, b, b_ok, bank, independent=True):
        """(state, filtered difference or None)."""
        dt = 0.0 if self.last_t is None else t - self.last_t
        self.last_t = t
        if not independent:
            self.state = NOT_INDEPENDENT
            return self.state, None
        if not (a_ok and b_ok):
            # Either side old, bad, failed or unwritten: no verdict, and no
            # filtered history carried across the gap.
            self.a.reset(), self.b.reset()
            self.over_since = self.under_since = None
            self.state = UNAVAILABLE
            return self.state, None
        if self.filter_on:
            self.a.add(t, a), self.b.add(t, b)
            fa, fb = self.a.value(), self.b.value()
        else:
            fa, fb = a, b
        diff = wrap180(fa - fb) if self.axis.angle else fa - fb
        thr = self.axis.threshold(bank)
        if thr is None:
            # The heading alert is off past 20 deg of bank: hold the timers
            # and the verdict where they are.
            if self.over_since is not None:
                self.over_since += dt
            if self.state == UNAVAILABLE:
                self.state = AGREE
            return self.state, diff
        if abs(diff) > thr:
            self.under_since = None
            if self.over_since is None:
                self.over_since, self.turned = t, False
            if abs(bank) > 6.0:
                self.turned = True
            need = self.axis.persist(self.turned) if self.persist_on else 0.0
            if t - self.over_since >= need:
                self.state = MISCOMPARE
        else:
            self.over_since = None
            if self.state == MISCOMPARE:
                if self.under_since is None:
                    self.under_since = t
                if t - self.under_since >= CLEAR_S:
                    self.state = AGREE
            else:
                self.state = AGREE
        return self.state, diff


def load(path):
    rows = []
    with gzip.open(path, "rt") as f:
        for r in csv.DictReader(f):
            t = float(r["t"])
            if not SOAK[0] <= t <= SOAK[1]:
                continue
            rows.append({
                "t": t,
                "roll": float(r["ROLL"]), "roll_ok": r["ROLL.old"] == "0",
                "pitch": float(r["PITCH"]), "pitch_ok": r["PITCH.old"] == "0",
                "il_roll": float(r["ILAROLL"]), "il_roll_ok": r["ILAROLL.old"] == "0",
                "il_pitch": float(r["ILAPITCH"]), "il_pitch_ok": r["ILAPITCH.old"] == "0",
                "head": float(r["HEAD"]), "head_ok": r["HEAD.old"] == "0",
            })
    # The synthetic second heading: HEAD 0.6 s (three samples) late, plus
    # seeded noise.
    rng = random.Random(8919)
    for i, r in enumerate(rows):
        src = rows[max(0, i - 3)]["head"]
        r["head2"] = (src + rng.gauss(0.0, 0.5)) % 360.0
    return rows


def ramp(t0, t1, size, hold_to):
    """An offset growing from 0 at t0 to size at t1, held to hold_to."""
    def f(t):
        if t < t0 or t > hold_to:
            return 0.0
        return size * min(1.0, (t - t0) / (t1 - t0))
    return f


def step(t0, t1, size):
    return lambda t: size if t0 <= t <= t1 else 0.0


def run(rows, axis, a_key, b_key, plant=None, drop=None, filter_on=True,
        persist_on=True, independent=True):
    """Every tick's (t, state, diff). plant(t) is added to source a (the one
    on the glass); drop=(t0, t1) makes source b old over that span."""
    c = Compare(axis, filter_on, persist_on)
    out = []
    for r in rows:
        t = r["t"]
        a = r[a_key] + (plant(t) if plant else 0.0)
        b = r[b_key]
        a_ok = r[a_key + "_ok"] if a_key + "_ok" in r else True
        b_ok = r[b_key + "_ok"] if b_key + "_ok" in r else r["head_ok"]
        if drop and drop[0] <= t <= drop[1]:
            b_ok = False
        out.append((t,) + c.step(t, a, a_ok, b, b_ok, r["roll"], independent))
    return out


def episodes(out, state=MISCOMPARE):
    """[(start, end)] spans in a state."""
    spans, since = [], None
    for t, s, _ in out:
        if s == state and since is None:
            since = t
        elif s != state and since is not None:
            spans.append((since, t))
            since = None
    if since is not None:
        spans.append((since, out[-1][0]))
    return spans


def longest_over(out, axis, rows):
    """The longest run of ticks with the filtered difference over the
    threshold, in seconds: the margin the persistence has."""
    best, since = 0.0, None
    for (t, s, x), r in zip(out, rows):
        thr = axis.threshold(r["roll"])
        over = x is not None and thr is not None and abs(x) > thr
        if over and since is None:
            since = t
        elif not over and since is not None:
            best, since = max(best, t - since), None
    return best


def worst(out, t0=None, t1=None):
    d = [abs(x) for t, s, x in out if x is not None
         and (t0 is None or t0 <= t <= t1)]
    return max(d) if d else float("nan")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    rows = load(path)
    minutes = (rows[-1]["t"] - rows[0]["t"]) / 60.0
    bank = max(abs(r["roll"]) for r in rows)
    print("# ATTSRC1 replay: the proposed comparison over FGCMON run xp3\n")
    print("Made by `python3 replay.py` from `%s`." % os.path.relpath(path, HERE))
    print("Soak t = %.0f to %.0f s: %.1f min, %d samples at 0.2 s, banks to %.1f deg.\n"
          % (rows[0]["t"], rows[-1]["t"], minutes, len(rows), bank))

    print("## 1. Normal flight: no plant\n")
    print("Source a is X-Plane's attitude (`ROLL`, `PITCH`), source b ArduPlane SITL's"
          " (`ILAROLL`, `ILAPITCH`). Heading b is the synthetic stand-in (module docstring).\n")
    print("| Axis | Rule | Worst raw difference | Worst filtered difference | Longest over the threshold | Miscompares |")
    print("|---|---|---|---|---|---|")
    cases = [(ROLL, "roll", "il_roll"), (PITCH, "pitch", "il_pitch"), (HEAD, "head", "head2")]
    for axis, a, b in cases:
        raw = run(rows, axis, a, b, filter_on=False)
        flt = run(rows, axis, a, b)
        rule = {"roll": "> 6 deg for 2 s", "pitch": "> 5 deg for 2 s",
                "heading": "> 6 deg + bank/2 for 60 s (120 s in a turn); off past 20 deg"}[axis.name]
        print("| %s%s | %s | %.2f deg | %.2f deg | %.1f s | %d |" % (
            axis.name, " (synthetic b)" if axis is HEAD else "", rule,
            worst(raw), worst(flt), longest_over(flt, axis, rows), len(episodes(flt))))

    print("\n### What each part of the rule buys\n")
    print("Roll, the axis with the largest normal disagreement, with parts of the rule removed.\n")
    print("| Filter (1 s mean) | Persistence (2 s) | Miscompares in %.0f min | First at t (s) |" % minutes)
    print("|---|---|---|---|")
    for f_on, p_on in ((False, False), (True, False), (False, True), (True, True)):
        eps = episodes(run(rows, ROLL, "roll", "il_roll", filter_on=f_on, persist_on=p_on))
        print("| %s | %s | %d | %s |" % ("on" if f_on else "off", "on" if p_on else "off",
                                         len(eps), "%.1f" % eps[0][0] if eps else "-"))

    print("\n## 2. Planted faults on source a (the source on the glass)\n")
    print("| Plant | Window (s) | Bank there | Caught at t (s) | Delay from the plant crossing the threshold | Verdict |")
    print("|---|---|---|---|---|---|")
    plants = [
        ("roll +7 deg step, level", ROLL, "roll", "il_roll", step(400, 430, 7.0), (400, 430), 400.0),
        ("roll drifting 0 to 8 deg over 60 s (the lanes brief's case 2), level", ROLL, "roll",
         "il_roll", ramp(500, 560, 8.0, 600), (500, 600), 500 + 60 * 6.0 / 8.0),
        ("pitch +6 deg step, level", PITCH, "pitch", "il_pitch", step(640, 660, 6.0), (640, 660), 640.0),
        ("roll +7 deg step, in a 20-deg-bank turn", ROLL, "roll", "il_roll", step(1258, 1280, 7.0),
         (1258, 1280), 1258.0),
        ("roll +4 deg bias, under the threshold", ROLL, "roll", "il_roll", step(1100, 1180, 4.0),
         (1100, 1180), None),
        ("heading +10 deg step, level (synthetic b)", HEAD, "head", "head2", step(400, 520, 10.0),
         (400, 520), 400.0),
        ("heading +10 deg step through repeated turns (synthetic b)", HEAD, "head", "head2",
         step(1320, 1500, 10.0), (1320, 1500), 1320.0),
        ("heading +10 deg step through the last turns, into straight flight (synthetic b)",
         HEAD, "head", "head2", step(1700, 1988, 10.0), (1700, 1988), 1700.0),
    ]
    for label, axis, a, b, plant, (t0, t1), crossing in plants:
        out = run(rows, axis, a, b, plant=plant)
        inside = [e for e in episodes(out) if e[0] <= t1 + CLEAR_S and e[1] >= t0]
        outside = [e for e in episodes(out) if e not in inside]
        bk = max(abs(r["roll"]) for r in rows if t0 <= r["t"] <= t1)
        if inside:
            at = inside[0][0]
            delay = "%.1f s" % (at - crossing) if crossing is not None else "-"
            verdict = "caught"
        else:
            at, delay, verdict = None, "-", "not caught"
        if outside:
            verdict += "; %d outside the window" % len(outside)
        print("| %s | %d-%d | max %.0f deg | %s | %s | %s |" % (
            label, t0, t1, bk, "%.1f" % at if at else "-", delay, verdict))

    print("\n## 3. Compare unavailable and not independent\n")
    out = run(rows, ROLL, "roll", "il_roll", drop=(700, 705))
    un = episodes(out, UNAVAILABLE)
    ag = [s for t, s, _ in out if 700 <= t <= 705]
    print("- Source b old from t = 700 to 705 s: the roll compare reads **%s** from %.1f to %.1f s,"
          " never agree (%d of %d ticks in the span unavailable), and returns to agree after."
          % (NAMES[UNAVAILABLE], un[0][0], un[0][1], ag.count(UNAVAILABLE), len(ag)))
    out = run(rows, ROLL, "roll", "il_roll", plant=step(400, 430, 7.0), independent=False)
    states = sorted({NAMES[s] for _, s, _ in out})
    print("- The same flight with the two sources declared dependent (as the bench must declare"
          " them: both are the simulator): every tick reads %s, the planted fault included."
          " The bench never shows agree." % " / ".join("**%s**" % s for s in states))


if __name__ == "__main__":
    main()
