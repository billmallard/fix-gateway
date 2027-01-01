#!/usr/bin/env python3
"""check_truth.py -- FPLX5 follower sessions (AER-8026): each step's X-Plane
fix, as xf5f.py read it live over RREF, against X-Plane's own truth log.

The truth log's clock is X-Plane's; it is aligned to the probe's (epoch) on
aircraft position, which both record (xp.jsonl, 2 Hz).  For each step that
names X-Plane's fix ("xp"), the truth log must show X-Plane on that fix within
2 s of the step (a step is stamped as soon as it matched, often 0.3 s after
X-Plane's change, and the logs sample at 2 and 5 Hz).  A step outside the
truth log's span (before the driver starts it, after the session ends) is
"no truth".  Prints one line a step and
writes truth_check.jsonl.

    python3 check_truth.py <session dir>    # steps.jsonl xp.jsonl truth.jsonl
"""
import bisect
import json
import os
import statistics
import sys
from datetime import datetime


def epoch(stamp):
    return datetime.strptime(stamp.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp()


def main(d):
    truth = [json.loads(l) for l in open(os.path.join(d, "truth.jsonl"))]
    live = [json.loads(l) for l in open(os.path.join(d, "xp.jsonl"))]
    live = [r for r in live if r.get("lat") and r.get("lon")][::4]
    tt = [s["t"] for s in truth]

    def at(t):
        i = bisect.bisect_left(tt, t)
        return truth[i] if 0 < i < len(tt) else None

    def cost(off):
        e = [abs(s["lat"] - r["lat"]) + abs(s["lon"] - r["lon"]) for r in live for s in [at(r["t"] - off)] if s]
        return statistics.median(e) if len(e) > 20 else 9e9
    guess = live[len(live) // 2]["t"] - truth[len(truth) // 2]["t"]
    best = min((cost(guess + k), guess + k) for k in range(-600, 601))
    best = min((cost(best[1] + k * 0.05), best[1] + k * 0.05) for k in range(-40, 41))
    off = best[1]
    print("%s: clock offset %.2f s, median position error %.5f deg" % (d, off, best[0]))
    out, bad = [], 0
    for line in open(os.path.join(d, "steps.jsonl")):
        s = json.loads(line)
        xp = s.get("xp") or s.get("to")
        if not xp:
            continue
        t = epoch(s["t"]) - off
        ids = sorted({x["gps_id"] for x in truth if t - 2.0 <= x["t"] <= t + 2.0})
        ok = (xp in ids) if ids else None
        bad += ok is False
        out.append({"step": s["step"], "result": s["result"], "live_xp": xp, "truth_xp": ids, "agree": ok})
        print("%-60s %-4s live %-6s truth %-14s %s" % (s["step"][:60], s["result"], xp, ",".join(ids) or "-",
                                                       "no truth" if ok is None else "" if ok else "DISAGREE"))
    with open(os.path.join(d, "truth_check.jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r) + "\n")
    print("%d steps, %d disagree" % (len(out), bad))


if __name__ == "__main__":
    main(sys.argv[1])
