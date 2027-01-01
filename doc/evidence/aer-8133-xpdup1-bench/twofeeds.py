#!/usr/bin/env python3
"""XPDUP1 (AER-8133): compare the two X-Plane feeds for one key, packet by
packet, from a capture of the gateway's xplane port (udp 49001).

    python3 twofeeds.py <capture.pcap> <xplane.yaml> <fix-gateway src> [KEY ...]

DATA rows and RREF replies land on the same socket. For each key that the
yaml maps both ways, it lists the two streams' rates and arrival gaps, and
then replays the arrival order as the plugin wrote it on dev (every DATA slot
and every RREF value written, in arrival order). That shows what the bus
carried: how often consecutive writes stepped backwards, and by how much.
Stdlib only; reads the pcap (LINUX_SLL2 or Ethernet) without dpkt.
"""
import struct
import sys

import yaml

sys.path.insert(0, sys.argv[3])
from fixgw.plugins.xplane import RREF_BASE, _build_dataref_map, _build_index_map  # noqa: E402


def packets(path):
    with open(path, "rb") as f:
        head = f.read(24)
        magic, _, _, _, _, _, link = struct.unpack("<IHHiIII", head)
        assert magic == 0xA1B2C3D4, hex(magic)
        l2 = {276: 20, 113: 16, 1: 14}[link]
        while True:
            rec = f.read(16)
            if len(rec) < 16:
                return
            sec, usec, incl, _orig = struct.unpack("<IIII", rec)
            frame = f.read(incl)
            ip = frame[l2:]
            ihl = (ip[0] & 0x0F) * 4
            yield sec + usec / 1e6, ip[ihl + 8:]


def main():
    cfg = yaml.safe_load(open(sys.argv[2]))["xplane"]
    recv = _build_index_map(cfg.get("recv", {}))
    drefs = _build_dataref_map(cfg.get("datarefs", {}))
    by_index = {i: e for i, e in drefs.items()}
    both = {}
    for row, slots in recv.items():
        for s, key in enumerate(slots):
            if key and any(e[0] == key for e in drefs.values()):
                both[key] = (row, s)
    keys = sys.argv[4:] or sorted(both)

    data, rref = {k: [] for k in keys}, {k: [] for k in keys}
    order = {k: [] for k in keys}     # (t, source, value) in arrival order
    for t, p in packets(sys.argv[1]):
        if p[:4] == b"DATA":
            body = p[5:]
            for r in range(len(body) // 36):
                idx = struct.unpack_from("<i", body, r * 36)[0]
                vals = struct.unpack_from("<8f", body, r * 36 + 4)
                for k in keys:
                    if both.get(k, (None,))[0] == idx:
                        v = vals[both[k][1]]
                        data[k].append((t, v))
                        order[k].append((t, "DATA", v))
        elif p[:4] == b"RREF":
            body = p[5:]
            for r in range(len(body) // 8):
                idx, v = struct.unpack_from("<if", body, r * 8)
                e = by_index.get(idx)
                if e and e[0] in keys:
                    scale = e[2] if isinstance(e[2], float) else 1.0
                    rref[e[0]].append((t, v * scale))
                    order[e[0]].append((t, "RREF", v * scale))

    for k in keys:
        d, r = data[k], rref[k]
        if not d or not r:
            print(k, "DATA", len(d), "RREF", len(r), "-- not both present")
            continue
        span = max(d[-1][0], r[-1][0]) - min(d[0][0], r[0][0])
        # Each DATA value against the RREF value received just before it and
        # just after it: is DATA a sample of the same signal, and how old?
        lags = []
        ri = 0
        for t, v in d:
            while ri + 1 < len(r) and r[ri + 1][0] <= t:
                ri += 1
            if ri + 1 < len(r):
                lags.append(v - r[ri][1])
        # The bus as dev wrote it: count reversals (a step against the
        # direction of the RREF-only trend over the same interval).
        seq = order[k]
        rev, worst = 0, 0.0
        for i in range(1, len(seq)):
            (t0, s0, v0), (t1, s1, v1) = seq[i - 1], seq[i]
            if s0 != s1:
                step = v1 - v0
                # trend of the RREF stream around t1
                near = [x for x in r if abs(x[0] - t1) < 0.3]
                trend = (near[-1][1] - near[0][1]) if len(near) > 1 else 0.0
                if trend and step * trend < 0:
                    rev += 1
                    worst = max(worst, abs(step))
        rref_steps = [abs(r[i][1] - r[i - 1][1]) for i in range(1, len(r))]
        mixed_steps = [abs(seq[i][2] - seq[i - 1][2]) for i in range(1, len(seq))]
        lags_abs = sorted(abs(x) for x in lags)
        p = lambda xs, q: xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")
        print("%-6s DATA %5.1f/s  RREF %5.1f/s  | DATA - prior RREF: med %.3f p90 %.3f max %.3f"
              % (k, len(d) / span, len(r) / span, p(lags_abs, .5), p(lags_abs, .9), lags_abs[-1] if lags_abs else 0))
        print("       bus step |dv| RREF only: med %.3f p90 %.3f max %.3f;"
              "  both feeds (dev): med %.3f p90 %.3f max %.3f;  reversals %d (worst %.3f)"
              % (p(sorted(rref_steps), .5), p(sorted(rref_steps), .9), max(rref_steps),
                 p(sorted(mixed_steps), .5), p(sorted(mixed_steps), .9), max(mixed_steps), rev, worst))


if __name__ == "__main__":
    main()
