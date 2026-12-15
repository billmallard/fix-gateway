"""AER-8045: log the fuel keys once a second from the scratch fixgw (netfix
3591), and send one "1 TANKS" once X-Plane's flow and fuel are live, so
FUELREM starts from X-Plane's own fuel on board. Stops on ./STOP or 80 min."""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from fixgw.netfix import Client

KEYS = ["FUELF1", "TACH1", "FUELQ1", "FUELQT", "FUELFT", "FUELUSED", "FUELREM",
        "ENDUR", "FUELDIFF", "FUELSTAT", "FUELCMDACK", "FUELMSG"]
out = open("fuel_bus.csv", "a")
out.write("utc," + ",".join("%s,%s_flags" % (k, k) for k in KEYS) + "\n")
c = None
sent = False
t_end = time.time() + 80 * 60
while time.time() < t_end and not os.path.exists("STOP"):
    try:
        if c is None:
            c = Client("127.0.0.1", 3591)
            c.connect()
            time.sleep(1)
        row = {k: c.read(k) for k in KEYS}
        out.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "," +
                  ",".join("%s,%s" % (row[k][1], row[k][2]) for k in KEYS) + "\n")
        out.flush()
        live = all(row[k][2] == "" for k in ("FUELF1", "TACH1", "FUELQT")) and float(row["FUELF1"][1]) > 0
        if live and not sent:
            time.sleep(3)          # a few seconds of samples first
            c.writeValue("FUELCMD", "1 TANKS")
            sent = True
            with open("events.log", "a") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " logger sent 1 TANKS\n")
    except Exception as e:
        with open("events.log", "a") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " logger: %r\n" % e)
        c = None
    time.sleep(1)
