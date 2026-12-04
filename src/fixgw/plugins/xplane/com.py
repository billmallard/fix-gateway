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
of their names, ``COMACTNAMEd`` and ``COMSTDNAMEd``.

The pilot asks; the radio decides.  The panel never writes the frequencies:

- ``COMACTFREQSETd`` and ``COMSTDFREQSETd`` (kHz, 0 ignored) tune the active
  and the standby side.  Each is written to the sim's frequency.
- ``COMCMDd`` is the radio's command channel, ``"<seq> VERB [arg]"`` as
  ``FPLCMD`` is.  ``SWAP`` exchanges active and standby, with X-Plane's own
  flip-flop command.  Any other verb, or a line that does not parse, is
  refused and logged.
- ``COMACTNAMESETd`` names an active tune, as the contract says: written
  with ``COMACTFREQSETd`` (within ``NAME_PAIR_S``, either order, as
  pyEfis's frequency lists write the two), it becomes ``COMACTNAMEd``.

X-Plane names nothing, so the adapter keeps each name with its frequency:
the name moves to standby on a swap, and shows only while the sim reports
that frequency on that side.  A frequency tuned any other way (the knob,
X-Plane's own panel) has no name, and its name key is written empty.

A request outside 118.000-137.000 MHz is refused and logged, not sent: an
int key stores a list entry of 122.900 as 122, and the sim would take it.

A request is taken from the write itself (a database callback), not from a
change of value, so the same frequency asked for twice is tuned twice and
two SWAP commands are two swaps.  The callback only queues it: the requests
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
    ("COMCMD1", 1, "cmd"),
    ("COMACTNAMESET1", 1, "name"),
    ("COMACTFREQSET2", 2, "act"),
    ("COMSTDFREQSET2", 2, "std"),
    ("COMCMD2", 2, "cmd"),
    ("COMACTNAMESET2", 2, "name"),
)

FRESH_S = 1.0       # both datarefs heard within this, or nothing is published
MHZ_MIN = 118.0     # COMACTFREQd's and COMSTDFREQd's range, MHz
MHZ_MAX = 137.0
KHZ_MIN = 118000    # the band a request must fall in, kHz
KHZ_MAX = 137000
NAME_PAIR_S = 1.0   # a name written this close to an active tune names it


def _coalesce(pending):
    """`pending` with each standby tune dropped when a newer standby tune for
    the same radio follows it before that radio's next command."""
    out = []
    for i, (radio, kind, value) in enumerate(pending):
        if kind == "std":
            superseded = False
            for later_radio, later_kind, _v in pending[i + 1:]:
                if later_radio is not radio:
                    continue
                if later_kind == "cmd":
                    break
                if later_kind == "std":
                    superseded = True
                    break
            if superseded:
                continue
        out.append((radio, kind, value))
    return out


def _verb(line):
    """The verb of a ``"<seq> VERB [arg]"`` command, or None when the line
    does not parse (no seq, or no verb)."""
    parts = line.split()
    if len(parts) < 2:
        return None
    try:
        int(parts[0])
    except ValueError:
        return None
    return parts[1].upper()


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
        self.cmd_key = f"COMCMD{n}"
        self.drefs = {"act": ACT_DREF.format(n), "std": STD_DREF.format(n)}
        self.raw = {}
        self.heard = {}
        # Per side, [kHz, name]: the name a tune gave that frequency.
        self.names = {"act": [None, ""], "std": [None, ""]}
        # The last active tune sent, (kHz, clock), and the last name
        # written, (name, clock), which pair within NAME_PAIR_S.
        self.last_tune = None
        self.last_name = None

    def keys(self):
        return (self.act_key, self.std_key, self.act_name_key,
                self.std_name_key, self.act_set_key, self.std_set_key,
                self.cmd_key, f"COMACTNAMESET{self.n}")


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
            if kind == "cmd":
                if value:
                    self.requests.append((radio, kind, str(value)))
            elif kind == "name":
                self.requests.append((radio, kind, str(value or "")))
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
                # The name a tune gave this frequency, or none.
                khz, label = radio.names[name]
                text = label if khz == int(round(radio.raw[name] * self.scale)) else ""
                if self.parent.db_read(name_key)[0] != text:
                    # writes: COMACTNAME1, COMACTNAME2, COMSTDNAME1, COMSTDNAME2
                    self._set(name_key, text)

    def poll(self):
        """Run from the plugin loop: send the pilot's requests to the sim,
        oldest first.  A knob spun fast writes a standby tune per detent, so
        of the standby tunes queued for a radio between two of its commands
        only the newest is sent: the sim never replays a backlog of
        frequencies the pilot has already turned past.  Tunes are never
        merged across a SWAP, which moves the standby frequency to active:
        tune A, SWAP, tune B sends the newest tune before the SWAP, the SWAP,
        then B."""
        pending = []
        while self.requests:
            pending.append(self.requests.popleft())
        for radio, kind, value in _coalesce(pending):
            now = self.clock()
            if kind == "cmd":
                verb = _verb(value)
                if verb != "SWAP":
                    self.log.warning(
                        "xplane: COM%d command %r refused: SWAP is the only "
                        "command", radio.n, value)
                    continue
                self.send(cmnd_packet(SWAP_CMND.format(radio.n)))
                # The names go with their frequencies.
                radio.names["act"], radio.names["std"] = (
                    radio.names["std"], radio.names["act"])
                self.log.info("xplane: COM%d swap requested", radio.n)
                continue
            if kind == "name":
                radio.last_name = (value, now)
                tune = radio.last_tune
                if tune is not None and now - tune[1] <= NAME_PAIR_S:
                    radio.names["act"] = [tune[0], value]
                continue
            if not KHZ_MIN <= value <= KHZ_MAX:
                self.log.warning(
                    "xplane: COM%d %s request %d kHz refused: outside "
                    "%d-%d kHz", radio.n,
                    "active" if kind == "act" else "standby", value,
                    KHZ_MIN, KHZ_MAX)
                continue
            if kind == "act":
                radio.last_tune = (value, now)
                name = radio.last_name
                paired = name is not None and now - name[1] <= NAME_PAIR_S
                radio.names["act"] = [value, name[0] if paired else ""]
            else:
                radio.names["std"] = [value, ""]
            dref = radio.drefs[kind]
            self.send(struct.pack("<4sxf500s", b"DREF", value / self.scale,
                                  dref.encode("ascii")))
            self.log.info("xplane: COM%d %s tuned to %d kHz", radio.n,
                          "active" if kind == "act" else "standby", value)
