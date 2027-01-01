#!/usr/bin/env python3
"""hsi.py -- bench side of PROV3 (AER-8923, fix-gateway#320): X-Plane's HSI
source follows NAVSRC with XPHSISRC gone from the database.

Runs ON the Beelink while an external-controller sim-bench session holds
X-Plane paused (DREF-set state moves in the hold), after bench.sh up has
staged the branch on the bench's own fixgw.  NAVSRC is written over netfix as
pyEfis's CDI button writes it; X-Plane's HSI_source_select_pilot is read
back over RREF from X-Plane itself, on a port of our own.

  ready   X-Plane answers RREF; NAVSRC's value before the run goes to
          initial.json (bench.sh down writes it back); netfix's answer for
          XPHSISRC is recorded (an error on the branch: the key is gone).
  N0..N5  NAVSRC 0 (NAV1), 1 (NAV2), 3 (GPS2), 1, 2 (GPS), 0: within 3 s
          X-Plane's HSI source reads 0, 1, 2, 1, 2, 0.
  S       NAVSRC 2, the sim's HSI source moved to NAV1 by a DREF of ours
          (a cockpit click): back on GPS within 8 s (the 5 s re-assert).
Then NAVSRC back to its value before the run, and DONE.

Files in --dir: events.log, steps.jsonl (PASS/FAIL per step), strip.csv
(5 Hz: NAVSRC on the bus and X-Plane's HSI source), initial.json.

    python hsi.py --dir D --xp 10.110.10.167                        # in the session
    python hsi.py --dir D --xp 127.0.0.1 --xp-port 49130 --nfx-port 3599   # dry run
"""
import argparse
import csv
import json
import os
import socket
import struct
import threading
import time

HSI = "sim/cockpit2/radios/actuators/HSI_source_select_pilot"
INDEX = 9400
# Each case moves the HSI source from the one before (GPS2 from NAV2).
CASES = [("N0", 0, 0.0), ("N1", 1, 1.0), ("N2", 3, 2.0),
         ("N3", 1, 1.0), ("N4", 2, 2.0), ("N5", 0, 0.0)]


class NFX:
    """One netfix line connection, reconnected on any error."""

    def __init__(self, port):
        self.addr = ("127.0.0.1", port)
        self.f = None

    def cmd(self, line):
        for attempt in range(30):
            try:
                if self.f is None:
                    self.f = socket.create_connection(self.addr, 3).makefile("rwb")
                self.f.write((line + "\n").encode())
                self.f.flush()
                while True:
                    r = self.f.readline().decode()
                    if not r:
                        raise OSError("closed")
                    if r.startswith(line[:2]):
                        return r.strip()
            except OSError:
                self.f = None
                time.sleep(2)
        raise OSError("netfix never answered " + line)

    def value(self, key):
        """The value, or None when netfix answers an error."""
        p = self.cmd("@r" + key).split(";")
        return p[1] if len(p) > 2 else None


class Probe:
    def __init__(self, a):
        self.a = a
        self.nfx = NFX(a.nfx_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", a.rref_port))
        self.sock.settimeout(0.2)
        self.xp = (a.xp, a.xp_port)
        self.hsi = None
        self.stop = False
        self.ev = open(os.path.join(a.dir, "events.log"), "a")
        self.steps = open(os.path.join(a.dir, "steps.jsonl"), "a")

    def log(self, *parts):
        line = "%s hsi %s" % (time.strftime("%FT%TZ", time.gmtime()), " ".join(str(p) for p in parts))
        print(line, flush=True)
        self.ev.write(line + "\n")
        self.ev.flush()

    def step(self, name, ok, **kw):
        rec = dict(t=time.time(), step=name, result="PASS" if ok else "FAIL", **kw)
        self.steps.write(json.dumps(rec) + "\n")
        self.steps.flush()
        self.log(rec["result"], name, json.dumps(kw))
        return ok

    def subscribe(self, hz):
        self.sock.sendto(struct.pack("<4sxii400s", b"RREF", hz, INDEX, HSI.encode()), self.xp)

    def listen(self):
        last = 0.0
        while not self.stop:
            if time.monotonic() - last > 2.0:   # survive a lost subscribe
                self.subscribe(10)
                last = time.monotonic()
            try:
                data, _ = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            if data[:4] != b"RREF":
                continue
            body = data[5:]
            for i in range(0, len(body) - 7, 8):
                idx, val = struct.unpack("<if", body[i:i + 8])
                if idx == INDEX:
                    self.hsi = val

    def strip(self):
        with open(os.path.join(self.a.dir, "strip.csv"), "a", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "NAVSRC", "hsi_source"])
            while not self.stop:
                w.writerow(["%.2f" % time.time(), self.nfx_strip.value("NAVSRC"), self.hsi])
                f.flush()
                time.sleep(0.2)

    def wait_hsi(self, want, timeout):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if self.hsi is not None and abs(self.hsi - want) < 0.01:
                return time.monotonic() - t0
            time.sleep(0.05)
        return None

    def dref(self, value):
        self.sock.sendto(struct.pack("<4sxf500s", b"DREF", value, HSI.encode()), self.xp)

    def run(self):
        threading.Thread(target=self.listen, daemon=True).start()
        t0 = time.monotonic()
        while self.hsi is None and time.monotonic() - t0 < 30:
            time.sleep(0.2)
        initial = self.nfx.value("NAVSRC")
        json.dump({"NAVSRC": initial}, open(os.path.join(self.a.dir, "initial.json"), "w"))
        gone = self.nfx.cmd("@rXPHSISRC")
        ok = self.step("ready", self.hsi is not None, hsi=self.hsi, navsrc=initial,
                       xphsisrc_reply=gone, fixgw=self.a.fixgw)
        if not ok:
            return
        self.nfx_strip = NFX(self.a.nfx_port)
        threading.Thread(target=self.strip, daemon=True).start()
        for name, navsrc, want in CASES:
            reply = self.nfx.cmd("@wNAVSRC;%d" % navsrc)
            took = self.wait_hsi(want, 3.0)
            self.step(name, took is not None, navsrc=navsrc, want=want, hsi=self.hsi,
                      reply=reply, s=None if took is None else round(took, 2))
            time.sleep(1.0)
        self.nfx.cmd("@wNAVSRC;2")
        self.wait_hsi(2.0, 3.0)
        self.dref(0.0)
        moved = self.wait_hsi(0.0, 2.0)
        back = self.wait_hsi(2.0, 8.0)
        self.step("S", moved is not None and back is not None, moved_s=moved,
                  back_s=None if back is None else round(back, 2), hsi=self.hsi)
        if initial is not None:
            self.log("NAVSRC back to", initial, self.nfx.cmd("@wNAVSRC;%s" % initial))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dir", required=True)
    p.add_argument("--xp", required=True, help="X-Plane's address (never a default: AER-5856)")
    p.add_argument("--xp-port", type=int, default=49000)
    p.add_argument("--rref-port", type=int, default=49097)
    p.add_argument("--nfx-port", type=int, default=3490)
    p.add_argument("--fixgw", default="")
    a = p.parse_args()
    probe = Probe(a)
    try:
        probe.run()
    finally:
        probe.stop = True
        time.sleep(0.5)
        try:
            probe.subscribe(0)
        except OSError:
            pass
        open(os.path.join(a.dir, "DONE"), "w").close()
        probe.log("done")


if __name__ == "__main__":
    main()
