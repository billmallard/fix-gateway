#!/usr/bin/env python3
"""AER-8182 (AUD0e) bench run: the AUX input on the Tessera AUDIO page,
pressed on the real panel, the request reaching the gateway, and the lamp
and readouts following the bus.  Gateway only: X-Plane has no AUX input,
so the audio plugin runs with mixer: none.

Adapted from aer-7458-aud2-bench/aud2.py.  Runs on the Beelink with the
bench's own fixgw on this branch, its Tessera rail cut to the AUDIO page
alone (no script can tap the rail).  Each press is the firmware's own
AD_PRESS <key id>, written to /dev/tessera from a second writer: the queue a
touch goes into.  The bus comes over netfix into bus.jsonl.

Each case is judged on: the AUDCMD line the press wrote (or that it wrote
none), the state keys after it, and the key the case names, drawn by the
branch's own Page code from the bus at that moment (layouts/<case>.json, for
the firmware renderer).

    FGW_SRC=~/src/fix-gateway/src python3 aud0e.py <dir>
"""
import json
import os
import socket
import sys
import threading
import time

D = sys.argv[1]
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page  # noqa: E402

GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3490")))
def station_count():
    """h as the bench's gateway has it: preferences.yaml.custom's variables,
    else the shipped 4.  The Beelink's profile sets 2 (run 1 assumed 4)."""
    import yaml
    path = os.path.expanduser("~/makerplane/fixgw/config/preferences.yaml.custom")
    try:
        return int((yaml.safe_load(open(path)) or {}).get("variables", {}).get("h", 4))
    except (OSError, ValueError, AttributeError):
        return 4


H = int(os.environ.get("H") or station_count())
PAGE = os.path.expanduser(os.environ.get(
    "PAGE", "~/makerplane/fixgw/config/tessera/audio.yaml"))
PER = "MIC COM1 COM2 NAV1 NAV2 ADF1 MKR ALRT ISO GRP VOL ALRTV AUX AUXV".split()
KEYS = ["AUDCMD", "AUDSEQ", "AUDPATH", "AUDMODE", "AUDSQL", "AUDAUXDUCK", "SYSMENU"] + [
    "AUD%d%s" % (s, f) for s in range(1, H + 1) for f in PER]

page = Page.load(PAGE)
page.set_station_count(H)
state = page.initial_state()       # the view and seat, tracked from the presses
bus, lock = {}, threading.Lock()
os.makedirs(os.path.join(D, "layouts"), exist_ok=True)
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")
cmds = []                          # (t, AUDCMD) every change
menus = []                         # (t, SYSMENU) every change
results = []


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def step(msg, verdict=None, **kw):
    with lock:
        b = {k: v[0] for k, v in bus.items()}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "bus": b}
    if verdict is not None:
        row["verdict"] = verdict
        results.append((msg, verdict))
    stepf.write(json.dumps(row) + "\n")
    stepf.flush()
    print(row["t"], verdict or "", msg, kw, flush=True)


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
                    if k == "SYSMENU" and bus.get(k, (None,))[0] != v:
                        menus.append((now, v))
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


def case(name, key_id, verb, expect=None, lamp=None, at=None, local=None, settle=0.8):
    """Press key ``key_id`` once (None: no press, a look only).  Pass when
    the press wrote exactly ``verb`` to AUDCMD (None: no write within 1.5 s)
    and no SYSMENU pulse, the bus then holds ``expect``, and the page drawn
    from the bus shows ``lamp`` (label, centre) on key ``at`` (default the
    key pressed)."""
    n0, m0 = len(cmds), len(menus)
    t0 = time.time()
    if key_id is not None:
        press(key_id)
    if verb is None:
        time.sleep(1.5 if key_id is not None else 0)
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
    time.sleep(settle)  # the plugin's push and the panel's answer
    ok_menu = len(menus) == m0
    at = key_id if at is None else at
    ok_lamp = lamp is None or look(at) == lamp
    layout = protocol.layout_payload(page.buttons(read, state))
    with open(os.path.join(D, "layouts", name + ".json"), "w") as f:
        f.write(layout)
    ok = ok_cmd and ok_bus and ok_lamp and ok_menu
    step(name, "PASS" if ok else "FAIL", key=key_id, wrote=got, want=verb,
         cmd_s=None if t_cmd is None else round(t_cmd, 3), expect=expect,
         at=at, lamp=look(at), want_lamp=lamp, view=state.view,
         seat=state.station, checks=dict(cmd=ok_cmd, bus=ok_bus, lamp=ok_lamp, menu=ok_menu))


def seat_next():
    state.station = state.station % H + 1


def view_to(v):
    def f():
        state.view = v
    return f


def main():
    global port
    threading.Thread(target=bus_logger, daemon=True).start()
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    ok = wait(lambda: b("AUDSEQ") is not None and b("AUD1AUX") is not None, 30)
    ok = ok and b("AUDPATH") == 0 and b("AUDAUXDUCK") == 12
    ok = ok and all(b("AUD%dAUX" % s) is False and b("AUD%dAUXV" % s) == -12 for s in range(1, H + 1))
    step("start", "PASS" if ok else "FAIL", h=H, audpath=b("AUDPATH"), duck=b("AUDAUXDUCK"))

    def L(label, centre):
        return (label, centre)

    # The pilot's seat, LISTEN view, from first boot: AUX dark at key 11.
    case("A0_first_boot", None, None, {"AUD1AUX": False}, L("OFF", "AUX"), at=11)
    case("A0_menu_on_listen", None, None, None, L("MENU", None), at=18)
    case("A_aux1_on", 11, "AUX 1 ON", {"AUD1AUX": True}, L("ON", "AUX"))
    case("B_aux1_off", 11, "AUX 1 OFF", {"AUD1AUX": False}, L("OFF", "AUX"))
    case("C_aux1_on", 11, "AUX 1 ON", {"AUD1AUX": True}, L("ON", "AUX"))
    # A mode press is a preset for the receivers and isolation, not for AUX.
    case("D_mode_iso", 2, "MODE ISO", {"AUDMODE": 1, "AUD1AUX": True, "AUD2COM1": False},
         L("MODE", "ISO"))
    case("D2_aux1_still_lit", None, None, {"AUD1AUX": True}, L("ON", "AUX"), at=11)
    # The copilot's seat: AUX is that seat's own.
    case("E_seat2", 1, None, None, L("COPILOT", "SEAT 2"), local=seat_next)
    case("E2_aux2_dark", None, None, {"AUD2AUX": False}, L("OFF", "AUX"), at=11)
    case("G_aux2_on", 11, "AUX 2 ON", {"AUD2AUX": True, "AUD1AUX": True}, L("ON", "AUX"))
    for s in range(3, H + 1):      # passengers, where the profile has them
        case("H_seat%d" % s, 1, None, None, L("PASSENGER", "SEAT %d" % s), local=seat_next)
        case("H2_aux%d_dark" % s, None, None, {"AUD%dAUX" % s: False}, L("OFF", "AUX"), at=11)
    case("I_seat1", 1, None, None, L("PILOT", "SEAT 1"), local=seat_next)
    # LEVELS at the pilot's seat: AUX LEVEL readout on 16, - on 17, + on 18.
    case("J_levels", 6, None, None, L("AUX LEVEL", "-12 dB"), at=16, local=view_to("LEVELS"))
    case("K_aux_down", 17, "AUXSTEP 1 -2", {"AUD1AUXV": -14}, L("AUX LEVEL", "-14 dB"), at=16)
    case("L_aux_up", 18, "AUXSTEP 1 +2", {"AUD1AUXV": -12}, L("AUX LEVEL", "-12 dB"), at=16)
    case("M_aux_up", 18, "AUXSTEP 1 +2", {"AUD1AUXV": -10}, L("AUX LEVEL", "-10 dB"), at=16)
    case("M2_key18_is_aux_plus", None, None, None, L("AUX LEVEL", "+"), at=18)
    # The other seats' AUX levels did not move.
    case("N_others_unmoved", None, None, {"AUD%dAUXV" % s: -12 for s in range(2, H + 1)})
    case("O_listen", 6, None, None, L("MENU", None), at=18, local=view_to("LISTEN"))
    # Put the seats back as first boot left them.
    case("P_aux1_off", 11, "AUX 1 OFF", {"AUD1AUX": False}, L("OFF", "AUX"))
    n, total = len([r for r in results if r[1] == "PASS"]), len(results)
    step("done", "PASS" if n == total else "FAIL", passed=n, cases=total)
    open(os.path.join(D, "DONE"), "w").write("%d/%d\n" % (n, total))


if __name__ == "__main__":
    main()
