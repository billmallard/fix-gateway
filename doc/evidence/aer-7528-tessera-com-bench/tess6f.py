#!/usr/bin/env python3
"""AER-7528 (TESS6f) bench run: the one COM page, both radios, against X-Plane
as the radio.

    FGW_SRC=~/src/fix-gateway/src python3 tess6f.py <dir> <x-plane host>

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py).  The Tessera panel shows the COM page (session.sh cut the rail
to it); its keys are pressed with the firmware's own AD_PRESS, written to
/dev/tessera from a second writer.  The knob is the Knobster's keys on the bus,
ENC3 (inner) and ENC4 (outer ring), written over netfix as the knobster plugin
writes them.  pyEfis shows its RADIO screen, which carries both radios
(TSBTN135, a bench-only binding session.sh adds and removes).

For each radio, in its own row: STANDBY gives the knob to it, an inner and an
outer detent tune it, FLIP-FLOP swaps it, and a tune written straight into
X-Plane (a DREF to the standby dataref, not through the gateway) shows on the
bus and on the page.  The other radio must not move.  X-Plane's own COM
datarefs are read over RREF on this script's socket into truth.jsonl.

At each case the shipped page is drawn from the bus by the branch's own Page
code (layouts/<case>.json, for the firmware's renderer), and a frame of the
glass goes to frames/.  Every change of the keys below goes to bus.jsonl, each
case to steps.jsonl.  Stops on <dir>/STOP.
"""
import json, os, socket, struct, subprocess, sys, threading, time

D = sys.argv[1]
XP = sys.argv[2]
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page  # noqa: E402

GW = ("127.0.0.1", 3490)
XP_PORT = 49000
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49023"))
PAGE = os.path.expanduser("~/makerplane/fixgw/config/tessera/com.yaml")
ROW = 6                               # keys per row: radio 2 is radio 1's key + 6
FLIP_FLOP, STANDBY = 2, 3             # radio 1's key ids
A = "sim/cockpit2/radios/actuators/"
DREFS = [A + "com%d_%s_hz_833" % (n, d) for n in (1, 2) for d in ("frequency", "standby_frequency")]
KEYS = ["COM%s%d" % (k, n) for n in (1, 2) for k in ("RXVOL", "SQUELCH",
    "ACTFREQ", "STDFREQ", "STDFREQSET", "CMD")] + ["TSBTN151", "TSBTN152", "ENC3", "ENC4"]
DRY = bool(os.environ.get("DRY"))

page = Page.load(PAGE)
state, truth, lock = {}, {}, threading.Lock()
for sub in ("frames", "layouts"):
    os.makedirs(os.path.join(D, sub), exist_ok=True)
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")
truthf = open(os.path.join(D, "truth.jsonl"), "a")
results = []


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def snap():
    with lock:
        return {k: state.get(k, (None,))[0] for k in KEYS}


def step(msg, verdict=None, **kw):
    row = {"t": round(time.time(), 3), "step": msg, **kw, "bus": snap()}
    if verdict:
        row["verdict"] = verdict
        results.append(verdict)
    stepf.write(json.dumps(row) + "\n"); stepf.flush()
    print(row["t"], msg, verdict or "", kw, flush=True)


def logger():
    while not stopped():
        try:
            _log_once()
        except Exception as exc:
            step("logger error, reconnecting", error=repr(exc))
            time.sleep(1)


def _log_once():
    s = socket.create_connection(GW, 5)
    s.settimeout(None)
    f = s.makefile("rb")
    for k in KEYS:
        s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
    while True:
        line = f.readline().decode(errors="replace")
        if not line:
            raise ConnectionError("netfix closed the connection")
        line = line.strip()
        body = line[2:] if line.startswith("@r") else line
        if not line or (line.startswith("@") and not line.startswith("@r")):
            continue
        parts = body.split(";")
        if len(parts) < 2 or parts[0] not in KEYS:
            continue
        t = time.time()
        flags = parts[2] if len(parts) > 2 else ""
        with lock:
            state[parts[0]] = (parts[1], flags, t)
        busf.write(json.dumps({"t": round(t, 3), "k": parts[0], "v": parts[1], "f": flags}) + "\n")
        busf.flush()


def truth_reader():
    tsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tsock.bind(("0.0.0.0", TRUTH_PORT))
    tsock.settimeout(0.5)
    last = 0
    while not stopped():
        if time.time() - last > 5:
            for i, d in enumerate(DREFS):
                tsock.sendto(struct.pack("<4sxii400s", b"RREF", 10, i + 1, d.encode()), (XP, XP_PORT))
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
    for i, d in enumerate(DREFS):  # unsubscribe
        tsock.sendto(struct.pack("<4sxii400s", b"RREF", 0, i + 1, d.encode()), (XP, XP_PORT))


w = None


def write(key, value):
    w.sendall(("@w%s;%s\n" % (key, value)).encode())


def pulse(key):
    write(key, "True"); time.sleep(0.02); write(key, "False")


def khz(key):
    with lock:
        x = state.get(key)
    try:
        return None if x is None else int(round(float(x[0]) * 1000))
    except ValueError:
        return None


def xp_khz(n, which):
    with lock:
        x = truth.get(A + "com%d_%s_hz_833" % (n, which))
    return None if x is None else int(round(x[0]))


def fresh(key):
    with lock:
        x = state.get(key)
    return x is not None and x[1][1:2] != "1" and x[1][3:4] != "1"


def wait(cond, timeout, every=0.05):
    end = time.time() + timeout
    while time.time() < end and not stopped():
        if cond():
            return True
        time.sleep(every)
    return cond()


def read(key):
    """The page's read callback, from the logged bus: (value, annun, old, bad,
    fail, secfail), the way the plugin reads the database."""
    with lock:
        x = state.get(key)
    if x is None:
        return (0.0, False, True, False, False, False)
    flags = (x[1] + "00000")[:5]
    try:
        value = float(x[0])
    except ValueError:
        value = x[0]
    return (value, flags[0] == "1", flags[1] == "1", flags[2] == "1", flags[3] == "1", False)


def frame(name):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-video_size", "1920x1080", "-i", ":0", "-frames:v", "1",
                    os.path.join(D, "frames", name + ".png")],
                   env=dict(os.environ, DISPLAY=":0"), timeout=20)


def tiles():
    """The page's shown text per key, drawn from the bus by the Page code."""
    return {b.get("id"): (b.get("gauge") or {}).get("t") for b in page.buttons(read)}


def check(name, ok, **kw):
    time.sleep(0.5)  # the plugin's push and the panel's answer
    with open(os.path.join(D, "layouts", name.split()[0] + ".json"), "w") as f:
        f.write(protocol.layout_payload(page.buttons(read)))
    step(name, "PASS" if ok else "FAIL", **kw)
    frame(name.split()[0])
    return ok


port = None


def press(key_id, what):
    os.write(port, ("AD_PRESS %d\n" % key_id).encode())
    step("press", key=what, key_id=key_id)


def detent(key, n=1):
    write(key, n)


def inner_step(k, n, spacing=25):
    mhz, off = divmod(k, 1000)
    return mhz * 1000 + (off + n * spacing) % 1000


def outer_step(k, n):
    mhz, off = divmod(k, 1000)
    return (118 + (mhz - 118 + n) % 19) * 1000 + off


def dref(name, value):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(struct.pack("<4sxf500s", b"DREF", float(value), name.encode()), (XP, XP_PORT))
    s.close()


def status_page():
    s = socket.create_connection(GW, 5)
    f = s.makefile("rb")
    s.sendall(b"@xstatus\n")
    r = ""
    while not r.startswith("@xstatus"):
        r = f.readline().decode(errors="replace").strip()
    s.close()
    try:
        return json.loads(r[len("@xstatus;"):]).get("Connection: tessera", {})
    except ValueError:
        return {}


def radio(n):
    """One radio's row: focus, knob, swap, a tune made in the sim."""
    o = 3 - n
    ff, sb = FLIP_FLOP + (n - 1) * ROW, STANDBY + (n - 1) * ROW
    act_k, std_k = "COMACTFREQ%d" % n, "COMSTDFREQ%d" % n
    other = lambda: (khz("COMACTFREQ%d" % o), khz("COMSTDFREQ%d" % o))
    other0 = other()

    # A: a tap on COMn STANDBY pulses TSBTNn and gives pyEfis's knob to it.
    t0 = time.time()
    press(sb, "COM%d STANDBY" % n)
    seen = wait(lambda: state.get("TSBTN15%d" % n, (None, "", 0))[2] > t0, 2)
    check("A%d standby focus" % n, seen, pulsed="TSBTN15%d" % n)
    time.sleep(1)

    # B1: one inner detent tunes that radio's standby one channel.
    # One channel up inside the MHz: 25 kHz, or the next 8.33 channel if the
    # radio's standby sits on one.
    std0 = khz(std_k)
    one_up = lambda k: k is not None and k // 1000 == std0 // 1000 and 0 < k - std0 <= 25 \
        or k == inner_step(std0, 1)
    detent("ENC3")
    ok = wait(lambda: one_up(khz(std_k)) and xp_khz(n, "standby_frequency") == khz(std_k), 3)
    got = khz(std_k)
    check("B%d1 inner detent" % n, ok and tiles()[sb] == "%.3f" % (got / 1000)
          and other() == other0, before=std0, got=got,
          xplane=xp_khz(n, "standby_frequency"), tile=tiles()[sb], other=other())
    time.sleep(1.5)

    # B2: one outer detent steps a MHz.
    want = outer_step(got, 1)
    detent("ENC4")
    ok = wait(lambda: khz(std_k) == want and xp_khz(n, "standby_frequency") == want, 3)
    check("B%d2 outer detent" % n, ok and tiles()[sb] == "%.3f" % (want / 1000)
          and other() == other0, want=want, got=khz(std_k),
          xplane=xp_khz(n, "standby_frequency"), tile=tiles()[sb], other=other())
    time.sleep(1.5)

    # D: FLIP-FLOP on the panel asks this radio to swap, and the radio does.
    act, std = khz(act_k), khz(std_k)
    press(ff, "FLIP-FLOP %d" % n)
    ok = wait(lambda: khz(act_k) == std and khz(std_k) == act
              and xp_khz(n, "frequency") == std, 4)
    with lock:
        cmd = state.get("COMCMD%d" % n, (None,))[0]
    check("D%d flip-flop" % n, ok and tiles()[ff - 1] == "%.3f" % (std / 1000)
          and tiles()[sb] == "%.3f" % (act / 1000) and other() == other0,
          before={"act": act, "std": std},
          after={"act": khz(act_k), "std": khz(std_k)},
          xplane_act=xp_khz(n, "frequency"), command=cmd,
          tiles={"act": tiles()[ff - 1], "std": tiles()[sb]}, other=other())
    time.sleep(1.5)

    # S: a tune made in the sim: X-Plane's standby set straight by DREF.
    want = 119800 if khz(std_k) != 119800 else 120700
    dref(A + "com%d_standby_frequency_hz_833" % n, want)
    t0 = time.time()
    ok = wait(lambda: khz(std_k) == want, 4)
    dt = time.time() - t0
    check("S%d sim tune follows" % n, ok and tiles()[sb] == "%.3f" % (want / 1000)
          and other() == other0, want=want, got=khz(std_k), seconds=round(dt, 3),
          xplane=xp_khz(n, "standby_frequency"), tile=tiles()[sb], other=other())
    time.sleep(1.5)


def main():
    global port, w
    threading.Thread(target=logger, daemon=True).start()
    threading.Thread(target=truth_reader, daemon=True).start()
    step("start", fgw=open(os.path.join(D, "FGW_SHA")).read().strip()
         if os.path.exists(os.path.join(D, "FGW_SHA")) else None)
    keys = ["COMACTFREQ1", "COMSTDFREQ1", "COMACTFREQ2", "COMSTDFREQ2"]
    if not wait(lambda: all(fresh(k) for k in keys), 900, 1.0):
        return step("abort: X-Plane never reported COM1 and COM2", "FAIL")
    step("X-Plane reports both radios; settling 20 s")
    time.sleep(2 if DRY else 20)
    w = socket.create_connection(GW, 5)
    tess = status_page()
    ok = tess.get("Page") == "COM" and bool(tess.get("Connected"))
    pulse("TSBTN135")  # pyEfis's RADIO screen, which has both radios
    time.sleep(2)
    check("00 panel on the COM page", ok, page=tess.get("Page"),
          connected=tess.get("Connected"), tiles=tiles())
    if not ok:
        return step("abort: the panel is not connected on the COM page")
    if DRY:
        return step("dry run: stop before any press or knob")
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    for n in (1, 2):
        radio(n)
    step("done", passed=results.count("PASS"), failed=results.count("FAIL"))


try:
    main()
except Exception as exc:
    step("error", "FAIL", error=repr(exc))
finally:
    open(os.path.join(D, "SEQ_DONE"), "w").close()
    while not stopped():
        time.sleep(1)
