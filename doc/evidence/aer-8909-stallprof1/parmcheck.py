"""ILALT1's parameters as ArduPlane booted with them: the PARM records of the
newest dataflash log written after --since (epoch s). Prints them and exits 0
only when all three are #732's values (AIRSPEED_MIN 40, AIRSPEED_STALL 33.4,
TECS_SINK_MAX 10); 2 with no such log yet."""
import glob
import os
import sys

from pymavlink import mavutil

WANT = {"AIRSPEED_MIN": 40.0, "AIRSPEED_STALL": 33.4, "TECS_SINK_MAX": 10.0}
since = float(sys.argv[sys.argv.index("--since") + 1]) if "--since" in sys.argv else 0.0
logs = [f for f in glob.glob(os.path.expanduser("~/sitlbench/run/logs/*.BIN"))
        if os.path.getmtime(f) > since]
if not logs:
    print("no dataflash log since", since)
    sys.exit(2)
f = max(logs, key=os.path.getmtime)
m = mavutil.mavlink_connection(f)
got = {}
while set(WANT) - set(got):
    r = m.recv_match(type="PARM")
    if r is None:
        break
    if r.Name in WANT:
        got[r.Name] = round(r.Value, 3)
print(os.path.basename(f), got)
sys.exit(0 if all(abs(got.get(k, -1) - v) < 1e-3 for k, v in WANT.items()) else 1)
