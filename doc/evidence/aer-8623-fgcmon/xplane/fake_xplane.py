"""FGCMON dry run (SITLNAV1's stand-in, which also takes a DREF and answers an
RREF of it, so the kit's weather read-back can be checked). SITLNAV1 dry run (SITLAP1's, with the position NAV's engine needs): a
stand-in X-Plane 12 on the Beelink, for session.py --xplane
127.0.0.1 off the sim window. Stdlib only.

AFC8b's stand-in (fake_xp_live.py) with one change: an RREF is answered with a
value for its dataref, not the version number, so this run's private gateway
reads a level SR22 at 8,000 ft and 110 KIAS heading 360 (RREF to its own
port, at the rate it asked). DATA rows go to SITL's X-Plane backend on 49005.
The airplane does not respond to the controls: this proves the hand-shake,
the gateway, the datum and the engage, not flight.

    python3 fake_xplane.py SECONDS > fake.log
"""
import collections
import socket
import struct
import sys
import time

dur = float(sys.argv[1]) if len(sys.argv) > 1 else 300
xp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
xp.bind(("127.0.0.1", 49000))
xp.setblocking(False)

VALUES = {
    "sim/flightmodel/position/true_phi": 0.0,
    "sim/flightmodel/position/true_theta": 2.0,
    "sim/flightmodel/position/mag_psi": 348.0,
    "sim/flightmodel/position/psi": 0.0,
    "sim/flightmodel/position/hpath": 0.0,
    "sim/cockpit2/gauges/indicators/altitude_ft_pilot": 8000.0,
    "sim/cockpit2/gauges/indicators/vvi_fpm_pilot": 0.0,
    "sim/cockpit2/gauges/indicators/airspeed_kts_pilot": 110.0,
    "sim/flightmodel/position/true_airspeed": 63.0,
    "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot": 29.92,
    "sim/flightmodel/position/latitude": 34.60,
    "sim/flightmodel/position/longitude": -119.90,
    "sim/flightmodel/position/groundspeed": 60.0,
    "sim/flightmodel/forces/g_nrml": 1.0,
}


def row(code, *vals):
    v = list(vals) + [-999.0] * (8 - len(vals))
    return struct.pack("<i8f", code, *v)


seen, subs = collections.Counter(), {}
t0 = time.time()
lat, lon, alt_ft = 34.60, -119.90, 8000.0
last_rref = 0.0
while time.time() - t0 < dur:
    t = time.time() - t0
    lat += 0.0000065
    pkt = (b"DATA*" + row(1, 0, 0, t, t) + row(20, lat, lon, alt_ft, alt_ft - 4000)
           + row(3, 110, 110, 110, 126) + row(17, 0, 0, 0, 0) + row(21, 0, 0, 0, -56.6, 0, 0)
           + row(16, 0, 0, 0) + row(4, 0, 0, 0, 0, 1, 0, 0) + row(13, 0, 0, 0))
    xp.sendto(pkt, ("127.0.0.1", 49005))
    try:
        while True:
            d, a = xp.recvfrom(4096)
            tag = d[:4].decode(errors="replace")
            seen[tag] += 1
            if tag == "RREF":
                hz, code = struct.unpack("<ii", d[5:13])
                name = d[13:413].split(b"\0")[0].decode(errors="replace")
                if hz == 0:
                    subs.pop((a, code), None)
                else:
                    subs[(a, code)] = name
            elif tag == "DREF":
                value, = struct.unpack("<f", d[5:9])
                VALUES[d[9:509].split(b"\0")[0].decode(errors="replace")] = value
    except BlockingIOError:
        pass
    if t - last_rref >= 0.1 and subs:
        last_rref = t
        by_addr = collections.defaultdict(list)
        for (addr, code), name in subs.items():
            by_addr[addr].append(struct.pack("<if", code, VALUES.get(name, 124400.0)))
        for addr, parts in by_addr.items():
            xp.sendto(b"RREF\0" + b"".join(parts), addr)
    time.sleep(0.02)
print(dict(seen), len(subs), "subscriptions", flush=True)
