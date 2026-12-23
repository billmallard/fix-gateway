"""AER-8693 (GLIDE-WIND): the figure for one glide cycle, from a run
directory holding bus.csv, marks.jsonl and report.json (analyze.py).

Left: the cycle from the engine cut to ARRIVAL against time. The bank, with
the 10 deg line WIND2 gates on; under it three bands: the ring valid, the
ring marked held (GLDSTAT 0x80), and WINDSPD flagged bad.
Right: plan view at L, the first row after the orbit with the live wind
back: the ring replayed with the held wind and with the live wind, from the
same position and height, so only the wind differs.

    python3 figure.py <run dir> [cycle]      -> <run dir>/glide_wind.png
"""
import csv
import json
import math
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RUN = sys.argv[1]
CYCLE = int(sys.argv[2]) if len(sys.argv) > 2 else 0
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
C1, C2, C3 = "#2a78d6", "#eb6834", "#1baf7a"   # categorical 1-3, validated


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


rep = next(c for c in json.load(open(os.path.join(RUN, "report.json")))["cycles"]
           if c["cycle"] == CYCLE)
marks = {m["mark"]: m for m in map(json.loads, open(os.path.join(RUN, "marks.jsonl")))
         if m["cycle"] == CYCLE}
t_cut, t_arr = marks["cut"]["t"], marks["ARRIVAL" if "ARRIVAL" in marks else "guard"]["t"]
rows = [r for r in csv.DictReader(open(os.path.join(RUN, "bus.csv")))
        if f(r["t"]) is not None and t_cut <= f(r["t"]) <= t_arr]
t = [f(r["t"]) - t_cut for r in rows]


def band(ax, y, pred, color, label):
    on = [pred(r) for r in rows]
    for i in range(len(rows) - 1):
        if on[i]:
            ax.fill_between([t[i], t[i + 1]], y - 0.35, y + 0.35, color=color, lw=0)
    ax.text(-2, y, label, ha="right", va="center", color=INK, fontsize=9)


def stat(r):
    v = f(r["GLDSTAT"])
    return int(v) if v is not None else 0xFF


fig = plt.figure(figsize=(14, 6.4), facecolor=SURFACE)
ax = fig.add_axes([0.13, 0.42, 0.45, 0.48], facecolor=SURFACE)
ax.plot(t, [abs(f(r["phi"]) or 0) for r in rows], color=C1, lw=1.6)
ax.axhline(10, color=INK2, lw=0.8, ls="--")
ax.text(t[-1], 10.6, "10 deg: WIND2 gate", ha="right", color=INK2, fontsize=9)
for name in ("orbit", "rollout", "settled", "turn", "turned"):
    if name in marks:
        x = marks[name]["t"] - t_cut
        ax.axvline(x, color=GRID, lw=1)
        ax.text(x, ax.get_ylim()[1], " " + name, rotation=90, va="top", color=INK2, fontsize=8)
ax.set_ylabel("bank, deg", color=INK2)
ax.tick_params(colors=INK2, labelsize=9, labelbottom=False)
ax.grid(color=GRID, lw=0.6)
o = rep["orbit"]
ax.set_title("Cycle %d: engine cut to 1,000 ft above terrain; orbit lost %.0f ft" % (
    CYCLE, o.get("lost_ft") or float("nan")), color=INK, fontsize=11, loc="left")

bx = fig.add_axes([0.13, 0.12, 0.45, 0.26], facecolor=SURFACE, sharex=ax)
band(bx, 3, lambda r: not stat(r) & 0x3F and not r["GLDRNG1_f"], C3, "ring valid")
band(bx, 2, lambda r: bool(stat(r) & 0x80), C2, "GLDSTAT 0x80 held")
band(bx, 1, lambda r: "b" in (r["WINDSPD_f"] or ""), INK2, "WINDSPD bad")
bx.set_ylim(0.4, 3.6)
bx.set_yticks([])
bx.set_xlabel("s after the engine cut", color=INK2)
bx.tick_params(colors=INK2, labelsize=9)
for s in list(ax.spines.values()) + list(bx.spines.values()):
    s.set_color("#c3c2b7")

px = fig.add_axes([0.64, 0.12, 0.33, 0.78], facecolor=SURFACE)
if o.get("complete"):
    for key, color, label in (("held", C2, "held wind %.0f kt from %03.0f mag" % (
            o["held_wind_bus"]["kt"], o["held_wind_bus"]["from_mag"])),
            ("live", C1, "live wind %.0f kt from %03.0f mag" % (
                o["live_wind_bus_after_settle"]["kt"], o["live_wind_bus_after_settle"]["from_mag"]))):
        rad = o["rings"][key]
        xs = [r * math.sin(math.radians(10 * i)) for i, r in enumerate(rad)]
        ys = [r * math.cos(math.radians(10 * i)) for i, r in enumerate(rad)]
        px.plot(xs + xs[:1], ys + ys[:1], color=color, lw=2, label=label)
    px.plot(0, 0, marker="+", ms=12, color=INK)
    r = o["replay_held_minus_live_nm"]
    px.set_title("At roll-out (L): held minus live, max %.2f nm (%.0f %%)" % (
        r["max_abs"], r["max_abs_pct"]), color=INK, fontsize=11, loc="left")
    px.legend(loc="lower left", fontsize=9, frameon=False)
px.set_aspect("equal")
px.grid(color=GRID, lw=0.6)
px.set_xlabel("nm east", color=INK2)
px.set_ylabel("nm north", color=INK2)
px.tick_params(colors=INK2, labelsize=9)
for s in px.spines.values():
    s.set_color("#c3c2b7")
out = os.path.join(RUN, "glide_wind.png")
fig.savefig(out, dpi=110, facecolor=SURFACE)
print(out)
