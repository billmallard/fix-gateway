"""FGCMON (AER-8623, fix-gateway#621): the guidance computer's monitors on
the X-Plane bench, as CAS lines on the bench's own glass.

SITLNAV1's session (doc/evidence/aer-8624-sitlnav1/session.py, itself
SITLAP1's) with three additions to the private gateway: the CAS plugin with
the shipped catalogue (connections/cas.yaml), netfix on 127.0.0.1:3490 so the
bench's pyEfis (its FixPort) draws this gateway while the bench gateway is
stopped, and a hook on the plugins' database write that adds a planted bias to
an EFIS key as X-Plane's value is written (``BIAS``), as the SITL harness's
``bus.bias`` does. ArduPlane reads X-Plane on its own port, so a plant moves
only the EFIS's side.

The sequence:

1. The weather: wind ``--wind-kt`` from ``--wind-dir`` and turbulence
   ``--turbulence`` (X-Plane's ratio) written to all 13 region layers, read
   back over RREF with the aircraft's own turbulence and normal load factor
   (weather.jsonl). Re-written every 60 s.
2. The soak, at least ``--soak-min`` minutes coupled, nothing planted: AP and
   ALT; HDG turns 90 R, 120 L and 45 R; VS -500 to ALT SEL 1,000 ft below,
   with the capture; the pilot's climb power and VS +500 back up, with the
   capture; NAV on a plan laid out from here (SITLNAV1's A to E), armed from
   HDG, captured and flown through its turns until NAV drops past E; then HDG
   and ALT turns until the soak is long enough. Every monitor verdict and
   every CAS line in it is a trip (trips.jsonl); a healthy run has none
   (Bill's note on AER-8623, 2026-12-22).
3. ``AP MISCOMPARE``: ROLL +8 deg planted. The verdict within 4 s, the CAS
   line, the autopilot on; cleared after the plant.
4. ``AP MISTRACK``: in VS at -300 fpm, VS +900 fpm planted. The verdict within
   30 s, the CAS line, the autopilot on; cleared after the plant.
5. ``AP LIMIT``: ROLL +45 deg planted. The verdict within 4 s, the CAS line,
   an AUTO disengage, the inner loop released, the heartbeat stopped; the
   pilot's DISC clears it and the heartbeat runs again.

At each CAS line a frame of the bench's display is grabbed (frames/).

usage:
  session.py <tree> <out> --binary <arduplane> --params <a.parm[,b.parm]>
             [--model plane | --xplane HOST] [--instance N] [--throttle PCT]
             [--netfix-port N] [--udp-in N] [--leg-nm NM] [--offset-nm NM]

Writes <out>/session.log (events), <out>/keys.csv (every key at 5 Hz),
<out>/route.json (each commit's slots), <out>/fc.tlog and gcs.tlog, and
<out>/summary.json. Touch <out>/STOP to end early (DISC, then stop).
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
ap.add_argument("--instance", type=int, default=33)
ap.add_argument("--throttle", type=float, default=70.0, help="the pilot's throttle, percent")
ap.add_argument("--netfix-port", type=int, default=3492)
ap.add_argument("--tessera", default=None,
                help="the panel's device: NAV is pressed on it (AD_PRESS 13, its AUTOPILOT page)"
                     " through this gateway's own tessera plugin. The bench gateway must be stopped")
ap.add_argument("--nav-bank-floor", type=float, default=0.0,
                help="the guidance plugin's nav_bank_floor_deg (0: HDG's rule)")
ap.add_argument("--leg-nm", type=float, default=5.0, help="the route's leg length")
ap.add_argument("--soak-min", type=float, default=30.0, help="coupled minutes before the plants")
ap.add_argument("--turbulence", type=float, default=0.3, help="region turbulence, all layers")
ap.add_argument("--wind-kt", type=float, default=15.0)
ap.add_argument("--wind-dir", type=float, default=270.0)
ap.add_argument("--weather-port", type=int, default=49036, help="this kit's own RREF port")
ap.add_argument("--climb-throttle", type=float, default=90.0, help="the pilot's climb power")
ap.add_argument("--descent-throttle", type=float, default=45.0,
                help="the pilot's descent power: at cruise power the SR22 sits near the kit's"
                     " AIRSPEED_MAX (140 kt) and TECS will not descend (run xp1)")
ap.add_argument("--display", default=":0", help="the bench glass, for frames (empty: none)")
ap.add_argument("--cas-tab", default="1622,13",
                help="the CAS tab on the bench glass's right pane (managed.yaml), x,y")
ap.add_argument("--home-tab", default="1282,13", help="its Map tab, tapped again at the end")
ap.add_argument("--no-manoeuvres", action="store_true",
                help="the dry run: the soak only waits, for a stand-in X-Plane that does not fly")
ap.add_argument("--offset-nm", type=float, default=1.0,
                help="the first leg this far right of the airplane's track")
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
rc = {"roll": 0, "throttle": 0}       # 0 = no override on that channel


def pwm(pct):
    return int(1000 + 10 * pct)


def pilot_send_rc():
    pilot.mav.rc_channels_override_send(
        pilot.target_system, pilot.target_component,
        rc["roll"], 0, rc["throttle"], 0, 0, 0, 0, 0)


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
        if now - last_rc > 0.5 and (rc["roll"] or rc["throttle"]):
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
                st["lat"], st["lon"] = msg.lat / 1e7, msg.lon / 1e7
                st["gs_kt"] = math.hypot(msg.vx, msg.vy) / 100.0 * 1.943844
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
            db.write("LAT", s["lat"])
            db.write("LONG", s["lon"])
            db.write("GS", round(s["gs_kt"], 1))
            db.write("BARO", 29.92)
        if "vs_fpm" in s:
            db.write("VS", round(s["vs_fpm"], 0))
            db.write("IAS", round(s["ias_kt"], 1))
            db.write("TAS", round(s["ias_kt"], 1))
    except Exception as e:      # the database may still be loading
        say("sensors:", e)


GW = {}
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
import fixgw.plugins.compute as compute  # noqa: E402
import fixgw.plugins.flightplan as flightplan  # noqa: E402
import fixgw.plugins.flightplan.engine as engine  # noqa: E402
import fixgw.geo as geo  # noqa: E402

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
                "BARO": "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot",
                "LAT": "sim/flightmodel/position/latitude",
                "LONG": "sim/flightmodel/position/longitude",
                "GS": ["sim/flightmodel/position/groundspeed", 1.943844]},
            "autopilot": {"enabled": False}}
    plugins.append(xplane.Plugin("xplane", xcfg, {}))
plugins.append(mavlink.Plugin("mavlink", {
    "type": "serial", "port": link, "baud": 115200,
    "options": {"airspeed": False, "groundspeed": False, "gps": False, "ahrs": False,
                "accel": False, "pressure": False, "autopilot": False, "inner_loop": True}}, {}))
plugins.append(guidance.Plugin("guidance", {"nav_bank_floor_deg": a.nav_bank_floor}, {}))
if a.tessera:
    # The real panel, on this gateway: the AUTOPILOT page alone, so its keys
    # write this gateway's APCMD and light from this guidance computer.
    import fixgw.plugins.tessera as tessera  # noqa: E402
    plugins.append(tessera.Plugin("tessera", {
        "CONFIGPATH": os.path.join(TREE, "src", "fixgw", "config"), "port": a.tessera,
        "pages": [{"file": "tessera/autopilot.yaml"}], "min_refresh": 0.1,
        "identify_interval": 10.0, "reconnect_interval": 2.0}, {}))
# The navigator, as the shipped configs have it: the engine, and the three
# selects of compute.yaml that put its guidance on GPSCRS, XTRACK and GPSTF.
plugins.append(flightplan.Plugin("flightplan", {
    "CONFIGPATH": OUT, "state_file": os.path.join(OUT, "flightplan_state.json"),
    "restore_delay": 0.0, "rate_hz": 5, "turn_bank_deg": 15.0}, {}))
plugins.append(compute.Plugin("compute", {"functions": [
    {"function": "select", "inputs": ["GPSSRC", "FPLCRS", "EXTCRS"], "valid": [None, "EXTTF"],
     "output": "GPSCRS", "require_leader": False},
    {"function": "select", "inputs": ["GPSSRC", "FPLXTK", "EXTXTK"], "valid": [None, "EXTTF"],
     "output": "XTRACK", "require_leader": False},
    {"function": "select", "inputs": ["GPSSRC", "FPLTF", "EXTTF"],
     "output": "GPSTF", "require_leader": False}]}, {}))
# The CAS plugin, the shipped catalogue: the lines the glass draws.
import yaml  # noqa: E402
import fixgw.plugins.cas as cas  # noqa: E402
with open(os.path.join(TREE, "src", "fixgw", "config", "connections", "cas.yaml")) as _f:
    plugins.append(cas.Plugin("cas", yaml.safe_load(_f)["cas"], {}))

# The planted faults: an offset added to an EFIS key as a plugin writes it
# (the xplane plugin, through PluginBase.db_write), so X-Plane's own value
# reaches the guidance computer with the plant on it. ArduPlane reads X-Plane
# on its own port and never sees it.
BIAS = {}
_plugin_write = fixdb.plugin_write


def _biased_write(key, value, *args, **kw):
    b = BIAS.get(key)
    if b:
        try:
            value = value + b
        except TypeError:
            pass
    return _plugin_write(key, value, *args, **kw)


fixdb.plugin_write = _biased_write
plugins.append(netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                                        "port": a.netfix_port, "buffer_size": 1024,
                                        "timeout": 1.0}, {}))
os.remove(os.path.join(ctl, "pause"))
for p in plugins:
    p.start()


def magvar():
    """--xplane: MAGVAR from the sim's own two headings, read on this kit's
    RREF socket (weather_loop). Not from the YAW key: it is clamped to +/-180,
    so past a true heading of 180 the variation ran to its 30 deg limit and
    HDG flew the bug 30 deg off (runs xp1 and xp2)."""
    while True:
        w = globals().get("wx", {})
        if "mag_psi" in w and "psi" in w:
            fixdb.write("MAGVAR", round((w["mag_psi"] - w["psi"] + 180.0) % 360.0 - 180.0, 2))
        time.sleep(0.5)


if a.xplane:
    threading.Thread(target=magvar, daemon=True).start()
# GPSSRC as the bench's state_persist restores it: 0, the engine. Never
# written, compute's selects leave GPSCRS, XTRACK and GPSTF untouched.
fixdb.write("GPSSRC", 0)
say("gateway up: netfix 127.0.0.1:%d" % a.netfix_port)

KEYS = ("APENG", "YDENG", "APLAT", "APLATARM", "APVERT", "APVERTARM", "APALTCAP", "APALTREF", "APCAPS",
        "APMSG", "APDISC", "APDISCSRC", "FDENG", "FDROLL", "FDPITCH", "HEADBUG",
        "ALTSEL", "VSSEL", "ROLL", "PITCH", "TRACK", "HEAD", "MAGVAR", "ALT", "VS",
        "IAS", "ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH", "ILCAPS", "ILMSG",
        "ILCMD", "APCMD", "LAT", "LONG", "GS", "GPSSRC", "GPSCRS", "XTRACK", "GPSTF",
        "FPLSTATE", "FPLACTLEG", "FPLLDSEQ", "FPLSEQ", "FPLMSG", "FPLCMDACK", "WPNAME",
        "FPLPHASE", "ILAROLL", "ILAPITCH", "ILDATUM", "APMISTRK", "APMISCMP", "APLIMIT",
        "APHBEAT", "CASMSG1", "CASMSG2", "CASMSG3", "CASMSG4", "CASCNT", "CASTOP", "CASSEQ")


def recorder():
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + [k for key in KEYS for k in (key, key + ".old")] + ["sitl_mode"])
        while True:
            row = [round(time.time() - T0, 2)]
            for k in KEYS:
                v = fixdb.read(k)
                row += [v[0], int(bool(v[2] or v[3] or v[4]))]
            with st_lock:
                row.append(st.get("mode"))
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


PANEL_KEYS = {"NAV": 13}       # tessera/autopilot.yaml


def panel_press(verb):
    """A press on the Tessera: the firmware's AD_PRESS, the queue a finger's
    tap goes into; its deck_event reaches this gateway's tessera plugin,
    which writes the APCMD line."""
    import serial
    before = r("APCMD")
    with serial.Serial(a.tessera, 115200, timeout=0.1) as port:
        port.write(("AD_PRESS %d\n" % PANEL_KEYS[verb]).encode())
        port.flush()
        time.sleep(0.2)
    ok = until(lambda: r("APCMD") != before, 5, "the panel's %s on APCMD" % verb)
    say("PANEL: press", verb, "(key %d) -> APCMD %r" % (PANEL_KEYS[verb], r("APCMD")))
    return ok


def press(verb):
    if a.tessera and verb in PANEL_KEYS:
        return panel_press(verb)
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




summary = {"steps": [], "turns": [], "events": []}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)


def event(name, **kw):
    summary["events"].append(dict(name=name, t=round(time.time() - T0, 1), **kw))
    say("EVENT", name, kw)


# ------------------------------------------------------- the glass's plan ----
PLAN = {"seq": 0, "cmd": 0, "route": []}


def wp(ident, lat, lon):
    return engine.Waypoint(ident, round(lat, 6), round(lon, 6), engine.TYPE_FIX)


def commit(route, name="SITLNAV1"):
    """The pyEfis editor's commit: every slot and segment key, the counts,
    then FPLSEQ last (fix-gateway doc/flightplan_keys.md, the commit)."""
    PLAN["seq"] += 1
    segs = engine.waypoint_segments(route)
    for i, w in enumerate(route, start=1):
        for field, value in (("ID", w.id), ("LAT", w.lat), ("LON", w.lon), ("TYPE", w.type),
                             ("PT", w.pt), ("CRS", w.crs), ("DST", w.dst), ("ALT", w.alt),
                             ("SPD", w.spd), ("SGI", w.sgi), ("FLAGS", w.flags),
                             ("CTRLAT", w.ctrlat), ("CTRLON", w.ctrlon), ("TURN", w.turn)):
            q("@wFPL%d%s;%s" % (i, field, value))
    for k, sg in enumerate(segs, start=1):
        for field, value in (("KIND", sg.kind), ("ID", sg.id), ("ENT", sg.ent), ("EXT", sg.ext),
                             ("FIRST", sg.first), ("LAST", sg.last)):
            q("@wFPLS%d%s;%s" % (k, field, value))
    q("@wFPLSEGCNT;%d" % len(segs))
    q("@wFPLCOUNT;%d" % len(route))
    q("@wFPLNAME;%s" % name)
    q("@wFPLSEQ;%d" % PLAN["seq"])
    PLAN["route"] = route
    with open(os.path.join(OUT, "route.json"), "a") as f:
        f.write(json.dumps({"t": round(time.time() - T0, 1), "seq": PLAN["seq"],
                            "slots": [[w.id, w.lat, w.lon] for w in route]}) + "\n")
    ok = until(lambda: r("FPLLDSEQ") == str(PLAN["seq"]), 10, "commit %d loaded" % PLAN["seq"])
    say("GLASS: commit", PLAN["seq"], [w.id for w in route], "| FPLMSG", r("FPLMSG"))
    return ok


def fplcmd(text):
    """A command as the editor and the HSI write it: "<seq> VERB args"."""
    line = r("FPLCMD").split()
    PLAN["cmd"] = max(PLAN["cmd"], int(line[0]) if line and line[0].isdigit() else 0) + 1
    q("@wFPLCMD;%d %s" % (PLAN["cmd"], text))
    ok = until(lambda: r("FPLCMDACK") in (str(PLAN["cmd"]), str(-PLAN["cmd"])), 10,
               "FPLCMD %s answered" % text)
    say("GLASS:", text, "-> ack", r("FPLCMDACK"), "FPLMSG", r("FPLMSG"))
    return ok and r("FPLCMDACK") == str(PLAN["cmd"])


def here():
    return num("LAT"), num("LONG")


def point(lat, lon, brg, nm):
    return geo.destination_point(lat, lon, brg % 360.0, nm)


def watch_xtk(seconds, leg_name, until_pred=None):
    """Sample XTRACK and the modes for ``seconds`` (or until until_pred);
    returns the worst |XTRACK| and the modes seen."""
    worst, seen = 0.0, set()
    end = time.time() + seconds
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        x = num("XTRACK")
        if x == x:
            worst = max(worst, abs(x))
        seen.add(r("APLAT"))
        if until_pred and until_pred():
            break
        time.sleep(0.2)
    return round(worst, 3), sorted(seen)


def fly_leg_until(slot, limit, what):
    """Fly in NAV until FPLACTLEG reaches ``slot``: the worst |XTRACK| on
    the way, and every lateral mode shown."""
    worst, seen = watch_xtk(limit, what, lambda: r("FPLACTLEG") == str(slot))
    reached = r("FPLACTLEG") == str(slot)
    say("ok:" if reached else "TIMEOUT:", what, "| worst xtk", worst, "| modes", seen)
    return reached, worst, seen



# ------------------------------------------------------------ FGCMON ----
import struct  # noqa: E402

PHASE = {"name": "setup"}
VERDICTS = ("APMISTRK", "APMISCMP", "APLIMIT")
TRIPS = []


def cas_lines():
    """The CAS slots as the glass draws them: [(level, id, text)]."""
    out = []
    for n in range(1, 13):
        v = fixdb.read("CASMSG%d" % n)[0]
        if v:
            f = str(v).split("|")
            if len(f) >= 4:
                out.append((f[0], f[2], f[3]))
    return out


def trip_watch():
    """Every change of a verdict, of APMSG and of the CAS list, at 10 Hz,
    with the phase it fell in (trips.jsonl). A verdict or an AP line on
    CAS in the soak is a trip."""
    last = {}
    with open(os.path.join(OUT, "trips.jsonl"), "a") as f:
        while True:
            now = {k: fixdb.read(k)[0] for k in VERDICTS + ("APMSG",)}
            now["CAS"] = [c for c in cas_lines() if c[1] in VERDICTS]
            for k, v in now.items():
                if last.get(k) != v:
                    rec = dict(t=round(time.time() - T0, 1), utc=time.strftime("%H:%M:%SZ", time.gmtime()),
                               phase=PHASE["name"], key=k, value=v,
                               roll=fixdb.read("ROLL")[0], vs=fixdb.read("VS")[0],
                               aplat=fixdb.read("APLAT")[0], apvert=fixdb.read("APVERT")[0])
                    f.write(json.dumps(rec) + "\n")
                    f.flush()
                    if PHASE["name"] == "soak" and k in VERDICTS + ("CAS",) and v:
                        TRIPS.append(rec)
                        say("TRIP in the soak:", rec)
            last = now
            time.sleep(0.1)


# The weather, over X-Plane's UDP DREF/RREF on a port of this kit's own.
WX_READ = ("sim/weather/region/turbulence[0]", "sim/weather/region/turbulence[4]",
           "sim/weather/region/wind_speed_msc[0]", "sim/weather/region/wind_direction_degt[0]",
           "sim/weather/aircraft/turbulence[0]", "sim/weather/aircraft/wind_speed_kts[0]",
           "sim/weather/region/weather_source", "sim/weather/region/change_mode",
           "sim/flightmodel/forces/g_nrml", "sim/flightmodel/position/psi",
           "sim/flightmodel/position/mag_psi")
WX_SHORT = ("rturb0", "rturb4", "rwind0_ms", "rdir0", "aturb0", "awind0_kt", "wx_source",
            "change_mode", "g_nrml", "psi", "mag_psi")
wx = {}
wx_sock = None


def dref(path, value):
    wx_sock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode()),
                   (a.xplane, a.xplane_port))


def weather_write():
    dref("sim/weather/region/update_immediately", 1)
    for i in range(13):
        dref("sim/weather/region/wind_direction_degt[%d]" % i, a.wind_dir)
        dref("sim/weather/region/wind_speed_msc[%d]" % i, a.wind_kt * 0.514444)
        dref("sim/weather/region/turbulence[%d]" % i, a.turbulence)


def weather_loop():
    """Subscribe, write the weather, re-write it every 60 s, and log the
    read-back with the normal load factor (min/max per second) at 1 Hz."""
    for i, path in enumerate(WX_READ):
        wx_sock.sendto(struct.pack("<4sxii400s", b"RREF", 10, i, path.encode()),
                       (a.xplane, a.xplane_port))
    wx_sock.settimeout(0.2)
    last_w = last_log = 0.0
    gmin, gmax = 9.0, -9.0
    with open(os.path.join(OUT, "weather.jsonl"), "a") as f:
        while True:
            now = time.time()
            if PHASE.get("weather") and now - last_w > 60.0:
                weather_write()
                last_w = now
                say("weather written: %03.0f/%.0f kt, turbulence %.2f" % (
                    a.wind_dir, a.wind_kt, a.turbulence))
            try:
                data, _ = wx_sock.recvfrom(4096)
                if data[:4] == b"RREF":
                    body = data[5:]
                    for off in range(0, len(body) - 7, 8):
                        i, v = struct.unpack("<if", body[off:off + 8])
                        if 0 <= i < len(WX_SHORT):
                            wx[WX_SHORT[i]] = v
                    if "g_nrml" in wx:
                        gmin, gmax = min(gmin, wx["g_nrml"]), max(gmax, wx["g_nrml"])
            except socket.timeout:
                pass
            if now - last_log >= 1.0:
                last_log = now
                rec = dict(wx, t=round(now - T0, 1), phase=PHASE["name"],
                           g_min=round(gmin, 3), g_max=round(gmax, 3))
                f.write(json.dumps(rec) + "\n")
                f.flush()
                gmin, gmax = 9.0, -9.0


def grab(name):
    """A frame of the bench's display (the glass this gateway now drives)."""
    if not a.display:
        return
    d = os.path.join(OUT, "frames")
    os.makedirs(d, exist_ok=True)
    rc_ = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-i", a.display,
                          "-frames:v", "1", os.path.join(d, name + ".png")],
                         env=dict(os.environ, DISPLAY=a.display), timeout=20).returncode
    say("FRAME", name, "ok" if rc_ == 0 else "ffmpeg %d" % rc_, "| CAS", cas_lines())


def tap(xy, why):
    """A tap on the bench glass (xdotool), to show a tab: the CAS window has
    no key of its own."""
    if not a.display or not xy:
        return
    x, y = xy.split(",")
    rc_ = subprocess.run(["xdotool", "mousemove", x, y, "click", "1"],
                         env=dict(os.environ, DISPLAY=a.display), timeout=10).returncode
    say("GLASS: tap", xy, why, "ok" if rc_ == 0 else "xdotool %d" % rc_)


if a.xplane:
    wx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    wx_sock.bind(("0.0.0.0", a.weather_port))
    threading.Thread(target=weather_loop, daemon=True).start()
threading.Thread(target=trip_watch, daemon=True).start()


def on_cas(ident, limit):
    return until(lambda: any(c[1] == ident for c in cas_lines()), limit, "CAS shows %s" % ident)


def plant(key, value):
    BIAS[key] = value
    event("plant", key=key, bias=value)


def unplant(key):
    BIAS.pop(key, None)
    event("plant removed", key=key)


def soak_left():
    return a.soak_min * 60.0 - (time.time() - PHASE["soak_t0"])


def budget(limit):
    """A wait in the soak never runs more than a minute past its end, so the
    plants always fly inside the session (run xp1 nearly lost them)."""
    return max(20.0, min(limit, soak_left() + 60.0))


def lever(pct, why):
    rc["throttle"] = pwm(pct)
    pilot_send_rc()
    say("pilot: the lever at %d%% (%s)" % (pct, why))


def hdg_turn(turn, name):
    bug = (round(num("HEAD")) + turn) % 360
    setting("HEADBUG", bug)
    if r("APLAT") != "HDG":
        press("HDG")
        until(lambda: r("APLAT") == "HDG", 5, "HDG shown")
    ok = until(lambda: abs(wrap(num("HEAD") - bug)) < 5.0 and abs(num("ROLL")) < 5.0, budget(150),
               "on heading %d" % bug)
    step(name, ok, bug=bug, head=num("HEAD"))
    time.sleep(30)


def vs_to(rate, delta_ft, name):
    """From ALT: ALT SEL delta_ft away, VS at rate. The press syncs VSSEL to
    the rate flown (D2), so the rate is set again after it and read back
    (run xp1 asked +100 instead of +500)."""
    if r("APVERT") != "ALT":
        press("ALT")
        until(lambda: r("APVERT") == "ALT", 5, "ALT")
        time.sleep(3)
    target = int(round(num("ALT") / 100.0) * 100 + delta_ft)
    setting("ALTSEL", target)
    setting("VSSEL", rate)
    press("VS")
    until(lambda: r("APVERT") == "VS", 5, "VS shown")
    time.sleep(3)
    setting("VSSEL", rate)
    until(lambda: r("VSSEL") == str(rate), 5, "VSSEL %+d" % rate)
    until(lambda: r("APVERTARM") == "ALT", 5, "ALT armed")
    cap = until(lambda: r("APALTCAP") == "True", budget(240), "capture starts")
    done = until(lambda: r("APVERT") == "ALT" and r("APALTCAP") == "False", budget(120),
                 "captured: ALT at ALT SEL")
    step(name, cap and done, altsel=target, altref=r("APALTREF"), alt=num("ALT"), vssel=r("VSSEL"))


def soak_manoeuvres():
    for turn, name in ((90, "soak: HDG 90 R"), (-120, "soak: HDG 120 L"), (45, "soak: HDG 45 R")):
        hdg_turn(turn, name)
    time.sleep(30)
    lever(a.descent_throttle, "descent power")
    vs_to(-500, -1000, "soak: VS -500, captured 1,000 ft down")
    lever(a.throttle, "cruise power")
    time.sleep(60)
    lever(a.climb_throttle, "climb power")
    vs_to(500, 1000, "soak: VS +500, captured 1,000 ft up")
    lever(a.throttle, "cruise power")
    time.sleep(60)

    # NAV: SITLNAV1's plan laid out from here, flown until NAV drops past E
    trk = num("TRACK")
    lat, lon = here()
    L, off = a.leg_nm, a.offset_nm
    a0 = point(*point(lat, lon, trk + 90.0, off), trk + 180.0, 1.0)
    b0 = point(*point(lat, lon, trk + 90.0, off), trk, L)
    c0 = point(*b0, trk + 90.0, L)
    d0 = point(*c0, trk + 30.0, L)
    e0 = point(*d0, trk + 120.0, L)
    step("soak: plan loaded", commit([wp("A", *a0), wp("B", *b0), wp("C", *c0), wp("D", *d0),
                                      wp("E", *e0)], name="FGCMON"))
    step("soak: ACT 2", fplcmd("ACT 2"), xtk=r("XTRACK"))
    setting("HEADBUG", round(num("HEAD") + 30.0) % 360)
    if r("APLAT") != "HDG":         # a press in HDG toggles it off to ROL (run xp1)
        press("HDG")
        until(lambda: r("APLAT") == "HDG", 5, "HDG shown")
    if r("APLATARM") != "GPS":      # a press while armed disarms
        press("NAV")
    armed = until(lambda: r("APLATARM") == "GPS", 5, "NAV armed")
    cap = until(lambda: r("APLAT") == "GPS", budget(300), "NAV captures")
    step("soak: NAV armed and captured", armed and cap, xtk=r("XTRACK"))
    for slot, fix in ((3, "B"), (4, "C"), (5, "D")):
        ok, worst, seen = fly_leg_until(slot, budget(420), "NAV: the turn at %s" % fix)
        summary["turns"].append(dict(fix=fix, worst_xtk_nm=worst, modes=seen))
        step("soak: NAV turn at %s" % fix, ok and seen == ["GPS"], worst_xtk=worst)
    lost = until(lambda: r("APLAT") == "ROL", budget(420), "NAV lost past E")
    step("soak: NAV flown to past E", lost, msg=r("APMSG"))

    # HDG and ALT until the soak is long enough
    n = 0
    while soak_left() > 150:
        n += 1
        hdg_turn(90 if n % 2 else -90, "soak: HDG fill %d" % n)


def plants():
    # 3. AP MISCOMPARE: the EFIS's bank 8 deg off the inner loop's own
    PHASE["name"] = "miscompare"
    setting("HEADBUG", round(num("HEAD")) % 360)
    if r("APLAT") != "HDG":
        press("HDG")
    time.sleep(10)
    plant("ROLL", 8.0)
    t0 = time.time()
    got = until(lambda: r("APMISCMP") == "True", 4.0, "AP MISCOMPARE")
    step("AP MISCOMPARE: ROLL +8 raises it", got, s=round(time.time() - t0, 2), msg=r("APMSG"))
    step("AP MISCOMPARE: the CAS line", on_cas("APMISCMP", 3.0), cas=cas_lines())
    grab("miscompare")
    step("AP MISCOMPARE: the autopilot stays on", r("APENG") == "True")
    unplant("ROLL")
    step("AP MISCOMPARE: cleared", until(lambda: r("APMISCMP") == "False", 3.0, "cleared"))
    time.sleep(8)

    # 4. AP MISTRACK: in VS at -300 fpm, the EFIS's rate 900 fpm off
    PHASE["name"] = "mistrack"
    # VS refuses 0 fpm ("no vertical speed set"): a gentle descent, so the
    # plant reads as climbing the wrong way.
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100 - 3000))
    setting("VSSEL", -300)
    if r("APVERT") != "VS":
        press("VS")
    until(lambda: r("APVERT") == "VS", 5, "VS shown")
    time.sleep(3)
    setting("VSSEL", -300)
    until(lambda: r("VSSEL") == "-300", 5, "VSSEL -300")
    time.sleep(2)
    plant("VS", 900.0)
    t0 = time.time()
    got = until(lambda: r("APMISTRK") == "True", 30.0, "AP MISTRACK")
    step("AP MISTRACK: VS +900 raises it", got, s=round(time.time() - t0, 2), msg=r("APMSG"))
    step("AP MISTRACK: the CAS line", on_cas("APMISTRK", 3.0), cas=cas_lines())
    grab("mistrack")
    step("AP MISTRACK: the autopilot stays on", r("APENG") == "True")
    unplant("VS")
    step("AP MISTRACK: cleared", until(lambda: r("APMISTRK") == "False", 3.0, "cleared"))
    press("ALT")
    until(lambda: r("APVERT") == "ALT", 5, "ALT")
    time.sleep(10)

    # 5. AP LIMIT: the EFIS's bank 45 deg over
    PHASE["name"] = "limit"
    plant("ROLL", 45.0)
    t0 = time.time()
    got = until(lambda: r("APLIMIT") == "True", 4.0, "AP LIMIT")
    step("AP LIMIT: ROLL +45 raises it", got, s=round(time.time() - t0, 2), msg=r("APMSG"))
    step("AP LIMIT: the CAS line", on_cas("APLIMIT", 3.0), cas=cas_lines())
    step("AP LIMIT: an AUTO disengage", r("APENG") == "False" and r("APDISCSRC") == "AUTO",
         src=r("APDISCSRC"))
    step("AP LIMIT: the inner loop released", until(lambda: r("ILENG") == "False", 3.0,
                                                   "ILENG false"), ilmsg=r("ILMSG"))
    beat = r("APHBEAT")
    time.sleep(2.0)
    step("AP LIMIT: the heartbeat stopped", r("APHBEAT") == beat, before=beat, after=r("APHBEAT"))
    grab("limit")
    unplant("ROLL")
    time.sleep(3)
    press("DISC")
    step("AP LIMIT: cleared by the pilot's DISC", until(lambda: r("APLIMIT") == "False", 3.0,
                                                        "AP LIMIT cleared"))
    beat = r("APHBEAT")
    time.sleep(1.0)
    step("AP LIMIT: the heartbeat runs again", r("APHBEAT") != beat, before=beat,
         after=r("APHBEAT"))
    grab("after")
    PHASE["name"] = "end"


try:
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    with st_lock:
        alive = st.get("mode") == "FBWA" and st.get("armed")
    if not alive:
        fail("ArduPlane not armed in FBWA at READY (%s)" % st.get("mode"))
    step("caps", "NAV" in r("APCAPS").split(","), caps=r("APCAPS"))
    if not until(lambda: r("LAT") not in ("", "0.0") and r("GS") not in ("", "0.0"), 30,
                 "the EFIS's position"):
        fail("no LAT/LONG/GS for the engine")
    if a.go_file:
        open(os.path.join(OUT, "READY"), "w").write(json.dumps(
            {k: r(k) for k in ("APCAPS", "ILCAPS", "ALT", "HEAD", "IAS", "MAGVAR", "LAT", "LONG")}))
        say("READY: release the bench hold, then touch", a.go_file)
        while not os.path.exists(a.go_file):
            if os.path.exists(STOP):
                raise SystemExit("STOP")
            time.sleep(1)
        say("GO")
        alt0 = num("ALT")
        until(lambda: abs(num("ALT") - alt0) > 5 or abs(num("VS")) > 50, 120, "the sim runs")
        time.sleep(20)          # the pilot's hands settle it in FBWA
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))

    # 1. the weather, then engage and hold the altitude
    PHASE["weather"] = True
    time.sleep(5)
    step("weather read back", abs(wx.get("rturb0", -1.0) - a.turbulence) < 0.01,
         **{k: wx.get(k) for k in WX_SHORT})
    press("AP")
    ok = until(lambda: r("APENG") == "True", 5, "AP engaged")
    step("engage", ok and r("APLAT") == "ROL", mode=fmode())
    if r("APVERT") != "ALT":
        press("ALT")
    until(lambda: r("APVERT") == "ALT", 5, "ALT")

    # 2. the soak: nothing planted, every verdict a trip
    PHASE.update(name="soak", soak_t0=time.time())
    event("soak starts", minutes=a.soak_min, weather={k: wx.get(k) for k in WX_SHORT})
    tap(a.cas_tab, "the CAS tab")
    grab("soak-start")
    if not a.no_manoeuvres:
        soak_manoeuvres()
    while soak_left() > 0:
        time.sleep(1)
    soak_s = round(time.time() - PHASE["soak_t0"], 1)
    PHASE["name"] = "plants"
    step("soak: no monitor trip and no AP line on CAS", not TRIPS, minutes=round(soak_s / 60.0, 1),
         trips=TRIPS[:20])
    grab("soak-end")

    plants()
finally:
    try:
        tap(a.home_tab, "the Map tab again")
    except Exception as e:
        say("tap:", e)
    say("summary:", json.dumps(summary))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    for p in plugins:
        try:
            p.shutdown()
        except Exception as e:
            say("shutdown", p.name, e)
    cleanup()           # os._exit skips atexit
    os._exit(0)
