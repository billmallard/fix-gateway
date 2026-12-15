#!/usr/bin/env python3
"""AER-7530 (TESS9) bench run: the Tessera MAP page pressed on the real panel,
pyEfis toggling the map key, and the lamp and the glass following it.

Runs on the Beelink with the bench's own fixgw on the AER-7530 branch, its
Tessera rail cut to the MAP page alone, and pyEfis's MAPCTL2 bindings and
map-key options in place (session.sh).  Each press is the firmware's own
AD_PRESS <key id>, written to /dev/tessera from a second writer: the queue a
touch goes into.  The bus comes over netfix into bus.jsonl.

Each key is pressed twice.  A press passes when pyEfis changed the key the
key lights from (and nothing else of the map's keys, MAPDCLTR included), and
the shipped page drawn by the branch's own Page code from the bus then shows
the new state (layouts/<case>.json, for the firmware renderer).  After each
press the glass is grabbed (frames/<case>.png, x11grab), with pyEfis's layer
panel open if LAYERS_XY names the LAYERS key.

    FGW_SRC=~/src/fix-gateway/src LAYERS_XY=x,y python3 tess9.py <dir>
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time

D = sys.argv[1]
sys.path.insert(0, os.environ.get("FGW_SRC", os.path.expanduser("~/src/fix-gateway/src")))
from fixgw.plugins.tessera import protocol  # noqa: E402
from fixgw.plugins.tessera.page import Page  # noqa: E402

GW = ("127.0.0.1", int(os.environ.get("GW_PORT", "3490")))
PAGE = os.path.expanduser(os.environ.get("PAGE", "~/makerplane/fixgw/config/tessera/map.yaml"))
# key id -> the key it lights from (or shows) and the value after one press.
TOGGLES = [
    (4, "MAPSTYLE"), (5, "MAPRADAR"), (6, "MAPMETAR"), (7, "MAPAIRPORTS"),
    (8, "MAPFIXES"), (9, "MAPNAVAIDS"), (10, "MAPAIRWAYS"), (11, "MAPROADS"),
    (12, "MAPRIVERS"),
]
KEYS = [k for _i, k in TOGGLES] + ["MAPDCLTR", "MAPRANGE", "MAPTRAFFIC"]

page = Page.load(PAGE)
state = page.initial_state()
bus, lock = {}, threading.Lock()
for sub in ("layouts", "frames"):
    os.makedirs(os.path.join(D, sub), exist_ok=True)
busf = open(os.path.join(D, "bus.jsonl"), "a")
stepf = open(os.path.join(D, "steps.jsonl"), "a")
results = []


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


def convert(text):
    if text in ("True", "False"):
        return text == "True"
    try:
        f = float(text)
        return int(f) if f == int(f) else f
    except ValueError:
        return text


def bus_logger():
    while True:
        try:
            s = socket.create_connection(GW, 5)
            s.settimeout(None)
            f = s.makefile("rb")
            for k in KEYS:
                s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
            while True:
                line = f.readline().decode().strip()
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
                    bus[k] = (v, now, flags)
                busf.write(json.dumps({"t": round(now, 3), "key": k, "v": v, "flags": flags}) + "\n")
                busf.flush()
        except Exception as e:
            step("bus logger reconnecting", error=repr(e))
            time.sleep(1)


def b(key):
    with lock:
        v = bus.get(key)
    return None if v is None else convert(v[0])


def read(key):
    """The page's read: (value, annunciate, old, bad, fail, secfail) from netfix."""
    with lock:
        v = bus.get(key)
    if v is None:
        return (None, False, True, False, False, False)
    flags = dict(zip("aobfs", (v[2] if len(v) > 2 else "") + "00000"))
    bit = lambda c: flags[c] == "1"  # noqa: E731
    return (convert(v[0]), bit("a"), bit("o"), bit("b"), bit("f"), bit("s"))


def wait(cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


def look(key_id):
    for t in page.buttons(read, state):
        if t["id"] == key_id:
            return (t["label"], t.get("gauge", {}).get("t", "").strip(), t.get("gauge", {}).get("p"))
    return None


ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))


def frame(name):
    path = os.path.join(D, "frames", name + ".png")
    geom = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True,
                          text=True, env=ENV).stdout.split()
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-draw_mouse", "0", "-video_size", "%sx%s" % tuple(geom), "-i",
                    ENV["DISPLAY"], "-frames:v", "1", path], env=ENV)
    return os.path.getsize(path) if os.path.exists(path) else 0


port = None


def press(key_id):
    os.write(port, ("AD_PRESS %d\n" % key_id).encode())


def case(name, key_id, key):
    v0 = b(key)
    want = (v0 + 1) % 2 if key == "MAPSTYLE" else (not v0)
    others0 = {k: b(k) for k in KEYS if k not in (key, "MAPRANGE")}
    t0 = time.time()
    press(key_id)
    ok_key = wait(lambda: b(key) == want, 3.0)
    t_key = time.time() - t0
    time.sleep(1.0)  # the plugin's push, the panel's answer, pyEfis's repaint
    others = {k: b(k) for k in others0}
    ok_others = others == others0
    lamp = look(key_id)
    if key == "MAPSTYLE":
        want_lamp = ("STYLE", "NAV" if want else "STD", 0)
    else:
        want_lamp = ("ON" if want else "OFF", lamp[1] if lamp else None, 100 if want else 0)
    ok_lamp = lamp == want_lamp
    with open(os.path.join(D, "layouts", name + ".json"), "w") as f:
        f.write(protocol.layout_payload(page.buttons(read, state)))
    size = frame(name)
    ok = ok_key and ok_others and ok_lamp
    step(name, "PASS" if ok else "FAIL", key_id=key_id, key=key, before=v0,
         after=b(key), want=want, key_s=round(t_key, 3), lamp=lamp, want_lamp=want_lamp,
         others_changed={k: (others0[k], others[k]) for k in others0 if others0[k] != others[k]},
         frame_bytes=size, checks=dict(key=ok_key, others=ok_others, lamp=ok_lamp))


def main():
    global port
    threading.Thread(target=bus_logger, daemon=True).start()
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    ok = wait(lambda: all(b(k) is not None for _i, k in TOGGLES), 30)
    step("start", "PASS" if ok else "FAIL", missing=[k for _i, k in TOGGLES if b(k) is None])
    xy = os.environ.get("LAYERS_XY")
    if xy:
        subprocess.run(["xdotool", "mousemove"] + xy.split(",") + ["click", "1"], env=ENV)
        time.sleep(1.0)
    frame("00_start")
    for key_id, key in TOGGLES:
        case("%02d_%s_1" % (key_id, key), key_id, key)
        case("%02d_%s_2" % (key_id, key), key_id, key)
    if xy:
        subprocess.run(["xdotool", "mousemove"] + xy.split(",") + ["click", "1"], env=ENV)
    n, total = len([r for r in results if r[1] == "PASS"]), len(results)
    step("done", "PASS" if n == total else "FAIL", passed=n, cases=total)
    open(os.path.join(D, "DONE"), "w").write("%d/%d\n" % (n, total))


if __name__ == "__main__":
    main()
