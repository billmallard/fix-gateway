#!/usr/bin/env python3
"""AER-8339 (XPSTEER1): the session's strips, from xs1.py's strip.csv and
events.log.

    python3 plot_xs1.py <run dir> <title> [<out prefix>]

Writes <prefix>_strips.png (the whole session, five strips against time) and
<prefix>_turns.png (one column per turn of our engine: cross-track and roll
against seconds from the sequence).  Prefix default: <run dir>/xs1.
"""
import csv
import math
import os
import sys
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

AC, CMD, XP, INK, INK2, SURF, GRID, BAND = ("#2a78d6", "#eb6834", "#7a7a75", "#0b0b0b", "#52514e",
                                           "#fcfcfb", "#e4e3df", "#f0efec")
run, title = sys.argv[1], sys.argv[2]
prefix = sys.argv[3] if len(sys.argv) > 3 else os.path.join(run, "xs1")


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


rows = list(csv.DictReader(open(os.path.join(run, "strip.csv"))))
rows = [r for r in rows if not math.isnan(num(r["xp_lat"]))]
t0 = num(rows[0]["t"])
T = [(num(r["t"]) - t0) / 60.0 for r in rows]


def col(k, f=num):
    return [f(r[k]) for r in rows]


def utc(stamp):
    return (datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ") - datetime(1970, 1, 1)).total_seconds()


events = []
for line in open(os.path.join(run, "events.log")):
    stamp, _, rest = line.strip().partition(" ")
    for key, label in (("EDIT insert", "edit: XSTR1 added"), ("KILL private gateway", "gateway killed"),
                       ("override_gps 0 written: the stand-in", "flag cleared from outside")):
        if rest.startswith(key):
            events.append(((utc(stamp) - t0) / 60.0, label))
seqs = []
ours = col("OURID", str)
for i in range(1, len(rows)):
    if ours[i] and ours[i - 1] and ours[i] != ours[i - 1]:
        seqs.append((T[i], ours[i - 1], ours[i]))

magvar = col("xp_magvar")
trk_mag = [(t + v) % 360 for t, v in zip(col("xp_trk"), magvar)]
ov = col("xp_ov")


def unwrap(seq, ref):
    """Plot degrees near a reference series, so 359 -> 1 is not a cliff."""
    return [r + ((s - r + 180) % 360 - 180) if not (math.isnan(s) or math.isnan(r)) else math.nan
            for s, r in zip(seq, ref)]


fcrs = col("FPLCRS")
ref = [c if not math.isnan(c) else x for c, x in zip(fcrs, col("xp_crs"))]
fig, ax = plt.subplots(5, 1, figsize=(13, 13), sharex=True, facecolor=SURF)
ax[0].plot(T, unwrap(col("xp_crs"), ref), color=CMD, lw=3.5, label="X-Plane's GPS course (gps_course_degtm)")
ax[0].plot(T, unwrap(fcrs, ref), color=INK, lw=1.2, label="our engine's FPLCRS")
ax[0].plot(T, unwrap(trk_mag, ref), color=AC, lw=1.5, label="aircraft track (magnetic)")
ax[0].set_ylabel("deg magnetic", fontsize=9, color=INK2)
ax[1].plot(T, col("xp_hsi_hdef"), color=CMD, lw=3.5, label="X-Plane's HSI deviation (hsi_hdef_dots_pilot)")
ax[1].plot(T, [c * 2.5 for c in col("FPLCDI")], color=INK, lw=1.2, label="our engine's FPLCDI x 2.5")
ax[1].set_ylabel("CDI, dots (fly right +)", fontsize=9, color=INK2)
ax[2].plot(T, col("FPLXTK"), color=AC, lw=1.5, label="our engine's FPLXTK (from its path, arcs included)")
ax[2].set_ylabel("cross-track, nm", fontsize=9, color=INK2)
ax[3].plot(T, col("xp_roll"), color=AC, lw=1.5, label="aircraft roll")
ax[3].set_ylabel("roll, deg (right +)", fontsize=9, color=INK2)
ax[4].step(T, ov, where="post", color=CMD, lw=2, label="override_gps")
ax[4].step(T, [h / 2.0 for h in col("xp_hmode")], where="post", color=AC, lw=1.2, ls="--",
           label="heading_mode / 2 (1 = NAV)")
# X-Plane's FMS entry from the driver's truth log (destination_index in the
# strip is a navaid reference, not the entry), aligned to the strip on aircraft
# position: one clock offset, the median over 200 samples.
ax4b = ax[4].twinx()
truth = os.path.join(run, "truth.jsonl")
if os.path.exists(truth):
    import json
    tr = [json.loads(l) for l in open(truth)]
    tr = [r for r in tr if r.get("lat") is not None]
    lat, lon = col("xp_lat"), col("xp_lon")
    offs = []
    for r in tr[:: max(1, len(tr) // 200)]:
        i = min(range(len(rows)), key=lambda k: (lat[k] - r["lat"]) ** 2 + (lon[k] - r["lon"]) ** 2)
        offs.append(num(rows[i]["t"]) - r["t"])
    off = sorted(offs)[len(offs) // 2]
    ax4b.step([(r["t"] + off - t0) / 60.0 for r in tr], [r["dest"] for r in tr], where="post", color=XP,
              lw=1.5, label="X-Plane FMS entry (driver truth)")
    ax4b.set_ylim(4.5, 9.5)
ax4b.set_ylabel("FMS entry", fontsize=9, color=XP)
ax4b.tick_params(colors=XP, labelsize=8)
ax[4].set_ylabel("flag", fontsize=9, color=INK2)
ax[4].set_xlabel("minutes from the first row (%s)" % datetime.fromtimestamp(t0, timezone.utc).strftime("%H:%M:%S UTC"),
                 fontsize=9, color=INK2)
ax[4].legend(handles=ax[4].get_legend_handles_labels()[0] + ax4b.get_legend_handles_labels()[0],
             fontsize=8, loc="lower left", frameon=False, labelcolor=INK2)
for a in ax:
    a.set_facecolor(SURF)
    a.grid(color=GRID, lw=0.6)
    for sp in ("top", "right"):
        a.spines[sp].set_visible(False)
    a.tick_params(colors=INK2, labelsize=8)
    for x, frm, to in seqs:
        a.axvline(x, color=XP, lw=0.8, ls=":")
    for x, label in events:
        a.axvline(x, color=CMD, lw=1.0, ls="--")
    # shade where the flag was off
    start = None
    for x, f in zip(T + [T[-1]], ov + [1.0]):
        if f != 1.0 and start is None:
            start = x
        elif f == 1.0 and start is not None:
            a.axvspan(start, x, color=BAND, zorder=0)
            start = None
    if a is not ax[4]:
        a.legend(fontsize=8, loc="upper left", frameon=False, labelcolor=INK2)
top = ax[0].get_ylim()[1]
for x, frm, to in seqs:
    ax[0].text(x, top, " at %s" % frm, fontsize=8, color=XP, rotation=90, va="top")
for x, label in events:
    ax[1].text(x, ax[1].get_ylim()[1], " " + label, fontsize=8, color=CMD, rotation=90, va="top")
fig.suptitle(title + "\ndotted: our engine sequences; dashed: plan edit, gateway kill, clear; "
             "shaded: override_gps off", fontsize=10, color=INK)
fig.tight_layout(rect=(0, 0, 1, 0.96))
fig.savefig(prefix + "_strips.png", dpi=100, facecolor=SURF)

# --- one column per turn ---------------------------------------------------------
turns = [s for s in seqs if s[2] not in ("",)]
if turns:
    fig, ax = plt.subplots(2, len(turns), figsize=(4.0 * len(turns), 6.4), facecolor=SURF, squeeze=False)
    for c, (x0, frm, to) in enumerate(turns):
        win = [(t - x0) * 60.0 for t in T]
        keep = [i for i, w in enumerate(win) if -45 <= w <= 90]
        xs = [win[i] for i in keep]
        ax[0, c].plot(xs, [col("FPLXTK")[i] for i in keep], color=AC, lw=1.8, label="FPLXTK")
        ax[0, c].axhline(0, color=XP, lw=0.8)
        ax[1, c].plot(xs, [col("xp_roll")[i] for i in keep], color=AC, lw=1.8, label="roll")
        xtk = [abs(col("FPLXTK")[i]) for i in keep if not math.isnan(col("FPLXTK")[i])]
        ax[0, c].set_title("%s -> %s\npeak |XTK| %.2f nm" % (frm, to, max(xtk) if xtk else math.nan),
                           fontsize=9, color=INK)
        for a in ax[:, c]:
            a.set_facecolor(SURF)
            a.grid(color=GRID, lw=0.6)
            a.axvline(0, color=XP, lw=0.8, ls=":")
            for sp in ("top", "right"):
                a.spines[sp].set_visible(False)
            a.tick_params(colors=INK2, labelsize=8)
        ax[1, c].set_xlabel("s from our engine's sequence", fontsize=8, color=INK2)
    ax[0, 0].set_ylabel("our engine's cross-track, nm", fontsize=8, color=INK2)
    ax[1, 0].set_ylabel("aircraft roll, deg", fontsize=8, color=INK2)
    fig.suptitle(title + ": each turn", fontsize=10, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(prefix + "_turns.png", dpi=100, facecolor=SURF)
print(prefix + "_strips.png", prefix + "_turns.png" if turns else "")
