"""Dry runs only: a stand-in X-Plane that answers RREF subscriptions and takes
DREF writes, so capture.py can be rehearsed with no sim. The altimeter reads
true altitude plus (baro - 29.92) * 1000 ft; every other dataref reads 0.

Usage: fake_xplane.py [--port 49077] [--s 300]
"""
import argparse
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49077)
ap.add_argument("--s", type=float, default=300)
a = ap.parse_args()
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", a.port))
s.settimeout(0.05)
subs = {}   # (addr, idx) -> (dataref, hz)
val = {"sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot": 30.02,
       "sim/flightmodel/position/elevation": 7400 / 3.28084}
t0, last = time.time(), 0.0
while time.time() - t0 < a.s:
    try:
        d, addr = s.recvfrom(2048)
        if d[:4] == b"RREF":
            hz, idx = struct.unpack("<ii", d[5:13])
            name = d[13:413].split(b"\0")[0].decode()
            if hz:
                subs[(addr, idx)] = name
            else:
                subs.pop((addr, idx), None)
        elif d[:4] == b"DREF":
            v = struct.unpack("<f", d[5:9])[0]
            name = d[9:509].split(b"\0")[0].decode()
            val[name] = v
            print("DREF", name, v, flush=True)
    except socket.timeout:
        pass
    if time.time() - last >= 0.1:
        last = time.time()
        baro = val["sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"]
        val["sim/cockpit2/gauges/indicators/altitude_ft_pilot"] = (
            val["sim/flightmodel/position/elevation"] * 3.28084 + (baro - 29.92) * 1000)
        by_addr = {}
        for (addr, idx), name in subs.items():
            by_addr.setdefault(addr, []).append(struct.pack("<if", idx, val.get(name, 0.0)))
        for addr, parts in by_addr.items():
            for i in range(0, len(parts), 100):
                s.sendto(b"RREF," + b"".join(parts[i:i + 100]), addr)
