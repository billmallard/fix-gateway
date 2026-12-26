"""XPSYNC1 rehearsal (AER-8975): a stand-in X-Plane for drive.py --dry. Stdlib
only. It answers RREF to each sender, takes DREF to any dataref it models and
the heading knob's CMNDs, and flies a point at --kt (150) from 6 nm east of RZS straight over it,
westbound, once --go exists.
Its VOR needle and TO/FROM are computed the way X-Plane documents them, a
needle full scale at 10 degrees, as hdef_dot (2.5 dots full scale). Every DREF
and CMND is logged to --log (jsonl).

    python3 fake_xplane.py SECONDS --port 49100 --log xp_in.jsonl
"""
import argparse
import json
import math
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("seconds", type=float)
ap.add_argument("--port", type=int, default=49100)
ap.add_argument("--log", default="xp_in.jsonl")
ap.add_argument("--kt", type=float, default=150.0)
ap.add_argument("--go", default="", help="the point holds until this file exists (the pause)")
a = ap.parse_args()

RZS = (34 + 30 / 60 + 34.32 / 3600, -(119 + 46 / 60 + 15.56 / 3600), 14.0)
NM_DEG = 1.0 / 60.0
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", a.port))
s.settimeout(0.05)
log = open(a.log, "w", buffering=1)
t0 = time.time()

V = {
    "sim/cockpit2/radios/actuators/nav1_obs_deg_mag_pilot": 241.0,
    "sim/cockpit2/radios/actuators/nav2_obs_deg_mag_pilot": 0.0,
    "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot": 191.0,
    "sim/cockpit2/autopilot/altitude_dial_ft": 8000.0,
    "sim/cockpit2/autopilot/vvi_dial_fpm": 0.0,
    "sim/cockpit2/autopilot/airspeed_dial_kts": 0.0,
    "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot": 29.92,
    "sim/cockpit2/autopilot/servos_on": 0.0,
    "sim/cockpit2/autopilot/flight_director_mode": 0.0,
    "sim/cockpit2/radios/actuators/nav1_frequency_hz": 11375.0,
    "sim/cockpit2/radios/actuators/nav2_frequency_hz": 11375.0,
    "sim/cockpit2/radios/actuators/nav1_standby_frequency_hz": 11000.0,
    "sim/cockpit2/radios/actuators/nav2_standby_frequency_hz": 11000.0,
    "sim/flightmodel/position/elevation": 2438.4,
    "sim/flightmodel/position/mag_psi": 256.0,
    "sim/flightmodel/position/indicated_airspeed": 110.0,
}


GO_T = [None]


def position(t):
    """6 nm east of RZS until --go exists, then westbound along the parallel
    at a.kt."""
    import os
    if GO_T[0] is None:
        if not a.go or os.path.exists(a.go):
            GO_T[0] = t
        return RZS[0], RZS[1] + 6.0 * NM_DEG / math.cos(math.radians(RZS[0]))
    nm = 6.0 - a.kt * (t - GO_T[0]) / 3600.0
    return RZS[0], RZS[1] + nm * NM_DEG / math.cos(math.radians(RZS[0]))


def bearing(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def adiff(p, q):
    return (p - q + 540.0) % 360.0 - 180.0


def nav(n, lat, lon):
    tuned = V["sim/cockpit2/radios/actuators/nav%d_frequency_hz" % n] == 11490.0
    if not tuned:
        return 0.0, 0.0, ""
    obs = V["sim/cockpit2/radios/actuators/nav%d_obs_deg_mag_pilot" % n]
    radial = (bearing(RZS[0], RZS[1], lat, lon) - RZS[2]) % 360.0
    off = adiff(radial, obs)
    tf = 2.0 if abs(off) < 90.0 else 1.0
    dev = adiff(obs, radial) if tf == 2.0 else adiff((radial + 180.0) % 360.0, obs)
    return max(-2.5, min(2.5, dev / 10.0 * 2.5)), tf, "RZS"


def value(name, t):
    lat, lon = position(t)
    if name == "sim/flightmodel/position/latitude":
        return lat
    if name == "sim/flightmodel/position/longitude":
        return lon
    if name == "sim/cockpit2/gauges/indicators/altitude_ft_pilot":
        return 8000.0 + (V["sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"]
                         - 29.92) * 940.0
    for n in (1, 2):
        hdef, tf, ident = nav(n, lat, lon)
        if name == "sim/cockpit/radios/nav%d_hdef_dot" % n:
            return hdef
        if name == "sim/cockpit/radios/nav%d_fromto" % n:
            return tf
        if name == "sim/cockpit2/radios/indicators/nav%d_bearing_deg_mag" % n:
            return (bearing(lat, lon, RZS[0], RZS[1]) - RZS[2]) % 360.0
        if name.startswith("sim/cockpit2/radios/indicators/nav%d_nav_id[" % n):
            i = int(name.rsplit("[", 1)[1].rstrip("]"))
            return float(ord(ident[i])) if i < len(ident) else 0.0
    return V.get(name, 0.0)


subs = {}       # (addr, index) -> (name, freq)
last_send = 0.0
while time.time() - t0 < a.seconds:
    try:
        data, addr = s.recvfrom(2048)
    except socket.timeout:
        data = None
    if data:
        head = data[:4]
        if head == b"RREF":
            freq, idx = struct.unpack("<ii", data[5:13])
            name = data[13:413].split(b"\x00")[0].decode()
            if freq:
                subs[(addr, idx)] = name
            else:
                subs.pop((addr, idx), None)
        elif head == b"DREF":
            val = struct.unpack("<f", data[5:9])[0]
            name = data[9:509].split(b"\x00")[0].decode()
            log.write(json.dumps({"t": round(time.time() - t0, 2), "dref": name, "v": val}) + "\n")
            if name in V:
                V[name] = val
        elif head == b"CMND":
            name = data[5:].split(b"\x00")[0].decode()
            log.write(json.dumps({"t": round(time.time() - t0, 2), "cmnd": name}) + "\n")
            k = "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot"
            if name == "sim/autopilot/heading_up":
                V[k] = (V[k] + 1.0) % 360.0
            elif name == "sim/autopilot/heading_down":
                V[k] = (V[k] - 1.0) % 360.0
            elif name.startswith("sim/autopilot/"):
                V["sim/cockpit2/autopilot/servos_on"] = 1.0     # a press would show
    now = time.time()
    if now - last_send >= 0.1:
        last_send = now
        by_addr = {}
        for (addr_, idx), name in subs.items():
            by_addr.setdefault(addr_, []).append(struct.pack("<if", idx,
                                                             value(name, now - t0)))
        for addr_, parts in by_addr.items():
            for i in range(0, len(parts), 100):
                s.sendto(b"RREF," + b"".join(parts[i:i + 100]), addr_)
