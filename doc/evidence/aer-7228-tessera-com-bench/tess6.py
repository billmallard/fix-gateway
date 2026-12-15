#!/usr/bin/env python3
"""AER-7228 (TESS6) bench run: the COM1 page and the standby knob against
X-Plane as the radio.

Runs on the Beelink inside one sim-bench session (session.sh start, from
sim_follow.py).  The Tessera panel shows the COM1 page (session.sh cut the
rail to it); its keys are pressed with the firmware's own AD_PRESS, written to
/dev/tessera from a second writer.  The knob is the Knobster's keys on the bus,
ENC3 (inner), ENC4 (outer ring) and BTN3 (push), written over netfix as the
knobster plugin writes them.  pyEfis shows its RADIO screen (TSBTN135, a
bench-only binding session.sh adds and removes).

Every change of the keys below goes to bus.jsonl, each step to steps.jsonl,
and a frame of the glass to frames/ at each check.  Stops on <dir>/STOP.
"""
import json, os, socket, subprocess, sys, threading, time

D = sys.argv[1]
KEYS = ("COMACTFREQ1 COMSTDFREQ1 COMACTNAME1 COMSTDNAME1 COMSTDFREQSET1 "
        "COMACTFREQSET1 COMACTNAMESET1 COMCMD1 TSBTN151 ENC3 ENC4 BTN3").split()
FLIP_FLOP, STANDBY = 3, 4            # the COM1 page's key ids
DRY = bool(os.environ.get("DRY"))
state, lock = {}, threading.Lock()
os.makedirs(os.path.join(D, "frames"), exist_ok=True)
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def snap():
    with lock:
        return {k: state.get(k, (None,))[0] for k in KEYS}


def step(msg, **kw):
    row = {"t": round(time.time(), 3), "step": msg, **kw, "bus": snap()}
    stepf.write(json.dumps(row) + "\n"); stepf.flush()
    print(row["t"], msg, kw, flush=True)


def stopped():
    return os.path.exists(os.path.join(D, "STOP"))


def logger():
    # Block on reads and reconnect on any error: a quiet bus before X-Plane's
    # first reply must not kill the logger (AER-7033 run 1).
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
        body = line[2:] if line.startswith("@r") else line
        if not line or (line.startswith("@") and not line.startswith("@r")):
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


w = socket.create_connection(("127.0.0.1", 3490), 5)


def write(key, value):
    w.sendall(("@w%s;%s\n" % (key, value)).encode())


def pulse(key):
    write(key, "True"); time.sleep(0.02); write(key, "False")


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


def wait(cond, timeout, every=0.05):
    end = time.time() + timeout
    while time.time() < end and not stopped():
        if cond():
            return True
        time.sleep(every)
    return cond()


def khz(key):
    x = v(key, float)
    return None if x is None else int(round(x * 1000))


def frame(name):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-video_size", "1920x1080", "-i", ":0", "-frames:v", "1",
                    os.path.join(D, "frames", name + ".png")],
                   env=dict(os.environ, DISPLAY=":0"), timeout=20)


port = None


def press(key_id, what):
    os.write(port, ("AD_PRESS %d\n" % key_id).encode())
    step("press", key=what, key_id=key_id)


def detents(key, n, gap):
    for _ in range(abs(n)):
        write(key, 1 if n > 0 else -1)
        time.sleep(gap)


def inner_step(khz_value, n, spacing=25):
    """khz_value stepped n channels, wrapping inside the MHz (25 kHz)."""
    mhz, off = divmod(khz_value, 1000)
    return mhz * 1000 + (off + n * spacing) % 1000


def outer_step(khz_value, n):
    mhz, off = divmod(khz_value, 1000)
    return (118 + (mhz - 118 + n) % 19) * 1000 + off


def status_page():
    s = socket.create_connection(("127.0.0.1", 3490), 5)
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


def check(name, ok, **kw):
    step(("PASS " if ok else "FAIL ") + name, ok=bool(ok), **kw)
    frame(name.split()[0])
    return ok


def main():
    global port
    threading.Thread(target=logger, daemon=True).start()
    step("start")
    ok = wait(lambda: fresh("COMACTFREQ1") and fresh("COMSTDFREQ1"), 900, 1.0)
    if not ok:
        return step("abort: X-Plane never reported COM1")
    step("X-Plane reports COM1; settling 20 s")
    time.sleep(2 if DRY else 20)
    tess = status_page()
    step("panel status", page=tess.get("Page"), connected=tess.get("Connected"))
    if tess.get("Page") != "COM1" or not tess.get("Connected"):
        return step("abort: the panel is not connected on the COM1 page")
    pulse("TSBTN135")                  # pyEfis's RADIO screen
    time.sleep(2)
    frame("00_start")
    if DRY:
        return step("dry run: stop before any press or knob")
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    act0, std0 = khz("COMACTFREQ1"), khz("COMSTDFREQ1")
    step("start frequencies", act=act0, std=std0)

    # A: a tap on STANDBY gives the knob to the standby frequency.
    press(STANDBY, "STANDBY")
    wait(lambda: v("TSBTN151") is not None, 2)
    time.sleep(1)
    # B: one inner detent tunes standby live, one channel.
    want = inner_step(std0, 1)
    detents("ENC3", 1, 0.0)
    check("B1 inner detent", wait(lambda: khz("COMSTDFREQ1") == want, 3),
          want=want, got=khz("COMSTDFREQ1"))
    time.sleep(1.5)
    # B2: one outer detent steps a MHz.
    want = outer_step(want, 1)
    detents("ENC4", 1, 0.0)
    check("B2 outer detent", wait(lambda: khz("COMSTDFREQ1") == want, 3),
          want=want, got=khz("COMSTDFREQ1"))
    time.sleep(1.5)
    # C: a fast spin, 30 detents in 0.3 s, lands exactly 30 channels on.
    base = khz("COMSTDFREQ1")
    want = inner_step(base, 30)
    t0 = time.time()
    detents("ENC3", 30, 0.01)
    spin_s = time.time() - t0
    landed = wait(lambda: khz("COMSTDFREQ1") == want, 4)
    sets = [json.loads(l) for l in open(os.path.join(D, "bus.jsonl"))
            if '"COMSTDFREQSET1"' in l]
    sets = [s for s in sets if s["t"] >= t0]
    check("C fast spin", landed, base=base, want=want, got=khz("COMSTDFREQ1"),
          spin_s=round(spin_s, 3), requests=len(sets),
          last_request=sets[-1]["v"] if sets else None)
    time.sleep(1.5)
    # D: FLIP-FLOP on the Tessera page swaps, and the radio reports it.
    act, std = khz("COMACTFREQ1"), khz("COMSTDFREQ1")
    press(FLIP_FLOP, "FLIP-FLOP")
    check("D flip-flop from the panel",
          wait(lambda: khz("COMACTFREQ1") == std and khz("COMSTDFREQ1") == act, 4),
          before={"act": act, "std": std},
          after={"act": khz("COMACTFREQ1"), "std": khz("COMSTDFREQ1")},
          command=v("COMCMD1"))
    time.sleep(1.5)
    # E: the knob's push swaps back.
    act, std = khz("COMACTFREQ1"), khz("COMSTDFREQ1")
    pulse("BTN3")
    check("E knob push swaps",
          wait(lambda: khz("COMACTFREQ1") == std and khz("COMSTDFREQ1") == act, 4),
          before={"act": act, "std": std},
          after={"act": khz("COMACTFREQ1"), "std": khz("COMSTDFREQ1")},
          command=v("COMCMD1"))
    time.sleep(1.5)
    # F: two quick FLIP-FLOPs are two swaps: back where it was.
    act, std = khz("COMACTFREQ1"), khz("COMSTDFREQ1")
    press(FLIP_FLOP, "FLIP-FLOP")
    time.sleep(0.15)
    press(FLIP_FLOP, "FLIP-FLOP")
    time.sleep(3)
    check("F two flip-flops", khz("COMACTFREQ1") == act and khz("COMSTDFREQ1") == std,
          act=khz("COMACTFREQ1"), std=khz("COMSTDFREQ1"), command=v("COMCMD1"))
    # G: an out-of-band request is refused: the radio keeps its frequency.
    std = khz("COMSTDFREQ1")
    write("COMSTDFREQSET1", 12050)
    time.sleep(2)
    check("G out-of-band refused", khz("COMSTDFREQ1") == std, std=khz("COMSTDFREQ1"))
    # H: a named tune: active set with its name, as a frequency list writes it.
    write("COMACTFREQSET1", 122900)
    write("COMACTNAMESET1", "TESS6 NAMED")
    check("H named active tune",
          wait(lambda: khz("COMACTFREQ1") == 122900 and v("COMACTNAME1") == "TESS6 NAMED", 4),
          act=khz("COMACTFREQ1"), name=v("COMACTNAME1"))
    step("done")


try:
    main()
except Exception as exc:
    step("error", error=repr(exc))
finally:
    open(os.path.join(D, "SEQ_DONE"), "w").close()
    while not stopped():
        time.sleep(1)
