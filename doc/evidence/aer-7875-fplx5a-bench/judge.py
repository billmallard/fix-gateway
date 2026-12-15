#!/usr/bin/env python3
"""judge.py -- re-judge each xf5a.py trial from X-Plane's own truth log
(AER-7875).  The truth log's clock is X-Plane's; it is aligned to the probe's
(epoch) by the aircraft's position, which both record (live.jsonl over RREF).

For each trial, the truth samples 7 to 15 s after the last call: X-Plane's
active entry, ident and desired course (gps_crs_mag), against C0 (the leg's
course before any push) and the direct-to course.  Writes judged.jsonl and
prints a table.

    python3 judge.py <session dir>       # holds trials.jsonl live.jsonl truth.jsonl
"""
import json
import os
import statistics
import sys

TOL = 2.0


def adiff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def main(d):
    trials = [json.loads(l) for l in open(os.path.join(d, "trials.jsonl"))]
    truth = [json.loads(l) for l in open(os.path.join(d, "truth.jsonl"))]
    # one clock offset (epoch - X-Plane time), from the aircraft's position:
    # live.jsonl (the probe's RREF, epoch) against truth.jsonl (X-Plane time)
    live = [json.loads(l) for l in open(os.path.join(d, "live.jsonl"))]
    live = [r for r in live if "lat" in r and "lon" in r][::5]
    tt = [s["t"] for s in truth]

    def at(t):
        import bisect
        i = bisect.bisect_left(tt, t)
        if i <= 0 or i >= len(tt):
            return None
        return truth[i]

    def cost(off):
        e = []
        for r in live:
            s = at(r["t"] - off)
            if s:
                e.append(abs(s["lat"] - r["lat"]) + abs(s["lon"] - r["lon"]))
        return (statistics.median(e) if len(e) > 20 else 9e9), len(e)
    guess = live[len(live) // 2]["t"] - truth[len(truth) // 2]["t"]
    best = min((cost(guess + k * 1.0)[0], guess + k * 1.0) for k in range(-600, 601))
    best = min((cost(best[1] + k * 0.05)[0], best[1] + k * 0.05) for k in range(-40, 41))
    off = best[1]
    print("%s: clock offset %.2f s, median position error %.5f deg over %d samples" % (
        d, off, best[0], cost(off)[1]))
    out = []
    for t in trials:
        calls = t.get("calls") or []
        anchors = t.get("anchors") or {}
        base = anchors.get("rolled_back") or anchors.get("pushed")
        last = max([c["t"] for c in calls] + ([base] if base else []))
        lo, hi = last + 7 - off, last + 15 - off
        win = [s for s in truth if lo <= s["t"] <= hi]
        row = {"j": t["case_j"], "fix": t["fix"], "trial": t["trial"], "recovery": t.get("recovery", False),
               "live": t.get("verdict"), "c0": t["c0"], "dto": t.get("dto_mag")}
        if win:
            crs = statistics.median(s["gps_crs_mag"] for s in win)
            row.update(dest=sorted({s["dest"] for s in win}), ident=sorted({s["gps_id"] for s in win}),
                       crs=round(crs, 2), xtk=round(statistics.median(s["gps_xtk_nm"] for s in win), 2))
            on_leg = adiff(crs, t["c0"]) <= TOL
            on_dto = t.get("dto_mag") is not None and adiff(crs, t["dto_mag"]) <= TOL
            row["truth"] = "PASS" if row["dest"] == [t["case_j"]] and (on_leg or on_dto) else "FAIL"
        else:
            row["truth"] = "NO TRUTH"
        out.append(row)
        print("%2d %-5s %-14s live %-4s truth %-4s crs %7s c0 %6.1f dto %6s dest %s xtk %s%s" % (
            row["j"], row["fix"], row["trial"], row["live"], row["truth"], row.get("crs"), row["c0"],
            row["dto"], row.get("dest"), row.get("xtk"), "  (recovery)" if row["recovery"] else ""))
    with open(os.path.join(d, "judged.jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
