#!/usr/bin/env python3
"""VORNAV1: the cross-track a flight flew, from X-Plane's position alone.

    python3 xtrack.py RUN [--csv OUT.csv]

The station is San Marcus (RZS) where the FAA puts it: 34.50953197 N,
119.77098813 W, elevation 3,598 ft (makerplane-data navaids pack 2613, from
NASR). No DME enters it. The cross-track is each truth position's distance
from the line through the station along the radial flown, nm, positive
right; ``along`` is nm past the station. Flat earth over the 20 nm flown.

The radial is the OBS made true with the station's declination, as X-Plane
measures it: the median, over rows 2 to 9 nm out, of the true bearing to the
FAA position less X-Plane's magnetic bearing (nav1_bearing_deg_mag). It is
not the variation at the airplane: a VOR's radials are fixed to its
declination (13.9 deg E measured at RZS, against 11.6 deg at the airplane).
"""
import argparse
import gzip
import json
import math
import os


def rows(path):
    if not os.path.exists(path) and os.path.exists(path + ".gz"):
        path += ".gz"
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
        for line in f:
            yield json.loads(line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--csv")
    ap.add_argument("--station", nargs=2, type=float, default=(34.50953197, -119.77098813))
    a = ap.parse_args()
    setup = [r for r in rows(os.path.join(a.run, "steps.jsonl")) if r["step"] == "setup"][0]
    truth = [r for r in rows(os.path.join(a.run, "truth.jsonl")) if "lat" in r and "brg" in r]
    lat0, lon0 = truth[0]["lat"], truth[0]["lon"]
    k = math.cos(math.radians(lat0))

    def xy(r):
        return ((r["lon"] - lon0) * 60.0 * k, (r["lat"] - lat0) * 60.0)   # nm east, north

    st_lat, st_lon = a.station
    sx, sy = xy({"lat": st_lat, "lon": st_lon})
    decl = []
    for r in truth:
        if 2.0 < r.get("dme", 0) < 9.0:
            x, y = xy(r)
            g = math.degrees(math.atan2(sx - x, sy - y))
            decl.append((g - r["brg"] + 180.0) % 360.0 - 180.0)
    decl = sorted(decl)[len(decl) // 2]
    crs_t = math.radians(setup["course"] + decl)
    ux, uy = math.sin(crs_t), math.cos(crs_t)
    out = []
    for r in truth:
        x, y = xy(r)
        px, py = x - sx, y - sy
        out.append({"t": r["t"], "step": r.get("step"), "along": px * ux + py * uy,
                    "xtk": px * uy - py * ux, "dme": r.get("dme"), "fromto": r.get("fromto"),
                    "roll": r.get("roll"), "trk": r.get("trk"), "psi": r.get("psi"),
                    "wind_kt": r.get("wind_kt"), "wind_dir": r.get("wind_dir")})
    track = [o for o in out if o["step"] == "track"]
    t0 = track[0]["t"]

    def peak(sel):
        xs = [abs(o["xtk"]) for o in track if sel(o)]
        return round(max(xs), 3) if xs else None
    res = {"station": [round(st_lat, 5), round(st_lon, 5)], "declination": round(decl, 2),
           "course_true": round(math.degrees(crs_t), 1),
           "captured_xtk": round(track[0]["xtk"], 3),
           "peak_inbound_after_60s_to_1nm": peak(lambda o: o["t"] - t0 >= 60 and o["along"] < -1.0),
           "peak_within_1nm_of_station": peak(lambda o: abs(o["along"]) <= 1.0),
           "peak_outbound_past_1nm": peak(lambda o: o["along"] > 1.0),
           "end": {"along": round(track[-1]["along"], 2), "xtk": round(track[-1]["xtk"], 3)},
           "wind_at_aircraft": [round(track[-1]["wind_dir"] or 0), round(track[-1]["wind_kt"] or 0, 1)]}
    print(json.dumps(res, indent=1))
    if a.csv:
        with open(a.csv, "w") as f:
            f.write("t_s,along_nm,xtk_nm,dme_nm,fromto,roll_deg,trk_true,hdg_true\n")
            for o in track:
                f.write("%.1f,%.3f,%.4f,%.2f,%d,%.1f,%.1f,%.1f\n" % (
                    o["t"] - t0, o["along"], o["xtk"], o["dme"] or 0, o["fromto"] or 0,
                    o["roll"] or 0, o["trk"] or 0, o["psi"] or 0))


if __name__ == "__main__":
    main()
