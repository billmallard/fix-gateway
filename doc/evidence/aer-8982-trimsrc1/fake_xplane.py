"""A stand-in X-Plane for dry runs of probe.py only: not evidence of X-Plane's
behaviour.

Answers RREF subscriptions at 10 Hz: an SR22 in cruise (airspeed, pitch and
VS) and three trim ratios. Each CMND sim/flight_controls/*_trim_*
moves its trim 0.02 toward that side, held at -1 and 1; a DREF to a trim
dataref sets it. A subscription with freq 0 is cancelled. Every other
dataref reads 0. Stdlib only.

Usage: fake_xplane.py [--port 49100] [--no-cmnd]
"""
import argparse
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49100)
ap.add_argument("--no-cmnd", action="store_true",
                help="ignore the trim commands, to dry-run the probe's DREF ramp")
a = ap.parse_args()

TRIM = {"elevator_trim": 0.1, "aileron_trim": 0.0, "rudder_trim": 0.0}
COMMANDS = {"pitch_trim_up": ("elevator_trim", 1), "pitch_trim_down": ("elevator_trim", -1),
            "aileron_trim_right": ("aileron_trim", 1), "aileron_trim_left": ("aileron_trim", -1),
            "rudder_trim_right": ("rudder_trim", 1), "rudder_trim_left": ("rudder_trim", -1)}
VALUES = {"indicated_airspeed": 110.0, "true_theta": 2.0,
          "vvi_fpm_pilot": 0.0}


def value(dref):
    name = dref.rsplit("/", 1)[1]
    return TRIM.get(name, VALUES.get(name, 0.0))


sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.05)
subs = {}           # addr -> {index: dref}
last = 0.0
while True:
    try:
        data, addr = sock.recvfrom(2048)
    except socket.timeout:
        data = None
    if data and data[:4] == b"RREF":
        _h, freq, index, path = struct.unpack("<4sxii400s", data[:413])
        dref = path.rstrip(b"\x00").decode()
        if freq == 0:
            subs.get(addr, {}).pop(index, None)
        else:
            subs.setdefault(addr, {})[index] = dref
    elif data and data[:4] == b"CMND":
        name = data[5:].rstrip(b"\x00").decode().rsplit("/", 1)[1]
        if name in COMMANDS and not a.no_cmnd:
            t, sign = COMMANDS[name]
            TRIM[t] = max(-1.0, min(1.0, TRIM[t] + 0.02 * sign))
    elif data and data[:4] == b"DREF":
        _h, v, path = struct.unpack("<4sxf500s", data[:509])
        name = path.rstrip(b"\x00").decode().rsplit("/", 1)[1]
        if name in TRIM:
            TRIM[name] = max(-1.0, min(1.0, v))
    if time.time() - last >= 0.1:
        last = time.time()
        for addr, idx in subs.items():
            if idx:
                body = b"".join(struct.pack("<If", i, value(d)) for i, d in idx.items())
                sock.sendto(b"RREF," + body, addr)
