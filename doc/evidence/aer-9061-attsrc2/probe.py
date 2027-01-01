"""ATTSRC2 (AER-9061): the branch's own mavlink plugin on live ArduPlane SITL,
read against X-Plane's magnetic heading. Run on the Beelink while a session
flies on the standing service's ``ours`` position.

The bench gateway's MAVLink plugin is the inner loop only (``ahrs: false``),
so the bench bus's HEAD is the xplane plugin's, never mavlink's. This probe
runs the tree's ``Mav`` class itself, with ``ahrs`` on, on SITL's spare
SERIAL2 (TCP 6163), into a private fixgw database. MAGVAR there is X-Plane's
own variation, from RREF, as a sim or compute's magvar would write it. It
sends nothing on the link but the plugin's own message-interval requests,
which are per channel.

Each 0.2 s it logs the private HEAD and its flags, MAGVAR, the plugin's own
true mean (what dev wrote on HEAD), and X-Plane's psi, mag_psi and phi.

    probe.py <tree> <out dir> <seconds> [--xplane 10.110.10.167]
"""
import argparse
import csv
import json
import math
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


def wrap180(d):
    return ((d + 540.0) % 360.0) - 180.0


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
RREF = (("psi", "sim/flightmodel/position/psi"),
        ("psi_mag", "sim/flightmodel/position/mag_psi"),
        ("magvar", "sim/flightmodel/position/magnetic_variation"),
        ("phi", "sim/flightmodel/position/phi"))
BASE = 990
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
        if time.time() - XS_T.get("magvar", 0) < 1.0:
            # X-Plane's variation, positive west as MAGVAR (MAG = TRUE + VAR).
            fixdb.write("MAGVAR", round(XS["magvar"], 3))


def xs(n):
    return XS[n] if time.time() - XS_T.get(n, 0) < 1.0 else float("nan")


threading.Thread(target=reader, daemon=True).start()

# --------------------------------------------------- the branch's plugin ----
mav_module.stat = lambda _port: True     # a TCP port, not a device file
mav = mav_module.Mav(Parent(), port=a.port, baud=115200, options={"ahrs": True})
say("connected", a.port)
SEEN = {}
_recv = mav.conn.recv_match


def counted(*args, **kw):
    m = _recv(*args, **kw)
    if m is not None:
        SEEN[m.get_type()] = SEEN.get(m.get_type(), 0) + 1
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
    w.writerow(["t", "HEAD", "HEAD_old", "HEAD_bad", "MAGVAR", "true_mean", "xp_psi",
                "xp_psi_mag", "xp_magvar", "xp_phi", "head_minus_mag", "true_mean_minus_mag"])
    end = time.time() + a.seconds
    while time.time() < end:
        item = fixdb.get_raw_item("HEAD")
        hist = list(mav._data.get("HEAD", []))
        true_mean = float("nan")
        if hist:
            s = sum(math.sin(math.radians(x)) for x in hist)
            c = sum(math.cos(math.radians(x)) for x in hist)
            true_mean = math.degrees(math.atan2(s, c)) % 360
        head = item.value[0] if item.written else float("nan")
        mag, phi = xs("psi_mag"), xs("phi")
        row = [round(time.time() - T0, 2), head, item.old, item.bad, fixdb.read("MAGVAR")[0],
               round(true_mean, 2), round(xs("psi"), 2), round(mag, 2), round(xs("magvar"), 3),
               round(phi, 2), round(wrap180(head - mag), 2), round(wrap180(true_mean - mag), 2)]
        w.writerow(row)
        rows.append(row)
        time.sleep(0.2)
pump["on"] = False
STOPPED.set()
subscribe(0)

level = [r for r in rows if r[9] == r[9] and abs(r[9]) < 2 and r[10] == r[10]]
summary = dict(samples=len(rows), wings_level=len(level),
               head_written=sum(1 for r in rows if r[1] == r[1]),
               head_bad=sum(1 for r in rows if r[3]),
               head_minus_mag_median=statistics.median([r[10] for r in level]) if level else None,
               head_minus_mag_max=max((abs(r[10]) for r in level), default=None),
               true_mean_minus_mag_median=statistics.median([r[11] for r in level]) if level else None,
               messages=SEEN,
               headings=sorted({int(round(r[7] / 10.0) * 10) % 360 for r in level}),
               xp_magvar=[min((r[8] for r in rows if r[8] == r[8]), default=None),
                          max((r[8] for r in rows if r[8] == r[8]), default=None)])
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
say("summary:", json.dumps(summary))
os._exit(0)
