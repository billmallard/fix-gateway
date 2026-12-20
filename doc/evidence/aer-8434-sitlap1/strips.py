"""SITLAP1 strips: what the pilot asked against what the airplane did, from a
session's keys.csv (session.py, 5 Hz).

    python3 strips.py <run dir> <out.png> [title]

Four panels on one time axis, each with one y scale:
  1. heading: HEAD (magnetic, measured) against HEADBUG (the bug), in HDG only;
  2. altitude: ALT against ALTSEL, the capture shaded;
  3. vertical speed: VS against VSSEL while VS is the mode;
  4. bank: ROLL against FDROLL, the inner loop's commanded bank on the FD bars.
The modes shown on the FMA (APLAT / APVERT) are labelled across the top.
"""
import csv
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MEASURED, TARGET = "#2a78d6", "#eb6834"     # categorical slots 1 and 2
INK, MUTED, GRID, SURFACE = "#1a1a19", "#6b6a63", "#e4e3dd", "#fcfcfb"

run, out = sys.argv[1], sys.argv[2]
title = sys.argv[3] if len(sys.argv) > 3 else run
rows = list(csv.DictReader(open(run + "/keys.csv")))


def f(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return float("nan")


eng = [r for r in rows if r["APENG"] == "True"]
t0 = float(eng[0]["t"]) - 10 if eng else float(rows[0]["t"])
rows = [r for r in rows if float(r["t"]) >= t0]
t = [float(r["t"]) - t0 for r in rows]

fig, axes = plt.subplots(4, 1, figsize=(11, 9.5), sharex=True, facecolor=SURFACE)
for ax in axes:
    ax.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)


def series(ax, key, label, color, mask=None, dashed=False):
    ys = [f(r, key) if (mask is None or mask(r)) else float("nan") for r in rows]
    ax.plot(t, ys, color=color, linewidth=2, linestyle=(0, (4, 2)) if dashed else "-",
            label=label)


# Heading unwrapped, so a turn through north is a line, not a jump; the bug
# is drawn at the turn of the circle nearest the heading.
head, prev = [], None
for r in rows:
    h = f(r, "HEAD")
    if prev is not None and h == h:
        h = prev + ((h - prev + 180.0) % 360.0 - 180.0)
    head.append(h)
    if h == h:
        prev = h
bug = []
for r, h in zip(rows, head):
    b = f(r, "HEADBUG")
    bug.append(h + ((b - h + 180.0) % 360.0 - 180.0) if r["APLAT"] == "HDG" and b == b else float("nan"))
axes[0].plot(t, head, color=MEASURED, linewidth=2, label="heading (HEAD, magnetic, unwrapped)")
axes[0].plot(t, bug, color=TARGET, linewidth=2, linestyle=(0, (4, 2)), label="heading bug, in HDG")
axes[0].set_ylabel("deg", color=MUTED)

series(axes[1], "ALT", "altitude (ALT)", MEASURED)
series(axes[1], "ALTSEL", "ALT SEL", TARGET, dashed=True)
cap = [r["APALTCAP"] == "True" for r in rows]
i = 0
while i < len(cap):
    if cap[i]:
        j = i
        while j < len(cap) and cap[j]:
            j += 1
        axes[1].axvspan(t[i], t[j - 1], color=GRID, alpha=0.9, linewidth=0)
        axes[1].text(t[i], 1.02, "capture", transform=axes[1].get_xaxis_transform(),
                     fontsize=8, color=MUTED)
        i = j
    i += 1
axes[1].set_ylabel("ft", color=MUTED)
alts = [f(r, "ALT") for r in rows if f(r, "ALT") == f(r, "ALT")]
axes[1].set_ylim(min(alts) - 300, max(alts) + 300)

series(axes[2], "VS", "vertical speed (VS)", MEASURED)
series(axes[2], "VSSEL", "VS box (VSSEL), in VS", TARGET,
       lambda r: r["APVERT"] == "VS" and r["APALTCAP"] != "True", dashed=True)
axes[2].set_ylabel("fpm", color=MUTED)

series(axes[3], "ROLL", "bank (ROLL)", MEASURED)
series(axes[3], "FDROLL", "FD bars' bank (FDROLL)", TARGET,
       lambda r: r["APENG"] == "True" and r["FDROLL.old"] == "0", dashed=True)
axes[3].set_ylabel("deg", color=MUTED)
axes[3].set_xlabel("seconds from 10 s before the first engage", color=MUTED)

# The FMA's modes across the top.
prev, start = None, 0.0
spans = []
for ti, r in zip(t, rows):
    m = ("%s / %s" % (r["APLAT"], r["APVERT"])) if r["APENG"] == "True" else "off"
    if m != prev:
        if prev is not None:
            spans.append((start, ti, prev))
        prev, start = m, ti
spans.append((start, t[-1], prev))
for a, b, m in spans:
    for ax in axes:
        ax.axvline(a, color=GRID, linewidth=1)
    if b - a > 8:
        axes[0].text((a + b) / 2, 1.04, m, transform=axes[0].get_xaxis_transform(),
                     ha="center", fontsize=8, color=INK)

for ax in axes:
    ax.legend(loc="best", fontsize=8, framealpha=0.9, facecolor=SURFACE, edgecolor=GRID, labelcolor=INK)
fig.suptitle(title, color=INK, fontsize=12, x=0.01, ha="left")
fig.tight_layout(rect=(0, 0, 1, 0.97))
fig.savefig(out, dpi=110, facecolor=SURFACE)
print("wrote", out)
