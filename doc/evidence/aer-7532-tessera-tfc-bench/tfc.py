#!/usr/bin/env python3
"""AER-7532 (MAPCTL3) bench run: the Tessera MAP page's TFC key pressed on the
real panel, pyEfis toggling MAPTRAFFIC, the lamp following it, and the glass
showing TFC OFF with only the alerted target, then all traffic again.

Runs on the Beelink with the bench's own fixgw on the AER-7532 branch, the
rail cut to the MAP page alone, and pyEfis's TRAFFIC binding and layer_keys
in place (session.sh).  The bench has no traffic source, so a netfix client
here is one: once a second it writes four targets around ownship's last
position into TFC slots 1-4 (fields first, TFCkTGT last, as the gateway's
traffic writer does), three quiet and one in alert (TFC4ALRT 1, 2 NM east).
Each press is the firmware's own AD_PRESS 13 on /dev/tessera.  The glass is
grabbed after each step (frames/<case>.png, x11grab); the shipped page drawn
by the branch's own Page code from the bus is saved as layouts/<case>.json.

    FGW_SRC=~/src/fix-gateway/src python3 tfc.py <dir>
"""
import json
import math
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
KEY_ID, KEY = 13, "MAPTRAFFIC"
WATCH = ["MAPSTYLE", "MAPRADAR", "MAPMETAR", "MAPAIRPORTS", "MAPFIXES", "MAPNAVAIDS",
         "MAPAIRWAYS", "MAPROADS", "MAPRIVERS", "MAPDCLTR", KEY]
#: (slot, ident, call sign, NM north, NM east, ft above ownship, alert)
TARGETS = ((1, 0x1A1E01, "TFC1", 3.0, 0.0, 1000.0, 0),
           (2, 0x1A1E02, "TFC2", 0.0, -4.0, -500.0, 0),
           (3, 0x1A1E03, "TFC3", -5.0, 1.0, 2500.0, 0),
           (4, 0x1A1E04, "ALERT", 0.0, 2.0, 300.0, 1))

page = Page.load(PAGE)
state = page.initial_state()
bus, lock = {}, threading.Lock()
for sub in ("layouts", "frames"):
    os.makedirs(os.path.join(D, sub), exist_ok=True)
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
            for k in WATCH + ["LAT", "LONG", "PALT", "MAPRANGE"]:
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


class Source(threading.Thread):
    """The four targets around ownship's last position, once a second."""

    def __init__(self):
        super().__init__(daemon=True)
        self.s = socket.create_connection(GW, 5)
        self.f = self.s.makefile("rb")
        self.stop = threading.Event()
        self.alerting = True
        self.rounds = 0
        self.error = None

    def w(self, key, value):
        self.s.sendall(("@w%s;%s\n" % (key, value)).encode())
        while not self.f.readline().decode().startswith("@w" + key):
            pass

    def run(self):
        try:
            while not self.stop.is_set():
                lat, lon = float(b("LAT")), float(b("LONG"))
                palt = b("PALT")
                alt0 = float(palt) if isinstance(palt, (int, float)) else 5000.0
                coslat = max(0.2, math.cos(math.radians(lat)))
                for n, ident, cs, dn, de, dalt, alert in TARGETS:
                    for field, v in (
                            ("ADDR", ident & 0xFFFFFF), ("ATYP", ident >> 24),
                            ("LAT", lat + dn / 60.0), ("LON", lon + de / 60.0 / coslat),
                            ("ALT", alt0 + dalt), ("GS", 110.0), ("VS", 0.0), ("TRK", 270.0),
                            ("TTYP", 1), ("EXTR", 0), ("AIR", 1), ("NIC", 8), ("NACP", 9),
                            ("CAT", 1), ("CS", cs), ("ALRT", int(bool(alert and self.alerting))),
                            ("EMRG", 0)):
                        self.w("TFC%d%s" % (n, field), v)
                    self.w("TFC%dTGT" % n, ident)
                self.w("TFCCOUNT", len(TARGETS))
                self.rounds += 1
                self.stop.wait(1.0)
        except Exception as e:  # noqa: BLE001 -- reported
            self.error = repr(e)

    def clear(self):
        self.stop.set()
        self.join(5.0)
        for n, *_rest in TARGETS:
            self.w("TFC%dTGT" % n, -1)
        self.w("TFCCOUNT", 0)


ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))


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


def main():
    threading.Thread(target=bus_logger, daemon=True).start()
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    ok = wait(lambda: all(b(k) is not None for k in WATCH + ["LAT", "LONG"]), 30)
    step("start", "PASS" if ok and b(KEY) is True else "FAIL", traffic=b(KEY))
    src = Source()
    src.start()
    time.sleep(3.0)
    step("traffic on: four targets written, the lamp ON", "PASS" if src.error is None
         and look() == ("ON", "TFC", 100) else "FAIL", lamp=look(), error=src.error,
         frame_bytes=frame("1_traffic_on"))
    for n, (name, want) in enumerate((("2_tfc_pressed_off", False), (None, None),
                                      ("4_tfc_pressed_on", True))):
        if name is None:
            src.alerting = False
            time.sleep(2.5)
            step("traffic off, the alert cleared", "PASS" if b(KEY) is False else "FAIL",
                 frame_bytes=frame("3_tfc_off_no_alert"))
            src.alerting = True
            time.sleep(2.5)
            continue
        others0 = {k: b(k) for k in WATCH if k != KEY}
        t0 = time.time()
        os.write(port, ("AD_PRESS %d\n" % KEY_ID).encode())
        ok_key = wait(lambda: b(KEY) is want, 3.0)
        t_key = time.time() - t0
        time.sleep(1.5)
        others = {k: b(k) for k in others0}
        lamp = look()
        want_lamp = ("ON", "TFC", 100) if want else ("OFF", "TFC", 0)
        ok = ok_key and others == others0 and lamp == want_lamp
        step(name, "PASS" if ok else "FAIL", after=b(KEY), want=want,
             key_s=round(t_key, 3), lamp=lamp, want_lamp=want_lamp,
             others_changed={k: (others0[k], others[k]) for k in others0 if others0[k] != others[k]},
             frame_bytes=frame(name))
    src.clear()
    step("traffic source stopped", "PASS" if src.error is None and src.rounds > 5 else "FAIL",
         rounds=src.rounds, error=src.error)
    n, total = len([r for r in results if r[1] == "PASS"]), len(results)
    step("done", "PASS" if n == total else "FAIL", passed=n, cases=total)
    open(os.path.join(D, "DONE"), "w").write("%d/%d\n" % (n, total))


if __name__ == "__main__":
    main()
