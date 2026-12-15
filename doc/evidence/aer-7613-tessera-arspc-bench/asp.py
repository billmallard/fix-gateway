#!/usr/bin/env python3
"""AER-7613 (AIRSP5) bench run: the Tessera MAP page's ARSPC key pressed on
the real panel, pyEfis toggling MAPAIRSPACE and the map's airspace layer, and
the key's lamp following a tap on the glass's own layer panel.

Runs on the Beelink with the bench's own fixgw on the AER-7613 branch, the
rail cut to the MAP page alone, pyEfis's AIRSPACE binding added and the live
map pointed at an airspace pack (session.sh).  X-Plane is not flying, so a
netfix client here holds ownship over Santa Barbara (KSBA Class C), 10 NM.
Each head press is the firmware's own AD_PRESS 14 on /dev/tessera.  Each
glass tap is an xdotool click, which the kiosk takes as a touch: LAYERS opens
the panel, then the panel's AIRSPACE key.  The glass is grabbed after each
step (frames/<case>.png, x11grab); the shipped page drawn by the branch's own
Page code from the bus is saved as layouts/<case>.json.

The run starts from whatever MAPAIRSPACE holds (the gateway persists it) and
each path flips it and flips it back, so the bench ends as it began.

    FGW_SRC=~/src/fix-gateway/src python3 asp.py <dir>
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
KEY_ID, KEY = 14, "MAPAIRSPACE"
WATCH = ["MAPSTYLE", "MAPRADAR", "MAPMETAR", "MAPAIRPORTS", "MAPFIXES", "MAPNAVAIDS",
         "MAPAIRWAYS", "MAPROADS", "MAPRIVERS", "MAPTRAFFIC", "MAPDCLTR", KEY]
#: KSBA, Santa Barbara: its Class C and the restricted areas offshore
POS = (34.4262, -119.8415)
#: the glass's layer panel, screen px: the LAYERS key, the panel's AIRSPACE
#: key (AIRSP4's run, the same screen), and a map point clear of the panel
LAYERS, AIRSPACE, CLOSE = (1328, 1003), (1388, 512), (1800, 250)

page = Page.load(PAGE)
state = page.initial_state()
bus, lock = {}, threading.Lock()
for sub in ("layouts", "frames"):
    os.makedirs(os.path.join(D, sub), exist_ok=True)
stepf = open(os.path.join(D, "steps.jsonl"), "a")
results = []
ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))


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
            for k in WATCH + ["LAT", "LONG", "MAPRANGE"]:
                s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
            while True:
                line = f.readline().decode().strip()
                if not line:
                    raise ConnectionError("closed")
                if line.startswith("@") and not line.startswith("@r"):
                    continue
                parts = (line[2:] if line.startswith("@r") else line).split(";")
                if len(parts) < 2:
                    continue
                with lock:
                    bus[parts[0]] = (parts[1], time.time(), parts[2] if len(parts) > 2 else "")
        except Exception as e:
            step("bus logger reconnecting", error=repr(e))
            time.sleep(1)


def b(key):
    with lock:
        v = bus.get(key)
    return None if v is None else convert(v[0])


def read(key):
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


def look():
    for t in page.buttons(read, state):
        if t["id"] == KEY_ID:
            return (t["label"], t.get("gauge", {}).get("t", "").strip(), t.get("gauge", {}).get("p"))
    return None


class Writer:
    def __init__(self):
        self.s = socket.create_connection(GW, 5)
        self.f = self.s.makefile("rb")
        self.lock = threading.Lock()

    def w(self, key, value):
        with self.lock:
            self.s.sendall(("@w%s;%s\n" % (key, value)).encode())
            while not self.f.readline().decode().startswith("@w" + key):
                pass


class Position(threading.Thread):
    """Ownship held at POS, five times a second."""

    def __init__(self):
        super().__init__(daemon=True)
        self.wr = Writer()
        self.stop = threading.Event()
        self.error = None

    def run(self):
        try:
            while not self.stop.is_set():
                for k, v in (("LAT", POS[0]), ("LONG", POS[1]), ("GS", 120.0),
                             ("TRACK", 0.0), ("TRACKM", 0.0)):
                    self.wr.w(k, v)
                self.stop.wait(0.2)
        except Exception as e:  # noqa: BLE001 -- reported
            self.error = repr(e)


def frame(name):
    path = os.path.join(D, "frames", name + ".png")
    geom = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True,
                          text=True, env=ENV).stdout.split()
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-draw_mouse", "0", "-video_size", "%sx%s" % tuple(geom), "-i",
                    ENV["DISPLAY"], "-frames:v", "1", path], env=ENV)
    with open(os.path.join(D, "layouts", name + ".json"), "w") as f:
        f.write(protocol.layout_payload(page.buttons(read, state)))
    return os.path.getsize(path) if os.path.exists(path) else 0


def tap(xy):
    subprocess.run(["xdotool", "mousemove", str(xy[0]), str(xy[1]), "click", "1"],
                   env=ENV, check=True)


def lamp_for(on):
    return ("ON", "ARSPC", 100) if on else ("OFF", "ARSPC", 0)


def toggle(name, want, act, how):
    others0 = {k: b(k) for k in WATCH if k != KEY}
    t0 = time.time()
    act()
    ok_key = wait(lambda: b(KEY) is want, 3.0)
    t_key = time.time() - t0
    time.sleep(2.5)  # the airspace worker's redraw, and the glass settle
    others = {k: b(k) for k in others0}
    lamp = look()
    ok = ok_key and others == others0 and lamp == lamp_for(want)
    step(name, "PASS" if ok else "FAIL", how=how, after=b(KEY), want=want,
         key_s=round(t_key, 3), lamp=lamp, want_lamp=lamp_for(want),
         others_changed={k: (others0[k], others[k]) for k in others0 if others0[k] != others[k]},
         frame_bytes=frame(name))


def main():
    threading.Thread(target=bus_logger, daemon=True).start()
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    ok = wait(lambda: all(b(k) is not None for k in WATCH + ["LAT", "LONG"]), 30)
    v0 = b(KEY)
    step("start", "PASS" if ok and isinstance(v0, bool) else "FAIL", airspace=v0)
    pos = Position()
    pos.start()
    Writer().w("MAPRANGE", 10.0)
    time.sleep(8.0)  # the pack's first load and the window render
    word = lambda v: "on" if v else "off"  # noqa: E731
    step("start state: ownship over KSBA, the lamp shows MAPAIRSPACE", "PASS"
         if pos.error is None and look() == lamp_for(v0) else "FAIL", lamp=look(),
         error=pos.error, frame_bytes=frame("1_start_%s" % word(v0)))
    press = lambda: os.write(port, ("AD_PRESS %d\n" % KEY_ID).encode())  # noqa: E731
    toggle("2_arspc_pressed_%s" % word(not v0), not v0, press, "head AD_PRESS 14")
    toggle("3_arspc_pressed_%s" % word(v0), v0, press, "head AD_PRESS 14")
    tap(LAYERS)
    time.sleep(2.0)
    step("glass LAYERS opens the panel; nothing written", "PASS" if b(KEY) is v0
         and look() == lamp_for(v0) else "FAIL", frame_bytes=frame("4_glass_panel_open"))
    tap_key = lambda: tap(AIRSPACE)  # noqa: E731
    toggle("5_glass_airspace_%s" % word(not v0), not v0, tap_key, "glass tap, panel AIRSPACE")
    toggle("6_glass_airspace_%s" % word(v0), v0, tap_key, "glass tap, panel AIRSPACE")
    tap(CLOSE)
    time.sleep(1.5)
    pos.stop.set()
    pos.join(5.0)
    step("panel closed, position source stopped, MAPAIRSPACE as it began", "PASS"
         if pos.error is None and b(KEY) is v0 else "FAIL", error=pos.error,
         frame_bytes=frame("7_closed"))
    n, total = len([r for r in results if r[1] == "PASS"]), len(results)
    step("done", "PASS" if n == total else "FAIL", passed=n, cases=total)
    open(os.path.join(D, "DONE"), "w").write("%d/%d\n" % (n, total))


if __name__ == "__main__":
    main()
