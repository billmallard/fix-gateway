"""The gateway never arms ArduPlane (AFC7b, AER-5898; Bill's ruling).

On dev the plugin armed ArduPlane by itself whenever the pre-arm checks
passed and its status was not ARMED: at start, after a link loss, and after
a disarm in any mode it had no name for. A forced disarm in FBWA was
re-armed within a second. Arming gates the throttle.

Two cases, ArduPlane's armed flag read from its own heartbeats on the
transmitter link, which the plugin does not share:

  P. power-up: the pre-arm checks pass with the plugin connected. ArduPlane
     must stay disarmed for 10 s, and MAVSTATE read DISARMED. The
     transmitter then arms it, and MAVSTATE must read ARMED.
  F. in flight in FBWA, the transmitter forces a disarm. ArduPlane must stay
     disarmed for 10 s. MAVSTATE reads ERROR there, as for any mode the
     plugin has no name for.

AFC7 end to end: ArduPlane SITL, the real mavlink plugin in the real fixgw
server, a netfix client as the control head, a second MAVLink link as the
pilot's RC transmitter.

usage: disarm.py <fix-gateway tree> <out dir>
Run with pymavlink on PYTHONPATH. The autopilot's side is recorded in
<out>/fc.tlog, the plugin's in <out>/gcs.tlog.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

from pymavlink import mavutil

TREE = os.path.abspath(sys.argv[1])
OUT = os.path.abspath(sys.argv[2])
HERE = os.path.abspath(os.path.dirname(__file__))
INSTANCE = 10
SERIAL0, SERIAL1 = 5760 + 10 * INSTANCE, 5762 + 10 * INSTANCE
HOME = "34.4258,-119.8403,3,250"     # KSBA, runway 25 heading
WP = (34.4400, -119.9200, "WPT1")    # about 8 km west-northwest

os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    p = os.path.join(OUT, f)
    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
log = open(os.path.join(OUT, "session.log"), "w")


def say(*a):
    line = "%.3f %s" % (time.time(), " ".join(str(x) for x in a))
    print(line, flush=True)
    log.write(line + "\n")
    log.flush()


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


procs = []


def cleanup():
    for p in procs:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            pass


import atexit  # noqa: E402

atexit.register(cleanup)

# --- SITL -----------------------------------------------------------------
run = os.path.join(OUT, "sitl")
os.makedirs(run)
sitl = subprocess.Popen(
    [os.path.join(HERE, "arduplane"), "-w", "-M", "plane", "-O", HOME,
     "--defaults", os.path.join(HERE, "plane.parm"), "-I", str(INSTANCE)],
    cwd=run, stdout=open(run + "/sitl.log", "w"), stderr=subprocess.STDOUT,
    start_new_session=True)
procs.append(sitl)
time.sleep(2)

# --- bridge (plugin side is SERIAL0, so SITL starts once it connects) -------
link = os.path.join(OUT, "ttyFC")
ctl = os.path.join(OUT, "ctl")
os.makedirs(ctl)
bridge = subprocess.Popen(
    [sys.executable, os.path.join(HERE, "bridge.py"), str(SERIAL0), link,
     os.path.join(OUT, "fc.tlog"), ctl, os.path.join(OUT, "gcs.tlog")],
    stdout=open(OUT + "/bridge.log", "w"), stderr=subprocess.STDOUT,
    start_new_session=True)
procs.append(bridge)
for _ in range(50):
    if os.path.lexists(link):
        break
    time.sleep(0.1)

# --- the transmitter link --------------------------------------------------
time.sleep(1)
rc = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % SERIAL1, source_system=250)
rc.wait_heartbeat(timeout=60)
say("rc link up, target", rc.target_system, rc.target_component)


def set_param(name, value):
    rc.mav.param_set_send(rc.target_system, rc.target_component,
                          name.encode(), float(value),
                          mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
    m = rc.recv_match(type="PARAM_VALUE", blocking=True, timeout=5)
    say("param", name, value, "->", m and (m.param_id, m.param_value))


def rc_mode(mode):
    """What a mode switch on the transmitter does: a mode change the
    head did not ask for."""
    num = {v: k for k, v in mavutil.mode_mapping_apm.items()}[mode]
    rc.mav.command_long_send(rc.target_system, rc.target_component,
                             mavutil.mavlink.MAV_CMD_DO_SET_MODE, 0,
                             mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                             num, 0, 0, 0, 0, 0)
    say("RC: mode", mode)


def rc_hb():
    m = rc.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
    while m is not None and m.get_srcSystem() != rc.target_system:
        m = rc.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
    return m


set_param("TKOFF_ALT", 300)
set_param("TKOFF_THR_MAX", 100)

# --- fixgw ---------------------------------------------------------------
nf = free_tcp()
cfg = os.path.join(OUT, "config")
shutil.copytree(os.path.join(TREE, "src/fixgw/config"), cfg)
open(cfg + "/preferences.yaml.custom", "w").write(
    "enabled:\n  MAVLINK: true\n  DEMO: false\n  STATE_PERSIST: false\n"
    "  FLIGHTPLAN: false\n  COMPUTE: false\n  XPLANE: false\n")


def edit(f, a, b):
    p = cfg + "/connections/" + f
    x = open(p).read()
    assert x.count(a) == 1, (f, a)
    open(p, "w").write(x.replace(a, b))


edit("netfix.yaml", "port: 3490", "port: %d" % nf)
edit("mavlink.yaml", "port: /dev/ttyACM0", "port: %s" % link)
env = dict(os.environ, PYTHONPATH=os.path.join(TREE, "src") + ":" + os.environ.get("PYTHONPATH", ""))
srv = subprocess.Popen(
    [sys.executable, "-c", "import sys; from fixgw.server import main; sys.exit(main())",
     "--config-file", cfg + "/default.yaml", "--debug"],
    env=env, cwd=OUT, stdout=open(OUT + "/server.log", "w"),
    stderr=subprocess.STDOUT, start_new_session=True)
procs.append(srv)
# The server can take well over 4 s to load the database on a busy host.
for _ in range(120):
    try:
        c = socket.create_connection(("127.0.0.1", nf))
        break
    except ConnectionRefusedError:
        time.sleep(0.5)
else:
    sys.exit("netfix never came up; see server.log")
c.settimeout(3)
buf = [b""]


def q(line):
    c.sendall((line + "\n").encode())
    while b"\n" not in buf[0]:
        buf[0] += c.recv(4096)
    out, _, buf[0] = buf[0].partition(b"\n")
    return out.decode()


def r(k):
    """(value, old) of a key."""
    parts = q("@r" + k).split(";")
    return parts[1], parts[2][1] == "1"


KEYS = ("APENG", "APLAT", "APVERT", "APMSG", "APDISC", "APCAPS", "FDENG",
        "MAVMODE", "MAVSTATE", "MAVMSG")
records = []


def state(label):
    s = {k: r(k) for k in KEYS}
    records.append({"t": time.time(), "label": label, "keys": s})
    say("%-14s" % label, " | ".join(
        "%s=%s%s" % (k, v[0], "(old)" if v[1] else "") for k, v in s.items()))
    return s


def wait_for(label, pred, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = {k: r(k) for k in KEYS}
        if pred(s):
            return state(label)
        time.sleep(0.2)
    state(label + " TIMEOUT")
    return None


def press(v):
    # One APCMD line per request, its seq one past the line on the bus (AFC9).
    line = r("APCMD")[0].split()
    seq = int(line[0]) + 1 if line and line[0].isdigit() else 1
    q("@wAPCMD;%d %s" % (seq, v))
    say("HEAD: press", v)


def mode_is(m):
    return lambda s: s["MAVMODE"][0] == m and not s["APENG"][1]


wait_for("link", lambda s: s["MAVMODE"][0] == "TRIM" and not s["APENG"][1], 90)
state("start")
import threading  # noqa: E402


FEED = [True]


def waypoint_feed():
    """What the flight-plan engine does: keep the active waypoint fresh
    (WPLAT/WPLON have a 50 s tol). Its own connection, so its replies never
    interleave with the head's."""
    w = socket.create_connection(("127.0.0.1", nf))
    while FEED[0]:
        for line in ("@wWPLAT;%f" % WP[0], "@wWPLON;%f" % WP[1],
                     "@wWPNAME;%s" % WP[2]):
            w.sendall((line + "\n").encode())
        w.recv(4096)
        time.sleep(5)


threading.Thread(target=waypoint_feed, daemon=True).start()

# The pilot arms, never the plugin (AFC7b).
ARMED = mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED


def watch_armed(label, secs):
    """ArduPlane's armed flag, from its heartbeats on the transmitter link,
    for ``secs``: every change, with its time. Buffered messages are
    drained first, so nothing older than the call is read."""
    while rc.recv_match(blocking=False) is not None:
        pass
    seen = []
    t0 = time.time()
    while time.time() - t0 < secs:
        m = rc_hb()
        if m is None:
            continue
        armed = bool(m.base_mode & ARMED)
        if not seen or seen[-1] != armed:
            say("ArduPlane %s: %s at +%.2f s" % (
                label, "armed" if armed else "disarmed", time.time() - t0))
            seen.append(armed)
    return seen


def rc_arm(arm, force=False):
    """The pilot's arm switch. ``force`` is ArduPilot's in-flight override."""
    rc.mav.command_long_send(rc.target_system, rc.target_component,
                             mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0,
                             1 if arm else 0, 21196 if force else 0,
                             0, 0, 0, 0, 0)
    say("RC: %s%s" % ("arm" if arm else "disarm", " (forced)" if force else ""))


def verdict(seen):
    return ("stayed disarmed" if seen == [False]
            else "went " + " -> ".join("armed" if a else "disarmed" for a in seen))


results = {}

# P: wait for ArduPlane's own pre-arm checks to pass, with the plugin up.
t0 = time.time()
ok = False
while time.time() - t0 < 120 and not ok:
    m = rc.recv_match(type="SYS_STATUS", blocking=True, timeout=2)
    ok = bool(m and m.onboard_control_sensors_health
              & mavutil.mavlink.MAV_SYS_STATUS_PREARM_CHECK)
say("pre-arm checks pass" if ok else "pre-arm checks never passed")
results["P"] = watch_armed("P", 10)
state("P end")
rc_arm(True)
wait_for("P armed by RC", lambda s: s["MAVSTATE"][0] == "ARMED", 10)

# F: fly, go FBWA, and force a disarm.
rc_mode("TAKEOFF")
t0 = time.time()
m = None
while time.time() - t0 < 120:
    m = rc.recv_match(type="GLOBAL_POSITION_INT", blocking=True, timeout=2)
    if m and m.relative_alt > 100000:
        break
say("climbed, rel alt m", m and m.relative_alt / 1000)
rc_mode("FBWA")
wait_for("F FBWA (RC)", lambda s: "FBWA" in s["APMSG"][0])
rc_arm(False, force=True)
results["F"] = watch_armed("F", 10)
state("F end")

for k, v in results.items():
    say("case %s: ArduPlane %s" % (k, verdict(v)))
json.dump(records, open(os.path.join(OUT, "states.json"), "w"), indent=1)
srv.send_signal(signal.SIGINT)
try:
    srv.wait(10)
except Exception:
    pass
say("done")
