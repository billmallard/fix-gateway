#!/usr/bin/env python3
"""XPDUP1 (AER-8133): which dataref each DATA slot is. Pairs every DATA row 4
and 17 with the probe's RREF reply received just before it, and reports the
signed difference for each candidate definition.

    python3 defs.py <data.pcap> <probe.jsonl> <fix-gateway src>
"""
import bisect
import json
import statistics as st
import struct
import sys

PCAP, PROBE = sys.argv[1], sys.argv[2]
from twofeeds import packets  # noqa: E402

probe = [json.loads(l) for l in open(PROBE)]
pt = [p["t"] for p in probe]
pairs = {
    "row 17 slot 0 (pitch)": (17, 0, ["theta", "true_theta"], 1.0),
    "row 17 slot 1 (roll)": (17, 1, ["phi", "true_phi"], 1.0),
    "row 4 slot 4": (4, 4, ["g_nrml", "g_axil", "g_side"], 1.0),
    "row 4 slot 5": (4, 5, ["g_nrml", "g_axil", "g_side"], 1.0),
    "row 4 slot 5 neg": (4, 5, ["g_axil"], -1.0),
    "row 4 slot 6": (4, 6, ["g_nrml", "g_axil", "g_side"], 1.0),
    "row 3 slot 3 (ktgs)": (3, 3, ["groundspeed"], 1.943844),
}
diffs = {(n, c): [] for n, (_r, _s, cs, _k) in pairs.items() for c in cs}
for t, p in packets(PCAP):
    if p[:4] != b"DATA":
        continue
    i = bisect.bisect_right(pt, t) - 1
    if i < 0:
        continue
    ref = probe[i]
    body = p[5:]
    rows = {}
    for r in range(len(body) // 36):
        rows[struct.unpack_from("<i", body, r * 36)[0]] = struct.unpack_from("<8f", body, r * 36 + 4)
    for n, (row, slot, cands, k) in pairs.items():
        if row in rows:
            for c in cands:
                if c in ref:
                    diffs[(n, c)].append(rows[row][slot] - ref[c] * k)
for (n, c), xs in diffs.items():
    if xs:
        a = sorted(abs(x) for x in xs)
        print("%-22s vs %-12s n=%4d  signed med %+.4f  |d| med %.4f p90 %.4f max %.4f"
              % (n, c, len(xs), st.median(xs), a[len(a) // 2], a[int(.9 * len(a))], a[-1]))
