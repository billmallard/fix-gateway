#!/usr/bin/env python3
"""A stand-in X-Plane for a dry run of the XPPOS1 kit (no sim needed).

    python3 fake_xplane.py [--port 49000] [--seconds 120]

Answers RREF subscriptions at the requested rate (the position datarefs as
float32 of a straight track north at 70 m/s, drifting east at 3 m/s, sim/time/paused 0, anything else
0), and RPOS requests with the same track in doubles, from the port each
request came from, as X-Plane 12 does ("RPOS4" header). Rate 0 cancels.
"""
import argparse
import math
import socket
import struct
import time

LAT0, LON0, ELE0 = 34.512345678901, -119.876543210987, 2438.4
V_N, V_E = 70.0, 3.0                     # m/s


def where(t):
    p = math.radians(LAT0)
    lat = LAT0 + V_N * t / (111132.954 - 559.822 * math.cos(2 * p))
    lon = LON0 + V_E * t / (111412.84 * math.cos(p))
    return lat, lon, ELE0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=49000)
    ap.add_argument("--seconds", type=float, default=120.0)
    a = ap.parse_args()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", a.port))
    s.settimeout(0.005)
    rref = {}                            # (addr, index) -> [dref, period, next]
    rpos = {}                            # addr -> [period, next]
    t0 = time.time()
    while time.time() - t0 < a.seconds:
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            data = None
        if data and data[:4] == b"RREF" and len(data) == 413:
            freq, index, dref = struct.unpack("<xxxxxii400s", data)
            dref = dref.rstrip(b"\x00").decode()
            if freq > 0:
                rref[(addr, index)] = [dref, 1.0 / freq, 0.0]
            else:
                rref.pop((addr, index), None)
        elif data and data[:5] == b"RPOS\x00":
            freq = float(data[5:].rstrip(b"\x00").decode() or 0)
            print("RPOS request from %s: %g Hz" % (addr, freq), flush=True)
            if freq > 0:
                rpos[addr] = [1.0 / freq, 0.0]
            else:
                rpos.pop(addr, None)
        now = time.time()
        t = now - t0
        lat, lon, ele = where(t)
        vals = {"sim/flightmodel/position/latitude": lat,
                "sim/flightmodel/position/longitude": lon,
                "sim/flightmodel/position/local_x": V_E * t,
                "sim/flightmodel/position/local_z": -V_N * t,
                "sim/flightmodel/position/elevation": ele}
        out = {}
        for (addr, index), sub in rref.items():
            if now >= sub[2]:
                sub[2] = now + sub[1]
                out.setdefault(addr, []).append((index, vals.get(sub[0], 0.0)))
        for addr, pairs in out.items():
            s.sendto(b"RREF," + b"".join(struct.pack("<if", i, v) for i, v in pairs), addr)
        for addr, sub in rpos.items():
            if now >= sub[0 + 1]:
                sub[1] = now + sub[0]
                s.sendto(b"RPOS4" + struct.pack("<ddd10f", lon, lat, ele, 300.0, 0.0, 2.0, 0.0,
                                                V_E, 0.0, -V_N, 0.0, 0.0, 0.0), addr)


if __name__ == "__main__":
    main()
