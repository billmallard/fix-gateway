"""AER-8478 (GLIDE3): the whole ring at each cycle's P0, as published and as
replayed at X-Plane's measured glide ratio, plus the flown track, for the
figure. Run on the Beelink after analyze.py (it reads report.json):

    ~/pyefis-venv/bin/python ringdump.py        -> rings.json
"""
import csv
import json
import os

import analyze
from fixgw.plugins.glide import reach
from fixgw.plugins.glide.packs import TerrainSampler

D = os.path.dirname(os.path.abspath(__file__))


def main():
    rep = json.load(open(os.path.join(D, "report.json")))
    rows = list(csv.DictReader(open(os.path.join(D, "bus.csv"))))
    marks = [json.loads(line) for line in open(os.path.join(D, "marks.jsonl"))]
    terrain = TerrainSampler()
    terrain.refresh()
    out = []
    for c in rep["cycles"]:
        if not c.get("complete"):
            continue
        p0 = next(r for r in rows if r["utc"] == c["p0_utc"] and r["GLDSTAT"] == "0")
        f = analyze.f
        st = reach.State(lat=f(p0["lat"]), lon=f(p0["lon"]), track_true=f(p0["TRACK"]),
                         talt_ft=f(p0["TALT"]), dalt_ft=f(p0["DALT"]),
                         wind_from_true=(f(p0["WINDDIR"]) - f(p0["MAGVAR"])) % 360.0,
                         wind_kt=f(p0["WINDSPD"]))
        perf = reach.Perf(glide_ratio=c["xplane_glide_ratio"],
                          arrival_ft=float(analyze.CFG["arrival_height_ft"]),
                          bank_deg=float(analyze.CFG["turn_bank_deg"]), vg_kt=analyze.VG)
        bearings = [10.0 * i for i in range(36)]
        replay = reach.ring(perf, st, terrain, bearings, 0.25, 400.0)
        t0 = f(p0["t"])
        t_arr = next(m["t"] for m in marks if m["cycle"] == c["cycle"] and m["mark"] == "ARRIVAL")
        track = [(f(r["lat"]), f(r["lon"])) for r in rows
                 if f(r["t"]) is not None and t0 <= f(r["t"]) <= t_arr + 1 and r["lat"]]
        out.append({"cycle": c["cycle"], "p0": [st.lat, st.lon],
                    "published": [f(p0["GLDRNG%d" % (i + 1)]) for i in range(36)],
                    "replayed": [float(x) for x in replay],
                    "track": track, "arrival": [c["arrival_utc"]],
                    "track_true": c["track_true"]})
    json.dump(out, open(os.path.join(D, "rings.json"), "w"))
    print("cycles", [o["cycle"] for o in out])


if __name__ == "__main__":
    main()
