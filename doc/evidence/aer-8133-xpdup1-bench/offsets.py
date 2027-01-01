#!/usr/bin/env python3
"""XPDUP1 (AER-8133): DATA minus the nearest earlier RREF value, signed, per
10 s window, for the doubled keys. A lag would follow the rate of change; a
fixed difference in definition stays put.

    python3 offsets.py <capture.pcap> <xplane.yaml> <fix-gateway src> KEY [KEY ...]
"""
import statistics as st
import struct
import sys

import yaml

sys.path.insert(0, sys.argv[3])
from fixgw.plugins.xplane import _build_dataref_map, _build_index_map  # noqa: E402
from twofeeds import packets  # noqa: E402

cfg = yaml.safe_load(open(sys.argv[2]))["xplane"]
recv, drefs = _build_index_map(cfg["recv"]), _build_dataref_map(cfg["datarefs"])
keys = sys.argv[4:]
slot = {k: (r, s) for r, sl in recv.items() for s, k in enumerate(sl) if k in keys}
ridx = {i: e for i, e in drefs.items() if e[0] in keys}
last, rows, t0 = {}, {k: [] for k in keys}, None
prev_r = {}
for t, p in packets(sys.argv[1]):
    t0 = t0 or t
    body = p[5:]
    if p[:4] == b"RREF":
        for r in range(len(body) // 8):
            i, v = struct.unpack_from("<if", body, r * 8)
            if i in ridx:
                k = ridx[i][0]
                sc = ridx[i][2] if isinstance(ridx[i][2], float) else 1.0
                prev_r[k] = last.get(k)
                last[k] = (t, v * sc)
    elif p[:4] == b"DATA":
        for r in range(len(body) // 36):
            idx = struct.unpack_from("<i", body, r * 36)[0]
            vals = struct.unpack_from("<8f", body, r * 36 + 4)
            for k, (row, s) in slot.items():
                if row == idx and k in last and prev_r.get(k):
                    (tr, vr), (tp, vp) = last[k], prev_r[k]
                    rate = (vr - vp) / (tr - tp) if tr > tp else 0.0
                    rows[k].append((t - t0, vals[s] - vr, rate, vr, vals[s]))
for k in keys:
    print(k)
    xs = rows[k]
    for w in range(0, int(xs[-1][0]) + 1, 10):
        seg = [x for x in xs if w <= x[0] < w + 10]
        if seg:
            print("  %3d-%3ds  DATA-RREF med %+.3f (min %+.3f max %+.3f)  RREF rate med %+.3f/s  RREF %.2f DATA %.2f"
                  % (w, w + 10, st.median(x[1] for x in seg), min(x[1] for x in seg), max(x[1] for x in seg),
                     st.median(x[2] for x in seg), seg[0][3], seg[0][4]))
