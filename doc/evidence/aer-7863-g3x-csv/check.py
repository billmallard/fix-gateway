#!/usr/bin/env python3
"""For each G3X CSV: rows, time span, the columns with values and the engine
columns left blank, then what g3xtools' log reader makes of it.
Usage: check.py G3XTOOLS_DIR CSV..."""
import csv
import pathlib
import sys

sys.path.insert(0, sys.argv[1])
import g3xlog  # noqa: E402  (g3xtools, Apache-2.0)

REF = pathlib.Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "g3x" / "g3x_touch_header.csv"

for path in map(pathlib.Path, sys.argv[2:]):
    lines = path.read_text().splitlines()
    names = next(csv.reader([lines[1]]))
    keys = next(csv.reader([lines[2]]))
    rows = list(csv.reader(lines[3:]))
    ref_names, ref_keys = list(csv.reader(REF.read_text().splitlines()))
    print("== %s" % path.name)
    print("rows %d, %s %s to %s %s (UTC offset %s)" % (len(rows), rows[0][0], rows[0][1], rows[-1][0], rows[-1][1],
                                                     rows[0][3]))
    print("columns %d; first 71 display names equal the reference: %s; short keys: %s" % (
        len(names), names[:71] == ref_names[:71], keys[:71] == ref_keys[:71]))
    print("every row has %d cells: %s" % (len(names), all(len(r) == len(names) for r in rows)))
    filled = [k or names[i] for i, k in enumerate(keys) if i > 3 and any(r[i] for r in rows)]
    print("columns with a value in some row: %s" % ", ".join(filled))
    blank_engine = [keys[i] for i in range(71, len(keys)) if not any(r[i] for r in rows)]
    print("engine columns blank in every row: %s" % (", ".join(blank_engine) or "none"))
    zeros = [keys[i] for i in range(71, len(keys)) if any(r[i] in ("0", "0.0", "32") for r in rows)]
    print("engine columns with a 0 or 32 (0 C) anywhere: %s" % (", ".join(zeros) or "none"))
    try:
        meta = g3xlog._parse_log_metadata(path)
        print("g3xtools metadata: accepted (product=%s, aircraft_ident=%s)" % (meta["product"], meta["aircraft_ident"]))
    except ValueError as e:
        print("g3xtools metadata: REFUSED: %s" % e)
    try:
        oilp, gs = g3xlog._analyze_log_data(path)
        print("g3xtools data: accepted, max E1 OilP %s, max GndSpd %s, classified %s" % (
            oilp, gs, g3xlog._classify_flight_type(oilp, gs)))
    except ValueError as e:
        print("g3xtools data: REFUSED: %s" % str(e).replace(str(path), path.name))
    print()
