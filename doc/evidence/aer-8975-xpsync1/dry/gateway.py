"""XPSYNC1 rehearsal (AER-8975): a private gateway for drive.py --dry.

This branch's database, its xplane plugin with the autopilot adapter targets
only (``commands: false``, as the bench's ours loads it) and the NAV radios,
and a netfix server, in one process, aimed at fake_xplane.py. The sim's
latitude and longitude go to position slot 1, and this script copies them to
LAT and LONG at 10 Hz, standing in for compute's position select.

    gateway.py <fixgw-tree> <outdir> [--xp-port 49100] [--udp-in 49111]
               [--netfix-port 3591] [--max-s S]
"""
import argparse
import os
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--xp-port", type=int, default=49100)
ap.add_argument("--udp-in", type=int, default=49111)
ap.add_argument("--netfix-port", type=int, default=3591)
ap.add_argument("--max-s", type=float, default=900)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
ev = open(os.path.join(a.out, "gateway.log"), "a", buffering=1)


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    ev.write(line + "\n")
    print(line, flush=True)


os.chdir(a.src)
sys.path.insert(0, os.path.join(a.src, "src"))
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
import fixgw.plugins.netfix as netfix  # noqa: E402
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

xcfg = {"ipaddress": "127.0.0.1", "udp_in": a.udp_in, "udp_out": a.xp_port,
        "dataref_hz": 10,
        "datarefs": {
            "GPS1LAT": "sim/flightmodel/position/latitude",
            "GPS1LONG": "sim/flightmodel/position/longitude",
            "HEAD": "sim/flightmodel/position/mag_psi",
            "IAS": "sim/flightmodel/position/indicated_airspeed",
            "ALT": "sim/cockpit2/gauges/indicators/altitude_ft_pilot",
            "GPS1TALT": ["sim/flightmodel/position/elevation", 3.28084],
            "NAV1CDI": ["sim/cockpit/radios/nav1_hdef_dot", 0.4],
            "NAV2CDI": ["sim/cockpit/radios/nav2_hdef_dot", 0.4],
            "NAV1TF": "sim/cockpit/radios/nav1_fromto",
            "NAV2TF": "sim/cockpit/radios/nav2_fromto",
            "VOR1BRG": "sim/cockpit2/radios/indicators/nav1_bearing_deg_mag",
            "VOR2BRG": "sim/cockpit2/radios/indicators/nav2_bearing_deg_mag"},
        "autopilot": {"enabled": True, "commands": False},
        "nav": {"enabled": True, "radios": [1, 2], "frequency_scale": 10.0}}
xpl = xplane.Plugin("xplane", xcfg, {})
nfx = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                               "port": a.netfix_port, "buffer_size": 1024,
                               "timeout": 1.0}, {})
xpl.start()
nfx.start()
log("gateway: netfix 127.0.0.1:%d, xplane udp_in %d -> 127.0.0.1:%d"
    % (a.netfix_port, a.udp_in, a.xp_port))
t0 = time.time()
last = 0.0
try:
    while not os.path.exists(STOP) and time.time() - t0 < a.max_s:
        if time.time() - last > 10:
            last = time.time()
            log("bus", " ".join("%s=%s" % (k, fixdb.read(k)[0]) for k in (
                "NAV1CRS", "NAV1CDI", "NAV1TF", "HEADBUG", "BARO", "ALT", "APENG")))
        for k in ("LAT", "LONG"):
            fixdb.write(k, fixdb.read("GPS1" + k)[0])
        time.sleep(0.1)
finally:
    nfx.shutdown()
    xpl.shutdown()
    log("gateway: stopped")
