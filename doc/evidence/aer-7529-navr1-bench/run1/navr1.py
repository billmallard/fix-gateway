#!/usr/bin/env python3
"""AER-7529 (NAVR1) bench run: X-Plane as the NAV radio, driven over netfix.

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py), beside a private gateway (session.sh) that runs only netfix
on port 3491 and the xplane plugin with its NAV adapter alone.

Truth is read outside the system under test: this script subscribes X-Plane's
NAV1 frequency and ident datarefs over RREF from its own UDP socket and logs
every change to truth.jsonl.  The gateway's keys go to bus.jsonl over netfix.
Each case writes a request as a panel would (NAV1STDFREQSET, NAVCMD1,
NAV1FREQSET), or tunes the sim directly from this script's own socket, and
is judged on X-Plane's datarefs and then on the bus.  steps.jsonl has each
verdict.  NAV1's frequencies are restored at the end.

    python3 navr1.py <dir> <x-plane host>        (stops on <dir>/STOP)
"""
import json
import os
import socket
import struct
import sys
import threading
import time

D, XP = sys.argv[1], sys.argv[2]
XP_PORT = int(os.environ.get("XP_PORT", "49000"))
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49022"))
GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3491")))
A = "sim/cockpit2/radios/actuators/"
I = "sim/cockpit2/radios/indicators/"
DREFS = [A + "nav1_frequency_hz", A + "nav1_standby_frequency_hz"] + [
    I + "nav1_nav_id[%d]" % i for i in range(4)]
KEYS = "NAV1FREQ NAV1STDFREQ NAV1ID NAVCMD1 NAV2FREQ NAV2STDFREQ NAV2ID".split()

GVO = 11380         # Gaviota VORTAC, 113.80, on the route (FAA CIFP 2610 D record)
RZS = 11490         # San Marcus VORTAC, 114.90
MQO = 11240         # Morro Bay VORTAC, 112.40
NONE = 11795        # 117.95: no VOR within 250 nm of GVO in the FAA CIFP

truth, bus, lock = {}, {}, threading.Lock()
truthf = open(os.path.join(D, "truth.jsonl"), "a")
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def short(dref):
    return dref.replace(A, "").replace(I, "")


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def sim():
    """NAV1 as X-Plane reports it: (active, standby) in 10 Hz units, ident."""
    with lock:
        act = truth.get(A + "nav1_frequency_hz", (None, 0))[0]
        std = truth.get(A + "nav1_standby_frequency_hz", (None, 0))[0]
        chars = []
        for i in range(4):
            v = truth.get(I + "nav1_nav_id[%d]" % i, (0, 0))[0]
            if not v:
                break
            chars.append(chr(int(v)))
    return (None if act is None else int(round(act)),
            None if std is None else int(round(std)), "".join(chars))


def step(msg, verdict=None, **kw):
    a, s, ident = sim()
    with lock:
        b = {k: list(v[:2]) for k, v in bus.items()}
    row = {"t": round(time.time(), 3), "step": msg, **kw,
           "sim": {"act": a, "std": s, "id": ident}, "bus": b}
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
            subscribe(10)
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
    """A knob turned in the sim's cockpit: a DREF from outside the gateway."""
    tsock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), dref.encode()), (XP, XP_PORT))


def sim_cmnd(cmd):
    """A button pressed in the sim's cockpit: a CMND from outside the gateway."""
    tsock.sendto(b"CMND\x00" + cmd.encode(), (XP, XP_PORT))


# ---- the private gateway's bus ---------------------------------------------
def bus_logger():
    """A blocking read with a reconnect on EOF (the AUD1 run's 1 s timeout
    reconnected on every quiet second)."""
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


def write(key, value):
    """One netfix write, as a panel makes it."""
    global wsock
    if wsock is None:
        wsock = socket.create_connection(GW, 5)
    wsock.sendall(("%s;%s\n" % (key, value)).encode())
    return time.time()


def command(verb):
    global seq
    seq += 1
    return write("NAVCMD1", "%d %s" % (seq, verb))


def b(key):
    """(value, flags 'aobfs') of a key on the private bus, or (None, '')."""
    with lock:
        v = bus.get(key)
    return (None, "") if v is None else v[:2]


def mhz(key):
    v = b(key)[0]
    try:
        return int(round(float(v) * 100))
    except (TypeError, ValueError):
        return None


def good(key):
    """No old, bad or fail flag (aobfs)."""
    flags = b(key)[1]
    return len(flags) == 5 and flags[1:4] == "000"


def heard_after(dref, t0):
    with lock:
        v = truth.get(dref)
    return v is not None and v[1] > t0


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


def case(name, act=None, std=None, t0=None, timeout=5.0, **kw):
    """Pass when X-Plane reports NAV1 on (act, std), heard after t0, and the
    bus then shows the same, unflagged.  Times are from t0."""
    t0 = time.time() if t0 is None else t0

    def sim_holds():
        a, s, _ = sim()
        return ((act is None or (a == act and heard_after(A + "nav1_frequency_hz", t0)))
                and (std is None or (s == std and heard_after(A + "nav1_standby_frequency_hz", t0))))

    def bus_holds():
        return ((act is None or (mhz("NAV1FREQ") == act and good("NAV1FREQ")))
                and (std is None or (mhz("NAV1STDFREQ") == std and good("NAV1STDFREQ"))))
    ok_sim = wait(sim_holds, timeout)
    t_sim = time.time() - t0
    ok_bus = wait(bus_holds, timeout)
    t_bus = time.time() - t0
    step(name, "PASS" if ok_sim and ok_bus else "FAIL", want={"act": act, "std": std},
         sim_s=round(t_sim, 3), bus_s=round(t_bus, 3), **kw)
    return ok_sim and ok_bus


def ident_case(name, want, timeout=10.0, info=False):
    """NAV1ID on the bus: ``want`` unflagged, or "" with bad set when None.
    ``info``: recorded, not judged (a station X-Plane may not receive)."""
    t0 = time.time()
    if want:
        ok = wait(lambda: b("NAV1ID")[0] == want and good("NAV1ID"), timeout)
    else:
        ok = wait(lambda: b("NAV1ID")[0] == "" and b("NAV1ID")[1][2:3] == "1", timeout)
    step(name, "INFO" if info else ("PASS" if ok else "FAIL"), want_id=want or "",
         seen=ok, id_s=round(time.time() - t0, 3),
         nav1id=list(b("NAV1ID")))
    return ok


def main():
    global seq
    threading.Thread(target=truth_reader, daemon=True).start()
    threading.Thread(target=bus_logger, daemon=True).start()
    step("start", xplane=XP, gateway=GW)
    up = wait(lambda: None not in sim()[:2] and mhz("NAV1FREQ") == sim()[0]
              and mhz("NAV1STDFREQ") == sim()[1] and good("NAV1FREQ"), 600)
    step("0 X-Plane answering; the bus reports the sim's NAV1", "PASS" if up else "FAIL")
    if not up:
        return
    orig_act, orig_std, orig_id = sim()
    step("original NAV1", orig_act=orig_act, orig_std=orig_std, orig_id=orig_id)
    cmd = b("NAVCMD1")[0] or ""
    try:
        seq = int(cmd.split()[0])
    except (IndexError, ValueError):
        seq = 0
    time.sleep(1.0)

    # The DoD: a netfix write to NAV1STDFREQSET, then NAVCMD1 SWAP, tunes the
    # sim's NAV1, and NAV1ID shows the station.
    t0 = write("NAV1STDFREQSET", GVO * 10)
    case("A NAV1STDFREQSET 113800 over netfix tunes the sim's standby", std=GVO, t0=t0,
         request="NAV1STDFREQSET;113800")
    t0 = command("SWAP")
    case("B NAVCMD1 SWAP puts GVO on the sim's active side", act=GVO, std=orig_act, t0=t0,
         request="NAVCMD1;%d SWAP" % seq)
    ident_case("C NAV1ID shows the station: GVO, unflagged", "GVO")

    # A tune made in the sim shows on the bus.
    t0 = time.time()
    sim_dref(A + "nav1_standby_frequency_hz", RZS)
    case("D a standby tune made in the sim (114.90) shows on the bus", std=RZS, t0=t0)
    t0 = time.time()
    sim_dref(A + "nav1_frequency_hz", MQO)
    case("E an active tune made in the sim (112.40) shows on the bus", act=MQO, t0=t0)
    ident_case("E2 NAV1ID follows the sim's tune: MQO, if X-Plane receives it", "MQO",
               timeout=5.0, info=True)
    t0 = time.time()
    sim_cmnd("sim/radios/nav1_standy_flip")
    case("F a flip-flop pressed in the sim shows on the bus", act=RZS, std=MQO, t0=t0)

    # No station: empty and bad.
    t0 = write("NAV1FREQSET", NONE * 10)
    case("G NAV1FREQSET 117950 tunes the sim's active side", act=NONE, t0=t0,
         request="NAV1FREQSET;117950")
    ident_case("H no station on 117.95: NAV1ID empty and bad", None)

    # A request off the channel plan is refused: the sim does not move.
    a0, s0, _ = sim()
    write("NAV1STDFREQSET", 108030)
    time.sleep(2.0)
    a1, s1, _ = sim()
    step("I NAV1STDFREQSET 108030 (not a channel) is refused",
         "PASS" if (a1, s1) == (a0, s0) else "FAIL", request="NAV1STDFREQSET;108030")

    # Restore NAV1 as the session found it, through the gateway.
    t0 = write("NAV1FREQSET", orig_act * 10)
    write("NAV1STDFREQSET", orig_std * 10)
    case("J restore NAV1 to its original frequencies", act=orig_act, std=orig_std, t0=t0)
    step("done")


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
