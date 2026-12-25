#!/usr/bin/env python3
# A stand-in ADS-B receiver for the sim bench (TFCNET4, AER-8848): GDL90
# Heartbeat and Traffic Reports, once a second, to the stratux plugin's UDP
# port on this host, for `seconds`, then silence -- the receiver drop.
# Three targets orbit the bench position at 2.5, 4 and 6 nm, self-assigned
# addresses (G§3.5.1.2, t = 1), call signs RCVR1-3, so no real aircraft's
# address is used and the map shows plainly which source is drawn.  Framed
# by fix-gateway's own encoder (the demo's, plugins/demo/traffic.py).
import math, socket, sys, time
from fixgw.plugins.demo.traffic import encode_heartbeat, encode_report
from fixgw.plugins.stratux import gdl90

lat0, lon0, alt0, seconds = (float(a) for a in sys.argv[1:5])
port = int(sys.argv[5]) if len(sys.argv) > 5 else 4000
TARGETS = [(0xF10001, 2.5, 500, "RCVR1"), (0xF10002, 4.0, -300, "RCVR2"),
           (0xF10003, 6.0, 1500, "RCVR3")]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
t0 = time.monotonic()
while time.monotonic() - t0 < seconds:
    t = time.monotonic() - t0
    msgs = [encode_heartbeat(time.time())]
    for i, (addr, r_nm, dalt, cs) in enumerate(TARGETS):
        brg = math.radians((i * 120 + t * 360.0 / 300.0) % 360)   # one orbit in 5 min
        lat = lat0 + r_nm / 60.0 * math.cos(brg)
        lon = lon0 + r_nm / 60.0 * math.sin(brg) / math.cos(math.radians(lat0))
        trk = (math.degrees(brg) + 90) % 360
        msgs.append(encode_report(addr, lat, lon, alt0 + dalt, 110, 0, trk, cs))
    s.sendto(b"".join(gdl90.encode(m) for m in msgs), ("127.0.0.1", port))
    time.sleep(1.0)
