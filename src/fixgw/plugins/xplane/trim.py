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

"""X-Plane's trim positions on the bus (TRIMSRC1, fix-gateway#722).

``TRIMP``, ``TRIMR`` and ``TRIMY`` (database/trims.yaml) are where the trim
is: a measured position, the one the pilot reads on a trim indicator. They are
not a request. On the sim bench X-Plane is the trim system, so this adapter is
their one writer:

- ``TRIMP`` from ``elevator_trim``: + nose up, - nose down;
- ``TRIMR`` from ``aileron_trim``: + right wing down, - left wing down;
- ``TRIMY`` from ``rudder_trim``: + nose right, - nose left.

Each is X-Plane's ratio times 100: percent of the travel from neutral to the
stop on that side, so -100 and 100 are the two stops and 0 is neutral. The
sim's own scale for an aircraft with uneven stops (more nose-up travel than
nose-down) is kept: 100 is always the stop, never a fixed angle.

A plain ``datarefs:`` row could write the values, but not their age. The keys
have no tol (the mavlink plugin's TRIM mode keeps them as the pilot's last
setting, written only on change), so this adapter holds them old itself:
from the start until X-Plane first answers, and whenever it has been silent
for ``FRESH_S``. A value that is not a number is written failed.

One writer: while a mavlink plugin without ``inner_loop`` is loaded, it writes
these keys itself (its servo outputs, and the pilot's trim requests in TRIM
mode), and this adapter stays off, said once. With ``inner_loop`` the mavlink
plugin writes none of them.
"""
import math
import sys
import time

from fixgw.plugins.xplane.adapter import XplaneAdapter

# First RREF request index; the other adapters' ranges start at 2000 to 8000,
# and 10000 (ap_off).
TRIM_RREF_BASE = 9000

# (key, dataref): X-Plane 12's DataRefs.txt gives each as a ratio, -1 to 1.
DATAREFS = (
    ("TRIMP", "sim/cockpit2/controls/elevator_trim"),
    ("TRIMR", "sim/cockpit2/controls/aileron_trim"),
    ("TRIMY", "sim/cockpit2/controls/rudder_trim"),
)
KEYS = tuple(key for key, _dref in DATAREFS)
SCALE = 100.0           # ratio onto percent of travel
FRESH_S = 1.0           # no reply for this long and the keys go old


def mavlink_writes_trims():
    """The name of a loaded mavlink plugin that writes the trim keys (one
    without ``inner_loop``), or None."""
    server = sys.modules.get("fixgw.server")
    for name, p in (getattr(server, "plugins", None) or {}).items():
        if not type(p).__module__.startswith("fixgw.plugins.mavlink"):
            continue
        options = (getattr(p, "config", None) or {}).get("options") or {}
        if not options.get("inner_loop", False):
            return name
    return None


class Trim(XplaneAdapter):
    """``parent`` is the plugin (db_get_item / log); ``clock`` is a monotonic
    clock in seconds, replaceable for tests. The adapter sends nothing to the
    sim, so ``send`` is unused."""

    def __init__(self, parent, send, config=None, clock=time.monotonic):
        self.parent = parent
        self.log = parent.log
        self.clock = clock
        self.refs = {TRIM_RREF_BASE + i: key
                     for i, (key, _dref) in enumerate(DATAREFS)}
        self.raw = {}
        self.heard = None           # clock time of the last reply
        self.old = False            # the keys are held old
        self.started = False        # start() has checked for another writer
        self.enabled = self._keys_present()

    def _keys_present(self):
        missing = []
        for key in KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error("xplane: trim adapter off: the database has no %s "
                           "(database/trims.yaml)", ", ".join(missing))
            return False
        return True

    def claimed_keys(self):
        return KEYS

    def start(self):
        other = mavlink_writes_trims()
        if other is not None:
            self.enabled = False
            self.log.warning(
                "xplane: trim positions not written: the %s plugin writes "
                "TRIMP, TRIMR and TRIMY (one writer per key)", other)
            return
        self.started = True
        self._hold_old()            # nothing heard yet

    def subscriptions(self):
        """Nothing until start() has checked for another writer: the plugin's
        loop starts its adapters before it subscribes."""
        if not (self.enabled and self.started):
            return []
        return [(TRIM_RREF_BASE + i, dref)
                for i, (_key, dref) in enumerate(DATAREFS)]

    def feed(self, index, value):
        """Take one RREF (index, value). Returns False for another index."""
        if not (self.enabled and self.started):
            return False
        key = self.refs.get(index)
        if key is None:
            return False
        self.raw[key] = float(value)
        self.heard = self.clock()
        return True

    def publish(self):
        """Write each position heard, with its flags cleared."""
        if not (self.enabled and self.started):
            return
        self._write("TRIMP")
        self._write("TRIMR")
        self._write("TRIMY")
        self.old = False

    def _write(self, key):
        """One write of the value and every flag, so a cleared fault clears;
        a key not heard yet is left alone."""
        if key not in self.raw:
            return
        value = self.raw[key]
        item = self.parent.db_get_item(key)
        if math.isfinite(value):
            item.set(value * SCALE, old=False, bad=False, fail=False)
        else:
            item.set(0.0, old=False, bad=False, fail=True)

    def poll(self):
        """Hold the keys old once X-Plane has been silent for FRESH_S."""
        if (self.enabled and self.started and not self.old and self.heard is not None
                and self.clock() - self.heard > FRESH_S):
            self._hold_old()

    def _hold_old(self):
        for key in KEYS:
            self.parent.db_get_item(key).old = True
        self.old = True
