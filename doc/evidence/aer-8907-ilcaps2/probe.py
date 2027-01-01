"""ILCAPS2 (AER-8907): where the inner loop's heartbeat goes at a pause and
release. SITLBENCH1's rehearsal environment (rehearse.py: the standing
service's own code, the stand-in X-Plane and a private gateway from this
tree, on side ports), with the stand-in paused and released as xplane-bench
holds and releases a session. Three clocks are logged, all wall time:

  sitl.jsonl     SITL's own output on SERIAL2 (instance 41, TCP 6173): each
                 HEARTBEAT, and ATTITUDE's time_boot_ms (SITL's clock)
  gateway.jsonl  each fixed-wing HEARTBEAT the private gateway's inner loop
                 receives (InnerLoop.heartbeat, wrapped), and each run of the
                 MAVLink plugin's request_ids, with how long it took
  bridge.jsonl   each HEARTBEAT on SITL's SERIAL0 as the bridge receives it
  keys.csv       APCAPS, ILCAPS and ILENG with their old flags, at 5 Hz

    python3 probe.py <tree> <out> --binary <arduplane> --kit <AFC8b kit dir>
"""
import argparse
import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("tree")
ap.add_argument("out")
ap.add_argument("--binary", required=True)
ap.add_argument("--kit", required=True)
ap.add_argument("--hold-s", type=float, default=20.0, help="each pause")
ap.add_argument("--cycles", type=int, default=2)
ap.add_argument("--after-s", type=float, default=40.0, help="flown after each release")
a = ap.parse_args()
TREE, OUT = os.path.abspath(a.tree), os.path.abspath(a.out)
HERE = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(OUT, "bin"), exist_ok=True)
T0 = time.time()
LOG = open(os.path.join(OUT, "probe.log"), "a", buffering=1)
PAUSE = os.path.join(OUT, "PAUSED")
if os.path.exists(PAUSE):
    os.remove(PAUSE)


def now():
    return round(time.time() - T0, 3)


def say(*x):
    line = "%7.1f %s" % (time.time() - T0, " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


# ------------------------------------------- the service, on side ports ----
sys.path.insert(0, os.path.join(TREE, "src"))
sys.path.insert(0, os.path.join(TREE, "tools", "sitl_bench"))
import clutch  # noqa: E402
import sitlbench as sb  # noqa: E402

sb.BASE = OUT
sb.INSTANCE = 41
sb.SERIAL0 = 5760 + 10 * 41
sb.SERIAL1 = 5762 + 10 * 41
sb.HEALTH_URL = "http://127.0.0.1:9/health"          # refused: no session flies
sb.apply = lambda *_a, **_k: []                         # never the bench's files
for name in ("xplane_plane.json", "sitlbench.parm", "sr22.parm"):
    shutil.copyfile(os.path.join(TREE, "tools", "sitl_bench", name), os.path.join(OUT, "bin", name))
shutil.copyfile(os.path.join(a.kit, "plane.parm"), os.path.join(OUT, "bin", "plane.parm"))
if not os.path.exists(os.path.join(OUT, "arduplane")):
    os.symlink(os.path.abspath(a.binary), os.path.join(OUT, "arduplane"))
open(os.path.join(OUT, "mode"), "w").write("ours\n")


class Rehearsal(sb.Service):
    def make_relay(self):
        return clutch.Relay("127.0.0.1", status=os.path.join(OUT, "clutch.json"),
                            data_in=("127.0.0.1", 49101), sitl_cmd=("127.0.0.1", 49000),
                            sitl_data=("127.0.0.1", 49005), gateway_data=("127.0.0.1", 49111),
                            netfix=("127.0.0.1", 3499), xplane_port=49100)


for port in (49000, 49005, 49100, 49101, 49111):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        raise SystemExit("UDP %d busy: another stand-in or SITL kit runs" % port)
    finally:
        s.close()

total = 200 + a.cycles * (a.hold_s + a.after_s + 30)
fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_xplane.py"), str(total + 60),
                         "--drefs", os.path.join(OUT, "drefs.jsonl"), "--pause-file", PAUSE],
                        stdout=open(os.path.join(OUT, "fake.log"), "w"), stderr=subprocess.STDOUT)
svc = Rehearsal()


def bridge_tap():
    """SITL's SERIAL0 as the bridge receives it: each fixed-wing heartbeat,
    and whether the bridge wrote it to the pty in full (bridge.jsonl)."""
    from pymavlink.dialects.v20 import ardupilotmega as mav
    parser = mav.MAVLink(None)
    parser.robust_parsing = True
    out = open(os.path.join(OUT, "bridge.jsonl"), "a", buffering=1)
    up = svc.bridge.up
    put = up.put

    def tapped(data):
        put(data)
        for m in parser.parse_buffer(bytes(data)) or []:
            if m.get_type() == "HEARTBEAT" and m.type == mav.MAV_TYPE_FIXED_WING:
                out.write(json.dumps({"t": now(), "pending": len(up.pending),
                                      "dropped": up.dropped}) + "\n")
    up.put = tapped


bridge_tap()
threading.Thread(target=svc.run, daemon=True).start()
say("service up: base", OUT)

# --------------------------------------------- the private gateway ----
os.chdir(TREE)
import logging  # noqa: E402

_h = logging.FileHandler(os.path.join(OUT, "gateway.log"))
_h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
logging.getLogger().addHandler(_h)
logging.getLogger().setLevel(logging.INFO)
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
import fixgw.plugins.mavlink as mavlink  # noqa: E402
import fixgw.plugins.guidance as guidance  # noqa: E402
import fixgw.plugins.netfix as netfix  # noqa: E402
import fixgw.plugins.xplane as xplane  # noqa: E402
import fixgw.plugins.compute as compute  # noqa: E402
import fixgw.plugins.flightplan as flightplan  # noqa: E402

quorum.nodeid = 1
quorum.vote_key = "QVOTE1"
fixdb.init("src/fixgw/config/database.yaml")
while True:
    try:
        fixdb.get_raw_item("ZZLOADER")
        break
    except Exception:
        time.sleep(0.01)
plugins = [
    xplane.Plugin("xplane", {
        "ipaddress": "127.0.0.1", "udp_in": 49111, "udp_out": 49100, "dataref_hz": 20,
        "recv": {18: ["AOA", None, None, None, None, None, None, None]},
        "datarefs": {
            "ROLL": "sim/flightmodel/position/true_phi",
            "PITCH": "sim/flightmodel/position/true_theta",
            "HEAD": "sim/flightmodel/position/mag_psi",
            "TRACK": "sim/flightmodel/position/hpath",
            "ALT": "sim/cockpit2/gauges/indicators/altitude_ft_pilot",
            "VS": "sim/flightmodel/position/vh_ind_fpm",
            "IAS": "sim/flightmodel/position/indicated_airspeed",
            "TAS": ["sim/flightmodel/position/true_airspeed", 1.943844],
            "BARO": "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot",
            "LAT": "sim/flightmodel/position/latitude",
            "LONG": "sim/flightmodel/position/longitude",
            "GS": ["sim/flightmodel/position/groundspeed", 1.943844],
            "MAGVAR": "sim/flightmodel/position/magnetic_variation"},
        "autopilot": {"enabled": False}}, {}),
    mavlink.Plugin("mavlink", {
        "type": "serial", "port": os.path.join(OUT, "ttyFC"), "baud": 115200,
        "options": {"airspeed": False, "groundspeed": False, "gps": False, "ahrs": False,
                    "accel": False, "pressure": False, "autopilot": False,
                    "inner_loop": True}}, {}),
    guidance.Plugin("guidance", {}, {}),
    # the navigator, as the shipped configs have it (SITLNAV1's session)
    flightplan.Plugin("flightplan", {
        "CONFIGPATH": OUT, "state_file": os.path.join(OUT, "flightplan_state.json"),
        "restore_delay": 0.0, "rate_hz": 5, "turn_bank_deg": 15.0}, {}),
    compute.Plugin("compute", {"functions": [
        {"function": "select", "inputs": ["GPSSRC", "FPLCRS", "EXTCRS"], "valid": [None, "EXTTF"],
         "output": "GPSCRS", "require_leader": False},
        {"function": "select", "inputs": ["GPSSRC", "FPLXTK", "EXTXTK"], "valid": [None, "EXTTF"],
         "output": "XTRACK", "require_leader": False},
        {"function": "select", "inputs": ["GPSSRC", "FPLTF", "EXTTF"],
         "output": "GPSTF", "require_leader": False}]}, {}),
    netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1", "port": 3499,
                             "buffer_size": 1024, "timeout": 1.0}, {}),
]
# The gateway's side: every fixed-wing heartbeat the inner loop receives.
import fixgw.plugins.mavlink.inner_loop as il_mod  # noqa: E402

GW = open(os.path.join(OUT, "gateway.jsonl"), "a", buffering=1)
_hb = il_mod.InnerLoop.heartbeat


def heartbeat(self, custom_mode, armed):
    GW.write(json.dumps({"t": now(), "mode": custom_mode, "armed": bool(armed)}) + "\n")
    return _hb(self, custom_mode, armed)


il_mod.InnerLoop.heartbeat = heartbeat
mav_mod = sys.modules["fixgw.plugins.mavlink.Mav"]

_req = mav_mod.Mav.request_ids


def request_ids(self):
    t = now()
    _req(self)
    GW.write(json.dumps({"t": t, "request_ids_s": round(now() - t, 3)}) + "\n")


mav_mod.Mav.request_ids = request_ids
for p in plugins:
    p.start()
fixdb.write("GPSSRC", 0)
say("private gateway up: netfix 3499")

for _ in range(50):                 # the netfix server starts on its own thread
    try:
        nf = socket.create_connection(("127.0.0.1", 3499))
        break
    except OSError:
        time.sleep(0.2)
else:
    raise SystemExit("no netfix on 3499")
nf.settimeout(3)
nfile = nf.makefile("rwb", buffering=0)


def q(line):
    nfile.write((line + "\n").encode())
    return nfile.readline().decode().strip()


def r(k):
    return q("@r" + k).split(";")[1]


# ------------------------------------------ SITL's side, on SERIAL2 ----
def sitl_tap():
    from pymavlink import mavutil
    out = open(os.path.join(OUT, "sitl.jsonl"), "a", buffering=1)
    while True:
        try:
            c = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % (5763 + 10 * sb.INSTANCE),
                                           source_system=254, retries=1)
            c.wait_heartbeat(timeout=30)
            c.mav.request_data_stream_send(c.target_system, c.target_component,
                                           mavutil.mavlink.MAV_DATA_STREAM_EXTRA1, 10, 1)
            last_att = 0.0
            while True:
                m = c.recv_match(type=["HEARTBEAT", "ATTITUDE"], blocking=True, timeout=5)
                if m is None:
                    continue
                if m.get_type() == "HEARTBEAT":
                    if m.type == mavutil.mavlink.MAV_TYPE_FIXED_WING:
                        out.write(json.dumps({"t": now(), "msg": "HEARTBEAT",
                                              "mode": m.custom_mode}) + "\n")
                elif time.time() - last_att >= 0.1:
                    last_att = time.time()
                    out.write(json.dumps({"t": now(), "msg": "ATTITUDE",
                                          "boot_ms": m.time_boot_ms}) + "\n")
        except Exception as e:
            out.write(json.dumps({"t": now(), "msg": "tap: %s" % e}) + "\n")
            time.sleep(1)


threading.Thread(target=sitl_tap, daemon=True).start()


# ------------------------------------------------- the keys at 5 Hz ----
KEYS = ("APCAPS", "ILCAPS", "ILENG", "ILMSG", "APMSG")


def key(k):
    v = fixdb.get_raw_item(k).value       # value, annun, old, bad, fail, secfail
    return v[0], int(v[2])


rows = []


def key_log():
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "paused"] + [x for k in KEYS for x in (k, k + "_old")])
        while True:
            vals = [key(k) for k in KEYS]
            row = [now(), int(os.path.exists(PAUSE))] + [x for v in vals for x in v]
            rows.append(row)
            w.writerow(row)
            f.flush()
            time.sleep(0.2)


threading.Thread(target=key_log, daemon=True).start()


def offered():
    v, old = key("APCAPS")
    return "AP" in str(v).split(",") and not old


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        if pred():
            say("ok:", what)
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what)
    return False


events = []
try:
    if not until(offered, 180, "APCAPS offers AP"):
        raise SystemExit
    time.sleep(15)
    for n in range(a.cycles):
        open(PAUSE, "w").close()
        events.append({"t": now(), "event": "pause"})
        say("pause", n + 1)
        time.sleep(a.hold_s)
        os.remove(PAUSE)
        events.append({"t": now(), "event": "release"})
        say("release", n + 1)
        time.sleep(a.after_s)
finally:
    json.dump({"events": events}, open(os.path.join(OUT, "events.json"), "w"), indent=1)
    svc.stop = True
    time.sleep(3)
    for p in plugins:
        try:
            p.shutdown()
        except Exception as e:
            say("shutdown", p.name, e)
    fake.terminate()
    svc.sitl.stop()
    say("done")
    os._exit(0)
