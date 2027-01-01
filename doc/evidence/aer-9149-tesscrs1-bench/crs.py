#!/usr/bin/env python3
"""AER-9149 (TESSCRS1) bench run: the course of each NAV radio from the
Tessera NAV page.

    FGW_SRC=~/src/fix-gateway/src python3 crs.py <dir>

Runs on the Beelink (session.sh start).  The Tessera panel shows the NAV page
alone (session.sh cut the rail to it).  Its keys are pressed with the
firmware's own AD_PRESS, written to /dev/tessera from a second writer.  The
knob is the Knobster's keys on the bus, ENC3 (inner) and ENC4 (outer ring),
written over netfix as the knobster plugin writes them.  pyEfis runs the
bench's own screens: its PFD carries both nav_radio instruments on a tab, and
the focus action brings that tab forward.

For each radio, in its own row: NAVn CRS (key 5 or 11) pulses TSBTN169 or
TSBTN170; then one inner detent must step that radio's NAVnCRS by 1 degree,
and one outer detent by 10.  The other radio's course must not move.  At each
case the page is drawn from the bus by the branch's own Page code
(layouts/<case>.json, for the firmware's renderer) and must show the bus
course as pyEfis reads it (north 360), and a frame of the glass goes to
frames/.  Every change of the keys below goes to bus.jsonl, each case to
steps.jsonl.  Stops on <dir>/STOP.
"""
import json, os, socket, subprocess, sys, threading, time

D = sys.argv[1]
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page, heading_digits  # noqa: E402

GW = ("127.0.0.1", 3490)
PAGE = os.path.expanduser("~/makerplane/fixgw/config/tessera/nav.yaml")
ROW = 6        # keys per row: radio 2 is radio 1's key + 6
CRS = 5        # radio 1's CRS key
KEYS = ["NAV1CRS", "NAV2CRS", "COURSE", "NAVSRC", "TSBTN169", "TSBTN170",
        "ENC3", "ENC4"]

page = Page.load(PAGE)
state, lock = {}, threading.Lock()
for sub in ("frames", "layouts"):
    os.makedirs(os.path.join(D, sub), exist_ok=True)
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")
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


w = None
port = None


def write(key, value):
    w.sendall(("@w%s;%s\n" % (key, value)).encode())


def deg(key):
    with lock:
        x = state.get(key)
    try:
        return None if x is None else float(x[0])
    except ValueError:
        return None


def seen_since(key, t0):
    with lock:
        return state.get(key, (None, "", 0))[2] > t0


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


def tile_text(key_id):
    for b in page.buttons(read):
        if b.get("id") == key_id:
            return (b.get("gauge") or {}).get("t")


def frame(name):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-video_size", "1920x1080", "-i", ":0", "-frames:v", "1",
                    os.path.join(D, "frames", name + ".png")],
                   env=dict(os.environ, DISPLAY=":0"), timeout=20)


def check(name, ok, **kw):
    time.sleep(0.5)  # the plugin's push and the panel's answer
    with open(os.path.join(D, "layouts", name.split()[0] + ".json"), "w") as f:
        f.write(protocol.layout_payload(page.buttons(read)))
    step(name, "PASS" if ok else "FAIL", **kw)
    frame(name.split()[0])
    return ok


def press(key_id, what):
    os.write(port, ("AD_PRESS %d\n" % key_id).encode())
    step("press", key=what, key_id=key_id)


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


def turn(key, crs, want):
    """One detent on ENC3 or ENC4; the course must reach `want`."""
    write(key, 1)
    return wait(lambda: deg(crs) is not None and round(deg(crs)) % 360 == want, 3)


def radio(n):
    """One radio's row: CRS takes the knob, an inner and an outer detent."""
    crs, other = "NAV%dCRS" % n, "NAV%dCRS" % (3 - n)
    key_id = CRS + (n - 1) * ROW
    focus = "TSBTN%d" % (168 + n)
    other0 = deg(other)
    c0 = int(round(deg(crs) or 0)) % 360

    t0 = time.time()
    press(key_id, "NAV%d CRS" % n)
    pulsed = wait(lambda: seen_since(focus, t0), 2)
    time.sleep(1.0)  # pyEfis brings the radio's tab forward
    check("A%d crs focus" % n, pulsed, pulsed=focus, course=deg(crs),
          tile=tile_text(key_id))

    want = (c0 + 1) % 360
    ok = turn("ENC3", crs, want)
    shown = tile_text(key_id)
    check("B%d1 inner detent +1" % n,
          ok and shown == heading_digits(want) and deg(other) == other0,
          course=deg(crs), want=want, tile=shown, other=deg(other))

    want = (want + 10) % 360
    ok = turn("ENC4", crs, want)
    shown = tile_text(key_id)
    check("B%d2 outer detent +10" % n,
          ok and shown == heading_digits(want) and deg(other) == other0,
          course=deg(crs), want=want, tile=shown, other=deg(other))


def main():
    global port, w
    threading.Thread(target=logger, daemon=True).start()
    step("start", fgw=open(os.path.join(D, "FGW_SHA")).read().strip()
         if os.path.exists(os.path.join(D, "FGW_SHA")) else None)
    w = socket.create_connection(GW, 5)
    wait(lambda: deg("NAV1CRS") is not None and deg("NAV2CRS") is not None, 10)
    tess = status_page()
    ok = tess.get("Page") == "NAV" and bool(tess.get("Connected"))
    check("00 panel on the NAV page", ok, page=tess.get("Page"),
          connected=tess.get("Connected"),
          tiles={k: tile_text(k) for k in (CRS, CRS + ROW)})
    if not ok:
        return step("abort: the panel is not connected on the NAV page")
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
