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

"""The CAN-FIX transponder bridge (XPDR6, AER-8507).

The keys are ``database/transponder.yaml`` (doc/transponder_keys.md), and the
CAN-FIX parameters are the fork's, as XPDR5 merged them (canfix-spec
``ca9611c``): Transponder Commands 274, Transponder Code Request 308,
Transponder Code 1236, Transponder Status 1237, Transponder Flight ID 1238
and Transponder Reported Altitude 1239.  ``map.yaml`` cannot carry them: it
has scalar rows, encoders and boolean switches, and nothing there turns an
``XPDRCMD`` line into a 274 bit or 1236's four digits into one int
(doc/transponder_control_spec.md section 7, Architecture A2).

The plugin's ``transponder:`` setting names the installation:

- ``none`` (the default): no transponder traffic.
- ``not_on_can``: the transponder is not on CAN.  Another plugin writes the
  keys (the xplane ``xpdr:`` adapter on the bench, a box's own plugin), and
  canfix sends them on 1236-1239 for other displays on the bus.  It only
  reads the keys.
- ``on_can``: the transponder is on CAN.  canfix sends the pilot's
  ``XPDRCMD`` lines to it, and is the one writer of the reported keys, from
  what the transponder sends on 1236-1239.

``XPDRCMD`` to the bus, one frame per request:

- ``IDENT``, ``MODE ALT``, ``MODE STBY``, ``VFR``, ``MODE OFF``,
  ``MODE ON`` and ``MODE GND``: 274 with b0, b1, b2, b3, b4, b6 or b7 set,
  one bit per frame.  b5 (Squat) is not a press and is never sent.
- ``CODE dddd``: one Transponder Code Request on 308, a digit per byte,
  thousands first.  The code is sent whole, never digit by digit (AIM
  4-1-20.e.1).
- ``FLTID id``: two Parameter Set Commands on 1238, index 0 then index 1,
  space-padded to 8 characters.

A code with a digit 8 or 9, an unknown verb or mode, a flight ID over 8
characters or not letters and digits, or a line that does not parse is
refused and logged, not sent.  No special code is refused.  The same request
twice is two frames: the transponder acts on every write.  A second control
head on the bus is ``transponder_head: 2``, which sends on 275 and 309.

The transponder to the bus (``on_can``): 1236 is ``XPDRCODE``; 1237 is
``XPDRMODE`` (b0-b2, the same numbers), ``XPDRREPLY`` (b3), ``XPDRIDENT``
(b4) and ``XPDRADSB`` (b5, failed when b7 says ADS-B Out has a fault); 1238 is
``XPDRFLTID``, taken only from an index 1 that follows an index 0; 1239 is
``XPDRALT``.  Each write carries the frame's flags: quality is bad, failure
is fail.  1237 b6 (transponder fault) fails every key 1237 carries.  A code
digit over 7 or a mode number over 5 is written failed, never as a value.
Nothing is written for a parameter the transponder stops sending, so the
keys go old by their tol (2 s, the spec's no-data time).

The bus to CAN (``not_on_can``): every ``PERIOD_S`` the bridge sends each
parameter whose keys are fresh (written, and not old), with the key's bad
and fail flags; a parameter whose key is old is not sent, so a receiver
times it out.  1237 b6 is ``XPDRMODE`` failed; b7 is ``XPDRADSB`` failed,
old or never written, because 1237 has no "not reported" state for ADS-B
Out and b5 must not read as a known "not transmitting".  1239 is sent only
when something writes ``XPDRALT``.

Frames are built here, not with python-canfix: its parameter table (0.3.0)
has none of 308 or 1237-1239.  A frame is sent only by the quorum leader, as
the map outputs are.
"""
import threading

import can

from fixgw import command_line
import fixgw.database as database
import fixgw.quorum as quorum
from fixgw.request_channel import RequestChannel

INSTALLATIONS = ("none", "not_on_can", "on_can")

COMMANDS = 274        # Transponder Commands, BYTE; a second head on 275
CODE_REQUEST = 308    # Transponder Code Request, USHORT[4]; a second head on 309
CODE = 1236           # Transponder Code, USHORT[4]
STATUS = 1237         # Transponder Status, BYTE
FLTID = 1238          # Transponder Flight ID, CHAR[4], index 0 and 1
ALT = 1239            # Transponder Reported Altitude, DINT, ft
REPORTS = (CODE, STATUS, FLTID, ALT)
PARAMETER_SET = 0x6E0  # Node Specific Message base: Parameter Set Commands

# The XPDRCMD verbs that are a 274 bit (canfix-spec 274 remarks).
BITS = {("IDENT",): 0, ("MODE", "ALT"): 1, ("MODE", "STBY"): 2, ("VFR",): 3,
        ("MODE", "OFF"): 4, ("MODE", "ON"): 6, ("MODE", "GND"): 7}
MODES = ("OFF", "STBY", "ON", "ALT", "GND")
VERBS = ("CODE", "VFR", "MODE", "IDENT", "FLTID")

# Function code bits of a parameter frame (canfix-spec framedef).
QUALITY = 0x02
FAILURE = 0x04

LAST_MODE = 5     # 1237 b0-b2: 0 OFF .. 5 TEST; 6 and 7 are unused
FLTID_CHARS = 8
PERIOD_S = 0.5    # the spec asks for at least once a second


def is_code(code):
    """True when ``code`` (an int) is a transponder code: four digits 0-7,
    written in decimal."""
    return 0 <= code <= 7777 and all(d in "01234567" for d in "%04d" % code)


def digits(code):
    """The four bytes of a code, thousands first: 1200 is 1, 2, 0, 0."""
    return bytes(int(d) for d in "%04d" % code)


def is_flight_id(text):
    """Upper-case letters and digits, as 1238 carries them."""
    return all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" for c in text)


class Bridge:
    """``parent`` is the canfix plugin (db_get_item / db_callback_add /
    log), ``node`` its CAN-FIX node id, ``installation`` one of
    INSTALLATIONS and ``head`` 1 or 2.  ``start(bus)`` begins, ``stop()``
    ends; ``receive(msg)`` takes a frame the reader thread heard."""

    KEYS = ("XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRADSB",
            "XPDRFLTID", "XPDRALT", "XPDRCMD")

    def __init__(self, parent, node, installation="none", head=1):
        if installation not in INSTALLATIONS:
            raise ValueError("canfix: transponder must be one of %s, not %r"
                             % (", ".join(INSTALLATIONS), installation))
        if head not in (1, 2):
            raise ValueError("canfix: transponder_head must be 1 or 2, not %r"
                             % (head,))
        self.parent = parent
        self.log = parent.log
        self.node = node
        self.installation = installation
        self.offset = head - 1
        self.bus = None
        self.fltid0 = None      # 1238 index 0, waiting for its index 1
        self.stopping = threading.Event()
        self.thread = None
        self.channel = None

    def start(self, bus):
        self.bus = bus
        missing = []
        for key in self.KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing and self.installation != "none":
            self.log.error(
                "canfix: transponder bridge off: the database has no %s "
                "(database/transponder.yaml, XPDR1)", ", ".join(missing))
            self.installation = "none"
        if self.installation == "on_can":
            self.channel = RequestChannel(self.parent)
            self.channel.listen("XPDRCMD", self.command)
        elif self.installation == "not_on_can":
            self.thread = threading.Thread(target=self._report_loop,
                                           name="fixgw.canfix.xpdr",
                                           daemon=True)
            self.thread.start()

    def stop(self):
        self.stopping.set()
        if self.channel is not None:
            self.channel.close()
        if self.thread is not None:
            self.thread.join(2 * PERIOD_S)

    def _send(self, msg):
        if not quorum.leader:
            return
        try:
            self.bus.send(msg)
        except Exception as e:
            self.parent.mapping.senderrorcount += 1
            self.log.error("CAN send failure: %s", e)
            self.bus.flush_tx_buffer()
        else:
            self.parent.mapping.sendcount += 1

    def _frame(self, canid, payload, index=0, function=0):
        return can.Message(arbitration_id=canid, is_extended_id=False,
                           data=bytes([self.node % 256, index, function])
                           + bytes(payload))

    # -- XPDRCMD to the transponder on CAN -----------------------------------

    def _refuse(self, line, why):
        self.log.warning("canfix: transponder command %r refused: %s",
                         line, why)

    def command(self, line):
        """Send one ``XPDRCMD`` line as its frame, or refuse it."""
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
            text = args[0]
            if len(text) != 4 or any(c not in "01234567" for c in text):
                self._refuse(line, "a code is four digits 0-7")
                return
            self._send(self._frame(CODE_REQUEST + self.offset,
                                   digits(int(text))))
            self.log.info("canfix: transponder code %s requested", text)
        elif verb == "FLTID":
            self._flight_id(line, args[0].upper())
        else:
            key = (verb, args[0].upper()) if args else (verb,)
            if verb == "MODE" and key[1] not in MODES:
                self._refuse(line, "the modes are " + ", ".join(MODES))
                return
            self._send(self._frame(COMMANDS + self.offset, [1 << BITS[key]]))
            self.log.info("canfix: transponder %s requested", " ".join(key))

    def _flight_id(self, line, ident):
        if len(ident) > FLTID_CHARS:
            self._refuse(line, "a flight ID is at most %d characters"
                         % FLTID_CHARS)
            return
        if not is_flight_id(ident):
            self._refuse(line, "a flight ID is letters and digits")
            return
        text = ident.ljust(FLTID_CHARS).encode("ascii")
        for index in (0, 1):
            # Parameter Set Command: the parameter id in the low 11 bits and
            # the index in the high 5, little-endian (canfix-spec framedef).
            pid = (index << 11) | FLTID
            self._send(can.Message(
                arbitration_id=PARAMETER_SET + self.node, is_extended_id=False,
                data=bytes([0x0C, pid & 0xFF, pid >> 8])
                + text[4 * index:4 * index + 4]))
        self.log.info("canfix: transponder flight ID %s requested", ident)

    # -- the transponder on CAN to the keys ----------------------------------

    def receive(self, msg):
        """Take a frame from the reader thread.  Returns True when it is a
        transponder report this bridge consumed."""
        if self.installation != "on_can" or msg.arbitration_id not in REPORTS:
            return False
        data = bytes(msg.data)
        if len(data) < 4:
            self.parent.recvinvalidcount += 1
            return True
        index, function, payload = data[1], data[2], data[3:]
        bad = bool(function & QUALITY)
        fail = bool(function & FAILURE)
        # The write is the sending node's, as a map input's is (PROV6).
        with database.writing_as("0x{:02x}".format(data[0])):
            self._report(msg.arbitration_id, index, payload, bad, fail)
        return True

    def _report(self, canid, index, payload, bad, fail):
        if canid == CODE and len(payload) == 4:
            if all(d <= 7 for d in payload):
                code = int("".join(str(d) for d in payload))
                self.parent.db_get_item("XPDRCODE").set(
                    code, old=False, bad=bad, fail=fail, secfail=False)
            else:
                # A digit over 7 is no valid code (canfix-spec 1236).
                self.parent.db_get_item("XPDRCODE").set(
                    0, old=False, bad=bad, fail=True, secfail=False)
        elif canid == STATUS and len(payload) == 1:
            self._status(payload[0], bad, fail)
        elif canid == FLTID and len(payload) == 4 and index in (0, 1):
            self._flight_id_frame(index, payload, bad, fail)
        elif canid == ALT and len(payload) == 4:
            self.parent.db_get_item("XPDRALT").set(
                int.from_bytes(payload, "little", signed=True), old=False,
                bad=bad, fail=fail, secfail=False)
        else:
            self.parent.recvinvalidcount += 1

    def _status(self, b, bad, fail):
        fault = fail or bool(b & 0x40)
        mode = b & 0x07
        self.parent.db_get_item("XPDRMODE").set(
            mode if mode <= LAST_MODE else 0, old=False, bad=bad,
            fail=fault or mode > LAST_MODE, secfail=False)
        self.parent.db_get_item("XPDRREPLY").set(
            bool(b & 0x08), old=False, bad=bad, fail=fault, secfail=False)
        self.parent.db_get_item("XPDRIDENT").set(
            bool(b & 0x10), old=False, bad=bad, fail=fault, secfail=False)
        self.parent.db_get_item("XPDRADSB").set(
            bool(b & 0x20), old=False, bad=bad,
            fail=fault or bool(b & 0x80), secfail=False)

    def _flight_id_frame(self, index, payload, bad, fail):
        if index == 0:
            self.fltid0 = bytes(payload)
            return
        first, self.fltid0 = self.fltid0, None
        if first is None:
            return          # an index 1 with no index 0: never half of one
        try:
            text = (first + bytes(payload)).decode("ascii")
        except UnicodeDecodeError:
            text = None
        ident = None if text is None else text.rstrip(" ")
        if ident is None or not is_flight_id(ident):
            self.parent.recvinvalidcount += 1
            self.log.warning("canfix: transponder flight ID %r is not "
                             "letters and digits", first + bytes(payload))
            return
        self.parent.db_get_item("XPDRFLTID").set(
            ident, old=False, bad=bad, fail=fail, secfail=False)

    # -- the keys to CAN, for a transponder that is not on it ----------------

    def _report_loop(self):
        while not self.stopping.wait(PERIOD_S):
            try:
                self.report()
            except Exception:
                self.log.exception("canfix: transponder report failed")

    @staticmethod
    def _flags(value):
        """The function code for a key's (value, annunciate, old, bad, fail,
        secfail) tuple."""
        return (QUALITY if value[3] else 0) | (FAILURE if value[4] else 0)

    def _fresh(self, item):
        value = item.value
        return item.written and not value[2], value

    def report(self):
        """Send every parameter whose keys are fresh, once."""
        fresh, code = self._fresh(self.parent.db_get_item("XPDRCODE"))
        if fresh:
            failed = code[4] or not is_code(code[0])
            self._send(self._frame(
                CODE, digits(code[0] if is_code(code[0]) else 0),
                function=self._flags(code) | (FAILURE if failed else 0)))
        fresh, mode = self._fresh(self.parent.db_get_item("XPDRMODE"))
        if fresh:
            reply = self.parent.db_get_item("XPDRREPLY").value
            ident = self.parent.db_get_item("XPDRIDENT").value
            adsb_item = self.parent.db_get_item("XPDRADSB")
            adsb_fresh, adsb = self._fresh(adsb_item)
            b = int(mode[0]) & 0x07
            if reply[0] and not reply[2] and not reply[4]:
                b |= 0x08
            if ident[0] and not ident[2] and not ident[4]:
                b |= 0x10
            if adsb_fresh and not adsb[4]:
                if adsb[0]:
                    b |= 0x20
            else:
                b |= 0x80     # ADS-B Out failed or not reported: b5 not valid
            if mode[4]:
                b |= 0x40     # transponder fault
            self._send(self._frame(STATUS, [b], function=self._flags(mode)))
        fresh, ident = self._fresh(self.parent.db_get_item("XPDRFLTID"))
        if fresh:
            text = str(ident[0]).upper()[:FLTID_CHARS].ljust(FLTID_CHARS)
            data = text.encode("ascii", "replace")
            for index in (0, 1):
                self._send(self._frame(FLTID, data[4 * index:4 * index + 4],
                                       index=index,
                                       function=self._flags(ident)))
        fresh, alt = self._fresh(self.parent.db_get_item("XPDRALT"))
        if fresh:
            self._send(self._frame(
                ALT, int(alt[0]).to_bytes(4, "little", signed=True),
                function=self._flags(alt)))
