#!/usr/bin/env python3
"""Draw one minute of X-Plane's UDP RADR feed as a map (WXSIM1, AER-7253).

    python3 render_radr.py s2_radr_points_300.json.gz <(zcat s2_truth.jsonl.gz) 300 radr_ifr_preset.png "RADR, IFR Precision preset, session 2 at 300 s"

Points are [lon, lat, base_m, tops_m, cloud_ratio, precip_ratio], as wxprobe.py
writes them. The aircraft position is the truth row nearest the minute's end.
"""
import gzip
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

pts = json.load(gzip.open(sys.argv[1]))
truth = [json.loads(l) for l in open(sys.argv[2])]
at = float(sys.argv[3])
t0 = truth[0]["t"]
ac = min(truth, key=lambda r: abs((r["t"] - t0) - at))

ramp = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
cmap = LinearSegmentedColormap.from_list("seq_blue", ramp)
import numpy as np
# bin onto the feed's own grid: rows 1 arcminute apart, 0.0202 deg along a row
lat0, lon0 = min(p[1] for p in pts), min(p[0] for p in pts)
dlat, dlon = 1 / 60.0, 0.0202
ny = int((max(p[1] for p in pts) - lat0) / dlat) + 1
nx = int((max(p[0] for p in pts) - lon0) / dlon) + 1
grid = np.full((ny, nx), np.nan)
for p in pts:
    grid[int(round((p[1] - lat0) / dlat)) % ny, int((p[0] - lon0) / dlon) % nx] = p[5]
dry = np.where(grid == 0, 1.0, np.nan)
wet = np.where(grid > 0, grid, np.nan)
ext = [lon0, lon0 + nx * dlon, lat0, lat0 + ny * dlat]

fig, ax = plt.subplots(figsize=(9, 6.4), dpi=110)
fig.patch.set_facecolor("#fcfcfb")
ax.set_facecolor("#fcfcfb")
ax.imshow(dry, origin="lower", extent=ext, cmap=LinearSegmentedColormap.from_list("d", ["#e4e3df", "#e4e3df"]),
          interpolation="nearest", aspect="auto")
sc = ax.imshow(wet, origin="lower", extent=ext, cmap=cmap, vmin=0, vmax=1.0, interpolation="nearest", aspect="auto")
ax.plot(ac["lon"], ac["lat"], marker="^", markersize=9, color="#1a1a19", linestyle="none", label="aircraft")
from matplotlib.patches import Patch
handles = [Patch(color="#e4e3df", label="precip_ratio 0"), ax.lines[0]]
ax.set_aspect(1 / 0.829)  # cos(34 deg): degrees of longitude drawn to scale
ax.set_xlabel("longitude (deg)")
ax.set_ylabel("latitude (deg)")
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
ax.set_title("%s (%d points)" % (sys.argv[5], len(pts)), fontsize=11, loc="left")
cb = fig.colorbar(sc, ax=ax, shrink=0.8)
cb.set_label("precip_ratio (RADR, top-down)")
ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, -0.09), ncol=2, frameon=False, fontsize=9)
fig.tight_layout()
fig.savefig(sys.argv[4], facecolor=fig.get_facecolor())
