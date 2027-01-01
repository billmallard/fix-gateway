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

"""X-Plane as the audio panel's mixer (AUD1, AER-7360).

The keys are ``database/audio_panel.yaml``'s and the model is the AUD0 brief,
``doc/audio_panel_keys.md``, section 7.2.  The ``audio`` plugin owns the
state; X-Plane stands in for the mixer, and the mixer has no controls of its
own.  So this is a sink with a read-back, not the echo rule:

- **The block.**  When ``AUDSEQ`` moves, the adapter reads stations 1 and 2's
  state and sends it to X-Plane's pilot and copilot audio panels: the mic
  select (``audio_com_selection``, 6 COM1, 7 COM2; the copilot's
  ``audio_com_selection_man_copilot``) and each receiver's listen switch,
  with the value of ``AUDh<source>`` (AUD0d retired the ``AUDhRX`` layer
  over them, so the key is what the seat hears).  A mic select of 0
  is not sent: X-Plane has no "none".  ``audio_selection_com_auto`` (and the
  copilot's) is held at 0, so X-Plane changes no listen switch on its own.
- **The read-back.**  The same datarefs come back over RREF.  When every
  one of them, heard after the block was sent, matches the block, the
  adapter writes that ``AUDSEQ`` to ``AUDACK``.  It never writes ``AUDACK``
  from what it sent.
- **A click in the sim's cockpit is undone.**  A dataref heard off a block
  X-Plane had confirmed writes ``AUDACK`` 0 at once, so ``AUDPATH`` reads NOT
  APPLIED.  One that stays off for ``SETTLE_S`` is sent again, and logged
  once.  The read-back writes ``AUDSEQ`` to ``AUDACK`` again once X-Plane
  holds the block.
- ``AUDMIXER`` is written 3 (SIM) while X-Plane answers.

Stations 3 to 8, isolation, the intercom, the levels, the alerts and the
AUX input (AUD0e) are gateway state only: X-Plane models none of them.  An
AUX change moves ``AUDSEQ`` and sends an unchanged block, which the
read-back acknowledges as any other.  Nothing is sent or written
until the ``audio`` plugin has written ``AUDSEQ``, so with that plugin off
X-Plane's panels are the sim's own.  Every dataref is in Laminar's dataref
list (``doc/evidence/aer-7292-aud0/audio_datarefs.txt``); the copilot's are
X-Plane 12.0 and later.
"""
import struct
import time

import fixgw.database as database
from fixgw.plugins.xplane.adapter import XplaneAdapter

# First RREF request index: the plugin's datarefs count from 1000, the
# autopilot's from 2000, the ADF's from 3000 and the COM radios' from 4000.
AUDIO_RREF_BASE = 5000
DREF = "sim/cockpit2/radios/actuators/"

# Each X-Plane audio panel, by station: field -> dataref.  "AUTO" is the
# panel's com-auto switch, held at 0; "MIC" the mic select; the rest the
# receiver listens, named as the AUDh<source> keys are.
PANELS = {
    1: (
        ("AUTO", "audio_selection_com_auto"),
        ("MIC", "audio_com_selection"),
        ("COM1", "audio_selection_com1"),
        ("COM2", "audio_selection_com2"),
        ("NAV1", "audio_selection_nav1"),
        ("NAV2", "audio_selection_nav2"),
        ("ADF1", "audio_selection_adf1"),
        ("MKR", "audio_marker_enabled"),
    ),
    2: (
        ("AUTO", "audio_selection_com_auto_copilot"),
        ("MIC", "audio_com_selection_man_copilot"),
        ("COM1", "audio_selection_com1_copilot"),
        ("COM2", "audio_selection_com2_copilot"),
        ("NAV1", "audio_selection_nav1_copilot"),
        ("NAV2", "audio_selection_nav2_copilot"),
        ("ADF1", "audio_selection_adf1_copilot"),
        ("MKR", "audio_marker_enabled_copilot"),
    ),
}
RECEIVERS = ("COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR")
MIC_VALUES = {1: 6, 2: 7}       # AUDhMIC onto X-Plane's com selection
SEND_ORDER = {"AUTO": 0, "MIC": 1}  # the rest after these

FRESH_S = 1.0           # a dataref heard within this is X-Plane answering
SETTLE_S = 1.0          # a dataref heard off the block this long is sent again, no more often
MIXER_PERIOD_S = 0.5    # AUDMIXER is written this often while X-Plane answers


def audio_enabled(config, preferences):
    """Whether the adapter runs: the block's own ``enabled``, or, with none,
    a top-level ``audio_mixer: xplane`` in the preferences (config-pull's)."""
    on = (config or {}).get("enabled")
    if on is None:
        return str((preferences or {}).get("audio_mixer") or "").strip().lower() == "xplane"
    return on is True


class Audio(XplaneAdapter):
    """``parent`` is the plugin (db_read / db_get_item / db_write / log),
    ``send(packet)`` puts one UDP packet on the wire to X-Plane, and
    ``clock`` is a monotonic clock in seconds, replaceable for tests.

    ``stations`` lists the X-Plane panels driven, [1, 2] by default (the
    copilot's needs X-Plane 12)."""

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        h = database.variables.get("h", 0)
        wanted = [s for s in config.get("stations", (1, 2)) if s in PANELS]
        self.stations = [s for s in wanted if s <= h]
        self.enabled = bool(self.stations) and self._keys_present()
        self.refs = {}          # RREF index -> (station, field)
        self.drefs = {}         # RREF index -> dataref
        index = AUDIO_RREF_BASE
        for s in self.stations:
            for field, name in PANELS[s]:
                self.refs[index] = (s, field)
                self.drefs[index] = DREF + name
                index += 1
        self.raw = {}           # index -> the value X-Plane last reported
        self.heard = {}         # index -> clock time of that report
        self.seq = None         # the AUDSEQ whose block was sent
        self.target = {}        # index -> the value the block holds
        self.sent = {}          # index -> clock time it was last sent
        self.block_sent = None  # clock time the block was sent
        self.off_since = {}     # index -> clock time X-Plane was first heard off the block
        self.differs_logged = set()
        self.mixer_written = None
        self.acked = None       # the AUDSEQ last written to AUDACK

    def _keys_present(self):
        keys = ["AUDSEQ", "AUDACK", "AUDMIXER"]
        keys += ["AUD%d%s" % (s, f) for s in self.stations for f in ("MIC",) + RECEIVERS]
        missing = []
        for key in keys:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "xplane: audio adapter off: the database has no %s "
                "(database/audio_panel.yaml)", ", ".join(missing[:4]))
            return False
        return True

    def _read(self, key):
        v = self.parent.db_read(key)
        return v[0] if isinstance(v, tuple) else v

    def subscriptions(self):
        """(index, dataref) pairs to subscribe over RREF."""
        return sorted(self.drefs.items())

    def feed(self, index, value):
        """Take one RREF (index, value).  Returns False for another index."""
        if index not in self.refs:
            return False
        self.raw[index] = float(value)
        self.heard[index] = self.clock()
        return True

    def answering(self, now=None):
        now = self.clock() if now is None else now
        return (len(self.heard) == len(self.refs)
                and all(now - t <= FRESH_S for t in self.heard.values()))

    def block(self):
        """index -> value for the state on the bus now."""
        state = {}
        for s in self.stations:
            state[(s, "AUTO")] = 0
            mic = MIC_VALUES.get(self._read(f"AUD{s}MIC"))
            if mic is not None:      # 0, none, is not sent
                state[(s, "MIC")] = mic
            for name in RECEIVERS:
                state[(s, name)] = int(bool(self._read(f"AUD{s}{name}")))
        return {index: state[ref] for index, ref in self.refs.items() if ref in state}

    def _send(self, index, value):
        self.send(struct.pack("<4sxf500s", b"DREF", float(value),
                              self.drefs[index].encode("ascii")))
        self.sent[index] = self.clock()

    def _matches(self, index):
        return (index in self.raw
                and int(round(self.raw[index])) == self.target[index])

    def poll(self):
        """Run from the plugin loop: send the block when AUDSEQ moves, and
        send again a dataref X-Plane holds off the block."""
        if not self.parent.db_get_item("AUDSEQ").written:
            return              # the audio plugin is not running
        seq = self._read("AUDSEQ")
        now = self.clock()
        if seq != self.seq:
            self.seq = seq
            self.target = self.block()
            self.block_sent = now
            self.off_since.clear()
            self.differs_logged.clear()
            # The com-auto switches first, then the mic selects, then the
            # listens: a com selection turns its listen on in X-Plane, and
            # the block's listen must land after it.
            for index in sorted(self.target, key=lambda i: (SEND_ORDER.get(self.refs[i][1], 2), i)):
                self._send(index, self.target[index])
            return
        for index, since in list(self.off_since.items()):
            if now - since < SETTLE_S or now - self.sent[index] < SETTLE_S:
                continue
            value = self.target[index]
            s, field = self.refs[index]
            if index not in self.differs_logged:
                self.differs_logged.add(index)
                self.log.warning(
                    "xplane: audio station %d %s: X-Plane holds %s, the panel %d; sent again",
                    s, field, self.raw.get(index), value)
            self._send(index, value)

    def publish(self):
        """After an RREF packet: AUDMIXER while X-Plane answers, and AUDACK
        once X-Plane reports the whole block, heard after it was sent.  A
        dataref heard off a block X-Plane had confirmed writes AUDACK 0 at
        once; poll() sends it again once it has stayed off for SETTLE_S."""
        if self.seq is None:
            return
        now = self.clock()
        for index in self.target:
            if index not in self.heard or self.heard[index] <= self.block_sent:
                continue
            if self._matches(index):
                self.off_since.pop(index, None)
            else:
                self.off_since.setdefault(index, self.heard[index])
        if self.off_since and self.acked == self.seq:
            # X-Plane no longer holds the block it confirmed: the read-back
            # says so until it does again.
            self.parent.db_write("AUDACK", 0)
            self.acked = 0
        if not self.answering(now):
            return
        if self.mixer_written is None or now - self.mixer_written >= MIXER_PERIOD_S:
            self.parent.db_write("AUDMIXER", 3)
            self.mixer_written = now
        if self.acked == self.seq:
            return
        if all(self._matches(i) and self.heard[i] > self.block_sent for i in self.target):
            self.parent.db_write("AUDACK", self.seq)
            self.acked = self.seq
