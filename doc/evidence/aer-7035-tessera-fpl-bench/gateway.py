"""AER-7035 (TESS7): the bench half of the flight plan page's sim-bench leg.

One process, run from a checkout of fix-gateway #351: the database, the
xplane plugin (read-only RREF: LAT, LONG, GS, TRACK, MAGVAR, ALT, on a spare
udp_in; no send:, no dataref_writes:, no autopilot), the flight plan engine
(its state file in <outdir>), and the Tessera plugin on the real panel with
the flight plan page as its only page.  The bench's own fixgw must be stopped
first (session.sh does it), since the panel's port takes one host.

A driver thread then stands in for the pilot and the GPS:
  - GPS_FIX_TYPE 3 and GPS_ACCURACY_HORIZ 30 ft once a second while X-Plane's
    position is live (the synthetic tier publishes the same; X-Plane has no
    fix type), and the route block KSBA + KSMX RNAV 30 via GVO, committed as
    the pyEfis editor commits it (fplroute, CIFP 2611).
  - Step A, approach activation: AD_PRESS 15 (APR) on the panel's own port.
  - Step B, after the engine sequences GVO: ENC3 knob steps to ELZUS, then
    AD_PRESS 13 (DIRECT).
  - Step C, near PAMJI: AD_PRESS 16 twice (SUSP, then RESUME).
A press is the firmware's own `AD_PRESS <id>`, written from a second fd
(O_WRONLY|O_NOCTTY), which queues the same record_event as a touch (AER-6622).

Usage: gateway.py <fixgw-tree> <outdir> [--xp HOST] [--max-s S]
Stops on <outdir>/STOP or after --max-s.  Logs <outdir>/bus.csv at 2 Hz and
every step to <outdir>/gateway.log.
"""
import argparse
import csv
import os
import subprocess
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--xp", default="10.110.10.167")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--udp-in", type=int, default=49035)      # bench 49001, ADF 49032/49033
ap.add_argument("--netfix-port", type=int, default=3495)  # bench 3490
ap.add_argument("--port", default="/dev/tessera")
ap.add_argument("--max-s", type=float, default=1800)
ap.add_argument("--dry", action="store_true", help="no panel, no X-Plane wait: check the wiring")
ap.add_argument("--rehearse", action="store_true",
                help="daytime: the real panel, no X-Plane; a fixed position 4.4 nm before GVO "
                     "and no waits for sequencing")
a = ap.parse_args()
a.out = os.path.abspath(a.out)
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
ev = open(os.path.join(a.out, "gateway.log"), "a", buffering=1)


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    ev.write(line + "\n")
    print(line, flush=True)


def stopping():
    return os.path.exists(STOP)


os.chdir(a.src)
sys.path.insert(0, os.path.join(a.src, "src"))
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
from fixgw import cfg  # noqa: E402
import fixgw.plugins.flightplan as flightplan  # noqa: E402
import fixgw.plugins.netfix as netfix  # noqa: E402
import fixgw.plugins.tessera as tessera  # noqa: E402
import fixgw.plugins.xplane as xplane  # noqa: E402
from fixgw.plugins.tessera import fplpage  # noqa: E402
from fixgw.sim import fplroute  # noqa: E402
from fixgw.sim.cifp import Cifp  # noqa: E402
from fixgw.sim.profile import load_profile  # noqa: E402

quorum.nodeid = 1
quorum.vote_key = "QVOTE1"
fixdb.init("src/fixgw/config/database.yaml")
while True:
    try:
        fixdb.get_raw_item("ZZLOADER")
        break
    except Exception:
        time.sleep(0.01)

with open("src/fixgw/config/connections/flightplan.yaml") as f:
    fc, fmeta = cfg.from_yaml(f.read(), metadata=True)
fcfg = dict(fc["flightplan"], state_file=os.path.join(a.out, "flightplan_state.json"),
            restore_delay=0.0, CONFIGPATH=os.path.join(a.src, "src/fixgw/config"))
fcfg.pop("load"), fcfg.pop("module")
fpl = flightplan.Plugin("flightplan", fcfg, fmeta)

xcfg = {"ipaddress": a.xp, "udp_in": a.udp_in, "udp_out": a.xp_port, "dataref_hz": 10,
        "datarefs": {"LAT": "sim/flightmodel/position/latitude",
                     "LONG": "sim/flightmodel/position/longitude",
                     "GS": ["sim/flightmodel/position/groundspeed", 1.943844],
                     "TRACK": "sim/flightmodel/position/hpath",
                     "MAGVAR": "sim/flightmodel/position/magnetic_variation",
                     "ALT": ["sim/flightmodel/position/elevation", 3.280840]}}
xpl = None if (a.dry or a.rehearse) else xplane.Plugin("xplane", xcfg, {})

tcfg = {"port": a.port, "pages": [{"file": "tessera/flightplan.yaml"}],
        "CONFIGPATH": os.path.join(a.src, "src/fixgw/config"), "identify_interval": 10.0}
tes = None if a.dry else tessera.Plugin("tessera", tcfg, {})
nfx = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1", "port": a.netfix_port,
                               "buffer_size": 1024, "timeout": 1.0}, {})

head = open(os.path.join(a.src, "HEAD_SHA")).read().strip() \
    if os.path.exists(os.path.join(a.src, "HEAD_SHA")) else "?"

KEYS = ("LAT", "LONG", "GS", "TRACK", "MAGVAR", "FPLSEQ", "FPLLDSEQ", "FPLCMD", "FPLCMDACK",
        "FPLMSG", "FPLSTATE", "FPLACTLEG", "FPLPHASE", "FPLAPR", "WPNAME", "WPDIS", "WPETE", "ENC3")


def val(k):
    return fixdb.read(k)[0]


def flags(r):
    return "".join(c for c, on in zip("obfs", r[2:6]) if on)


def panel_status():
    """What the panel last accepted on the status and command keys: the
    firmware's answer, not the plugin's intent."""
    if tes is None or tes.thread.acked is None:
        return ""
    import json
    keys = {k["id"]: k for k in json.loads(tes.thread.acked)["buttons"]}
    out = []
    for i in (2, 3, 4, 5, 8, 12, 16):
        k = keys.get(i, {})
        out.append("%d:%s/%s" % (i, k.get("gauge", {}).get("t", ""), k.get("label", "")))
    return " ".join(out)


def bench_fixgw_active():
    r = subprocess.run(["systemctl", "is-active", "fixgw.service"], capture_output=True, text=True)
    return r.stdout.strip()


def press(key_id, why):
    """The firmware's AD_PRESS, from a second fd on the panel's port."""
    state = bench_fixgw_active()
    if state != "inactive":
        log("driver: bench fixgw is", state, "-- stopping it before the press")
        subprocess.run(["sudo", "systemctl", "stop", "fixgw.service"])
        time.sleep(3)
    before = (val("FPLCMD"), val("FPLCMDACK"), tes.thread.counters["commands"])
    fd = os.open(a.port, os.O_WRONLY | os.O_NOCTTY)
    try:
        os.write(fd, ("AD_PRESS %d\n" % key_id).encode())
    finally:
        os.close(fd)
    log("driver: AD_PRESS", key_id, "(%s)" % why, "before: FPLCMD %r ACK %s commands %d" % before)
    t0 = time.time()
    while time.time() - t0 < 5:
        if val("FPLCMD") != before[0] and abs(int(val("FPLCMDACK"))) == fplpage.command_seq(val("FPLCMD")):
            break
        time.sleep(0.05)
    time.sleep(0.6)  # the panel's answer to the push that shows the result
    log("driver: after press %d:" % key_id, "FPLCMD %r ACK %s MSG %r STATE %s ACTLEG %s WPNAME %r WPDIS %.2f"
        % (val("FPLCMD"), val("FPLCMDACK"), val("FPLMSG"), val("FPLSTATE"), val("FPLACTLEG"),
           val("WPNAME"), val("WPDIS")),
        "| counters", dict((k, tes.thread.counters[k]) for k in ("presses", "commands", "alerts", "acks")),
        "| panel shows", panel_status())


def wait(cond, timeout, what):
    t0 = time.time()
    while not stopping() and time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.25)
    log("driver: gave up waiting for", what, "after", timeout, "s")
    return False


def fake_position():
    """--rehearse: 4.4 nm south-east of GVO, tracking 317 deg true to it, at 110 kt."""
    while not stopping():
        for k, v in (("LAT", 34.4770), ("LONG", -120.0300), ("GS", 110.0), ("TRACK", 317.0),
                     ("MAGVAR", -11.9), ("ALT", 6000.0)):
            fixdb.write(k, v)
        time.sleep(0.2)


def gps_standin():
    while not stopping():
        r = fixdb.read("LAT")
        if time.time() - fixdb.get_raw_item("LAT").timestamp < 2.0 and r[0] != 0.0:
            fixdb.write("GPS_FIX_TYPE", 3)
            fixdb.write("GPS_ACCURACY_HORIZ", 30.0)
        time.sleep(1.0)


def driver():
    if not wait(lambda: time.time() - fixdb.get_raw_item("LAT").timestamp < 2.0
                and val("LAT") > 30 and val("GS") > 60, 900, "X-Plane position at speed"):
        return
    log("driver: X-Plane live at %.4f %.4f GS %.0f TRACK %.0f MAGVAR %.1f"
        % (val("LAT"), val("LONG"), val("GS"), val("TRACK"), val("MAGVAR")))
    if not wait(lambda: tes.thread.acked is not None, 60, "the panel accepting the page"):
        return
    prof = load_profile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine_route.yaml"))
    cifp = Cifp(prof.cifp_file)
    slots, segs, name, aprtype = fplroute.route_slots(cifp, prof)
    seq = int(val("FPLSEQ")) + 1
    for k, v in fplroute.route_block_writes(slots, segs, name, aprtype, cifp.cycle, seq):
        fixdb.write(k, v)
    log("driver: committed route seq", seq, [s["ID"] for s in slots], "LDSEQ", val("FPLLDSEQ"),
        "MSG %r" % val("FPLMSG"))
    time.sleep(5)
    log("driver: panel shows", panel_status())
    # A: Activate Approach -- direct to the approach's first fix, GVO (slot 2).
    press(15, "APR")
    # B: after GVO sequences (the engine moves to slot 3, NIRLE), knob to ELZUS (slot 4) and DIRECT.
    if a.rehearse:
        time.sleep(5)
    elif not wait(lambda: int(val("FPLACTLEG")) >= 3, 900, "GVO to sequence"):
        return
    log("driver: GVO sequenced: ACTLEG", val("FPLACTLEG"), "STATE", val("FPLSTATE"))
    time.sleep(2 if a.rehearse else 20)
    page = tes.pages[0]
    steps = 4 - (page.highlight or 1)
    fixdb.write("ENC3", steps)
    fixdb.write("ENC3", 0)
    wait(lambda: page.highlight == 4, 5, "the highlight on ELZUS")
    time.sleep(1.0)
    log("driver: knob", steps, "-> highlight", page.highlight, "| panel shows", panel_status())
    press(13, "DIRECT ELZUS")
    # C: once past ELZUS, SUSP then RESUME.
    if a.rehearse:
        time.sleep(5)
    elif not wait(lambda: int(val("FPLACTLEG")) >= 5, 900, "ELZUS to sequence"):
        return
    log("driver: ELZUS sequenced: ACTLEG", val("FPLACTLEG"), "STATE", val("FPLSTATE"))
    time.sleep(3 if a.rehearse else 15)
    press(16, "SUSP")
    time.sleep(3 if a.rehearse else 20)
    press(16, "RESUME")
    log("driver: done")
    if a.rehearse:
        open(STOP, "w").close()


fpl.start()
if xpl:
    xpl.start()
if tes:
    tes.start()
nfx.start()
log("gateway: fix-gateway", head, "netfix 127.0.0.1:%d, xplane udp_in %d -> %s:%d, panel %s"
    % (a.netfix_port, a.udp_in, a.xp, a.xp_port, a.port))
if a.dry:
    prof = load_profile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine_route.yaml"))
    slots, segs, name, aprtype = fplroute.route_slots(Cifp(prof.cifp_file), prof)
    log("gateway: dry run: plugins built, route", [s["ID"] for s in slots], name)
    nfx.shutdown()
    fpl.shutdown()
    sys.exit(0)
if a.rehearse:
    threading.Thread(target=fake_position, daemon=True).start()
threading.Thread(target=gps_standin, daemon=True).start()
threading.Thread(target=driver, daemon=True).start()

t0 = time.time()
with open(os.path.join(a.out, "bus.csv"), "a", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["utc"] + [x for k in KEYS for x in (k, k + "_flags")] + ["panel"])
    try:
        while not stopping() and time.time() - t0 < a.max_s:
            row = [time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())]
            for k in KEYS:
                r = fixdb.read(k)
                row += [r[0], flags(r)]
            w.writerow(row + [panel_status()])
            fh.flush()
            time.sleep(0.5)
    finally:
        log("gateway: tessera status", dict(tes.get_status()))
        nfx.shutdown()
        tes.shutdown()
        if xpl:
            xpl.shutdown()
        fpl.shutdown()
        log("gateway: stopped")
