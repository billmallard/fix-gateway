#!/usr/bin/env python3
"""AER-7360 (AUD1) bench run: audio panel requests reaching X-Plane's audio
panels, and AUDACK following AUDSEQ.

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py), beside a private gateway (session.sh) that runs only netfix
on port 3491, the audio plugin (mixer: xplane) and the xplane plugin with its
audio adapter alone.

Truth is read outside the system under test: this script subscribes X-Plane's
16 audio-panel datarefs over RREF from its own UDP socket and logs every
change to truth.jsonl.  The gateway's keys go to bus.jsonl over netfix.  Each
case writes one AUDCMD request, as a panel would, and is judged on X-Plane's
own datarefs and then on AUDACK = AUDSEQ; steps.jsonl has each verdict.

    python3 aud1.py <dir> <x-plane host>        (stops on <dir>/STOP)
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
KEYS = ("AUDCMD AUDSEQ AUDACK AUDPATH AUDMIXER AUDMODE AUD1MIC AUD2MIC AUD1RX AUD2RX "
        "AUD1COM1 AUD1COM2 AUD1NAV1 AUD1MKR AUD2COM1 AUD2COM2 AUD2MKR AUD2ADF1").split()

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


def click(dref, value):
    """A switch flipped in the sim's cockpit: a DREF from outside the gateway."""
    tsock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), (A + dref).encode()), (XP, XP_PORT))


# ---- the private gateway's bus ---------------------------------------------
def bus_logger():
    while not stopped():
        try:
            s = socket.create_connection(GW, 5)
            s.settimeout(1.0)
            f = s.makefile("rb")
            for k in KEYS:
                s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
            while not stopped():
                try:
                    line = f.readline().decode().strip()
                except socket.timeout:
                    continue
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


def case(name, verb, expect, timeout=5.0):
    """Write ``verb``; pass when X-Plane reports every dataref in ``expect``,
    heard after the write, and AUDACK has caught up with the new AUDSEQ."""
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
    step(name, "PASS" if ok_xp and ok_ack else "FAIL", request=verb, expect=expect,
         xplane_s=round(t_xp, 3), ack_s=round(t_ack, 3), seq_before=seq0,
         audseq=b("AUDSEQ"), audack=b("AUDACK"), audpath=b("AUDPATH"))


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
    case("A copilot mic to COM2", "MIC 2 2",
         {"audio_com_selection_man_copilot": 7, "audio_selection_com2_copilot": 1})
    case("B pilot mic to COM2", "MIC 1 2", {"audio_com_selection": 7, "audio_selection_com2": 1})
    case("C pilot listens to NAV1", "LISTEN 1 NAV1 ON", {"audio_selection_nav1": 1})
    case("D pilot stops NAV1", "LISTEN 1 NAV1 OFF", {"audio_selection_nav1": 0})
    case("E copilot radios off", "RX 2 OFF",
         {"audio_selection_com1_copilot": 0, "audio_selection_com2_copilot": 0,
          "audio_marker_enabled_copilot": 0})
    case("F copilot radios back, receivers remembered", "RX 2 ON",
         {"audio_selection_com1_copilot": 1, "audio_selection_com2_copilot": 1,
          "audio_marker_enabled_copilot": 1})
    case("G copilot hears ADF1", "LISTEN 2 ADF1 ON", {"audio_selection_adf1_copilot": 1})

    # H: a switch flipped in the sim's cockpit is undone.  AUDACK drops to 0
    # while X-Plane is off the block and comes back; AUDPATH stays 3, because
    # a departure undone inside 2 s is not annunciated.
    seq0, n0 = b("AUDSEQ"), len(pathseen)
    acks = []
    t0 = time.time()
    click("audio_selection_com1", 0)
    flipped = wait(lambda: tv("audio_selection_com1")[1] > t0
                   and int(tv("audio_selection_com1")[0]) == 0, 3.0)
    t1 = time.time()
    back = wait(lambda: (acks.append(b("AUDACK")) or True) and tv("audio_selection_com1")[1] > t1
                and int(tv("audio_selection_com1")[0]) == 1, 6.0)
    t_back = time.time() - t0
    reacked = wait(lambda: acked(), 3.0)
    with lock:
        paths = sorted(set(v for _t, v in pathseen[n0:]))
    step("H a click in the sim is undone", "PASS" if flipped and back and reacked and "0" in acks
         and "5" not in paths else "FAIL",
         clicked="audio_selection_com1=0", seen_flipped=flipped, restored_s=round(t_back, 3),
         audack_seen=sorted(set(a for a in acks if a is not None)), audpath_seen=paths,
         audseq=b("AUDSEQ"), seq_before=seq0, audack=b("AUDACK"))

    # H2: the sim held off the block (the switch flipped again and again for
    # 4 s): AUDPATH says 5 NOT APPLIED, then 3 once the sim lets go.
    n0 = len(pathseen)
    end = time.time() + 4.0
    while time.time() < end and not stopped():
        click("audio_selection_com1", 0)
        time.sleep(0.2)
    saw5 = wait(lambda: any(v == "5" for _t, v in pathseen[n0:]), 1.0)
    back = wait(lambda: int(tv("audio_selection_com1")[0]) == 1 and acked() and b("AUDPATH") == "3", 6.0)
    with lock:
        paths = [v for _t, v in pathseen[n0:]]
    step("H2 the sim held off the block: NOT APPLIED, then SIM", "PASS" if saw5 and back else "FAIL",
         held_s=4.0, audpath_seen=paths, audack=b("AUDACK"), audseq=b("AUDSEQ"))

    # I: a refused request changes nothing.
    seq0 = b("AUDSEQ")
    with lock:
        before = {k: v[0] for k, v in truth.items()}
    request("RX 1 OFF")
    time.sleep(2.0)
    with lock:
        after = {k: v[0] for k, v in truth.items()}
    step("I refused: the pilot always hears the radios", "PASS" if b("AUDSEQ") == seq0 and after == before
         else "FAIL", request="RX 1 OFF", audseq=b("AUDSEQ"), seq_before=seq0)

    case("J pilot mic back to COM1", "MIC 1 1", {"audio_com_selection": 6})
    case("K copilot mic back to COM1", "MIC 2 1", {"audio_com_selection_man_copilot": 6})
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
