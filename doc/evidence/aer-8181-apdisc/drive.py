"""AER-8181 (APDISC1): the pilot half of the bench run.

Drives the private gateway (gateway.py, netfix 127.0.0.1:3491) as a pilot
would, against live X-Plane, and logs the disconnect keys at 10 Hz:

  A. head:   APCMD DISC while engaged. Expect APDISC with APDISCSRC PILOT,
             clearing itself about 5 s later with no request.
  B. switch: BTN30 (the stick switch's stand-in) pressed while engaged.
             Expect the same: a PILOT alert that clears itself.
  C. auto:   X-Plane's autopilot computer failed (rel_otto 6). Expect AUTO,
             still latched 20 s later; then BTN30 pressed once, disengaged:
             expect it cleared. The failure is then removed.

Between steps the autopilot is re-engaged with APCMD AP. Stdlib only.

First it turns off the xplane-bench plugin's servo guard
(xpbench/guard/watch_servos 0), as the driver's own external-controller
session kind does, and reads it back over RREF. With the guard on, the first
disconnect pauses the sim and ends the session (session 8b9dcf6d0965,
2026-12-16: aborted "autopilot servos dropped" 2.4 s after step A). It waits
for the driver to arm the guard before clearing it: a 0 written earlier is
overwritten (session 52a33377c3d2). The low-airspeed and ground guards stay
on.

Usage: drive.py <outdir> [--xp HOST] [--xp-port N] [--netfix-port N]
Stops on <outdir>/STOP. Writes keys.csv, steps.jsonl and drive.log.
"""
import argparse
import json
import os
import socket
import struct
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--xp", default="10.110.10.167")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--netfix-port", type=int, default=3491)
ap.add_argument("--wait-s", type=float, default=900)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
STOP = os.path.join(a.out, "STOP")
KEYS = ("APENG", "APDISC", "APDISCSRC", "APLAT", "APVERT", "APMSG", "BTN30")
FAIL = "sim/operation/failures/rel_otto"
GUARD = "xpbench/guard/watch_servos"

logf = open(os.path.join(a.out, "drive.log"), "a", buffering=1)
stepf = open(os.path.join(a.out, "steps.jsonl"), "a", buffering=1)
csvf = open(os.path.join(a.out, "keys.csv"), "a", buffering=1)
if csvf.tell() == 0:
    csvf.write("utc," + ",".join(KEYS) + ",old\n")
lock = threading.Lock()
state = {}


def log(*x):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(map(str, x))
    logf.write(line + "\n")
    print(line, flush=True)


class NFX:
    """Minimal netfix line client that reconnects (bench-scratch/nfx.py)."""

    def __init__(self, port):
        self.addr = ("127.0.0.1", port)
        self.f = self.s = None

    def cmd(self, line):
        for attempt in range(2):
            try:
                if self.f is None:
                    self.s = socket.create_connection(self.addr, timeout=3)
                    self.f = self.s.makefile("rwb")
                self.f.write((line + "\n").encode())
                self.f.flush()
                while True:
                    r = self.f.readline().decode()
                    if not r:
                        raise OSError("closed")
                    r = r.strip()
                    if r.startswith(line[:2]):
                        return r
            except Exception:
                try:
                    self.s.close()
                except Exception:
                    pass
                self.f = self.s = None
                if attempt:
                    return "ERR"
                time.sleep(0.5)

    def read(self, k):
        p = self.cmd("@r" + k).split(";")
        return (p[1] if len(p) > 1 else "ERR"), (p[2] if len(p) > 2 else "")

    def write(self, k, v):
        return self.cmd("@w%s;%s" % (k, v))


def logger():
    """The keys at 10 Hz, on their own connection."""
    n = NFX(a.netfix_port)
    while not os.path.exists(STOP):
        row, old = {}, []
        for k in KEYS:
            v, flags = n.read(k)
            row[k] = v
            if len(flags) > 1 and flags[1] == "1":
                old.append(k)
        with lock:
            state.update(row)
            state["_old"] = old
        csvf.write("%.2f,%s,%s\n" % (time.time(), ",".join(row[k] for k in KEYS),
                                     "|".join(old)))
        time.sleep(0.1)


def now_state():
    with lock:
        return dict(state)


def step(name, msg, ok=None, **extra):
    rec = {"t": round(time.time(), 2), "step": name, "msg": msg,
           "state": {k: v for k, v in now_state().items() if k != "_old"}}
    if ok is not None:
        rec["ok"] = ok
    rec.update(extra)
    stepf.write(json.dumps(rec) + "\n")
    log(name, "PASS" if ok else ("FAIL" if ok is False else "-"), msg)


def wait_for(cond, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout and not os.path.exists(STOP):
        s = now_state()
        if s and not s.get("_old") and cond(s):
            return time.time() - t0
        time.sleep(0.05)
    return None


ctl = NFX(a.netfix_port)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def request(verb):
    seq = int(ctl.read("APCMDSEQ")[0])
    ctl.write("APCMD", verb)
    ctl.write("APCMDSEQ", seq + 1)


def press_switch():
    ctl.write("BTN30", "1")
    time.sleep(0.2)
    ctl.write("BTN30", "0")


def dref(path, value):
    sock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode()),
                (a.xp, a.xp_port))


def read_dref(path, timeout=5.0):
    """One dataref's value over RREF on a socket of our own, or None."""
    r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    r.bind(("0.0.0.0", 0))
    r.settimeout(0.5)
    req = lambda hz: r.sendto(struct.pack("<4sxii400s", b"RREF", hz, 7, path.encode()),
                              (a.xp, a.xp_port))
    req(5)
    value, t0 = None, time.time()
    try:
        while time.time() - t0 < timeout:
            try:
                data, _ = r.recvfrom(2048)
            except socket.timeout:
                continue
            if data[:4] == b"RREF" and len(data) >= 13:
                index, v = struct.unpack_from("<If", data, 5)
                if index == 7:
                    value = v
                    break
    finally:
        req(0)
        r.close()
    return value


def guard_off():
    """The servo guard off once the driver has armed it, read back twice.

    The driver arms the guard (watch_servos 1) only after it sees the
    autopilot couple, a second or more after the servos come on. A 0 written
    before that is overwritten (session 52a33377c3d2, 2026-12-16), so wait to
    read 1 first, up to 60 s."""
    t0, v = time.time(), None
    while time.time() - t0 < 60 and not os.path.exists(STOP):
        v = read_dref(GUARD, timeout=2.0)
        if v is not None and int(round(v)) == 1:
            break
        time.sleep(0.5)
    else:
        step("0-guard", "the driver never armed the servo guard (read %r): no "
             "disconnect made" % v, False)
        return False
    step("0-guard", "the driver armed the servo guard", True,
         after_s=round(time.time() - t0, 1))
    for _ in range(3):
        dref(GUARD, 0)
        time.sleep(0.5)
        v = read_dref(GUARD)
        if v is not None and int(round(v)) == 0:
            time.sleep(2.0)
            v = read_dref(GUARD)
            if v is not None and int(round(v)) == 0:
                step("0-guard", "xpbench servo guard off (read back 0 twice)", True)
                return True
    step("0-guard", "xpbench servo guard still on (read %r): no disconnect made" % v, False)
    return False


def engaged(s):
    return s.get("APENG") == "True"


def alert(s):
    return s.get("APDISC"), s.get("APDISCSRC")


def engage(name):
    if engaged(now_state()):
        return True
    request("AP")
    t = wait_for(engaged, 15)
    step(name, "re-engaged with APCMD AP", t is not None, after_s=t)
    time.sleep(5)
    return t is not None


def pilot_case(name, how, act):
    act()
    t = wait_for(lambda s: alert(s) == ("True", "PILOT"), 5)
    step(name, how + ": APDISC True, APDISCSRC PILOT", t is not None, after_s=t)
    if t is None:
        return
    t = wait_for(lambda s: alert(s) == ("False", ""), 10)
    step(name, "cleared itself with no request", t is not None,
         after_s=None if t is None else round(t, 2))


threading.Thread(target=logger, daemon=True).start()
log("drive: netfix 127.0.0.1:%d, sim %s:%d" % (a.netfix_port, a.xp, a.xp_port))
t = wait_for(engaged, a.wait_s)
step("0-live", "X-Plane's autopilot engaged on the private bus", t is not None, after_s=t)
if t is not None and guard_off():
    time.sleep(10)
    pilot_case("A-head", "APCMD DISC while engaged", lambda: request("DISC"))
    time.sleep(2)
    if engage("A-reengage"):
        pilot_case("B-switch", "BTN30 pressed while engaged", press_switch)
        time.sleep(2)
    if engage("B-reengage"):
        dref(FAIL, 6)
        t = wait_for(lambda s: alert(s) == ("True", "AUTO"), 10)
        step("C-auto", "rel_otto 6: APDISC True, APDISCSRC AUTO", t is not None, after_s=t)
        if t is not None:
            time.sleep(20)
            s = now_state()
            step("C-auto", "still latched 20 s later, no request",
                 alert(s) == ("True", "AUTO"))
            press_switch()
            t = wait_for(lambda s: alert(s) == ("False", ""), 3)
            step("C-ack", "BTN30 pressed once, disengaged: cleared", t is not None, after_s=t)
        dref(FAIL, 0)
        time.sleep(2)
        engage("C-reengage")
log("drive: done")
step("end", "done")
time.sleep(1)
open(STOP, "a").close()
