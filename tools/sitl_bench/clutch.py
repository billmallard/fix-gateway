#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  SITLBENCH1 (AER-8757, fix-gateway#662): the X-Plane bench's servo clutch.

"""The UDP relay between X-Plane, the bench gateway and the standing SITL.

X-Plane's network data output has one target (``X-Plane.prf`` slot 42, the
"IP of data receiver"), the bench's ``10.110.10.241:49001``. With the standing
SITL up, this relay holds that port instead of the gateway:

- every ``DATA`` packet from X-Plane goes to the gateway (moved to
  ``udp_in: 49011`` by the switch) and to SITL (``127.0.0.1:49005``, the
  AFC8b binary's port). Only DATA is copied: the gateway's RREF replies come
  to its own socket, as before. SITL's copy carries a mission time that does
  not stop while X-Plane is paused (``SitlClock``); the gateway's is as sent.
- SITL learns X-Plane's address from the first DATA packet's source, so it
  sends everything to ``127.0.0.1:49000``, which this relay holds too. From
  there, ``DSEL`` and ``RREF`` go on to X-Plane, and an RREF reply comes back
  to SITL. ``USEL`` never does: SITL de-selects every row it does not use,
  row 18 among them, and X-Plane would then stop sending the gateway its AOA
  (the rehearsal, 2026-12-23). Of SITL's ``DREF`` writes, only the yoke's three ratios
  and ``override_joystick`` ever reach X-Plane, and only while the clutch is
  in. Every other DREF is dropped: the pilot owns the throttle, the flaps and
  everything else (doc/flight_guidance.md 4.7).

**The clutch** is in while three things hold, each within ``STALE_S``: the
bus shows the inner loop engaged (``ILENG`` true, its flags clean); the
guidance computer's heartbeat moves (``APHBEAT``, bumped at 10 Hz and stopped
on AP LIMIT); and SITL writes the yoke. It is the bench's stand-in for the
clutch driver of doc/flight_guidance.md 9.5: engaged only on our own
engagement, released when the guidance computer's heartbeat stops (level 1),
when the inner loop's command stream stops (SITL stops writing, level 2), or
when the gateway goes quiet. When it comes out, the relay
writes ``override_joystick`` 0 itself, so X-Plane reads the pilot's yoke again
at once; it does the same when it starts and when it stops. Out, SITL writes
nothing to X-Plane, so with the autopilot off the bench flies exactly as it
does without SITL.

usage: clutch.py [--xplane HOST] [--status FILE]
"""
import argparse
import json
import os
import select
import socket
import struct
import threading
import time

XPLANE_PORT = 49000             # X-Plane's legacy receive port
DATA_IN = ("0.0.0.0", 49001)    # X-Plane's data output target (slot 42)
SITL_CMD = ("127.0.0.1", 49000)  # where SITL sends, having learned 127.0.0.1
SITL_DATA = ("127.0.0.1", 49005)  # the AFC8b binary's DATA port
GATEWAY_DATA = ("127.0.0.1", 49011)  # the bench gateway's udp_in with SITL up
NETFIX = ("127.0.0.1", 3490)

STALE_S = 0.5                   # ILENG and the yoke writes are fresh within this
POLL_S = 0.05                   # ILENG read at 20 Hz
STATUS_S = 1.0

OVERRIDE = "sim/operation/override/override_joystick"
YOKE = ("sim/joystick/yoke_roll_ratio",
        "sim/joystick/yoke_pitch_ratio",
        "sim/joystick/yoke_heading_ratio")
CLUTCHED = frozenset(YOKE + (OVERRIDE,))
PASSED = (b"DSEL", b"RREF")    # SITL's requests that reach X-Plane as sent; never USEL


def dref_packet(name, value):
    """X-Plane's DREF: "DREF", a pad byte, the float, the name in 500 bytes."""
    return struct.pack("<4sxf500s", b"DREF", float(value), name.encode("ascii"))


def dref_name(packet):
    """The dataref a DREF packet writes, or None for any other packet."""
    if len(packet) < 10 or packet[:4] != b"DREF":
        return None
    return packet[9:509].split(b"\0", 1)[0].decode("ascii", "replace")


class SitlClock:
    """The mission time SITL is sent in DATA row 1. SITL keeps its clock by
    it (ArduPilot ``SIM_XPlane.cpp``, ``Times``), and X-Plane stops it while
    paused, as xplane-bench holds every session, though DATA keeps coming.
    SITL's clock then ran at a quarter of wall time, and ArduPlane's 1 Hz
    heartbeat came 2.6 to 5.2 s apart: older than the inner loop's
    ``HOLD_S``, so AP was not offered (ILCAPS2, AER-8907). A flight
    controller's clock never stops. So the time sent is X-Plane's own while
    it moves; once it has stood ``FROZEN_S``, wall time is added on."""

    FROZEN_S = 0.1          # X-Plane's time standing this long is a pause

    def __init__(self):
        self.offset = 0.0   # wall time added, s
        self.x = None       # X-Plane's last mission time
        self.x_at = None    # when it last moved

    def stamp(self, x, now):
        """The mission time to send for X-Plane's ``x``, received at ``now``."""
        if self.x is not None:
            extra = max(0.0, now - self.x_at - self.FROZEN_S)
            if x == self.x:
                return x + self.offset + extra
            self.offset += extra
        self.x, self.x_at = x, now
        return x + self.offset


TIMES_ROW = 1
MISSION = 4 + 2 * 4     # row 1's third float, after its code: SITL's data[3]


def restamp(packet, clock, now):
    """A DATA packet with row 1's mission time from ``clock``; any other
    packet as it came."""
    if packet[:4] != b"DATA":
        return packet
    out = bytearray(packet)
    for at in range(5, len(out) - 35, 36):
        if struct.unpack_from("<i", out, at)[0] == TIMES_ROW:
            x = struct.unpack_from("<f", out, at + MISSION)[0]
            struct.pack_into("<f", out, at + MISSION, clock.stamp(x, now))
    return bytes(out)


def eng_reading(reply):
    """True when a netfix ``@rILENG`` reply shows the inner loop engaged with
    its old, bad and fail flags clear; False for anything else."""
    parts = reply.strip().split(";")
    if len(parts) != 3 or parts[0] != "@rILENG":
        return False
    flags = parts[2]
    return parts[1] == "True" and len(flags) == 5 and flags[1:4] == "000"


def heartbeat(reply):
    """APHBEAT's value from a netfix ``@rAPHBEAT`` reply with its old, bad
    and fail flags clear; None for anything else."""
    parts = reply.strip().split(";")
    if len(parts) != 3 or parts[0] != "@rAPHBEAT":
        return None
    flags = parts[2]
    if len(flags) != 5 or flags[1:4] != "000":
        return None
    return parts[1]


def fresh(now, t, stale_s=STALE_S):
    return t is not None and now - t <= stale_s


def clutch_in(now, eng_t, hb_t, yoke_t, stale_s=STALE_S):
    """The clutch rule. ``eng_t`` is when ILENG last read engaged, ``hb_t``
    when APHBEAT last moved, ``yoke_t`` when SITL last wrote a yoke ratio;
    None for never."""
    return fresh(now, eng_t, stale_s) and fresh(now, hb_t, stale_s) \
        and fresh(now, yoke_t, stale_s)


def route_from_sitl(packet, engaged):
    """What one packet from SITL becomes: ``("xplane", packet)``,
    ``("yoke", packet)`` (a yoke write, passed: the clutch is in),
    ``("held", name)`` (a clutched write while out) or ``("drop", why)``."""
    name = dref_name(packet)
    if name is not None:
        if name not in CLUTCHED:
            return ("drop", name)
        if not engaged:
            return ("held", name)
        return ("yoke", packet)
    if packet[:4] in PASSED:
        return ("xplane", packet)
    return ("drop", packet[:4].decode("ascii", "replace"))


class EngReader(threading.Thread):
    """Reads ILENG and APHBEAT over netfix at 20 Hz: ``eng_t`` is the last
    time ILENG read engaged, ``hb_t`` the last time APHBEAT moved. Any
    failure (no gateway, a stale reply) just stops the clocks."""

    def __init__(self, addr=NETFIX):
        super().__init__(daemon=True)
        self.addr = addr
        self.eng_t = None
        self.hb_t = None
        self.hb = None
        self.stop = False

    def run(self):
        while not self.stop:
            try:
                with socket.create_connection(self.addr, timeout=1.0) as s:
                    f = s.makefile("rwb", buffering=0)
                    while not self.stop:
                        s.sendall(b"@rILENG\n@rAPHBEAT\n")
                        eng = f.readline().decode("ascii", "replace")
                        hb = f.readline().decode("ascii", "replace")
                        if not eng or not hb:
                            break
                        now = time.monotonic()
                        if eng_reading(eng):
                            self.eng_t = now
                        value = heartbeat(hb)
                        if value is not None and value != self.hb:
                            if self.hb is not None:
                                self.hb_t = now
                            self.hb = value
                        time.sleep(POLL_S)
            except OSError:
                pass
            time.sleep(1.0)


class Relay:
    def __init__(self, xplane_host, status=None, data_in=DATA_IN, sitl_cmd=SITL_CMD,
                 sitl_data=SITL_DATA, gateway_data=GATEWAY_DATA, netfix=NETFIX,
                 xplane_port=XPLANE_PORT):
        self.xplane = (xplane_host, xplane_port)
        self.sitl_data = sitl_data
        self.gateway_data = gateway_data
        self.status_path = status
        self.data_sock = self._bind(data_in)
        self.sitl_sock = self._bind(sitl_cmd)
        self.up_sock = self._bind(("0.0.0.0", 0))   # to X-Plane; RREF replies
        self.eng = EngReader(netfix)
        self.engaged = False
        self.yoke_t = None
        self.data_t = None
        self.clock = SitlClock()
        self.counts = {"data": 0, "yoke": 0, "held": 0, "dropped": 0, "passed": 0}
        self.dropped_names = set()
        self.events = []

    @staticmethod
    def _bind(addr):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(addr)
        return s

    def say(self, text):
        line = time.strftime("%H:%M:%SZ ", time.gmtime()) + text
        print("clutch: " + line, flush=True)
        self.events = (self.events + [line])[-20:]

    def release(self, why):
        """Clutch out: the pilot's yoke back at once, three times over UDP."""
        for _ in range(3):
            self.up_sock.sendto(dref_packet(OVERRIDE, 0), self.xplane)
        self.say("out (%s): override_joystick 0 sent" % why)

    def write_status(self, now):
        if not self.status_path:
            return
        st = {"clutch": "in" if self.engaged else "out",
              "data_age_s": None if self.data_t is None else round(now - self.data_t, 2),
              "yoke_age_s": None if self.yoke_t is None else round(now - self.yoke_t, 2),
              "ileng_age_s": None if self.eng.eng_t is None else round(now - self.eng.eng_t, 2),
              "aphbeat_age_s": None if self.eng.hb_t is None else round(now - self.eng.hb_t, 2),
              "counts": self.counts, "dropped": sorted(self.dropped_names),
              "events": self.events, "t": time.time()}
        tmp = self.status_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, self.status_path)

    def step(self, now):
        """Re-evaluate the clutch; act on a change."""
        want = clutch_in(now, self.eng.eng_t, self.eng.hb_t, self.yoke_t)
        if want and not self.engaged:
            self.engaged = True
            self.say("in: ILENG engaged, APHBEAT moving, SITL writing the yoke")
        elif self.engaged and not want:
            self.engaged = False
            why = [w for w, t in (("ILENG not engaged", self.eng.eng_t),
                                  ("APHBEAT stopped", self.eng.hb_t),
                                  ("SITL stopped writing", self.yoke_t))
                   if not fresh(now, t)]
            self.release(", ".join(why))

    def run(self, stop=lambda: False):
        self.eng.start()
        self.release("start")
        next_status = 0.0
        try:
            while not stop():
                ready, _, _ = select.select([self.data_sock, self.sitl_sock, self.up_sock],
                                            [], [], POLL_S)
                now = time.monotonic()
                for s in ready:
                    try:
                        packet, _addr = s.recvfrom(65535)
                    except OSError:
                        continue
                    if s is self.data_sock:
                        if packet[:4] == b"DATA":
                            self.data_t = now
                            self.counts["data"] += 1
                            self.data_sock.sendto(packet, self.gateway_data)
                            self.sitl_sock.sendto(restamp(packet, self.clock, now),
                                                  self.sitl_data)
                    elif s is self.up_sock:
                        if packet[:4] == b"RREF":     # SITL's version request
                            self.sitl_sock.sendto(packet, self.sitl_data)
                    else:
                        self._from_sitl(packet, now)
                self.step(now)
                if now >= next_status:
                    self.write_status(now)
                    next_status = now + STATUS_S
        finally:
            self.eng.stop = True
            self.engaged = False
            self.release("stop")
            self.write_status(time.monotonic())

    def _from_sitl(self, packet, now):
        name = dref_name(packet)
        if name in YOKE:
            self.yoke_t = now
        kind, what = route_from_sitl(packet, self.engaged)
        if kind in ("xplane", "yoke"):
            self.up_sock.sendto(packet, self.xplane)
            self.counts["yoke" if kind == "yoke" else "passed"] += 1
        elif kind == "held":
            self.counts["held"] += 1
        else:
            self.counts["dropped"] += 1
            if what not in self.dropped_names:
                self.dropped_names.add(what)
                self.say("dropped from SITL: %s (never sent to X-Plane)" % what)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
    ap.add_argument("--status", default=None, help="write the clutch state here each second")
    a = ap.parse_args()
    import signal
    flag = {"stop": False}

    def on_term(*_):
        flag["stop"] = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    Relay(a.xplane, status=a.status).run(stop=lambda: flag["stop"])


if __name__ == "__main__":
    main()
