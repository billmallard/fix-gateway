#  Copyright (c) 2026 Bill Mallard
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

"""X-Plane as the ADF receiver (ADF1, AER-6955).

The ADF key block is roadmap 9.1's (ratified 2026-11-27). On the sim bench
X-Plane is the receiver, so this adapter is the one writer of ``ADF1RB`` and
``ADF1MODE``, and it echoes the receiver's active frequency into
``ADF1FREQ``. ``ADF1BRG`` is not written here: the compute plugin derives it
from ``HEAD`` and ``ADF1RB``.

A plain ``datarefs:`` row cannot do this, for two reasons:

- **The bearing's flags come from other datarefs.** ``ADF1RB`` is ``fail``
  while the receiver is OFF or in ANT, where it measures no bearing, and
  ``bad`` while no station is received. X-Plane's own relative bearing
  carries no flag at all.
- **The frequency goes both ways.** A pilot's tune is written to the sim, and
  the sim's frequency is the active one the bus shows. A plain read and a
  plain write of one key would copy a reply in flight over the pilot's tune
  and then send the old frequency back to the sim. As with the autopilot
  adapter's targets, a tune is held on the bus until the sim shows it or
  ``TUNE_SETTLE_S`` passes.
- **The mode goes both ways too.** Roadmap 9.1 has the pilot request a mode
  through the receiver: a pilot's ``ADF1MODE`` (ANT, ADF, BFO, ADF3) is sent
  to the sim's power switch and held the same way, and the sim's position is
  the mode the bus shows.

Nothing is written while X-Plane is silent, so the keys go old by their own
tol. Every dataref name is in X-Plane's ``DataRefs.txt``; their units on the
running sim are checked on the bench (see the PR).
"""
import struct
import time

from fixgw.plugins.xplane.adapter import XplaneAdapter

# First RREF request index. The plugin's ``datarefs:`` count up from 1000 and
# the autopilot adapter's from 2000, so the ranges never meet.
ADF_RREF_BASE = 3000

DATAREFS = (
    ("rb", "sim/cockpit2/radios/indicators/adf1_relative_bearing_deg"),
    ("freq", "sim/cockpit2/radios/actuators/adf1_frequency_hz"),
    # 0 off, 1 antenna, 2 on, 3 tone, 4 test.
    ("power", "sim/cockpit2/radios/actuators/adf1_power"),
    # The first byte of the received station's ident: 0 while no NDB is heard.
    ("ident0", "sim/cockpit2/radios/indicators/adf1_nav_id[0]"),
)
FREQ_DREF = "sim/cockpit2/radios/actuators/adf1_frequency_hz"
POWER_DREF = "sim/cockpit2/radios/actuators/adf1_power"

# X-Plane's adf1_power onto ADF1MODE (0 OFF, 1 ANT, 2 ADF, 3 BFO). Its
# "tone" is the BFO. "test" (4) has no ADF1MODE value: the mode is written
# failed, and the bearing with it.
MODES = {0: 0, 1: 1, 2: 2, 3: 3}
BEARING_MODES = (2, 3)        # ADF and BFO measure a bearing; OFF and ANT do not

KEYS = ("ADF1RB", "ADF1MODE", "ADF1FREQ")
FRESH_S = 1.0           # every dataref heard within this, or nothing is published
TUNE_SETTLE_S = 2.0     # a tune the sim has not shown by now is let go
TUNE_EPS = 0.25         # kHz: half the 0.5 kHz step


class Adf(XplaneAdapter):
    """``parent`` is the plugin (db_read / db_get_item / log), ``send(packet)``
    puts one UDP packet on the wire to X-Plane, and ``clock`` is a monotonic
    clock in seconds, replaceable for tests.

    ``frequency_scale`` turns X-Plane's ``adf1_frequency_hz`` into kHz."""

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.scale = float(config.get("frequency_scale", 1.0))
        self.refs = {ADF_RREF_BASE + i: name
                     for i, (name, _dref) in enumerate(DATAREFS)}
        self.raw = {}
        self.heard = {}             # name -> clock time of the last reply
        self.tune_fix = None        # the frequency the bus showed last pass
        self.tune_pending = None    # (kHz, clock time sent) of the pilot's tune
        self.mode_fix = None        # the mode the bus showed last pass
        self.mode_pending = None    # (mode, clock time sent) of the pilot's request
        self.enabled = self._keys_present()

    def _keys_present(self):
        missing = []
        for key in KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "xplane: ADF adapter off: the database has no %s (roadmap "
                "9.1's ADF block, database/ahrs.yaml)", ", ".join(missing))
            return False
        return True

    def _read(self, key):
        v = self.parent.db_read(key)
        return v[0] if isinstance(v, tuple) else v

    def _set(self, key, value, bad=False, fail=False):
        """One write of the value and every flag, so a cleared fault clears."""
        self.parent.db_get_item(key).set(
            0.0 if fail else value, old=False, bad=bad, fail=fail,
            secfail=False)

    def subscriptions(self):
        """(index, dataref) pairs to subscribe over RREF."""
        if not self.enabled:
            return []
        return [(ADF_RREF_BASE + i, dref)
                for i, (_name, dref) in enumerate(DATAREFS)]

    def feed(self, index, value):
        """Take one RREF (index, value). Returns False for another index."""
        name = self.refs.get(index)
        if name is None:
            return False
        self.raw[name] = float(value)
        self.heard[name] = self.clock()
        return True

    def fresh(self, now=None):
        now = self.clock() if now is None else now
        return (len(self.heard) == len(DATAREFS)
                and all(now - t <= FRESH_S for t in self.heard.values()))

    def publish(self):
        """Write the receiver's state from the latest replies, if fresh."""
        if not self.enabled:
            return
        now = self.clock()
        if not self.fresh(now):
            return
        raw = self.raw
        # As with the tune: a request not yet sent is sent before the sim's
        # mode is copied over it.
        self._mode_to_sim(now)
        mode = MODES.get(int(round(raw["power"])))
        self._mode_from_sim(mode, now)
        # The bearing follows the mode the sim is in, not the one requested.
        if mode in BEARING_MODES:
            self._set("ADF1RB", raw["rb"] % 360.0,
                      bad=int(round(raw["ident0"])) == 0)
        else:
            self._set("ADF1RB", 0.0, fail=True)
        # A tune not yet sent wins over a sim frequency that moved at the same
        # time: send it first, so it is pending before the sim is read.
        self._tune_to_sim(now)
        self._tune_from_sim(now)

    def poll(self):
        """Run from the plugin loop: send a pilot's tune without waiting for
        the next reply."""
        if self.enabled and self.fresh():
            now = self.clock()
            self._tune_to_sim(now)
            self._mode_to_sim(now)

    def _mode_to_sim(self, now):
        """A mode the pilot requested on the bus is written to the sim."""
        if self.mode_fix is None:
            return                  # the sim's mode has not been read yet
        value = int(round(float(self._read("ADF1MODE"))))
        if value == self.mode_fix:
            return
        self.mode_fix = value
        self.mode_pending = (value, now)
        self.send(struct.pack("<4sxf500s", b"DREF", float(value),
                              POWER_DREF.encode("ascii")))
        self.log.info("xplane: ADF1 mode %d requested", value)

    def _mode_from_sim(self, mode, now):
        """The sim's mode is copied to the bus, unless a request is still on
        its way to the sim. The test position (no ``ADF1MODE`` value) is
        written failed."""
        if self.mode_pending is not None:
            value, sent = self.mode_pending
            if mode == value:
                self.mode_pending = None
            elif now - sent < TUNE_SETTLE_S:
                return              # the sim has not followed yet
            else:
                self.mode_pending = None
                self.log.info("xplane: ADF1 mode %d not taken, the sim is in "
                              "%s", value, mode)
        if mode is None:
            self._set("ADF1MODE", 0, fail=True)
        else:
            self._set("ADF1MODE", mode)
        self.mode_fix = int(round(float(self._read("ADF1MODE"))))

    def _tune_to_sim(self, now):
        """A frequency the pilot changed on the bus is written to the sim."""
        if self.tune_fix is None:
            return                  # the sim's frequency has not been read yet
        value = float(self._read("ADF1FREQ"))
        if abs(value - self.tune_fix) < TUNE_EPS:
            return
        self.tune_fix = value
        self.tune_pending = (value, now)
        self.send(struct.pack("<4sxf500s", b"DREF", value / self.scale,
                              FREQ_DREF.encode("ascii")))
        self.log.info("xplane: ADF1 tuned to %.1f kHz", value)

    def _tune_from_sim(self, now):
        """The sim's active frequency is copied to the bus, unless a tune is
        still on its way to the sim."""
        sim = self.raw["freq"] * self.scale
        if self.tune_pending is not None:
            value, sent = self.tune_pending
            if abs(sim - value) < TUNE_EPS:
                self.tune_pending = None
            elif now - sent < TUNE_SETTLE_S:
                return              # the sim has not followed yet
            else:
                self.tune_pending = None
                self.log.info("xplane: ADF1 tune %.1f kHz not taken, the sim "
                              "holds %.1f kHz", value, sim)
        self._set("ADF1FREQ", sim)
        # Read back: the database clamps to 190.0-1799.5, and the clamped
        # value is what a later pilot change is measured from.
        self.tune_fix = float(self._read("ADF1FREQ"))
