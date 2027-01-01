#!/usr/bin/env python3
"""Stand-in X-Plane for rehearsing xpgs60.py (AER-8096).  Not a flight model:
a point flying a heading, coupled in NAV, that answers RREF at the requested
rate and takes DREF writes.  Deliberately mixed behaviour so every verdict
path runs:
  override_gps          honoured: the written CDI/course steer the "autopilot"
  override_flightdir_roll honoured: the written FD roll is flown
  override_nav_heading  NOT honoured: nav_steer_deg_mag is rewritten each frame
    python3 fake_xp.py [port]
"""
import socket
import struct
import sys
import time

port = int(sys.argv[1]) if len(sys.argv) > 1 else 49000
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", port))
s.setblocking(False)
v = {
    "sim/flightmodel/position/latitude": 34.3, "sim/flightmodel/position/longitude": -119.2,
    "sim/flightmodel/position/phi": 0.0, "sim/flightmodel/position/mag_psi": 134.0,
    "sim/flightmodel/position/hpath": 146.0, "sim/flightmodel/position/magnetic_variation": -12.0,
    "sim/flightmodel/position/groundspeed": 56.0, "sim/cockpit2/autopilot/heading_mode": 2,
    "sim/cockpit2/autopilot/servos_on": 1, "sim/cockpit2/autopilot/gpss_status": 0,
    "sim/cockpit2/autopilot/heading_is_gpss": 0, "sim/cockpit2/radios/actuators/HSI_source_select_pilot": 2,
    "sim/cockpit/gps/destination_index": 3, "sim/cockpit2/radios/indicators/gps_dme_distance_nm": 12.0,
    "sim/cockpit2/radios/indicators/gps_xtk": 0.0, "sim/cockpit/radios/gps_course_degtm": 134.0,
    "sim/cockpit/radios/gps_hdef_dot": 0.0, "sim/cockpit2/radios/indicators/gps_hdef_dots_pilot": 0.0,
    "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot": 0.0, "sim/cockpit/autopilot/nav_steer_deg_mag": 134.0,
    "sim/cockpit/autopilot/flight_director_roll": 0.0, "sim/cockpit2/autopilot/flight_director_roll_deg": 0.0,
    "sim/operation/override/override_gps": 0, "sim/operation/override/override_nav_heading": 0,
    "sim/operation/override/override_flightdir_roll": 0,
}
subs = {}  # (addr, idx) -> (name, period, next)
xtk = 0.0  # nm, + = right of course
last = time.time()
P = "sim/cockpit/radios/"
while True:
    try:
        while True:
            data, addr = s.recvfrom(1024)
            if data[:4] == b"RREF":
                hz, idx = struct.unpack("<ii", data[5:13])
                name = data[13:].split(b"\0")[0].decode()
                if hz > 0:
                    subs[(addr, idx)] = (name, 1.0 / hz, 0.0)
                else:
                    subs.pop((addr, idx), None)
            elif data[:4] == b"DREF":
                val, = struct.unpack("<f", data[5:9])
                name = data[9:].split(b"\0")[0].decode()
                if name in v:
                    v[name] = val
    except BlockingIOError:
        pass
    now = time.time()
    dt, last = now - last, now
    if dt >= 0.05 or True:
        hdg = v["sim/flightmodel/position/mag_psi"]
        if not v["sim/operation/override/override_gps"]:
            v[P + "gps_course_degtm"] = 134.0
            v[P + "gps_hdef_dot"] = max(-2.5, min(2.5, -xtk / 0.2))
        v["sim/cockpit2/radios/indicators/gps_hdef_dots_pilot"] = v[P + "gps_hdef_dot"]
        v["sim/cockpit/autopilot/nav_steer_deg_mag"] = 134.0      # never honoured
        if v["sim/operation/override/override_flightdir_roll"]:
            want_roll = v["sim/cockpit/autopilot/flight_director_roll"]
        else:
            cmd_hdg = v[P + "gps_course_degtm"] + 10.0 * v[P + "gps_hdef_dot"]
            err = (cmd_hdg - hdg + 180) % 360 - 180
            want_roll = max(-20.0, min(20.0, 1.0 * err))
            v["sim/cockpit/autopilot/flight_director_roll"] = want_roll
        roll = v["sim/flightmodel/position/phi"]
        roll += max(-5 * dt, min(5 * dt, want_roll - roll))
        v["sim/flightmodel/position/phi"] = roll
        hdg = (hdg + 0.3 * roll * dt) % 360
        v["sim/flightmodel/position/mag_psi"] = hdg
        v["sim/flightmodel/position/hpath"] = (hdg + 12.0) % 360
        xtk += 56.0 / 1852.0 * dt * __import__("math").sin(__import__("math").radians(hdg - 134.0))
        v["sim/cockpit2/radios/indicators/gps_xtk"] = xtk
    for key, (name, per, nxt) in list(subs.items()):
        if now >= nxt:
            subs[key] = (name, per, now + per)
    # one reply per subscriber address carrying every due value
    by_addr = {}
    for (addr, idx), (name, per, nxt) in subs.items():
        if nxt == now + per:
            by_addr.setdefault(addr, []).append((idx, float(v.get(name, 0.0))))
    for addr, vals in by_addr.items():
        s.sendto(b"RREF\0" + b"".join(struct.pack("<if", i, x) for i, x in vals), addr)
    time.sleep(0.02)
