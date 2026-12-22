"""A stand-in X-Plane for dry runs of this kit only: not evidence of X-Plane's
behaviour, and nothing like its flight model.

The aircraft starts 8 nm before SMX on 313 true at 9,000 ft and 140 KIAS.
It answers RREF for the paths the kit and the private gateway subscribe
to, and obeys the kit's DREF and CMND packets: the heading bug
(xpbench/ap/bug_target, magnetic, walked at 3 deg/s with 25 deg of bank),
ALT hold, VS mode (vvi_dial_fpm), the throttle and rel_engfai0. Airspeed
follows excess power: with the engine failed it settles where the descent
is about 1,000 fpm at 88 KIAS. --fast N scales every vertical rate N times,
so a dry run glides in a minute or two. MAGVAR -11.7. The wind follows the
region layers once written: 13 layers at fixed heights (LAYERS_M), the wind
at the aircraft interpolated between them. alt_vs toggles VS, as GLIDE3's
run 3 suggested X-Plane's does, and vvi_status reports it. Stdlib only. Usage: fake_xplane.py [--port 49100] [--fast 8]
"""
import argparse
import math
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49100)
ap.add_argument("--fast", type=float, default=8.0)
a = ap.parse_args()

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.02)
subs = {}
VAR = -11.7
s = {"lat": 34.808, "lon": -120.339, "alt": 9000.0, "psi": 313.0, "ias": 140.0, "phi": 0.0,
     "bug": None, "mode": "none", "vvi": 0.0, "throttle": 0.75, "fail": 0.0, "dial": 9000.0,
     "wdir": 0.0, "wspd": 0.0, "vs": 0.0}
LAYERS_M = [0, 300, 600, 900, 1200, 1500, 1800, 2100, 2400, 2700, 3000, 4500, 6000]
layers = [[0.0, 0.0] for _ in LAYERS_M]          # [from true, m/s]


def wind_now(alt_ft):
    h = alt_ft / 3.28084
    i = max(0, min(len(LAYERS_M) - 2, sum(1 for x in LAYERS_M if x <= h) - 1))
    w = min(1.0, max(0.0, (h - LAYERS_M[i]) / (LAYERS_M[i + 1] - LAYERS_M[i])))
    vec = [(k * math.sin(math.radians(d)), k * math.cos(math.radians(d))) for d, k in layers[i:i + 2]]
    e = vec[0][0] * (1 - w) + vec[1][0] * w
    n = vec[0][1] * (1 - w) + vec[1][1] * w
    return math.degrees(math.atan2(e, n)) % 360, math.hypot(e, n)


def step(dt):
    if s["bug"] is not None:
        tgt = (s["bug"] - VAR) % 360
        d = (tgt - s["psi"] + 540) % 360 - 180
        turn = max(-3 * dt, min(3 * dt, d))
        s["psi"] = (s["psi"] + turn) % 360
        s["phi"] = 25.0 * (1 if d > 0 else -1) if abs(d) > 0.5 else 0.0
    running = s["fail"] == 0 and s["throttle"] > 0.05
    power = 1600 * s["throttle"] if running else 0.0     # fpm of excess at 88 kt
    if s["mode"] == "alt":
        s["vs"] = max(-500, min(500, (s["dial"] - s["alt"]) * 2))
    elif s["mode"] == "vs":
        s["vs"] = s["vvi"]
    need = 1000 * (s["ias"] / 88.0) ** 2                  # sink to hold this speed, idle
    s["ias"] += 0.01 * (power - need - s["vs"]) * dt
    s["ias"] = max(40.0, min(200.0, s["ias"]))
    s["alt"] += s["vs"] / 60 * dt * a.fast
    tas = s["ias"] * (1 + s["alt"] / 1000 * 0.02)
    s["wdir"], s["wspd"] = wind_now(s["alt"])
    w_to = math.radians(s["wdir"] + 180)
    vn = tas * math.cos(math.radians(s["psi"])) + s["wspd"] / 0.514444 * math.cos(w_to)
    ve = tas * math.sin(math.radians(s["psi"])) + s["wspd"] / 0.514444 * math.sin(w_to)
    s["gs"] = math.hypot(vn, ve)
    s["hpath"] = math.degrees(math.atan2(ve, vn)) % 360
    s["tas"] = tas
    s["lat"] += vn * dt / 3600 / 60
    s["lon"] += ve * dt / 3600 / 60 / math.cos(math.radians(s["lat"]))


def value(path):
    leaf = path.rsplit("/", 1)[-1]
    return {
        "latitude": s["lat"], "longitude": s["lon"], "elevation": s["alt"] / 3.28084,
        "y_agl": (s["alt"] - 300) / 3.28084, "indicated_airspeed": s["ias"],
        "true_airspeed": s["tas"] * 0.514444, "groundspeed": s["gs"] * 0.514444,
        "psi": s["psi"], "mag_psi": (s["psi"] + VAR) % 360, "hpath": s["hpath"],
        "true_phi": s["phi"], "true_theta": 0.0, "vh_ind_fpm": s["vs"],
        "magnetic_variation": VAR, "altitude_ft_pilot": s["alt"],
        "wind_now_direction_degt": s["wdir"], "wind_now_speed_msc": s["wspd"],
        "engine_speed_rpm[0]": 2500.0 if s["fail"] == 0 and s["throttle"] > 0.05 else 0.0,
        "rel_engfai0": s["fail"], "servos_on": 1.0,
        "heading_mode": 1.0 if s["bug"] is not None else 0.0,
        "altitude_hold_status": 2.0 if s["mode"] == "alt" else 0.0, "vvi_dial_fpm": s["vvi"],
        "vvi_status": 2.0 if s["mode"] == "vs" else 0.0,
        "paused": 0.0, "outside_air_temp_degc": 15 - 2 * s["alt"] / 1000,
        "barometer_setting_in_hg_pilot": 29.92, "g_side": 0.0, "R": 0.0,
    }.get(leaf, layer_height(leaf))


def layer_height(leaf):
    if leaf.startswith("wind_altitude_msl_m["):
        return LAYERS_M[int(leaf[20:-1])]
    return 0.0


last, t_prev = 0.0, time.time()
while True:
    try:
        data, addr = sock.recvfrom(2048)
    except socket.timeout:
        data = None
    if data and data[:4] == b"RREF":
        _h, freq, index, path = struct.unpack("<4sxii400s", data[:413])
        p = path.rstrip(b"\x00").decode()
        if freq == 0:
            subs.get(addr, {}).pop(index, None)
        else:
            subs.setdefault(addr, {})[index] = p
    elif data and data[:4] == b"DREF":
        _h, v, path = struct.unpack("<4sxf500s", data[:509])
        p = path.rstrip(b"\x00").decode()
        if p == "xpbench/ap/bug_target":
            s["bug"] = v
        elif p == "sim/cockpit2/autopilot/vvi_dial_fpm":
            s["vvi"] = v
        elif p == "sim/cockpit2/autopilot/altitude_dial_ft":
            s["dial"] = v
        elif p == "sim/cockpit2/engine/actuators/throttle_ratio_all":
            s["throttle"] = v
        elif p == "sim/operation/failures/rel_engfai0":
            s["fail"] = v
        elif p.startswith("sim/weather/region/wind_direction_degt["):
            layers[int(p.split("[")[1][:-1])][0] = v
        elif p.startswith("sim/weather/region/wind_speed_msc["):
            layers[int(p.split("[")[1][:-1])][1] = v
        if "vvi_dial" not in p and "bug_target" not in p:
            print("DREF", p, round(v, 2), flush=True)
    elif data and data[:4] == b"CMND":
        p = data[5:].rstrip(b"\x00").decode()
        if p == "sim/autopilot/altitude_hold":
            s["mode"] = "alt"
        elif p == "sim/autopilot/alt_vs":
            s["mode"] = "none" if s["mode"] == "vs" else "vs"
        print("CMND", p, flush=True)
    now = time.time()
    step(now - t_prev)
    t_prev = now
    if now - last >= 0.1:
        last = now
        for addr, refs in list(subs.items()):
            body = b""
            for index, p in refs.items():
                body += struct.pack("<If", index, float(value(p)))
            for i in range(0, len(body), 800):
                sock.sendto(b"RREF," + body[i:i + 800], addr)
