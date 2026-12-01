"""AER-7017 (PROV2): ALT is X-Plane's indicated altitude, on the live sim.

Runs on the Beelink inside a sim-bench session, as sim_follow.py's start
hook. It does not touch the bench's own fixgw, its config or its checkout:
it loads this branch's database and runs this branch's xplane plugin (the
shipped ALT and TALT datarefs, and the autopilot adapter, which keeps BARO in
step with the sim's pilot-side baro dial), the compute plugin (PALT) and a
netfix server on a spare port, in this process. A private pyEfis on a virtual
display reads that netfix, so its tape is this branch's ALT.

Beside it:
  - a second socket reads X-Plane's own altimeter (altitude_ft_pilot), baro
    dial and elevation: the truth, outside the code under test;
  - the bench's own gateway (netfix 3490, its live config maps ALT from the
    sim's elevation) is read for ALT and BARO: the same flight with the
    mapping the bench has today.

Steps, by phase (column `phase` in capture.csv). Each BARO change is a write
on this branch's bus, the path the pyEfis baro knob uses; the adapter puts it
on the sim's dial.
  base    20 s at the sim's own setting
  up      BARO = start + 0.25 inHg, 30 s
  down    BARO = start - 0.25 inHg, 30 s
  back    BARO = start, 30 s
Glass frames, 3 s after each step and at each phase's end: the private pyEfis
(display :7, branch) and the bench kiosk (display :0, the bench's mapping).
The sim's baro is put back as it was at the end, by the bus and by DREF.

Usage: capture.py <srcdir> <outdir> --xp HOST [--xp-port N] [--max-s 600]
                  [--glass] [--hold-scale 1.0]
"""
import argparse
import csv
import os
import socket
import struct
import subprocess
import sys
import threading
import time

UDP_IN = 49037        # this harness's plugin; the bench's fixgw has 49001
NETFIX_PORT = 3597    # this harness's netfix; the bench's is 3490
STEP_INHG = 0.25
BARO_DREF = "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--xp", required=True, help="X-Plane host; no default, on purpose")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--max-s", type=float, default=600)
ap.add_argument("--hold-scale", type=float, default=1.0, help="dry runs: shorten the phases")
ap.add_argument("--glass", action="store_true", help="grab :7 (branch) and :0 (bench) frames")
ap.add_argument("--dev-port", type=int, default=3490, help="the bench gateway's netfix")
a = ap.parse_args()
a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
XP = (a.xp, a.xp_port)
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
ev = open(os.path.join(a.out, "capture.log"), "a", buffering=1)


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    ev.write(line + "\n")
    print(line, flush=True)


# --- X-Plane, directly: the altimeter the sim draws -------------------------
RAW = ["sim/cockpit2/gauges/indicators/altitude_ft_pilot",
       BARO_DREF,
       "sim/flightmodel/position/elevation",
       "sim/time/paused"]
SHORT = ["xp_ind_ft", "xp_baro", "xp_elev_m", "xp_paused"]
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


# --- the bench's own gateway: ALT and BARO over netfix ------------------------
dev = {}


def dev_rx():
    # One connection and a plain recv buffer (no makefile with a timeout).
    while not quit_.is_set():
        try:
            s = socket.create_connection(("127.0.0.1", a.dev_port), timeout=3)
        except OSError:
            time.sleep(2)
            continue
        buf = b""
        try:
            while not quit_.is_set():
                s.sendall(b"@rALT\n@rBARO\n")
                end = time.time() + 0.4
                while time.time() < end:
                    s.settimeout(max(0.05, end - time.time()))
                    try:
                        chunk = s.recv(4096)
                    except socket.timeout:
                        break
                    if not chunk:
                        raise OSError("closed")
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        p = line.decode(errors="replace").strip().split(";")
                        if len(p) >= 3 and p[0] in ("@rALT", "@rBARO"):
                            try:
                                dev[p[0][2:]] = (time.time(), float(p[1]), p[2])
                            except ValueError:
                                pass
                time.sleep(0.1)
        except OSError:
            pass
        finally:
            s.close()


def dv(k):
    t, v, fl = dev.get(k, (0, None, ""))
    return (v, fl) if time.time() - t < 2 else (None, "")


threading.Thread(target=xp_rx, daemon=True).start()
threading.Thread(target=dev_rx, daemon=True).start()
t0 = time.time()


def stopping():
    return os.path.exists(STOP) or time.time() - t0 > a.max_s


log("waiting for X-Plane's altimeter datarefs at %s:%d" % XP)
warned = False
while not stopping() and any(xv(i) is None for i in (0, 1, 2)):
    if time.time() - t0 > 60 and not warned:
        log("nothing heard from X-Plane in 60 s")
        warned = True
    time.sleep(0.5)
if stopping():
    log("X-Plane never answered; nothing driven")
    quit_.set()
    sys.exit(0)
# Let the driver's air start settle and its autopilot couple first.
log("X-Plane answering; settling for", 90 * a.hold_scale, "s")
end = time.time() + 90 * a.hold_scale
while time.time() < end and not stopping():
    time.sleep(0.5)
orig_baro = xv(1)
if stopping() or orig_baro is None:
    log("stopped, or X-Plane went quiet, before any step; nothing driven")
    quit_.set()
    sys.exit(0)
log("probe: xp altitude_ft_pilot", xv(0), "baro", orig_baro, "elevation ft", xv(2) * 3.28084,
    "bench ALT", dv("ALT"), "bench BARO", dv("BARO"))

# --- this branch's bus --------------------------------------------------------
os.chdir(a.src)
sys.path.insert(0, os.path.join(a.src, "src"))
import yaml  # noqa: E402
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
from fixgw import cfg  # noqa: E402
import fixgw.plugins.compute as compute  # noqa: E402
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
with open("src/fixgw/config/connections/compute.yaml") as f:
    cc, meta = cfg.from_yaml(f.read(), metadata=True)
comp = compute.Plugin("compute", cc["compute"], meta)
with open("src/fixgw/config/connections/xplane.yaml") as f:
    shipped = yaml.safe_load(f)["xplane"]["datarefs"]
xcfg = {"ipaddress": XP[0], "udp_in": UDP_IN, "udp_out": XP[1],
        "dataref_hz": 10,
        # the shipped ALT and TALT rows, nothing else: this harness writes no
        # position, attitude or guidance anywhere
        "datarefs": {"ALT": shipped["ALT"], "TALT": shipped["TALT"]},
        "autopilot": {"enabled": True}}
log("harness: xplane datarefs", xcfg["datarefs"])
xpl = xplane.Plugin("xplane", xcfg, {})
nfx = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1", "port": NETFIX_PORT,
                               "buffer_size": 1024, "timeout": 1.0}, {})
procs = []
BUS = ["ALT", "TALT", "BARO", "PALT"]
phase = ["probe"]


def bus(k):
    r = fixdb.read(k)
    fl = "".join(c for c, on in zip("obfs", r[2:6]) if on)
    return r[0], fl


def start_glass():
    """Copy the bench's pyEfis config, point it at this harness's netfix, and
    run it on Xvfb :7. The kiosk (:0) and its config are not touched."""
    if os.path.exists("/tmp/.X11-unix/X7"):
        log("glass: display :7 already exists; no private pyEfis")
        return False
    cfgdir = os.path.join(a.out, "pyefis-config")
    subprocess.run(["rm", "-rf", cfgdir])
    subprocess.run(["cp", "-a", os.path.expanduser("~/makerplane/pyefis/config"), cfgdir], check=True)
    main = os.path.join(cfgdir, "main", "default.yaml")
    with open(main) as fh:
        text = fh.read()
    with open(main, "w") as fh:
        fh.write(text.replace("FixPort: 3490", "FixPort: %d" % NETFIX_PORT))
    procs.append(subprocess.Popen(["Xvfb", ":7", "-screen", "0", "1920x1080x24", "-nolisten", "tcp"],
                                  stdout=open(os.path.join(a.out, "xvfb.log"), "w"),
                                  stderr=subprocess.STDOUT, start_new_session=True))
    time.sleep(3)
    # A HOME of its own, whose .asoundrc sends ALSA's default device to null:
    # the private panel's CAS tones must not sound on the bench's speaker.
    home = os.path.join(a.out, "home")
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, ".asoundrc"), "w") as fh:
        fh.write("pcm.!default { type null }\n")
    env = dict(os.environ, DISPLAY=":7", QT_QPA_PLATFORM="xcb", HOME=home)
    env.pop("PYTHONPATH", None)
    procs.append(subprocess.Popen([os.path.expanduser("~/pyefis-venv/bin/pyefis"),
                                   "--config-file", os.path.join(cfgdir, "default.yaml")],
                                  env=env, cwd=cfgdir,
                                  stdout=open(os.path.join(a.out, "pyefis.log"), "w"),
                                  stderr=subprocess.STDOUT, start_new_session=True))
    time.sleep(30)
    alive = procs[-1].poll() is None
    log("glass: Xvfb :7 pid", procs[0].pid, "pyEfis pid", procs[-1].pid,
        "alive" if alive else "EXITED rc=%s" % procs[-1].returncode)
    return alive


def grab(tag):
    if not a.glass:
        return
    for disp, side in ((":7", "branch"), (":0", "bench")):
        out = os.path.join(a.out, "%s_%s.png" % (tag, side))
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                            "-video_size", "1920x1080", "-i", disp, "-frames:v", "1", out],
                           capture_output=True, text=True, timeout=20,
                           env=dict(os.environ, DISPLAY=disp))
        log("grab", tag, side, "rc=%d" % r.returncode, r.stderr.strip()[-200:])


def state():
    elev = xv(2)
    return " ".join("%s=%s/%s" % ((k,) + bus(k)) for k in BUS) + \
        " xp_ind=%s xp_baro=%s xp_elev_ft=%s bench_ALT=%s bench_BARO=%s" % (
            xv(0), xv(1), None if elev is None else round(elev * 3.28084, 1),
            dv("ALT")[0], dv("BARO")[0])


def recorder(w, f):
    while not quit_.is_set():
        row = [time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "%.1fZ" % (time.time() % 1),
               round(time.time() - t0, 2), phase[0]]
        row += ["" if v is None else round(v, 4) for v in (xv(i) for i in range(len(RAW)))]
        for k in BUS:
            v, fl = bus(k)
            row += [round(v, 3), fl]
        for k in ("ALT", "BARO"):
            v, fl = dv(k)
            row += ["" if v is None else v, fl]
        w.writerow(row)
        f.flush()
        time.sleep(0.2)


def hold(name, secs):
    phase[0] = name
    log("phase", name, "for", secs, "s;", state())
    time.sleep(3)
    grab(name + "_3s")
    end = time.time() + secs * a.hold_scale
    while time.time() < end and not stopping():
        time.sleep(0.5)
    log("phase", name, "end;", state())
    grab(name + "_end")


def set_baro(v):
    fixdb.write("BARO", round(v, 2))
    log("bus BARO <-", round(v, 2))


def run():
    comp.start()
    xpl.start()
    nfx.start()
    log("harness: fix-gateway", open(os.path.join(a.src, "HEAD_SHA")).read().strip(),
        "plugins up; netfix 127.0.0.1:%d" % NETFIX_PORT)
    if a.glass and not start_glass():
        a.glass = False
    f = open(os.path.join(a.out, "capture.csv"), "w", newline="")
    w = csv.writer(f)
    w.writerow(["utc", "t", "phase"] + SHORT + ["%s%s" % (k, s) for k in BUS for s in ("", "_flags")]
               + ["bench_ALT", "bench_ALT_flags", "bench_BARO", "bench_BARO_flags"])
    threading.Thread(target=recorder, args=(w, f), daemon=True).start()
    # The adapter seeds BARO from the sim's dial; wait for it and for ALT.
    end = time.time() + 30
    while time.time() < end and not stopping():
        if bus("ALT")[1] == "" and abs(bus("BARO")[0] - orig_baro) < 0.005:
            break
        time.sleep(0.5)
    log("seeded;", state())
    hold("base", 20)
    set_baro(orig_baro + STEP_INHG)
    hold("up", 30)
    set_baro(orig_baro - STEP_INHG)
    hold("down", 30)
    set_baro(orig_baro)
    hold("back", 30)


try:
    run()
except BaseException as e:
    log("FAILED", repr(e))
finally:
    phase[0] = "restore"
    try:
        set_baro(orig_baro)
        time.sleep(1.5)
    except Exception as e:
        log("restore via bus failed", e)
    dref(BARO_DREF, orig_baro)
    time.sleep(1)
    log("restored: xp baro", xv(1), "start was", orig_baro)
    quit_.set()
    for pr in reversed(procs):
        pr.terminate()
    for p in (nfx, xpl, comp):
        try:
            p.shutdown()
        except Exception as e:
            log("shutdown", p, e)
    log("done")
    os._exit(0)
