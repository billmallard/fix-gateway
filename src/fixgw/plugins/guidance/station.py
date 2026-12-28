#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  NAV on a VOR: station passage (VORNAV1, AER-9148; fix-gateway#717;
#  doc/flight_guidance.md section 4.5).

"""When the needle stops meaning a cross-track: near and over the station.

With no DME the law is angular (``laws.vor_intercept``), so a degree off the
course is a smaller cross-track the nearer the station, and the needle swings
faster for the same drift. Near the station the angular law would chase it,
and over it, in the cone of confusion, the needle and the TO/FROM flag mean
nothing. So NAV holds the course over ground there, which the inner loop
flies with the wind correction it already has, and takes the needle again
once it is steady on the other side:

- **The cone is cued** while TO by the needle moving faster than
  ``cone_rate`` deg/s, or by its time to go, deviation / rate, under
  ``TO_GO_S`` while it grows: parallel to the course a fixed cross-track
  is a deviation that grows as 1 / distance, so on a track parallel to the
  course the time to go is the time to the station, whatever the
  cross-track. (It also fires on a capture overshoot, where holding the
  course is benign: AERO's review, AER-9199.) TO/FROM changing cues it too.
- **The hold ends** once neither cue has held for ``settle_s`` with the
  signal good, or ``cone_s`` after it began, or after TO/FROM changed.
- **After a passage** (TO/FROM changed) the law's gain grows from 0 with the
  time since (``laws.vor_gain_after_passage``), the distance flown outbound.
- **A flag** (``CDIV`` 0, TO/FROM off, ``CDI`` invalid) is flown through
  while the hold is cued, up to ``cone_s`` from its start. A flag that comes
  while TO with the needle inside ``CENTRED_DEG`` starts a cued hold too:
  the angular law steepens toward the station and keeps the needle so near
  the centre that neither cue may come before the cone, and with no DME
  nothing else tells the cone from a lost signal there. Any other flag is
  flown through for ``grace_s``, the 2 s a GPS key's tol allows. The flag's
  clock starts again only after the signal has stayed good for ``settle_s``:
  a flag that flickers, good for a cycle in every 2 s, runs on the clock of
  its first flag and is lost on time (Safety and Compliance, AER-9200). Past
  that it is NAV lost, as on a GPS: never a held stale course.

No bus and no clock: ``update`` is given the time.
"""

import collections

from fixgw.plugins.guidance import laws

CONE_RATE_DPS = 0.5     # deg/s of needle: 30 deg intercept within about 2 nm at 130 kt
SETTLE_S = 3.0          # the needle steady this long ends the hold
CONE_S = 60.0           # the longest hold, and the longest flag flown through
GRACE_S = 2.0           # a flag shorter than this is flown through anywhere
RATE_S = 2.0            # the needle's rate is measured over this
RATE_MIN_S = 1.0        # and not before this much of it
TO_GO_S = 20.0          # the needle's time to go that cues the station
TO_GO_DEV_DEG = 0.5     # and the least deviation it is measured on
CENTRED_DEG = 2.5       # a flag while TO inside quarter scale may be the cone


class Station:
    """Station passage for one VOR engagement."""

    def __init__(self, cone_rate=CONE_RATE_DPS, settle_s=SETTLE_S, cone_s=CONE_S,
                 grace_s=GRACE_S):
        self.cone_rate, self.settle_s = cone_rate, settle_s
        self.cone_s, self.grace_s = cone_s, grace_s
        self.seen = collections.deque()     # (t, deviation deg)
        self.crs = None                     # the course the needle measures from
        self.tf = None                      # the last good TO/FROM
        self.hold = None                    # when the hold began
        self.near = False                   # the hold was cued by the station
        self.calm = None                    # since when the needle is steady
        self.flag_at = None                 # when the flag's clock started
        self.good_at = None                 # since when the signal is good
        self.dev = None                     # the last good deviation, deg
        self.passed = None                  # when TO/FROM last changed

    @property
    def holding(self):
        return self.hold is not None

    def rate(self):
        """The needle's rate, deg/s, over the last ``RATE_S``; 0 until there
        is ``RATE_MIN_S`` of it."""
        if len(self.seen) < 2:
            return 0.0
        (t0, d0), (t1, d1) = self.seen[0], self.seen[-1]
        if t1 - t0 < RATE_MIN_S:
            return 0.0
        return (d1 - d0) / (t1 - t0)

    def gain(self, gain, now):
        return laws.vor_gain_after_passage(
            gain, None if self.passed is None else now - self.passed)

    def update(self, now, crs, dev, tf, flag):
        """One cycle: ``crs`` the course, true deg; ``dev`` the deviation,
        deg right of it; ``tf`` 1 TO or 2 FROM; ``flag`` why the signal is
        not good, or None. Returns why NAV is lost, or None."""
        if flag:
            self.seen.clear()
            self.calm = None
            self.good_at = None
            if self.flag_at is None:
                self.flag_at = now
            if self.hold is None:
                self.hold = now
                self.near = (self.tf == 1 and self.dev is not None
                             and abs(self.dev) <= CENTRED_DEG)
            if self.near:
                # From the hold or the flag's clock, whichever began first: a
                # flicker that outlives one hold never starts a fresh cone_s.
                return flag if now - min(self.hold, self.flag_at) > self.cone_s else None
            return flag if now - self.flag_at > self.grace_s else None
        if self.good_at is None:
            self.good_at = now
        if self.flag_at is not None and now - self.good_at >= self.settle_s:
            self.flag_at = None
        if self.crs is None or abs(laws.wrap180(crs - self.crs)) > 0.5:
            self.seen.clear()       # a new course: a new needle
        self.crs, self.dev = crs, dev
        self.seen.append((now, dev))
        while now - self.seen[0][0] > RATE_S:
            self.seen.popleft()
        rate = self.rate()
        fast = abs(rate) > self.cone_rate
        cue = tf == 1 and (fast or (abs(dev) >= TO_GO_DEV_DEG and dev * rate > 0
                                    and abs(dev) < TO_GO_S * abs(rate)))
        flipped = self.tf is not None and tf != self.tf
        self.tf = tf
        if flipped:
            self.passed = self.hold = now
            self.near, self.calm = True, None
        elif cue and (self.hold is None or not self.near):
            self.hold = now if self.hold is None else self.hold
            self.near, self.calm = True, None
        if self.hold is None:
            return None
        if fast or cue:
            self.calm = None
        elif self.calm is None:
            self.calm = now
        if (self.calm is not None and now - self.calm >= self.settle_s) \
                or now - self.hold >= self.cone_s:
            self.hold, self.near, self.calm = None, False, None
        return None
