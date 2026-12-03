#!/usr/bin/env python3
"""AER-7033 (TESS5) bench run: the Tessera autopilot page driving X-Plane.

Runs on the Beelink inside one sim-bench session (started by session.sh from
sim_follow.py). Presses go to the panel as the firmware's own synthetic press
(AD_PRESS <key id>, written from a second writer, as AER-6622's press_probe),
so each one takes the real path: panel -> tessera plugin -> APCMD/APCMDSEQ ->
the xplane adapter -> X-Plane -> the state keys -> the lamp.

Logs every change of the keys below to bus.jsonl, and each step to steps.jsonl.
Writes on the bus only pilot targets (HEADBUG, ALTSEL, VSSEL) and NAVSRC, as
pyEfis's knob and source button do. Stops on <dir>/STOP.
"""
import json, os, socket, sys, threading, time

D = sys.argv[1]
KEYS = ("APCMD APCMDSEQ APMSG APENG FDENG YDENG APLAT APLATARM APVERT APVERTARM "
        "APALTCAP APCAPS HEADBUG ALTSEL VSSEL NAVSRC XPHSISRC HEAD TRACK ALT VS IAS").split()
ID = {"HDG": 7, "ALT": 8, "VS": 9, "NAV": 13}
state, lock = {}, threading.Lock()
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def step(msg, **kw):
    with lock:
        snap = {k: state.get(k, (None,))[0] for k in KEYS}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "bus": snap}
    stepf.write(json.dumps(row) + "\n"); stepf.flush()
    print(row["t"], msg, kw, flush=True)


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def logger():
    # Run 1 (session 58196a342d7f) lost its logger here: a read timeout on a
    # quiet bus, before X-Plane sent its first reply, killed the thread.
    # Block on reads, and reconnect on any error.
    while True:
        try:
            _log_once()
        except Exception as exc:
            step("logger error, reconnecting", error=repr(exc))
            time.sleep(1)


def _log_once():
    s = socket.create_connection(("127.0.0.1", 3490), 5)
    s.settimeout(None)
    f = s.makefile("rb")
    for k in KEYS:
        s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
    while True:
        line = f.readline().decode(errors="replace")
        if not line:
            raise ConnectionError("netfix closed the connection")
        line = line.strip()
        if not line:
            continue
        body = line[2:] if line.startswith("@r") else line
        if line.startswith("@") and not line.startswith("@r"):
            continue
        parts = body.split(";")
        if len(parts) < 2 or parts[0] not in KEYS:
            continue
        t = time.time()
        with lock:
            state[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "", t)
        busf.write(json.dumps({"t": round(t, 3), "k": parts[0], "v": parts[1],
                               "f": parts[2] if len(parts) > 2 else ""}) + "\n")
        busf.flush()


cmd = socket.create_connection(("127.0.0.1", 3490), 5)
cmd.settimeout(30)
cmdf = cmd.makefile("rb")


def ask(line, prefix):
    cmd.sendall((line + "\n").encode())
    while True:
        r = cmdf.readline().decode(errors="replace").strip()
        if r.startswith(prefix):
            return r


def write(key, value):
    r = ask("@w%s;%s" % (key, value), "@w" + key)
    step("write", key=key, value=value, reply=r)


def v(key, cast=str):
    with lock:
        x = state.get(key)
    if x is None:
        return None
    try:
        return cast(x[0])
    except ValueError:
        return None


def fresh(key):
    with lock:
        x = state.get(key)
    return x is not None and x[1][1:2] != "1" and x[1][3:4] != "1"


def wait(cond, timeout, every=0.2):
    end = time.time() + timeout
    while time.time() < end and not stopped():
        if cond():
            return True
        time.sleep(every)
    return False


port = None


def press(mode):
    os.write(port, ("AD_PRESS %d\n" % ID[mode]).encode())
    step("press", mode=mode, key_id=ID[mode])


def status_page():
    cmd.sendall(b"@xstatus\n")
    r = ""
    while not r.startswith("@xstatus"):
        r = cmdf.readline().decode(errors="replace").strip()
    try:
        return json.loads(r[len("@xstatus;"):]).get("Connection: tessera", {})
    except ValueError:
        return {}


def main():
    global port
    threading.Thread(target=logger, daemon=True).start()
    step("start")
    ok = wait(lambda: fresh("APLAT") and v("APENG") == "True" and v("APLAT") == "GPS"
              and v("APVERT") == "ALT", 900, 1.0)
    if not ok:
        return step("abort: the driver never showed AP on, GPS and ALT")
    step("driver coupled; settling 30 s")
    time.sleep(2 if os.environ.get("DRY") else 30)
    tess = status_page()
    step("panel status", page=tess.get("Page"), connected=tess.get("Connected"),
         presses=tess.get("Presses"), alerts=tess.get("Alerts"))
    if tess.get("Page") != "AUTOPILOT" or not tess.get("Connected"):
        return step("abort: the panel is not connected on the AUTOPILOT page")
    if os.environ.get("DRY"):
        return step("dry run: stop before any press or write")
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    hdg0 = v("HEAD", float)
    navsrc0 = v("NAVSRC", float)

    # --- Case A: NAV with the HSI on a source that has no signal ---------
    write("HEADBUG", "%.0f" % hdg0)
    time.sleep(15)
    press("HDG")
    step("A1 HDG", ok=wait(lambda: v("APLAT") == "HDG", 10))
    write("NAVSRC", 0)
    time.sleep(4)
    seq = v("APCMDSEQ", int)
    press("NAV")
    msgs = set()
    wait(lambda: bool(msgs.add(v("APMSG"))) and False, 6)
    step("A2 NAV, HSI on NAV1", seq_moved=v("APCMDSEQ", int) != seq,
         apcmd=v("APCMD"), apmsg_seen=sorted(m for m in msgs if m),
         lat=v("APLAT"), latarm=v("APLATARM"))
    if v("APLATARM") or v("APLAT") not in ("HDG",):
        press("NAV")
        step("A2b NAV again, to undo an arm on NAV1")
        time.sleep(3)
    write("NAVSRC", int(navsrc0 if navsrc0 is not None else 2))
    time.sleep(4)

    # --- Case B: HDG to NAV capture ------------------------------------
    if v("APLAT") != "HDG":
        press("HDG")
        wait(lambda: v("APLAT") == "HDG", 10)
    write("HEADBUG", "%.0f" % ((hdg0 + 30) % 360))
    time.sleep(70)
    write("HEADBUG", "%.0f" % ((hdg0 - 30) % 360))
    wait(lambda: abs(((v("HEAD", float) or 0) - (hdg0 - 30) + 540) % 360 - 180) < 8, 45)
    seq = v("APCMDSEQ", int)
    press("NAV")
    armed = wait(lambda: "GPS" in (v("APLATARM") or "") or v("APLAT") == "GPS", 10)
    step("B1 NAV pressed", seq_moved=v("APCMDSEQ", int) != seq, armed_or_active=armed,
         lat=v("APLAT"), latarm=v("APLATARM"), apmsg=v("APMSG"))
    cap = wait(lambda: v("APLAT") == "GPS", 240)
    step("B2 NAV capture", captured=cap)
    if not cap:
        write("HEADBUG", "%.0f" % hdg0)
    time.sleep(20)

    # --- Case C: VS to ALT capture -------------------------------------
    alt = v("ALT", float)
    tgt = int(round(alt / 100.0) * 100 + 500)
    write("ALTSEL", tgt)
    write("VSSEL", 500)
    time.sleep(4)
    step("C0 targets", altsel=v("ALTSEL"), vssel=v("VSSEL"))
    seq = v("APCMDSEQ", int)
    press("VS")
    vs_on = wait(lambda: v("APVERT") == "VS", 10)
    step("C1 VS pressed", seq_moved=v("APCMDSEQ", int) != seq, vs_active=vs_on,
         vert=v("APVERT"), vertarm=v("APVERTARM"), apmsg=v("APMSG"))
    time.sleep(8)
    step("C2 climbing", vs=v("VS"), vssel=v("VSSEL"), vertarm=v("APVERTARM"))
    cap = wait(lambda: v("APVERT") == "ALT" and abs((v("ALT", float) or 0) - tgt) < 150, 240)
    step("C3 ALT capture", captured=cap, alt=v("ALT"), target=tgt)
    time.sleep(20)
    step("done")


try:
    main()
except Exception as exc:
    step("error", error=repr(exc))
finally:
    open(os.path.join(D, "SEQ_DONE"), "w").close()
    while not stopped():
        time.sleep(1)
