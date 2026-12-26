#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  X-Plane's own autopilot kept off while ours flies (XPAPOFF1, AER-8977,
#  fix-gateway#715).

"""X-Plane's own autopilot and flight director, off while ours is engaged.

With X-Plane not the autopilot source (the sim bench's ``ours`` position,
doc/sitl_bench.md: the ``autopilot:`` block off, the guidance computer
writing the autopilot keys), nothing stopped X-Plane's own autopilot from
being on as well. Bill flew the bench on ours in HDG and ALT with X-Plane's
flight director on in its own HDG mode, commanding a turn to its own bug,
and reported the two autopilots fighting at times.

So while ``APENG`` reads engaged (good, and true) and X-Plane's servos or
flight director read on, this adapter presses X-Plane's ``servos_fdir_off``,
which turns both off, again every ``RETRY_S`` until they read off:

- at the engage, with a log line only: the pilot just chose ours;
- when either comes back on later in the same engagement, and then the
  source holding the autopilot keys also says so on ``APMSG``
  (``fixgw.autopilot.say``). This plugin never writes ``APMSG``: in this
  position it is the guidance computer's.

Nothing is pressed while ours is disengaged, or while X-Plane's state is not
fresh. With X-Plane as the autopilot source (the ``xplane`` position) the
adapter is not built at all.

Nothing is pressed either while X-Plane's servos are our inner loop (ATTX1,
``fixgw.plugins.xplane.inner``): there the guidance computer's command is
what X-Plane's servos fly, through the flight director override, and they
must stay on. X-Plane's own modes cannot fight it: under the override they
are not flown (XPB-034).
"""
import time

from fixgw import autopilot
from fixgw.inner_loop import INNER_LOOP_KEYS
from fixgw.plugins.xplane.adapter import XplaneAdapter
from fixgw.plugins.xplane.autopilot import cmnd_packet

# First RREF request index; the other adapters count up from 2000 to 8000.
APOFF_RREF_BASE = 10000

DATAREFS = (
    ("servos_on", "sim/cockpit2/autopilot/servos_on"),
    ("fd_mode", "sim/cockpit2/autopilot/flight_director_mode"),
)

# Servos and flight director off, both: the autopilot adapter's FD off.
CMD_OFF = "sim/autopilot/servos_fdir_off"

KEY = "APENG"
FRESH_S = 1.0       # both datarefs heard within this, or nothing is pressed
RETRY_S = 1.0       # a press not shown off by now is sent again


class ApOff(XplaneAdapter):
    """``parent`` is the plugin (db_read / db_get_item / log), ``send(packet)``
    puts one UDP packet on the wire to X-Plane, ``source`` is True when
    X-Plane is the autopilot source (the adapter then stays off), and
    ``clock`` is a monotonic clock in seconds, replaceable for tests."""

    def __init__(self, parent, send, source=False, clock=time.monotonic):
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.refs = {APOFF_RREF_BASE + i: (name, dref)
                     for i, (name, dref) in enumerate(DATAREFS)}
        self.raw = {}
        self.heard = {}
        self.engaged = False
        self.seen_off = False   # X-Plane's read off in this engagement
        self.pressed = None     # clock time of the last press
        self.enabled = not source and self._key_present()

    def _key_present(self):
        try:
            self.parent.db_get_item(KEY)
        except KeyError:
            self.log.info("xplane: X-Plane's own autopilot is not kept off: "
                          "the database has no %s", KEY)
            return False
        return True

    def subscriptions(self):
        return [(i, dref) for i, (_n, dref) in self.refs.items()]

    def feed(self, index, value):
        entry = self.refs.get(index)
        if entry is None:
            return False
        self.raw[entry[0]] = float(value)
        self.heard[entry[0]] = self.clock()
        return True

    def _ours_engaged(self):
        item = self.parent.db_read(KEY)
        return bool(item[0]) and not (item[2] or item[3] or item[4])

    def _fresh(self, now):
        return (len(self.heard) == len(DATAREFS)
                and all(now - t <= FRESH_S for t in self.heard.values()))

    def _on(self):
        """What of X-Plane's own reads on: "AP", "FD", both or neither."""
        on = []
        if int(round(self.raw["servos_on"])) == 1:
            on.append("AP")
        if int(round(self.raw["fd_mode"])) >= 1:
            on.append("FD")
        return " and ".join(on)

    def poll(self):
        now = self.clock()
        engaged = self._ours_engaged()
        if engaged != self.engaged:
            self.engaged, self.seen_off, self.pressed = engaged, False, None
        if not engaged or not self._fresh(now):
            return
        if getattr(autopilot.holder_of(INNER_LOOP_KEYS), "XPLANE_SERVOS", False):
            return          # X-Plane's servos are our inner loop (ATTX1)
        on = self._on()
        if not on:
            self.seen_off, self.pressed = True, None
            return
        if self.pressed is not None and now - self.pressed < RETRY_S:
            return
        if self.seen_off:
            # Back on while ours flies: a click in the sim's cockpit, or the
            # sim itself. Said once each time it comes back.
            self.seen_off = False
            text = "X-Plane's own {} came on: turned off".format(on)
            self.log.warning("xplane: %s", text)
            autopilot.say(text)
        elif self.pressed is None:
            self.log.info("xplane: our autopilot engaged: X-Plane's own %s "
                          "turned off", on)
        self.send(cmnd_packet(CMD_OFF))
        self.pressed = now
