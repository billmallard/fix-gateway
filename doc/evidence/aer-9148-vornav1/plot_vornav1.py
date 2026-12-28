#!/usr/bin/env python3
"""VORNAV1: cross-track and bank against distance along the radial, from
xtrack.py's CSV.  python3 plot_vornav1.py v3/xtrack.csv vornav1_v3.png"""
import csv
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt         # noqa: E402

INK, INK2, GRID, SURF, S1 = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb", "#2a78d6"


def main(src, out):
    rows = list(csv.DictReader(open(src)))
    a = [float(r["along_nm"]) for r in rows]
    x = [float(r["xtk_nm"]) for r in rows]
    b = [float(r["roll_deg"]) for r in rows]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True, facecolor=SURF,
                                   gridspec_kw={"height_ratios": [3, 2]})
    for ax in (ax1, ax2):
        ax.set_facecolor(SURF)
        ax.grid(True, color=GRID, linewidth=0.8)
        ax.axvline(0.0, color=INK2, linewidth=1.0, linestyle="--")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(INK2)
        ax.tick_params(colors=INK2)
    ax1.axhline(0.0, color=INK2, linewidth=1.0)
    ax1.plot(a, x, color=S1, linewidth=2)
    ax1.set_ylabel("cross-track, nm right of the radial", color=INK)
    ax1.set_title("NAV on San Marcus VOR (RZS), X-Plane SR22, 20 kt crosswind: "
                  "capture, inbound, station, outbound", color=INK, loc="left", fontsize=11)
    ax1.annotate("NAV pressed: VOR at once, %.2f nm off" % x[0], (a[0], x[0]),
                 xytext=(a[0] + 0.6, x[0] - 0.08), color=INK2, fontsize=9)
    ax1.annotate("station", (0.0, ax1.get_ylim()[1]), xytext=(0.15, ax1.get_ylim()[1] * 0.85),
                 color=INK2, fontsize=9)
    ax2.plot(a, b, color=S1, linewidth=2)
    ax2.set_ylabel("bank, deg", color=INK)
    ax2.set_xlabel("distance along the radial, nm (negative: inbound)", color=INK)
    fig.tight_layout()
    fig.savefig(out, dpi=110, facecolor=SURF)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
