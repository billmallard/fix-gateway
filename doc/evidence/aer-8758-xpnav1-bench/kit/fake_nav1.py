#!/usr/bin/env python3
"""fake_nav1.py -- a day-time stand-in for X-Plane, to rehearse XPNAV1's kit
(AER-8758) against a private gateway.  Plumbing only: it says nothing about
what X-Plane does.

- RREF by dataref name, for every client: any path it does not model reads 0.
  The autopilot as a GFC 700 (ap_type 2).  The GPS has no plan: the HSI flag
  (hsi_display_horizontal_pilot) reads 0 always.
- DREF writes are applied (override_gps, the GPS course and deviation, the HSI
  source, the dials).
- CMND: servos_on, heading, heading_sync, altitude_hold, heading_up/down, and
  NAV, which toggles NAV and captures at once (as X-Plane does on GPS) -- the
  stand-in has no guard of its own, as X-Plane accepts NAV under the override.
- The aircraft flies at --kt x --speed from 4 nm before DEANO on V27 (KWANG-DEANO,
  about 84 true).  In HDG it turns to the dial; in NAV with the override set it
  flies the written needle (course + 20 deg per dot, at most 45); 3 deg/s.

    python fake_nav1.py --xp-port 49120 --speed 4
"""
import argparse
import math
import socket
import struct
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--xp-port", type=int, default=49120)
ap.add_argument("--kt", type=float, default=130.0)
ap.add_argument("--speed", type=float, default=1.0)
a = ap.parse_args()

VAR = -11.7                       # X-Plane's magnetic_variation here: east negative
DEANO = (34.316664, -119.41645)   # the bench's procedures pack
S = {
    "lat": DEANO[0] - 0.0012, "lon": DEANO[1] - 0.0807, "hdg": 84.0,
    "servos": 0, "hmode": 0, "heading_status": 0, "nav_status": 0, "alt_status": 0,
    "hdg_dial": 96.0, "alt_dial": 7000.0, "hsi_source": 0, "ov": 0, "crs": 0.0, "hdef": 0.0,
}
LOCK = threading.Lock()


def value(path):
    s = S
    v = {
        "sim/flightmodel/position/latitude": s["lat"],
        "sim/flightmodel/position/longitude": s["lon"],
        "sim/flightmodel/position/hpath": s["hdg"],
        "sim/flightmodel/position/psi": s["hdg"],
        "sim/flightmodel/position/mag_psi": (s["hdg"] + VAR) % 360,
        "sim/flightmodel/position/magnetic_variation": VAR,
        "sim/flightmodel/position/groundspeed": a.kt / 1.943844,
        "sim/flightmodel/position/indicated_airspeed": a.kt - 15,
        "sim/cockpit2/gauges/indicators/altitude_ft_pilot": 7000.0,
        "sim/cockpit2/autopilot/servos_on": s["servos"],
        "sim/cockpit2/autopilot/flight_director_mode": 2 if s["servos"] else 0,
        "sim/cockpit2/autopilot/heading_mode": s["hmode"],
        "sim/cockpit2/autopilot/heading_status": s["heading_status"],
        "sim/cockpit2/autopilot/nav_status": s["nav_status"],
        "sim/cockpit2/autopilot/altitude_hold_status": s["alt_status"],
        "sim/cockpit2/autopilot/altitude_hold_ft": 7000.0,
        "sim/cockpit2/autopilot/altitude_dial_ft": s["alt_dial"],
        "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot": s["hdg_dial"],
        "sim/cockpit2/autopilot/airspeed_dial_kts": 120.0,
        "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot": 29.92,
        "sim/cockpit2/radios/actuators/HSI_source_select_pilot": s["hsi_source"],
        "sim/cockpit2/radios/indicators/hsi_display_horizontal_pilot": 0,
        "sim/operation/override/override_gps": s["ov"],
        "sim/cockpit/radios/gps_course_degtm": s["crs"],
        "sim/cockpit/radios/gps_hdef_dot": s["hdef"],
        "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot": s["hdef"] if s["ov"] else 0.0,
        "sim/aircraft/autopilot/preconfigured_ap_type": 2,
        "sim/time/paused": 0,
    }
    return float(v.get(path, 0.0))


DREF_MAP = {
    "sim/operation/override/override_gps": "ov",
    "sim/cockpit/radios/gps_course_degtm": "crs",
    "sim/cockpit/radios/gps_hdef_dot": "hdef",
    "sim/cockpit2/radios/actuators/HSI_source_select_pilot": "hsi_source",
    "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot": "hdg_dial",
    "sim/cockpit2/autopilot/altitude_dial_ft": "alt_dial",
}


def command(path):
    s = S
    if path == "sim/autopilot/servos_on":
        s["servos"] = 1
    elif path == "sim/autopilot/heading":
        s.update(hmode=1, heading_status=2, nav_status=0)
    elif path == "sim/autopilot/heading_sync":
        s["hdg_dial"] = (s["hdg"] + VAR) % 360
    elif path == "sim/autopilot/altitude_hold":
        s["alt_status"] = 2
    elif path == "sim/autopilot/heading_up":
        s["hdg_dial"] = (s["hdg_dial"] + 1) % 360
    elif path == "sim/autopilot/heading_down":
        s["hdg_dial"] = (s["hdg_dial"] - 1) % 360
    elif path == "sim/autopilot/NAV":
        if s["nav_status"]:
            s.update(nav_status=0, hmode=1, heading_status=2)
        else:
            s.update(nav_status=2, hmode=2, heading_status=0)
    print("CMND", path, flush=True)


def fly():
    t = time.time()
    while True:
        time.sleep(0.05)
        now = time.time()
        dt, t = (now - t) * a.speed, now
        with LOCK:
            s = S
            if s["nav_status"] == 2 and s["ov"]:
                want = (s["crs"] - VAR + max(-45.0, min(45.0, 20.0 * s["hdef"]))) % 360
            elif s["heading_status"] == 2:
                want = (s["hdg_dial"] - VAR) % 360
            else:
                want = s["hdg"]
            err = (want - s["hdg"] + 540) % 360 - 180
            s["hdg"] = (s["hdg"] + max(-3 * dt, min(3 * dt, err))) % 360
            d = a.kt * dt / 3600.0 / 60.0           # degrees of arc
            s["lat"] += d * math.cos(math.radians(s["hdg"]))
            s["lon"] += d * math.sin(math.radians(s["hdg"])) / math.cos(math.radians(s["lat"]))


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", a.xp_port))
    sock.settimeout(0.05)
    subs = {}                      # (addr, index) -> (path, freq, next)
    threading.Thread(target=fly, daemon=True).start()
    while True:
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            data = None
        if data:
            head = data[:4]
            with LOCK:
                if head == b"RREF":
                    freq, idx = struct.unpack_from("<ii", data, 5)
                    path = data[13:413].split(b"\0")[0].decode()
                    if freq:
                        subs[(addr, idx)] = (path, freq, 0.0)
                    else:
                        subs.pop((addr, idx), None)
                elif head == b"DREF":
                    val = struct.unpack_from("<f", data, 5)[0]
                    path = data[9:509].split(b"\0")[0].decode()
                    if path in DREF_MAP:
                        S[DREF_MAP[path]] = val
                elif head == b"CMND":
                    command(data[5:].split(b"\0")[0].decode())
        now = time.time()
        out = {}
        with LOCK:
            for (addr, idx), (path, freq, nxt) in list(subs.items()):
                if now >= nxt:
                    out.setdefault(addr, []).append((idx, value(path)))
                    subs[(addr, idx)] = (path, freq, now + 1.0 / freq)
        for addr, pairs in out.items():
            for k in range(0, len(pairs), 140):
                body = b"".join(struct.pack("<if", i, v) for i, v in pairs[k:k + 140])
                sock.sendto(b"RREF," + body, addr)


if __name__ == "__main__":
    main()
