"""AER-8478 (GLIDE3) sim-bench analysis: what the glide plugin predicted
against what X-Plane flew. Run on the Beelink in the session directory, after
the session (the terrain tiles are the plugin's own):

    ~/pyefis-venv/bin/python analyze.py            -> report.json, report.md

Per glide cycle (marks.jsonl, bus.csv):

1. The radial along the flown track. P0 is the first bus row after the turn
   toward KSMX with the ring valid again (GLDSTAT 0). The prediction is the
   ring at P0, interpolated between the two radials either side of the
   held true track. The flown value is the great-circle distance from P0 to
   the ARRIVAL mark, where the height above the terrain (the plugin's tiles)
   first fell to the arrival height.
2. The same radial replayed. X-Plane's glide ratio is measured over the
   straight glide as air distance (TAS x time) over height lost; the
   plugin's reach.ring is run again at P0 with that ratio and the logged
   inputs. That tells the plugin's arithmetic apart from the POH ratio it
   was given.
3. The ring through the turn: how long GLDSTAT was not 0 around the turn
   toward KSMX, how long the bank exceeded 10 deg, and the wind flags.
4. KSMX: whether it was listed at P0, its predicted arrival height, and the
   height above the field X-Plane flew at the closest approach.
"""
import csv
import json
import os
import sys

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D, "fgw-br", "src"))
import yaml  # noqa: E402
from fixgw import geo  # noqa: E402
from fixgw.plugins.glide import reach  # noqa: E402
from fixgw.plugins.glide.packs import TerrainSampler  # noqa: E402

KSMX = (34.89892, -120.45758, 261.0)
FT_PER_M = 3.28084
CFG = yaml.safe_load(open(os.path.join(D, "config", "connections", "glide.yaml")))["glide"]
VG = 88.0


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load():
    rows = list(csv.DictReader(open(os.path.join(D, "bus.csv"))))
    for r in rows:
        r["_t"] = f(r["t"])
    marks = [json.loads(line) for line in open(os.path.join(D, "marks.jsonl"))]
    return rows, marks


def ring_at(row, trk):
    """The published ring at a bus row, interpolated at a true bearing."""
    i = int(trk // 10) % 36
    j = (i + 1) % 36
    w = (trk % 10) / 10.0
    a, b = f(row["GLDRNG%d" % (i + 1)]), f(row["GLDRNG%d" % (j + 1)])
    return a * (1 - w) + b * w


def intervals(rows, pred):
    out, start = [], None
    for r in rows:
        if pred(r) and start is None:
            start = r["_t"]
        elif not pred(r) and start is not None:
            out.append((start, r["_t"]))
            start = None
    if start is not None:
        out.append((start, rows[-1]["_t"]))
    return out


def cycle_report(rows, marks, cycle, terrain):
    m = {x["mark"]: x for x in marks if x["cycle"] == cycle}
    if "turned" not in m or "ARRIVAL" not in m:
        return {"cycle": cycle, "complete": False, "marks": sorted(m)}
    trk = m["turned"]["trk"]
    t_turned, t_arr = m["turned"]["t"], m["ARRIVAL"]["t"]
    after = [r for r in rows if t_turned <= r["_t"] <= t_arr and r["GLDSTAT"] == "0"
             and not r["GLDRNG1_f"]]
    if not after:
        return {"cycle": cycle, "complete": False, "why": "no valid ring after the turn"}
    p0 = after[0]
    lat0, lon0 = f(p0["lat"]), f(p0["lon"])
    pred = ring_at(p0, trk)
    a = m["ARRIVAL"]["truth"]
    flown = geo.distance_nm(lat0, lon0, a["lat"], a["lon"])
    xtk = geo.cross_track_nm(lat0, lon0, *geo.destination_point(lat0, lon0, trk, 10.0),
                             a["lat"], a["lon"])

    # X-Plane's glide ratio over the straight glide, P0 to ARRIVAL.
    seg = [r for r in rows if p0["_t"] <= r["_t"] <= t_arr and f(r["tas_ms"])]
    air_nm = sum(f(r1["tas_ms"]) / 0.514444 * (r1["_t"] - r0["_t"]) / 3600.0
                 for r0, r1 in zip(seg, seg[1:]))
    drop_ft = (f(seg[0]["elev_m"]) - f(seg[-1]["elev_m"])) * FT_PER_M
    ld_xp = air_nm * reach.FT_PER_NM / drop_ft if drop_ft > 0 else None

    def replay(ld):
        perf = reach.Perf(glide_ratio=ld, arrival_ft=float(CFG["arrival_height_ft"]),
                          bank_deg=float(CFG["turn_bank_deg"]), vg_kt=VG)
        st = reach.State(lat=lat0, lon=lon0, track_true=f(p0["TRACK"]), talt_ft=f(p0["TALT"]),
                         dalt_ft=f(p0["DALT"]),
                         wind_from_true=(f(p0["WINDDIR"]) - f(p0["MAGVAR"])) % 360.0,
                         wind_kt=f(p0["WINDSPD"]))
        return float(reach.ring(perf, st, terrain, [trk], 0.25, 400.0)[0])

    # The ring through the turn toward KSMX.
    t_turn = m["turn"]["t"]
    win = [r for r in rows if t_turn - 5 <= r["_t"] <= t_turned + 60]
    gone = [iv for iv in intervals(win, lambda r: r["GLDSTAT"] != "0")
            if iv[1] >= t_turn and iv[0] <= t_turned + 30]
    banked = intervals(win, lambda r: abs(f(r["phi"]) or 0) > 10)

    # KSMX.
    listed = [j for j in range(1, 6) if p0.get("GLDAPT%d" % j) == "KSMX" and not p0["GLDAPT%d_f" % j]]
    ksmx = {"listed_at_p0": bool(listed)}
    if listed:
        j = listed[0]
        ksmx.update(pred_arr_ft=f(p0["GLDAPTARR%d" % j]), pred_dis_nm=f(p0["GLDAPTDIS%d" % j]),
                    pred_brg_mag=f(p0["GLDAPTBRG%d" % j]))
    seg_all = [r for r in rows if r["_t"] >= p0["_t"] and r["_t"] <= t_arr + 5]
    closest = min(seg_all, key=lambda r: geo.distance_nm(f(r["lat"]), f(r["lon"]), KSMX[0], KSMX[1]))
    ksmx.update(closest_nm=geo.distance_nm(f(closest["lat"]), f(closest["lon"]), KSMX[0], KSMX[1]),
                height_above_field_ft=f(closest["elev_m"]) * FT_PER_M - KSMX[2],
                closest_utc=closest["utc"])
    return {
        "cycle": cycle, "complete": True, "p0_utc": p0["utc"], "arrival_utc": m["ARRIVAL"]["utc"],
        "track_true": trk, "predicted_nm": pred, "flown_nm": flown, "error_nm": pred - flown,
        "error_pct": 100.0 * (pred - flown) / flown, "arrival_xtk_nm": xtk,
        "xplane_glide_ratio": ld_xp, "config_glide_ratio": float(CFG["glide_ratio"]),
        "replay_config_nm": replay(float(CFG["glide_ratio"])),
        "replay_xplane_ratio_nm": replay(ld_xp) if ld_xp else None,
        "p0": {k: f(p0[k]) for k in ("TALT", "DALT", "WINDSPD", "WINDDIR", "MAGVAR", "TRACK", "ias")},
        "turn_utc": m["turn"]["utc"], "turned_utc": m["turned"]["utc"],
        "ring_absent_s": [round(b - a, 1) for a, b in gone],
        "bank_over_10_s": [round(b - a, 1) for a, b in banked if b >= t_turn - 1],
        "ksmx": ksmx,
    }


def main():
    rows, marks = load()
    terrain = TerrainSampler()
    terrain.refresh()
    cycles = sorted({x["cycle"] for x in marks})
    out = {"rev": open(os.path.join(D, "fgw-br", "REV")).read().strip(),
           "cycles": [cycle_report(rows, marks, c, terrain) for c in cycles]}
    json.dump(out, open(os.path.join(D, "report.json"), "w"), indent=1)
    lines = ["| cycle | track | predicted nm | flown nm | error | X-Plane L/D | replay at X-Plane L/D | ring absent in the turn (s) | bank > 10 deg (s) | KSMX listed | predicted ARR | flown over field |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in out["cycles"]:
        if not c.get("complete"):
            lines.append("| %s | incomplete: %s |" % (c["cycle"], c.get("why") or c.get("marks")))
            continue
        k = c["ksmx"]
        lines.append("| %d | %03.0f | %.2f | %.2f | %+.2f nm (%+.1f %%) | %.2f | %.2f | %s | %s | %s | %s | %.0f ft at %.2f nm |" % (
            c["cycle"], c["track_true"], c["predicted_nm"], c["flown_nm"], c["error_nm"], c["error_pct"],
            c["xplane_glide_ratio"] or float("nan"), c["replay_xplane_ratio_nm"] or float("nan"),
            ", ".join(str(x) for x in c["ring_absent_s"]), ", ".join(str(x) for x in c["bank_over_10_s"]),
            "yes" if k["listed_at_p0"] else "no",
            ("%.0f ft" % k["pred_arr_ft"]) if k.get("pred_arr_ft") is not None else "-",
            k["height_above_field_ft"], k["closest_nm"]))
    open(os.path.join(D, "report.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
