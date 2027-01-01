#!/usr/bin/env python3
"""XPPOS1 (AER-9189): the position steps and the cross-track path, from one
run of xppos1_flight.py.

    python3 analyze.py RUN_DIR [--png OUT.png]

For each flown segment (``straight``, ``descent``, or ``record_only`` in a dry
run) it compares two position series over the same seconds:

- ``bus``: GPS1LAT/GPS1LONG as the branch's gateway published them (RPOS).
- ``f32``: the sim's latitude/longitude by RREF, float32, as row 20 and the
  shipped datarefs carried position before this change.

Each is put in metres on a local east/north plane about the segment's first
fix, a straight line is fitted to the bus track, and each series' distance
from that line is its cross-track. Reported: the smallest and median non-zero
north-south step of latitude between consecutive fixes, the largest
fix-to-fix cross-track jump, how many fix-to-fix cross-track jumps exceed
0.3 m, and the share of fixes a float32 holds exactly. Flown east or west,
latitude is mostly cross-track; the smallest gap between two different
latitude step sizes is the position's resolution (0.42 m on the float32 grid).
"""
import argparse
import json
import math
import os
import statistics
import struct
import sys

def m_per_deg(lat):
    """Metres per degree of latitude and of longitude at ``lat`` (WGS-84)."""
    p = math.radians(lat)
    mlat = 111132.954 - 559.822 * math.cos(2 * p) + 1.175 * math.cos(4 * p)
    mlon = 111412.84 * math.cos(p) - 93.5 * math.cos(3 * p)
    return mlat, mlon


def load(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def bus_fixes(rows):
    """(t, lat, lon) each time a GPS1LONG follows a GPS1LAT: one RPOS packet
    writes LAT, LONG and TALT in that order."""
    out, lat = [], None
    for r in rows:
        if r["k"] == "GPS1LAT":
            lat = (r["t"], float(r["v"]))
        elif r["k"] == "GPS1LONG" and lat is not None:
            out.append((lat[0], lat[1], float(r["v"])))
            lat = None
    return out


def f32_fixes(rows):
    return [(r["t"], float(r["lat"]), float(r["lon"])) for r in rows if "lat" in r and "lon" in r]


def segment(fixes, t0, t1):
    return [f for f in fixes if t0 <= f[0] <= t1]


def to_metres(fixes, lat0, lon0):
    mlat, mlon = m_per_deg(lat0)
    return [(t, (lon - lon0) * mlon, (lat - lat0) * mlat) for t, lat, lon in fixes]


def fit_line(pts):
    """A point and a unit direction for the least-squares line through
    (east, north) points."""
    n = len(pts)
    ex = sum(p[1] for p in pts) / n
    ny = sum(p[2] for p in pts) / n
    sxx = sum((p[1] - ex) ** 2 for p in pts)
    syy = sum((p[2] - ny) ** 2 for p in pts)
    sxy = sum((p[1] - ex) * (p[2] - ny) for p in pts)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    return (ex, ny), (math.cos(ang), math.sin(ang))


def cross_track(pts, origin, d):
    """Signed distance from the line, metres, with time."""
    return [(t, -(e - origin[0]) * d[1] + (n - origin[1]) * d[0]) for t, e, n in pts]


def on_f32_grid(fixes):
    """The share of fixes whose latitude and longitude a float32 holds
    exactly: 1.0 for a float32 path, about 0 for a double one."""
    if not fixes:
        return None
    f = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]       # noqa: E731
    return round(sum(1 for _t, la, lo in fixes if f(la) == la and f(lo) == lo) / len(fixes), 4)


def resolution(steps):
    """Smallest positive gap between distinct step sizes, metres (to 1 um)."""
    sizes = sorted(set(round(x, 6) for x in steps))
    gaps = [b - a for a, b in zip(sizes, sizes[1:]) if b - a > 0]
    return round(min(gaps), 6) if gaps else None


def stats(fixes, pts, xt):
    dlat = [abs(b[2] - a[2]) for a, b in zip(pts, pts[1:])]
    nz = sorted(x for x in dlat if x > 0)
    jumps = [abs(b[1] - a[1]) for a, b in zip(xt, xt[1:])]
    return {
        "fixes": len(pts),
        "on_float32_grid": on_f32_grid(fixes),
        "lat_steps_nonzero": len(nz),
        "lat_step_min_m": round(nz[0], 5) if nz else None,
        "lat_step_median_m": round(statistics.median(nz), 4) if nz else None,
        "lat_unchanged_fixes": sum(1 for x in dlat if x == 0),
        # The resolution: the smallest gap between two different step sizes.
        # Steps on the float32 grid come only in whole multiples of it.
        "lat_step_sizes_distinct": len(set(round(x, 6) for x in nz)),
        "lat_step_resolution_m": resolution(nz),
        "xtrack_jump_max_m": round(max(jumps), 4) if jumps else None,
        "xtrack_jumps_over_0.3m": sum(1 for j in jumps if j > 0.3),
        "xtrack_span_m": round(max(x for _t, x in xt) - min(x for _t, x in xt), 3) if xt else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--png")
    a = ap.parse_args()
    steps = load(os.path.join(a.run, "steps.jsonl"))
    bus = bus_fixes(load(os.path.join(a.run, "posbus.jsonl")))
    f32 = f32_fixes(load(os.path.join(a.run, "f32.jsonl")))
    segs = [s for s in steps if "t0" in s and "t1" in s]
    if not segs:
        print("no flown segment in steps.jsonl")
        return 1
    report, plots = {}, []
    for s in segs:
        b = segment(bus, s["t0"], s["t1"])
        f = segment(f32, s["t0"], s["t1"])
        if len(b) < 10:
            report[s["step"]] = {"error": "%d bus fixes" % len(b)}
            continue
        lat0, lon0 = b[0][1], b[0][2]
        bm, fm = to_metres(b, lat0, lon0), to_metres(f, lat0, lon0)
        origin, d = fit_line(bm)
        bx, fx = cross_track(bm, origin, d), cross_track(fm, origin, d)
        report[s["step"]] = {
            "seconds": round(s["t1"] - s["t0"], 1),
            "track_deg": round(math.degrees(math.atan2(d[0], d[1])) % 180.0, 1),
            "bus_rpos": stats(b, bm, bx),
            "f32_rref": stats(f, fm, fx),
        }
        plots.append((s["step"], bx, fx))
    print(json.dumps(report, indent=1))
    with open(os.path.join(a.run, "analysis.json"), "w") as f:
        json.dump(report, f, indent=1)
    if a.png and plots:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(len(plots), 1, figsize=(10, 3.6 * len(plots)), squeeze=False)
        for ax, (name, bx, fx) in zip(axes[:, 0], plots):
            t0 = bx[0][0]
            ax.step([t - t0 for t, _ in fx], [x for _, x in fx], where="post", color="#c0392b",
                    lw=1.0, label="float32 latitude/longitude (RREF, as row 20)")
            ax.plot([t - t0 for t, _ in bx], [x for _, x in bx], color="#1f5fa8", lw=1.4,
                    label="GPS1LAT/GPS1LONG on the bus (RPOS, double)")
            ax.set_title("%s: cross-track from the fitted line" % name)
            ax.set_xlabel("s")
            ax.set_ylabel("m")
            ax.grid(alpha=0.3)
            ax.legend(loc="upper right", fontsize=8)
        fig.tight_layout()
        fig.savefig(a.png, dpi=110)
        print("wrote", a.png)
    return 0


if __name__ == "__main__":
    sys.exit(main())
