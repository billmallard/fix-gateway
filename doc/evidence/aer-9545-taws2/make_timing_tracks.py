#  SPDX-License-Identifier: GPL-2.0-or-later
"""Cut the tracks ``timing.py`` replays from the false-alarm cases: a
mountain circuit (turning, two paths searched), canyon flying, a published
approach, a fast level-off, and a fast X-Plane recording over mountains.

    python3 make_timing_tracks.py --data <dir>
"""

import argparse
import csv
import gzip
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nuisance as N  # noqa: E402

#: case: (from s, to s), the busiest two minutes of each
PICK = {"pattern KEGE 25 left": (100.0, 220.0),
        "valley Middle Fork Salmon at 2U8 1000 ft": (0.0, 120.0),
        "approach KMRY LOC RWY 28L, MDA 1860 to MDA, no FTE": (600.0, 720.0),
        "level-off Colorado W of KEGE 2000 fpm 150 kt": (0.0, 120.0),
        "X-Plane sba_xp1": (0.0, 120.0)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    args = ap.parse_args()
    bil = N.terrain_reader(args.data, bilinear=True)
    cases = {c[0]: c[2] for c in N.build_cases(args.data, bil)}
    for c in N.recordings(os.path.join(HERE, "recordings")):
        if "sba_xp1" in c[0]:
            cases["X-Plane sba_xp1"] = [p for p in c[2] if p[0] <= 600.0]
    with gzip.open(os.path.join(HERE, "timing_tracks.csv.gz"), "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case", "t", "lat", "lon", "trk", "gs_kt", "vs_fpm", "alt_ft"])
        for name, (t0, t1) in PICK.items():
            last = -1e9
            for (t, lat, lon, trk, gs, vs, h) in cases[name]:
                if t - last < 0.249 or not t0 <= t <= t1:
                    continue
                last = t
                w.writerow([name, "%.2f" % t, "%.6f" % lat, "%.6f" % lon, "%.2f" % trk, "%.1f" % gs,
                            "%.0f" % vs, "%.1f" % h])
            print(name, "%.0f s" % last)


if __name__ == "__main__":
    main()
