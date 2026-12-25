"""SITLBENCH1 rehearsal (AER-8757): the standing service's own code
(tools/sitl_bench: Service, Sitl, Bridge, clutch.Relay) against the stand-in
X-Plane (fake_xplane.py) and a private gateway from this tree, all on side
ports beside the running bench gateway, which it never touches:

    stand-in X-Plane 127.0.0.1:49100  --DATA-->  relay 127.0.0.1:49101
    relay  --DATA-->  SITL 127.0.0.1:49005 and the private gateway's udp_in 49111
    SITL   --DREF-->  relay 127.0.0.1:49000  --clutch-->  stand-in 49100
    SITL SERIAL0 (instance 41)  <--bridge pty-->  the private gateway's mavlink
    the relay reads ILENG on the private gateway's netfix, 127.0.0.1:3499

The switch is not exercised here (``apply`` is a no-op): the tests cover it,
and the bench's own files are the bench's. The sequence, over netfix as the
Tessera writes it: AP offered, AP (clutch in), DISC (clutch out), the stand-in
quiet for 30 s (X-Plane quits), back, AP again, AP again (the Tessera's disconnect).

    python3 rehearse.py <tree> <out> --binary <arduplane> --kit <AFC8b kit dir>
"""
import argparse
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
ap.add_argument("--quiet-s", type=float, default=30.0)
ap.add_argument("--env-only", type=float, default=0.0,
                help="no sequence: hold the environment up this long, for drive.py --no-panel")
a = ap.parse_args()
TREE, OUT = os.path.abspath(a.tree), os.path.abspath(a.out)
HERE = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(OUT, "bin"), exist_ok=True)
T0 = time.time()
LOG = open(os.path.join(OUT, "rehearse.log"), "a", buffering=1)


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

total = max(240 + a.quiet_s, a.env_only)
fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_xplane.py"), str(total + 60),
                         "--drefs", os.path.join(OUT, "drefs.jsonl"),
                         ] + ([] if a.env_only else ["--quiet", "%d,%d" % (150, 150 + a.quiet_s)]),
                        stdout=open(os.path.join(OUT, "fake.log"), "w"), stderr=subprocess.STDOUT)
svc = Rehearsal()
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


seq = [0]


def press(verb):
    seq[0] += 1
    q("@wAPCMD;%d %s" % (seq[0], verb))
    say("press", verb)


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        try:
            if pred():
                say("ok:", what)
                return True
        except Exception:
            pass
        time.sleep(0.2)
    say("TIMEOUT:", what)
    return False


def clutch_state():
    try:
        return json.load(open(os.path.join(OUT, "clutch.json")))["clutch"]
    except Exception:
        return None


def mark(name):
    marks.append({"t": round(time.time() - T0, 2), "fake_t": None, "name": name,
                  "status": json.load(open(os.path.join(OUT, "status.json"))),
                  "clutch": json.load(open(os.path.join(OUT, "clutch.json"))),
                  "keys": {k: q("@r" + k) for k in ("ILENG", "ILCAPS", "ILMSG", "APENG",
                                                    "APCAPS", "APMSG", "APLAT", "AOA")}})
    say("MARK", name, json.dumps(marks[-1]["keys"]))


marks, steps = [], []


def step(name, ok, **kw):
    steps.append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)


try:
    if a.env_only:
        say("environment up for %d s: drive.py --base %s --netfix-port 3499 --no-panel"
            % (a.env_only, OUT))
        time.sleep(a.env_only)
        raise SystemExit
    step("AP offered", until(lambda: "AP" in r("APCAPS").split(","), 120, "APCAPS offers AP"),
         caps=r("APCAPS"), ilcaps=r("ILCAPS"))
    step("AOA through the relay", until(lambda: abs(float(r("AOA")) - 4.5) < 0.01, 10, "AOA 4.5"))
    mark("idle, AP offered")
    step("clutch out before AP", clutch_state() == "out")
    q("@wHEADBUG;348")
    q("@wALTSEL;8000")
    press("AP")
    step("AP engaged", until(lambda: r("APENG") == "True" and r("ILENG") == "True", 10, "engaged"))
    step("clutch in on ILENG", until(lambda: clutch_state() == "in", 5, "clutch in"))
    time.sleep(10)
    mark("engaged")
    press("DISC")
    step("disconnected", until(lambda: r("APENG") == "False", 5, "APENG false"))
    step("clutch out on DISC", until(lambda: clutch_state() == "out", 5, "clutch out"))
    time.sleep(8)
    mark("after DISC")
    end_quiet = T0 + 150 + a.quiet_s
    until(lambda: time.time() > T0 + 155, 200, "the stand-in quiet")
    time.sleep(max(0, (T0 + 150 + a.quiet_s - 8) - time.time()))
    mark("stand-in quiet")
    step("AP not offered while X-Plane is gone",
         "AP" not in r("APCAPS").split(","), caps=r("APCAPS"), ilmsg=r("ILMSG"))
    until(lambda: time.time() > end_quiet, 60, "the stand-in back")
    step("AP offered again", until(lambda: "AP" in r("APCAPS").split(","), 90, "APCAPS again"),
         caps=r("APCAPS"))
    press("AP")
    step("AP engaged again", until(lambda: r("ILENG") == "True", 10, "engaged again"))
    step("clutch in again", until(lambda: clutch_state() == "in", 5, "clutch in again"))
    time.sleep(5)
    press("AP")                     # AP while engaged: the Tessera's disconnect
    step("clutch out again", until(lambda: clutch_state() == "out", 5, "clutch out again"))
    time.sleep(3)
    mark("end")
finally:
    json.dump({"steps": steps, "marks": marks}, open(os.path.join(OUT, "summary.json"), "w"),
              indent=1)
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
