#  SPDX-License-Identifier: GPL-2.0-or-later
"""Cut X-Plane truth logs from earlier sim-bench sessions down to what the
TAWS2 runs read, at 4 Hz: t, lat, lon, true track, ground speed (kt),
vertical speed (fpm), height (ft MSL, X-Plane's own).  Paused samples are
dropped.  Track and ground speed come from successive positions when the
log has none.

    python3 extract_recordings.py <truth.jsonl> <label> <out.csv.gz>
"""

import csv
import gzip
import json
import math
import sys


def main():
    src, label, dst = sys.argv[1:4]
    rows = []
    for line in open(src):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("paused"):
            continue
        try:
            t, lat, lon = float(r["t"]), float(r["lat"]), float(r["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        alt = r.get("alt_ft", r.get("alt"))
        vs = r.get("vs_fpm", r.get("vs_ind"))
        gs = r.get("gs_kt")
        if gs is None and r.get("gs_ms") is not None:
            gs = float(r["gs_ms"]) * 3600.0 / 1852.0
        if alt is None or vs is None:
            continue
        rows.append([t, lat, lon, r.get("trk"), gs, float(vs), float(alt)])
    out = []
    last = -1e9
    for i, (t, lat, lon, trk, gs, vs, alt) in enumerate(rows):
        if t - last < 0.25:
            continue
        if trk is None or gs is None:
            j = max(0, i - 5)
            if j == i:
                continue
            t0, la0, lo0 = rows[j][0], rows[j][1], rows[j][2]
            dn = (lat - la0) * 60.0
            de = (lon - lo0) * 60.0 * math.cos(math.radians(lat))
            if trk is None:
                trk = math.degrees(math.atan2(de, dn)) % 360.0
            if gs is None and t > t0:
                gs = math.hypot(dn, de) / (t - t0) * 3600.0
        last = t
        out.append((t, lat, lon, float(trk), float(gs), vs, alt))
    t0 = out[0][0]
    with gzip.open(dst, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["# " + label])
        w.writerow(["t", "lat", "lon", "trk", "gs_kt", "vs_fpm", "alt_ft"])
        for r in out:
            w.writerow(["%.2f" % (r[0] - t0), "%.6f" % r[1], "%.6f" % r[2], "%.1f" % r[3],
                        "%.1f" % r[4], "%.0f" % r[5], "%.0f" % r[6]])
    print(dst, len(out), "rows", "%.0f s" % (out[-1][0] - t0))


if __name__ == "__main__":
    main()
