#!/usr/bin/env python3
"""judge.py -- re-judge each xf5.py step from X-Plane's own truth log
(AER-8026; from AER-7875's judge.py).  The truth log's clock is X-Plane's; it is aligned to the probe's
(epoch) by the aircraft's position, which both record (live.jsonl over RREF).

For each step, the truth samples 7 to 15 s after its call: X-Plane's active
entry, ident and desired course (gps_crs_mag), against the wanted entry and
the wanted course (the leg's for set_dest, the direct-to course for direct_to).
"flies" names the route leg (or "dto") whose course the flown course matches.  Writes judged.jsonl and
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
    legs = {}
    for t in trials:
        legs[t["want_dest"]] = t["want_leg"]
    out = []
    for t in trials:
        lo, hi = t["t_call"] + 7 - off, t["t_call"] + 15 - off
        win = [s for s in truth if lo <= s["t"] <= hi]
        want = t["dto_mag"] if t["op"] == "direct_to" else t["want_leg"]
        row = {"j": t["case_j"], "fix": t["fix"], "step": t["step"], "op": t["op"], "index": t["index"],
               "live": t.get("verdict"), "want_dest": t["want_dest"], "want_crs": want}
        if win:
            crs = statistics.median(s["gps_crs_mag"] for s in win)
            row.update(dest=sorted({s["dest"] for s in win}), ident=sorted({s["gps_id"] for s in win}),
                       crs=round(crs, 2), xtk=round(statistics.median(s["gps_xtk_nm"] for s in win), 2))
            row["truth"] = "PASS" if row["dest"] == [t["want_dest"]] and adiff(crs, want) <= TOL else "FAIL"
            match = [("leg %d" % k) for k, c in sorted(legs.items()) if adiff(crs, c) <= TOL]
            if t["dto_mag"] is not None and adiff(crs, t["dto_mag"]) <= TOL:
                match.append("dto")
            row["flies"] = ", ".join(match) or "-"
        else:
            row["truth"] = "NO TRUTH"
        out.append(row)
        print("%d %-5s %-9s %-9s %2d  live %-4s truth %-4s want %7.2f crs %7s dest %-4s flies %s" % (
            row["j"], row["fix"], row["step"], row["op"], row["index"], row["live"], row["truth"],
            want, row.get("crs"), row.get("dest"), row.get("flies")))
    with open(os.path.join(d, "judged.jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
