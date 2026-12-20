"""AER-8478 (GLIDE3): one plan-view panel per glide cycle from rings.json and
report.json: the ring the plugin published at P0 (POH ratio), the same march
replayed at X-Plane's measured ratio, the flown track to the ARRIVAL mark,
and KSMX. North up, nm from P0.

    python3 figure.py <run dir>      -> <run dir>/glide_rings.png
"""
import json
import math
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RUN = sys.argv[1]
KSMX = (34.89892, -120.45758)
SURFACE, INK, INK2 = "#fcfcfb", "#0b0b0b", "#52514e"
PUBLISHED, REPLAYED, FLOWN = "#2a78d6", "#eb6834", "#1baf7a"   # categorical 1-3, validated


def en(p0, lat, lon):
    """East, north in nm from p0 (flat earth: fine at 10 nm)."""
    return ((lon - p0[1]) * 60.0 * math.cos(math.radians(p0[0])), (lat - p0[0]) * 60.0)


def ring_xy(radials):
    xs = [r * math.sin(math.radians(10 * i)) for i, r in enumerate(radials)]
    ys = [r * math.cos(math.radians(10 * i)) for i, r in enumerate(radials)]
    return xs + xs[:1], ys + ys[:1]


rings = json.load(open(os.path.join(RUN, "rings.json")))
rep = {c["cycle"]: c for c in json.load(open(os.path.join(RUN, "report.json")))["cycles"]}
fig, axes = plt.subplots(1, len(rings), figsize=(7.2 * len(rings), 7.2), squeeze=False,
                         facecolor=SURFACE)
for ax, ring in zip(axes[0], rings):
    c = rep[ring["cycle"]]
    p0 = ring["p0"]
    ax.set_facecolor(SURFACE)
    x, y = ring_xy(ring["published"])
    ax.plot(x, y, color=PUBLISHED, lw=2)
    ax.text(x[30] - 0.3, y[30] + 0.3, "ring published\n(POH 8.8:1)", color=INK, fontsize=10,
            ha="right")
    x, y = ring_xy(ring["replayed"])
    ax.plot(x, y, color=REPLAYED, lw=2)
    ax.text(x[13] + 0.2, y[13] - 0.6, "same march at\nX-Plane's %.2f:1" % c["xplane_glide_ratio"],
            color=INK, fontsize=10)
    tx, ty = zip(*[en(p0, la, lo) for la, lo in ring["track"]])
    ax.plot(tx, ty, color=FLOWN, lw=2)
    ax.plot(tx[-1], ty[-1], marker="o", ms=9, color=FLOWN, markeredgecolor=SURFACE, mew=2)
    ax.text(tx[-1] + 0.3, ty[-1] - 0.2, "flown to 1,000 ft above\nterrain: %.2f nm" % c["flown_nm"],
            color=INK, fontsize=10)
    kx, ky = en(p0, *KSMX)
    ax.plot(kx, ky, marker="s", ms=8, color=INK)
    ax.text(kx + 0.3, ky + 0.2, "KSMX", color=INK, fontsize=10)
    ax.plot(0, 0, marker="+", ms=12, color=INK)
    ax.text(0.3, -0.5, "P0", color=INK2, fontsize=10)
    ax.set_aspect("equal")
    ax.grid(color="#e6e5e0", lw=0.6)
    for s in ax.spines.values():
        s.set_color("#c3c2b7")
    ax.tick_params(colors=INK2, labelsize=9)
    ax.set_xlabel("nm east of P0", color=INK2)
    ax.set_ylabel("nm north of P0", color=INK2)
    ax.set_title("Cycle %d, track %03.0f true: predicted %.2f nm, replay %.2f nm, flown %.2f nm"
                 % (c["cycle"], c["track_true"], c["predicted_nm"], c["replay_xplane_ratio_nm"],
                    c["flown_nm"]), color=INK, fontsize=11, loc="left")
fig.tight_layout()
out = os.path.join(RUN, "glide_rings.png")
fig.savefig(out, dpi=110, facecolor=SURFACE)
print(out)
