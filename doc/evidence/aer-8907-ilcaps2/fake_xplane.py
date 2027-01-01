"""ILCAPS2 (AER-8907): SITLBENCH1's stand-in X-Plane 12
(doc/evidence/aer-8757-sitlbench1/fake_xplane.py), with a pause. Stdlib only.

SITLNAV1's stand-in (doc/evidence/aer-8624-sitlnav1/fake_xplane.py) on ports
of its own, so it runs beside the bench gateway: it receives on --port (X-Plane's
49000 in real life), sends its DATA rows to --data (the clutch relay's input;
X-Plane's slot 42 target, 49001, in real life), and answers RREF to the sender.
Every DREF it receives is logged with its time to --drefs (jsonl): that is what
"reached X-Plane". The airplane does not respond to the controls.

With --quiet FROM,TO it sends no DATA between those seconds: X-Plane quitting
and coming back.

With --pause-file PATH it is paused while PATH exists, as X-Plane is while
xplane-bench holds a session: DATA keeps coming at the same rate, but the
airplane stands still and the mission time in row 1 (what SITL keeps its
clock by) stops. At the release it runs on from where it stopped.

    python3 fake_xplane.py SECONDS --port 49100 --data 49101 --drefs drefs.jsonl
"""
import argparse
import collections
import json
import os
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("seconds", type=float)
ap.add_argument("--port", type=int, default=49100)
ap.add_argument("--data", type=int, default=49101)
ap.add_argument("--drefs", default="drefs.jsonl")
ap.add_argument("--quiet", default="")
ap.add_argument("--pause-file", default="")
a = ap.parse_args()
quiet = tuple(float(x) for x in a.quiet.split(",")) if a.quiet else None

xp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
xp.bind(("127.0.0.1", a.port))
xp.setblocking(False)
log = open(a.drefs, "w", buffering=1)

VALUES = {
    "sim/flightmodel/position/true_phi": 0.0,
    "sim/flightmodel/position/true_theta": 2.0,
    "sim/flightmodel/position/mag_psi": 348.0,
    "sim/flightmodel/position/psi": 0.0,
    "sim/flightmodel/position/hpath": 0.0,
    "sim/cockpit2/gauges/indicators/altitude_ft_pilot": 8000.0,
    "sim/flightmodel/position/vh_ind_fpm": 0.0,
    "sim/flightmodel/position/indicated_airspeed": 110.0,
    "sim/flightmodel/position/true_airspeed": 63.0,
    "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot": 29.92,
    "sim/flightmodel/position/latitude": 34.60,
    "sim/flightmodel/position/longitude": -119.90,
    "sim/flightmodel/position/groundspeed": 60.0,
    "sim/flightmodel/position/magnetic_variation": -12.0,
}


def row(code, *vals):
    v = list(vals) + [-999.0] * (8 - len(vals))
    return struct.pack("<i8f", code, *v)


seen, subs = collections.Counter(), {}
t0 = time.time()
lat, lon, alt_ft = 34.60, -119.90, 8000.0
last_rref = 0.0
m, last_t, was_paused = 0.0, 0.0, False
while time.time() - t0 < a.seconds:
    t = time.time() - t0
    paused = bool(a.pause_file) and os.path.exists(a.pause_file)
    if paused != was_paused:
        print("%.2f %s" % (t, "paused" if paused else "released"), flush=True)
        was_paused = paused
    if not paused:
        m += t - last_t         # the mission time stops while paused
        lat += 0.0000065
    last_t = t
    if not (quiet and quiet[0] <= t < quiet[1]):
        pkt = (b"DATA*" + row(1, t, m, m, m) + row(20, lat, lon, alt_ft, alt_ft - 4000)
               + row(3, 110, 110, 110, 126) + row(17, 0, 0, 0, 0) + row(18, 4.5, 0, 0, 0)
               + row(21, 0, 0, 0, -56.6, 0, 0) + row(16, 0, 0, 0)
               + row(4, 0, 0, 0, 0, 1, 0, 0) + row(13, 0, 0, 0))
        xp.sendto(pkt, ("127.0.0.1", a.data))
    try:
        while True:
            d, addr = xp.recvfrom(4096)
            tag = d[:4].decode(errors="replace")
            seen[tag] += 1
            if tag == "DREF":
                value = struct.unpack_from("<f", d, 5)[0]
                name = d[9:509].split(b"\0")[0].decode(errors="replace")
                log.write(json.dumps({"t": round(t, 3), "name": name, "value": round(value, 4),
                                      "from": addr[1]}) + "\n")
            elif tag == "RREF":
                hz, code = struct.unpack("<ii", d[5:13])
                name = d[13:413].split(b"\0")[0].decode(errors="replace")
                if hz == 0:
                    subs.pop((addr, code), None)
                elif name in VALUES:
                    subs[(addr, code)] = VALUES[name]
                else:
                    xp.sendto(b"RREF\0" + struct.pack("<if", code, 124400.0), addr)
    except BlockingIOError:
        pass
    if t - last_rref >= 0.1 and subs:
        last_rref = t
        by_addr = collections.defaultdict(list)
        for (addr, code), v in subs.items():
            by_addr[addr].append(struct.pack("<if", code, v))
        for addr, parts in by_addr.items():
            xp.sendto(b"RREF\0" + b"".join(parts), addr)
    time.sleep(0.02)
print(dict(seen), len(subs), "subscriptions", flush=True)
