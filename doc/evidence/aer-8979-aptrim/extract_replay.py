#!/usr/bin/env python3
"""Extract tests/plugins/guidance/data/aptrim_sr22_20261225.csv from an
ArduPlane dataflash log (APTRIM1, AER-8979). Run where pymavlink is:

    python3 extract_replay.py 00000005.BIN > aptrim_sr22_20261225.csv

then put the header comment from the committed file back on top.
"""
import sys
from pymavlink import mavutil
m = mavutil.mavlink_connection(sys.argv[1])
last = {}
nxt = 80.0
print("t,mode,elevator_us,roll_deg,pitch_deg,alt_m,airspeed_mps")
while True:
    msg = m.recv_match(type=["RCOU", "ATT", "MODE", "BARO", "ARSP"])
    if msg is None:
        break
    t = msg.TimeUS / 1e6
    last[msg.get_type()] = msg
    if t > 1900:
        break
    if t >= nxt and t >= 80 and all(k in last for k in ("RCOU", "ATT", "MODE", "BARO", "ARSP")):
        a = last["ATT"]
        print("%.1f,%s,%d,%.1f,%.1f,%.1f,%.1f" % (t, last["MODE"].Mode, last["RCOU"].C2, a.Roll, a.Pitch,
              last["BARO"].Alt, last["ARSP"].Airspeed))
        nxt = t + (0.2 if 1870 <= t <= 1882 else 1.0)
