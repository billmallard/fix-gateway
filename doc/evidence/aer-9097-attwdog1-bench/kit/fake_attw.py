"""fake_attw.py -- a day-time stand-in for the dry run of attw.py (AER-9097).

On loopback: an X-Plane on UDP 49000 (RREF at the rate asked, DREF, CMND,
an SR22 that takes the flight director's pitch and bank while its servos are
on and the override is set) and an xplane-fpl-bridge on TCP 49820 speaking
protocol 1 with plugin 0.3.0's flight director watchdog, written here in
Python from docs/PROTOCOL.md: hello offers watchdog_ms 2000 and
watchdog_fd 1; once an hb says fd 1, a dropped link or 2 s with no line runs
servos_fdir_off and clears the three flight director overrides.

Plumbing only. It says nothing about what X-Plane or the real plugin do;
the C plugin's own rules are xplane-fpl-bridge's tests/test_core.c.
"""
import json
import socket
import struct
import threading
import time

XP_PORT, BRIDGE_PORT, WATCHDOG_S = 49000, 49820, 2.0
OV = "sim/operation/override/override_flightdir"
OVS = (OV, "sim/operation/override/override_flightdir_ptch", "sim/operation/override/override_flightdir_roll")
SERVOS = "sim/cockpit2/autopilot/servos_on"

v = {
    "sim/flightmodel/position/true_theta": 1.0, "sim/flightmodel/position/true_phi": 0.0,
    "sim/flightmodel/position/theta": 1.0, "sim/flightmodel/position/phi": 0.0,
    "sim/flightmodel/position/indicated_airspeed": 110.0, "sim/flightmodel/position/elevation": 2134.0,
    SERVOS: 0.0, "sim/cockpit/autopilot/autopilot_mode": 0.0,
    "sim/cockpit/autopilot/flight_director_pitch": 0.0, "sim/cockpit/autopilot/flight_director_roll": 0.0,
    OVS[0]: 0.0, OVS[1]: 0.0, OVS[2]: 0.0,
    "sim/time/paused": 0.0, "sim/cockpit2/engine/actuators/throttle_ratio_all": 0.0,
}
subs = {}           # (addr, index) -> path
lock = threading.Lock()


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
                    if path in OVS and v.get(path) != val:
                        log(path.rsplit("/", 1)[1], v.get(path), "->", val, "from", addr)
                    v[path] = val
            elif hdr == b"CMND":
                cmd = data[5:].split(b"\0")[0].decode()
                log("CMND", cmd, "from", addr)
                with lock:
                    if cmd == "sim/autopilot/servos_on":
                        v[SERVOS] = 1.0
                        v["sim/cockpit/autopilot/autopilot_mode"] = 2.0
                    elif cmd == "sim/autopilot/servos_fdir_off":
                        v[SERVOS] = 0.0
                        v["sim/cockpit/autopilot/autopilot_mode"] = 0.0
        except socket.timeout:
            pass
        t = time.time()
        if t - last_fly > 0.1:
            with lock:
                if v[SERVOS] and v[OV]:
                    for att, fd in (("theta", "pitch"), ("phi", "roll")):
                        cur = v["sim/flightmodel/position/true_" + att]
                        want = v["sim/cockpit/autopilot/flight_director_" + fd]
                        cur += max(-0.5, min(0.5, want - cur))
                        v["sim/flightmodel/position/true_" + att] = v["sim/flightmodel/position/" + att] = cur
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
        hello = {"type": "hello", "proto": 1, "plugin": "0.3.0-fake", "xplane": 12400, "xplm": 420,
                 "aircraft": "Cirrus SR22.acf", "api": True, "device0": {"save_len": 0, "count": [0, 0, 0, 0]},
                 "settle_ms": 4000, "watchdog_ms": int(WATCHDOG_S * 1000), "watchdog_fd": 1}
        plan = {"type": "plan", "gen": 0, "reason": "connect", "device": 0, "plan": "",
                "entries": {"primary": [], "approach": []}, "dest": {"primary": -1, "approach": -1}}
        c.sendall((json.dumps(hello) + "\n" + json.dumps(plan) + "\n").encode())
        rx, last_rx, fd, next_hb, seq = b"", time.time(), False, time.time() + 1, 0

        def release(why):
            with lock:
                if any(v[o] for o in OVS):
                    v[SERVOS] = 0.0
                    v["sim/cockpit/autopilot/autopilot_mode"] = 0.0
                    for o in OVS:
                        v[o] = 0.0
                    log("bridge: flight director override cleared, servos off:", why)
        while True:
            try:
                data = c.recv(4096)
                if not data:
                    if fd:
                        release("fix-gateway disconnected")
                    break
                rx += data
                while b"\n" in rx:
                    line, rx = rx.split(b"\n", 1)
                    last_rx = time.time()
                    msg = json.loads(line)
                    if msg.get("op") == "hb":
                        fd = msg.get("fd") == 1
            except socket.timeout:
                pass
            except OSError:
                if fd:
                    release("fix-gateway disconnected")
                break
            if fd and time.time() - last_rx > WATCHDOG_S:
                release("no line for %.1f s" % (time.time() - last_rx))
                fd = False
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
