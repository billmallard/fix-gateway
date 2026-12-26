"""fake_xps2.py -- a day-time stand-in for the dry run of xps2.py (AER-8921).

On loopback: an X-Plane on UDP 49000 (RREF at the rate asked, DREF, CMND,
an SR22 flying straight at 110 kt) and an xplane-fpl-bridge on TCP 49820
speaking protocol 1 with plugin 0.2.0's watchdog, written here in Python
from docs/PROTOCOL.md: hello offers watchdog_ms 2000; once an hb says steer
1, a dropped link or 2 s with no line clears override_gps.

Plumbing only. It says nothing about what X-Plane or the real plugin do;
the C plugin's own rules are xplane-fpl-bridge's tests/test_core.c.
"""
import json
import math
import socket
import struct
import threading
import time

XP_PORT, BRIDGE_PORT, WATCHDOG_S = 49000, 49820, 2.0

v = {
    "sim/flightmodel/position/latitude": 34.47, "sim/flightmodel/position/longitude": -119.70,
    "sim/flightmodel/position/hpath": 300.0, "sim/flightmodel/position/magnetic_variation": 12.0,
    "sim/flightmodel/position/true_phi": 0.0, "sim/flightmodel/position/indicated_airspeed": 110.0,
    "sim/cockpit2/autopilot/servos_on": 0.0, "sim/cockpit2/autopilot/heading_mode": 0.0,
    "sim/cockpit2/autopilot/nav_status": 0.0, "sim/cockpit2/autopilot/altitude_hold_status": 0.0,
    "sim/cockpit2/radios/actuators/HSI_source_select_pilot": 0.0,
    "sim/cockpit2/radios/indicators/hsi_display_horizontal_pilot": 0.0,
    "sim/operation/override/override_gps": 0.0, "sim/cockpit/radios/gps_course_degtm": 0.0,
    "sim/cockpit/radios/gps_hdef_dot": 0.0, "sim/cockpit/radios/gps_fromto": 0.0,
    "sim/time/paused": 0.0, "sim/cockpit2/engine/actuators/throttle_ratio_all": 0.0,
}
subs = {}           # (addr, index) -> (path, hz)
lock = threading.Lock()
OV = "sim/operation/override/override_gps"


def log(*p):
    print(time.strftime("%H:%M:%S"), *p, flush=True)


def xplane():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", XP_PORT))
    s.settimeout(0.05)
    last_send, last_fly = 0.0, time.time()
    while True:
        try:
            data, addr = s.recvfrom(2048)
            hdr = data[:4]
            if hdr == b"RREF":
                hz, idx, path = struct.unpack("<ii400s", data[5:413])
                path = path.split(b"\0")[0].decode()
                with lock:
                    if hz:
                        subs[(addr, idx)] = path
                    else:
                        subs.pop((addr, idx), None)
            elif hdr == b"DREF":
                val, path = struct.unpack("<f500s", data[5:509])
                path = path.split(b"\0")[0].decode()
                with lock:
                    if path == OV and v.get(OV) != val:
                        log("override_gps", v.get(OV), "->", val, "from", addr)
                    v[path] = val
            elif hdr == b"CMND":
                cmd = data[5:].split(b"\0")[0].decode()
                log("CMND", cmd)
                with lock:
                    if cmd == "sim/autopilot/servos_on":
                        v["sim/cockpit2/autopilot/servos_on"] = 1.0
                    elif cmd == "sim/autopilot/heading":
                        v["sim/cockpit2/autopilot/heading_mode"] = 1.0
                        v["sim/cockpit2/autopilot/nav_status"] = 0.0
                    elif cmd == "sim/autopilot/altitude_hold":
                        v["sim/cockpit2/autopilot/altitude_hold_status"] = 2.0
                    elif cmd == "sim/autopilot/NAV":
                        v["sim/cockpit2/autopilot/nav_status"] = 2.0
        except socket.timeout:
            pass
        t = time.time()
        if t - last_fly > 0.1:
            with lock:
                c = math.radians(v["sim/flightmodel/position/hpath"])
                d = 110.0 / 3600.0 * (t - last_fly) / 60.0
                v["sim/flightmodel/position/latitude"] += d * math.cos(c)
                v["sim/flightmodel/position/longitude"] += d * math.sin(c) / math.cos(math.radians(34.5))
            last_fly = t
        if t - last_send > 0.1:
            with lock:
                items = list(subs.items())
            by = {}
            for (addr, idx), path in items:
                by.setdefault(addr, []).append(struct.pack("<if", idx, v.get(path, 0.0)))
            for addr, rows in by.items():
                for k in range(0, len(rows), 100):
                    s.sendto(b"RREF," + b"".join(rows[k:k + 100]), addr)
            last_send = t


def bridge():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", BRIDGE_PORT))
    srv.listen(1)
    while True:
        c, addr = srv.accept()
        log("bridge: client", addr)
        c.settimeout(0.1)
        hello = {"type": "hello", "proto": 1, "plugin": "0.2.0-fake", "xplane": 12400, "xplm": 420,
                 "aircraft": "Cirrus SR22.acf", "api": True, "device0": {"save_len": 0, "count": [0, 0, 0, 0]},
                 "settle_ms": 4000, "watchdog_ms": int(WATCHDOG_S * 1000)}
        plan = {"type": "plan", "gen": 0, "reason": "connect", "device": 0, "plan": "",
                "entries": {"primary": [], "approach": []}, "dest": {"primary": -1, "approach": -1}}
        c.sendall((json.dumps(hello) + "\n" + json.dumps(plan) + "\n").encode())
        rx, last_rx, steers, next_hb, seq = b"", time.time(), False, time.time() + 1, 0

        def release(why):
            with lock:
                if v[OV] != 0.0:
                    v[OV] = 0.0
                    log("bridge: override_gps cleared:", why)
        while True:
            try:
                data = c.recv(4096)
                if not data:
                    if steers:
                        release("fix-gateway disconnected")
                    break
                rx += data
                while b"\n" in rx:
                    line, rx = rx.split(b"\n", 1)
                    last_rx = time.time()
                    msg = json.loads(line)
                    if msg.get("op") == "hb":
                        steers = msg.get("steer") == 1
            except socket.timeout:
                pass
            except OSError:
                if steers:
                    release("fix-gateway disconnected")
                break
            if steers and time.time() - last_rx > WATCHDOG_S:
                release("no line for %.1f s" % (time.time() - last_rx))
                steers = False
            if time.time() >= next_hb:
                seq += 1
                try:
                    c.sendall((json.dumps({"type": "hb", "seq": seq}) + "\n").encode())
                except OSError:
                    pass
                next_hb = time.time() + 1
        c.close()
        log("bridge: client gone")


threading.Thread(target=bridge, daemon=True).start()
log("fake X-Plane on udp", XP_PORT, "bridge on tcp", BRIDGE_PORT)
xplane()
