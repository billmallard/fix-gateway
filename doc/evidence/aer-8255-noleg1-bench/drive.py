#!/usr/bin/env python3
"""AER-8255 (NOLEG1) bench driver: the same four states on both private
gateways (this branch on netfix 3598 / Xvfb :23, dev on 3599 / :24), an
x11grab frame of each pyEfis and the guidance keys' value and flags.

Position, heading and groundspeed are written over netfix twice a second,
near KHKY with the plan's first leg ahead; there is no sim on this run.

  1-noleg   internal plan (GPSSRC 0), plan loaded, no leg active
  2-leg     the same after FPLCMD "1 ACT 2" (KHKY -> PEDEE)
  3-ext-off external navigator (GPSSRC 1): course 0, deviation 0, TO/FROM off
  4-ext-to  external navigator with a leg: course 123, deviation 0.2, TO

Usage: drive.py <session dir>
"""
import os
import socket
import subprocess
import sys
import threading
import time

D = sys.argv[1]
SIDES = {"br": (3598, ":23"), "dev": (3599, ":24")}
KEYS = ["FPLSTATE", "FPLACTLEG", "FPLCRS", "FPLCDI", "GPSSRC", "GPSCRS", "GPSCDI", "NAVSRC",
        "COURSE", "CDI", "CDIV", "TOFROM", "EXTCRS", "EXTTF"]
POS = {"LAT": 35.7411, "LONG": -81.3895, "GS": 110.0, "HEAD": 150.0, "TRACK": 150.0,
       "GPS_FIX_TYPE": 3, "ALT": 3000.0}


class Netfix:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.buf = b""
        self.lock = threading.Lock()

    def _line(self, prefix):
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                text = line.decode()
                if text.startswith(prefix):
                    return text
            self.buf += self.s.recv(4096)

    def read(self, key):
        with self.lock:
            self.s.sendall(("@r%s\n" % key).encode())
            return self._line("@r" + key)

    def write(self, key, value):
        # A data sentence: value and flags (all clear), like a sensor.
        with self.lock:
            self.s.sendall(("%s;%s;0000\n" % (key, value)).encode())

    def command(self, key, value):
        with self.lock:
            self.s.sendall(("@w%s;%s\n" % (key, value)).encode())
            return self._line("@w" + key)


def log(text):
    line = "%s %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), text)
    print(line, flush=True)
    with open(os.path.join(D, "drive.log"), "a") as f:
        f.write(line + "\n")


clients = {s: Netfix(port) for s, (port, _) in SIDES.items()}
stop = threading.Event()


def feed():
    while not stop.is_set():
        for c in clients.values():
            for k, v in list(POS.items()):
                c.write(k, v)
        time.sleep(0.5)


threading.Thread(target=feed, daemon=True).start()


def setall(pairs, command=False):
    for c in clients.values():
        for k, v in pairs:
            log("  %s %s" % (k, c.command(k, v))) if command else c.write(k, v)


def capture(name):
    time.sleep(6)
    for s, (_port, disp) in SIDES.items():
        log("[%s %s]" % (name, s))
        for k in KEYS:
            log("  " + clients[s].read(k))
        out = os.path.join(D, "%s-%s.png" % (name, s))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size", "1920x1080",
                        "-i", disp, "-frames:v", "1", out], check=True)
        log("  frame " + out)


time.sleep(5)
setall([("NAVSRC", 2), ("GPSSRC", 0)], command=True)
capture("1-noleg")
setall([("FPLCMD", "1 ACT 2")], command=True)
capture("2-leg")
POS.update(EXTCRS=0.0, EXTCDI=0.0, EXTTF=0)     # fed with the position from here on
setall([("GPSSRC", 1)], command=True)
capture("3-ext-off")
POS.update(EXTCRS=123.0, EXTCDI=0.2, EXTTF=1)
capture("4-ext-to")
stop.set()
log("done")
