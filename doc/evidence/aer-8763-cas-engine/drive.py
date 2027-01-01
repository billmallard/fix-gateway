#!/usr/bin/env python3
"""AER-8763 (CAS slice 2) bench driver for a private fixgw on the Beelink.

  drive.py watch <dir> <port> <seconds>
      Only read: log the CAS list each time it changes, for a boot with no
      driver (the shipped config, DEMO on).

  drive.py drive <dir> <port>
      Be the airplane's only engine source, over netfix data sentences at
      4 Hz, through these phases, logging the CAS list as it changes:

      1-cold      power on, engine stopped on the ground, everything at
                  10 degC, tanks 1 and 2 at 20 gal, tank 3 never written
      2-start     engine start on the ground (TACH 1000): oil pressure
                  comes up, CHT and EGT climb, for 25 s of the 30 s warm-up
      3-warmup-end  the warm-up runs out with CHT still below its 80 degC
                  low alarm: CHT 1..6 are expected here
      4-warm      CHT and EGT warm: every engine line clears
      5-cruise    IAS 120, TACH 2400, all inside limits
      6-oilp-low  oil pressure 5 psi for 5 s, then back to 60
      7-cht3-fail CHT 3 failed (flags 0010: annunciate, bad, fail,
                  secfail) and read 0 for 5 s
      8-oilt-dither  oil temperature swung 108-112 degC around its
                  110 degC high alarm (deadband 4) at 4 Hz for 10 s

Every reading carries clear flags, like a sensor. The phase summary at the
end lists the engine lines each phase raised.
"""
import os
import socket
import sys
import threading
import time

D = sys.argv[2]
PORT = int(sys.argv[3])
SLOTS = ["CASMSG%d" % n for n in range(1, 13)]
ENGINE = ("OILP1", "OILT1", "TACH1", "CHT1", "EGT1", "FUELP1", "FUELQ",
          "VOLT", "CURRNT")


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

    def write(self, key, value, flags="0000"):
        with self.lock:
            self.s.sendall(("%s;%s;%s\n" % (key, value, flags)).encode())


def log(text):
    line = "%s %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), text)
    print(line, flush=True)
    with open(os.path.join(D, "drive.log"), "a") as f:
        f.write(line + "\n")


nf = Netfix(PORT)


def cas_list():
    out = []
    for k in SLOTS:
        parts = nf.read(k).split(";")
        if len(parts) > 1 and parts[1]:
            level, ack, ident, text, detail = parts[1].split("|")
            out.append("%s:%s:%s" % (level, ident, text))
    return out


class Watcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.phase = "boot"
        self.last = None
        self.seen = {}
        self.onsets = {}
        self.halt = threading.Event()

    def run(self):
        while not self.halt.is_set():
            now = cas_list()
            if now != self.last:
                log("[%s] CAS %s" % (self.phase, " / ".join(now) or "(empty)"))
                before = set(self.last or [])
                for line in now:
                    if line not in before:
                        self.onsets[(self.phase, line)] = \
                            self.onsets.get((self.phase, line), 0) + 1
                self.last = now
            for line in now:
                self.seen.setdefault(self.phase, set()).add(line)
            time.sleep(0.25)


def is_engine(line):
    ident = line.split(":")[1]
    return ident.startswith(ENGINE) and not ident.endswith("ND")


STATE = {}
CYL = ["%d" % n for n in range(1, 7)]


def feed():
    while not stop.is_set():
        for k, v in list(STATE.items()):
            if isinstance(v, tuple):
                nf.write(k, v[0], v[1])
            else:
                nf.write(k, v)
        time.sleep(0.25)


def cylinders(cht, egt):
    for c in CYL:
        STATE["CHT1" + c] = cht
        STATE["EGT1" + c] = egt


def phase(name):
    w.phase = name
    log("== phase %s" % name)


if sys.argv[1] == "watch":
    w = Watcher()
    w.start()
    time.sleep(float(sys.argv[4]))
    w.halt.set()
    log("summary: lines seen: %s" % sorted(set().union(*w.seen.values())))
    sys.exit(0)

stop = threading.Event()
w = Watcher()
STATE.update(IAS=0.0, HEAD=150.0, TACH1=0, OILP1=0.0, OILT1=10.0, FUELP1=0.0,
             FUELQ1=20.0, FUELQ2=20.0, VOLT=12.4, CURRNT=0.0, OAT=10.0)
cylinders(10.0, 10.0)
threading.Thread(target=feed, daemon=True).start()
w.start()

phase("1-cold")
time.sleep(60)

phase("2-start")
STATE["TACH1"] = 1000
t0 = time.monotonic()
while time.monotonic() - t0 < 25:
    t = time.monotonic() - t0
    STATE["OILP1"] = min(60.0, 6.0 * t)
    STATE["OILT1"] = 10.0 + 0.4 * t
    cylinders(10.0 + 1.5 * t, min(450.0, 10.0 + 25.0 * t))
    time.sleep(0.25)

phase("3-warmup-end")
time.sleep(15)

phase("4-warm")
cylinders(150.0, 500.0)
STATE["OILT1"] = 70.0
time.sleep(5)

phase("5-cruise")
STATE.update(IAS=120.0, TACH1=2400, OILT1=90.0, FUELP1=40.0, VOLT=14.0,
             CURRNT=10.0)
time.sleep(5)

phase("6-oilp-low")
STATE["OILP1"] = 5.0
time.sleep(5)
STATE["OILP1"] = 60.0
time.sleep(3)

phase("7-cht3-fail")
STATE["CHT13"] = (0.0, "0010")  # flags: annunciate, bad, fail, secfail
time.sleep(5)
STATE["CHT13"] = 150.0
time.sleep(3)

phase("8-oilt-dither")
t0 = time.monotonic()
n = 0
while time.monotonic() - t0 < 10:
    STATE["OILT1"] = 112.0 if n % 2 == 0 else 108.0
    n += 1
    time.sleep(0.25)
STATE["OILT1"] = 90.0
time.sleep(3)
stop.set()
w.halt.set()
time.sleep(0.5)

log("summary (engine lines; onsets per phase):")
for name in sorted(w.seen):
    lines = sorted(l for l in w.seen[name] if is_engine(l))
    onsets = {l: c for (p, l), c in w.onsets.items() if p == name and is_engine(l)}
    log("  %-14s %s %s" % (name, lines or "none", onsets or ""))
log("  oilt swings written: %d" % n)
log("done")
