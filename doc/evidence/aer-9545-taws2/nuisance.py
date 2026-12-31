#  SPDX-License-Identifier: GPL-2.0-or-later
"""False alarms: the TAWS2 prototype flown over normal, safe flying on real
terrain (GLO-30 tiles), generated paths and X-Plane recordings.

    python3 nuisance.py --data <dir with terrain/tiles, navdata/current,
        obstacles/current, procedures/current> [--recordings list.txt]
        [--variants base,arc,...] --json out.json

Every case here is safe flying by construction: a standard circuit, a
circling at 500 ft, a 3 degree low approach, valley flying at 1,000 ft
above the floor, a level-off 500 ft above the terrain led by 10 % of the
vertical speed, a published approach flown to its minimum.  So every alert
counted is a nuisance, unless the case's own terrain clearance (measured on
the same terrain, along the flown path) fell under the RTC: then the
column ``flown_under_rtc`` says so and the alert is the terrain's, not the
look-ahead's.
"""

import argparse
import json
import math
import os
import sys
import time
from dataclasses import asdict, replace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "src"))

import paths as P  # noqa: E402
from flta import Engine, Obstacles, Params, PostMaxSampler, Runways  # noqa: E402

#: Each variant changes one thing from the recommended set (``Params()``).
VARIANTS = {
    "base": {},
    "none": dict(inhibit_nm=0.0),
    "landonly": dict(inhibit_phases=("landing",)),
    "inhibit05": dict(inhibit_nm=0.5),
    "taper2": dict(rtc_taper_nm=2.0),
    "arc": dict(turn_paths="arc"),
    "narrow": dict(half_width0_nm=0.02, half_width_slope=0.03),
    "wide": dict(half_width0_nm=0.1, half_width_slope=0.1),
    "c45": dict(caution_s=45.0),
    "bilinear": dict(sampling="bilinear"),
    "climb5": dict(climb_credit_s=5.0),
}


def terrain_reader(data, bilinear=False):
    from fixgw.plugins.glide.packs import TerrainSampler

    ts = TerrainSampler(override=os.path.join(data, "terrain/tiles"))
    ts.refresh()
    return PostMaxSampler(ts, bilinear=bilinear)


# --------------------------------------------------------------------------
# cases


def rw(data, ident, end):
    return P.runway_end(os.path.join(data, "navdata/current/airports.sqlite"), ident, end)


def build_cases(data, bil):
    """(name, kind, track) for every generated case."""
    cases = []
    db = os.path.join(data, "navdata/current/airports.sqlite")
    proc = os.path.join(data, "procedures/current/procedures.sqlite")

    def add(name, kind, wps, gs, h0, **kw):
        tr = P.fly(wps, gs, h0, **kw)
        cases.append((name, kind, tr))

    # traffic patterns: both sides, each runway end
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
            print("no runway end", ap, end, file=sys.stderr)
            continue
        for side in ("left", "right"):
            wps, h0 = P.pattern(r, side=side)
            add("pattern %s %s %s" % (ap, end, side), "pattern", wps, 90.0, h0,
                trk0=r["align"], lat0=wps[0]["lat"], lon0=wps[0]["lon"])
    # circling in the visual segment: 500 ft and 300 ft above the field
    for ap, end in (("KBDL", "15"), ("KMRY", "28L"), ("KEGE", "25"), ("KSBA", "25"), ("KGKT", "28")):
        r = P.runway_end(db, ap, end)
        for hgt in (500.0, 300.0):
            wps, _ = P.pattern(r, side="left", tpa_agl=hgt, width_nm=0.6, ext_nm=0.3, final_nm=0.6)
            # enter the circle at the circling height, abeam on the downwind
            wps = wps[3:]
            add("circling %s %s %d ft" % (ap, end, hgt), "circling", wps, 100.0, r["elev"] + hgt,
                trk0=(r["align"] + 180.0) % 360.0)
    # low approaches (3 and 4 degrees) to short and mountain strips
    for ap, end in (("3U2", "35"), ("3U2", "17"), ("I92", "16"), ("I92", "34"), ("TN20", "07"),
                    ("TN20", "25"), ("CO47", "21"), ("KGKT", "28"), ("KSZP", "22"), ("KEGE", "25")):
        try:
            r = P.runway_end(db, ap, end)
        except KeyError:
            print("no runway end", ap, end, file=sys.stderr)
            continue
        for ang in (3.0, 4.0):
            wps, h0 = P.straight_in(r, start_nm=4.0, angle_deg=ang)
            add("low approach %s %s %.0f deg" % (ap, end, ang), "low approach", wps, 80.0, h0,
                trk0=r["align"])
    # valley flying at 1,000 and 500 ft above the floor
    valleys = [("Eagle River W of KEGE", (39.6425, -106.950), (39.6440, -107.120)),
               ("Johnson Creek N of 3U2", (44.9200, -115.485), (44.9950, -115.690)),
               ("Middle Fork Salmon at 2U8", (44.7230, -115.002), (44.8100, -114.823)),
               ("Gatlinburg to Pigeon Forge", (35.7080, -83.515), (35.8000, -83.560)),
               ("Santa Ynez valley W", (34.6030, -120.000), (34.6450, -120.200))]
    for name, a, b in valleys:
        for agl in (1000.0, 500.0):
            wps = P.valley(bil, a, b, agl)
            if len(wps) < 4:
                continue
            add("valley %s %d ft" % (name, agl), "valley", wps, 100.0, wps[0]["alt"])
    # late but safe level-offs, 500 ft above the highest terrain on the route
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
                wps = [P.wp(lats[0], lons[0], start, "step"),
                       P.wp(lats[-1], lons[-1], lvl, "step", vs)]
                add("level-off %s %d fpm %d kt" % (name, vs, gs), "level-off", wps, gs, start, trk0=brg)
    # published approaches flown to their minimum (TSO-C151c App. 2 para. 5.1)
    procs = [("KBDL", "R15", "BREEN", "RW15", 1040.0, "RNAV (GPS) RWY 15, LNAV MDA 1040"),
             ("KMRY", "L28L", "RODNE", "RW28L", 1860.0, "LOC RWY 28L, MDA 1860"),
             ("KEGE", "X25", "WASHI", "CIPKU", 8330.0, "LDA RWY 25, MDA 8330"),
             ("KEGE", "RNV-D", "AWACC", "NEPRY", 9220.0, "RNAV (GPS)-D, circling MDA 9220")]
    for ap, ident, faf, mapfix, mda, label in procs:
        pts = P.procedure(proc, ap, ident, mda, map_ident=mapfix)
        if pts and pts[0]["alt"] is None:
            pts[0]["alt"] = next(p["alt"] for p in pts if p["alt"])
        for run, (dmda) in (("MDA", 0.0), ("MDA-50", -50.0)):
            for fte_nm, fte_ft in ((0.0, (0.0, 0.0)), (0.3, (-100.0, -50.0)), (-0.3, (-100.0, -50.0))):
                wps = P.procedure_waypoints(pts, faf, mda, gs=120.0, fte_nm=fte_nm, fte_ft=fte_ft,
                                            mda_offset=dmda)
                tag = "no FTE" if not fte_nm else "FTE %+.1f nm" % fte_nm
                add("approach %s %s to %s, %s" % (ap, label, run, tag), "approach", wps, 120.0,
                    wps[0]["alt"])
    return cases


def load_recording(path):
    """A recording cut by ``extract_recordings.py``: (label, track)."""
    import csv
    import gzip

    with gzip.open(path, "rt") as f:
        label = f.readline().strip().strip("\"").lstrip("# ").strip()
        rd = csv.DictReader(f)
        tr = [(float(r["t"]), float(r["lat"]), float(r["lon"]), float(r["trk"]), float(r["gs_kt"]),
               float(r["vs_fpm"]), float(r["alt_ft"])) for r in rd]
    return label, tr


def recordings(folder):
    import glob

    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.csv.gz"))):
        label, tr = load_recording(path)
        out.append(("X-Plane %s (%s)" % (os.path.basename(path)[:-7], label), "recording", tr))
    return out


# --------------------------------------------------------------------------


def replay(track, terr, runways, params, obstacles=None, rtc_check=True):
    eng = Engine(terr, runways, params, obstacles)
    events = []
    cur = None
    unavailable = 0
    ticks = 0
    worst = []
    last_t = -1e9
    cost = []
    level_s = [0.0, 0.0, 0.0]
    prev_level = 0
    ended = dict(ring=0, other=0)       # how alerts end (Safety and Compliance R4)
    for (t, lat, lon, trk, gs, vs, h) in track:
        if t - last_t < 0.249:          # 4 Hz, whatever the log's rate
            continue
        last_t = t
        t0 = time.perf_counter()
        r = eng.update(t, lat, lon, trk, gs, vs, h)
        cost.append(time.perf_counter() - t0)
        ticks += 1
        level_s[r.level] += 0.25
        if prev_level > 0 and r.level == 0:
            ended["ring" if r.why == "inhibited near runway" else "other"] += 1
        prev_level = r.level
        if not r.available and r.why == "unknown terrain":
            unavailable += 1
        if r.level > 0:
            if cur is not None and t - cur["end"] <= 5.0:
                cur["end"] = t
                cur["max"] = max(cur["max"], r.level)
            else:
                ground = float(terr(np.array([lat]), np.array([lon]))[0])
                cur = dict(start=round(t, 2), end=t, max=r.level, phase=r.phase,
                           hat=round(h - ground, 0), h=round(h, 0), gs=round(gs), vs=round(vs),
                           t_ahead=round(r.t_caution, 1), turn=round(r.turn_dps, 1),
                           margin=round(r.min_margin_ft, 0),
                           at=(round(r.conflict_lat, 5), round(r.conflict_lon, 5)),
                           lat=round(lat, 5), lon=round(lon, 5))
                events.append(cur)
    for e in events:
        e["dur"] = round(e.pop("end") - e["start"], 2)
    return dict(ticks=ticks, unavailable=unavailable, events=events,
                caution_s=level_s[1], warning_s=level_s[2], ended=ended,
                cautions=sum(1 for e in events if e["max"] == 1),
                warnings=sum(1 for e in events if e["max"] == 2),
                cost_ms=(round(1000 * float(np.median(cost)), 2) if cost else None,
                         round(1000 * float(np.percentile(cost, 99)), 2) if cost else None))


def flown_clearance(track, terr, runways=None, half_nm=0.05, away_nm=1.0):
    """The least height above terrain the case actually flew, by the same
    terrain, outside ``away_nm`` of any runway threshold (where the case
    lands or takes off on purpose)."""
    best = math.inf
    for k in range(0, len(track), 4):
        t, lat, lon, trk, gs, vs, h = track[k]
        if runways is not None and runways.nearest(lat, lon)[1] <= away_nm:
            continue
        pts = [P.offset(lat, lon, trk + 90.0, x) for x in (-half_nm, 0.0, half_nm)]
        z = terr(np.array([p[0] for p in pts]), np.array([p[1] for p in pts]))
        if np.isnan(z).all():
            continue
        best = min(best, h - float(np.nanmax(z)))
    return None if best == math.inf else round(best, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--recordings", help="folder of extract_recordings.py output (recordings/)")
    ap.add_argument("--variants", default="base")
    ap.add_argument("--obstacles", action="store_true", help="also every variant with DOF tops folded in")
    ap.add_argument("--only", help="substring filter on case names")
    ap.add_argument("--json", required=True)
    args = ap.parse_args()
    terr = terrain_reader(args.data)
    bil = terrain_reader(args.data, bilinear=True)
    cases = build_cases(args.data, bil)
    if args.recordings:
        cases += recordings(args.recordings)
    if args.only:
        cases = [c for c in cases if args.only in c[0]]
    out = dict(params=asdict(Params()), variants={}, cases=[])
    airports = os.path.join(args.data, "navdata/current/airports.sqlite")
    obs_db = os.path.join(args.data, "obstacles/current/obstacles.sqlite")
    for name, kind, tr in cases:
        lats = [p[1] for p in tr]
        lons = [p[2] for p in tr]
        bbox = (min(lats) - 0.2, max(lats) + 0.2, min(lons) - 0.25, max(lons) + 0.25)
        rws = Runways.from_pack(airports, bbox)
        rec = dict(name=name, kind=kind, duration_s=round(tr[-1][0] - tr[0][0], 1),
                   flown_clear_ft=flown_clearance(tr, terr, rws), results={})
        obs = Obstacles.from_pack(obs_db, bbox) if args.obstacles else None
        for v in args.variants.split(","):
            params = replace(Params(), **VARIANTS[v])
            t_sampler = bil if params.sampling == "bilinear" else terr
            rec["results"][v] = replay(tr, t_sampler, rws, params)
            if obs is not None:
                rec["results"][v + "+obst"] = replay(tr, t_sampler, rws, params, obs)
        out["cases"].append(rec)
        summ = " ".join("%s:%dc/%dw" % (k, r["cautions"], r["warnings"]) for k, r in rec["results"].items())
        print("%-70s %6.0fs flown %5s ft  %s" % (name[:70], rec["duration_s"], rec["flown_clear_ft"], summ),
              flush=True)
    for v in args.variants.split(","):
        out["variants"][v] = VARIANTS[v]
    with open(args.json, "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
