"""SITLBENCH1 (AER-8757): what reached the stand-in X-Plane, from its
drefs.jsonl: each dataref's count, the override's runs, and the yoke writes
outside the runs with the override at 1 (the clutch in).

    python3 drefs.py reh3/drefs.jsonl
"""
import collections
import json
import sys

rows = [json.loads(line) for line in open(sys.argv[1])]
print(dict(collections.Counter(r["name"] for r in rows)))
runs = []
for r in rows:
    if r["name"].endswith("override_joystick"):
        if runs and runs[-1][2] == r["value"]:
            runs[-1][1] = r["t"]
        else:
            runs.append([r["t"], r["t"], r["value"]])
print("override_joystick runs (from s, to s, value):", runs)
clutch_in = [(a, b) for a, b, v in runs if v == 1.0]
yoke = [r["t"] for r in rows if "yoke" in r["name"]]
print("yoke writes:", len(yoke), "| outside the clutch-in runs:",
      sum(1 for t in yoke if not any(a <= t <= b for a, b in clutch_in)))
