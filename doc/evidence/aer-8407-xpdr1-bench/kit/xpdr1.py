#!/usr/bin/env python3
"""AER-8407 (XPDR1) bench run: X-Plane as the transponder, driven over netfix.

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py), beside a private gateway (session.sh) that runs only netfix,
compute (xpdr_special alone) and the xplane plugin with its xpdr adapter
alone.

Truth is read outside the system under test: this script subscribes
X-Plane's transponder datarefs over RREF from its own UDP socket and logs
every change to truth.jsonl.  The gateway's keys go to bus.jsonl over netfix.
Each case writes XPDRCMD as a panel would, or acts on the sim directly from
this script's own socket (the failure), and is judged on X-Plane's datarefs
and then on the bus.  steps.jsonl has each verdict.  The transponder is put
back as the session found it at the end.

    python3 xpdr1.py <dir> <x-plane host> [<x-plane port>]   (stops on <dir>/STOP)
"""
import json
import os
import socket
import struct
import sys
import threading
import time

D, XP = sys.argv[1], sys.argv[2]
XP_PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 49000
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49042"))
GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3597")))
R = "sim/cockpit2/radios/"
CODE = R + "actuators/transponder_code"
MODE = R + "actuators/transponder_mode"
IDENT = R + "indicators/transponder_id"
LIGHT = "sim/cockpit/radios/transponder_light"
FAULT = "sim/operation/failures/rel_xpndr"
FLTID = [R + "actuators/flight_id[%d]" % i for i in range(8)]
DREFS = [CODE, MODE, IDENT, LIGHT, FAULT] + FLTID
REPORTED = "XPDRCODE XPDRMODE XPDRREPLY XPDRIDENT XPDRFLTID".split()
KEYS = REPORTED + ["XPDRSPECIAL", "XPDRCMD"]
SIM_MODE = {0: 0, 1: 1, 2: 2, 3: 3, 4: 5, 5: 4, 6: 3, 7: 3}
VFR_CODE = int(os.environ.get("VFR_CODE", "1202"))   # the kit's xplane.yaml
# Seconds from X-Plane answering to the first case: the driver places the
# aircraft and couples the autopilot in its first minute or so, and a
# situation load would reset the transponder under a case.
SETTLE_S = float(os.environ.get("SETTLE_S", "120"))
# An external-controller session (the autopilot left off) holds the sim
# paused until it is released: with HEALTH set, wait for the driver's
# phase "flying" before the settle, so no case runs in the paused hold.
HEALTH = os.environ.get("HEALTH", "")

truth, bus, lock = {}, {}, threading.Lock()
truthf = open(os.path.join(D, "truth.jsonl"), "a")
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def short(dref):
    return dref.replace(R, "").replace("sim/", "")


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def t(dref, default=None):
    with lock:
        v = truth.get(dref)
    return default if v is None else v[0]


def sim():
    """The transponder as X-Plane reports it."""
    chars = []
    for d in FLTID:
        v = t(d, 0) or 0
        if v <= 0:
            break
        chars.append(chr(int(v)))
    code, mode = t(CODE), t(MODE)
    return {"code": None if code is None else int(round(code)),
            "mode": None if mode is None else int(round(mode)),
            "ident": t(IDENT), "light": t(LIGHT), "fault": t(FAULT),
            "fltid": "".join(chars)}


def step(msg, verdict=None, **kw):
    with lock:
        b = {k: list(v[:2]) for k, v in bus.items()}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "sim": sim(), "bus": b}
    if verdict is not None:
        row["verdict"] = verdict
    stepf.write(json.dumps(row) + "\n")
    stepf.flush()
    print(row["t"], verdict or "", msg, kw, flush=True)


# ---- truth: X-Plane's own datarefs, over this script's own socket ---------
tsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
tsock.bind(("0.0.0.0", TRUTH_PORT))
tsock.settimeout(0.5)


def subscribe(freq):
    for i, d in enumerate(DREFS):
        tsock.sendto(struct.pack("<4sxii400s", b"RREF", freq, i + 1, d.encode()), (XP, XP_PORT))


def truth_reader():
    last_sub = 0
    while not stopped():
        if time.time() - last_sub > 5:
            subscribe(20)
            last_sub = time.time()
        try:
            data, _ = tsock.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        now = time.time()
        for off in range(5, len(data) - 7, 8):
            i, v = struct.unpack_from("<if", data, off)
            if not 1 <= i <= len(DREFS):
                continue
            d = DREFS[i - 1]
            with lock:
                old = truth.get(d, (None,))[0]
                truth[d] = (v, now)
            if old != v:
                truthf.write(json.dumps({"t": round(now, 3), "dref": short(d), "v": v}) + "\n")
                truthf.flush()
    subscribe(0)


def sim_dref(dref, value):
    """A change made in the sim itself: a DREF from outside the gateway."""
    tsock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), dref.encode()), (XP, XP_PORT))


# ---- the private gateway's bus ---------------------------------------------
def bus_logger():
    """A blocking read with a reconnect on EOF."""
    while not stopped():
        try:
            s = socket.create_connection(GW, 5)
            s.settimeout(None)
            f = s.makefile("rb")
            for k in KEYS:
                s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
            while not stopped():
                line = f.readline().decode().strip()
                if not line:
                    raise ConnectionError("closed")
                body = line[2:] if line.startswith("@r") else line
                if line.startswith("@") and not line.startswith("@r"):
                    continue
                parts = body.split(";")
                if len(parts) < 2 or parts[0] not in KEYS:
                    continue
                k, v = parts[0], parts[1]
                flags = parts[2] if len(parts) > 2 else ""
                now = time.time()
                with lock:
                    bus[k] = (v, flags, now)
                busf.write(json.dumps({"t": round(now, 3), "key": k, "v": v, "flags": flags}) + "\n")
                busf.flush()
        except Exception as e:
            step("bus logger reconnecting", error=repr(e))
            time.sleep(1)


wsock = None
seq = 0


def command(verb):
    """One XPDRCMD write over netfix, as a panel makes it."""
    global wsock, seq
    seq += 1
    if wsock is None:
        wsock = socket.create_connection(GW, 5)
    line = "%d %s" % (seq, verb)
    wsock.sendall(("XPDRCMD;%s\n" % line).encode())
    return time.time(), line


def b(key):
    """(value, flags 'aobfs') of a key on the private bus, or (None, '')."""
    with lock:
        v = bus.get(key)
    return (None, "") if v is None else v[:2]


def num(key):
    v = b(key)[0]
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def truthy(key):
    v = b(key)[0]
    return None if v is None else v in ("True", "1", "true")


def good(key):
    """No old, bad or fail flag (aobfs)."""
    flags = b(key)[1]
    return len(flags) == 5 and flags[1:4] == "000"


def failed(key):
    flags = b(key)[1]
    return len(flags) == 5 and flags[3] == "1"


def heard_after(dref, t0):
    with lock:
        v = truth.get(dref)
    return v is not None and v[1] > t0


def phase():
    """The flying session's phase on the driver's /health, or None."""
    import urllib.request
    with urllib.request.urlopen(HEALTH, timeout=3) as r:
        flying = json.load(r).get("flying") or {}
    return flying.get("phase")


def wait(cond, timeout):
    end = time.time() + timeout
    while time.time() < end and not stopped():
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


def case(name, sim_ok, bus_ok, t0, timeout=5.0, **kw):
    """Pass when X-Plane reports what was asked (sim_ok), and the bus then
    shows the same, unflagged (bus_ok).  Times are from t0."""
    ok_sim = wait(sim_ok, timeout)
    t_sim = time.time() - t0
    ok_bus = wait(bus_ok, timeout)
    t_bus = time.time() - t0
    step(name, "PASS" if ok_sim and ok_bus else "FAIL", sim_s=round(t_sim, 3),
         bus_s=round(t_bus, 3), **kw)
    return ok_sim and ok_bus


def code_case(name, verb, want, special=None):
    t0, line = command(verb)
    case(name, lambda: sim()["code"] == want and heard_after(CODE, t0),
         lambda: (num("XPDRCODE") == want and good("XPDRCODE")
                  and (special is None or (num("XPDRSPECIAL") == special
                                           and good("XPDRSPECIAL")))),
         t0, request="XPDRCMD;" + line, want=want, want_special=special)


def mode_case(name, verb, sim_mode):
    t0, line = command("MODE " + verb)
    want = SIM_MODE[sim_mode]
    return case(name, lambda: sim()["mode"] == sim_mode and heard_after(MODE, t0),
              lambda: num("XPDRMODE") == want and good("XPDRMODE"),
              t0, request="XPDRCMD;" + line, want_sim=sim_mode, want_bus=want)


def lamp(name, seconds, expect_lit):
    """Sample X-Plane's reply light and XPDRREPLY for ``seconds``.  With
    ``expect_lit``, both must light at some point, and the bus must never
    show a lit lamp the sim never showed; without, neither may light."""
    end = time.time() + seconds
    n = sim_lit = bus_lit = bus_flagged = 0
    while time.time() < end and not stopped():
        n += 1
        sim_lit += 1 if (t(LIGHT) or 0) > 0.5 else 0
        bus_lit += 1 if truthy("XPDRREPLY") else 0
        bus_flagged += 0 if good("XPDRREPLY") else 1
        time.sleep(0.05)
    if expect_lit:
        ok = sim_lit > 0 and bus_lit > 0 and bus_flagged == 0
    else:
        # X-Plane's own light may blink here (XPB-031); the bus must not.
        ok = bus_lit == 0 and bus_flagged == 0
    step(name, "PASS" if ok else "FAIL", samples=n, sim_lit=sim_lit,
         bus_lit=bus_lit, bus_flagged=bus_flagged)


def main():
    global seq
    threading.Thread(target=truth_reader, daemon=True).start()
    threading.Thread(target=bus_logger, daemon=True).start()
    step("start", xplane="%s:%d" % (XP, XP_PORT), gateway=GW)
    up = wait(lambda: sim()["code"] is not None and sim()["mode"] is not None
              and num("XPDRCODE") == sim()["code"] and good("XPDRCODE")
              and num("XPDRMODE") == SIM_MODE.get(sim()["mode"]) and good("XPDRMODE"), 600)
    step("0 X-Plane answering; the bus reports the sim's transponder", "PASS" if up else "FAIL")
    if not up:
        return
    if HEALTH:
        flying = wait(lambda: phase() == "flying", 900)
        step("the driver's phase is flying", "PASS" if flying else "FAIL")
    step("waiting %.0f s for the driver to settle" % SETTLE_S)
    end = time.time() + SETTLE_S
    while time.time() < end and not stopped():
        time.sleep(0.5)
    if stopped():
        step("the session ended before the cases; nothing was sent")
        return
    orig = sim()
    step("original transponder", orig=orig)
    cmd = b("XPDRCMD")[0] or ""
    try:
        seq = int(cmd.split()[0])
    except (IndexError, ValueError):
        seq = 0
    time.sleep(1.0)
    try:
        cases()
    finally:
        restore(orig)
    step("done")


def cases():
    # Code: sent whole, shown when the sim takes it; not special.
    code_case("A CODE 4521 sets the sim's code; XPDRSPECIAL 0", "CODE 4521", 4521, 0)

    # Each mode, and the reply lamp in a replying mode and a silent one.
    mode_case("B MODE STBY", "STBY", 1)
    lamp("B2 reply lamp in STBY: XPDRREPLY stays dark, whatever X-Plane's light does", 4.0, False)
    mode_case("C MODE ON", "ON", 2)
    # Airborne, X-Plane's transponder may leave GND for ALT on its own
    # (XPB-032); the bus shows what it chose, after the 2 s settle.
    t0, line = command("MODE GND")
    took = wait(lambda: sim()["mode"] == 5, 3.0)
    time.sleep(2.5)
    m = sim()["mode"]
    ok = m is not None and num("XPDRMODE") == SIM_MODE.get(m) and good("XPDRMODE")
    step("D MODE GND: the bus shows the mode X-Plane holds", "PASS" if ok else "FAIL",
         request="XPDRCMD;" + line, sim_took_gnd=took, sim_mode_after=m)
    mode_case("E MODE OFF", "OFF", 0)
    mode_case("F MODE ALT", "ALT", 3)
    lamp("G reply lamp in ALT: the sim's light and XPDRREPLY both light", 15.0, True)

    # IDENT: the command name is confirmed by the sim's own transponder_id.
    t0, line = command("IDENT")
    on = case("H IDENT: the sim's transponder_id goes on, then XPDRIDENT",
              lambda: (t(IDENT) or 0) > 0.5 and heard_after(IDENT, t0),
              lambda: truthy("XPDRIDENT") and good("XPDRIDENT"),
              t0, timeout=3.0, request="XPDRCMD;" + line,
              command="sim/transponder/transponder_ident")
    if on:
        t1 = time.time()
        off_sim = wait(lambda: (t(IDENT) or 0) < 0.5, 40.0)
        dur = time.time() - t1
        off_bus = wait(lambda: truthy("XPDRIDENT") is False and good("XPDRIDENT"), 3.0)
        step("H2 the IDENT period ends in the sim and on the bus",
             "PASS" if off_sim and off_bus else "FAIL", ident_s=round(dur, 1))

    # VFR sets the kit's configured vfr_code (1202, not 1200, so it shows).
    code_case("I VFR sets the configured vfr_code %d" % VFR_CODE, "VFR", VFR_CODE, 0)

    # A special code, entered like any other; compute annunciates it.
    code_case("J CODE 7700 sets the sim's code; XPDRSPECIAL 3", "CODE 7700", 7700, 3)

    # A code with a digit 8 is refused: nothing reaches the sim.
    before = sim()["code"]
    t0, line = command("CODE 1280")
    time.sleep(2.5)
    still = sim()["code"] == before
    step("K CODE 1280 is refused: the sim's code does not move",
         "PASS" if still and num("XPDRCODE") == before and good("XPDRCODE") else "FAIL",
         request="XPDRCMD;" + line, before=before)

    # Flight ID, one byte per element.
    t0, line = command("FLTID MPX1")
    case("L FLTID MPX1 sets the sim's flight_id; XPDRFLTID shows it",
         lambda: sim()["fltid"] == "MPX1",
         lambda: b("XPDRFLTID")[0] == "MPX1" and good("XPDRFLTID"),
         t0, request="XPDRCMD;" + line)

    # The transponder failed in the sim: every reported key fail, then clear.
    t0 = time.time()
    sim_dref(FAULT, 6)
    case("M rel_xpndr failed in the sim: every reported key is written fail",
         lambda: (t(FAULT) or 0) == 6 and heard_after(FAULT, t0),
         lambda: all(failed(k) for k in REPORTED), t0)
    t0 = time.time()
    sim_dref(FAULT, 0)
    case("M2 rel_xpndr cleared: every reported key good again",
         lambda: (t(FAULT) or 0) == 0 and heard_after(FAULT, t0),
         lambda: all(good(k) for k in REPORTED), t0)


def restore(orig):
    """The transponder as the session found it, from this script's socket."""
    sim_dref(FAULT, 0)
    if orig["code"] is not None:
        sim_dref(CODE, orig["code"])
    if orig["mode"] is not None:
        sim_dref(MODE, orig["mode"])
    ids = orig["fltid"].encode("ascii", "replace")
    for i, d in enumerate(FLTID):
        sim_dref(d, ids[i] if i < len(ids) else 0)
    back = wait(lambda: sim()["code"] == orig["code"] and sim()["mode"] == orig["mode"]
                and sim()["fltid"] == orig["fltid"] and (t(FAULT) or 0) == 0, 5.0)
    step("R restore the transponder as the session found it", "PASS" if back else "FAIL",
         orig=orig)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        step("error", "FAIL", error=repr(e))
    finally:
        time.sleep(2.0)
        subscribe(0)
        open(os.path.join(D, "FINISHED"), "w").write(time.strftime("%Y-%m-%dT%H:%M:%SZ\n", time.gmtime()))
        os._exit(0)
