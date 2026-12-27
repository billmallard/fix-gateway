#!/usr/bin/env python3
"""ATTKEYS1 (ATTLAW1's compare.py): one flight against another, step by step,
from each flight's own truth (attprobe.Sim, 20 Hz) and bus log (fix.jsonl,
5 Hz). The column names are the third and fourth arguments.

    python compare.py ../attx1/flight k1 "ATTX1" "ATTKEYS1 (this branch)" > table.md

The rate is given twice: the bus VS the law flies on (X-Plane's indicated
vertical speed, vh_ind_fpm) and the truth socket's local_vy (geometric).
"""
import bisect
import gzip
import json
import os
import sys

FPM = 196.850394


def rows(d, name):
    p = os.path.join(d, name)
    op = gzip.open if os.path.exists(p + ".gz") else open
    with op(p + ".gz" if os.path.exists(p + ".gz") else p, "rt") as f:
        return [json.loads(line) for line in f]


def steps(d):
    return {r["step"]: r for r in rows(d, "steps.jsonl")}


class Flight:
    def __init__(self, d):
        self.truth = rows(d, "truth.jsonl")
        self.bus = rows(d, "fix.jsonl")
        self.tt = [r["t"] for r in self.truth]
        self.bt = [r["t"] for r in self.bus]
        self.steps = steps(d)

    def seg(self, step):
        return [r for r in self.truth if r.get("step") == step]

    def bus_between(self, t0, t1):
        return self.bus[bisect.bisect(self.bt, t0):bisect.bisect(self.bt, t1)]


def mean(x):
    return sum(x) / len(x) if x else float("nan")


def lvl(f):
    rs = f.seg("lvl")
    eng = next(r for r in rs if r.get("servos", 0) > 0.5)
    after = [r for r in rs if r["t"] >= eng["t"]]
    vs = [r["vy_ms"] * FPM for r in after]
    top = max(vs)
    i = vs.index(top)
    low = min(vs[i:]) if i < len(vs) else 0.0
    alt0 = eng["alt"]
    lost = alt0 - min(r["alt"] for r in after)
    return {"from": round(eng["vy_ms"] * FPM), "top": round(top), "then": round(low), "lost": round(lost)}


def vs_rate(f, step, a=15.0, b=40.0):
    rs = f.seg(step)
    t0 = rs[0]["t"]
    bus = [float(r["VS"]) for r in f.bus_between(t0 + a, t0 + b)]
    tru = [r["vy_ms"] * FPM for r in rs if t0 + a <= r["t"] <= t0 + b]
    ias = [r["ias"] for r in rs if t0 + a <= r["t"] <= t0 + b]
    return {"bus": round(mean(bus)), "bus_lo": round(min(bus)), "bus_hi": round(max(bus)),
            "truth": round(mean(tru)), "ias": "%d-%d" % (round(ias[0]), round(ias[-1]))}


def capture(f, step):
    s = f.steps[step]
    rs = f.seg(step)
    t0 = rs[0]["t"]
    bus = f.bus_between(t0, t0 + 200)
    cap = next((r["t"] for r in bus if r.get("APALTCAP") == "True"), None)
    alt = next((r["t"] for r in bus if cap and r["t"] > cap and r.get("APVERT") == "ALT"), None)
    return {"started_ft": abs(s["capture_started"][1] - s["altsel"]) if s.get("capture_started") else None,
            "took_s": round(alt - cap, 1) if cap and alt else None, "over": s.get("overshoot_ft")}


def rows_alt(f):
    return [{"press_ft": r["at_press_ft"], "low": r["at_press_ft"] - r["low_ft"],
             "high": r["high_ft"] - r["at_press_ft"]} for r in f.steps_list if r["step"] == "alt"]


def main():
    a, b = Flight(sys.argv[1]), Flight(sys.argv[2])
    for f, d in ((a, sys.argv[1]), (b, sys.argv[2])):
        f.steps_list = rows(d, "steps.jsonl")
    names = (sys.argv[3:5] + ["ATTX1 (dev's law)", "ATTLAW1 (this branch)"][len(sys.argv[3:5]):])
    print("| Step | %s | %s |" % tuple(names))
    print("|---|---|---|")
    la, lb = lvl(a), lvl(b)
    print("| `LVL` from %+d / %+d fpm (truth) | peak %+d fpm, then %+d; %d ft lost | peak %+d fpm, then %+d; %d ft lost |"
          % (la["from"], lb["from"], la["top"], la["then"], la["lost"], lb["top"], lb["then"], lb["lost"]))
    for step, rate in (("descend_500", -500), ("climb_500", 500), ("descend_1000", -1000)):
        ra = vs_rate(a, step, 15, 40 if step != "descend_1000" else 30)
        rb = vs_rate(b, step, 15, 40 if step != "descend_1000" else 30)
        cell = lambda r: "bus %+d (%+d to %+d), %.1f%%; truth %+d; IAS %s" % (
            r["bus"], r["bus_lo"], r["bus_hi"], 100.0 * (r["bus"] - rate) / abs(rate), r["truth"], r["ias"])
        print("| `VS` %+d, held 15 s on | %s | %s |" % (rate, cell(ra), cell(rb)))
    for step in ("descend_500", "climb_500"):
        ca, cb = capture(a, step), capture(b, step)
        cell = lambda c: "began %s ft out; `ALT` %s s later; overshoot %s ft" % (c["started_ft"], c["took_s"], c["over"])
        print("| capture, %s | %s | %s |" % (step, cell(ca), cell(cb)))
    for step in ("hdg_right", "hdg_left"):
        sa, sb = a.steps[step], b.steps[step]
        print("| `HDG` %s (limit 25) | %.1f deg most; on the bug in %s s | %.1f deg most; on the bug in %s s |"
              % (step, sa["most_bank"], sa["on_bug_after_s"], sb["most_bank"], sb["on_bug_after_s"]))
    alts_a, alts_b = rows_alt(a), rows_alt(b)
    for i, name in enumerate(("level", "at -1,000 fpm")):
        x, y = alts_a[i], alts_b[i]
        print("| `ALT` pressed %s | %d ft low, %d ft high | %d ft low, %d ft high |"
              % (name, x["low"], x["high"], y["low"], y["high"]))


if __name__ == "__main__":
    main()
