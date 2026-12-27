#!/usr/bin/env python3
"""XPPOS1 (AER-9189, fix-gateway#793): position from X-Plane's RPOS message
reaches the bus in double precision, without the float32 grid.

    python xppos1_flight.py --out DIR --src TREE/src [--xp HOST] [--netfix-port N]

Runs on the Beelink beside a private gateway of the branch (gateway.sh, RPOS on
at 20 Hz). Two position records are kept side by side for the whole flight:

- posbus.jsonl: every GPS1LAT, GPS1LONG, LAT and LONG the gateway publishes,
  as the netfix strings, from a subscription on its own connection.
- f32.jsonl: this script's own RREF subscription at 20 Hz to the sim's
  latitude and longitude (float32, as row 20 and the old datarefs carry them)
  and local_x / local_z (metres in the sim's local frame; float32 holds them
  to a few millimetres here), the reference path.

The guidance computer flies the airplane (AER-9147's kit): LVL, ALT, then HDG
to east or west, whichever is nearer the nose, 60 s straight and level, then 60 s
straight at -700 fpm, which stands in for a final approach's descent. DISC.
DONE. DIR/STOP ends it early.
"""
import argparse
import json
import os
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
from attx1_flight import Abort, Flight                  # noqa: E402

POS_KEYS = ("GPS1LAT", "GPS1LONG", "LAT", "LONG")
F32_DREFS = [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("x", "sim/flightmodel/position/local_x"),
    ("z", "sim/flightmodel/position/local_z"),
]
F32_BASE = 500                      # clear of attprobe's indices
OV_THR = "sim/operation/override/override_throttles"
THROTTLE = 0.586


def diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


class F32:
    """The float32 position, by this script's own RREF socket."""

    def __init__(self, host, port, out):
        self.addr = (host, port)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("0.0.0.0", 0))
        self.s.settimeout(0.5)
        self.out = open(out, "a")

    def subscribe(self, hz):
        for i, (_n, d) in enumerate(F32_DREFS):
            self.s.sendto(struct.pack("<5sii400s", b"RREF\0", hz, F32_BASE + i, d.encode()),
                          self.addr)

    def run(self, stop):
        self.subscribe(20)
        last = time.time()
        while not stop.is_set():
            if time.time() - last > 5.0:
                self.subscribe(20)
                last = time.time()
            try:
                data, _ = self.s.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):
                continue
            if data[:4] != b"RREF":
                continue
            row = {"t": round(time.time(), 4)}
            body = data[5:]
            for k in range(len(body) // 8):
                i, f = struct.unpack("<if", body[8 * k:8 * k + 8])
                if 0 <= i - F32_BASE < len(F32_DREFS):
                    row[F32_DREFS[i - F32_BASE][0]] = repr(f)
            self.out.write(json.dumps(row) + "\n")
        self.subscribe(0)
        self.out.close()


class PosBus:
    """Every position write the gateway publishes, from a subscription."""

    def __init__(self, netfix, port, out):
        self.out = open(out, "a")
        self.lock = threading.Lock()
        self.fix = netfix.Client("127.0.0.1", port)
        self.fix.setDataCallback(self.got)
        # A subscription lives as long as its connection: made again on each.
        self.fix.setConnectCallback(self.connected)
        self.fix.connect()

    def connected(self, up):
        if up:
            threading.Thread(target=self.subscribe, daemon=True).start()

    def subscribe(self):
        for k in POS_KEYS:
            try:
                self.fix.subscribe(k)
            except Exception as e:
                print("subscribe %s failed: %s" % (k, e), flush=True)

    def got(self, x):
        with self.lock:
            self.out.write(json.dumps({"t": round(time.time(), 4), "k": x[0], "v": x[1],
                                       "f": "".join(sorted(x[2])) if len(x) > 2 else ""}) + "\n")

    def close(self):
        try:
            self.fix.disconnect()
        finally:
            with self.lock:
                self.out.close()


class Pos(Flight):
    def engaged(self, step):
        """A step is judged only with our autopilot flying (AER-9147 s2)."""
        v = self.sim.get()
        if self.bus.get("APENG") != "True" or v.get("servos", 0) < 0.5 or v.get("ov_fd", 0) < 0.5:
            raise Abort("%s: our autopilot is not flying: %s" % (step, self.state()))

    def cardinal(self):
        self.tag("cardinal")
        self.engaged("cardinal")
        h0 = self.val("HEAD", float)
        # East or west, whichever is nearer: latitude is then the cross-track
        # axis, so a step in LAT is the position's resolution, not the motion.
        bug = 90 if abs(diff(h0, 90)) <= 90 else 270
        self.set("HEADBUG", bug)
        time.sleep(0.5)
        self.press("HDG")
        took = self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")

        def there():
            h = self.val("HEAD", float)
            return h is not None and abs(diff(h, bug)) < 1.0 and abs(self.v().get("roll", 99)) < 1.0
        on = self.wait(there, 150.0, "on the cardinal heading, wings level")
        self.hold(10.0)                 # settle before the straight leg
        self.record("cardinal", from_hdg=h0, bug=bug, taken_after_s=took, on_after_s=on)
        if on is None:
            raise Abort("never settled on %d" % bug)

    def straight(self, step, secs):
        self.tag(step)
        t0 = time.time()
        end = t0 + secs
        most_bank = 0.0
        while time.time() < end:
            self.engaged(step)
            most_bank = max(most_bank, abs(self.v().get("roll", 0.0)))
            time.sleep(0.1)
        self.record(step, t0=round(t0, 3), t1=round(time.time(), 3), most_bank=round(most_bank, 2),
                    result="FLOWN")

    def descent(self, step, rate, secs):
        self.tag(step)
        self.engaged(step)
        alt0 = self.v().get("alt", 0.0)
        self.set("ALTSEL", int(round((alt0 - 2000.0) / 100.0)) * 100)   # not captured on the way
        self.set("VSSEL", rate)
        time.sleep(0.5)
        self.press("VS")
        took = self.wait(lambda: self.bus.get("APVERT") == "VS", 5.0, "VS taken")
        self.wait(lambda: abs(self.vs() - rate) < 100, 30.0, "at the rate")
        t0 = time.time()
        end = t0 + secs
        most_bank = 0.0
        while time.time() < end:
            self.engaged(step)
            most_bank = max(most_bank, abs(self.v().get("roll", 0.0)))
            time.sleep(0.1)
        self.record(step, t0=round(t0, 3), t1=round(time.time(), 3), rate=rate, taken_after_s=took,
                    most_bank=round(most_bank, 2), result="FLOWN")

    def run(self):
        try:
            self.preflight()
            self.lvl()
            self.alt_hold(15.0)
            self.cardinal()
            self.straight("straight", 60.0)
            self.descent("descent", -700, 60.0)
            self.press("ALT")
            self.hold(5.0)
            self.disconnect("disc", "DISC")
            self.record("end", result="FINISHED")
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        finally:
            try:
                if self.bus.get("APENG") == "True":
                    self.press("DISC")
            except Exception:
                pass
            self.tag("after")


def hand_on_throttle(sim, stop):
    """Only when the X-Plane machine's hardware throttle sits at idle
    (AER-9147 s1); mixture left alone (AER-9145)."""
    while not stop.is_set():
        sim.dref(OV_THR, 1)
        sim.dref("sim/flightmodel/engine/ENGN_thro_use[0]", THROTTLE)
        sim.dref("sim/cockpit2/engine/actuators/throttle_ratio_all", THROTTLE)
        stop.wait(1.0)
    for _ in range(3):
        sim.dref(OV_THR, 0)
        time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3491)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--record-only", type=float, default=0.0,
                    help="record position for this many seconds after GO and fly nothing (dry run)")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.abspath(a.src))
    from fixgw import netfix

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    def stopped():
        return os.path.exists(os.path.join(out, "STOP"))

    stop = threading.Event()
    fix = None
    for _ in range(90):                 # netfix may listen after the unit is up
        try:
            fix = netfix.Client("127.0.0.1", a.netfix_port)
            if fix.connect() or fix.isConnected():
                break
            fix.disconnect()
            fix = None
            time.sleep(1.0)
            continue
        except Exception:
            fix = None
            time.sleep(1.0)
    if fix is None:
        mark("FAILED", "no netfix on 127.0.0.1:%d" % a.netfix_port)
        return 1
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    f32 = F32(a.xp, a.xp_port, os.path.join(out, "f32.jsonl"))
    f32_thread = threading.Thread(target=f32.run, args=(stop,), daemon=True)
    f32_thread.start()
    pos = PosBus(netfix, a.netfix_port, os.path.join(out, "posbus.jsonl"))
    flight = Pos(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    # The hold: X-Plane answers (paused), the gateway offers AP, and RPOS
    # position is on the bus.
    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        lat = flight.read("GPS1LAT")
        offered = a.record_only or "AP" in (flight.bus.get("APCAPS") or "").split(",")
        if (v and sim.age() < 2.0 and offered
                and lat[0] not in (None, "0.0") and "o" not in str(lat[1])):
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no AP or no GPS1LAT in 600 s: %s %s" % (
            json.dumps(flight.state()), flight.read("GPS1LAT")))
        return 1
    mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "GPS1LAT": flight.read("GPS1LAT"),
                              "thr": sim.get().get("thr"), "paused": sim.get().get("paused")}))
    flight.log("READY", flight.read("GPS1LAT"))
    while not os.path.exists(os.path.join(out, "GO")):
        if stopped():
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    flight.log("GO")
    hand = threading.Event()
    thr = None
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    idle = sim.get().get("thr", 1.0) < 0.3
    flight.log("throttle", sim.get().get("thr"), "held" if idle else "left on the hardware axis")
    if idle:
        thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
        thr.start()
    try:
        if a.record_only:
            flight.tag("record_only")
            t1 = time.time()
            time.sleep(a.record_only)
            flight.record("record_only", t0=round(t1, 3), t1=round(time.time(), 3), result="RECORDED")
        else:
            flight.run()
    finally:
        flight.stop.set()
        hand.set()
        if thr is not None:
            thr.join(3.0)
            flight.log("throttle handed back (%s 0)" % OV_THR)
        time.sleep(1.0)
        stop.set()
        f32_thread.join(3.0)
        pos.close()
        mark("DONE", json.dumps(flight.results[-1] if flight.results else {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
