#!/usr/bin/env python3
"""ILOOP2: one session's two sides, step by step, against section 11's
yardstick (doc/flight_guidance.md; doc/own_inner_loop.md section 8).

    python analyze.py s1 > s1/table.md

From the run's truth (attprobe.Sim, 20 Hz, each row tagged ``A:<step>`` or
``B:<step>``) and each side's bus log and step records (``attitude/`` and
``core/``: fix.jsonl at 5 Hz, steps.jsonl). The measures:

- **Rate:** the bus VS (X-Plane's indicated vertical speed, what the law
  flies) and the truth's local_vy, both from 15 s after VS was taken until
  the capture began, as a fraction off the rate. Yardstick: 5% climbing,
  14% descending.
- **Lag:** AFC8b's "trails by" (THR0's ``thr0_analyze.py``): at the
  capture's start, the indicated altitude behind a perfect ramp at the rate
  from when VS was taken, over the rate. Yardstick: 5.8 s or less.
- **Capture:** the step record's overshoot past ALTSEL in the 25 s after
  ALT; and the most the indicated |VS| rose above its value at the switch
  to ALT, in the 10 s after. Yardstick: 50 ft or less, no rise.
- **Mistrack:** any APMISTRK on the bus in a VS step.
- **ALT holds:** the truth's indicated altitude (h_ind) over each hold, to
  0.1 ft, its most below and above APALTREF. Yardstick: 1.1 m (3.6 ft).
- **Turns:** while the bank command (ILRCMD) sat at its most for 5 s or
  more, the truth bank's largest distance from it; the heading past the
  bug the way the turn went, once within 10 deg of it; the altitude's
  spread. Yardstick: within 0.7 deg, no overshoot, 50 ft.
- **The core's effort:** ILPEFF's range on the core side.
"""
import bisect
import gzip
import json
import os
import sys

FPM = 196.850394
SIDES = (("A", "attitude", "X-Plane's servos (`attitude`)"), ("B", "core", "our core (`core`)"))
VS_STEPS = (("descend_1000", -1000), ("descend_500_after_level", -500), ("climb_500", 500))
TURNS = ("turn_right_60", "turn_left_90", "turn_right_90")
ALT_BAND_FT = 1.1 / 0.3048


def rows(path):
    op = gzip.open if path.endswith(".gz") else open
    if not os.path.exists(path) and os.path.exists(path + ".gz"):
        path, op = path + ".gz", gzip.open
    if not os.path.exists(path):
        return []           # a side that never flew
    with op(path, "rt") as f:
        return [json.loads(line) for line in f if line.strip()]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class Side:
    def __init__(self, run, tag, name):
        self.tag = tag
        self.truth = [r for r in rows(os.path.join(run, "truth.jsonl"))
                      if str(r.get("step", "")).startswith(tag + ":")]
        self.bus = rows(os.path.join(run, name, "fix.jsonl"))
        self.bt = [r["t"] for r in self.bus]
        self.steps = {}
        for r in rows(os.path.join(run, name, "steps.jsonl")):
            self.steps.setdefault(r["step"], []).append(r)

    def seg(self, step):
        return [r for r in self.truth if r["step"] == "%s:%s" % (self.tag, step)]

    def between(self, t0, t1):
        return self.bus[bisect.bisect(self.bt, t0):bisect.bisect(self.bt, t1)]

    def at(self, t):
        i = max(0, bisect.bisect(self.bt, t) - 1)
        return self.bus[i] if self.bus else {}


def mean(x):
    return sum(x) / len(x) if x else float("nan")


def vs_step(s, step, rate):
    seg = s.seg(step)
    if not seg:
        return None
    bus = s.between(seg[0]["t"], seg[-1]["t"] + 30)
    t_vs = next((r["t"] for r in bus if r.get("APVERT") == "VS"), None)
    t_cap = next((r["t"] for r in bus if t_vs and r["t"] > t_vs and r.get("APALTCAP") == "True"), None)
    t_alt = next((r["t"] for r in bus if t_cap and r["t"] > t_cap and r.get("APVERT") == "ALT"), None)
    if t_vs is None:
        return {"note": "VS never taken"}
    t_end = t_cap or seg[-1]["t"]
    held = [num(r.get("VS")) for r in s.between(t_vs + 15, t_end)]
    held = [v for v in held if v is not None]
    tru = [r["vy_ms"] * FPM for r in seg if t_vs + 15 <= r["t"] <= t_end]
    alt0, alt1 = num(s.at(t_vs).get("ALT")), num(s.at(t_end).get("ALT"))
    lag = (alt0 + rate / 60.0 * (t_end - t_vs) - alt1) / (rate / 60.0) if None not in (alt0, alt1) else None
    rise = None
    if t_alt:
        v0 = abs(num(s.at(t_alt).get("VS")) or 0.0)
        after = [abs(num(r.get("VS")) or 0.0) for r in s.between(t_alt, t_alt + 10)]
        rise = max(after + [v0]) - v0
    rec = (s.steps.get(step) or [{}])[-1]
    mis = any(r.get("APMISTRK") == "True" for r in s.between(t_vs, t_alt or t_end))
    ias = [r["ias"] for r in seg if t_vs <= r["t"] <= t_end]
    return {"bus": mean(held), "bus_lo": min(held) if held else None, "bus_hi": max(held) if held else None,
            "truth": mean(tru), "lag": lag, "over": rec.get("overshoot_ft"), "rise": rise,
            "mistrack": mis, "held_s": t_end - t_vs - 15, "captured": rec.get("captured"),
            "ias": "%d-%d" % (round(ias[0]), round(ias[-1])) if ias else "?"}


def turn(s, step):
    seg = s.seg(step)
    rec = (s.steps.get(step) or [{}])[-1]
    if not seg or "bug" not in rec:
        return None
    bus = s.between(seg[0]["t"], seg[-1]["t"])
    cmds = [(r["t"], num(r.get("ILRCMD"))) for r in bus if num(r.get("ILRCMD")) is not None]
    most = max((abs(c) for _t, c in cmds), default=0.0)
    at_limit = [t for t, c in cmds if abs(c) >= most - 0.1]
    worst = None
    if at_limit:
        t0, t1 = at_limit[0] + 5.0, at_limit[-1]
        for r in seg:
            if t0 <= r["t"] <= t1:
                c = num(s.at(r["t"]).get("ILRCMD"))
                if c is not None and abs(c) >= most - 0.1:
                    d = abs(abs(r["roll"]) - abs(c))
                    worst = d if worst is None or d > worst else worst
    bug = rec["bug"]
    way = 1 if (rec.get("bug") - rec.get("from_hdg", bug) + 540) % 360 - 180 > 0 else -1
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
    return {"cmd": most, "worst": worst, "most_bank": rec.get("most_bank"), "past": past,
            "spread": max(alts) - min(alts), "on_bug": rec.get("on_bug_after_s")}


def lvl(s):
    seg = s.seg("lvl")
    eng = next((r for r in seg if r.get("servos", 0) > 0.5 or r.get("ov_ap", 0) > 0.5), None)
    if eng is None:
        return None
    after = [r for r in seg if r["t"] >= eng["t"]]
    vs = [r["vy_ms"] * FPM for r in after]
    i = vs.index(max(vs))
    return {"from": eng["vy_ms"] * FPM, "pitch": eng["pitch"], "top": vs[i], "then": min(vs[i:]),
            "lost": eng["alt"] - min(r["alt"] for r in after)}


def alt_hold(s, i):
    """The i-th ALT hold: the truth's indicated altitude (h_ind, 20 Hz) over
    the hold's tagged rows, against APALTREF (the altitude the law holds, from
    the step record), not the altitude when ALT was pressed."""
    holds, cur = [], None
    for r in s.truth:
        if r["step"] == s.tag + ":alt":
            if cur is None:
                cur = []
                holds.append(cur)
            cur.append(r)
        else:
            cur = None
    recs = s.steps.get("alt") or []
    if i >= len(holds) or i >= len(recs) or num(recs[i].get("altref")) is None:
        return None
    ref = num(recs[i]["altref"])
    alts = [r["alt"] for r in holds[i]]
    return {"ref": ref, "low": max(0.0, ref - min(alts)), "high": max(0.0, max(alts) - ref)}


def fmt(x, f="%+d"):
    return "n/a" if x is None else f % x


def main():
    run = sys.argv[1]
    sides = [Side(run, tag, name) for tag, name, _t in SIDES]
    print("| Step | Yardstick | %s | %s |" % tuple(t for _a, _b, t in SIDES))
    print("|---|---|---|---|")
    ls = [lvl(s) for s in sides]
    print("| `LVL` at the hand-over | | %s |" % " | ".join(
        "from %+d fpm at %.1f deg: peak %+d, then %+d; %d ft lost" % (x["from"], x["pitch"], x["top"], x["then"],
                                                                       x["lost"]) if x else "n/a" for x in ls))
    for step, rate in VS_STEPS:
        frac = 0.05 if rate > 0 else 0.14
        cells = []
        for s in sides:
            r = vs_step(s, step, rate)
            if not r or "note" in r:
                cells.append(r["note"] if r else "not flown")
                continue
            cells.append("bus %+d (%+d to %+d), %+.1f%%; truth %+d; lag %.1f s; IAS %s%s" % (
                r["bus"], r["bus_lo"], r["bus_hi"], 100.0 * (r["bus"] - rate) / abs(rate), r["truth"],
                r["lag"], r["ias"], "; **AP MISTRACK**" if r["mistrack"] else "; no mistrack"))
        print("| `VS` %+d (%s) | within %d%%, lag 5.8 s | %s |" % (rate, step, round(frac * 100), " | ".join(cells)))
        cells = []
        for s in sides:
            r = vs_step(s, step, rate)
            cells.append("n/a" if not r or "note" in r else "%s ft over; VS rose %s fpm at ALT" % (
                fmt(r["over"], "%d"), fmt(r["rise"], "%d")))
        print("| capture, %s | 50 ft, no rise | %s |" % ("from below" if rate > 0 else "from above",
                                                       " | ".join(cells)))
    for i, name in enumerate(("ALT 20 s after LVL", "ALT 60 s, before the descent", "ALT 20 s at the end")):
        cells = []
        for s in sides:
            r = alt_hold(s, i)
            cells.append("n/a" if not r else "%.1f ft low, %.1f ft high of APALTREF %d%s" % (
                r["low"], r["high"], r["ref"], " **outside**" if max(r["low"], r["high"]) > ALT_BAND_FT else ""))
        print("| %s | 1.1 m (%.1f ft) | %s |" % (name, ALT_BAND_FT, " | ".join(cells)))
    for step in TURNS:
        cells = []
        for s in sides:
            r = turn(s, step)
            cells.append("n/a" if not r else
                         "command %.1f deg: bank within %s deg of it; most %.1f; %.1f deg past the bug; "
                         "altitude spread %d ft; on the bug in %s s" % (
                             r["cmd"], fmt(r["worst"], "%.2f"), r["most_bank"], r["past"], r["spread"],
                             r["on_bug"]))
        print("| `HDG` %s | 0.7 deg, no overshoot, 50 ft | %s |" % (step, " | ".join(cells)))
    core = sides[1]
    eff = [num(r.get("ILPEFF")) for r in core.bus if r.get("ILENG") == "True"]
    eff = [e for e in eff if e is not None]
    if eff:
        print("| `ILPEFF` while engaged | | | %+.1f%% to %+.1f%% of travel |" % (min(eff), max(eff)))
    msgs = sorted({r.get("ILMSG") for r in core.bus if r.get("ILMSG")})
    print("| `ILMSG` seen | | %s | %s |" % (
        ", ".join(sorted({r.get("ILMSG") for r in sides[0].bus if r.get("ILMSG")})) or "none",
        ", ".join(msgs) or "none"))


if __name__ == "__main__":
    main()
