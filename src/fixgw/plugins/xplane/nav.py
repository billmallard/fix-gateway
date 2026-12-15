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

"""X-Plane as the NAV radios (NAVR1, AER-7529).

The keys are the NAV block of ``database/ahrs.yaml`` (doc/nav_radio_keys.md),
the shape ``com.py`` proved for COM.  On the sim bench X-Plane is the radio,
so this adapter is the one writer of ``NAVnFREQ`` and ``NAVnSTDFREQ`` for each
radio it keeps, and of ``NAVnID``.

The pilot asks; the radio decides.  The panel never writes the frequencies:

- ``NAVnFREQSET`` and ``NAVnSTDFREQSET`` (kHz) tune the active and the
  standby side.  Each is written to the sim's frequency.  A request that is
  not a 50 kHz channel in 108000-117950 kHz is refused and logged, not sent;
  X-Plane cannot tune "no frequency", so 0 is refused too.
- ``NAVCMDn`` is the radio's command channel, ``"<seq> VERB [arg]"`` as
  ``COMCMDn`` is.  ``SWAP`` exchanges active and standby, with X-Plane's own
  flip-flop command.  Any other verb, or a line that does not parse, is
  refused and logged.

A request is taken from the write itself (a database callback), so the same
frequency asked for twice is tuned twice and two SWAP commands are two swaps.
The callback only queues it; the requests go to the sim from the plugin's
loop.

**Settling.**  The bus shows what the sim reports, never the request, so a
request the sim refuses never shows.  But a reply already in flight when a
request goes out still carries the sim's state from before it.  So a request
is held as pending until the sim shows it, or ``TUNE_SETTLE_S`` passes, and
while it is pending that side of the bus keeps the value it showed last:
it never shows a frequency the knob has already left, and a swap never shows
both sides on one frequency half-way.  A request the sim has not
shown by the settle time is let go and logged, and the sim's own value is
published.  A tune made in the sim, with nothing pending, shows at once.

**The ident.**  ``NAVnID`` is the ident of the station the receiver hears,
from ``navn_nav_id``, which X-Plane fills only while a station is received.
While it is empty the key is written empty and ``bad``.  The key carries a
decoded ident (AIM 1-1-3.c); on the sim bench X-Plane's received station
stands in for the decode.

Nothing is written while X-Plane is silent, so the keys go old by their tol.
Every dataref and command name is in X-Plane's ``DataRefs.txt`` and
``Commands.txt``; their units on the running sim are checked on the bench
(see the PR).
"""
import collections
import struct
import time

from fixgw import command_line
from fixgw.plugins.xplane.adapter import XplaneAdapter
from fixgw.plugins.xplane.autopilot import cmnd_packet
from fixgw.plugins.xplane.com import _coalesce
from fixgw.request_channel import RequestChannel

# First RREF request index.  The plugin's ``datarefs:`` count up from 1000,
# the autopilot adapter's from 2000, the ADF's from 3000, the COM radios'
# from 4000 and the audio panel's from 5000.
NAV_RREF_BASE = 6000
# X-Plane has two NAV radios.
RADIOS = (1, 2)
# The NAVCMDn verbs.
VERBS = ("SWAP",)
# Each radio's frequency datarefs, in 10 Hz units (11030 is 110.30 MHz).
ACT_DREF = "sim/cockpit2/radios/actuators/nav{}_frequency_hz"
STD_DREF = "sim/cockpit2/radios/actuators/nav{}_standby_frequency_hz"
# The received station's ident, one byte per element, 0 after the last.
# An ident has at most four characters.
ID_DREF = "sim/cockpit2/radios/indicators/nav{}_nav_id[{}]"
ID_BYTES = 4
# X-Plane's own spelling.
SWAP_CMND = "sim/radios/nav{}_standy_flip"

# The pilot's requests, one row per key: (key, radio, kind).  Spelled out,
# not built, so the writer register's scan sees the adapter take them.
REQUESTS = (
    ("NAV1FREQSET", 1, "act"),
    ("NAV1STDFREQSET", 1, "std"),
    ("NAVCMD1", 1, "cmd"),
    ("NAV2FREQSET", 2, "act"),
    ("NAV2STDFREQSET", 2, "std"),
    ("NAVCMD2", 2, "cmd"),
)

FRESH_S = 1.0        # every dataref heard within this, or nothing is published
TUNE_SETTLE_S = 2.0  # a request the sim has not shown by now is let go
KHZ_MIN = 108000     # the band a request must fall in, kHz
KHZ_MAX = 117950
KHZ_STEP = 50        # the channel spacing
MHZ_MIN = 108.0      # a report outside this is written failed
MHZ_MAX = 117.95
SIDES = ("act", "std")


def channel(khz):
    """True when ``khz`` is a NAV channel: 108000-117950, 50 kHz apart."""
    return KHZ_MIN <= khz <= KHZ_MAX and khz % KHZ_STEP == 0


class Radio:
    """One NAV radio: its keys, what the sim last said, and what is pending."""

    def __init__(self, n):
        self.n = n
        self.act_key = f"NAV{n}FREQ"
        self.std_key = f"NAV{n}STDFREQ"
        self.id_key = f"NAV{n}ID"
        self.drefs = {"act": ACT_DREF.format(n), "std": STD_DREF.format(n)}
        for i in range(ID_BYTES):
            self.drefs[f"id{i}"] = ID_DREF.format(n, i)
        self.raw = {}
        self.heard = {}
        # Per side, the kHz the bus showed last (None before the first pass).
        self.shown = {"act": None, "std": None}
        # Per side, (kHz expected, clock time sent) of a request on its way.
        self.pending = {"act": None, "std": None}
        # True while a swap is on its way: both sides then settle together,
        # so the bus never shows one side swapped and the other not.
        self.linked = False

    def keys(self):
        n = self.n
        return (self.act_key, self.std_key, self.id_key, f"NAV{n}FREQSET",
                f"NAV{n}STDFREQSET", f"NAVCMD{n}")

    def ident(self):
        """The ident X-Plane reports, or "" when no station is received."""
        chars = []
        for i in range(ID_BYTES):
            b = int(round(self.raw[f"id{i}"]))
            if b <= 0:
                break
            chars.append(chr(b) if 32 < b < 127 else "?")
        return "".join(chars)


class Nav(XplaneAdapter):
    """``parent`` is the plugin (db_read / db_get_item / db_callback_add /
    log), ``send(packet)`` puts one UDP packet on the wire to X-Plane, and
    ``clock`` is a monotonic clock in seconds, replaceable for tests.

    ``radios`` lists the NAV radios kept (default both); ``frequency_scale``
    turns the sim's frequency datarefs into kHz (10: they count 10 Hz)."""

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.scale = float(config.get("frequency_scale", 10.0))
        self.radios = [Radio(n) for n in config.get("radios", RADIOS)
                       if n in RADIOS and self._keys_present(Radio(n))]
        self.refs = {}
        index = NAV_RREF_BASE
        for radio in self.radios:
            for name in radio.drefs:
                self.refs[index] = (radio, name)
                index += 1
        # (radio, kind, value) requests from the bus, in the order written.
        # The callbacks run on the writer's thread; the deque is the handoff.
        self.requests = collections.deque()
        self.channel = RequestChannel(parent)
        kept = {radio.n: radio for radio in self.radios}
        for key, n, kind in REQUESTS:
            if n in kept:
                self.channel.listen(key, self._on_request(kept[n], kind))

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
                "xplane: NAV%d adapter off: the database has no %s "
                "(database/ahrs.yaml, NAVR1)", radio.n, ", ".join(missing))
            return False
        return True

    def _on_request(self, radio, kind):
        def queue(value):
            if kind == "cmd":
                if value:
                    self.requests.append((radio, kind, str(value)))
            else:
                self.requests.append((radio, kind, int(value)))
        return queue

    def close(self):
        self.channel.close()

    def written_keys(self):
        """Each kept radio's frequencies and ident: the NAV slot keys the
        sdr_vor plugin checks it does not share."""
        return {key for radio in self.radios
                for key in (radio.act_key, radio.std_key, radio.id_key)}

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
        return (len(radio.heard) == len(radio.drefs)
                and all(now - t <= FRESH_S for t in radio.heard.values()))

    # -- the sim to the bus --------------------------------------------------

    def publish(self):
        """Write each radio's frequencies and ident from the latest replies,
        if fresh."""
        now = self.clock()
        for radio in self.radios:
            if not self.fresh(radio, now):
                continue
            sim = {side: int(round(radio.raw[side] * self.scale))
                   for side in SIDES}
            if radio.linked:
                show = self._settle_swap(radio, sim, now)
            else:
                show = {side: self._settle(radio, side, sim[side], now)
                        for side in SIDES}
            for side, key in (("act", radio.act_key), ("std", radio.std_key)):
                self._write_freq(key, show[side])
                radio.shown[side] = show[side]
            ident = radio.ident()
            # writes: NAV1ID, NAV2ID
            self.parent.db_get_item(radio.id_key).set(
                ident, old=False, bad=not ident, fail=False, secfail=False)

    def _settle(self, radio, side, sim_khz, now):
        """The kHz to show for one side: the sim's, unless a request on that
        side is still on its way, when the bus keeps what it showed."""
        pending = radio.pending[side]
        if pending is None or radio.shown[side] is None:
            radio.pending[side] = None
            return sim_khz
        want, sent = pending
        if sim_khz == want:
            radio.pending[side] = None
            return sim_khz
        if now - sent < TUNE_SETTLE_S:
            return radio.shown[side]        # the sim has not followed yet
        radio.pending[side] = None
        self.log.info("xplane: NAV%d %s request %d kHz not taken, the sim "
                      "holds %d kHz", radio.n, _side(side), want, sim_khz)
        return sim_khz

    def _settle_swap(self, radio, sim, now):
        """Both sides at once while a swap is on its way: the sim's, when it
        shows every side expected or the settle time has passed since the
        last request; until then what the bus showed."""
        if radio.shown["act"] is None or radio.shown["std"] is None:
            done, late = True, False
        else:
            pending = [p for p in radio.pending.values() if p is not None]
            done = all(radio.pending[side] is None
                       or sim[side] == radio.pending[side][0]
                       for side in SIDES)
            late = bool(pending) and (
                now - max(sent for _khz, sent in pending) >= TUNE_SETTLE_S)
        if not done and not late:
            return dict(radio.shown)        # the sim has not followed yet
        if not done:
            self.log.info(
                "xplane: NAV%d swap not taken, the sim holds %d / %d kHz",
                radio.n, sim["act"], sim["std"])
        radio.linked = False
        radio.pending = {"act": None, "std": None}
        return dict(sim)

    def _write_freq(self, key, khz):
        """One write of the value and every flag, so a cleared fault clears.
        A frequency outside the band is written failed, not clamped onto its
        edge."""
        mhz = khz / 1000.0
        if MHZ_MIN <= mhz <= MHZ_MAX:
            # writes: NAV1FREQ, NAV2FREQ, NAV1STDFREQ, NAV2STDFREQ
            self.parent.db_get_item(key).set(
                round(mhz, 2), old=False, bad=False, fail=False,
                secfail=False)
        else:
            # writes: NAV1FREQ, NAV2FREQ, NAV1STDFREQ, NAV2STDFREQ
            self.parent.db_get_item(key).set(
                0.0, old=False, bad=False, fail=True, secfail=False)

    # -- the bus to the sim --------------------------------------------------

    def poll(self):
        """Run from the plugin loop: send the pilot's requests to the sim,
        oldest first.  Of the standby tunes queued for a radio between two of
        its commands only the newest is sent, as ``com.py`` does, so a knob
        spun fast never makes the sim replay a backlog."""
        pending = []
        while self.requests:
            pending.append(self.requests.popleft())
        for radio, kind, value in _coalesce(pending):
            now = self.clock()
            if kind == "cmd":
                self._command(radio, value, now)
                continue
            if not channel(value):
                self.log.warning(
                    "xplane: NAV%d %s request %d kHz refused: not a 50 kHz "
                    "channel in %d-%d kHz", radio.n, _side(kind), value,
                    KHZ_MIN, KHZ_MAX)
                continue
            radio.pending[kind] = (value, now)
            self.send(struct.pack("<4sxf500s", b"DREF", value / self.scale,
                                  radio.drefs[kind].encode("ascii")))
            self.log.info("xplane: NAV%d %s tuned to %d kHz", radio.n,
                          _side(kind), value)

    def _command(self, radio, line, now):
        if command_line.verb(line) not in VERBS:
            self.log.warning(
                "xplane: NAV%d command %r refused: SWAP is the only command",
                radio.n, line)
            return
        self.send(cmnd_packet(SWAP_CMND.format(radio.n)))
        # The sim should show each side's frequency on the other.  A tune
        # still pending on a side is what that side will hold when it lands.
        act = _expected(radio, "act")
        std = _expected(radio, "std")
        if act is not None and std is not None:
            radio.pending["act"] = (std, now)
            radio.pending["std"] = (act, now)
            radio.linked = True
        self.log.info("xplane: NAV%d swap requested", radio.n)


def _expected(radio, side):
    """The kHz a side will hold once what is pending lands."""
    pending = radio.pending[side]
    return pending[0] if pending is not None else radio.shown[side]


def _side(kind):
    return "active" if kind == "act" else "standby"
