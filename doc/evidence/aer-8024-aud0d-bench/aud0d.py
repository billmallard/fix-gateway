#!/usr/bin/env python3
"""AER-8024 (AUD0d) bench run: the audio panel with no RADIOS layer, through
to X-Plane's audio panels.

AUD0d retired AUDhRX and the RX verb: what a station hears from a receiver
is that receiver's key alone, and a mode press writes the receivers.  This
re-runs the AUD2 and AUD1 cases that went through RADIOS (MODE ISO, MODE
CREW, the copilot's radios off and on, the refused pilot request) on the
receiver keys, plus a MODE round trip ALL, CREW, ALL at a passenger's seat,
the new I1 and the retired RX verb.

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py), beside a private gateway (session.sh) that runs only netfix
on port 3491, the audio plugin (mixer: xplane) and the xplane plugin with its
audio adapter alone.  Kit and method are AUD1's (aer-7360-aud1-bench).

Truth is read outside the system under test: this script subscribes X-Plane's
16 audio-panel datarefs over RREF from its own UDP socket and logs every
change to truth.jsonl.  The gateway's keys go to bus.jsonl over netfix.  Each
case writes one AUDCMD request, as a panel would.  steps.jsonl has each
verdict.

    python3 aud0d.py <dir> <x-plane host>        (stops on <dir>/STOP)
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
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49021"))
GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3491")))
A = "sim/cockpit2/radios/actuators/"
DREFS = [A + n for n in (
    "audio_selection_com_auto", "audio_com_selection", "audio_selection_com1",
    "audio_selection_com2", "audio_selection_nav1", "audio_selection_nav2",
    "audio_selection_adf1", "audio_marker_enabled",
    "audio_selection_com_auto_copilot", "audio_com_selection_man_copilot",
    "audio_selection_com1_copilot", "audio_selection_com2_copilot",
    "audio_selection_nav1_copilot", "audio_selection_nav2_copilot",
    "audio_selection_adf1_copilot", "audio_marker_enabled_copilot")]
KEYS = ("AUDCMD AUDSEQ AUDACK AUDPATH AUDMIXER AUDMODE AUD1MIC AUD2MIC "
        "AUD1COM1 AUD1COM2 AUD1NAV1 AUD1MKR AUD2COM1 AUD2COM2 AUD2NAV1 AUD2MKR AUD2ADF1 "
        "AUD3COM1 AUD3COM2 AUD3NAV1 AUD3MKR").split()

truth, bus, lock = {}, {}, threading.Lock()
pathseen = []           # (t, AUDPATH) every change
truthf = open(os.path.join(D, "truth.jsonl"), "a")
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def short(dref):
    return dref.replace(A, "")


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def step(msg, verdict=None, **kw):
    with lock:
        t = {short(k): v[0] for k, v in truth.items()}
        b = {k: v[0] for k, v in bus.items()}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "truth": t, "bus": b}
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


# ---- the private gateway's bus ---------------------------------------------
def bus_logger():
    # A blocking read, reconnecting only on EOF: AUD1's 1 s read timeout
    # broke the socket file while the bus was quiet (17 reconnects).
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
                now = time.time()
                with lock:
                    bus[k] = (v, now)
                    if k == "AUDPATH":
                        pathseen.append((now, v))
                busf.write(json.dumps({"t": round(now, 3), "key": k, "v": v,
                                       "flags": parts[2] if len(parts) > 2 else ""}) + "\n")
                busf.flush()
        except Exception as e:
            step("bus logger reconnecting", error=repr(e))
            time.sleep(1)


wsock = None
seq = 0


def request(verb):
    """One AUDCMD write, "<seq> VERB args", as a panel writes it."""
    global wsock, seq
    if wsock is None:
        wsock = socket.create_connection(GW, 5)
    seq += 1
    wsock.sendall(("AUDCMD;%d %s\n" % (seq, verb)).encode())
    return time.time()


def b(key):
    with lock:
        v = bus.get(key)
    return None if v is None else v[0]


def tv(name):
    with lock:
        v = truth.get(A + name)
    return None if v is None else v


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


def acked():
    return b("AUDACK") is not None and b("AUDACK") == b("AUDSEQ")


def case(name, verb, expect, timeout=5.0, keys=None):
    """Write ``verb``; pass when X-Plane reports every dataref in ``expect``,
    heard after the write, every bus key in ``keys`` reads its value, and
    AUDACK has caught up with the new AUDSEQ."""
    keys = keys or {}
    seq0 = b("AUDSEQ")
    t0 = request(verb)

    def xp_holds():
        for name_, want in expect.items():
            v = tv(name_)
            if v is None or v[1] <= t0 or int(round(v[0])) != want:
                return False
        return True
    ok_xp = wait(xp_holds, timeout)
    t_xp = time.time() - t0
    ok_ack = wait(lambda: b("AUDSEQ") != seq0 and acked(), timeout)
    t_ack = time.time() - t0
    ok_keys = wait(lambda: all(b(k) == v for k, v in keys.items()), 2.0)
    step(name, "PASS" if ok_xp and ok_ack and ok_keys else "FAIL", request=verb, expect=expect,
         expect_bus=keys, bus_ok=ok_keys,
         xplane_s=round(t_xp, 3), ack_s=round(t_ack, 3), seq_before=seq0,
         audseq=b("AUDSEQ"), audack=b("AUDACK"), audpath=b("AUDPATH"))


def refused(name, verb):
    """Write ``verb``; pass when nothing moves: AUDSEQ, and X-Plane's datarefs."""
    seq0 = b("AUDSEQ")
    with lock:
        before = {k: v[0] for k, v in truth.items()}
    request(verb)
    time.sleep(2.0)
    with lock:
        after = {k: v[0] for k, v in truth.items()}
    step(name, "PASS" if b("AUDSEQ") == seq0 and after == before else "FAIL",
         request=verb, audseq=b("AUDSEQ"), seq_before=seq0,
         changed=sorted(short(k) for k in after if after[k] != before.get(k)))


ON, OFF = "True", "False"
CABIN_ON = {"AUD3COM1": ON, "AUD3COM2": ON, "AUD3NAV1": OFF, "AUD3MKR": OFF}
CABIN_OFF = {"AUD3COM1": OFF, "AUD3COM2": OFF, "AUD3NAV1": OFF, "AUD3MKR": OFF}
CREW_ON = {"audio_selection_com1": 1, "audio_selection_com2": 1, "audio_marker_enabled": 1,
           "audio_selection_nav1": 0}
COPILOT_ON = {"audio_selection_com1_copilot": 1, "audio_selection_com2_copilot": 1,
              "audio_marker_enabled_copilot": 1, "audio_selection_nav1_copilot": 0}
COPILOT_OFF = {"audio_selection_com1_copilot": 0, "audio_selection_com2_copilot": 0,
               "audio_marker_enabled_copilot": 0, "audio_selection_nav1_copilot": 0}


def main():
    global seq
    threading.Thread(target=truth_reader, daemon=True).start()
    threading.Thread(target=bus_logger, daemon=True).start()
    step("start", xplane=XP, gateway=GW)
    up = wait(lambda: len(truth) == len(DREFS) and acked() and b("AUDPATH") == "3", 600)
    step("X-Plane answering, first block acked, AUDPATH 3 (SIM)", "PASS" if up else "FAIL")
    if not up:
        return
    cmd = b("AUDCMD") or ""
    try:
        seq = int(cmd.split()[0])
    except (IndexError, ValueError):
        seq = 0
    time.sleep(1.0)
    # First boot: ALL, both mics on COM1, COM1 and the marker at the crew's
    # seats, COM1 alone in the cabin.  ALL's default set adds COM2.
    case("A MODE ALL from first boot: COM2 joins the default set", "MODE ALL",
         dict(CREW_ON, **COPILOT_ON), keys=CABIN_ON)
    # AUD2 H: ISO takes the copilot (and the cabin) off the radios, now on
    # the receiver keys themselves.
    case("B MODE ISO: the copilot's receivers off", "MODE ISO",
         dict(CREW_ON, **COPILOT_OFF), keys=CABIN_OFF)
    # AUD2 K / AUD1 F: a receiver press brings the copilot back (was RX 2 ON).
    case("C copilot hears COM1 again, one receiver press", "LISTEN 2 COM1 ON",
         {"audio_selection_com1_copilot": 1, "audio_selection_com2_copilot": 0})
    # AUD2 H2: CREW gives the crew the default set, the cabin nothing.
    case("D MODE CREW: the crew's default set", "MODE CREW",
         dict(CREW_ON, **COPILOT_ON), keys=CABIN_OFF)
    # AUD2 J / AUD1 E: the copilot's radio off is now the receiver itself.
    case("E copilot stops COM1", "LISTEN 2 COM1 OFF", {"audio_selection_com1_copilot": 0})
    case("F copilot hears COM1", "LISTEN 2 COM1 ON", {"audio_selection_com1_copilot": 1})
    # The passenger round trip ALL, CREW, ALL (station 3 is gateway state
    # only: X-Plane has no third panel, so it is judged on the bus).
    case("G1 MODE ALL: the cabin's default set", "MODE ALL",
         dict(CREW_ON, **COPILOT_ON), keys=CABIN_ON)
    case("G2 passenger adds NAV1 and drops COM1", "LISTEN 3 NAV1 ON", {},
         keys={"AUD3NAV1": ON})
    case("G3 passenger drops COM1", "LISTEN 3 COM1 OFF", {}, keys={"AUD3COM1": OFF})
    case("G4 MODE CREW: every cabin receiver off", "MODE CREW",
         dict(CREW_ON, **COPILOT_ON), keys=CABIN_OFF)
    case("G5 MODE ALL: the default set back, the picks gone", "MODE ALL",
         dict(CREW_ON, **COPILOT_ON), keys=CABIN_ON)
    # I1: the pilot's mic is on COM1, so COM1's listen cannot go off (AUD1 I
    # was RX 1 OFF).  The other COM can.
    refused("H refused (I1): the pilot keeps the COM their mic selects", "LISTEN 1 COM1 OFF")
    case("I the pilot may drop the other COM", "LISTEN 1 COM2 OFF", {"audio_selection_com2": 0,
                                                                      "audio_selection_com1": 1})
    refused("J refused: the RX verb is retired", "RX 2 OFF")
    case("K pilot mic to COM2 turns COM2's listen on", "MIC 1 2",
         {"audio_com_selection": 7, "audio_selection_com2": 1})
    refused("L refused (I1): now COM2 is held", "LISTEN 1 COM2 OFF")
    case("M ... and COM1 may go", "LISTEN 1 COM1 OFF", {"audio_selection_com1": 0})
    case("N pilot mic back to COM1", "MIC 1 1", {"audio_com_selection": 6, "audio_selection_com1": 1})
    step("done")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        step("error", "FAIL", error=repr(e))
    finally:
        # Let the loggers catch the tail, then end.
        time.sleep(2.0)
        subscribe(0)
        open(os.path.join(D, "FINISHED"), "w").write(time.strftime("%Y-%m-%dT%H:%M:%SZ\n", time.gmtime()))
        os._exit(0)
