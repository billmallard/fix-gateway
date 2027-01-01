"""ROLLIN1 evidence figure: python3 plot.py (in this directory) writes
rollin1.png from the CSVs beside it. See README.md for how they were made."""

import csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

DEV, BRANCH, NOLEAD = "#2a78d6", "#eb6834", "#1baf7a"     # validated, light
INK, MUTED, GRID = "#1f1f1e", "#6b6a64", "#e4e3dd"


def rows(name):
    with open(name) as f:
        return list(csv.DictReader(f))


def num(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return float("nan")


def style(ax, title, ylabel):
    ax.set_title(title, loc="left", fontsize=10, color=INK)
    ax.set_ylabel(ylabel, fontsize=9, color=MUTED)
    ax.grid(True, color=GRID, linewidth=0.6)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8)


def label_end(ax, x, y, text, color, dy=0):
    ax.annotate(text, (x, y), xytext=(6, dy), textcoords="offset points",
                fontsize=8, color=INK, va="center")
    ax.plot([x], [y], marker="o", markersize=4, color=color)


dev, br, nl = rows("standin_dev.csv"), rows("standin_branch.csv"), rows("standin_branch_nolead.csv")
fig, axes = plt.subplots(4, 1, figsize=(8, 12), constrained_layout=True)

# 1. HDG 90 deg on the stand-in with ArduPlane's law, 130 kt.
ax = axes[0]
for data, color, name in ((dev, DEV, "dev"), (br, BRANCH, "branch")):
    h = [r for r in data if r["case"] == "hdg90" and num(r, "t") <= 45.0]
    t = [num(r, "t") for r in h]
    ax.plot(t, [num(r, "bank") for r in h], color=color, linewidth=2, label=name)
style(ax, "HDG 90 deg right, stand-in with ArduPlane's heading law, 130 kt: bank",
      "bank, deg")
ax.set_xlabel("s after the bug moved", fontsize=9, color=MUTED)
ax.legend(frameon=False, fontsize=8)

# 2. HDG +90 on ArduPlane SITL's own plane.
ax = axes[1]
for name, color in (("dev", DEV), ("branch", BRANCH)):
    s = rows("sitl_hdg_%s.csv" % name)
    t0 = num(s[0], "t") + 3.0
    s = [r for r in s if num(r, "t") <= t0 + 20.0]
    ax.plot([num(r, "t") - t0 for r in s], [num(r, "ROLL") for r in s], color=color,
            linewidth=2, label=name + " ROLL")
    ax.plot([num(r, "t") - t0 for r in s], [num(r, "ILROLL") for r in s], color=color,
            linewidth=1, linestyle=":", label=name + " ILROLL (command)")
style(ax, "HDG +90 on ArduPlane 4.7.2 SITL's own plane (42 KTAS, so a 6.7 deg limit)",
      "deg")
ax.set_xlabel("s after HDG", fontsize=9, color=MUTED)
ax.legend(frameon=False, fontsize=8, ncol=2)

# 3 and 4. NAV through the 90 deg left fly-by at B, 130 and 100 kt, on one
# clock: 0 is where dev's turn starts (at the arc), so the lead shows.
for ax, tas in ((axes[2], "130.0"), (axes[3], "100.0")):
    nav = [r for r in dev if r["case"] == "nav" and r["tas"] == tas]
    t0 = num(next(r for r in nav if abs(num(r, "bank")) > 0.5), "t")
    for data, color, name, ls, dy in ((dev, DEV, "dev", "-", 8), (br, BRANCH, "branch", "-", -8),
                                      (nl, NOLEAD, "branch, no turn lead", "--", 0)):
        n = [r for r in data if r["case"] == "nav" and r["tas"] == tas
             and t0 - 10.0 <= num(r, "t") <= t0 + 90.0]
        t = [num(r, "t") - t0 for r in n]
        x = [num(r, "XTRACK") for r in n]
        ax.plot(t, x, color=color, linewidth=2, linestyle=ls, label=name)
        k = max(range(len(x)), key=lambda i: abs(x[i]))
        label_end(ax, t[k], x[k], "%+.3f nm" % x[k], color, dy)
    style(ax, "NAV, 90 deg left fly-by, stand-in with ArduPlane's law, %d kt: cross-track"
          % float(tas), "XTRACK, nm (+ right of path)")
    ax.axhline(0.0, color=MUTED, linewidth=0.8)
    ax.set_xlabel("s from the turn start at the arc (dev)", fontsize=9, color=MUTED)
    ax.legend(frameon=False, fontsize=8)

fig.savefig("rollin1.png", dpi=110, facecolor="#fcfcfb")
