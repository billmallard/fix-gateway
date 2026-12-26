#!/usr/bin/env python3
"""A stand-in X-Plane for the PROV3 dry run: applies DREF writes to its
datarefs and streams each RREF subscription's current value (10 Hz) to the
subscriber.  Plumbing only: it says nothing about what X-Plane does.

    python fake_xp.py --port 49130
"""
import argparse
import socket
import struct
import time

p = argparse.ArgumentParser()
p.add_argument("--port", type=int, default=49130)
a = p.parse_args()
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.1)
values, subs = {}, {}            # dref -> value; (addr, index) -> dref
last = 0.0
while True:
    try:
        data, addr = sock.recvfrom(1024)
    except socket.timeout:
        data = None
    if data and data[:4] == b"DREF" and len(data) == 509:
        v, d = struct.unpack("<xxxxxf500s", data)
        d = d.rstrip(b"\x00").decode()
        values[d] = v
        print("%.2f DREF %s %s %s" % (time.time(), addr[1], d, v), flush=True)
    elif data and data[:4] == b"RREF" and len(data) == 413:
        freq, idx, d = struct.unpack("<xxxxxii400s", data)
        d = d.rstrip(b"\x00").decode()
        if freq > 0:
            subs[(addr, idx)] = d
        else:
            subs.pop((addr, idx), None)
    if time.monotonic() - last >= 0.1:
        last = time.monotonic()
        for (addr, idx), d in list(subs.items()):
            sock.sendto(b"RREF," + struct.pack("<if", idx, values.get(d, 0.0)), addr)
