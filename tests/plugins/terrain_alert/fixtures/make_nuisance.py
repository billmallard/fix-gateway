#  SPDX-License-Identifier: GPL-2.0-or-later
"""Build ``nuisance.npz``: the TAWS2 spike's circuits, circling, level-offs
and published approaches, with the terrain and runway ends each one's
search can reach, for the TERR4 nuisance replay (``test_nuisance.py``).

    PYTHONPATH=src python3 tests/plugins/terrain_alert/fixtures/make_nuisance.py \\
        --data <data root with terrain/tiles, navdata/current/airports.sqlite,
                procedures/current/procedures.sqlite> [--out nuisance.npz]

The cases are the spike's (``doc/evidence/aer-9545-taws2/nuisance.py``
``build_cases``, flown by its ``paths.py``), made at AIRAC cycle 2613 with
the Beelink's data root, copied to the agent workspace.  Each case keeps its
4 Hz track as the spike replayed it (position, true track, ground speed,
vertical speed, height), the usable runway ends round it as the shared
``RunwayEndReader`` reads them, and the spike's own alert counts under its
recommended set (``results/nuisance.json``, ``base``), which the replay
must hold.

Terrain: only the 64 by 64 post blocks of the GLO-30 tiles that some
search can touch (every point within the caution look-ahead plus the widest
sweep, plus a margin, of any track point).  A block the search reaches but
the file lacks reads void, so a replay that strays outside the fixture says
"unknown terrain", never clear.  GLO-30 is Copernicus DEM GLO-30, (c) DLR
e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018, provided
under COPERNICUS by the European Union and ESA; redistributable with this
attribution (makerplane-data ``docs/LICENSE-AUDIT.md``).  Runway ends are
FAA NASR, a US Government work.
"""

import argparse
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
SPIKE = os.path.join(REPO, "doc", "evidence", "aer-9545-taws2")
sys.path.insert(0, SPIKE)
sys.path.insert(0, os.path.join(REPO, "src"))

import paths as P  # noqa: E402

from fixgw.pack_readers import RunwayEndReader, TerrainSampler, tile_name  # noqa: E402

BLOCK = 64
KINDS = ("pattern", "circling", "level-off", "approach")
REACH_S = 60.0          # the caution look-ahead
SWEEP_NM = 0.5          # the widest half-width
MARGIN_NM = 0.05
GRID_NM = 0.2


def build_cases(data, bil):
    """The spike's ``build_cases`` for the four kinds the replay holds."""
    db = os.path.join(data, "navdata/current/airports.sqlite")
    proc = os.path.join(data, "procedures/current/procedures.sqlite")
    cases = []

    def add(name, kind, wps, gs, h0, **kw):
        cases.append((name, kind, P.fly(wps, gs, h0, **kw)))

    pats = [("KBDL", "15"), ("KBDL", "33"), ("KBDL", "06"), ("KBDL", "24"),
            ("KMRY", "28L"), ("KMRY", "10R"), ("KEGE", "25"), ("KEGE", "07"),
            ("KSBA", "25"), ("KSBA", "07"), ("KGKT", "10"), ("KGKT", "28"),
            ("KSZP", "22"), ("KSZP", "04"), ("3U2", "35"), ("3U2", "17"),
            ("I92", "16"), ("I92", "34"), ("TN20", "07"), ("TN20", "25"),
            ("CO47", "03"), ("CO47", "21")]
    for ap, end in pats:
        try:
            r = P.runway_end(db, ap, end)
        except KeyError:
            continue
        for side in ("left", "right"):
            wps, h0 = P.pattern(r, side=side)
            add("pattern %s %s %s" % (ap, end, side), "pattern", wps, 90.0, h0,
                trk0=r["align"], lat0=wps[0]["lat"], lon0=wps[0]["lon"])
    for ap, end in (("KBDL", "15"), ("KMRY", "28L"), ("KEGE", "25"), ("KSBA", "25"), ("KGKT", "28")):
        r = P.runway_end(db, ap, end)
        for hgt in (500.0, 300.0):
            wps, _ = P.pattern(r, side="left", tpa_agl=hgt, width_nm=0.6, ext_nm=0.3, final_nm=0.6)
            add("circling %s %s %d ft" % (ap, end, hgt), "circling", wps[3:], 100.0, r["elev"] + hgt,
                trk0=(r["align"] + 180.0) % 360.0)
    los = [("Colorado W of KEGE", 39.75, -106.55, 250.0), ("Smokies N of KGKT", 35.65, -83.45, 330.0),
           ("Connecticut N of KBDL", 42.05, -72.75, 180.0), ("Santa Ynez range", 34.55, -119.70, 280.0),
           ("Idaho near 3U2", 44.80, -115.60, 40.0)]
    for name, la, lo, brg in los:
        route = [P.offset(la, lo, brg, d) for d in np.linspace(0.0, 12.0, 97)]
        lats, lons = zip(*route)
        z = []
        for a, b in route:
            ring = [P.offset(a, b, brg + 90.0, x) for x in (-0.5, -0.25, 0.0, 0.25, 0.5)]
            z.append(float(np.nanmax(bil(np.array([q[0] for q in ring]), np.array([q[1] for q in ring])))))
        top = max(z)
        for vs in (2000.0, 1000.0):
            for gs in (100.0, 150.0):
                lvl = top + 500.0
                start = lvl + 1500.0
                wps = [P.wp(lats[0], lons[0], start, "step"), P.wp(lats[-1], lons[-1], lvl, "step", vs)]
                add("level-off %s %d fpm %d kt" % (name, vs, gs), "level-off", wps, gs, start, trk0=brg)
    procs = [("KBDL", "R15", "BREEN", "RW15", 1040.0, "RNAV (GPS) RWY 15, LNAV MDA 1040"),
             ("KMRY", "L28L", "RODNE", "RW28L", 1860.0, "LOC RWY 28L, MDA 1860"),
             ("KEGE", "X25", "WASHI", "CIPKU", 8330.0, "LDA RWY 25, MDA 8330"),
             ("KEGE", "RNV-D", "AWACC", "NEPRY", 9220.0, "RNAV (GPS)-D, circling MDA 9220")]
    for ap, ident, faf, mapfix, mda, label in procs:
        pts = P.procedure(proc, ap, ident, mda, map_ident=mapfix)
        if pts and pts[0]["alt"] is None:
            pts[0]["alt"] = next(p["alt"] for p in pts if p["alt"])
        for run, dmda in (("MDA", 0.0), ("MDA-50", -50.0)):
            for fte_nm, fte_ft in ((0.0, (0.0, 0.0)), (0.3, (-100.0, -50.0)), (-0.3, (-100.0, -50.0))):
                wps = P.procedure_waypoints(pts, faf, mda, gs=120.0, fte_nm=fte_nm, fte_ft=fte_ft,
                                            mda_offset=dmda)
                tag = "no FTE" if not fte_nm else "FTE %+.1f nm" % fte_nm
                add("approach %s %s to %s, %s" % (ap, label, run, tag), "approach", wps, 120.0,
                    wps[0]["alt"])
    return cases


def at_4hz(track):
    """The ticks the spike's replay took: one per 0.249 s or more."""
    out, last = [], -1e9
    for row in track:
        if row[0] - last >= 0.249:
            out.append(row)
            last = row[0]
    return np.array(out, dtype=float)


def blocks_reached(tr):
    """(tile lat, tile lon, block row, block col) of every post some search
    can read: within the caution look-ahead plus that distance's sweep of
    a track point, plus ``MARGIN_NM``, and the posts beside it."""
    keys = set()
    last = None
    for row in tr:
        lat, lon, gs = row[1], row[2], row[4]
        coslat = math.cos(math.radians(lat))
        if last is not None and math.hypot((lat - last[0]) * 60.0,
                                           (lon - last[1]) * 60.0 * coslat) < 0.1:
            continue
        last = (lat, lon)
        d = gs / 3600.0 * REACH_S
        reach = d + min(SWEEP_NM, 0.05 + 0.05 * d) + MARGIN_NM
        g = np.arange(-reach, reach + 1e-9, GRID_NM)
        de, dn = np.meshgrid(g, g)
        inside = np.hypot(de, dn) <= reach + GRID_NM
        a = lat + dn[inside] / 60.0
        b = lon + de[inside] / (60.0 * coslat)
        tlat, tlon = np.floor(a).astype(int), np.floor(b).astype(int)
        r = ((tlat + 1.0 - a) * 3600).astype(int)
        c = ((b - tlon) * 3600).astype(int)
        for dr in (0, 1):
            for dc in (0, 1):
                for k in zip(tlat, tlon, (r + dr) // BLOCK, (c + dc) // BLOCK):
                    keys.add(tuple(int(x) for x in k))
    return keys


def pack_track(tr):
    """A 4 Hz track as integers, differenced along the track: time in ms,
    position in 1e-8 deg, track in 1e-4 deg, ground speed in 1e-3 kt,
    vertical speed in 1e-2 fpm, height in 1e-3 ft.  Finer than any input
    the engine reads."""
    scale = np.array([1e3, 1e8, 1e8, 1e4, 1e3, 1e2, 1e3])
    q = np.round(tr * scale).astype(np.int64)
    return np.diff(q, axis=0, prepend=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=os.path.join(HERE, "nuisance.npz"))
    args = ap.parse_args()
    ts = TerrainSampler(override=os.path.join(args.data, "terrain/tiles"))
    ts.refresh()
    rw = RunwayEndReader(override=os.path.join(args.data, "navdata/current/airports.sqlite"))
    rw.refresh()
    assert rw.ready, rw.why
    spike = json.load(open(os.path.join(SPIKE, "results", "nuisance.json")))
    cases = build_cases(args.data, ts)
    names, kinds, counts, tracks, rwys = [], [], [], [], []
    blocks = set()
    for name, kind, track in cases:
        tr = at_4hz(track)
        b = spike[name]["results"]["base"]
        lats, lons = tr[:, 1], tr[:, 2]
        box = (lats.min() - 0.2, lats.max() + 0.2, lons.min() - 0.25, lons.max() + 0.25)
        sel = np.flatnonzero((rw.lats >= box[0]) & (rw.lats <= box[1])
                             & (rw.lons >= box[2]) & (rw.lons <= box[3]))
        names.append(name)
        kinds.append(kind)
        counts.append((b["cautions"], b["warnings"], b["ended"]["ring"], b["ended"]["other"], b["ticks"]))
        tracks.append(tr)
        rwys.append((rw.lats[sel], rw.lons[sel], rw.elev_ft[sel], rw.far_elev_ft[sel],
                     [rw.labels[i] for i in sel]))
        blocks |= blocks_reached(tr)
        print("%-70s %5d ticks, %3d runway ends" % (name, len(tr), len(sel)), flush=True)
    keys = sorted(blocks)
    data = np.zeros((len(keys), BLOCK, BLOCK), dtype=np.int16)
    for k, (tlat, tlon, br, bc) in enumerate(keys):
        tile = ts._tile(tile_name(tlat, tlon))
        if tile is None:
            data[k] = -32768
            continue
        piece = np.asarray(tile[br * BLOCK:(br + 1) * BLOCK, bc * BLOCK:(bc + 1) * BLOCK])
        data[k, :piece.shape[0], :piece.shape[1]] = piece
    out = dict(names=np.array(names), kinds=np.array(kinds), counts=np.array(counts, dtype=int),
               block_keys=np.array(keys, dtype=np.int32),
               # Rows and columns differenced: smooth terrain compresses to a
               # tenth of its raw size.
               block_data=np.diff(data, axis=2, prepend=0).astype(np.int16))
    for i, (tr, (la, lo, el, far, lab)) in enumerate(zip(tracks, rwys)):
        out["track%d" % i] = pack_track(tr)
        out["rwy%d" % i] = np.stack([la, lo, el, far]) if len(la) else np.zeros((4, 0))
        out["rwylab%d" % i] = np.array(lab if lab else [""])
    np.savez_compressed(args.out, **out)
    print("%d cases, %d blocks, %.1f MB" % (len(names), len(keys), os.path.getsize(args.out) / 1e6))


if __name__ == "__main__":
    main()
