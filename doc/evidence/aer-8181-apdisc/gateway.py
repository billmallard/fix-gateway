"""AER-8181 (APDISC1): the gateway half of the bench run.

Runs this fix-gateway branch's database, its xplane plugin (the autopilot
adapter on, BTN30 standing in for the stick's disconnect switch, on a spare
udp_in) and a netfix server on a private loopback port, in one process. The
bench's own fixgw, its config, its checkout and pyEfis are not touched:
drive.py connects to this gateway, not to the bench's.

Usage: gateway.py <fixgw-tree> <outdir> [--xp HOST] [--xp-port N]
                  [--udp-in N] [--netfix-port N] [--max-s S]
Stops on <outdir>/STOP or after --max-s.
"""
import argparse
import os
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--xp", default="10.110.10.167")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--udp-in", type=int, default=49033)   # the bench fixgw has 49001
ap.add_argument("--netfix-port", type=int, default=3491)  # the bench fixgw has 3490
ap.add_argument("--max-s", type=float, default=2700)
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

xcfg = {"ipaddress": a.xp, "udp_in": a.udp_in, "udp_out": a.xp_port,
        "dataref_hz": 10,
        # IAS and altitude only, for the log. This gateway is private:
        # nothing else reads these keys.
        "datarefs": {"IAS": "sim/flightmodel/position/indicated_airspeed",
                     "ALT": "sim/flightmodel/misc/h_ind"},
        "autopilot": {"enabled": True, "disc_switch": "BTN30",
                      "raw_log": os.path.join(a.out, "raw.jsonl")}}
xpl = xplane.Plugin("xplane", xcfg, {})
nfx = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                               "port": a.netfix_port, "buffer_size": 1024,
                               "timeout": 1.0}, {})
xpl.start()
nfx.start()
head = open(os.path.join(a.src, "HEAD_SHA")).read().strip() \
    if os.path.exists(os.path.join(a.src, "HEAD_SHA")) else "?"
log("gateway: fix-gateway", head, "netfix 127.0.0.1:%d, xplane udp_in %d -> %s:%d"
    % (a.netfix_port, a.udp_in, a.xp, a.xp_port))

t0 = time.time()
last = 0.0
try:
    while not os.path.exists(STOP) and time.time() - t0 < a.max_s:
        if time.time() - last > 10:
            last = time.time()
            log("bus", " ".join("%s=%s" % (k, fixdb.read(k)[0])
                                for k in ("APENG", "APDISC", "APDISCSRC", "APLAT", "APVERT", "IAS", "ALT")))
        time.sleep(0.5)
finally:
    nfx.shutdown()
    xpl.shutdown()
    log("gateway: stopped")
