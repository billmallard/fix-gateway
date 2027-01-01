#!/usr/bin/env python3
"""sequencing.py -- FPLX5 (AER-8026): from X-Plane's truth log, each change of
its active entry (primary or approach) or GPS ident, X-Plane's desired course
around it, and how long before the change the course was already on the new
leg.  A lead of about 120 s means the new leg has the same course (the search
window), not an early turn.

    python3 sequencing.py <session dir>       # holds truth.jsonl
"""
import json
import os
import sys


def adiff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def main(d):
    tr = [json.loads(line) for line in open(os.path.join(d, "truth.jsonl"))]
    prev = None
    for s in tr:
        key = (s["dest"], s["app_dest"], s["gps_id"])
        if key == prev:
            continue
        first = None
        if prev is not None:
            new = s["gps_crs_mag"]
            for x in reversed([x for x in tr if s["t"] - 120 <= x["t"] <= s["t"]]):
                if adiff(x["gps_crs_mag"], new) > 1.0:
                    break
                first = x["t"]
        print("%8.1f primary %2d approach %2d ident %-6s crs %6.1f  course on it %s" % (
            s["t"], s["dest"], s["app_dest"], s["gps_id"], s["gps_crs_mag"],
            "%.1f s before" % (s["t"] - first) if first is not None else "-"))
        prev = key


if __name__ == "__main__":
    main(sys.argv[1])
