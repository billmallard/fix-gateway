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

"""X-Plane as the transponder (XPDR1, AER-8407).

The keys are ``database/transponder.yaml`` (doc/transponder_keys.md), the
shape ``nav.py`` proved for the NAV radios.  On the sim bench X-Plane is the
transponder, so this adapter is the one writer of ``XPDRCODE``,
``XPDRMODE``, ``XPDRREPLY``, ``XPDRIDENT`` and ``XPDRFLTID``.  X-Plane
reports no transponder altitude and no ADS-B Out state, so ``XPDRALT`` and
``XPDRADSB`` are not written.

The pilot asks; the transponder decides.  ``XPDRCMD`` is the command channel,
``"<seq> VERB [arg]"`` as ``NAVCMDn`` is:

- ``CODE dddd`` sets the code: four digits 0-7, written to the sim's code.
- ``VFR`` sets the configured ``vfr_code`` (1200 unless configured), the
  same way.
- ``MODE OFF|STBY|ON|ALT|GND`` sets the mode.
- ``IDENT`` starts the IDENT period, with the sim's IDENT command.
- ``FLTID id`` sets the flight ID, one byte per element: up to 7 letters
  and digits, X-Plane's limit.

A code with a digit 8 or 9, an unknown verb or mode, a flight ID over 7
characters, or a line that does not parse is refused and logged, not sent.
Nothing is clamped, and no code is refused for being a special code.  The
transponder acts on every write: the same code asked for twice is set twice,
and two IDENTs are two presses.  The callback only queues a request; the
requests go to the sim from the plugin's loop.

**Settling.**  The bus shows what the sim reports, never the request.  After
a code or mode request the bus keeps the value it showed last until the sim
reports the value asked for, or ``SETTLE_S`` passes, when it is let go and
logged and the sim's own value is published.  No retries, no ack key.

**The reply light.**  ``XPDRREPLY`` is X-Plane's ``transponder_light`` while
the sim's mode replies (ON, ALT, GND, TEST), and false in OFF and STBY: the
sim's light keeps blinking there (XPB-031, session ``e860bd54fc9b``), and a
transponder in OFF or STBY does not reply.

**Faults.**  Nothing is written unless every subscribed dataref was heard
within ``FRESH_S``, so the keys go old by their tol.  With ``rel_xpndr``
failed, every reported key is written ``fail``.  Every write sets every
flag, so a cleared fault clears.

The dataref names are X-Plane's dataref master list (doc/
transponder_control_spec.md section 6); the IDENT command's name and the
units on the running sim are checked on the bench (see the PR).
"""
import collections
import struct
import time

from fixgw import command_line
from fixgw.plugins.xplane.adapter import XplaneAdapter
from fixgw.plugins.xplane.autopilot import cmnd_packet
from fixgw.request_channel import RequestChannel

# First RREF request index.  The plugin's ``datarefs:`` count up from 1000,
# the autopilot adapter's from 2000, the ADF's from 3000, the COM radios'
# from 4000, the audio panel's from 5000, the NAV radios' from 6000 and the
# crossfill's from 7000 (lanesim's truth uses 7300).
XPDR_RREF_BASE = 8000

CODE_DREF = "sim/cockpit2/radios/actuators/transponder_code"
MODE_DREF = "sim/cockpit2/radios/actuators/transponder_mode"
IDENT_DREF = "sim/cockpit2/radios/indicators/transponder_id"
LIGHT_DREF = "sim/cockpit/radios/transponder_light"
FAULT_DREF = "sim/operation/failures/rel_xpndr"
# byte[8], one character per element, 0 after the last.
FLTID_DREF = "sim/cockpit2/radios/actuators/flight_id[{}]"
FLTID_BYTES = 8
FLTID_MAX = 7         # X-Plane transmits up to 7 characters
IDENT_CMND = "sim/transponder/transponder_ident"
FAILED = 6            # X-Plane's failure enum: inoperative now

# X-Plane's transponder_mode to XPDRMODE: 0-3 straight, test (4) to TEST,
# GND (5) to GND, and TA only (6) and TA/RA (7) to ALT, since they reply
# with altitude (TCAS is out of the contract).
SIM_MODE = {0: 0, 1: 1, 2: 2, 3: 3, 4: 5, 5: 4, 6: 3, 7: 3}
# The MODE verb's argument to (X-Plane's transponder_mode, XPDRMODE).
MODES = {"OFF": (0, 0), "STBY": (1, 1), "ON": (2, 2), "ALT": (3, 3),
         "GND": (5, 4)}
VERBS = ("CODE", "VFR", "MODE", "IDENT", "FLTID")

# XPDRMODE values in which a transponder replies.  X-Plane's
# transponder_light keeps blinking in OFF and STBY (XPB-031), but a
# transponder in either does not reply, so XPDRREPLY reads false there.
REPLYING = (2, 3, 4, 5)

FRESH_S = 1.0    # every dataref heard within this, or nothing is published
SETTLE_S = 2.0   # a code or mode the sim has not shown by now is let go
DEFAULT_VFR = 1200
FIELDS = ("code", "mode")


def is_code(code):
    """True when ``code`` (an int) is a transponder code: four digits 0-7,
    written in decimal."""
    return 0 <= code <= 7777 and all(d in "01234567" for d in "%04d" % code)


def code_text(text):
    """The code ``text`` asks for, as an int, or None when it is not four
    digits 0-7."""
    if len(text) != 4 or any(c not in "01234567" for c in text):
        return None
    return int(text)


class Xpdr(XplaneAdapter):
    """``parent`` is the plugin (db_get_item / db_callback_add / log),
    ``send(packet)`` puts one UDP packet on the wire to X-Plane, and
    ``clock`` is a monotonic clock in seconds, replaceable for tests.

    ``vfr_code`` is the code ``VFR`` sets (default 1200).  The adapter stays
    off when it is not a code, or when the database lacks a key."""

    KEYS = ("XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRFLTID",
            "XPDRCMD")

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.vfr_code = self._vfr_code(config.get("vfr_code", DEFAULT_VFR))
        self._enabled = self.vfr_code is not None and self._keys_present()
        self.drefs = {"code": CODE_DREF, "mode": MODE_DREF,
                      "ident": IDENT_DREF, "light": LIGHT_DREF,
                      "fault": FAULT_DREF}
        for i in range(FLTID_BYTES):
            self.drefs[f"id{i}"] = FLTID_DREF.format(i)
        self.refs = {XPDR_RREF_BASE + i: name
                     for i, name in enumerate(self.drefs)}
        self.raw = {}
        self.heard = {}
        # Per field, the XPDRCODE / XPDRMODE value the bus showed last.
        self.shown = {"code": None, "mode": None}
        # Per field, (value expected, clock time sent) of a request on its way.
        self.pending = {"code": None, "mode": None}
        # The pilot's command lines, in the order written.  The callback runs
        # on the writer's thread; the deque is the handoff.
        self.requests = collections.deque()
        self.channel = RequestChannel(parent)
        if self._enabled:
            self.channel.listen("XPDRCMD", self._on_request)

    @property
    def enabled(self):
        return self._enabled

    def _vfr_code(self, value):
        try:
            code = int(value)
        except (TypeError, ValueError):
            code = None
        if code is None or not is_code(code):
            self.log.error(
                "xplane: transponder adapter off: vfr_code %r is not four "
                "digits 0-7", value)
            return None
        return code

    def _keys_present(self):
        missing = []
        for key in self.KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "xplane: transponder adapter off: the database has no %s "
                "(database/transponder.yaml, XPDR1)", ", ".join(missing))
            return False
        return True

    def _on_request(self, value):
        if value:
            self.requests.append(str(value))

    def close(self):
        self.channel.close()

    def subscriptions(self):
        """(index, dataref) pairs to subscribe over RREF."""
        return [(index, self.drefs[name]) for index, name in self.refs.items()]

    def feed(self, index, value):
        """Take one RREF (index, value).  Returns False for another index."""
        name = self.refs.get(index)
        if name is None:
            return False
        self.raw[name] = float(value)
        self.heard[name] = self.clock()
        return True

    def fresh(self, now=None):
        now = self.clock() if now is None else now
        return (len(self.heard) == len(self.drefs)
                and all(now - t <= FRESH_S for t in self.heard.values()))

    # -- the sim to the bus --------------------------------------------------

    def flight_id(self):
        """The flight ID X-Plane reports, trailing blanks dropped."""
        chars = []
        for i in range(FLTID_BYTES):
            b = int(round(self.raw[f"id{i}"]))
            if b <= 0:
                break
            chars.append(chr(b) if 32 <= b < 127 else "?")
        return "".join(chars).rstrip()

    def publish(self):
        """Write every reported key from the latest replies, if fresh."""
        now = self.clock()
        if not self.fresh(now):
            return
        failed = int(round(self.raw["fault"])) == FAILED
        sim_code = int(round(self.raw["code"]))
        sim_mode = SIM_MODE.get(int(round(self.raw["mode"])))
        code = self._settle("code", sim_code, now)
        mode = self._settle("mode", sim_mode, now)
        self.shown["code"], self.shown["mode"] = code, mode
        self.parent.db_get_item("XPDRCODE").set(
            code if is_code(code) else 0, old=False, bad=False,
            fail=failed or not is_code(code), secfail=False)
        self.parent.db_get_item("XPDRMODE").set(
            0 if mode is None else mode, old=False, bad=False,
            fail=failed or mode is None, secfail=False)
        replying = self.raw["light"] > 0.5 and sim_mode in REPLYING
        self.parent.db_get_item("XPDRREPLY").set(
            replying, old=False, bad=False, fail=failed, secfail=False)
        self.parent.db_get_item("XPDRIDENT").set(
            self.raw["ident"] > 0.5, old=False, bad=False, fail=failed,
            secfail=False)
        self.parent.db_get_item("XPDRFLTID").set(
            self.flight_id(), old=False, bad=False, fail=failed,
            secfail=False)

    def _settle(self, field, sim, now):
        """The value to show for a field: the sim's, unless a request on it
        is still on its way, when the bus keeps what it showed."""
        pending = self.pending[field]
        if pending is None or self.shown[field] is None:
            self.pending[field] = None
            return sim
        want, sent = pending
        if sim == want:
            self.pending[field] = None
            return sim
        if now - sent < SETTLE_S:
            return self.shown[field]        # the sim has not followed yet
        self.pending[field] = None
        self.log.info("xplane: transponder %s request %s not taken, the sim "
                      "holds %s", field, want, sim)
        return sim

    # -- the bus to the sim --------------------------------------------------

    def poll(self):
        """Run from the plugin loop: send the pilot's requests to the sim,
        oldest first, every one of them."""
        while self.requests:
            self._command(self.requests.popleft(), self.clock())

    def _refuse(self, line, why):
        self.log.warning("xplane: transponder command %r refused: %s",
                         line, why)

    def _command(self, line, now):
        try:
            _seq, verb, args = command_line.parse(line)
        except command_line.Refused as e:
            self._refuse(line, e.text)
            return
        if verb not in VERBS:
            self._refuse(line, "the verbs are " + ", ".join(VERBS))
            return
        takes = 0 if verb in ("VFR", "IDENT") else 1
        if len(args) != takes:
            self._refuse(line, "%s takes %s" % (
                verb, "no argument" if not takes else "one argument"))
            return
        if verb == "CODE":
            code = code_text(args[0])
            if code is None:
                self._refuse(line, "a code is four digits 0-7")
                return
            self._set_code(code, now)
        elif verb == "VFR":
            self._set_code(self.vfr_code, now)
        elif verb == "MODE":
            mode = MODES.get(args[0].upper())
            if mode is None:
                self._refuse(line, "the modes are " + ", ".join(MODES))
                return
            sim, bus = mode
            self.pending["mode"] = (bus, now)
            self._dref(MODE_DREF, sim)
            self.log.info("xplane: transponder mode %s requested",
                          args[0].upper())
        elif verb == "IDENT":
            self.send(cmnd_packet(IDENT_CMND))
            self.log.info("xplane: transponder IDENT requested")
        else:
            self._set_flight_id(line, args[0].upper())

    def _set_code(self, code, now):
        self.pending["code"] = (code, now)
        self._dref(CODE_DREF, code)
        self.log.info("xplane: transponder code %04d requested", code)

    def _set_flight_id(self, line, ident):
        if len(ident) > FLTID_MAX:
            self._refuse(line, "a flight ID is at most %d characters, "
                         "X-Plane's limit" % FLTID_MAX)
            return
        # Aircraft identification is letters and digits (ICAO Doc 4444,
        # flight plan item 7).
        if not (ident.isascii() and ident.isalnum()):
            self._refuse(line, "a flight ID is letters and digits")
            return
        for i in range(FLTID_BYTES):
            self._dref(FLTID_DREF.format(i),
                       ord(ident[i]) if i < len(ident) else 0)
        self.log.info("xplane: transponder flight ID %s requested", ident)

    def _dref(self, path, value):
        self.send(struct.pack("<4sxf500s", b"DREF", float(value),
                              path.encode("ascii")))
