#!/usr/bin/env python3
"""AER-7760 (NAVR2) bench run: the one NAV page, both radios, against X-Plane
as the NAV receiver (fix-gateway's NAVR1 adapter).

    FGW_SRC=~/src/fix-gateway/src python3 navr2.py <dir> <x-plane host>

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py).  The Tessera panel shows the NAV page (session.sh cut the rail
to it); its keys are pressed with the firmware's own AD_PRESS, written to
/dev/tessera from a second writer.  The knob is the Knobster's keys on the bus,
ENC3 (inner) and ENC4 (outer ring), written over netfix as the knobster plugin
writes them.  pyEfis shows its RADIO screen, which session.sh replaced with two
nav_radio instruments (TSBTN135, a bench-only binding session.sh adds and
removes).

For each radio, in its own row: STANDBY gives the knob to it (TSBTN164 or
165), an inner and an outer detent tune it, FLIP-FLOP swaps it, and a tune
written straight into X-Plane (a DREF to the active dataref, not through the
gateway) shows on the bus and on the page, with the station's ident.  Then
NAV1 is tuned in the sim to a channel with no station on the route, and IDENT
must go blank, not dashes.  The other radio must not move.  X-Plane's own NAV
datarefs are read over RREF on this script's socket into truth.jsonl.

At each case the shipped page is drawn from the bus by the branch's own Page
code (layouts/<case>.json, for the firmware's renderer), and a frame of the
glass goes to frames/.  Every change of the keys below goes to bus.jsonl, each
case to steps.jsonl.  Stops on <dir>/STOP.

DRY=1: no X-Plane needed; checks the panel is on the NAV page, that NAV1
STANDBY pulses TSBTN164 and FLIP-FLOP writes NAVCMD1, then stops.
"""
import json, os, socket, struct, subprocess, sys, threading, time

D = sys.argv[1]
XP = sys.argv[2]
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page  # noqa: E402

GW = ("127.0.0.1", 3490)
XP_PORT = 49000
TRUTH_PORT = int(os.environ.get("TRUTH_PORT", "49024"))
PAGE = os.path.expanduser("~/makerplane/fixgw/config/tessera/nav.yaml")
ROW = 6                               # keys per row: radio 2 is radio 1's key + 6
ACTIVE, FLIP_FLOP, STANDBY, IDENT = 1, 2, 3, 4   # radio 1's key ids
A = "sim/cockpit2/radios/actuators/"
DREFS = [A + "nav%d_%s_hz" % (n, d) for n in (1, 2) for d in ("frequency", "standby_frequency")]
KEYS = ["NAV%d%s" % (n, k) for n in (1, 2) for k in (
    "FREQ", "STDFREQ", "ID", "STDFREQSET")] + ["NAVCMD1", "NAVCMD2",
    "TSBTN164", "TSBTN165", "TSBTN135", "ENC3", "ENC4"]
STATIONS = {1: (113800, "GVO"), 2: (114900, "RZS")}   # on the route (NAVR3 run)
NO_STATION = 108050                   # a VOR channel with no station on V27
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
        return {k: list(state.get(k, (None, ""))[:2]) for k in KEYS}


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
        line = line.rstrip("\r\n")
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
    # X-Plane's NAV datarefs are in 10 kHz (11380 is 113.80 MHz).
    with lock:
        x = truth.get(A + "nav%d_%s_hz" % (n, which))
    return None if x is None else int(round(x[0])) * 10


def ident(n):
    """NAVnID's (value, bad) as the bus has it."""
    with lock:
        x = state.get("NAV%dID" % n)
    if x is None:
        return None, None
    return x[0], (x[1] + "00000")[2:3] == "1"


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
    value = x[0]
    if not key.endswith("ID"):
        try:
            value = float(x[0])
        except ValueError:
            pass
    return (value, flags[0] == "1", flags[1] == "1", flags[2] == "1", flags[3] == "1", False)


def frame(name):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-video_size", "1920x1080", "-i", ":0", "-frames:v", "1",
                    os.path.join(D, "frames", name + ".png")],
                   env=dict(os.environ, DISPLAY=":0"), timeout=20)


def tiles():
    """The page's shown (text, colour) per key, drawn from the bus by the Page code."""
    return {b.get("id"): ((b.get("gauge") or {}).get("t"), b.get("color"))
            for b in page.buttons(read)}


def text(key_id):
    return tiles()[key_id][0]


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


def inner_step(k, n):
    # 50 kHz, wrapping inside the MHz (113.95 up is 113.00).
    mhz, off = divmod(k, 1000)
    return mhz * 1000 + (off + n * 50) % 1000


def outer_step(k, n):
    # 1 MHz, wrapping inside 108-117 (117 up is 108).
    mhz, off = divmod(k, 1000)
    return (108 + (mhz - 108 + n) % 10) * 1000 + off


def dref(name, value):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(struct.pack("<4sxf500s", b"DREF", float(value), name.encode()), (XP, XP_PORT))
    s.close()
    step("sim dref", dataref=name, value=value)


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


def mhz(k):
    return "%.2f" % (k / 1000)


def radio(n):
    """One radio's row: focus, knob, swap, a tune made in the sim, its ident."""
    o = 3 - n
    off = (n - 1) * ROW
    act_id, ff, sb, idt = ACTIVE + off, FLIP_FLOP + off, STANDBY + off, IDENT + off
    act_k, std_k = "NAV%dFREQ" % n, "NAV%dSTDFREQ" % n
    other = lambda: (khz("NAV%dFREQ" % o), khz("NAV%dSTDFREQ" % o))
    other0 = other()
    focus = "TSBTN16%d" % (3 + n)

    # A: a tap on NAVn STANDBY pulses TSBTN164/165 and gives pyEfis's knob to it.
    t0 = time.time()
    press(sb, "NAV%d STANDBY" % n)
    seen = wait(lambda: state.get(focus, (None, "", 0))[2] > t0, 2)
    check("A%d standby focus" % n, seen, pulsed=focus)
    time.sleep(1)

    # B1: one inner detent tunes that radio's standby one 50 kHz channel.
    std0 = khz(std_k)
    want = inner_step(std0, 1)
    write("ENC3", 1)
    ok = wait(lambda: khz(std_k) == want and xp_khz(n, "standby_frequency") == want, 3)
    check("B%d1 inner detent" % n, ok and text(sb) == mhz(want) and other() == other0,
          before=std0, want=want, got=khz(std_k),
          xplane=xp_khz(n, "standby_frequency"), tile=text(sb), other=other())
    time.sleep(1.5)

    # B2: one outer detent steps a MHz.
    got = khz(std_k)
    want = outer_step(got, 1)
    write("ENC4", 1)
    ok = wait(lambda: khz(std_k) == want and xp_khz(n, "standby_frequency") == want, 3)
    check("B%d2 outer detent" % n, ok and text(sb) == mhz(want) and other() == other0,
          before=got, want=want, got=khz(std_k),
          xplane=xp_khz(n, "standby_frequency"), tile=text(sb), other=other())
    time.sleep(1.5)

    # D: FLIP-FLOP on the panel asks this radio to swap, and the radio does.
    act, std = khz(act_k), khz(std_k)
    press(ff, "FLIP-FLOP %d" % n)
    ok = wait(lambda: khz(act_k) == std and khz(std_k) == act
              and xp_khz(n, "frequency") == std, 4)
    with lock:
        cmd = state.get("NAVCMD%d" % n, (None,))[0]
    check("D%d flip-flop" % n, ok and text(act_id) == mhz(std)
          and text(sb) == mhz(act) and other() == other0,
          before={"act": act, "std": std},
          after={"act": khz(act_k), "std": khz(std_k)},
          xplane_act=xp_khz(n, "frequency"), command=cmd,
          tiles={"act": text(act_id), "std": text(sb)}, other=other())
    time.sleep(1.5)

    # S: a tune made in the sim: X-Plane's active set straight by DREF to a
    # station on the route; the page follows, and shows its decoded ident.
    want, name = STATIONS[n]
    if khz(act_k) == want:  # already there: go off it first, so the tune shows
        dref(A + "nav%d_frequency_hz" % n, NO_STATION // 10)
        wait(lambda: khz(act_k) == NO_STATION, 4)
    dref(A + "nav%d_frequency_hz" % n, want // 10)
    t0 = time.time()
    ok = wait(lambda: khz(act_k) == want, 4)
    dt = time.time() - t0
    check("S%d sim tune follows" % n, ok and text(act_id) == mhz(want) and other() == other0,
          want=want, got=khz(act_k), seconds=round(dt, 3),
          xplane=xp_khz(n, "frequency"), tile=text(act_id), other=other())

    # I: the station's decoded ident on the bus, fresh, and on the page.
    t0 = time.time()
    ok = wait(lambda: ident(n) == (name, False) and fresh("NAV%dID" % n), 15)
    check("I%d ident" % n, ok and tiles()[idt] == (name, "#FFFFFF"),
          want=name, got=ident(n), seconds=round(time.time() - t0, 3),
          tile=tiles()[idt])
    time.sleep(1.5)


def no_station():
    """N1: NAV1 tuned in the sim to a channel with no station on the route.
    X-Plane writes NAV1ID empty and bad; IDENT is blank, not dashes."""
    dref(A + "nav1_frequency_hz", NO_STATION // 10)
    ok = wait(lambda: khz("NAV1FREQ") == NO_STATION, 4)
    got = wait(lambda: ident(1) == ("", True), 15)
    idt = tiles()[IDENT]
    if ok and not got and ident(1)[0]:
        # X-Plane received a station there after all: say so, not FAIL.
        step("N1 no station: X-Plane received %r on %s; case not run" %
             (ident(1)[0], mhz(NO_STATION)), "INCONCLUSIVE", tile=idt)
        frame("N1")
        return
    check("N1 no station, ident blank", ok and got and idt == ("", "#FFFFFF"),
          freq=khz("NAV1FREQ"), ident=ident(1), tile=idt)


def main():
    global port, w
    threading.Thread(target=logger, daemon=True).start()
    if not DRY:
        threading.Thread(target=truth_reader, daemon=True).start()
    step("start", fgw=open(os.path.join(D, "FGW_SHA")).read().strip()
         if os.path.exists(os.path.join(D, "FGW_SHA")) else None)
    w = socket.create_connection(GW, 5)
    if not DRY:
        keys = ["NAV1FREQ", "NAV1STDFREQ", "NAV2FREQ", "NAV2STDFREQ"]
        if not wait(lambda: all(fresh(k) for k in keys), 900, 1.0):
            return step("abort: X-Plane never reported NAV1 and NAV2", "FAIL")
        step("X-Plane reports both radios; settling 20 s")
        time.sleep(20)
    tess = status_page()
    ok = tess.get("Page") == "NAV" and bool(tess.get("Connected"))
    pulse("TSBTN135")  # pyEfis's RADIO screen, the two nav_radio instruments
    time.sleep(2)
    check("00 panel on the NAV page", ok, page=tess.get("Page"),
          connected=tess.get("Connected"), tiles=tiles())
    if not ok:
        return step("abort: the panel is not connected on the NAV page")
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    if DRY:
        t0 = time.time()
        press(STANDBY, "NAV1 STANDBY")
        seen = wait(lambda: state.get("TSBTN164", (None, "", 0))[2] > t0, 2)
        check("dryA1 standby focus", seen, pulsed="TSBTN164")
        t0 = time.time()
        press(FLIP_FLOP, "FLIP-FLOP 1")
        seen = wait(lambda: state.get("NAVCMD1", (None, "", 0))[2] > t0, 2)
        with lock:
            cmd = state.get("NAVCMD1", (None,))[0]
        check("dryD1 flip-flop writes NAVCMD1", seen and str(cmd).endswith(" SWAP"),
              command=cmd)
        return step("dry run: done", passed=results.count("PASS"), failed=results.count("FAIL"))
    for n in (1, 2):
        radio(n)
    no_station()
    step("done", passed=results.count("PASS"), failed=results.count("FAIL"),
         inconclusive=results.count("INCONCLUSIVE"))


try:
    main()
except Exception as exc:
    step("error", "FAIL", error=repr(exc))
finally:
    open(os.path.join(D, "SEQ_DONE"), "w").close()
    while not stopped():
        time.sleep(1)
