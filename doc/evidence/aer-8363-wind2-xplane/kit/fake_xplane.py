"""A stand-in X-Plane for dry runs of this kit only: not evidence of X-Plane's
behaviour.

Flies 084 true at 150 KTAS, wings level, for 60 s; rolls into a 25 deg
right turn to 145; then flies 145. MAGVAR -11.7 (mag = true + var). The wind
at the aircraft is calm until a DREF writes the region wind layers, then
follows layer 0 (FROM, true, m/s). Ground speed and track come from TAS,
heading and that wind, so the triangle closes on the written wind. g_side
reads a 0.1 g slip from 200 s to 230 s. Every other dataref reads 0.
Stdlib only. Usage: fake_xplane.py [--port 49100]
"""
import argparse
import math
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49100)
a = ap.parse_args()

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.05)
subs = {}
wind = [0.0, 0.0]  # from deg true, m/s
T0 = time.time()
VAR = -11.7
TAS_MS = 150 * 0.514444


def state(t):
    if t < 60:
        psi, phi = 84.0, 0.0
    else:
        psi = min(145.0, 84.0 + 3.0 * (t - 60))
        phi = 25.0 if psi < 145.0 else 0.0
    w_to = math.radians(wind[0] + 180)
    vn = TAS_MS * math.cos(math.radians(psi)) + wind[1] * math.cos(w_to)
    ve = TAS_MS * math.sin(math.radians(psi)) + wind[1] * math.sin(w_to)
    return {
        "psi": psi, "mag_psi": (psi + VAR) % 360, "true_phi": phi, "phi": phi,
        "true_airspeed": TAS_MS, "groundspeed": math.hypot(vn, ve),
        "hpath": math.degrees(math.atan2(ve, vn)) % 360, "magnetic_variation": VAR,
        "indicated_airspeed": 135.0, "altitude_ft_pilot": 7000.0, "latitude": 34.3,
        "longitude": -119.6, "g_side": 0.1 if 200 <= t < 230 else 0.0,
        "wind_now_direction_degt": wind[0], "wind_now_speed_msc": wind[1],
    }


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
    elif data and data[:4] == b"DREF":
        _h, value, path = struct.unpack("<4sxf500s", data[:509])
        dref = path.rstrip(b"\x00").decode()
        if dref == "sim/weather/region/wind_direction_degt[0]":
            wind[0] = value
        elif dref == "sim/weather/region/wind_speed_msc[0]":
            wind[1] = value
        elif dref == "sim/weather/region/weather_preset":
            wind[:] = [0.0, 0.0]
        print("DREF", dref, value, flush=True)
    if time.time() - last >= 0.1:
        last = time.time()
        s = state(last - T0)
        for addr, refs in subs.items():
            body = b""
            for index, dref in refs.items():
                body += struct.pack("<If", index, float(s.get(dref.rsplit("/", 1)[-1], 0.0)))
            for i in range(0, len(body), 800):
                sock.sendto(b"RREF," + body[i:i + 800], addr)
