#!/usr/bin/env python3
"""XPDUP1 (AER-8133): what pyEfis received. For one key in a bus log
(buslog.py), between two UTC times: updates per second, and how often
consecutive updates reverse direction, with the size of those reversals.
A smooth signal reverses rarely and by little; two feeds alternating
reverse on most updates, by the gap between them.

    python3 busflick.py <bus.jsonl> <KEY> <from HH:MM:SS> <to HH:MM:SS>
"""
import json
import sys
import time
import calendar

path, key, a, b = sys.argv[1:5]
day = None
rows = []
for line in open(path):
    r = json.loads(line)
    if r.get("k") != key or r.get("f", "")[1:2] == "1":
        continue
    rows.append((r["t"], float(r["v"])))
d0 = time.gmtime(rows[0][0])
base = calendar.timegm((d0.tm_year, d0.tm_mon, d0.tm_mday, 0, 0, 0))
hms = lambda s: base + sum(int(x) * m for x, m in zip(s.split(":"), (3600, 60, 1)))
rows = [r for r in rows if hms(a) <= r[0] < hms(b)]
steps = [rows[i][1] - rows[i - 1][1] for i in range(1, len(rows))]
rev = [abs(steps[i]) for i in range(1, len(steps)) if steps[i] * steps[i - 1] < 0]
span = rows[-1][0] - rows[0][0]
rev.sort()
q = lambda xs, p: xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0.0
print("%s %s-%s: %d updates (%.1f/s); reversals %d (%.0f%% of steps), size med %.3f p90 %.3f max %.3f"
      % (key, a, b, len(rows), len(rows) / span, len(rev), 100.0 * len(rev) / max(1, len(steps) - 1),
         q(rev, .5), q(rev, .9), rev[-1] if rev else 0.0))
