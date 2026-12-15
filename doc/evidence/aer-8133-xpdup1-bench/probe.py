#!/usr/bin/env python3
"""XPDUP1 (AER-8133): a read-only RREF client of its own, on an ephemeral
port, that logs the candidate definitions of pitch, roll and the g loads side
by side, for comparing with DATA rows 4 and 17 captured at the same time.
It subscribes nothing the gateway does not already read, writes nothing to
the sim, and cancels its subscriptions when it stops.

    python3 probe.py <out.jsonl> <seconds> [xplane host]
"""
import json
import socket
import struct
import sys
import time

OUT, SECS = sys.argv[1], float(sys.argv[2])
HOST = sys.argv[3] if len(sys.argv) > 3 else "10.110.10.167"
DREFS = [
    "sim/flightmodel/position/theta",
    "sim/flightmodel/position/phi",
    "sim/flightmodel/position/true_theta",
    "sim/flightmodel/position/true_phi",
    "sim/flightmodel/forces/g_nrml",
    "sim/flightmodel/forces/g_axil",
    "sim/flightmodel/forces/g_side",
    "sim/flightmodel/position/groundspeed",
]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("0.0.0.0", 0))
s.settimeout(0.5)


def sub(freq):
    for i, d in enumerate(DREFS):
        s.sendto(struct.pack("<4sxii400s", b"RREF", freq, 7000 + i, d.encode()),
                 (HOST, 49000))


out = open(OUT, "a")
sub(20)
end = time.time() + SECS
last_sub = time.time()
try:
    while time.time() < end:
        if time.time() - last_sub > 5:
            sub(20)
            last_sub = time.time()
        try:
            data, _ = s.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        row = {"t": round(time.time(), 4)}
        body = data[5:]
        for r in range(len(body) // 8):
            i, v = struct.unpack_from("<if", body, r * 8)
            if 7000 <= i < 7000 + len(DREFS):
                row[DREFS[i - 7000].rsplit("/", 1)[1]] = v
        out.write(json.dumps(row) + "\n")
        out.flush()
finally:
    sub(0)
