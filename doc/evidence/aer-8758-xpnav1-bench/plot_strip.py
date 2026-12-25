"""XPNAV1 strip: the NAV press under steering, dev (run 4) against the
TO/FROM branch (run 9).  Writes xpnav1_strip.png beside this file.

    python3 plot_strip.py
"""
import csv
import datetime
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = [
    ("live-run4-crossed-no-capture", "dev f07147a2 (run 4): NAV armed, never captures"),
    ("live-run9-branch-captured", "branch 4fc26172 (run 9): NAV captures"),
]
INK, INK2, SERIES, SURFACE = "#0b0b0b", "#52514e", "#2a78d6", "#fcfcfb"


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load(run):
    d = os.path.join(HERE, run)
    # the last press: run 4's steps.jsonl also holds run 3's (appended)
    press = [datetime.datetime.fromisoformat(json.loads(line)["t"].replace("Z", "+00:00")).timestamp()
             for line in open(os.path.join(d, "steps.jsonl"))
             if json.loads(line)["step"].startswith("D:")][-1]
    rows = [r for r in csv.DictReader(open(os.path.join(d, "strip.csv")))
            if num(r["t"]) and press - 30 <= float(r["t"]) <= press + 270]
    t = [float(r["t"]) - press for r in rows]
    return t, rows


fig, axes = plt.subplots(4, 2, figsize=(12, 9), sharex=True, facecolor=SURFACE)
panels = [
    ("FPLCDI (full scale)", lambda r: num(r["FPLCDI"]), (-1.1, 1.1)),
    ("X-Plane nav_status\n(0 off, 1 armed, 2 captured)", lambda r: num(r["xp_nav_status"]), (-0.2, 2.2)),
    ("APLAT (0 HDG, 1 GPS)", lambda r: {"HDG": 0, "GPS": 1}.get(r["APLAT"]), (-0.2, 1.2)),
    ("X-Plane HSI flag\nhsi_display_horizontal", lambda r: num(r["xp_hsi_signal"]), (-0.2, 1.2)),
]
for col, (run, title) in enumerate(RUNS):
    t, rows = load(run)
    for row, (label, get, ylim) in enumerate(panels):
        ax = axes[row][col]
        ax.set_facecolor(SURFACE)
        ys = [get(r) for r in rows]
        ax.plot(t, ys, color=SERIES, linewidth=2, drawstyle="steps-post" if row else "default")
        ax.axvline(0, color=INK2, linewidth=1, linestyle="--")
        ax.set_ylim(*ylim)
        ax.grid(True, color="#e4e3df", linewidth=0.6)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(colors=INK2, labelsize=8)
        if col == 0:
            ax.set_ylabel(label, color=INK, fontsize=9)
        if row == 0:
            ax.set_title(title, color=INK, fontsize=10)
            ax.text(1, 0.9, "NAV pressed on the Tessera", color=INK2, fontsize=8)
    axes[3][col].set_xlabel("seconds from the NAV press", color=INK, fontsize=9)
fig.tight_layout()
fig.savefig(os.path.join(HERE, "xpnav1_strip.png"), dpi=110, facecolor=SURFACE)
