"""AER-8254 (FUELT2) sim-bench driver: set X-Plane's two tanks to a series of
contents, and at each step record X-Plane's own tank quantity, FUELQ1/FUELQ2
on two private gateways (this branch, which takes the profile's unusable fuel
off, and dev, which writes contents) and an x11grab of each gateway's private
pyEfis.  Restores the tanks it found at the end.

Usage: drive.py <dir> [--xp 10.110.10.167] [--xp-port 49000]
         [--own-port 49046] [--steps 42,20,4,3,2]

Stops on <dir>/STOP.  Writes <dir>/steps.csv, <dir>/drive.log and
<dir>/frames/<step>_<side>.png.
"""
import argparse
import os
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fgw-br", "src"))
from fixgw.netfix import Client  # noqa: E402

GAL_PER_KG = 0.367437          # the shipped xplane.yaml's FUELQn scale
QTY = "sim/cockpit2/fuel/fuel_quantity[%d]"
SET = "sim/flightmodel/weight/m_fuel[%d]"
SIDES = (("br", 3594, ":17"), ("dev", 3595, ":18"))
KEYS = ("FUELQ1", "FUELQ2", "FUELQT")

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--xp", default="10.110.10.167")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--own-port", type=int, default=49046)
ap.add_argument("--steps", default="42,20,4,3,2")
a = ap.parse_args()
D = a.dir
os.makedirs(os.path.join(D, "frames"), exist_ok=True)
logf = open(os.path.join(D, "drive.log"), "a")


def log(msg):
    logf.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg))
    logf.flush()


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", a.own_port))
sock.settimeout(0.2)
xp = (a.xp, a.xp_port)
sim = {}


def subscribe(hz):
    for n in (0, 1):
        sock.sendto(b"RREF\0" + struct.pack("<ii", hz, 900 + n)
                    + (QTY % n).encode().ljust(400, b"\0"), xp)


def dref(path, value):
    sock.sendto(b"DREF\0" + struct.pack("<f", value) + path.encode().ljust(500, b"\0"), xp)


def pump(seconds):
    """Read RREF replies for *seconds*; sim[n] is tank n in gal."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            d, _ = sock.recvfrom(2048)
        except socket.timeout:
            continue
        if d[:4] != b"RREF":
            continue
        body = d[5:]
        for k in range(0, len(body) - 7, 8):
            idx, v = struct.unpack_from("<if", body, k)
            if idx in (900, 901):
                sim[idx - 900] = v * GAL_PER_KG


clients = {}


def bus(side, port):
    """{key: (value, flags)} from one private gateway, plus FUELQ1.Max."""
    c = clients.get(side)
    try:
        if c is None:
            c = Client("127.0.0.1", port)
            c.connect()
            clients[side] = c
        out = {k: tuple(c.read(k)[1:3]) for k in KEYS}
        out["FUELQ1.Max"] = tuple(c.read("FUELQ1.Max")[1:3])
        return out
    except Exception as e:
        log("netfix %s: %r" % (side, e))
        clients.pop(side, None)
        return None


def grab(name, disp):
    path = os.path.join(D, "frames", name + ".png")
    for _ in range(2):        # the first grab after a change can be stale
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                        "-video_size", "1920x1080", "-i", disp, "-frames:v", "1", path],
                       timeout=30)
        time.sleep(1)
    return path


csv = open(os.path.join(D, "steps.csv"), "a")
csv.write("utc,step,set_gal,xp_tank1_gal,xp_tank2_gal,"
          + ",".join("%s_%s,%s_%s_flags" % (s, k, s, k) for s, _, _ in SIDES for k in KEYS)
          + ",br_FUELQ1.Max,dev_FUELQ1.Max\n")


def record(step, gal):
    pump(1.0)
    row = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), step, "%s" % gal,
           "%.3f" % sim.get(0, float("nan")), "%.3f" % sim.get(1, float("nan"))]
    reads = {s: bus(s, p) or {} for s, p, _ in SIDES}
    for s, _, _ in SIDES:
        for k in KEYS:
            v, f = reads[s].get(k, ("", "missing"))
            row += [str(v), str(f)]
    row += [str(reads[s].get("FUELQ1.Max", ("", ""))[0]) for s, _, _ in SIDES]
    csv.write(",".join(row) + "\n")
    csv.flush()
    log("step %s: X-Plane %s gal; br FUELQ1 %s; dev FUELQ1 %s"
        % (step, row[3], reads["br"].get("FUELQ1"), reads["dev"].get("FUELQ1")))
    for s, _, disp in SIDES:
        grab("%s_%s" % (step, s), disp)


log("drive: start, steps %s" % a.steps)
subscribe(5)
t_end = time.time() + 300
while time.time() < t_end and not stopped():
    pump(2.0)
    live = all((bus(s, p) or {}).get("FUELQ1", ("", "x"))[1] == "" for s, p, _ in SIDES)
    if len(sim) == 2 and live:
        break
    subscribe(5)
else:
    log("drive: X-Plane or a gateway never went live (sim %r); not driving" % sim)
    sys.exit(1)
orig = dict(sim)
log("drive: live; X-Plane tanks %.3f / %.3f gal" % (orig[0], orig[1]))
record("start", "")
try:
    for gal in [float(x) for x in a.steps.split(",")]:
        if stopped():
            break
        for _ in range(3):
            dref(SET % 0, gal / GAL_PER_KG)
            dref(SET % 1, gal / GAL_PER_KG)
            pump(0.3)
        for _ in range(20):
            pump(0.5)
            if all(abs(sim.get(n, -99) - gal) < 0.05 for n in (0, 1)):
                break
        else:
            log("step %g: X-Plane reads %r, not %g" % (gal, sim, gal))
        time.sleep(3)
        record("%ggal" % gal, gal)
finally:
    for _ in range(3):
        dref(SET % 0, orig[0] / GAL_PER_KG)
        dref(SET % 1, orig[1] / GAL_PER_KG)
        pump(0.5)
    pump(3.0)
    log("drive: restored; X-Plane tanks now %.3f / %.3f gal" % (sim.get(0, -1), sim.get(1, -1)))
    record("restored", "")
    subscribe(0)
log("drive: done")
