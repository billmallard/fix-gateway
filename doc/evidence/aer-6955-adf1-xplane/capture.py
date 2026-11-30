"""AER-6955 (ADF1): this branch's ADF wiring against a live X-Plane.

Runs on the Beelink inside a sim-bench session, as sim_follow.py's start
hook. It does not touch the bench's own fixgw, its config or its checkout:
it loads this branch's database and runs this branch's xplane plugin (ADF
adapter on, on a spare udp_in) and compute plugin in this process, so the
bus it logs is the shipped wiring and nothing else. Beside it, a second
socket reads X-Plane's own ADF indicator datarefs: the needle X-Plane draws.

Steps, by phase (column `phase` in capture.csv):
  probe   read the sim's adf1_frequency_hz raw, pick frequency_scale
  tune    ADF to ON (DREF), then ADF1FREQ = 209.0 on the BUS: the
          adapter's tune path must put HGT (Hunter Liggett NDB, 209 kHz,
          NASR 35.96117 -121.18917) on the sim
  adf     log
  ant     sim ADF to ANT: ADF1RB and ADF1BRG must read fail
  off     sim ADF to OFF: the same
  adf2    back to ON
  detune  ADF1FREQ = 400.0 on the bus: no NDB there, ADF1RB must read bad
  pass    ADF1FREQ = 209.0 again; log through station passage to the end
The sim's ADF power and frequency are put back as they were at the end.

Usage: capture.py <srcdir> <outdir> [--max-s 2400] [--xp HOST --xp-port N]
"""
import argparse
import csv
import math
import os
import socket
import struct
import sys
import threading
import time

XP = ("10.110.10.167", 49000)
UDP_IN = 49031                      # the harness plugin's own port; fixgw has 49001
HGT = (35.96116666, -121.18916666)  # NASR 2613
HGT_KHZ, DETUNE_KHZ = 209.0, 400.0

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--max-s", type=float, default=2400)
ap.add_argument("--xp", default=XP[0], help="X-Plane host (the bench's, by default)")
ap.add_argument("--xp-port", type=int, default=XP[1])
ap.add_argument("--hold-scale", type=float, default=1.0, help="dry runs: shorten the phases")
a = ap.parse_args()
XP = (a.xp, a.xp_port)
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
ev = open(os.path.join(a.out, "capture.log"), "a", buffering=1)


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    ev.write(line + "\n")
    print(line, flush=True)


# --- X-Plane, directly: the indicator the sim draws ------------------------
RAW = ["sim/cockpit2/radios/indicators/adf1_relative_bearing_deg",
       "sim/cockpit2/radios/indicators/adf1_bearing_deg_mag",
       "sim/cockpit2/radios/actuators/adf1_frequency_hz",
       "sim/cockpit2/radios/actuators/adf1_power",
       "sim/cockpit2/radios/indicators/adf1_nav_id[0]",
       "sim/cockpit2/radios/indicators/adf1_nav_id[1]",
       "sim/cockpit2/radios/indicators/adf1_nav_id[2]",
       "sim/flightmodel/position/mag_psi",
       "sim/flightmodel/position/latitude",
       "sim/flightmodel/position/longitude",
       "sim/flightmodel/position/magnetic_variation",
       "sim/cockpit/radios/adf1_freq_hz"]
SHORT = ["xp_rb", "xp_brg_mag", "xp_freq_raw", "xp_power", "xp_id0", "xp_id1",
         "xp_id2", "xp_mag_psi", "xp_lat", "xp_lon", "xp_magvar", "xp_freq_old_raw"]
xp = {}
quit_ = threading.Event()
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 0))
sock.settimeout(0.5)


def rref(hz):
    for i, p in enumerate(RAW):
        sock.sendto(struct.pack("<4sxii400s", b"RREF", hz, i, p.encode()), XP)


def dref(path, val):
    sock.sendto(struct.pack("<4sxf500s", b"DREF", float(val), path.encode()), XP)
    log("DREF", path, val)


def xp_rx():
    last = 0
    while not quit_.is_set():
        if time.time() - last > 5:
            rref(10)
            last = time.time()
        try:
            d, _ = sock.recvfrom(4096)
        except socket.timeout:
            continue
        if d[:4] != b"RREF":
            continue
        for k in range(5, len(d) - 7, 8):
            i, v = struct.unpack("<if", d[k:k + 8])
            if 0 <= i < len(RAW):
                xp[i] = (time.time(), v)
    rref(0)


def xv(i):
    t, v = xp.get(i, (0, None))
    return v if time.time() - t < 2 else None


threading.Thread(target=xp_rx, daemon=True).start()
t0 = time.time()


def stopping():
    return os.path.exists(STOP) or time.time() - t0 > a.max_s


log("waiting for X-Plane's ADF datarefs")
while not stopping() and any(xv(i) is None for i in (0, 2, 3, 7)):
    time.sleep(0.5)
if stopping():
    log("X-Plane never answered; nothing driven")
    quit_.set()
    sys.exit(0)
time.sleep(2)
orig_power, orig_freq = xv(3), xv(2)
log("probe: raw adf1_frequency_hz", orig_freq, "adf1_freq_hz (old)", xv(11),
    "adf1_power", orig_power, "nav_id[0..2]", xv(4), xv(5), xv(6))
scale = 1.0 if orig_freq < 2000 else 0.01
log("probe: frequency_scale", scale, "(raw", orig_freq, "->", orig_freq * scale, "kHz)")

# --- this branch's bus --------------------------------------------------------
os.chdir(a.src)
sys.path.insert(0, os.path.join(a.src, "src"))
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
from fixgw import cfg  # noqa: E402
import fixgw.plugins.compute as compute  # noqa: E402
import fixgw.plugins.xplane as xplane  # noqa: E402

quorum.nodeid = 1
quorum.vote_key = "QVOTE1"
fixdb.init("src/fixgw/config/database.yaml")
while True:
    try:
        fixdb.get_raw_item("ZZLOADER")
        break
    except Exception:
        time.sleep(0.01)
with open("src/fixgw/config/connections/compute.yaml") as f:
    cc, meta = cfg.from_yaml(f.read(), metadata=True)
comp = compute.Plugin("compute", cc["compute"], meta)
xcfg = {"ipaddress": XP[0], "udp_in": UDP_IN, "udp_out": XP[1],
        "dataref_hz": 10,
        # the bench's standing HEAD row; nothing else, so this harness writes
        # no position, attitude or guidance anywhere
        "datarefs": {"HEAD": "sim/flightmodel/position/mag_psi"},
        "adf": {"enabled": True, "frequency_scale": scale}}
xpl = xplane.Plugin("xplane", xcfg, {})
comp.start()
xpl.start()
fixdb.write("BRG2SRC", 4)
log("harness: fix-gateway", open(os.path.join(a.src, "HEAD_SHA")).read().strip(),
    "plugins up, BRG2SRC=4")

BUS = ["ADF1RB", "ADF1BRG", "ADF1FREQ", "ADF1MODE", "HEAD", "BRG2"]


def bus(k):
    r = fixdb.read(k)
    fl = "".join(c for c, on in zip("obfs", r[2:6]) if on)
    return r[0], fl


def gc_bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def gc_nm(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    c = (math.sin(p1) * math.sin(p2)
         + math.cos(p1) * math.cos(p2) * math.cos(math.radians(lon2 - lon1)))
    return 3440.065 * math.acos(max(-1.0, min(1.0, c)))


phase = ["probe"]
f = open(os.path.join(a.out, "capture.csv"), "w", newline="")
w = csv.writer(f)
w.writerow(["utc", "phase"] + SHORT + ["nasr_brg_true", "nasr_nm"]
           + [f"{k}{s}" for k in BUS for s in ("", "_flags")])


def recorder():
    while not quit_.is_set():
        vals = [xv(i) for i in range(len(RAW))]
        lat, lon = vals[8], vals[9]
        g = ("", "")
        if lat is not None and lon is not None:
            g = (round(gc_bearing(lat, lon, *HGT), 2), round(gc_nm(lat, lon, *HGT), 2))
        row = [time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + ".%dZ" % int(time.time() % 1 * 10),
               phase[0]] + ["" if v is None else round(v, 4) for v in vals] + list(g)
        for k in BUS:
            v, fl = bus(k)
            row += [round(v, 3), fl]
        w.writerow(row)
        f.flush()
        time.sleep(0.2)


threading.Thread(target=recorder, daemon=True).start()


def hold(name, secs):
    phase[0] = name
    log("phase", name, "for", secs, "s;",
        " ".join("%s=%s/%s" % ((k,) + bus(k)) for k in BUS))
    end = time.time() + secs * a.hold_scale
    while time.time() < end and not stopping():
        time.sleep(0.5)
    log("phase", name, "end;", " ".join("%s=%s/%s" % ((k,) + bus(k)) for k in BUS),
        "xp rb", xv(0), "xp brg", xv(1), "xp freq", xv(2), "xp power", xv(3))


POWER = "sim/cockpit2/radios/actuators/adf1_power"
try:
    hold("probe", 5)
    dref(POWER, 2)
    time.sleep(1)
    fixdb.write("ADF1FREQ", HGT_KHZ)
    log("bus ADF1FREQ <-", HGT_KHZ)
    hold("tune", 10)
    hold("adf", 120)
    dref(POWER, 1)
    hold("ant", 20)
    dref(POWER, 0)
    hold("off", 15)
    dref(POWER, 2)
    hold("adf2", 30)
    fixdb.write("ADF1FREQ", DETUNE_KHZ)
    log("bus ADF1FREQ <-", DETUNE_KHZ)
    hold("detune", 25)
    fixdb.write("ADF1FREQ", HGT_KHZ)
    log("bus ADF1FREQ <-", HGT_KHZ)
    hold("pass", a.max_s)
finally:
    phase[0] = "restore"
    try:
        fixdb.write("ADF1FREQ", orig_freq * scale)
        time.sleep(1.5)
    except Exception as e:
        log("restore via bus failed", e)
    dref("sim/cockpit2/radios/actuators/adf1_frequency_hz", orig_freq)
    dref(POWER, orig_power)
    time.sleep(1)
    log("restored: xp freq", xv(2), "xp power", xv(3))
    quit_.set()
    xpl.shutdown()
    comp.shutdown()
    log("done")
