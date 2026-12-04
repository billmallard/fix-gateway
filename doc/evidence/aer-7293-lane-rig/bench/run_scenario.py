#!/usr/bin/env python3
"""Run one lane-rig scenario on a bench box and judge it (LRIG0, AER-7293).

The CERT13a two-lane harness (doc/evidence/aer-6243-two-lanes/bench),
generalised: its pty CAN-FIX hub joins the lanes and its recorder logs
them, unchanged but for the recorder's key list.  What is new is the
source of each lane.  Instead of both lanes reading X-Plane through the
xplane plugin, each lane's gateway runs the plugin it uses in the aircraft
(mavlink, onspeed or dronecan), and fixgw.tools.lanesim plays that unit
over a pty from one truth, X-Plane's or a synthetic profile's, with the
scenario's faults on each lane.

    python3 run_scenario.py SCENARIO RUN_DIR [--src FGW_SRC] [--xp HOST]
                            [--ports 3495,3496] [--python PY]

RUN_DIR gets: lane<n>/lane.yaml and gateway.log, hub.json and hub.csv,
events.csv and seconds.csv (the recorder), truth.csv (truth and each lane's
sent values on the run clock), clock.json, summary.md and results.json.
The scenario file is copied in before anything starts, so the criteria on
record are the ones written before the run.  Exit status 0 is a pass.

Each scenario file names synthetic truth.  --xp HOST runs the same
scenario, faults and criteria unchanged, with truth read from X-Plane at
HOST over RREF instead (read-only).  The run refuses to start if X-Plane
has sent nothing in 30 s.
"""

import argparse
import csv
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
CERT13A = os.path.join(HERE, "..", "..", "aer-6243-two-lanes", "bench")

ap = argparse.ArgumentParser()
ap.add_argument("scenario")
ap.add_argument("run")
ap.add_argument("--src", default=os.path.join(HERE, "..", "..", "..", "..", "src"))
ap.add_argument("--xp")
ap.add_argument("--ports", default="3495,3496")
ap.add_argument("--python", default=sys.executable)
args = ap.parse_args()
SRC = os.path.abspath(args.src)
sys.path.insert(0, SRC)

from fixgw.tools.lanesim import scenario as scn  # noqa: E402
from fixgw.tools.lanesim import truth as truths  # noqa: E402
from fixgw.tools.lanesim.lane import LaneEmulator  # noqa: E402
from fixgw.tools.lanesim.truth import CHANNELS  # noqa: E402

CONFIG = os.path.join(SRC, "fixgw", "config")
DRIVER = (
    "import sys; sys.argv = ['fixgw', '--config-file', sys.argv[1]]; "
    "import fixgw.server as server; server.main()"
)

run = os.path.abspath(args.run)
os.makedirs(run, exist_ok=True)
shutil.copy(args.scenario, os.path.join(run, "scenario.yaml"))
sc = scn.load(os.path.join(run, "scenario.yaml"))
if sorted(sc.lanes) != [1, 2]:
    sys.exit("the CERT13a hub joins exactly lanes 1 and 2")
ports = {1: int(args.ports.split(",")[0]), 2: int(args.ports.split(",")[1])}
for p in ports.values():
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", p)) == 0:
            sys.exit(f"port {p} is already answering: another run, or a gateway, holds it")

spec = dict(sc.truth)
if args.xp:
    spec = {"source": "xplane", "host": args.xp, "port": 49000, "local_port": 49073}
truth = truths.from_spec(spec)
truth.start()
if isinstance(truth, truths.XPlaneTruth):
    deadline = time.monotonic() + 30
    while truth.age() is None and time.monotonic() < deadline:
        time.sleep(0.2)  # waiting for X-Plane's first RREF packet
    if truth.age() is None:
        truth.stop()
        sys.exit(f"X-Plane at {spec['host']}:{spec.get('port', 49000)} sent nothing in 30 s")
    print("X-Plane truth:", {k: round(v, 2) for k, v in truth.sample(0).items()})

procs = {}
# A session's end hook stops a run with SIGTERM: leave through the finally
# below, so the gateways, hub and recorder are stopped too.
signal.signal(signal.SIGTERM, lambda *a: sys.exit("stopped by SIGTERM"))


def spawn(name, argv, env=None):
    log = open(os.path.join(run, f"{name}.log"), "w")
    procs[name] = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    return procs[name]


def stop(*names):
    for name in names:
        p = procs.get(name)
        if p and p.poll() is None:
            p.send_signal(signal.SIGTERM)
    for name in names:
        p = procs.get(name)
        if p:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


def stop_all():
    # The gateways before their bus and their sensors, so neither shows up
    # in their logs as a fault at the end of the run.
    stop("recorder", "gw1", "gw2")
    stop("hub")


# The run clock: t = 0 after the settle time, when the scenario starts.
clock = time.monotonic() + sc.settle
wall0 = time.time() + sc.settle
truth_log = open(os.path.join(run, "truth.csv"), "w", newline="")
tw = csv.writer(truth_log)
chans = sorted(CHANNELS)
tw.writerow(["t", "lane", "health_failed"] + chans + ["truth_" + c for c in chans])


log_lock = threading.Lock()


def logger(lane):
    def log(t, tr, values, failed):
        def fmt(v):
            return "" if v is None else f"{v:.4f}"

        with log_lock:
            tw.writerow([f"{t:.3f}", lane, int(failed)] + [fmt(values.get(c)) for c in chans]
                        + [fmt(tr.get(c)) for c in chans])

    return log


ems = {}
try:
    for n, lane in sc.lanes.items():
        ems[n] = LaneEmulator(lane["protocol"], truth, sc.fault_set(n), sc.rate,
                              log=logger(n))
    spawn("hub", [sys.executable, os.path.join(CERT13A, "hub.py"), run])
    for _ in range(50):
        if os.path.exists(os.path.join(run, "hub.json")):
            break
        time.sleep(0.1)  # the hub writes hub.json once its ptys are open
    hub_paths = json.load(open(os.path.join(run, "hub.json")))["paths"]

    for n, lane in sc.lanes.items():
        with open(os.path.join(CONFIG, f"two_lane_{n}.yaml")) as f:
            cfg = yaml.safe_load(f)
        d = os.path.join(run, f"lane{n}")
        os.makedirs(d, exist_ok=True)
        shutil.copy(os.path.join(CONFIG, "preferences.yaml"), d)
        cfg["database file"] = os.path.join(CONFIG, "database.yaml")
        cfg["initialization files"] = [
            os.path.join(CONFIG, p.replace("{CONFIG}/", "")) for p in cfg["initialization files"]
        ]
        conns = cfg["connections"]
        conns["netfix"].update(host="127.0.0.1", port=ports[n])
        conns["canfix"].update(interface="serial", channel=hub_paths[n - 1],
                               mapfile=os.path.join(CONFIG, "canfix", "two_lane_map.yaml"))
        name, conn = scn.lane_connection(lane["protocol"], ems[n].port_path, lane.get("options"))
        conns[name] = conn
        path = os.path.join(d, "lane.yaml")
        with open(path, "w") as f:
            yaml.safe_dump(cfg, f)
        env = dict(os.environ, PYTHONPATH=SRC + os.pathsep + os.environ.get("PYTHONPATH", ""))
        spawn(f"gw{n}", [args.python, "-c", DRIVER, path], env)

    for em in ems.values():
        em.start(clock)
    keys = sorted({c["key"] for c in sc.criteria if "key" in c})
    spawn("recorder", [sys.executable, os.path.join(CERT13A, "recorder.py"), run,
                       str(ports[1]), str(ports[2]), ",".join(keys)])
    json.dump({"wall0": wall0, "settle": sc.settle, "duration": sc.duration,
               "truth": spec, "ports": ports}, open(os.path.join(run, "clock.json"), "w"))
    print(f"running {sc.name}: settle {sc.settle} s, then {sc.duration} s", flush=True)
    while time.monotonic() < clock + sc.duration:
        for name, p in procs.items():
            if p.poll() is not None:
                raise SystemExit(f"{name} exited ({p.returncode}) during the run; see {name}.log")
        if isinstance(truth, truths.XPlaneTruth) and (truth.age() or 0) > 2.0:
            print(f"warning: X-Plane silent for {truth.age():.1f} s", flush=True)
        time.sleep(0.5)  # the run's own length
finally:
    stop_all()
    for em in ems.values():
        em.close()
    truth.stop()
    truth_log.close()

# Judge, on the run clock.
samples = {}
with open(os.path.join(run, "events.csv")) as f:
    for r in csv.DictReader(f):
        if r["wall"] == "wall":
            continue
        samples.setdefault((int(r["lane"]), r["key"]), []).append(
            (float(r["wall"]) - wall0, r["value"], r["flags"]))
rows = []
with open(os.path.join(run, "truth.csv")) as f:
    for r in csv.DictReader(f):
        if r["lane"] == "1":
            rows.append((float(r["t"]), {c: float(r["truth_" + c]) for c in chans
                                         if r["truth_" + c] != ""}))
results = scn.judge(sc, scn.Record(samples, rows))
text = scn.summary(sc, results) + "\nTruth: {}\n".format(
    "X-Plane at {}".format(spec["host"]) if spec.get("source") == "xplane"
    else "synthetic, profile {}".format(spec.get("profile", "gentle")))
open(os.path.join(run, "summary.md"), "w").write(text)
json.dump([{"criterion": c, "pass": ok, "detail": d} for c, ok, d in results],
          open(os.path.join(run, "results.json"), "w"), indent=1)
print(text)
sys.exit(0 if all(r[1] for r in results) else 1)
