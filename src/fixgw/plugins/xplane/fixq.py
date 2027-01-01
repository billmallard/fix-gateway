#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The fix quality X-Plane's position is reported with (VNAV4,
#  fix-gateway#277).

"""X-Plane as a WAAS receiver: the fix type, the height above the ellipsoid
and the protection levels that go with its position.

The flight plan engine offers LNAV/VNAV, LP and LPV only on a source that
reports a 3-D fix, protection levels inside the approach's alert limits and,
for LPV, its height above the ellipsoid (doc/vertical_guidance_keys.md).
X-Plane reports none of them, so this adapter does, for each position slot
the plugin writes, after each new position:

- ``GPS<n>FIX_TYPE``: the configured fix type, 3 by default; 1, no fix,
  while X-Plane's GPS failure (``sim/operation/failures/rel_gps``) is set to
  inoperative;
- ``GPS<n>ELLIPSOID_ALT``: the slot's TALT, X-Plane's elevation above MSL,
  plus the EGM96 geoid there (:mod:`fixgw.sim.geoid`);
- ``GPS<n>PROTECTION_HORIZ`` and ``GPS<n>PROTECTION_VERT``: the configured
  levels, a receiver's 15 m and 20 m by default (:mod:`fixgw.sim.fix_quality`).
  Like every GPS qualifier they move with the slot, so compute's position
  select never pairs them with another source's position (roadmap 9.1,
  "Source selection for position", decision (b)).

With the GPS failed, only the fix type is written: the rest go old, as a
receiver with no fix sends none. The ``fix_quality:`` block sets the report,
degraded for a flight that starts degraded; X-Plane's failure degrades one in
flight. ``enabled: false`` turns the adapter off, and X-Plane's approaches
then get LNAV only.

It writes nothing for a slot whose LAT, LONG or TALT is old, bad or failed,
or never written, or which has not had a new position since its last
report, so a silent sim reports nothing and these keys go old with the
position.
"""

from fixgw.plugins.xplane.adapter import XplaneAdapter
from fixgw.sim import fix_quality, geoid

# First RREF request index; the plugin's other adapters use 1000 to 10000
# (fixgw.plugins.xplane.apoff's APOFF_RREF_BASE is the highest).
FIXQ_RREF_BASE = 11000
GPS_FAIL_DREF = "sim/operation/failures/rel_gps"
FAILED = 6            # X-Plane's failure enum: inoperative now
KEYS = ("GPS1PROTECTION_HORIZ", "GPS1PROTECTION_VERT", "GPS1FIX_TYPE", "GPS1ELLIPSOID_ALT")


class FixQuality(XplaneAdapter):
    """``parent`` is the plugin: db_get_item, db_write, log, and ``slots``,
    the position slots it holds (set as it starts). ``config`` is the
    ``fix_quality:`` block."""

    def __init__(self, parent, send, config=None):
        config = dict(config or {})
        config.pop("enabled", None)
        self.parent = parent
        self.log = parent.log
        self.failed = False
        self._last = {}               # slot -> the (LAT, LONG, TALT) timestamps reported
        try:
            self.report = fix_quality.parse(config)
        except ValueError as e:
            self.log.error("xplane: %s; no fix quality is reported, so approaches get LNAV only", e)
            self.report = None
        missing = [k for k in KEYS if not self._has(k)]
        if missing:
            self.log.warning("xplane: the database has no %s: no fix quality is reported "
                             "(merge the .dist beside it)", " ".join(missing))
        self.enabled = self.report is not None and not missing

    def _has(self, key):
        try:
            self.parent.db_get_item(key)
        except KeyError:
            return False
        return True

    def subscriptions(self):
        return [(FIXQ_RREF_BASE, GPS_FAIL_DREF)]

    def feed(self, index, value):
        if index != FIXQ_RREF_BASE:
            return False
        failed = int(round(value)) == FAILED
        if failed != self.failed:
            self.log.warning("xplane: X-Plane's GPS is %s: fix type %s", "failed" if failed else "back",
                             fix_quality.NO_FIX if failed else self.report["fix_type"])
        self.failed = failed
        return True

    def poll(self):
        slots = getattr(self.parent, "slots", None) or []
        for n in slots:
            items = [self.parent.db_get_item(k) for k in ("GPS%dLAT" % n, "GPS%dLONG" % n, "GPS%dTALT" % n)]
            values = [i.value for i in items]
            # (value, annunciate, old, bad, fail, secfail)
            if any(not i.written or any(v[2:5]) for i, v in zip(items, values)):
                continue
            stamp = tuple(i.timestamp for i in items)
            if self._last.get(n) == stamp:
                continue
            self._last[n] = stamp
            lat, lon, talt = (v[0] for v in values)
            self.write(n, lat, lon, talt)

    def write(self, n, lat, lon, talt):
        """One report for slot ``n`` at (lat, lon), ``talt`` ft above MSL."""
        report = self.report
        try:
            if self.failed:
                self.parent.db_write("GPS%dFIX_TYPE" % n, fix_quality.NO_FIX)
                return
            self.parent.db_write("GPS%dPROTECTION_HORIZ" % n, report["hpl_ft"])
            self.parent.db_write("GPS%dPROTECTION_VERT" % n, report["vpl_ft"])
            self.parent.db_write("GPS%dELLIPSOID_ALT" % n, geoid.ellipsoid_ft(lat, lon, talt))
            self.parent.db_write("GPS%dFIX_TYPE" % n, report["fix_type"])
        except Exception as e:
            self.log.warning("xplane: fix quality for slot %d not written (%s)", n, e)
