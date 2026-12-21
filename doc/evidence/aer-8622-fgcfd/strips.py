"""FGCFD strips: the flight director's bars against the attitude flown to
them, and the modes they lead, from a session's keys.csv (session.py, 5 Hz).

    python3 strips.py <run dir> <out.png> [title]

Five panels on one time axis, each with one y scale:
  1. bank: ROLL against FDROLL, the bars' commanded bank, while they are fresh;
  2. pitch: PITCH against FDPITCH, the bars' commanded pitch;
  3. heading: HEAD (magnetic) against HEADBUG, in HDG;
  4. altitude: ALT against ALTSEL, the capture shaded;
  5. vertical speed: VS against VSSEL while VS is the mode.
The autopilot's engaged span is shaded on every panel: everything outside it
is flown by hand to the bars. The FMA's state is labelled across the top.
"""
import csv
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MEASURED, TARGET = "#2a78d6", "#eb6834"     # categorical slots 1 and 2
INK, MUTED, GRID, SURFACE = "#1a1a19", "#6b6a63", "#e4e3dd", "#fcfcfb"
AP_SHADE = "#ecebe6"

run, out = sys.argv[1], sys.argv[2]
title = sys.argv[3] if len(sys.argv) > 3 else run
rows = list(csv.DictReader(open(run + "/keys.csv")))


def f(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return float("nan")


on = [r for r in rows if r["FDENG"] == "True"]
t0 = float(on[0]["t"]) - 10 if on else float(rows[0]["t"])
rows = [r for r in rows if float(r["t"]) >= t0]
t = [float(r["t"]) - t0 for r in rows]

fig, axes = plt.subplots(5, 1, figsize=(11, 11.5), sharex=True, facecolor=SURFACE)
for ax in axes:
    ax.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)


def spans(pred):
    out, i = [], 0
    while i < len(rows):
        if pred(rows[i]):
            j = i
            while j < len(rows) and pred(rows[j]):
                j += 1
            out.append((t[i], t[j - 1]))
            i = j
        i += 1
    return out


for a, b in spans(lambda r: r["APENG"] == "True"):
    for ax in axes:
        ax.axvspan(a, b, color=AP_SHADE, linewidth=0)
    axes[0].text((a + b) / 2, 0.02, "autopilot engaged", transform=axes[0].get_xaxis_transform(),
                 ha="center", fontsize=8, color=MUTED)


def series(ax, key, label, color, mask=None, dashed=False):
    ys = [f(r, key) if (mask is None or mask(r)) else float("nan") for r in rows]
    ax.plot(t, ys, color=color, linewidth=2, linestyle=(0, (4, 2)) if dashed else "-",
            label=label)


def bars(r):
    return r["FDENG"] == "True" and r["FDROLL.old"] == "0" and r["FDPITCH.old"] == "0"


series(axes[0], "ROLL", "bank flown (ROLL)", MEASURED)
series(axes[0], "FDROLL", "FD bars' bank (FDROLL)", TARGET, bars, dashed=True)
axes[0].set_ylabel("bank, deg", color=MUTED)
series(axes[1], "PITCH", "pitch flown (PITCH)", MEASURED)
series(axes[1], "FDPITCH", "FD bars' pitch (FDPITCH)", TARGET, bars, dashed=True)
axes[1].set_ylabel("pitch, deg", color=MUTED)

# Heading unwrapped, the bug drawn at the turn of the circle nearest it.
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
axes[2].plot(t, head, color=MEASURED, linewidth=2, label="heading (HEAD, magnetic, unwrapped)")
axes[2].plot(t, bug, color=TARGET, linewidth=2, linestyle=(0, (4, 2)), label="heading bug, in HDG")
axes[2].set_ylabel("heading, deg", color=MUTED)

series(axes[3], "ALT", "altitude (ALT)", MEASURED)
series(axes[3], "ALTSEL", "ALT SEL", TARGET, dashed=True)
for a, b in spans(lambda r: r["APALTCAP"] == "True"):
    axes[3].axvspan(a, b, color=GRID, alpha=0.9, linewidth=0)
    axes[3].text(a, 1.02, "capture", transform=axes[3].get_xaxis_transform(), fontsize=8, color=MUTED)
alts = [f(r, "ALT") for r in rows if f(r, "ALT") == f(r, "ALT")]
axes[3].set_ylim(min(alts) - 200, max(alts) + 200)
axes[3].set_ylabel("altitude, ft", color=MUTED)

series(axes[4], "VS", "vertical speed (VS)", MEASURED)
series(axes[4], "VSSEL", "VS box (VSSEL), in VS", TARGET,
       lambda r: r["APVERT"] == "VS" and r["APALTCAP"] != "True", dashed=True)
axes[4].set_ylabel("vertical speed, fpm", color=MUTED)
axes[4].set_xlabel("seconds from 10 s before FD on", color=MUTED)

prev, start, marks = None, 0.0, []
for ti, r in zip(t, rows):
    who = "AP" if r["APENG"] == "True" else ("FD" if r["FDENG"] == "True" else "")
    m = ("%s %s / %s" % (who, r["APLAT"], r["APVERT"])) if who else "off"
    if m != prev:
        if prev is not None:
            marks.append((start, ti, prev))
        prev, start = m, ti
marks.append((start, t[-1], prev))
for a, b, m in marks:
    for ax in axes:
        ax.axvline(a, color=GRID, linewidth=1)
    if b - a > 12:
        axes[0].text((a + b) / 2, 1.04, m, transform=axes[0].get_xaxis_transform(),
                     ha="center", fontsize=8, color=INK)

for ax in axes:
    ax.legend(loc="upper left", fontsize=8, framealpha=0.9, facecolor=SURFACE, edgecolor=GRID,
              labelcolor=INK)
fig.suptitle(title, color=INK, fontsize=12, x=0.01, ha="left")
fig.tight_layout(rect=(0, 0, 1, 0.97))
fig.savefig(out, dpi=110, facecolor=SURFACE)
print("wrote", out)
