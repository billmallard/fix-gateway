"""AER-8982 (TRIMSRC1): X-Plane's trim run stop to stop, and the keys after it.

One process on the Beelink, beside the bench's own stack: this fix-gateway
branch's database and xplane plugin (the trim adapter, a few context
datarefs, no other adapter) on a spare udp_in. The bench's fixgw, its config,
its checkouts and pyEfis are not touched. The GPS steering adapter is left
out, so this gateway never writes override_gps.

Once the sim has flown for 30 s with the trim keys fresh (the driver's
autopilot engages in the first seconds), each
axis is run with X-Plane's own trim commands (``sim/flight_controls/...``, the
pilot's trim switch), roll and yaw first, pitch last:

- the positive command until the key reaches its stop (or stops moving for
  3 s, or 90 s pass), a 1 s dwell;
- the negative command the same way, a 1 s dwell;
- the sim's starting ratio written back by DREF, and the key seen there.

If a command does not move the trim at all, the axis is then ramped by DREF
instead, -1 to 1 in steps of 0.1, and each step's key checked: that shows the
scale and the axis, though not the sim's own sense of "up".

A step passes when the key went the way the command says, and reached within
5 of the stop. The run of an axis stops early, and the trim is put back, if
pitch leaves +/-15 deg or VS +/-1500 fpm. After STOP (the session's end) the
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
a = ap.parse_args()
a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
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
    return abs(rd("PITCH")[0]) > 15 or abs(rd("VS")[0]) > 1500


# (axis key, dataref, positive command, negative command)
AXES = (("TRIMR", "sim/cockpit2/controls/aileron_trim",
         "sim/flight_controls/aileron_trim_right", "sim/flight_controls/aileron_trim_left"),
        ("TRIMY", "sim/cockpit2/controls/rudder_trim",
         "sim/flight_controls/rudder_trim_right", "sim/flight_controls/rudder_trim_left"),
        ("TRIMP", "sim/cockpit2/controls/elevator_trim",
         "sim/flight_controls/pitch_trim_up", "sim/flight_controls/pitch_trim_down"))


def run(key, command, sign):
    """Press ``command`` at 10 Hz until ``key`` reaches the stop on ``sign``'s
    side, stops moving for 3 s, or 90 s pass. Returns (start, end, monotonic,
    why)."""
    global phase
    phase = command.rsplit("/", 1)[1]
    start = rd(key)[0]
    prev, moved_at, t_start, mono = start, time.time(), time.time(), True
    why = "stop"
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
        if abs(v - prev) > 0.05:
            moved_at = time.time()
        prev = v
        if v * sign >= 99.5:
            break
        if time.time() - moved_at > 3.0:
            why = "no movement for 3 s"
            break
        if time.time() - t_start > 90:
            why = "90 s"
            break
    return start, rd(key)[0], mono, why


def ramp(key, path):
    """Write the trim dataref from -1 to 1 in steps of 0.1 and check the key
    at each: the scale and the axis, when the commands do nothing."""
    global phase
    phase = f"ramp {key}"
    bad = []
    for i in range(-10, 11):
        if upset() or not tick():
            bad.append("stopped")
            break
        for _ in range(3):
            dref(path, i / 10)
            dwell(0.1)
        dwell(0.5)
        if abs(rd(key)[0] - i * 10) > 1:
            bad.append((i / 10, round(rd(key)[0], 2)))
    step(f"{key} ramp by DREF", not bad, key=key, misses=bad)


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
            if time.time() - ok_since > 30:
                break
        else:
            ok_since = None
        time.sleep(0.05)
    if tick():
        step("keys fresh with the sim flying", fresh(),
             start={k: rd(k)[0] for k in trim.KEYS})
        for key, path, plus, minus in AXES:
            if not tick():
                break
            ratio0 = rd(key)[0] / trim.SCALE
            for command, sign in ((plus, 1), (minus, -1)):
                s, e, mono, why = run(key, command, sign)
                step(f"{key} {command.rsplit('/', 1)[1]}",
                     mono and e * sign >= 95 and why == "stop",
                     key=key, start=round(s, 2), end=round(e, 2),
                     monotonic=mono, why=why)
                dwell(1.0)
                if why == "upset":
                    break
                if why == "no movement for 3 s" and abs(e - s) < 0.5:
                    ramp(key, path)
                    break
            phase = f"restore {key}"
            for _ in range(5):
                dref(path, ratio0)
                dwell(0.2)
            dwell(1.0)
            step(f"{key} restored", abs(rd(key)[0] - ratio0 * trim.SCALE) < 2,
                 key=key, want=round(ratio0 * trim.SCALE, 2), got=round(rd(key)[0], 2))
        # The sim goes silent for this gateway: its subscriptions are
        # cancelled, and X-Plane sends it nothing until the plugin's next
        # re-subscribe (5 s). The keys must go old within FRESH_S of the last
        # reply, and fresh again once the replies return.
        if tick():
            phase = "silent"
            xpl.thread.subscribe_datarefs(0)
            t_cut = time.time()
            went_old = None
            while tick() and time.time() - t_cut < 4.0:
                if went_old is None and all(rd(k)[1] for k in trim.KEYS):
                    went_old = time.time() - t_cut
                time.sleep(0.02)
            step("keys old when the sim goes silent", went_old is not None,
                 after_s=None if went_old is None else round(went_old, 2))
            phase = "resubscribed"
            xpl.thread.subscribe_datarefs(xpl.thread.dataref_hz)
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
