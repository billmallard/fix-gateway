"""FGCFD (AER-8622, fix-gateway#622): the flight director on alone, its bars
from the guidance computer's own laws, flown by hand; then the autopilot
engaging into the flight director's modes, and the flight director staying
on after the disconnect.

The kit is SITLAP1's (doc/evidence/aer-8434-sitlap1/session.py, unchanged in
its gateway, SITL and sensors) with another sequence. With the autopilot off,
ArduPlane sits in FBWA, the hand-flown attitude mode: the stick sets a bank
and a pitch. The pilot is a script that holds the stick where the bars are,
FDROLL and FDPITCH scaled by ArduPlane's own limits, at 10 Hz. It reads
nothing else, so the airplane goes where the modes take it only if the bars
from our laws lead it there. The pilot's requests are APCMD lines and the
HEADBUG, ALTSEL and VSSEL settings over netfix, as in SITLAP1.

usage:
  session.py <tree> <out> --binary <arduplane> --params <a.parm[,b.parm]>
             [--model plane | --xplane HOST] [--instance N] [--throttle PCT]
             [--netfix-port N] [--udp-in N] [--hold-s S]

Writes <out>/session.log (events), <out>/keys.csv (every key at 5 Hz, the
pilot's stick in the last columns), <out>/fc.tlog and gcs.tlog, and
<out>/summary.json. Touch <out>/STOP to end early.
"""
import argparse
import csv
import json
import math
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("tree")
ap.add_argument("out")
ap.add_argument("--binary", required=True)
ap.add_argument("--params", required=True)
ap.add_argument("--set-params", default="",
                help="parameter files set over the pilot link after boot, each read back")
ap.add_argument("--model", default=None)
ap.add_argument("--xplane", default=None)
ap.add_argument("--xplane-port", type=int, default=49000)
ap.add_argument("--udp-in", type=int, default=49034)
ap.add_argument("--instance", type=int, default=11)
ap.add_argument("--throttle", type=float, default=70.0, help="the pilot's throttle, percent")
ap.add_argument("--netfix-port", type=int, default=3492)
ap.add_argument("--hold-s", type=float, default=60.0, help="ALT hold segment length")
ap.add_argument("--skip-takeoff", action="store_true", help="already airborne (X-Plane air start)")
ap.add_argument("--go-file", default=None, help="wait for this file before the sequence")
a = ap.parse_args()
assert bool(a.model) != bool(a.xplane), "--model or --xplane"

# SITL runs in its own directory: every path it is given is absolute.
a.params = ",".join(os.path.abspath(os.path.expanduser(x)) for x in a.params.split(","))
a.set_params = [os.path.abspath(os.path.expanduser(x)) for x in a.set_params.split(",") if x]
a.binary = os.path.abspath(os.path.expanduser(a.binary))
if a.go_file:       # the gateway changes directory: the GO file is absolute
    a.go_file = os.path.abspath(a.go_file)
TREE = os.path.abspath(a.tree)
OUT = os.path.abspath(a.out)
HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(TREE, "tools", "mavlink_sitl", "bridge.py")
SERIAL0 = 5760 + 10 * a.instance
SERIAL1 = 5762 + 10 * a.instance
os.makedirs(OUT, exist_ok=True)
STOP = os.path.join(OUT, "STOP")
LOG = open(os.path.join(OUT, "session.log"), "a", buffering=1)
T0 = time.time()


def say(*x):
    line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), time.time() - T0,
                            " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


procs = []


def cleanup():
    for p in procs:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except Exception:
            pass


import atexit  # noqa: E402

atexit.register(cleanup)
sys.path.insert(0, os.path.join(TREE, "src"))
from pymavlink import mavutil  # noqa: E402

A = mavutil.mavlink

# ---------------------------------------------------------------- SITL ----
run = os.path.join(OUT, "sitl")
os.makedirs(run, exist_ok=True)
# --defaults is AFC8b's own pair, which survives the reload SITL makes when
# X-Plane connects. Anything else goes over the pilot link after boot
# (--set-params): on 2026-12-20 a longer --defaults list, and then one merged
# file, both panicked at that reload ("Failed to load defaults"), the second
# open of the file failing, and the released sim flew with no controller
# (session 298d89343f3d). A value set over the link is in storage, and the
# reload leaves stored values alone.
cmd = [a.binary, "-w", "--defaults", a.params, "-I", str(a.instance)]
if a.model:
    cmd += ["-M", a.model, "-O", "34.4258,-119.8403,3,250"]
else:
    kit_map = os.path.join(os.path.dirname(a.binary), "xplane_plane.afc8b.json")
    if os.path.exists(kit_map) and not os.path.exists(os.path.join(run, "xplane_plane.json")):
        os.symlink(kit_map, os.path.join(run, "xplane_plane.json"))
    cmd += ["--model", "xplane:" + a.xplane]
say("SITL:", " ".join(cmd))
procs.append(subprocess.Popen(cmd, cwd=run, stdout=open(run + "/sitl.log", "w"),
                              stderr=subprocess.STDOUT, start_new_session=True))
time.sleep(2)
link = os.path.join(OUT, "ttyFC")
ctl = os.path.join(OUT, "ctl")
os.makedirs(ctl, exist_ok=True)
# Paused until the gateway opens: the bridge reads SITL and drops it, so the
# plugin's link opens on live data, not minutes of backlog (rehearsal 3).
open(os.path.join(ctl, "pause"), "w").close()
procs.append(subprocess.Popen(
    [sys.executable, BRIDGE, str(SERIAL0), link, os.path.join(OUT, "fc.tlog"), ctl,
     os.path.join(OUT, "gcs.tlog")],
    stdout=open(OUT + "/bridge.log", "w"), stderr=subprocess.STDOUT, start_new_session=True))
for _ in range(100):
    if os.path.lexists(link):
        break
    time.sleep(0.1)

# ------------------------------------------------- the pilot's hands ----
# RC overrides are taken only from the GCS id ArduPilot trusts (255).
pilot = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % SERIAL1, source_system=255)
pilot.wait_heartbeat(timeout=120)
say("pilot link up")
st = {}
st_lock = threading.Lock()
rc = {"roll": 0, "pitch": 0, "throttle": 0}       # 0 = no override on that channel


def pwm(pct):
    return int(1000 + 10 * pct)


def pilot_send_rc():
    pilot.mav.rc_channels_override_send(
        pilot.target_system, pilot.target_component,
        rc["roll"], rc["pitch"], rc["throttle"], 0, 0, 0, 0, 0)


def fail(why):
    """Not safe to fly: no READY, ever. FAILED tells the orchestrator to
    cancel the session before the sim is released."""
    open(os.path.join(OUT, "FAILED"), "w").write(why + "\n")
    say("FAILED:", why)
    raise SystemExit(why)


def set_param(name, value):
    for _ in range(3):
        pilot.mav.param_set_send(pilot.target_system, pilot.target_component, name.encode(),
                                 float(value), A.MAV_PARAM_TYPE_REAL32)
        end = time.time() + 3
        while time.time() < end:
            with st_lock:
                got = st.get("param:" + name)
            if got is not None and abs(got - float(value)) < 1e-3:
                say("param", name, "=", got)
                return True
            time.sleep(0.1)
    say("param", name, "NOT SET")
    return False


def pilot_mode(name):
    num = {v: k for k, v in mavutil.mode_mapping_apm.items()}[name]
    pilot.mav.command_long_send(pilot.target_system, pilot.target_component,
                                A.MAV_CMD_DO_SET_MODE, 0, A.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                                num, 0, 0, 0, 0, 0)


hands = {"on": False}


def pilot_hands():
    """The pilot flies whenever the autopilot does not: ArduPlane in MANUAL
    (where a disengage leaves it) is held in FBWA, the hand-flown
    wing-leveler, with the stick where the pilot puts it. FBWA is not a mode
    the guidance computer uses; this never acts while APENG is true."""
    import fixgw.database as db
    while True:
        time.sleep(0.5)
        if not hands["on"]:
            continue
        with st_lock:
            m = st.get("mode")
        try:
            eng = db.read("APENG")[0] and not db.read("APENG")[2]
        except Exception:
            eng = False
        if m == "MANUAL" and not eng:
            pilot_mode("FBWA")
            say("pilot: hands on (FBWA)")
            time.sleep(2)


def pilot_reader():
    """The pilot link's messages; in --model, the EFIS sensors from them."""
    last_rc = 0.0
    while True:
        msg = pilot.recv_match(blocking=True, timeout=0.2)
        now = time.time()
        if now - last_rc > 0.5 and (rc["roll"] or rc["pitch"] or rc["throttle"]):
            pilot_send_rc()
            last_rc = now
        if msg is None:
            continue
        t = msg.get_type()
        with st_lock:
            if t == "HEARTBEAT" and msg.type == A.MAV_TYPE_FIXED_WING:
                st["mode"] = mavutil.mode_mapping_apm.get(msg.custom_mode, msg.custom_mode)
                st["armed"] = bool(msg.base_mode & A.MAV_MODE_FLAG_SAFETY_ARMED)
            elif t == "PARAM_VALUE":
                st["param:" + msg.param_id.rstrip("\x00")] = msg.param_value
            elif t == "STATUSTEXT":
                say("ArduPlane:", msg.text)
            elif t == "GLOBAL_POSITION_INT":
                st["amsl_ft"] = msg.alt / 304.8
                st["rel_m"] = msg.relative_alt / 1000.0
                st["track"] = math.degrees(math.atan2(msg.vy, msg.vx)) % 360.0
                st["hdg"] = msg.hdg / 100.0
            elif t == "ATTITUDE":
                st["roll"], st["pitch"] = math.degrees(msg.roll), math.degrees(msg.pitch)
            elif t == "VFR_HUD":
                st["ias_kt"] = msg.airspeed * 1.943844
                st["vs_fpm"] = msg.climb * 196.8504
        if a.model and t in ("ATTITUDE", "VFR_HUD", "GLOBAL_POSITION_INT"):
            sensors()


def sensors():
    """--model: an EFIS of its own. Written from __main__, not from a
    plugin, so the register's writer of these keys is not the inner loop's."""
    import fixgw.database as db
    if "ZZ" not in GW:
        return
    with st_lock:
        s = dict(st)
    try:
        if "roll" in s:
            db.write("ROLL", round(s["roll"], 2))
            db.write("PITCH", round(s["pitch"], 2))
        if "amsl_ft" in s:
            db.write("ALT", round(s["amsl_ft"], 1))
            db.write("TRACK", round(s["track"], 2))
            db.write("HEAD", round(s["hdg"], 2))
            db.write("MAGVAR", 0.0)
            db.write("BARO", 29.92)
        if "vs_fpm" in s:
            db.write("VS", round(s["vs_fpm"], 0))
            db.write("IAS", round(s["ias_kt"], 1))
            db.write("TAS", round(s["ias_kt"], 1))
    except Exception as e:      # the database may still be loading
        say("sensors:", e)


follow = {"on": False, "sign": 1.0, "roll_max": 45.0, "pitch_max": 20.0, "pitch_min": -25.0,
          "stick": (0, 0)}


def stick(demand, most):
    return int(round(1500 + 500 * max(-1.0, min(1.0, demand / most))))


def pilot_follow():
    """The pilot's hands on the bars: in FBWA the stick is the attitude
    wanted, so the stick goes where FDROLL and FDPITCH are. With no fresh
    bars, or the autopilot engaged, the stick is let go (no override)."""
    import fixgw.database as db
    while True:
        time.sleep(0.1)
        if not follow["on"] or "ZZ" not in GW:
            continue
        try:
            ap, fd = db.read("APENG"), db.read("FDENG")
            fr, fp = db.read("FDROLL"), db.read("FDPITCH")
        except Exception:
            continue
        bars = fd[0] and not any(v[2] or v[3] or v[4] for v in (fd, fr, fp))
        with st_lock:
            fbwa = st.get("mode") == "FBWA"     # never a stick on MANUAL's surfaces
        if (ap[0] and not ap[2]) or not bars or not fbwa:
            if rc["roll"] or rc["pitch"]:
                rc["roll"] = rc["pitch"] = 0
                pilot_send_rc()
            follow["stick"] = (0, 0)
            continue
        pitch = fp[0] * follow["sign"]
        most = follow["pitch_max"] if fp[0] >= 0 else -follow["pitch_min"]
        rc["roll"] = stick(fr[0], follow["roll_max"])
        rc["pitch"] = stick(pitch, most)
        follow["stick"] = (rc["roll"], rc["pitch"])
        pilot_send_rc()


GW = {}
threading.Thread(target=pilot_follow, daemon=True).start()
threading.Thread(target=pilot_reader, daemon=True).start()
threading.Thread(target=pilot_hands, daemon=True).start()


def params_of(path):
    out = []
    for line in open(path):
        line = line.split("#", 1)[0].split()
        if len(line) >= 2:
            out.append((line[0], float(line[1])))
    return out

pilot.mav.request_data_stream_send(pilot.target_system, pilot.target_component,
                                   A.MAV_DATA_STREAM_ALL, 10, 1)


def wait(cond, limit, what):
    end = time.time() + limit
    while time.time() < end:
        with st_lock:
            if cond(st):
                return True
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("TIMEOUT:", what)
    return False


for path in a.set_params:
    for name, value in params_of(path):
        if not set_param(name, value):
            fail("%s not set from %s" % (name, os.path.basename(path)))
    say("set:", os.path.basename(path))

# The takeoff (SITL's own model): ArduPlane flies it on its own throttle.
# Then the pilot takes the lever: the throttle output becomes a pass-through
# of the pilot's throttle (SERVO3_FUNCTION 1, RCPassThru), so the inner loop's
# refusal of a throttle output (FGC1) does not trip, and ArduPlane flies
# pitch-only, as in a GA installation (doc/flight_guidance.md 4.7). Only then
# does the gateway open: the MAVLink plugin reads the servo functions once per
# link.
if a.model and not a.skip_takeoff:
    set_param("TKOFF_ALT", 400)
    set_param("TKOFF_THR_MAX", 100)
    for _ in range(60):
        pilot.mav.command_long_send(pilot.target_system, pilot.target_component,
                                    A.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 0, 0, 0, 0, 0, 0)
        if wait(lambda s: s.get("armed"), 2, "armed"):
            break
    pilot_mode("TAKEOFF")
    say("pilot: takeoff to 400 m")
    wait(lambda s: s.get("rel_m", 0) > 380, 300, "takeoff altitude")
elif not a.model:
    # X-Plane: force-arm in the air start (AFC8b); ArduPlane drives surfaces only.
    for _ in range(15):
        pilot.mav.command_long_send(pilot.target_system, pilot.target_component,
                                    A.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 21196, 0, 0, 0, 0, 0)
        if wait(lambda s: s.get("armed"), 2, "armed"):
            break
if not st.get("armed"):
    fail("ArduPlane not armed: is SITL alive? (sitl/sitl.log)")
rc["throttle"] = pwm(a.throttle)
pilot_send_rc()
pilot_mode("FBWA")
if not wait(lambda s: s.get("mode") == "FBWA", 20, "FBWA"):
    fail("ArduPlane not in FBWA: the pilot has no hands on it")
if not set_param("SERVO3_FUNCTION", 1):
    fail("SERVO3_FUNCTION not set: the inner loop would refuse the throttle output")
say("pilot: FBWA, the lever at %d%%; ArduPlane holds no throttle" % a.throttle)
hands["on"] = True
wait(lambda s: abs(s.get("vs_fpm", 999)) < 150, 120, "settled near level")

# ------------------------------------------------------ the gateway ----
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

quorum.nodeid = 1
quorum.vote_key = "QVOTE1"
fixdb.init("src/fixgw/config/database.yaml")
while True:
    try:
        fixdb.get_raw_item("ZZLOADER")
        break
    except Exception:
        time.sleep(0.01)
GW["ZZ"] = True
plugins = []
if a.xplane:
    import fixgw.plugins.xplane as xplane  # noqa: E402
    xcfg = {"ipaddress": a.xplane, "udp_in": a.udp_in, "udp_out": a.xplane_port,
            "dataref_hz": 20,
            "datarefs": {
                # attitude against the local vertical (XPDUP1), true track,
                # magnetic heading; YAW carries the true heading only so the
                # kit can make MAGVAR = HEAD - YAW (MAG = TRUE + VAR).
                "ROLL": "sim/flightmodel/position/true_phi",
                "PITCH": "sim/flightmodel/position/true_theta",
                "HEAD": "sim/flightmodel/position/mag_psi",
                "YAW": "sim/flightmodel/position/psi",
                "TRACK": "sim/flightmodel/position/hpath",
                "ALT": "sim/cockpit2/gauges/indicators/altitude_ft_pilot",
                "VS": "sim/cockpit2/gauges/indicators/vvi_fpm_pilot",
                "IAS": "sim/cockpit2/gauges/indicators/airspeed_kts_pilot",
                "TAS": ["sim/flightmodel/position/true_airspeed", 1.943844],
                "BARO": "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"},
            "autopilot": {"enabled": False}}
    plugins.append(xplane.Plugin("xplane", xcfg, {}))
plugins.append(mavlink.Plugin("mavlink", {
    "type": "serial", "port": link, "baud": 115200,
    "options": {"airspeed": False, "groundspeed": False, "gps": False, "ahrs": False,
                "accel": False, "pressure": False, "autopilot": False, "inner_loop": True}}, {}))
plugins.append(guidance.Plugin("guidance", {}, {}))
plugins.append(netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                                        "port": a.netfix_port, "buffer_size": 1024,
                                        "timeout": 1.0}, {}))
os.remove(os.path.join(ctl, "pause"))
for p in plugins:
    p.start()


def magvar():
    """--xplane: MAGVAR from the sim's own two headings."""
    while True:
        h, y = fixdb.read("HEAD"), fixdb.read("YAW")
        if not (h[2] or y[2]):
            fixdb.write("MAGVAR", round((h[0] - y[0] + 180.0) % 360.0 - 180.0, 2))
        time.sleep(0.5)


if a.xplane:
    threading.Thread(target=magvar, daemon=True).start()
say("gateway up: netfix 127.0.0.1:%d" % a.netfix_port)

KEYS = ("APENG", "YDENG", "APLAT", "APLATARM", "APVERT", "APVERTARM", "APALTCAP", "APALTREF", "APCAPS",
        "APMSG", "APDISC", "APDISCSRC", "FDENG", "FDROLL", "FDPITCH", "HEADBUG",
        "ALTSEL", "VSSEL", "ROLL", "PITCH", "TRACK", "HEAD", "MAGVAR", "ALT", "VS",
        "IAS", "ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH", "ILCAPS", "ILMSG",
        "ILCMD", "APCMD")


def recorder():
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + [k for key in KEYS for k in (key, key + ".old")]
                   + ["sitl_mode", "stick_roll", "stick_pitch"])
        while True:
            row = [round(time.time() - T0, 2)]
            for k in KEYS:
                v = fixdb.read(k)
                row += [v[0], int(bool(v[2] or v[3] or v[4]))]
            with st_lock:
                row.append(st.get("mode"))
            row += list(follow["stick"])
            w.writerow(row)
            f.flush()
            time.sleep(0.2)


threading.Thread(target=recorder, daemon=True).start()

# ------------------------------------------------ the pilot's requests ----
nf = socket.create_connection(("127.0.0.1", a.netfix_port))
nf.settimeout(3)
nbuf = [b""]
nlock = threading.Lock()


def q(line):
    global nf
    for attempt in range(3):
        try:
            with nlock:
                nf.sendall((line + "\n").encode())
                while b"\n" not in nbuf[0]:
                    data = nf.recv(4096)
                    if not data:
                        raise OSError("netfix closed")
                    nbuf[0] += data
                out, _, nbuf[0] = nbuf[0].partition(b"\n")
            return out.decode()
        except OSError as e:
            say("netfix:", e, "- reconnecting")
            nbuf[0] = b""
            nf = socket.create_connection(("127.0.0.1", a.netfix_port))
            nf.settimeout(3)
    raise SystemExit("netfix lost")


def r(k):
    parts = q("@r" + k).split(";")
    return parts[1]


def setting(k, v):
    q("@w%s;%s" % (k, v))
    say("HEAD: %s = %s" % (k, v))


def press(verb):
    line = r("APCMD").split()
    seq = int(line[0]) + 1 if line and line[0].isdigit() else 1
    q("@wAPCMD;%d %s" % (seq, verb))
    say("HEAD: press", verb)


def fmode():
    return (r("APENG"), r("APLAT"), r("APVERT"), r("APVERTARM"), r("APALTCAP"), r("APMSG"))


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        if pred():
            say("ok:", what, "|", fmode())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", fmode())
    return False


def num(k):
    try:
        return float(r(k))
    except ValueError:
        return float("nan")


def wrap(d):
    return (d + 180.0) % 360.0 - 180.0


summary = {"steps": [], "mistracks": []}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("step:", name, "ok" if ok else "FAILED", kw)


def get_param(name):
    with st_lock:
        st.pop("param:" + name, None)
    pilot.mav.param_request_read_send(pilot.target_system, pilot.target_component,
                                      name.encode(), -1)
    wait(lambda s: ("param:" + name) in s, 5, "param " + name)
    with st_lock:
        return st.get("param:" + name)


def bars_flown(seconds):
    """Over ``seconds`` of hand flying: the worst and mean |ROLL - FDROLL|
    and |PITCH - FDPITCH|."""
    end, n, worst, tot = time.time() + seconds, 0, [0.0, 0.0], [0.0, 0.0]
    while time.time() < end:
        d = (abs(num("ROLL") - num("FDROLL")), abs(num("PITCH") - num("FDPITCH")))
        n += 1
        for k in (0, 1):
            worst[k] = max(worst[k], d[k])
            tot[k] += d[k]
        time.sleep(0.5)
    return dict(roll_worst=round(worst[0], 1), roll_mean=round(tot[0] / n, 1),
                pitch_worst=round(worst[1], 1), pitch_mean=round(tot[1] / n, 1))


try:
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    with st_lock:
        alive = st.get("mode") == "FBWA" and st.get("armed")
    if not alive:
        fail("ArduPlane not armed in FBWA at READY (%s)" % st.get("mode"))
    step("caps", r("APCAPS") == "AP,FD,LVL,HDG,VS,ALT,DISC", caps=r("APCAPS"))
    # The pilot's stick: ArduPlane's own limits scale it, and which way the
    # pitch channel goes is read from the airplane, not assumed.
    for names, key in ((("ROLL_LIMIT_DEG",), "roll_max"),
                       (("PTCH_LIM_MAX_DEG",), "pitch_max"),
                       (("PTCH_LIM_MIN_DEG",), "pitch_min")):
        for n in names:
            v = get_param(n)
            if v is not None:
                follow[key] = float(v)
    say("pilot: stick limits", {k: follow[k] for k in ("roll_max", "pitch_max", "pitch_min")})
    if a.go_file:
        open(os.path.join(OUT, "READY"), "w").write(json.dumps(
            {k: r(k) for k in ("APCAPS", "ILCAPS", "ALT", "HEAD", "IAS", "MAGVAR")}))
        say("READY: release the bench hold, then touch", a.go_file)
        while not os.path.exists(a.go_file):
            if os.path.exists(STOP):
                raise SystemExit("STOP")
            time.sleep(1)
        say("GO")
        alt0 = num("ALT")
        until(lambda: abs(num("ALT") - alt0) > 5 or abs(num("VS")) > 50, 120, "the sim runs")
        time.sleep(20)          # the pilot's hands settle it in FBWA
    p0 = num("PITCH")
    rc["pitch"] = 1700
    pilot_send_rc()
    time.sleep(3)
    p1 = num("PITCH")
    rc["pitch"] = 0
    pilot_send_rc()
    # FBWA's own convention, seen in rehearsal 1: a higher pitch PWM is nose
    # up. Only a clear move the other way changes it; no move keeps it.
    follow["sign"] = -1.0 if p1 < p0 - 2.0 else 1.0
    say("pilot: stick pitch 1700 moved pitch %.1f -> %.1f: sign %+d%s" % (
        p0, p1, follow["sign"], "" if abs(p1 - p0) > 2.0 else " (no clear move: FBWA's own)"))
    time.sleep(8)
    head = num("HEAD")
    alt = num("ALT")
    setting("HEADBUG", round(head) % 360)
    setting("ALTSEL", int(round(alt / 100.0) * 100 + 2000))

    # 1. FD on alone: ROL and VS at the current rate, synced to VSSEL
    press("FD")
    ok = until(lambda: r("FDENG") == "True", 5, "FD on")
    step("fd on", ok and r("APENG") == "False" and r("APLAT") == "ROL" and r("APVERT") == "VS",
         mode=fmode(), vssel=r("VSSEL"))
    follow["on"] = True
    say("pilot: flying the bars")
    step("bars, ROL", True, **bars_flown(10))

    # 2. HDG by hand to the bars: 60 right, then 90 left
    for turn in (60, -90):
        bug = (round(num("HEAD")) + turn) % 360
        setting("HEADBUG", bug)
        if r("APLAT") != "HDG":
            press("HDG")
            until(lambda: r("APLAT") == "HDG", 3, "HDG shown")
        t = time.time()
        ok = until(lambda: abs(wrap(num("HEAD") - bug)) < 5.0 and abs(num("ROLL")) < 3.0,
                   150, "on heading %d by hand" % bug)
        step("hdg %+d by hand" % turn, ok and r("APENG") == "False", bug=bug, head=num("HEAD"),
             s=round(time.time() - t, 1))
        step("bars, HDG %+d" % turn, True, **bars_flown(10))

    # 3. VS by hand to a preselect, with the capture
    target = int(round(num("ALT") / 100.0) * 100 + 300)
    setting("ALTSEL", target)
    setting("VSSEL", 400)
    until(lambda: r("APVERTARM") == "ALT", 5, "ALT armed")
    cap = until(lambda: r("APALTCAP") == "True", 180, "capture starts")
    done = until(lambda: r("APVERT") == "ALT" and r("APALTCAP") == "False", 150,
                 "captured: ALT at ALT SEL, by hand")
    step("capture by hand", cap and done and r("APENG") == "False", altsel=target,
         altref=r("APALTREF"))
    t_hold, worst = time.time(), 0.0
    while time.time() - t_hold < a.hold_s:
        worst = max(worst, abs(num("ALT") - target))
        time.sleep(0.5)
    step("alt hold by hand", worst < 100.0, worst_ft=round(worst, 1), held_s=a.hold_s)

    # 4. AP engages into the FD's modes: HDG and ALT, at their targets
    bug = (round(num("HEAD")) + 30) % 360
    setting("HEADBUG", bug)
    time.sleep(3)
    press("AP")
    ok = until(lambda: r("APENG") == "True", 5, "AP engaged")
    step("ap into the fd's modes", ok and r("APLAT") == "HDG" and r("APVERT") == "ALT"
         and r("APALTREF") == str(target), mode=fmode(), altref=r("APALTREF"))
    ok = until(lambda: abs(wrap(num("HEAD") - bug)) < 3.0 and abs(num("ROLL")) < 3.0,
               120, "on heading %d, coupled" % bug)
    step("hdg coupled", ok, bug=bug, head=num("HEAD"))
    time.sleep(10)

    # 5. DISC: the FD stays on in HDG and ALT; the pilot flies its bars again
    bug = (round(num("HEAD")) - 45) % 360
    press("DISC")
    until(lambda: r("APENG") == "False", 5, "disconnected")
    step("disc: fd stays on", r("FDENG") == "True" and r("APLAT") == "HDG"
         and r("APVERT") == "ALT" and r("APDISCSRC") == "PILOT", mode=fmode())
    wait(lambda s: s.get("mode") == "FBWA", 10, "the pilot's hands (FBWA)")
    setting("HEADBUG", bug)
    ok = until(lambda: abs(wrap(num("HEAD") - bug)) < 5.0 and abs(num("ROLL")) < 3.0,
               150, "on heading %d by hand after the disconnect" % bug)
    step("hdg by hand after disc", ok, bug=bug, head=num("HEAD"))
    step("bars, after disc", True, **bars_flown(10))

    # 6. FD off: the bars go
    press("FD")
    until(lambda: r("FDENG") == "False", 5, "FD off")
    time.sleep(2)
    step("fd off", r("FDENG") == "False" and r("APLAT") == "", mode=fmode())
finally:
    for p in plugins:
        if p.name == "guidance" and getattr(p, "computer", None) is not None:
            summary["mistracks"] = list(p.computer.status["mistracks"])
            summary["captures"] = list(p.computer.status["captures"])
    say("summary:", json.dumps(summary))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    for p in plugins:
        try:
            p.shutdown()
        except Exception as e:
            say("shutdown", p.name, e)
    cleanup()           # os._exit skips atexit
    os._exit(0)
