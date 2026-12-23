"""SITLNAV1 strips: the engine's path against the ground track, and the
cross-track through each turn, from a session's keys.csv and route.json
(session.py), and X-Plane's own truth.jsonl when there is one.

    python3 strips.py <run dir> <out prefix> [title]

Writes <out prefix>_map.png and <out prefix>_strips.png.

The map: every plan the glass committed (the first dashed, the last solid,
with their fixes), and the airplane's ground track coloured by the lateral
mode the FMA showed. With truth.jsonl, the track is X-Plane's own position;
otherwise the EFIS's LAT/LONG. The capture, the edit, the direct-to and the
loss of NAV are marked where they happened.

The strips, on one time axis:
  1. cross-track: XTRACK, the engine's (from the leg, or the turn's arc),
     each turn's peak labelled;
  2. track: TRACK against the desired track (GPSCRS made true with MAGVAR)
     and the course over ground NAV sent the inner loop (ILLAT);
  3. bank: ROLL against FDROLL, the inner loop's commanded bank.
The modes shown on the FMA (APLAT, and APLATARM when armed) across the top.
"""
import csv
import json
import math
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MEASURED, TARGET, THIRD = "#2a78d6", "#eb6834", "#1f9e74"   # categorical slots 1-3
INK, MUTED, GRID, SURFACE = "#1a1a19", "#6b6a63", "#e4e3dd", "#fcfcfb"
MODE_COLOR = {"GPS": THIRD, "HDG": MEASURED, "ROL": MUTED, "LVL": MUTED}

run, prefix = sys.argv[1], sys.argv[2]
title = sys.argv[3] if len(sys.argv) > 3 else run
rows = list(csv.DictReader(open(os.path.join(run, "keys.csv"))))
plans = [json.loads(x) for x in open(os.path.join(run, "route.json"))]
summary = json.load(open(os.path.join(run, "summary.json")))
truth_path = os.path.join(run, "truth.jsonl")
truth = []
if os.path.exists(truth_path):
    for line in open(truth_path):
        try:
            truth.append(json.loads(line))
        except ValueError:
            pass


def f(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError, KeyError):
        return float("nan")


def style(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)


eng = [r for r in rows if r["APENG"] == "True"]
t0 = float(eng[0]["t"]) - 10 if eng else float(rows[0]["t"])
rows = [r for r in rows if float(r["t"]) >= t0]
t = [float(r["t"]) - t0 for r in rows]

# ------------------------------------------------------------------ map ----
lat0 = plans[0]["slots"][0][1]
lon0 = plans[0]["slots"][0][2]
kx = 60.0 * math.cos(math.radians(lat0))


def xy(lat, lon):
    """nm east and north of the first plan's first fix."""
    return (lon - lon0) * kx, (lat - lat0) * 60.0


fig, ax = plt.subplots(figsize=(9, 9), facecolor=SURFACE)
style(ax)
for k, plan in enumerate(plans):
    pts = [xy(s[1], s[2]) for s in plan["slots"]]
    last = k == len(plans) - 1
    ax.plot([p[0] for p in pts], [p[1] for p in pts], color=INK if last else MUTED,
            linewidth=1.2, linestyle="-" if last else (0, (5, 3)), zorder=2,
            label="the plan as committed at %.0f s%s" % (plan["t"] - t0, " (final)" if last else ""))
    for s, p in zip(plan["slots"], pts):
        ax.plot(*p, marker="^", color=INK if last else MUTED, markersize=7, zorder=3)
        ax.annotate(s[0], p, textcoords="offset points", xytext=(6, 6), fontsize=10,
                    color=INK if last else MUTED)

if truth:
    tr = [(xy(p["lat"], p["lon"])) for p in truth if "lat" in p]
    ax.plot([p[0] for p in tr], [p[1] for p in tr], color=TARGET, linewidth=1, zorder=4,
            label="X-Plane's own ground track (truth.jsonl)")
# The EFIS's position, by the FMA's lateral mode.
seg, prev = [], None
for r in rows:
    la, lo = f(r, "LAT"), f(r, "LONG")
    if la != la or la == 0.0:
        continue
    m = r["APLAT"] if r["APENG"] == "True" else "off"
    if m != prev and seg:
        ax.plot([p[0] for p in seg], [p[1] for p in seg], color=MODE_COLOR.get(prev, MUTED),
                linewidth=3, alpha=0.75, zorder=5, solid_capstyle="round")
        seg = seg[-1:]
    seg.append(xy(la, lo))
    prev = m
if seg:
    ax.plot([p[0] for p in seg], [p[1] for p in seg], color=MODE_COLOR.get(prev, MUTED),
            linewidth=3, alpha=0.75, zorder=5)
for m, c in (("GPS", THIRD), ("HDG", MEASURED), ("ROL", MUTED)):
    ax.plot([], [], color=c, linewidth=3, label="EFIS position, FMA lateral mode %s" % m)


def at(tsec):
    """The EFIS position at session time tsec (seconds from session start)."""
    best = min(rows, key=lambda r: abs(float(r["t"]) - tsec))
    return xy(f(best, "LAT"), f(best, "LONG"))


for e in summary.get("events", []):
    p = at(e["t"])
    ax.plot(*p, marker="o", color=INK, markersize=6, zorder=6)
    ax.annotate(e["name"], p, textcoords="offset points", xytext=(8, -14), fontsize=9, color=INK)
lost = next((s for s in summary["steps"] if s["name"].startswith("past the last")), None)
if lost:
    p = at(lost["t"])
    ax.plot(*p, marker="o", color=INK, markersize=6, zorder=6)
    ax.annotate("NAV lost: ROL", p, textcoords="offset points", xytext=(8, -14), fontsize=9, color=INK)
ax.set_aspect("equal")
ax.set_xlabel("nm east", color=MUTED)
ax.set_ylabel("nm north", color=MUTED)
ax.legend(loc="best", fontsize=8, framealpha=0.9, facecolor=SURFACE, edgecolor=GRID, labelcolor=INK)
ax.set_title(title, color=INK, fontsize=11, loc="left")
fig.tight_layout()
fig.savefig(prefix + "_map.png", dpi=110, facecolor=SURFACE)
print("wrote", prefix + "_map.png")

# --------------------------------------------------------------- strips ----
fig, axes = plt.subplots(3, 1, figsize=(11, 8.5), sharex=True, facecolor=SURFACE)
for a in axes:
    style(a)


def gps(r):
    return r["APENG"] == "True" and r["APLAT"] == "GPS"


xt = [f(r, "XTRACK") if gps(r) else float("nan") for r in rows]
axes[0].plot(t, xt, color=MEASURED, linewidth=2, label="cross-track (XTRACK), in GPS, nm right of path")
axes[0].axhline(0.0, color=MUTED, linewidth=1)
axes[0].set_ylabel("nm", color=MUTED)
for turn in summary.get("turns", []):
    axes[0].text(0.01, 0.95 - 0.09 * summary["turns"].index(turn),
                 "turn at %s (%s): peak %.3f nm" % (turn["fix"], turn["turn"], turn["worst_xtk_nm"]),
                 transform=axes[0].transAxes, fontsize=9, color=INK, va="top")


def unwrap(vals):
    out, prev = [], None
    for v in vals:
        if prev is not None and v == v:
            v = prev + ((v - prev + 180.0) % 360.0 - 180.0)
        out.append(v)
        if v == v:
            prev = v
    return out


trk = unwrap([f(r, "TRACK") for r in rows])
dtk, sent = [], []
for r, tr in zip(rows, trk):
    c, var = f(r, "GPSCRS"), f(r, "MAGVAR")
    d = (c - var) % 360.0 if gps(r) and c == c and var == var else float("nan")
    dtk.append(tr + ((d - tr + 180.0) % 360.0 - 180.0) if d == d else float("nan"))
    words = (r.get("ILLAT") or "").split()
    s = float(words[1]) if gps(r) and len(words) == 3 and words[0] == "TRK" else float("nan")
    sent.append(tr + ((s - tr + 180.0) % 360.0 - 180.0) if s == s else float("nan"))
axes[1].plot(t, trk, color=MEASURED, linewidth=2, label="track (TRACK, true, unwrapped)")
axes[1].plot(t, dtk, color=TARGET, linewidth=2, linestyle=(0, (4, 2)),
             label="desired track (GPSCRS made true), in GPS")
axes[1].plot(t, sent, color=THIRD, linewidth=1.5, label="course over ground sent (ILLAT TRK), in GPS")
axes[1].set_ylabel("deg", color=MUTED)

axes[2].plot(t, [f(r, "ROLL") for r in rows], color=MEASURED, linewidth=2, label="bank (ROLL)")
axes[2].plot(t, [f(r, "FDROLL") if r["APENG"] == "True" and r["FDROLL.old"] == "0" else float("nan")
                 for r in rows], color=TARGET, linewidth=2, linestyle=(0, (4, 2)),
             label="FD bars' bank (FDROLL)")
axes[2].set_ylabel("deg", color=MUTED)
axes[2].set_xlabel("seconds from 10 s before the first engage", color=MUTED)

for e in summary.get("events", []) + ([lost] if lost else []):
    x = e["t"] - t0
    for a in axes:
        a.axvline(x, color=INK, linewidth=0.8, linestyle=(0, (2, 2)))
    axes[2].text(x, 0.02, " " + ("NAV lost" if e is lost else e["name"]),
                 transform=axes[2].get_xaxis_transform(), fontsize=8, color=INK, rotation=90, va="bottom")

prev, start, spans = None, 0.0, []
for ti, r in zip(t, rows):
    if r["APENG"] != "True":
        m = "off"
    else:
        m = r["APLAT"] + (" (%s armed)" % r["APLATARM"] if r["APLATARM"] else "")
    if m != prev:
        if prev is not None:
            spans.append((start, ti, prev))
        prev, start = m, ti
spans.append((start, t[-1], prev))
for a0, b0, m in spans:
    for a in axes:
        a.axvline(a0, color=GRID, linewidth=1)
    if b0 - a0 > 15:
        axes[0].text((a0 + b0) / 2, 1.04, m, transform=axes[0].get_xaxis_transform(),
                     ha="center", fontsize=8, color=INK)
for a in axes:
    a.legend(loc="lower right", fontsize=8, framealpha=0.9, facecolor=SURFACE, edgecolor=GRID,
             labelcolor=INK)
fig.suptitle(title, color=INK, fontsize=12, x=0.01, ha="left")
fig.tight_layout(rect=(0, 0, 1, 0.97))
fig.savefig(prefix + "_strips.png", dpi=110, facecolor=SURFACE)
print("wrote", prefix + "_strips.png")
