#!/usr/bin/env python3
"""XPDUP1 (AER-8133): PITCH as pyEfis received it, two seconds of each phase,
before (fix-gateway dev, both feeds) and after (the branch, same config).
Each panel spans the same 0.8 deg, so the two read on one scale.

    python3 plot_pitch.py <before bus.jsonl> <HH:MM:SS> <after bus.jsonl> <HH:MM:SS> <out.png>
"""
import calendar
import json
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

INK, MUTED, GRID, LINE = "#1f2328", "#59636e", "#e6e8eb", "#2b6cb0"


def load(path, start, secs=2.0):
    rows = [json.loads(l) for l in open(path)]
    rows = [r for r in rows if r.get("k") == "PITCH" and r.get("f", "")[1:2] != "1"]
    d0 = time.gmtime(rows[0]["t"])
    base = calendar.timegm((d0.tm_year, d0.tm_mon, d0.tm_mday, 0, 0, 0))
    t0 = base + sum(int(x) * m for x, m in zip(start.split(":"), (3600, 60, 1)))
    pts = [(r["t"] - t0, float(r["v"])) for r in rows if t0 <= r["t"] < t0 + secs]
    return pts


def panel(ax, pts, title):
    xs, ys = zip(*pts)
    mid = (max(ys) + min(ys)) / 2
    ax.plot(xs, ys, color=LINE, linewidth=1.5, marker="o", markersize=2.5)
    ax.set_ylim(mid - 0.4, mid + 0.4)
    ax.set_xlim(0, 2)
    ax.set_title(title, loc="left", fontsize=11, color=INK)
    ax.grid(True, color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.set_xlabel("seconds", color=MUTED, fontsize=9)


before = load(sys.argv[1], sys.argv[2])
after = load(sys.argv[3], sys.argv[4])
fig, (a, b) = plt.subplots(1, 2, figsize=(11, 3.6), sharey=False)
panel(a, before, "Before: dev, DATA and RREF both write it (%d updates)" % len(before))
panel(b, after, "After: XPDUP1, RREF only (%d updates)" % len(after))
a.set_ylabel("PITCH on the bus, deg (0.8 deg span)", color=MUTED, fontsize=9)
fig.tight_layout()
fig.savefig(sys.argv[5], dpi=110)
