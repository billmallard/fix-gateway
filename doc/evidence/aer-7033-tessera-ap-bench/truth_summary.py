"""X-Plane's own record of a sim-bench session (truth.jsonl, 5 Hz): one line per
change of the autopilot's lateral mode, altitude mode, servos or GPS waypoint,
and one every 15 s.  hmode: 0 off, 1 HDG, 2 NAV; alt_status: 0 off, 1 armed,
2 captured.

    python3 truth_summary.py <truth.jsonl> [until_s]
"""
import json
import sys

until = float(sys.argv[2]) if len(sys.argv) > 2 else 1e9
prev, lastp = None, -99.0
for line in open(sys.argv[1]):
    r = json.loads(line)
    if r["t"] > until:
        break
    key = (r["hmode"], r["alt_status"], r["gps_id"], r["servos"])
    if key != prev or r["t"] - lastp >= 15:
        print("%6.1f hmode=%s alt_status=%s servos=%s gps=%s crs=%.0f xtk=%+.3f "
              "hdg=%.0f alt=%.0f vs=%d" % (
                  r["t"], r["hmode"], r["alt_status"], r["servos"], r["gps_id"],
                  r["gps_crs_mag"], r["gps_xtk_nm"], r["hdg_mag"], r["alt_ft"],
                  r["vs_fpm"]))
        prev, lastp = key, r["t"]
