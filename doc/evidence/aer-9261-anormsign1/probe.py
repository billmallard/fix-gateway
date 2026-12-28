"""ANORMSIGN1 (AER-9261, fix-gateway#812): the sign of ArduPilot SITL's
SCALED_IMU.zacc in level flight, and the branch's ANORM beside it. Run on the
Beelink while a session flies on the standing service's ``ours`` position.

ATTSRC2's probe (doc/evidence/aer-9061-attsrc2/probe.py), with ``accel`` on
instead of ``ahrs``. The bench gateway's MAVLink plugin is the inner loop only
(every data option off), so the bench bus's ANORM is never mavlink's. This
probe runs the tree's ``Mav`` class itself on SITL's spare SERIAL2 (TCP 6163),
into a private fixgw database, and sends nothing on the link but the plugin's
own message-interval requests, which are per channel.

Each 0.2 s it logs the last raw SCALED_IMU.zacc (mG), the private ANORM, and
X-Plane's own normal load factor (g_nrml), pitch and bank.

    probe.py <tree> <out dir> <seconds> [--xplane 10.110.10.167]
"""
import argparse
import csv
import json
import os
import socket
import statistics
import struct
import sys
import threading
import time
from types import SimpleNamespace

ap = argparse.ArgumentParser()
ap.add_argument("tree")
ap.add_argument("out")
ap.add_argument("seconds", type=float)
ap.add_argument("--xplane", default="10.110.10.167")
ap.add_argument("--xplane-port", type=int, default=49000)
ap.add_argument("--port", default="tcp:127.0.0.1:6163")
a = ap.parse_args()
TREE = os.path.abspath(a.tree)
OUT = os.path.abspath(a.out)
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(TREE, "src"))
os.chdir(TREE)

import fixgw.database as fixdb  # noqa: E402
import importlib  # noqa: E402
mav_module = importlib.import_module("fixgw.plugins.mavlink.Mav")

fixdb.init(os.path.join(TREE, "src", "fixgw", "config", "database.yaml"))
LOG = open(os.path.join(OUT, "probe.log"), "a", buffering=1)
T0 = time.time()


def say(*x):
    line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), time.time() - T0,
                            " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


class Parent:
    """A plugin's database calls, on the private database."""
    log = SimpleNamespace(debug=lambda *x: None, info=say, warning=say, error=say)
    quorum = SimpleNamespace(leader=True)

    def db_write(self, key, value):
        fixdb.write(key, value)

    def db_read(self, key):
        return fixdb.read(key)

    def db_get_item(self, key):
        return fixdb.get_raw_item(key)


# ------------------------------------------------------ X-Plane's side ----
RREF = (("g_nrml", "sim/flightmodel/forces/g_nrml"),
        ("theta", "sim/flightmodel/position/theta"),
        ("phi", "sim/flightmodel/position/phi"))
BASE = 980
XS, XS_T = {}, {}
XP = (a.xplane, a.xplane_port)
UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
UDP.bind(("0.0.0.0", 0))
UDP.settimeout(0.2)
STOPPED = threading.Event()


def subscribe(freq):
    for i, (_n, d) in enumerate(RREF):
        UDP.sendto(b"RREF\x00" + struct.pack("<ii", freq, BASE + i) + d.encode().ljust(400, b"\x00"), XP)


def reader():
    names = [n for n, _ in RREF]
    last = 0.0
    while not STOPPED.is_set():
        if time.time() - last > 5:
            subscribe(10)
            last = time.time()
        try:
            data, _ = UDP.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        p = data[5:]
        for o in range(0, len(p) - 7, 8):
            i, v = struct.unpack_from("<if", p, o)
            if BASE <= i < BASE + len(RREF):
                XS[names[i - BASE]] = v
                XS_T[names[i - BASE]] = time.time()


def xs(n):
    return XS[n] if time.time() - XS_T.get(n, 0) < 1.0 else float("nan")


threading.Thread(target=reader, daemon=True).start()

# --------------------------------------------------- the branch's plugin ----
mav_module.stat = lambda _port: True     # a TCP port, not a device file
mav = mav_module.Mav(Parent(), port=a.port, baud=115200, options={"accel": True})
say("connected", a.port)
SEEN = {}
IMU = {"zacc": float("nan"), "t": 0.0}
_recv = mav.conn.recv_match


def counted(*args, **kw):
    m = _recv(*args, **kw)
    if m is not None:
        SEEN[m.get_type()] = SEEN.get(m.get_type(), 0) + 1
        if m.get_type() == "SCALED_IMU":
            IMU["zacc"], IMU["t"] = m.zacc, time.time()
    return m


mav.conn.recv_match = counted
pump = {"on": True}


def run_plugin():
    while pump["on"]:
        mav.process()


threading.Thread(target=run_plugin, daemon=True).start()

rows = []
with open(os.path.join(OUT, "probe.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t", "zacc_mg", "ANORM", "ANORM_old", "xp_g_nrml", "xp_theta", "xp_phi"])
    end = time.time() + a.seconds
    while time.time() < end:
        item = fixdb.get_raw_item("ANORM")
        zacc = IMU["zacc"] if time.time() - IMU["t"] < 1.0 else float("nan")
        anorm = item.value[0] if item.written else float("nan")
        row = [round(time.time() - T0, 2), zacc, anorm, item.old, round(xs("g_nrml"), 3),
               round(xs("theta"), 2), round(xs("phi"), 2)]
        w.writerow(row)
        rows.append(row)
        time.sleep(0.2)
pump["on"] = False
STOPPED.set()
subscribe(0)


def ok(v):
    return v == v


# Level: wings within 2 deg, X-Plane's own load factor within 0.05 g of 1.
level = [r for r in rows if ok(r[1]) and ok(r[2]) and ok(r[6]) and ok(r[4])
         and abs(r[6]) < 2 and abs(r[4] - 1.0) < 0.05]
fresh = [r for r in rows if ok(r[1]) and ok(r[2]) and ok(r[4])]


def med(col, rs):
    return statistics.median([r[col] for r in rs]) if rs else None


summary = dict(samples=len(rows), level=len(level), fresh=len(fresh),
               zacc_all_median_mg=med(1, [r for r in rows if ok(r[1])]),
               anorm_all_median=med(2, [r for r in rows if ok(r[2])]),
               zacc_level_median_mg=med(1, level),
               anorm_level_median=med(2, level),
               xp_g_nrml_level_median=med(4, level),
               anorm_minus_xp_g_median=statistics.median([r[2] - r[4] for r in fresh]) if fresh else None,
               anorm_minus_xp_g_max=max((abs(r[2] - r[4]) for r in fresh), default=None),
               anorm_range=[min((r[2] for r in fresh), default=None), max((r[2] for r in fresh), default=None)],
               messages=SEEN)
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
say("summary:", json.dumps(summary))
os._exit(0)
