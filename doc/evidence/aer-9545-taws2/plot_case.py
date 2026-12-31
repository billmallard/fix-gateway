#  SPDX-License-Identifier: GPL-2.0-or-later
"""Draw one case: terrain (shaded, contoured), the flown path coloured by
the alert level, each event's predicted conflict point, and the height
profile against the terrain under the path.

    python3 plot_case.py --data <dir> --case "<name substring>" --out x.png
        [--variant base] [--recordings list.txt]
"""

import argparse
import os
import sys
from dataclasses import replace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nuisance as N  # noqa: E402
from flta import Engine, Params, Runways  # noqa: E402


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--variant", default="base")
    ap.add_argument("--recordings")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    terr = N.terrain_reader(args.data)
    bil = N.terrain_reader(args.data, bilinear=True)
    cases = [c for c in N.build_cases(args.data, bil) if args.case in c[0]]
    if args.recordings and not cases:
        cases = [c for c in N.recordings(args.recordings) if args.case in c[0]]
    name, kind, tr = cases[0]
    tr = np.array(tr)
    lats, lons = tr[:, 1], tr[:, 2]
    pad = 0.03
    la0, la1, lo0, lo1 = lats.min() - pad, lats.max() + pad, lons.min() - pad * 1.3, lons.max() + pad * 1.3
    bbox = (la0 - 0.2, la1 + 0.2, lo0 - 0.25, lo1 + 0.25)
    rws = Runways.from_pack(os.path.join(args.data, "navdata/current/airports.sqlite"), bbox)
    params = replace(Params(), **N.VARIANTS[args.variant])
    eng = Engine(bil if params.sampling == "bilinear" else terr, rws, params)
    lv, conf, last = [], [], -1e9
    keep = []
    for row in tr:
        t, lat, lon, trk, gs, vs, h = row
        if t - last < 0.249:
            continue
        last = t
        r = eng.update(t, lat, lon, trk, gs, vs, h)
        keep.append(row)
        lv.append(r.level)
        if r.level and not np.isnan(r.conflict_lat):
            conf.append((r.conflict_lat, r.conflict_lon, r.level))
    keep = np.array(keep)
    lv = np.array(lv)
    ny, nx = 260, 320
    gy = np.linspace(la0, la1, ny)
    gx = np.linspace(lo0, lo1, nx)
    GX, GY = np.meshgrid(gx, gy)
    Z = bil(GY.ravel(), GX.ravel()).reshape(GY.shape)
    fig = plt.figure(figsize=(12, 9))
    ax = fig.add_axes([0.06, 0.36, 0.9, 0.6])
    asp = 1.0 / np.cos(np.radians(0.5 * (la0 + la1)))
    ax.imshow(Z, extent=(lo0, lo1, la0, la1), origin="lower", cmap="gist_earth", aspect=asp, alpha=0.9)
    cs = ax.contour(GX, GY, Z, levels=12, colors="k", linewidths=0.3)
    ax.clabel(cs, fontsize=6, fmt="%d")
    col = np.array(["#1f77b4", "#ff9f00", "#d62728"])
    ax.scatter(keep[:, 2], keep[:, 1], c=col[lv], s=3)
    if conf:
        c = np.array(conf)
        ax.scatter(c[:, 1], c[:, 0], c=col[c[:, 2].astype(int)], marker="x", s=10, linewidths=0.6)
    near = (rws.lat > la0) & (rws.lat < la1) & (rws.lon > lo0) & (rws.lon < lo1)
    ax.plot(rws.lon[near], rws.lat[near], "w^", ms=4)
    ax.set_title("%s  (%s): blue none, amber caution, red warning; x = predicted conflict" % (name, args.variant),
                 fontsize=9)
    ax2 = fig.add_axes([0.06, 0.05, 0.9, 0.25])
    ground = terr(keep[:, 1], keep[:, 2])
    ax2.plot(keep[:, 0], ground, "k-", lw=0.8, label="terrain under the aircraft (cell max)")
    ax2.scatter(keep[:, 0], keep[:, 6], c=col[lv], s=3, label="aircraft height")
    ax2.set_xlabel("s")
    ax2.set_ylabel("ft MSL")
    ax2.legend(fontsize=7, loc="upper right")
    fig.savefig(args.out, dpi=110)


if __name__ == "__main__":
    main()
