#!/usr/bin/env python3
"""AER-8475 (XPDR2) bench run: the Tessera XPDR view driving X-Plane's transponder.

Built on AER-8407's xpdr1.py (the truth reader, the bus logger and the
verdicts are its own).  Runs on the Beelink inside one sim-bench session
(session.sh start, from sim_follow.py), beside a private gateway that runs
only netfix, compute (xpdr_special alone), the xplane plugin with its xpdr
adapter alone, and the branch's Tessera plugin on the NAV page.

The Tessera plugin's port is a pty held by this script: the repo's scripted
panel (tests/plugins/tessera/panel.py, the firmware's protocol), not the
bench's real panel, which stays with the bench's own gateway.  Each case is
a key press on that panel, as the firmware sends it.  It is judged on
X-Plane's own datarefs, read over RREF from this script's own socket
(truth.jsonl), then on the bus (bus.jsonl), then on the layout the plugin
pushed to the panel (layouts.jsonl, every accepted layout, which
render.sh draws with the firmware's renderer).  steps.jsonl has each
verdict.  The transponder is put back as the session found it at the end.

    python3 xpdr2.py <dir> <x-plane host> [<x-plane port>]   (stops on <dir>/STOP)
"""
import json
import os
import socket
import struct
import sys
import threading
import time

from tests.plugins.tessera.panel import ScriptedPanel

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



EDIT = "#00FFFF"
RED, AMBER, WHITE, GREEN = "#FF3030", "#FFB000", "#FFFFFF", "#00FF00"
CODE_KEY, IDENT_KEY, VFR_KEY, CLR_KEY = 1, 2, 3, 4
MODE_KEYS = {"STBY": 5, "ON": 6, "ALT": 7, "OFF": 8}
REPORTED_KEY, NAV_XPDR = 17, 13
panel = None
layouts = open(os.path.join(D, "layouts.jsonl"), "a")


def digit_key(d):
    return 9 + d


def layout_recorder():
    """Every layout the panel accepted, with the time it showed."""
    last = None
    while not stopped():
        shown = panel.layout
        if shown is not None and shown != last:
            last = shown
            layouts.write(json.dumps({"t": round(time.time(), 3), "n": panel.layouts_accepted,
                                      "buttons": shown}) + "\n")
            layouts.flush()
        time.sleep(0.01)


def tile(key_id):
    shown = panel.layout or []
    k = next((k for k in shown if k["id"] == key_id), None)
    if k is None:
        return None
    return {"t": k.get("gauge", {}).get("t"), "color": k.get("color"),
            "label": k.get("label"), "p": k.get("gauge", {}).get("p")}


def looks(key_id, text=None, color=None, label=None, p=None):
    k = tile(key_id)
    return k is not None and all(
        want is None or k[f] == want
        for f, want in (("t", text), ("color", color), ("label", label), ("p", p)))


def press(key_id, hold=False):
    """A press as the firmware sends it; the plugin's answer (ok or alert)."""
    before = len(panel.feedback)
    panel.press(key_id, hold=hold)
    if not wait(lambda: len(panel.feedback) > before, 3.0):
        return None
    return panel.feedback[-1][0]


def commands():
    """Every XPDRCMD the bus has shown, in order (bus.jsonl)."""
    out = []
    with open(os.path.join(D, "bus.jsonl")) as f:
        for line in f:
            row = json.loads(line)
            if row["key"] == "XPDRCMD" and row["v"] and (not out or out[-1][1] != row["v"]):
                out.append((row["t"], row["v"]))
    return out


def sim_codes_since(t0):
    """X-Plane's code values since t0 (truth.jsonl), in order."""
    out = []
    with open(os.path.join(D, "truth.jsonl")) as f:
        for line in f:
            row = json.loads(line)
            if row["dref"] == short(CODE) and row["t"] >= t0:
                out.append(int(round(row["v"])))
    return out


def enter(code):
    for c in code:
        if press(digit_key(int(c))) != "ok":
            return False
        time.sleep(0.25)
    return True


def code_entry(name, code, word="CODE", color=WHITE, special=0):
    """Four digits on the panel: nothing sent before the fourth, one CODE
    after it; X-Plane takes the code, passing through no other; the page
    shows the report."""
    before = len(commands())
    start = sim()["code"]
    t0 = time.time()
    ok_partial = enter(code[:3])
    partial = wait(lambda: looks(CODE_KEY, code[:3] + "-", EDIT, "ENTER CODE"), 2.0)
    time.sleep(0.5)
    none_sent = len(commands()) == before
    ok_last = press(digit_key(int(code[3]))) == "ok"
    t1 = time.time()
    ok_sim = wait(lambda: sim()["code"] == int(code) and heard_after(CODE, t1), 5.0)
    t_sim = time.time() - t1
    ok_bus = wait(lambda: num("XPDRCODE") == int(code) and good("XPDRCODE")
                  and num("XPDRSPECIAL") == special and good("XPDRSPECIAL"), 5.0)
    ok_page = wait(lambda: looks(CODE_KEY, code, color, word), 5.0)
    t_page = time.time() - t1
    time.sleep(0.5)
    sent = [v for _t, v in commands()[before:]]
    one = len(sent) == 1 and sent[0].split(" ", 1)[1] == "CODE " + code
    path = sim_codes_since(t0 - 0.05)
    # X-Plane's code moves once, from the old code to the new: never through
    # another, so never through 7500, 7600 or 7700 (AIM 4-1-20.e.1).
    direct = bool(path) and path[-1] == int(code) and all(c in (start, int(code)) for c in path)
    verdict = all((ok_partial, partial, none_sent, ok_last, ok_sim, ok_bus, ok_page, one, direct))
    step(name, "PASS" if verdict else "FAIL", partial_shown=partial, none_before_fourth=none_sent,
         sent=sent, sim_s=round(t_sim, 3), page_s=round(t_page, 3), sim_codes=path,
         page=tile(CODE_KEY))
    return verdict


def mode_press(name, mode, sim_mode):
    t0 = time.time()
    ok_press = press(MODE_KEYS[mode]) == "ok"
    ok_sim = wait(lambda: sim()["mode"] == sim_mode and heard_after(MODE, t0), 5.0)
    ok_page = wait(lambda: looks(MODE_KEYS[mode], label="ACTIVE", color=GREEN, p=100)
                   and all(looks(k, label="MODE") for m, k in MODE_KEYS.items() if m != mode), 5.0)
    step(name, "PASS" if ok_press and ok_sim and ok_page else "FAIL",
         page={m: tile(k) for m, k in MODE_KEYS.items()}, reported=tile(REPORTED_KEY))


def cases():
    # The XPDR view, from the NAV view's code key.
    ok = press(NAV_XPDR) == "ok" and wait(lambda: looks(digit_key(0), "0"), 3.0)
    step("V NAV key 13 opens the XPDR view", "PASS" if ok else "FAIL", code=tile(CODE_KEY))
    if not ok:
        return
    time.sleep(0.5)

    code_entry("A 4521 on the panel: one CODE 4521, X-Plane takes it, the page shows it", "4521")
    code_entry("B 7700 on the panel: sent whole, X-Plane goes 4521 to 7700 directly; red EMERG",
               "7700", "EMERG", RED, 3)

    # Backspace and the long-press clear edit the digits; nothing is sent.
    before = len(commands())
    enter("12")
    back = press(CLR_KEY) == "ok" and wait(lambda: looks(CODE_KEY, "1---", EDIT), 2.0)
    clear = press(CLR_KEY, hold=True) == "ok" and wait(lambda: looks(CODE_KEY, "7700", RED, "EMERG"), 2.0)
    time.sleep(0.5)
    step("C CLR takes a digit off, a long press clears; nothing sent, the report shows",
         "PASS" if back and clear and len(commands()) == before and sim()["code"] == 7700 else "FAIL",
         hold_marked=(next(k for k in panel.layout if k["id"] == CLR_KEY).get("hold") is True))

    code_entry("D 1200 on the panel after the clear: X-Plane goes 7700 to 1200 directly", "1200")

    # 10 s without an edit drops the digits; nothing is sent.
    before = len(commands())
    enter("5")
    shown = wait(lambda: looks(CODE_KEY, "5---", EDIT), 2.0)
    t0 = time.time()
    dropped = wait(lambda: looks(CODE_KEY, "1200", WHITE, "CODE"), 13.0)
    after = time.time() - t0
    step("E one digit, then 10 s: dropped, the report shows, nothing sent",
         "PASS" if shown and dropped and 9.5 <= after <= 11.5 and len(commands()) == before else "FAIL",
         dropped_after_s=round(after, 2))

    # The mode keys light from X-Plane's reported mode.
    mode_press("F STBY on the panel: X-Plane goes to STBY; the STBY lamp lights", "STBY", 1)
    mode_press("G ON on the panel", "ON", 2)
    mode_press("H ALT on the panel", "ALT", 3)

    # The reply ring in ALT: lit at some point within 10 s, as X-Plane replies.
    lit = wait(lambda: looks(REPORTED_KEY, "ALT", p=100), 10.0)
    step("I MODE / REPLY shows ALT, its ring lit while X-Plane replies", "PASS" if lit else "FAIL",
         reported=tile(REPORTED_KEY))

    # IDENT: one press, X-Plane's transponder_id on, the lamp lit.
    t0 = time.time()
    ok_press = press(IDENT_KEY) == "ok"
    ok_sim = wait(lambda: (t(IDENT) or 0) > 0.5 and heard_after(IDENT, t0), 3.0)
    ok_page = wait(lambda: looks(IDENT_KEY, label="ON", color=GREEN, p=100), 3.0)
    step("J IDENT on the panel: X-Plane's transponder_id on; the lamp lit",
         "PASS" if ok_press and ok_sim and ok_page else "FAIL", ident=tile(IDENT_KEY))

    # VFR: X-Plane takes the kit's vfr_code; a pending entry is dropped.
    enter("3")
    t0 = time.time()
    ok_press = press(VFR_KEY) == "ok"
    ok_sim = wait(lambda: sim()["code"] == VFR_CODE and heard_after(CODE, t0), 5.0)
    ok_page = wait(lambda: looks(CODE_KEY, "%04d" % VFR_CODE, WHITE, "CODE"), 5.0)
    step("K VFR on the panel: the digits drop; X-Plane takes vfr_code %d; the page shows it" % VFR_CODE,
         "PASS" if ok_press and ok_sim and ok_page else "FAIL", code=tile(CODE_KEY))

    # A stale transponder: X-Plane's transponder failed, the page shows it.
    t0 = time.time()
    sim_dref(FAULT, 6)
    failed_page = wait(lambda: looks(CODE_KEY, "----", RED) and looks(MODE_KEYS["ALT"], label="NO DATA"), 5.0)
    sim_dref(FAULT, 0)
    back = wait(lambda: looks(CODE_KEY, "%04d" % VFR_CODE, WHITE) and looks(MODE_KEYS["ALT"], label="ACTIVE"), 5.0)
    step("L rel_xpndr failed in the sim: dashes and NO DATA on the page; cleared, the report again",
         "PASS" if failed_page and back else "FAIL")
    step("commands sent", sent=[v for _t, v in commands()])


def main():
    global seq, panel
    panel = ScriptedPanel(os.path.join(D, "ttyTESSERA"), firmware="1.2.12")
    threading.Thread(target=truth_reader, daemon=True).start()
    threading.Thread(target=bus_logger, daemon=True).start()
    threading.Thread(target=layout_recorder, daemon=True).start()
    step("start", xplane="%s:%d" % (XP, XP_PORT), gateway=GW)
    up = wait(lambda: sim()["code"] is not None and sim()["mode"] is not None
              and num("XPDRCODE") == sim()["code"] and good("XPDRCODE")
              and num("XPDRMODE") == SIM_MODE.get(sim()["mode"]) and good("XPDRMODE"), 600)
    step("0 X-Plane answering; the bus reports the sim's transponder", "PASS" if up else "FAIL")
    if not up:
        return
    shown = wait(lambda: panel.layouts_accepted > 0 and looks(NAV_XPDR, "%04d" % sim()["code"]), 30)
    step("0b the Tessera plugin's NAV page on the panel shows the sim's code", "PASS" if shown else "FAIL",
         nav_xpdr=tile(NAV_XPDR))
    if HEALTH:
        # The external-controller session holds the sim paused after the
        # driver places it, until the requester releases it, and no agent is
        # awake to.  The cases need no flight: they start once the driver
        # reports any phase (placed), or after 200 s, inside the 300 s hold.
        placed = wait(lambda: phase() not in (None, ""), 200)
        try:
            now_phase = phase()
        except Exception as e:
            now_phase = repr(e)
        step("the driver has placed the aircraft", "PASS" if placed else "FAIL",
             phase=now_phase)
    step("waiting %.0f s for the driver to settle" % SETTLE_S)
    end = time.time() + SETTLE_S
    while time.time() < end and not stopped():
        time.sleep(0.5)
    if stopped():
        step("the session ended before the cases; nothing was sent")
        return
    orig = sim()
    step("original transponder", orig=orig)
    time.sleep(1.0)
    try:
        cases()
    finally:
        restore(orig)
    step("done")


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
