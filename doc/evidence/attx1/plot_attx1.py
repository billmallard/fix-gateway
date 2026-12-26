#!/usr/bin/env python3
"""ATTX1 figure: the guidance computer flying X-Plane through the X-Plane inner loop.

    plot_attx1.py RUN_DIR out.png      RUN_DIR holds truth.jsonl(.gz) and fix.jsonl
"""
import gzip
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

VS = 196.850394
d = sys.argv[1]


def load(name):
    p = os.path.join(d, name)
    if os.path.exists(p + ".gz"):
        return [json.loads(l) for l in gzip.open(p + ".gz", "rt") if l.strip()]
    return [json.loads(l) for l in open(p) if l.strip()]


truth = [r for r in load("truth.jsonl") if r.get("step") not in (None, "after")]
fix = load("fix.jsonl")
t0 = truth[0]["t"]
fix = [r for r in fix if t0 <= r["t"] <= truth[-1]["t"]]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


tt = [r["t"] - t0 for r in truth]
tf = [r["t"] - t0 for r in fix]
fig, ax = plt.subplots(4, 1, figsize=(12, 12), sharex=True)

# modes as shaded spans on every panel
spans, last, start = [], None, None
for r in fix + [{"t": fix[-1]["t"], "APLAT": None, "APVERT": None, "APENG": None}]:
    k = (r.get("APENG"), r.get("APLAT"), r.get("APVERT"), r.get("APALTCAP"))
    if k != last:
        if last is not None:
            spans.append((start - t0, r["t"] - t0, last))
        last, start = k, r["t"]
for a in ax:
    for s, e, k in spans:
        if k[0] != "True":
            a.axvspan(s, e, color="0.9", lw=0)
for s, e, k in spans:
    if k[0] == "True" and e - s > 3:
        label = "%s | %s%s" % (k[1] or "-", k[2] or "-", " cap" if k[3] == "True" else "")
        ax[0].text((s + e) / 2, 1.02, label, transform=ax[0].get_xaxis_transform(), ha="center",
                   va="bottom", fontsize=7, color="0.25", rotation=30)
    for a in ax:
        a.axvline(s, color="0.8", lw=0.6)

ax[0].plot(tt, [r["alt"] for r in truth], color="#1C68A8", label="altitude")
ax[0].plot(tf, [num(r.get("ALTSEL")) for r in fix], color="#B4491A", ls="--", lw=1, label="ALTSEL")
ax[0].set_ylabel("ft")
ax[0].legend(loc="lower left", fontsize=8)

ax[1].plot(tt, [r["vy_ms"] * VS for r in truth], color="#1C68A8", label="vertical speed")
ax[1].plot(tf, [num(r.get("VSSEL")) for r in fix], color="#B4491A", ls="--", lw=1, label="VSSEL")
ax[1].set_ylabel("fpm")
a2 = ax[1].twinx()
a2.plot(tt, [r["ias"] for r in truth], color="#3A7D44", lw=0.9, label="IAS (throttle fixed)")
a2.set_ylabel("KIAS")
a2.legend(loc="lower right", fontsize=8)
ax[1].legend(loc="lower left", fontsize=8)

hdg = [r["hdg_mag"] for r in truth]
for i in range(len(hdg) - 1, 0, -1):          # no line across the 360/0 wrap
    if abs(hdg[i] - hdg[i - 1]) > 180:
        hdg[i] = float("nan")
ax[2].plot(tt, hdg, color="#1C68A8", label="heading")
ax[2].plot(tf, [num(r.get("HEADBUG")) for r in fix], color="#B4491A", ls="--", lw=1, label="HEADBUG")
ax[2].set_ylabel("deg mag")
a3 = ax[2].twinx()
a3.plot(tt, [r["roll"] for r in truth], color="#0F1C2E", lw=0.9, label="bank")
a3.plot(tf, [num(r.get("FDROLL")) for r in fix], color="#888", ls=":", lw=1, label="FDROLL (the command)")
a3.set_ylabel("deg")
a3.legend(loc="lower right", fontsize=8)
ax[2].legend(loc="lower left", fontsize=8)

ax[3].plot(tt, [r["pitch"] for r in truth], color="#1C68A8", label="pitch")
ax[3].plot(tf, [num(r.get("FDPITCH")) for r in fix], color="#B4491A", ls="--", lw=1, label="FDPITCH (the command)")
ax[3].set_ylabel("deg")
a4 = ax[3].twinx()
a4.plot(tt, [r["trim"] for r in truth], color="#3A7D44", lw=0.9, label="X-Plane's elevator trim")
a4.set_ylabel("ratio")
a4.legend(loc="lower right", fontsize=8)
ax[3].legend(loc="lower left", fontsize=8)
ax[3].set_xlabel("seconds; grey = autopilot off; labels = APLAT | APVERT")
for a in ax:
    a.grid(alpha=0.25)
fig.tight_layout()
fig.savefig(sys.argv[2], dpi=110)
