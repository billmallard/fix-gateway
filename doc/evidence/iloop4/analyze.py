#!/usr/bin/env python3
"""ILOOP4: one session's two sides, ArduPlane and our core, on the lateral
steps, against section 11's yardstick and ROLLIN1's roll rate.

    python analyze.py l1 > l1/table.md

From the run's truth (attprobe.Sim, 20 Hz, each row tagged ``A:<step>`` or
``B:<step>``) and each side's bus log and step records (``ardupilot/`` and
``core/``: fix.jsonl at 5 Hz, steps.jsonl). The measures:

- **The three turns** (ILOOP2's ``analyze.py``): while the bank command sat at
  its most for 5 s or more, the truth bank's largest distance from it; the
  heading past the bug the way the turn went, once within 10 deg of it; the
  altitude's spread. Yardstick: within 0.7 deg, no overshoot, 50 ft. The
  command is ``ILRCMD`` for our core (what the guidance computer wrote) and
  ``ILROLL`` for ArduPlane (its ``nav_roll``: it gets a target, not a bank).
- **The roll rate** (ROLLIN1): the truth bank's largest change over any 1 s
  in each turn, the reversal and the NAV turn, against ``RATE_MAX``, the
  5 deg/s roll command plus its lead and least limit (``test_roll_rate``);
  and the roll-in's time from 1 deg to the limit less 0.5, against
  limit / 5 deg/s. LVL from a turn must roll faster than twice the rate.
- **NAV's fly-by**: the engine's cross-track (``FPLXTK``) at its worst on the
  leg in (from 30 s after NAV took it), through the turn (from 30 s before
  the sequence to 60 s after) and the bank then; NAV never lost.
"""
import bisect
import gzip
import json
import math
import os
import sys

RATE = 5.0
RATE_MAX = RATE + RATE * 0.1 + 0.5 + 0.01      # laws.ROLL_LEAD_S, ROLL_FLOOR_DEG
SIDES = (("A", "ardupilot", "ArduPlane SITL (`ours`)", "ILROLL"),
         ("B", "core", "our core (the box)", "ILRCMD"))
TURNS = ("turn_right_60", "turn_left_90", "turn_right_90")


def rows(path):
    op = gzip.open if path.endswith(".gz") else open
    if not os.path.exists(path) and os.path.exists(path + ".gz"):
        path, op = path + ".gz", gzip.open
    if not os.path.exists(path):
        return []
    with op(path, "rt") as f:
        return [json.loads(line) for line in f if line.strip()]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fmt(x, f="%.2f"):
    return "n/a" if x is None else f % x


class Side:
    def __init__(self, run, tag, name, cmd_key):
        self.tag, self.cmd_key = tag, cmd_key
        self.truth = [r for r in rows(os.path.join(run, "truth.jsonl"))
                      if str(r.get("step", "")).startswith(tag + ":")]
        self.bus = rows(os.path.join(run, name, "fix.jsonl"))
        self.bt = [r["t"] for r in self.bus]
        self.steps = {}
        for r in rows(os.path.join(run, name, "steps.jsonl")):
            self.steps.setdefault(r["step"], []).append(r)

    def seg(self, *steps):
        want = {"%s:%s" % (self.tag, s) for s in steps}
        return [r for r in self.truth if r["step"] in want]

    def between(self, t0, t1):
        return self.bus[bisect.bisect(self.bt, t0):bisect.bisect(self.bt, t1)]

    def at(self, t):
        i = max(0, bisect.bisect(self.bt, t) - 1)
        return self.bus[i] if self.bus else {}

    def rec(self, step):
        return (self.steps.get(step) or [{}])[-1]


def worst_rate(seg, window=1.0):
    """The truth bank's largest change over any ``window`` s, deg/s."""
    t = [r["t"] for r in seg]
    worst = 0.0
    for i, r in enumerate(seg):
        j = bisect.bisect(t, r["t"] + window)
        if j < len(seg) and seg[j]["t"] - r["t"] <= window + 0.2:
            worst = max(worst, abs(seg[j]["roll"] - r["roll"]) / (seg[j]["t"] - r["t"]))
    return worst


def roll_in(seg, limit):
    t1 = next((r["t"] for r in seg if abs(r["roll"]) >= 1.0), None)
    t2 = next((r["t"] for r in seg if abs(r["roll"]) >= limit - 0.5), None)
    return None if t1 is None or t2 is None else t2 - t1


def turn(s, step):
    seg = s.seg(step)
    rec = s.rec(step)
    if not seg or "bug" not in rec:
        return None
    bus = s.between(seg[0]["t"], seg[-1]["t"])
    cmds = [(r["t"], num(r.get(s.cmd_key))) for r in bus if num(r.get(s.cmd_key)) is not None]
    most = max((abs(c) for _t, c in cmds), default=0.0)
    at_limit = [t for t, c in cmds if abs(c) >= most - 0.1]
    worst = None
    if at_limit and at_limit[-1] - at_limit[0] >= 5.0:
        t0, t1 = at_limit[0] + 5.0, at_limit[-1]
        for r in seg:
            if t0 <= r["t"] <= t1:
                c = num(s.at(r["t"]).get(s.cmd_key))
                if c is not None and abs(c) >= most - 0.1:
                    d = abs(abs(r["roll"]) - abs(c))
                    worst = d if worst is None or d > worst else worst
    bug = rec["bug"]
    way = 1 if (bug - rec.get("from_hdg", bug) + 540) % 360 - 180 > 0 else -1
    near, past = False, 0.0
    for r in bus:
        h = num(r.get("HEAD"))
        if h is None:
            continue
        err = (h - bug + 180) % 360 - 180
        near = near or abs(err) < 10.0
        if near:
            past = max(past, err * way)
    alts = [r["alt"] for r in seg]
    tas = [num(r.get("TAS")) for r in bus if num(r.get("TAS"))]
    limit = min(25.0, math.degrees(math.atan(tas[0] * 0.514444 * math.radians(3.0) / 9.80665))) if tas else None
    return {"cmd": most, "worst": worst, "most_bank": max(abs(r["roll"]) for r in seg), "past": past,
            "spread": max(alts) - min(alts), "on_bug": rec.get("on_bug_after_s"), "rate": worst_rate(seg),
            "roll_in": roll_in(seg, limit) if limit else None, "limit": limit,
            "ias": "%d-%d" % (min(r["ias"] for r in seg), max(r["ias"] for r in seg))}


def reversal(s):
    seg = s.seg("reversal_back")
    if not seg:
        return None
    through = any(r["roll"] * seg[0]["roll"] < 0 for r in seg)
    return {"rate": worst_rate(seg), "from": seg[0]["roll"], "through_level": through,
            "most_other": max((abs(r["roll"]) for r in seg if r["roll"] * seg[0]["roll"] < 0), default=0.0)}


def lvl_turn(s):
    seg = s.seg("lvl_turn_lvl")
    if not seg:
        return None
    lvl = next((r["t"] for r in seg if abs(r["roll"]) < 2.0), None)
    return {"from": seg[0]["roll"], "rate": worst_rate(seg),
            "level_s": None if lvl is None else lvl - seg[0]["t"]}


def nav(s):
    rec = s.rec("nav")
    seg2, seg3 = s.seg("nav_leg2"), s.seg("nav_leg3")
    if not seg2:
        return {"note": rec.get("result") or rec.get("why") or "not flown"}
    t_eng = seg2[0]["t"]
    t_seq = seg3[0]["t"] if seg3 else None
    bus = s.between(t_eng, (seg3[-1]["t"] if seg3 else seg2[-1]["t"]))

    def worst_xtk(t0, t1):
        x = [abs(num(r.get("FPLXTK"))) for r in bus if t0 <= r["t"] <= t1 and num(r.get("FPLXTK")) is not None]
        return max(x) if x else None
    leg_in = worst_xtk(t_eng + 30.0, (t_seq - 30.0) if t_seq else bus[-1]["t"])
    thru = worst_xtk(t_seq - 30.0, t_seq + 60.0) if t_seq else None
    turn_seg = [r for r in seg2 + seg3 if t_seq and t_seq - 30.0 <= r["t"] <= t_seq + 60.0]
    lost = sorted({r.get("APLAT") for r in bus if r.get("APLAT") not in ("NAV", "GPS")})
    msgs = sorted({r.get("APMSG") for r in bus if r.get("APMSG")})
    return {"leg_in": leg_in, "through": thru, "seq_s": rec.get("sequenced_after_s"),
            "bank": max((abs(r["roll"]) for r in turn_seg), default=None),
            "rate": worst_rate(turn_seg) if turn_seg else None, "lost": lost, "msgs": msgs,
            "ias": "%d-%d" % (min(r["ias"] for r in seg2), max(r["ias"] for r in seg2))}


def main():
    run = sys.argv[1]
    sides = [Side(run, tag, name, key) for tag, name, _t, key in SIDES]
    print("| Step | Yardstick | %s | %s |" % tuple(t for _a, _b, t, _k in SIDES))
    print("|---|---|---|---|")
    for step in TURNS:
        cells = []
        for s in sides:
            r = turn(s, step)
            cells.append("not flown" if not r else
                         "command %.1f deg: bank within %s deg of it; %.1f deg past the bug; "
                         "altitude spread %d ft; IAS %s" % (r["cmd"], fmt(r["worst"]), r["past"], r["spread"],
                                                           r["ias"]))
        print("| `HDG` %s | 0.7 deg, no overshoot, 50 ft | %s |" % (step, " | ".join(cells)))
    for step in TURNS:
        cells = []
        for s in sides:
            r = turn(s, step)
            cells.append("not flown" if not r else "bank rate at most %.1f deg/s%s; roll-in %s s to %.1f deg (%.1f at 5 deg/s)" % (
                r["rate"], " **over**" if r["rate"] > RATE_MAX else "", fmt(r["roll_in"], "%.1f"),
                r["limit"] - 0.5, (r["limit"] - 1.5) / RATE))
        print("| roll rate, %s | %.2f deg/s at most | %s |" % (step, RATE_MAX, " | ".join(cells)))
    cells = []
    for s in sides:
        r = reversal(s)
        cells.append("not flown" if not r else "from %+.1f deg: bank rate at most %.1f deg/s%s; %s, then %.1f deg the other way" % (
            r["from"], r["rate"], " **over**" if r["rate"] > RATE_MAX else "",
            "through level" if r["through_level"] else "**never through level**", r["most_other"]))
    print("| reversal, bug 60 deg the other way | %.2f deg/s at most, through level | %s |" % (RATE_MAX, " | ".join(cells)))
    cells = []
    for s in sides:
        r = lvl_turn(s)
        cells.append("not flown" if not r else "from %+.1f deg: level in %s s, at up to %.1f deg/s%s" % (
            r["from"], fmt(r["level_s"], "%.1f"), r["rate"], "" if r["rate"] > 2 * RATE else " **not the full rate**"))
    print("| LVL from a turn | faster than %.0f deg/s | %s |" % (2 * RATE, " | ".join(cells)))
    cells = []
    for s in sides:
        r = nav(s)
        if "note" in r:
            cells.append(str(r["note"]))
            continue
        cells.append("leg in within %s nm; through the fly-by within %s nm, bank at most %s deg, rate at most %s deg/s%s; "
                     "sequenced %s s after NAV; NAV %s; IAS %s" % (
                         fmt(r["leg_in"], "%.3f"), fmt(r["through"], "%.3f"), fmt(r["bank"], "%.1f"),
                         fmt(r["rate"], "%.1f"), " **over**" if (r["rate"] or 0) > RATE_MAX else "",
                         r["seq_s"], "lost: " + ", ".join(map(str, r["lost"])) if r["lost"] else "never lost",
                         r["ias"]))
    print("| NAV, 60 deg right fly-by | never lost, roll rate as above | %s |" % " | ".join(cells))
    print("| `APMSG` seen | | %s |" % " | ".join(
        ", ".join(sorted({r.get("APMSG") for r in s.bus if r.get("APMSG")})) or "none" for s in sides))
    print("| `ILMSG` seen | | %s |" % " | ".join(
        ", ".join(sorted({r.get("ILMSG") for r in s.bus if r.get("ILMSG")})) or "none" for s in sides))


if __name__ == "__main__":
    main()
