"""A stand-in X-Plane for dry runs of this kit only: not evidence of X-Plane's
behaviour.

A transponder at 1200 in ALT (3), flight ID N123AB, working.  A DREF sets the
code, the mode, a flight_id element or rel_xpndr.  The IDENT command lights
transponder_id for 18 s.  The reply light blinks (0.3 s on, 0.7 s off) while
the mode replies (ON, ALT, GND, TA, TA/RA) and the transponder works.  Every
other dataref reads 0.  Stdlib only.  Usage: fake_xplane.py [--port 49050]
"""
import argparse
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49050)
a = ap.parse_args()

R = "sim/cockpit2/radios/"
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.02)
subs = {}
val = {R + "actuators/transponder_code": 1200.0,
       R + "actuators/transponder_mode": 3.0,
       "sim/operation/failures/rel_xpndr": 0.0}
for i, c in enumerate(b"N123AB\0\0"):
    val[R + "actuators/flight_id[%d]" % i] = float(c)
ident_until = 0.0


def value(dref, now):
    if dref == R + "indicators/transponder_id":
        return 1.0 if now < ident_until else 0.0
    if dref == "sim/cockpit/radios/transponder_light":
        replies = val[R + "actuators/transponder_mode"] in (2.0, 3.0, 5.0, 6.0, 7.0)
        working = val["sim/operation/failures/rel_xpndr"] != 6.0
        return 1.0 if replies and working and (now % 1.0) < 0.3 else 0.0
    return val.get(dref, 0.0)


last = 0.0
while True:
    try:
        data, addr = sock.recvfrom(2048)
    except socket.timeout:
        data = None
    now = time.time()
    if data and data[:4] == b"RREF":
        _h, freq, index, path = struct.unpack("<4sxii400s", data[:413])
        dref = path.rstrip(b"\x00").decode()
        if freq == 0:
            subs.get(addr, {}).pop(index, None)
        else:
            subs.setdefault(addr, {})[index] = dref
    elif data and data[:4] == b"DREF":
        _h, v, path = struct.unpack("<4sxf500s", data[:509])
        dref = path.rstrip(b"\x00").decode()
        val[dref] = v
        print("DREF", dref, v, flush=True)
    elif data and data[:5] == b"CMND\x00":
        cmd = data[5:].rstrip(b"\x00").decode()
        if cmd == "sim/transponder/transponder_ident":
            ident_until = now + 18.0
        print("CMND", cmd, flush=True)
    if now - last >= 0.05:
        last = now
        for addr, refs in subs.items():
            body = b""
            for index, dref in refs.items():
                body += struct.pack("<If", index, float(value(dref, now)))
            for i in range(0, len(body), 800):
                sock.sendto(b"RREF," + body[i:i + 800], addr)
