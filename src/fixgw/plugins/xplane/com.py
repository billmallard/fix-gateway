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

"""X-Plane as the COM radios (TESS6, AER-7228).

The keys are ``database/com_radio.yaml``'s, the contract the MGL V16 keys
started.  On the sim bench X-Plane is the radio, so this adapter is the one
writer of ``COMACTFREQd`` and ``COMSTDFREQd`` for each radio it keeps, and
of their names, which X-Plane does not have, so they are written empty.

The pilot asks; the radio decides.  The panel never writes the frequencies:

- ``COMACTFREQSETd`` and ``COMSTDFREQSETd`` (kHz, 0 ignored) tune the active
  and the standby side.  Each is written to the sim's frequency.
- ``COMSWAPd`` written True swaps them, with X-Plane's flip-flop command.

A request is taken from the write itself (a database callback), not from a
change of value, so the same frequency asked for twice is tuned twice and
two quick swaps are two swaps.  The callback only queues it: the requests
go to the sim from the plugin's loop.  The bus shows the new frequency when
the sim reports it, so a request the sim refuses never shows.

X-Plane has no transmit or receive state, volume, squelch or signal level
for a COM radio, so ``COMACTTXd``, ``COMACTRXd`` and the rest are not
written here, and go old by their own tol.  Nothing is written while
X-Plane is silent, so the frequencies go old too.  Every dataref and command
name is in X-Plane's ``DataRefs.txt`` and ``Commands.txt``; their units on
the running sim are checked on the bench (see the PR).
"""
import collections
import struct
import time

from fixgw.plugins.xplane.autopilot import cmnd_packet

# First RREF request index.  The plugin's ``datarefs:`` count up from 1000,
# the autopilot adapter's from 2000 and the ADF's from 3000.
COM_RREF_BASE = 4000
# X-Plane has two COM radios.
RADIOS = (1, 2)
# Each radio's frequency datarefs, in kHz with 8.33 kHz spacing (122800).
ACT_DREF = "sim/cockpit2/radios/actuators/com{}_frequency_hz_833"
STD_DREF = "sim/cockpit2/radios/actuators/com{}_standby_frequency_hz_833"
# X-Plane's own spelling.
SWAP_CMND = "sim/radios/com{}_standy_flip"

# The pilot's requests, one row per key: (key, radio, kind).  Spelled out,
# not built, so the writer register's scan sees the adapter take them.
REQUESTS = (
    ("COMACTFREQSET1", 1, "act"),
    ("COMSTDFREQSET1", 1, "std"),
    ("COMSWAP1", 1, "swap"),
    ("COMACTFREQSET2", 2, "act"),
    ("COMSTDFREQSET2", 2, "std"),
    ("COMSWAP2", 2, "swap"),
)

FRESH_S = 1.0       # both datarefs heard within this, or nothing is published
MHZ_MIN = 118.0     # COMACTFREQd's and COMSTDFREQd's range, MHz
MHZ_MAX = 137.0


class Radio:
    """One COM radio: its keys, and what the sim last said about it."""

    def __init__(self, n):
        self.n = n
        self.act_key = f"COMACTFREQ{n}"
        self.std_key = f"COMSTDFREQ{n}"
        self.act_name_key = f"COMACTNAME{n}"
        self.std_name_key = f"COMSTDNAME{n}"
        self.act_set_key = f"COMACTFREQSET{n}"
        self.std_set_key = f"COMSTDFREQSET{n}"
        self.swap_key = f"COMSWAP{n}"
        self.drefs = {"act": ACT_DREF.format(n), "std": STD_DREF.format(n)}
        self.raw = {}
        self.heard = {}

    def keys(self):
        return (self.act_key, self.std_key, self.act_name_key,
                self.std_name_key, self.act_set_key, self.std_set_key,
                self.swap_key)


class Com:
    """``parent`` is the plugin (db_read / db_get_item / db_callback_add /
    log), ``send(packet)`` puts one UDP packet on the wire to X-Plane, and
    ``clock`` is a monotonic clock in seconds, replaceable for tests.

    ``radios`` lists the COM radios kept (default both); ``frequency_scale``
    turns the sim's frequency datarefs into kHz."""

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.scale = float(config.get("frequency_scale", 1.0))
        self.radios = [Radio(n) for n in config.get("radios", RADIOS)
                       if n in RADIOS and self._keys_present(Radio(n))]
        self.refs = {}
        index = COM_RREF_BASE
        for radio in self.radios:
            for name in ("act", "std"):
                self.refs[index] = (radio, name)
                index += 1
        # (radio, kind, value) requests from the bus, in the order written.
        # The callbacks run on the writer's thread; the deque is the handoff.
        self.requests = collections.deque()
        self.callbacks = []
        kept = {radio.n: radio for radio in self.radios}
        for key, n, kind in REQUESTS:
            if n in kept:
                cb = self._request_callback(kept[n], kind)
                parent.db_callback_add(key, cb)
                self.callbacks.append((key, cb))

    @property
    def enabled(self):
        return bool(self.radios)

    def _keys_present(self, radio):
        missing = []
        for key in radio.keys():
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "xplane: COM%d adapter off: the database has no %s "
                "(database/com_radio.yaml)", radio.n, ", ".join(missing))
            return False
        return True

    def _request_callback(self, radio, kind):
        def callback(_key, value, _udata):
            value = value[0] if isinstance(value, tuple) else value
            if kind == "swap":
                if value is True:
                    self.requests.append((radio, kind, None))
            elif value:
                self.requests.append((radio, kind, int(value)))
        return callback

    def close(self):
        for key, cb in self.callbacks:
            try:
                self.parent.db_callback_del(key, cb)
            except Exception:
                pass
        self.callbacks = []

    def _set(self, key, value):
        """One write of the value and every flag, so a cleared fault clears."""
        self.parent.db_get_item(key).set(
            value, old=False, bad=False, fail=False, secfail=False)

    def subscriptions(self):
        """(index, dataref) pairs to subscribe over RREF."""
        return [(index, radio.drefs[name])
                for index, (radio, name) in self.refs.items()]

    def feed(self, index, value):
        """Take one RREF (index, value).  Returns False for another index."""
        entry = self.refs.get(index)
        if entry is None:
            return False
        radio, name = entry
        radio.raw[name] = float(value)
        radio.heard[name] = self.clock()
        return True

    def fresh(self, radio, now=None):
        now = self.clock() if now is None else now
        return (len(radio.heard) == 2
                and all(now - t <= FRESH_S for t in radio.heard.values()))

    def publish(self):
        """Write each radio's frequencies from the latest replies, if fresh.
        A frequency outside the key's range is written failed, not clamped
        onto the edge of the band."""
        now = self.clock()
        for radio in self.radios:
            if not self.fresh(radio, now):
                continue
            for name, key, name_key in (
                    ("act", radio.act_key, radio.act_name_key),
                    ("std", radio.std_key, radio.std_name_key)):
                mhz = radio.raw[name] * self.scale / 1000.0
                if MHZ_MIN <= mhz <= MHZ_MAX:
                    # writes: COMACTFREQ1, COMACTFREQ2, COMSTDFREQ1, COMSTDFREQ2
                    self._set(key, round(mhz, 3))
                else:
                    # writes: COMACTFREQ1, COMACTFREQ2, COMSTDFREQ1, COMSTDFREQ2
                    self.parent.db_get_item(key).set(
                        MHZ_MIN, old=False, bad=False, fail=True,
                        secfail=False)
                # X-Plane names no frequency.
                if self.parent.db_read(name_key)[0] != "":
                    # writes: COMACTNAME1, COMACTNAME2, COMSTDNAME1, COMSTDNAME2
                    self._set(name_key, "")

    def poll(self):
        """Run from the plugin loop: send the pilot's requests to the sim,
        oldest first."""
        while self.requests:
            radio, kind, value = self.requests.popleft()
            if kind == "swap":
                self.send(cmnd_packet(SWAP_CMND.format(radio.n)))
                self.log.info("xplane: COM%d swap requested", radio.n)
                continue
            dref = radio.drefs[kind]
            self.send(struct.pack("<4sxf500s", b"DREF", value / self.scale,
                                  dref.encode("ascii")))
            self.log.info("xplane: COM%d %s tuned to %d kHz", radio.n,
                          "active" if kind == "act" else "standby", value)
