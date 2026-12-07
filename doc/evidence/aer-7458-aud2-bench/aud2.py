#!/usr/bin/env python3
"""AER-7458 (AUD2) bench run: the Tessera AUDIO page pressed on the real
panel, the request reaching the gateway (and X-Plane), and the lamp
following the bus.

Runs on the Beelink with the bench's own fixgw on this branch, its Tessera
rail cut to the AUDIO page alone (no script can tap the rail), and the audio
plugin enabled.  Each press is the firmware's own AD_PRESS <key id>, written
to /dev/tessera from a second writer: the queue a touch goes into.  The
bus comes over netfix into bus.jsonl.  With an X-Plane host, the audio
plugin runs with mixer: xplane, and X-Plane's 16 audio-panel datarefs are
read over RREF on this script's own socket into truth.jsonl.

Each case is judged on: the AUDCMD line the press wrote (or that it wrote
none), the state keys after it, X-Plane's datarefs where given, and the
lamp, which is the shipped page drawn by the branch's own Page code from
the bus at that moment (layouts/<case>.json, for the firmware renderer).

    FGW_SRC=~/src/fix-gateway/src python3 aud2.py <dir> [<x-plane host>]
"""
import json
import os
import socket
import struct
import sys
import threading
import time

D = sys.argv[1]
XP = sys.argv[2] if len(sys.argv) > 2 else None
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page  # noqa: E402

GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3490")))
XP_PORT = int(os.environ.get("XP_PORT", "49000"))
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49022"))
H = int(os.environ.get("H", "4"))
PAGE = os.path.expanduser(os.environ.get(
    "PAGE", "~/makerplane/fixgw/config/tessera/audio.yaml"))
A = "sim/cockpit2/radios/actuators/"
DREFS = [A + n for n in (
    "audio_selection_com_auto", "audio_com_selection", "audio_selection_com1",
    "audio_selection_com2", "audio_selection_nav1", "audio_selection_nav2",
    "audio_selection_adf1", "audio_marker_enabled",
    "audio_selection_com_auto_copilot", "audio_com_selection_man_copilot",
    "audio_selection_com1_copilot", "audio_selection_com2_copilot",
    "audio_selection_nav1_copilot", "audio_selection_nav2_copilot",
    "audio_selection_adf1_copilot", "audio_marker_enabled_copilot")]
PER = "MIC RX COM1 COM2 NAV1 NAV2 ADF1 MKR ALRT ISO GRP VOL ALRTV".split()
KEYS = ["AUDCMD", "AUDSEQ", "AUDACK", "AUDPATH", "AUDMIXER", "AUDMODE", "AUDSQL"] + [
    "AUD%d%s" % (s, f) for s in range(1, H + 1) for f in PER]
TYPES = {"AUDCMD": str}

page = Page.load(PAGE)
page.set_station_count(H)
state = page.initial_state()       # the view and seat, tracked from the presses
truth, bus, lock = {}, {}, threading.Lock()
os.makedirs(os.path.join(D, "layouts"), exist_ok=True)
truthf = open(os.path.join(D, "truth.jsonl"), "a")
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")
cmds = []                          # (t, AUDCMD) every change
results = []


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def step(msg, verdict=None, **kw):
    with lock:
        t = {k.replace(A, ""): v[0] for k, v in truth.items()}
        b = {k: v[0] for k, v in bus.items()}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "truth": t, "bus": b}
    if verdict is not None:
        row["verdict"] = verdict
        results.append((msg, verdict))
    stepf.write(json.dumps(row) + "\n")
    stepf.flush()
    print(row["t"], verdict or "", msg, {k: v for k, v in kw.items() if k != "tile"}, flush=True)


# ---- X-Plane's own datarefs, over this script's own socket ------------------
def truth_reader():
    tsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tsock.bind(("0.0.0.0", TRUTH_PORT))
    tsock.settimeout(0.5)

    def subscribe(freq):
        for i, d in enumerate(DREFS):
            tsock.sendto(struct.pack("<4sxii400s", b"RREF", freq, i + 1, d.encode()), (XP, XP_PORT))

    last = 0
    while not stopped():
        if time.time() - last > 5:
            subscribe(10)
            last = time.time()
        try:
            data, _ = tsock.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        now = time.time()
        for off in range(5, len(data) - 7, 8):
            i, v = struct.unpack_from("<if", data, off)
            if 1 <= i <= len(DREFS):
                d = DREFS[i - 1]
                with lock:
                    old = truth.get(d, (None,))[0]
                    truth[d] = (v, now)
                if old != v:
                    truthf.write(json.dumps({"t": round(now, 3), "dref": d.replace(A, ""), "v": v}) + "\n")
                    truthf.flush()
    subscribe(0)


# ---- the bench gateway's bus ------------------------------------------------
def convert(key, text):
    if key == "AUDCMD":
        return text
    if text in ("True", "False"):
        return text == "True"
    try:
        f = float(text)
        return int(f) if f == int(f) else f
    except ValueError:
        return text


def bus_logger():
    while not stopped():
        try:
            s = socket.create_connection(GW, 5)
            s.settimeout(5.0)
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
                k, v, flags = parts[0], parts[1], parts[2] if len(parts) > 2 else ""
                now = time.time()
                with lock:
                    if k == "AUDCMD" and bus.get(k, (None,))[0] != v:
                        cmds.append((now, v))
                    bus[k] = (v, now, flags)
                busf.write(json.dumps({"t": round(now, 3), "key": k, "v": v, "flags": flags}) + "\n")
                busf.flush()
        except Exception as e:
            step("bus logger reconnecting", error=repr(e))
            time.sleep(1)


def b(key):
    with lock:
        v = bus.get(key)
    return None if v is None else convert(key, v[0])


def read(key):
    """The page's read: (value, annunciate, old, bad, fail, secfail) from netfix."""
    with lock:
        v = bus.get(key)
    if v is None:
        return (None, False, True, False, False, False)
    # netfix sends the flags as digits in the order aobfs (netfix/wire.py).
    flags = dict(zip("aobfs", (v[2] if len(v) > 2 else "") + "00000"))
    bit = lambda c: flags[c] == "1"  # noqa: E731
    return (convert(key, v[0]), bit("a"), bit("o"), bit("b"), bit("f"), bit("s"))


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


def tile(key_id):
    for t in page.buttons(read, state):
        if t["id"] == key_id:
            return t
    return None


def look(key_id):
    t = tile(key_id)
    return (t["label"], t.get("gauge", {}).get("t")) if t else None


port = None


def press(key_id):
    os.write(port, ("AD_PRESS %d\n" % key_id).encode())


def case(name, key_id, verb, expect=None, lamp=None, xplane=None, local=None, settle=0.8):
    """Press key ``key_id`` once.  Pass when the press wrote exactly ``verb``
    to AUDCMD (None: no write within 1.5 s), the bus then holds ``expect``,
    X-Plane holds ``xplane`` (heard after the press), and the page drawn from
    the bus shows ``lamp`` (label, centre) on the key."""
    n0 = len(cmds)
    t0 = time.time()
    press(key_id)
    if verb is None:
        time.sleep(1.5)
        got = [c for _t, c in cmds[n0:]]
        ok_cmd = not got
    else:
        ok_cmd = wait(lambda: len(cmds) > n0, 3.0)
        got = [c for _t, c in cmds[n0:]]
        ok_cmd = ok_cmd and len(got) == 1 and got[0].split(" ", 1)[1:] == [verb]
    t_cmd = (cmds[n0][0] - t0) if len(cmds) > n0 else None
    if local:
        local()
    ok_bus = wait(lambda: all(b(k) == v for k, v in (expect or {}).items()), 3.0)

    def xp_holds():
        for d, want in (xplane or {}).items():
            with lock:
                v = truth.get(A + d)
            if v is None or v[1] <= t0 or int(round(v[0])) != want:
                return False
        return True
    ok_xp = (not xplane) or wait(xp_holds, 5.0)
    t_xp = time.time() - t0 if xplane else None
    time.sleep(settle)  # the plugin's push and the panel's answer
    ok_lamp = lamp is None or look(key_id) == lamp
    layout = protocol.layout_payload(page.buttons(read, state))
    with open(os.path.join(D, "layouts", name + ".json"), "w") as f:
        f.write(layout)
    ok = ok_cmd and ok_bus and ok_xp and ok_lamp
    step(name, "PASS" if ok else "FAIL", key=key_id, wrote=got, want=verb,
         cmd_s=None if t_cmd is None else round(t_cmd, 3),
         xplane_s=None if t_xp is None else round(t_xp, 3), expect=expect,
         xplane=xplane, lamp=look(key_id), want_lamp=lamp, view=state.view,
         seat=state.station, checks=dict(cmd=ok_cmd, bus=ok_bus, xplane=ok_xp, lamp=ok_lamp))


def seat_next():
    state.station = state.station % H + 1


def view_to(v):
    def f():
        state.view = v
    return f


def main():
    global port
    if XP:
        threading.Thread(target=truth_reader, daemon=True).start()
    threading.Thread(target=bus_logger, daemon=True).start()
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    ok = wait(lambda: b("AUDSEQ") is not None and b("AUD1MIC") is not None, 30)
    if XP:
        ok = ok and wait(lambda: b("AUDPATH") == 3, 90)
    step("start", "PASS" if ok else "FAIL", xplane=XP, audpath=b("AUDPATH"))
    xp = bool(XP)
    X = (lambda d: d) if xp else (lambda d: None)
    on, off = ("ON", None), ("OFF", None)

    def L(label, centre):
        return (label, centre)

    # The pilot's seat, LISTEN view, from first boot (ALL, mics on COM1).
    case("A_nav1_on", 13, "LISTEN 1 NAV1 ON", {"AUD1NAV1": True}, L("ON", " NAV 1 "),
         X({"audio_selection_nav1": 1}))
    case("B_nav1_off", 13, "LISTEN 1 NAV1 OFF", {"AUD1NAV1": False}, L("OFF", " NAV 1 "),
         X({"audio_selection_nav1": 0}))
    case("C_mic2", 9, "MIC 1 2", {"AUD1MIC": 2, "AUD1COM2": True}, L("ON", " MIC 2 "),
         X({"audio_com_selection": 7, "audio_selection_com2": 1}))
    case("D_mic_none", 9, "MIC 1 0", {"AUD1MIC": 0}, L("OFF", " MIC 2 "))
    case("E_mic1", 7, "MIC 1 1", {"AUD1MIC": 1}, L("ON", " MIC 1 "),
         X({"audio_com_selection": 6}))
    case("E2_com2_off", 10, "LISTEN 1 COM2 OFF", {"AUD1COM2": False}, L("OFF", " COM 2 "),
         X({"audio_selection_com2": 0}))
    case("F_radios_fixed", 11, None, {"AUD1RX": True}, L("ALWAYS ON", "RADIOS"))
    case("G_alerts_fixed", 4, None, {"AUD1ALRT": True}, L("ALWAYS ON", "ALERTS"))
    # MODE steps ISO, CREW, ALL from the mode it shows: ALL, then ISO.
    case("H_mode_iso", 2, "MODE ISO", {"AUDMODE": 1, "AUD2RX": False}, L("MODE", "ISO"),
         X({"audio_selection_com1_copilot": 0}))
    case("H2_mode_crew", 2, "MODE CREW", {"AUDMODE": 2, "AUD2RX": True, "AUD3RX": False},
         L("MODE", " CREW "), X({"audio_selection_com1_copilot": 1}))
    # The copilot's seat.
    case("I_seat2", 1, None, None, L("COPILOT", "SEAT 2"), local=seat_next)
    case("J_rx2_off", 11, "RX 2 OFF", {"AUD2RX": False}, L("OFF", "RADIOS"),
         X({"audio_selection_com1_copilot": 0}))
    case("K_rx2_on", 11, "RX 2 ON", {"AUD2RX": True}, L("ON", "RADIOS"),
         X({"audio_selection_com1_copilot": 1}))
    case("K2_adf2_on", 15, "LISTEN 2 ADF1 ON", {"AUD2ADF1": True}, L("ON", "ADF"),
         X({"audio_selection_adf1_copilot": 1}))
    case("K3_adf2_off", 15, "LISTEN 2 ADF1 OFF", {"AUD2ADF1": False}, L("OFF", "ADF"),
         X({"audio_selection_adf1_copilot": 0}))
    # A passenger's seat.
    case("L_seat3", 1, None, None, L("PASSENGER", "SEAT 3"), local=seat_next)
    case("M_mic_crew_only", 7, None, {"AUD3MIC": 0}, L("CREW ONLY", " MIC 1 "))
    case("N_alerts3_on", 4, "LISTEN 3 ALRT ON", {"AUD3ALRT": True}, L("ON", "ALERTS"))
    case("O_iso3_on", 3, "ISO 3 ON", {"AUD3ISO": True, "AUD3GRP": 0}, L("ON", "ISO"))
    case("P_iso3_off", 3, "ISO 3 OFF", {"AUD3ISO": False}, L("OFF", "ISO"))
    # MODE is the crew's: at a passenger's seat it shows the mode and does nothing.
    case("P2_mode_set_by_crew", 2, None, {"AUDMODE": 2}, L("SET BY CREW", " CREW "))
    case("Q_alerts3_off", 4, "LISTEN 3 ALRT OFF", {"AUD3ALRT": False}, L("OFF", "ALERTS"))
    case("R_seat4", 1, None, None, L("PASSENGER", "SEAT 4"), local=seat_next)
    case("S_seat1", 1, None, None, L("PILOT", "SEAT 1"), local=seat_next)
    # LEVELS at the pilot's seat.
    case("T_levels", 6, None, None, None, local=view_to("LEVELS"))
    v0, a0, q0 = b("AUD1VOL"), b("AUD1ALRTV"), b("AUDSQL")
    case("U_vol_down", 8, "VOLSTEP 1 -2", {"AUD1VOL": v0 - 2})
    case("V_vol_up", 9, "VOLSTEP 1 +2", {"AUD1VOL": v0})
    case("W_alert_up", 12, "ALRTSTEP 1 +2", {"AUD1ALRTV": min(20, a0 + 2)})
    case("X_alert_down", 11, "ALRTSTEP 1 -2", {"AUD1ALRTV": a0 if a0 <= 18 else 18})
    case("Y_sql_up", 15, "SQLSTEP +1", {"AUDSQL": min(10, q0 + 1)})
    case("Z_sql_down", 14, "SQLSTEP -1", {"AUDSQL": q0 if q0 < 10 else 9})
    case("ZA_listen", 6, None, None, None, local=view_to("LISTEN"))
    case("ZB_mode_all", 2, "MODE ALL", {"AUDMODE": 3, "AUD3RX": True}, L("MODE", "ALL"))
    n, total = len([r for r in results if r[1] == "PASS"]), len(results)
    step("done", "PASS" if n == total else "FAIL", passed=n, cases=total)
    open(os.path.join(D, "DONE"), "w").write("%d/%d\n" % (n, total))


if __name__ == "__main__":
    main()
