"""AIRLAG1: NOPT1 f3's whole X-Plane recording through monitor.AirData, a
check started each STEP s and judged for 30 s after its start.

    python3 doc/evidence/airlag1/replay_f3.py <truth.jsonl.gz> [STEP] [path|ANORM]

truth.jsonl.gz is pyEfis docs/evidence/nopt1/f3/truth.jsonl.gz. Run from the
repository root with PYTHONPATH=src. ANORM is an ideal body-normal
accelerometer derived from vy_ms, pitch and roll (no ALONG)."""

import gzip
import json
import math
import sys

from fixgw.plugins.guidance.monitor import AirData

G = 9.80665
rows = [json.loads(line) for line in gzip.open(sys.argv[1], "rt")]
rows = [r for r in rows if not r.get("paused")]
step = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
ref = sys.argv[3] if len(sys.argv) > 3 else "path"
t0 = rows[0]["t"]
pts = []
for i, r in enumerate(rows):
    a, b = rows[max(0, i - 2)], rows[min(len(rows) - 1, i + 2)]
    acc = (b["vy_ms"] - a["vy_ms"]) / max(1e-3, b["t"] - a["t"])
    th, ph = math.radians(r["pitch"]), math.radians(r["roll"])
    n = (acc / (G * math.cos(th)) + math.cos(th)) / math.cos(ph)
    pts.append((r["t"] - t0, r["vs_ind"], r["vy_ms"] / 0.00508, n, r["roll"], r["pitch"]))
starts, trips, s = 0, [], 0.0
while s < pts[-1][0] - 20.0:
    check, starts = None, starts + 1
    for t, vsi, path, n, roll, pitch in pts:
        if t < s or t > s + 30.0:
            continue
        check = check or AirData(at=t)
        why = (check.check(vsi, t, geo=path) if ref == "path"
               else check.check(vsi, t, anorm=n, roll=roll, pitch=pitch))
        if why:
            trips.append((s, t, why))
            break
    s += step
print("%s: %d starts, %d trips" % (ref, starts, len(trips)))
for s, t, why in trips:
    print("  start %.1f s, trip %.1f s: %s" % (s, t, why))
