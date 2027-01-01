#!/usr/bin/env python3
"""Summarise an AUD0d bench run: each case's verdict and timings, X-Plane's
dataref changes after it (truth.jsonl, read on aud0d.py's own RREF socket),
and AUDSEQ against AUDACK on the private gateway's bus (bus.jsonl).

    python3 summarize.py run1 > run1/summary.txt
"""
import json
import os
import sys

d = sys.argv[1]
steps = [json.loads(line) for line in open(os.path.join(d, "steps.jsonl"))]
truth = [json.loads(line) for line in open(os.path.join(d, "truth.jsonl"))]
bus = [json.loads(line) for line in open(os.path.join(d, "bus.jsonl"))]
t0 = steps[0]["t"]

print("Cases (seconds after aud0d.py started; X-Plane and AUDACK latencies from the request)")
cases = [s for s in steps if "verdict" in s]
for i, s in enumerate(cases):
    extra = {k: s[k] for k in ("request", "xplane_s", "ack_s", "audseq", "audack", "audpath",
                               "audpath_seen", "audack_seen", "restored_s") if k in s}
    print("  %-5s +%6.2f  %s  %s" % (s["verdict"], s["t"] - t0, s["step"], json.dumps(extra)))

print("\nX-Plane's audio datarefs, every change (truth.jsonl)")
for r in truth:
    print("  +%6.2f  %-36s %g" % (r["t"] - t0, r["dref"], r["v"]))

print("\nAUDSEQ and AUDACK on the bus: each AUDSEQ, and when AUDACK first equalled it")
seqs = [(b["t"], int(b["v"])) for b in bus if b["key"] == "AUDSEQ"]
acks = [(b["t"], int(b["v"])) for b in bus if b["key"] == "AUDACK"]
seen = set()
for t, v in seqs:
    if v in seen:
        continue
    seen.add(v)
    hit = next((ta for ta, a in acks if a == v and ta >= t - 0.001), None)
    print("  AUDSEQ %3d at +%6.2f   AUDACK %s" % (
        v, t - t0, "at +%6.2f (%+.3f s)" % (hit - t0, hit - t) if hit else "never"))
print("\nAUDACK values written: %s" % [a for _t, a in acks])
paths = [(b["t"], b["v"]) for b in bus if b["key"] == "AUDPATH"]
changes = [(t, v) for i, (t, v) in enumerate(paths) if i == 0 or v != paths[i - 1][1]]
print("AUDPATH changes: %s" % ["+%.2f %s" % (t - t0, v) for t, v in changes])
