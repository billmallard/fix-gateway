#!/usr/bin/env python3
"""AER-7035 (TESS7) bench run: the Tessera flight plan launcher keys.

Runs on the Beelink with the bench's own fixgw and pyEfis, the panel showing
the FPL page. Each press goes to the panel as the firmware's own synthetic
press (AD_PRESS <key id>, written to /dev/tessera by a second writer, as
TESS5's tess5.py), so it takes the real path: panel -> tessera plugin ->
TSBTN14x pulse -> pyEfis's stock bindings -> show screen FLIGHTPLAN, then
flightplan page <x>.

Before the first key a value holds the knob (the baro, TSBTN136), and before
each later key the map's range does (TSBTN139), so each frame shows whether
the launcher took the knob from it. After each key one knob detent goes to
ENC3, as the Knobster's inner knob writes it. A frame (x11grab, the real
glass) is taken after the key and after the detent.

Logs every change of the keys below to bus.jsonl, and each step to
steps.jsonl. Writes on the bus only the two focus pulses and ENC3.
"""
import json, os, socket, subprocess, sys, threading, time

D = sys.argv[1]
LAUNCHERS = [(1, "fpl"), (2, "dto"), (3, "proc"), (4, "catalog"), (5, "entry"), (6, "menu")]
KEYS = (["TSBTN1%d" % n for n in range(44, 50)] + ["TSBTN136", "TSBTN139", "ENC3",
        "BARO", "HEADBUG", "MAPRANGE", "FPLCMD", "FPLSEQ"])
state, lock = {}, threading.Lock()
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")


def step(msg, **kw):
    with lock:
        snap = {k: state.get(k) for k in KEYS}
    row = {"t": round(time.time(), 3), "step": msg, **kw, "bus": snap}
    stepf.write(json.dumps(row) + "\n"); stepf.flush()
    print(row["t"], msg, kw, flush=True)


def logger():
    s = socket.create_connection(("127.0.0.1", 3490), 5)
    s.settimeout(None)
    f = s.makefile("rb")
    for k in KEYS:
        s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
    while True:
        line = f.readline().decode(errors="replace").strip()
        if not line:
            continue
        body = line[2:] if line.startswith("@r") else line
        if line.startswith("@") and not line.startswith("@r"):
            continue
        parts = body.split(";")
        if len(parts) < 2 or parts[0] not in KEYS:
            continue
        with lock:
            state[parts[0]] = parts[1]
        busf.write(json.dumps({"t": round(time.time(), 3), "k": parts[0], "v": parts[1]}) + "\n")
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
    ask("@w%s;%s" % (key, value), "@w" + key)


def pulse(key):
    write(key, "True")
    write(key, "False")
    step("pulse", key=key)


def status_page():
    r = ask("@xstatus", "@xstatus")
    try:
        return json.loads(r[len("@xstatus;"):]).get("Connection: tessera", {})
    except ValueError:
        return {}


def frame(name):
    path = os.path.join(D, name)
    env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
    geom = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True,
                          text=True, env=env).stdout.split()
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-draw_mouse", "0", "-video_size", "%sx%s" % tuple(geom), "-i",
                    env["DISPLAY"], "-frames:v", "1", path], env=env)
    step("frame", file=name, bytes=os.path.getsize(path) if os.path.exists(path) else 0)


def main():
    threading.Thread(target=logger, daemon=True).start()
    time.sleep(2)
    tess = status_page()
    step("panel status", page=tess.get("Page"), connected=tess.get("Connected"),
         presses=tess.get("Presses"), alerts=tess.get("Alerts"))
    if tess.get("Page") != "FPL" or not tess.get("Connected"):
        return step("abort: the panel is not connected on the FPL page")
    if os.environ.get("DRY"):
        return step("dry run: stop before any press or write")
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    frame("00_start.png")
    pulse("TSBTN136")                   # the baro takes the knob (PFD)
    time.sleep(1.5)
    frame("01_baro_holds_knob.png")
    for key_id, page in LAUNCHERS:
        if key_id > 1:
            pulse("TSBTN139")           # the map's range takes the knob
            time.sleep(1.0)
        os.write(port, ("AD_PRESS %d\n" % key_id).encode())
        step("press", key_id=key_id, page=page)
        time.sleep(2.5)
        frame("%d_%s_1_open.png" % (key_id + 1, page))
        write("ENC3", 0)
        write("ENC3", 1)
        step("detent", key="ENC3")
        time.sleep(1.5)
        frame("%d_%s_2_turn.png" % (key_id + 1, page))
    tess = status_page()
    step("panel status", page=tess.get("Page"), presses=tess.get("Presses"),
         alerts=tess.get("Alerts"))
    step("done")


main()
