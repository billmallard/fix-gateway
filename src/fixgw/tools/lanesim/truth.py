#  Copyright (c) 2026 MakerPlane contributors
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""Truth sources for the lane rig: what the aircraft is really doing.

A truth source answers ``sample(t)`` with a dict of CHANNELS at t seconds
into the run.  Every lane's sensor emulator reads the same truth, so with no
fault the lanes agree, and a fault on one lane is the only difference.

``SyntheticTruth`` is a flight profile computed from t, so a run needs no
simulator and repeats exactly.  ``XPlaneTruth`` reads X-Plane's datarefs over
RREF.  It only ever sends RREF subscriptions: nothing is written to the sim.
"""

import math
import socket
import struct
import threading
import time

# Channel -> unit.  Angles in degrees, speeds in knots, altitudes in feet.
CHANNELS = {
    "pitch": "deg",  # + nose up
    "roll": "deg",  # + right wing down
    "heading": "deg",  # true heading, 0-360
    "yaw_rate": "deg/s",  # + nose right
    "ias": "kt",
    "tas": "kt",
    "palt": "ft",  # ISA pressure altitude (29.92 inHg)
    "msl": "ft",  # geometric height above MSL
    "agl": "ft",  # height above the ground below
    "vs": "ft/min",
    "aoa": "deg",
    "oat": "degC",
    "alat": "g",  # lateral acceleration, + right
}


class SyntheticTruth:
    """A flight profile computed from t alone.

    ``steady``: every channel holds the value in ``values`` (or the default
    cruise), for encoding tests where nothing may move.

    ``gentle``: cruise with slow, smooth manoeuvring: bank +-15 deg over 60 s,
    pitch +-2 deg, airspeed +-5 kt and altitude +-200 ft, each on its own
    period so no two channels move in step.  The rates match what a pilot
    flies in a level cruise, not an aerobatic profile.
    """

    CRUISE = {
        "pitch": 2.0,
        "roll": 0.0,
        "heading": 90.0,
        "yaw_rate": 0.0,
        "ias": 110.0,
        "tas": 118.0,
        "palt": 4500.0,
        "msl": 4550.0,
        "agl": 4050.0,
        "vs": 0.0,
        "aoa": 4.0,
        "oat": 6.0,
        "alat": 0.0,
    }

    def __init__(self, profile="gentle", values=None):
        if profile not in ("steady", "gentle"):
            raise ValueError("unknown synthetic profile '{}'".format(profile))
        unknown = set(values or {}) - set(CHANNELS)
        if unknown:
            raise ValueError("unknown truth channel(s): {}".format(sorted(unknown)))
        self.profile = profile
        self.base = dict(self.CRUISE, **(values or {}))

    def start(self):
        pass

    def stop(self):
        pass

    def sample(self, t):
        v = dict(self.base)
        if self.profile == "steady":
            return v
        w_roll = 2 * math.pi / 60.0
        v["roll"] = 15.0 * math.sin(w_roll * t)
        v["pitch"] = self.base["pitch"] + 2.0 * math.sin(2 * math.pi * t / 23.0)
        v["ias"] = self.base["ias"] + 5.0 * math.sin(2 * math.pi * t / 37.0)
        v["tas"] = v["ias"] * self.base["tas"] / self.base["ias"]
        w_alt = 2 * math.pi / 90.0
        v["palt"] = self.base["palt"] + 200.0 * math.sin(w_alt * t)
        v["msl"] = self.base["msl"] + 200.0 * math.sin(w_alt * t)
        v["agl"] = self.base["agl"] + 200.0 * math.sin(w_alt * t)
        v["vs"] = 200.0 * w_alt * math.cos(w_alt * t) * 60.0
        # A coordinated turn: rate = g tan(bank) / V, heading its integral.
        v_ms = v["tas"] * 0.514444
        v["yaw_rate"] = math.degrees(9.80665 * math.tan(math.radians(v["roll"])) / v_ms)
        # Integral of the rate for the mean speed; close enough for a heading.
        v_mean = self.base["tas"] * 0.514444
        k = math.degrees(9.80665 / v_mean) * 15.0 * (math.pi / 180.0)
        v["heading"] = (self.base["heading"] + k * (1 - math.cos(w_roll * t)) / w_roll) % 360.0
        v["aoa"] = self.base["aoa"] + 0.5 * math.sin(2 * math.pi * t / 23.0)
        return v


# X-Plane 12 datarefs for each channel: (dataref, scale).  Read-only.
XPLANE_DATAREFS = {
    "pitch": ("sim/flightmodel/position/theta", 1.0),
    "roll": ("sim/flightmodel/position/phi", 1.0),
    "heading": ("sim/flightmodel/position/psi", 1.0),
    "yaw_rate": ("sim/flightmodel/position/R", 1.0),
    "ias": ("sim/flightmodel/position/indicated_airspeed", 1.0),
    "tas": ("sim/flightmodel/position/true_airspeed", 1.0 / 0.514444),
    "palt": ("sim/flightmodel2/position/pressure_altitude", 1.0),
    "msl": ("sim/flightmodel/position/elevation", 3.28084),
    "agl": ("sim/flightmodel/position/y_agl", 3.28084),
    "vs": ("sim/flightmodel/position/vh_ind_fpm", 1.0),
    "aoa": ("sim/flightmodel/position/alpha", 1.0),
    "oat": ("sim/weather/aircraft/temperature_ambient_deg_c", 1.0),
    "alat": ("sim/flightmodel/forces/g_side", 1.0),
}
RREF_BASE = 7300  # request indices, far from the xplane plugin's 1000+


class XPlaneTruth:
    """Truth from a running X-Plane, over RREF on its own UDP socket.

    Subscribes each channel's dataref at ``rate`` Hz and keeps the latest
    value.  ``sample(t)`` ignores t and returns the latest values: X-Plane is
    the clock.  ``age()`` is the seconds since the last packet, so a run can
    refuse to start, or flag, when the sim is not sending.

    Sends nothing but RREF requests (and the frequency-0 unsubscribes on
    stop), so it cannot change the sim.  Use a local port no other reader
    on the host binds.
    """

    def __init__(self, host, port=49000, local_port=49073, rate=20):
        self.addr = (host, int(port))
        self.rate = int(rate)
        self.values = {}
        self.last_rx = None
        self.packets = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", int(local_port)))
        self.sock.settimeout(0.2)
        self.index = {
            RREF_BASE + i: (ch, ref, scale)
            for i, (ch, (ref, scale)) in enumerate(sorted(XPLANE_DATAREFS.items()))
        }
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _subscribe(self, freq):
        for idx, (_ch, ref, _scale) in self.index.items():
            pkt = struct.pack("<4sxii400s", b"RREF", freq, idx, ref.encode("ascii"))
            self.sock.sendto(pkt, self.addr)

    def start(self):
        self._subscribe(self.rate)
        self._thread.start()

    def stop(self):
        self._stop = True
        self._thread.join(1)
        try:
            self._subscribe(0)
        finally:
            self.sock.close()

    def _run(self):
        resub = time.monotonic() + 5.0
        while not self._stop:
            # X-Plane drops subscriptions on a restart: renew them.
            if time.monotonic() > resub:
                self._subscribe(self.rate)
                resub = time.monotonic() + 5.0
            try:
                data, _ = self.sock.recvfrom(8192)
            except (socket.timeout, OSError):
                continue
            self.ingest(data)

    def ingest(self, data):
        if not data.startswith(b"RREF"):
            return
        body = data[5:]
        for off in range(0, len(body) - 7, 8):
            idx, value = struct.unpack_from("<if", body, off)
            if idx in self.index:
                ch, _ref, scale = self.index[idx]
                self.values[ch] = value * scale
        self.packets += 1
        self.last_rx = time.monotonic()

    def age(self):
        return None if self.last_rx is None else time.monotonic() - self.last_rx

    def sample(self, t):
        v = dict(self.values)
        if "heading" in v:
            v["heading"] %= 360.0
        return v


def from_spec(spec):
    """A truth source from a scenario's ``truth:`` block."""
    spec = dict(spec or {"source": "synthetic"})
    source = spec.pop("source", "synthetic")
    if source == "synthetic":
        return SyntheticTruth(spec.pop("profile", "gentle"), spec.pop("values", None))
    if source == "xplane":
        return XPlaneTruth(
            spec["host"],
            spec.get("port", 49000),
            spec.get("local_port", 49073),
            spec.get("rate", 20),
        )
    raise ValueError("unknown truth source '{}'".format(source))
