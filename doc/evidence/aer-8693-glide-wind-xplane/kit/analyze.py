"""AER-8693 (GLIDE-WIND, fix-gateway#638) sim-bench analysis. Run on the
Beelink in the session directory, after the session (the terrain tiles are
the plugin's own):

    ~/pyefis-venv/bin/python analyze.py            -> report.json, report.md

Per glide cycle (marks.jsonl, bus.csv), from the engine cut to ARRIVAL:

1. Was the ring there? Every interval where it was not (a GLDSTAT bit
   0x01-0x20 set, or a GLDRNG flag), and how long the bank was over 10 deg.
   GLIDE3 lost it for 33.1 s in an 82 deg turn; here it should never go.
2. Was it marked held while it should be? The time with 0x80 set, against
   the time WINDSPD was bad, and WINDHELD at each row.
3. The descending 360 deg orbit (Bill's note on fix-gateway#638): the
   height lost; the held wind on the bus against X-Plane's own wind at the
   roll-out; and how far the held-wind ring was from the live-wind ring.
   H is the last row with 0x80 set, L the first after it with 0x80 clear
   (the live wind back after WIND2's settle). The march is replayed at L's
   state twice, once with H's held wind and once with L's live wind, so
   only the wind differs. The published rings at H and at L are compared
   too; they also differ by the half second of flight between them.
4. The turn toward KSMX, as GLIDE3: the ring along the flown track at P0
   (the first valid ring after the turn) against the distance flown to
   ARRIVAL, and the replay at X-Plane's measured glide ratio.
"""
import csv
import json
import os
import sys

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D, "fgw-br", "src"))
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from fixgw import geo  # noqa: E402
from fixgw.plugins.glide import reach  # noqa: E402
from fixgw.plugins.glide.packs import TerrainSampler  # noqa: E402

FT_PER_M = 3.28084
MS_PER_KT = 0.514444
CFG = yaml.safe_load(open(os.path.join(D, "config", "connections", "glide.yaml")))["glide"]
VG = 95.0
BEARINGS = np.arange(36) * 10.0


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def stat(r):
    v = f(r["GLDSTAT"])
    return int(v) if v is not None else None


def ring_valid(r):
    s = stat(r)
    return s is not None and not s & 0x3F and not r["GLDRNG1_f"] and not r["GLDSTAT_f"]


def is_true(v):
    return (v or "").strip().lower() in ("true", "1", "1.0")


def held(r):
    s = stat(r)
    return s is not None and bool(s & 0x80)


def load():
    rows = [r for r in csv.DictReader(open(os.path.join(D, "bus.csv"))) if f(r["t"]) is not None]
    for r in rows:
        r["_t"] = f(r["t"])
    marks = [json.loads(line) for line in open(os.path.join(D, "marks.jsonl"))]
    return rows, marks


def ring_of(r):
    return [f(r["GLDRNG%d" % (i + 1)]) for i in range(36)]


def ring_at(radials, trk):
    """A ring interpolated at a true bearing."""
    i = int(trk // 10) % 36
    j = (i + 1) % 36
    w = (trk % 10) / 10.0
    return radials[i] * (1 - w) + radials[j] * w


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


def perf(ld):
    return reach.Perf(glide_ratio=ld, arrival_ft=float(CFG["arrival_height_ft"]),
                      bank_deg=float(CFG["turn_bank_deg"]), vg_kt=VG)


def state(r, wind=None):
    wspd, wdir = wind if wind else (f(r["WINDSPD"]), f(r["WINDDIR"]))
    return reach.State(lat=f(r["LAT"]), lon=f(r["LONG"]), track_true=f(r["TRACK"]),
                       talt_ft=f(r["TALT"]), dalt_ft=f(r["DALT"]),
                       wind_from_true=(wdir - f(r["MAGVAR"])) % 360.0, wind_kt=wspd)


def orbit_report(rows, m, terrain):
    if "rollout" not in m or "settled" not in m:
        return {"complete": False, "marks": sorted(m)}
    t0, t_roll, t_set = m["orbit"]["t"], m["rollout"]["t"], m["settled"]["t"]
    span = [r for r in rows if t0 <= r["_t"] <= t_set + 10]
    h = [r for r in span if held(r) and r["_t"] <= t_set + 1]
    if not h:
        return {"complete": False, "why": "0x80 never set in the orbit"}
    H = h[-1]
    after = [r for r in span if r["_t"] > H["_t"] and ring_valid(r) and not held(r)]
    if not after:
        return {"complete": False, "why": "0x80 never cleared after the orbit"}
    L = after[0]
    # The held wind from WINDHELD's own rows: glide ticks once a second, so
    # 0x80 can still be set on a row where the live wind is already back.
    hw = [r for r in span if r["_t"] <= L["_t"] and is_true(r["WINDHELD"])
          and "b" in (r["WINDSPD_f"] or "")]
    if not hw:
        return {"complete": False, "why": "WINDHELD never true in the orbit"}
    p = perf(float(CFG["glide_ratio"]))
    held_wind = (f(hw[-1]["WINDSPD"]), f(hw[-1]["WINDDIR"]))
    live_wind = (f(L["WINDSPD"]), f(L["WINDDIR"]))
    on_held = reach.ring(p, state(L, held_wind), terrain, BEARINGS, 0.25, 400.0)
    on_live = reach.ring(p, state(L, live_wind), terrain, BEARINGS, 0.25, 400.0)
    diff = on_held - on_live
    trk = m["orbit"]["trk"]
    pub = np.array(ring_of(H)) - np.array(ring_of(L))
    # Safety's criterion (AER-8701): a radial whose held-wind reach exceeds
    # its live-wind reach by more than the reach the arrival height buys
    # (arrival height x glide ratio) sends a height-lost limit to Bill.
    margin_nm = float(CFG["arrival_height_ft"]) * float(CFG["glide_ratio"]) / reach.FT_PER_NM
    over = diff - margin_nm
    # The wind WIND2 held: the last row before the orbit with 0x80 clear.
    pre = [r for r in rows if r["_t"] < t0 and ring_valid(r) and not held(r)]
    xp_bottom = (H["wspd_ms"], H["wdir"])
    in_orbit = [r for r in span if r["_t"] <= t_roll]
    return {
        "complete": True,
        "lost_ft": m["rollout"]["lost_ft"], "turned_deg": m["rollout"]["turned"],
        "orbit_s": round(t_roll - t0, 1), "rolled_to_settled_s": round(t_set - m["rolled"]["t"], 1)
        if "rolled" in m else None,
        "talt_top_ft": f(pre[-1]["TALT"]) if pre else None, "talt_bottom_ft": f(H["TALT"]),
        "held_wind_bus": {"kt": held_wind[0], "from_mag": held_wind[1]},
        "live_wind_bus_after_settle": {"kt": live_wind[0], "from_mag": live_wind[1]},
        "xplane_wind_at_rollout": {"kt": f(xp_bottom[0]) / MS_PER_KT if f(xp_bottom[0]) is not None
                                   else None, "from_true": f(xp_bottom[1])},
        "H_utc": H["utc"], "L_utc": L["utc"],
        "replay_held_minus_live_nm": {
            "max_abs": float(np.max(np.abs(diff))), "mean": float(np.mean(diff)),
            "along_entry_track": float(ring_at(on_held, trk) - ring_at(on_live, trk)),
            "max_abs_pct": float(np.max(np.abs(diff) / np.maximum(on_live, 0.01)) * 100.0),
            "worst_bearing_true": float(BEARINGS[int(np.argmax(np.abs(diff)))]),
            "per_radial": [round(float(x), 3) for x in diff],
            "max_overstatement": float(np.max(diff)),
            "max_overstatement_bearing_true": float(BEARINGS[int(np.argmax(diff))])},
        "safety_margin_nm": margin_nm,
        "radials_over_margin": [float(b) for b, x in zip(BEARINGS, over) if x > 0],
        "published_H_minus_L_nm": {"max_abs": float(np.max(np.abs(pub))),
                                   "mean": float(np.mean(pub))},
        "rings": {"held": [float(x) for x in on_held], "live": [float(x) for x in on_live],
                  "at": [f(L["LAT"]), f(L["LONG"])]},
        "ring_valid_frac_in_orbit": sum(ring_valid(r) for r in in_orbit) / max(1, len(in_orbit)),
        "held_frac_in_orbit": sum(held(r) for r in in_orbit) / max(1, len(in_orbit)),
    }


def cycle_report(rows, marks, cycle, terrain):
    m = {x["mark"]: x for x in marks if x["cycle"] == cycle}
    end = "ARRIVAL" if "ARRIVAL" in m else "guard" if "guard" in m else None
    if "cut" not in m or end is None:
        return {"cycle": cycle, "complete": False, "marks": sorted(m)}
    t_cut, t_arr = m["cut"]["t"], m[end]["t"]
    glide = [r for r in rows if t_cut + 2 <= r["_t"] <= t_arr]
    absent = [(round(a - t_cut, 1), round(b - a, 1)) for a, b in intervals(glide, lambda r: not ring_valid(r))]
    held_iv = [(round(a - t_cut, 1), round(b - a, 1)) for a, b in intervals(glide, held)]
    wind_bad = [(round(a - t_cut, 1), round(b - a, 1))
                for a, b in intervals(glide, lambda r: "b" in (r["WINDSPD_f"] or ""))]
    banked = [(round(a - t_cut, 1), round(b - a, 1))
              for a, b in intervals(glide, lambda r: abs(f(r["phi"]) or 0) > 10)]
    # Up to one glide tick (1 s) after WINDHELD goes false, 0x80 may still be
    # set: count the rows, and the longest such run.
    lag = intervals(glide, lambda r: held(r) and not is_true(r["WINDHELD"]))
    held_without_flag = sum(1 for r in glide if held(r) and not is_true(r["WINDHELD"]))
    phantom = sum(1 for r in glide if held(r) and "b" in (r["WINDSPD_f"] or "")
                  and not is_true(r["WINDHELD"]))
    out = {"cycle": cycle, "complete": True, "cut_utc": m["cut"]["utc"], "end": end,
           "arrival_utc": m[end]["utc"], "rows": len(glide),
           "ring_absent_after_cut": absent, "held_0x80": held_iv, "windspd_bad": wind_bad,
           "bank_over_10": banked, "rows_0x80_without_windheld_true": held_without_flag,
           "longest_0x80_lag_s": max([round(b - a, 1) for a, b in lag], default=0.0),
           "rows_0x80_on_a_bad_unheld_wind": phantom,
           "orbit": orbit_report(rows, m, terrain)}
    if "turned" in m and end == "ARRIVAL":
        trk = m["turned"]["trk"]
        after = [r for r in rows if m["turned"]["t"] <= r["_t"] <= t_arr and ring_valid(r)]
        if after:
            p0 = after[0]
            a = m["ARRIVAL"]["truth"]
            flown = geo.distance_nm(f(p0["lat"]), f(p0["lon"]), a["lat"], a["lon"])
            seg = [r for r in rows if p0["_t"] <= r["_t"] <= t_arr and f(r["tas_ms"])]
            air_nm = sum(f(r1["tas_ms"]) / MS_PER_KT * (r1["_t"] - r0["_t"]) / 3600.0
                         for r0, r1 in zip(seg, seg[1:]))
            drop_ft = (f(seg[0]["elev_m"]) - f(seg[-1]["elev_m"])) * FT_PER_M
            ld_xp = air_nm * reach.FT_PER_NM / drop_ft if drop_ft > 0 else None
            replay = (float(reach.ring(perf(ld_xp), state(p0), terrain, [trk], 0.25, 400.0)[0])
                      if ld_xp else None)
            out["to_field"] = {"track_true": trk, "p0_utc": p0["utc"], "p0_gldstat": stat(p0),
                               "predicted_nm": ring_at(ring_of(p0), trk), "flown_nm": flown,
                               "xplane_glide_ratio": ld_xp, "replay_xplane_ratio_nm": replay}
    return out


def main():
    rows, marks = load()
    terrain = TerrainSampler()
    terrain.refresh()
    cycles = sorted({x["cycle"] for x in marks})
    out = {"rev": open(os.path.join(D, "fgw-br", "REV")).read().strip(),
           "cycles": [cycle_report(rows, marks, c, terrain) for c in cycles]}
    json.dump(out, open(os.path.join(D, "report.json"), "w"), indent=1)
    lines = []
    for c in out["cycles"]:
        if not c.get("complete"):
            lines.append("cycle %s: incomplete: %s" % (c["cycle"], c.get("marks")))
            continue
        lines.append("cycle %d (cut %s, %s %s)" % (c["cycle"], c["cut_utc"], c["end"], c["arrival_utc"]))
        lines.append("  ring absent after the cut (s from cut, length): %s" % (c["ring_absent_after_cut"] or "never"))
        lines.append("  bank > 10 deg (s from cut, length): %s" % c["bank_over_10"])
        lines.append("  GLDSTAT 0x80 set (s from cut, length): %s" % c["held_0x80"])
        lines.append("  WINDSPD bad (s from cut, length): %s" % c["windspd_bad"])
        lines.append("  rows with 0x80 but WINDHELD not true: %d (longest %.1f s; glide ticks at 1 s); with WINDSPD bad too: %d" % (
            c["rows_0x80_without_windheld_true"], c["longest_0x80_lag_s"], c["rows_0x80_on_a_bad_unheld_wind"]))
        o = c["orbit"]
        if o.get("complete"):
            r = o["replay_held_minus_live_nm"]
            lines.append("  orbit: %.0f deg in %.0f s, %.0f ft lost (TALT %.0f -> %.0f); ring valid %.0f %%, 0x80 %.0f %% of orbit rows" % (
                o["turned_deg"], o["orbit_s"], o["lost_ft"], o["talt_top_ft"] or float("nan"),
                o["talt_bottom_ft"], 100 * o["ring_valid_frac_in_orbit"], 100 * o["held_frac_in_orbit"]))
            lines.append("  held wind %.1f kt from %.0f mag; live after settle %.1f kt from %.0f mag; X-Plane at roll-out %.1f kt from %.0f true" % (
                o["held_wind_bus"]["kt"], o["held_wind_bus"]["from_mag"],
                o["live_wind_bus_after_settle"]["kt"], o["live_wind_bus_after_settle"]["from_mag"],
                o["xplane_wind_at_rollout"]["kt"] or float("nan"), o["xplane_wind_at_rollout"]["from_true"] or float("nan")))
            lines.append("  held-wind ring minus live-wind ring at L (replay): max %.2f nm (%.1f %%) at %03.0f true, mean %+.2f nm, along the entry track %+.2f nm" % (
                r["max_abs"], r["max_abs_pct"], r["worst_bearing_true"], r["mean"], r["along_entry_track"]))
            lines.append("  largest overstatement (held > live) %+.2f nm at %03.0f true; Safety's line (arrival height x glide ratio) %.2f nm; radials over it: %s" % (
                r["max_overstatement"], r["max_overstatement_bearing_true"], o["safety_margin_nm"],
                ", ".join("%03.0f" % b for b in o["radials_over_margin"]) or "none"))
            lines.append("  per radial, held minus live, nm, 000-350 true: " + " ".join("%+.2f" % x for x in r["per_radial"]))
            lines.append("  published ring at H minus at L: max %.2f nm, mean %+.2f nm" % (
                o["published_H_minus_L_nm"]["max_abs"], o["published_H_minus_L_nm"]["mean"]))
        else:
            lines.append("  orbit: incomplete: %s" % (o.get("why") or o.get("marks")))
        t = c.get("to_field")
        if t:
            lines.append("  to the field: track %03.0f, P0 GLDSTAT %s, predicted %.2f nm, flown %.2f nm, X-Plane L/D %s, replay %s nm" % (
                t["track_true"], t["p0_gldstat"], t["predicted_nm"], t["flown_nm"],
                "%.2f" % t["xplane_glide_ratio"] if t["xplane_glide_ratio"] else "-",
                "%.2f" % t["replay_xplane_ratio_nm"] if t["replay_xplane_ratio_nm"] else "-"))
    open(os.path.join(D, "report.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
