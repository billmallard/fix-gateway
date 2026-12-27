"""AER-8982 (TRIMSRC1): X-Plane's trim, both ways and to both stops, on the keys.

One process on the Beelink, beside the bench's own stack: this fix-gateway
branch's database and xplane plugin (the trim adapter, a few context
datarefs, no other adapter) on a spare udp_in. The bench's fixgw, its config,
its checkouts and pyEfis are not touched. The GPS steering adapter is left
out, so this gateway never writes override_gps.

Once the sim has flown for 5 s with the trim keys fresh, each axis, pitch
first, is checked in two halves that together fit in about 12 s, because a
session may end 90 s after it starts (run 1, 2026-12-26):

- **Direction:** X-Plane's own trim commands (``sim/flight_controls/...``,
  the pilot's trim switch) for 3 s each way. X-Plane runs its trim slowly by
  command (about 1 percent of travel a second over UDP in run 1), so a run
  stop to stop would take minutes. The step passes when the key moved at
  least 1 the way the command says, without reversing.
- **Range:** the trim dataref written to 1 and then to -1 by DREF, a 1 s
  dwell each. The step passes when the key reads 100 and -100 (within 0.5).
- The sim's starting ratio is then written back, and the key seen there.

An axis stops early, and the trim is put back, if pitch leaves +/-15 deg or
VS +/-1500 fpm. After STOP (the session's end) the
log runs on until the keys read old, X-Plane having quit, or 90 s pass.

Writes keys.csv (10 Hz), steps.jsonl and probe.log under <outdir>.

Usage: probe.py <fixgw-tree> <outdir> [--xp HOST] [--xp-port N] [--udp-in N]
                [--max-s S]
"""
import argparse
import csv
import json
import os
import socket
import struct
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--xp", required=True)
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--udp-in", type=int, default=49034)   # the bench fixgw has 49001/49011
ap.add_argument("--max-s", type=float, default=1800)
ap.add_argument("--direction-only", action="store_true",
                help="the commands only, on a released sim: no DREF stops, no "
                     "silence, and no upset stop (the bench's own guards stand)")
ap.add_argument("--go", default="",
                help="wait for this file before the axes (written at the release)")
ap.add_argument("--cmd-s", type=float, default=3.0,
                help="seconds of each trim command")
a = ap.parse_args()
a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
a.go = os.path.abspath(a.go) if a.go else ""
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
logf = open(os.path.join(a.out, "probe.log"), "a", buffering=1)
stepf = open(os.path.join(a.out, "steps.jsonl"), "a", buffering=1)


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    logf.write(line + "\n")
    print(line, flush=True)


def step(name, ok, **detail):
    rec = dict(t=time.time(), step=name, result="PASS" if ok else "FAIL", **detail)
    stepf.write(json.dumps(rec) + "\n")
    log(rec["result"], name, json.dumps(detail))


os.chdir(a.src)
sys.path.insert(0, os.path.join(a.src, "src"))
import fixgw.database as fixdb  # noqa: E402
import fixgw.quorum as quorum  # noqa: E402
import fixgw.plugins.xplane as xplane  # noqa: E402
from fixgw.plugins.xplane import trim  # noqa: E402

quorum.nodeid = 1
quorum.vote_key = "QVOTE1"
fixdb.init("src/fixgw/config/database.yaml")
while True:
    try:
        fixdb.get_raw_item("ZZLOADER")
        break
    except Exception:
        time.sleep(0.01)

# The trim adapter only: no GPS steering (it would write override_gps).
xplane.ADAPTERS[:] = [e for e in xplane.ADAPTERS if e.name == "trim"]
xcfg = {"ipaddress": a.xp, "udp_in": a.udp_in, "udp_out": a.xp_port,
        "dataref_hz": 10,
        # Context for the log only. This gateway is private: nothing else
        # reads these keys.
        "datarefs": {"PITCH": "sim/flightmodel/position/true_theta",
                     "VS": "sim/cockpit2/gauges/indicators/vvi_fpm_pilot",
                     "IAS": "sim/flightmodel/position/indicated_airspeed"}}
xpl = xplane.Plugin("xplane", xcfg, {})
xpl.start()
head = open(os.path.join(a.src, "HEAD_SHA")).read().strip() \
    if os.path.exists(os.path.join(a.src, "HEAD_SHA")) else "?"
log("probe: fix-gateway", head, "from", os.path.dirname(xplane.__file__),
    "xplane udp_in %d -> %s:%d" % (a.udp_in, a.xp, a.xp_port))

tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def cmnd(name):
    tx.sendto(b"CMND\x00" + name.encode("ascii"), (a.xp, a.xp_port))


def dref(path, value):
    tx.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii")),
              (a.xp, a.xp_port))


def rd(key):
    r = fixdb.read(key)
    return r[0], r[2], r[4]          # value, old, fail


CSV_KEYS = ("TRIMP", "TRIMR", "TRIMY", "PITCH", "VS", "IAS")
csvf = open(os.path.join(a.out, "keys.csv"), "a", newline="", buffering=1)
cw = csv.writer(csvf)
cw.writerow(["t", "phase"] + [f"{k}{s}" for k in CSV_KEYS[:3] for s in ("", "_old", "_fail")]
            + list(CSV_KEYS[3:]))
phase = "wait"
last_row = 0.0


def row():
    """A CSV row at 10 Hz."""
    global last_row
    now = time.time()
    if now - last_row >= 0.1:
        last_row = now
        out = [f"{now:.2f}", phase]
        for k in CSV_KEYS[:3]:
            v, old, fail = rd(k)
            out += [f"{v:.2f}", int(old), int(fail)]
        out += [f"{rd(k)[0]:.1f}" for k in CSV_KEYS[3:]]
        cw.writerow(out)


def tick():
    """One pass: the CSV row. Returns False on STOP or max_s."""
    row()
    return not os.path.exists(STOP) and time.time() - t0 < a.max_s


def fresh():
    return all(not rd(k)[1] and not rd(k)[2] for k in trim.KEYS)


def upset():
    if a.direction_only:
        return False
    return abs(rd("PITCH")[0]) > 15 or abs(rd("VS")[0]) > 1500


# (axis key, dataref, positive command, negative command)
AXES = (("TRIMP", "sim/cockpit2/controls/elevator_trim",
         "sim/flight_controls/pitch_trim_up", "sim/flight_controls/pitch_trim_down"),
        ("TRIMR", "sim/cockpit2/controls/aileron_trim",
         "sim/flight_controls/aileron_trim_right", "sim/flight_controls/aileron_trim_left"),
        ("TRIMY", "sim/cockpit2/controls/rudder_trim",
         "sim/flight_controls/rudder_trim_right", "sim/flight_controls/rudder_trim_left"))


def run(key, command, sign, limit_s=None):
    """Press ``command`` at 10 Hz for ``limit_s``, or until ``key`` reaches
    the stop on ``sign``'s side. Returns (start, end, monotonic, why)."""
    global phase
    limit_s = a.cmd_s if limit_s is None else limit_s
    phase = command.rsplit("/", 1)[1]
    start = rd(key)[0]
    prev, t_start, mono = start, time.time(), True
    why = "time"
    while tick():
        if upset():
            why = "upset"
            break
        cmnd(command)
        t_end = time.time() + 0.1
        while time.time() < t_end:
            tick()
            time.sleep(0.01)
        v = rd(key)[0]
        if (v - prev) * sign < -0.5:
            mono = False
        prev = v
        if v * sign >= 99.5:
            why = "stop"
            break
        if time.time() - t_start > limit_s:
            break
    return start, rd(key)[0], mono, why


def to_stop(key, path, ratio):
    """Write the trim dataref to ``ratio`` (a stop) and read the key after a
    1 s dwell."""
    global phase
    phase = f"DREF {key} {ratio:+.0f}"
    for _ in range(5):
        dref(path, ratio)
        dwell(0.2)
    dwell(1.0)
    return rd(key)[0]


def dwell(s):
    t_end = time.time() + s
    while time.time() < t_end and tick():
        time.sleep(0.02)


t0 = time.time()
try:
    ok_since = None
    while tick():
        if fresh() and rd("IAS")[0] > 60:
            ok_since = ok_since or time.time()
            if time.time() - ok_since > 5:
                break
        else:
            ok_since = None
        time.sleep(0.05)
    if a.go:
        phase = "wait go"
        while tick() and not os.path.exists(a.go):
            time.sleep(0.02)
    if tick():
        step("keys fresh with the sim flying", fresh(),
             start={k: rd(k)[0] for k in trim.KEYS})
        for key, path, plus, minus in AXES:
            if not tick():
                break
            ratio0 = rd(key)[0] / trim.SCALE
            upset_seen = False
            for command, sign in ((plus, 1), (minus, -1)):
                s, e, mono, why = run(key, command, sign)
                step(f"{key} {command.rsplit('/', 1)[1]}",
                     mono and (e - s) * sign >= 1 and why != "upset",
                     key=key, start=round(s, 2), end=round(e, 2),
                     monotonic=mono, why=why)
                if why == "upset":
                    upset_seen = True
                    break
            if not upset_seen and not a.direction_only:
                for ratio in (1.0, -1.0):
                    got = to_stop(key, path, ratio)
                    step(f"{key} at the {ratio:+.0f} stop by DREF",
                         abs(got - ratio * trim.SCALE) <= 0.5,
                         key=key, want=ratio * trim.SCALE, got=round(got, 2))
                    if upset():
                        break
            phase = f"restore {key}"
            for _ in range(5):
                dref(path, ratio0)
                dwell(0.2)
            dwell(1.0)
            step(f"{key} restored", abs(rd(key)[0] - ratio0 * trim.SCALE) < 2,
                 key=key, want=round(ratio0 * trim.SCALE, 2), got=round(rd(key)[0], 2))
        # The sim goes silent for this gateway: its subscriptions are
        # cancelled, and X-Plane sends it nothing for 4 s. The keys must go
        # old within FRESH_S of the last reply, and fresh again once the
        # replies return.
        if tick() and not a.direction_only:
            phase = "silent"
            # The plugin re-sends its subscriptions every 5 s, which could
            # land inside the window (run 2): held off until it ends.
            resubscribe = xpl.thread.subscribe_datarefs
            xpl.thread.subscribe_datarefs = lambda freq: None
            resubscribe(0)
            t_cut = time.time()
            went_old = None
            while tick() and time.time() - t_cut < 4.0:
                if went_old is None and all(rd(k)[1] for k in trim.KEYS):
                    went_old = time.time() - t_cut
                time.sleep(0.02)
            step("keys old when the sim goes silent", went_old is not None,
                 after_s=None if went_old is None else round(went_old, 2))
            phase = "resubscribed"
            del xpl.thread.subscribe_datarefs
            resubscribe(xpl.thread.dataref_hz)
            dwell(2.0)
            step("keys fresh when the sim answers again", fresh(),
                 values={k: rd(k)[0] for k in trim.KEYS})
        phase = "cruise"
        while tick():
            time.sleep(0.05)
    # The session is over and X-Plane quits after it: the keys go old.
    phase = "after stop"
    t_end = time.time() + 90
    while time.time() < t_end and not all(rd(k)[1] for k in trim.KEYS):
        row()
        time.sleep(0.02)
    step("keys old after the session", all(rd(k)[1] for k in trim.KEYS),
         waited_s=round(90 - max(0.0, t_end - time.time()), 1))
finally:
    xpl.shutdown()
    log("probe: stopped")
