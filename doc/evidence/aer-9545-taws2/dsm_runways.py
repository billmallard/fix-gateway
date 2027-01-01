#  SPDX-License-Identifier: GPL-2.0-or-later
"""The terrain pack near runways (TAWS2 step 4).

GLO-30 is a surface model: it reads tree tops and roofs, not the ground.
For every runway end whose tiles are installed, this measures:

* ``thr``: the terrain pack at the threshold (bilinear, as ``glide``
  samples it, and the highest of the four posts) minus the published
  threshold elevation;
* ``final``: along the extended centre line from 0.1 to 1.0 nm out, within
  0.05 nm either side, the highest terrain above the threshold, and, from
  0.3 to 1.0 nm out, the least clearance a 3 degree path crossing the
  threshold at 50 ft keeps over it (the path is 146 ft above the threshold
  at 0.3 nm, 368 ft at 1 nm);
* ``void``: any void post (``nan``) within 1 nm of the threshold.

    python3 dsm_runways.py --data <dir> --json out.json [--bbox s n w e]
"""

import argparse
import json
import math
import os
import sqlite3
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "src")))

from flta import PostMaxSampler  # noqa: E402

FT_PER_NM = 6076.115


def offset(lat, lon, brg, d):
    b = math.radians(brg)
    return (lat + d * math.cos(b) / 60.0,
            lon + d * math.sin(b) / (60.0 * math.cos(math.radians(lat))))


def main():
    from fixgw.plugins.glide.packs import TerrainSampler

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--json", required=True)
    ap.add_argument("--bbox", nargs=4, type=float)
    args = ap.parse_args()
    ts = TerrainSampler(override=os.path.join(args.data, "terrain/tiles"))
    ts.refresh()
    cell = PostMaxSampler(ts)
    con = sqlite3.connect("file:%s?mode=ro" % os.path.join(args.data, "navdata/current/airports.sqlite"),
                          uri=True)
    q = ("SELECT a.icao, e.end_id, e.lat, e.lon, e.elev_ft, e.true_alignment_deg, r.length_ft, r.surface "
         "FROM runway_ends e JOIN airports a ON a.site_no = e.site_no "
         "JOIN runways r ON r.site_no = e.site_no AND r.rwy_id = e.rwy_id "
         "WHERE e.lat IS NOT NULL AND e.elev_ft IS NOT NULL AND e.true_alignment_deg IS NOT NULL")
    rows = con.execute(q).fetchall()
    con.close()
    tiles = set()
    root = os.path.join(args.data, "terrain/tiles")
    for d in os.listdir(root):
        if os.path.isdir(os.path.join(root, d)):
            for f in os.listdir(os.path.join(root, d)):
                tiles.add(f[:7].upper())
    out = []
    along = np.linspace(0.1, 1.0, 37)
    across = np.array([-0.05, -0.025, 0.0, 0.025, 0.05])
    vg = np.linspace(-1.0, 1.0, 21)
    for icao, end, lat, lon, elev, align, length, surf in rows:
        if args.bbox and not (args.bbox[0] <= lat <= args.bbox[1] and args.bbox[2] <= lon <= args.bbox[3]):
            continue
        name = "%s%02d%s%03d" % ("N" if lat >= 0 else "S", abs(math.floor(lat)),
                                 "E" if lon >= 0 else "W", abs(math.floor(lon)))
        if name not in tiles:
            continue
        thr_b = float(ts(np.array([lat]), np.array([lon]))[0])
        thr_c = float(cell(np.array([lat]), np.array([lon]))[0])
        back = (align + 180.0) % 360.0
        pl, po = [], []
        for d in along:
            la, lo = offset(lat, lon, back, d)
            for x in across:
                a2, o2 = offset(la, lo, back + 90.0, x)
                pl.append(a2)
                po.append(o2)
        z = cell(np.array(pl), np.array(po)).reshape(len(along), len(across)).max(axis=1)
        path = elev + 50.0 + along * FT_PER_NM * math.tan(math.radians(3.0))
        gl, go = [], []
        for dy in vg:
            for dx in vg:
                a2, o2 = offset(lat, lon, 0.0, dy)
                a2, o2 = offset(a2, o2, 90.0, dx)
                gl.append(a2)
                go.append(o2)
        zv = ts(np.array(gl), np.array(go))
        out.append(dict(apt=icao, end=end, lat=round(lat, 5), lon=round(lon, 5), elev=elev,
                        length_ft=length, surface=surf,
                        thr_bilinear=None if math.isnan(thr_b) else round(thr_b - elev, 1),
                        thr_cellmax=None if math.isnan(thr_c) else round(thr_c - elev, 1),
                        final_max_above_thr=None if np.isnan(z).any() else round(float(z.max() - elev), 1),
                        final_min_clear_3deg=None if np.isnan(z).any() else round(float((path - z)[along >= 0.3 - 1e-9].min()), 1),
                        void_within_1nm=int(np.isnan(zv).sum())))
    with open(args.json, "w") as f:
        json.dump(out, f)
    ok = [r for r in out if r["thr_bilinear"] is not None]
    thr = np.array([r["thr_bilinear"] for r in ok])
    thc = np.array([r["thr_cellmax"] for r in ok])
    fin = np.array([r["final_min_clear_3deg"] for r in ok if r["final_min_clear_3deg"] is not None])
    print("runway ends with tiles: %d (unknown at threshold: %d)" % (len(out), len(out) - len(ok)))
    for lab, a in (("threshold, bilinear - published", thr), ("threshold, cell max - published", thc)):
        print("%s: median %.0f ft, p5 %.0f, p95 %.0f, p99 %.0f, |x|>50: %.1f %%" % (
            lab, np.median(a), np.percentile(a, 5), np.percentile(a, 95), np.percentile(a, 99),
            100.0 * np.mean(np.abs(a) > 50)))
    fmx = np.array([r["final_max_above_thr"] for r in ok if r["final_max_above_thr"] is not None])
    print("final 0.1-1.0 nm, highest surface above the threshold: median %.0f ft, p95 %.0f, p99 %.0f" % (
        np.median(fmx), np.percentile(fmx, 95), np.percentile(fmx, 99)))
    print("3 deg path, 0.3-1.0 nm out: least clearance median %.0f ft, p5 %.0f; under 150 ft: %.1f %%; "
          "under 100 ft: %.1f %%; under 0 (the surface pierces the path): %.1f %%" % (
              np.median(fin), np.percentile(fin, 5), 100.0 * np.mean(fin < 150.0),
              100.0 * np.mean(fin < 100.0), 100.0 * np.mean(fin < 0.0)))
    print("ends with a void post within 1 nm: %d" % sum(1 for r in out if r["void_within_1nm"]))


if __name__ == "__main__":
    main()
