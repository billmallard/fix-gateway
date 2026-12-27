#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Out-of-trim sensing while coupled (APTRIM1, AER-8979; fix-gateway#718;
#  doc/flight_guidance.md section 9.9, Bill's decision D8).

"""The out-of-trim verdict, with no bus.

The design has no pitch trim servo, and the pilot owns the throttle and the
trim. So every power or trim change while coupled is held by the pitch servo
as a standing force, and any release lets it go at once (section 9.9). On
2026-12-25 the X-Plane SR22 on ArduPlane held 53% of its elevator travel
nose down for 27 minutes against a trim near full nose up; the autopilot let
go at a gateway restart, and the nose went from level to 27 deg up in 0.7 s
and to 77 deg in 4 s. Nothing had told the pilot.

``Trim.update`` says, each cycle, which way the pilot should trim, from the
pitch effort the inner loop is holding (``ILPEFF``: percent of the pitch
servo's travel from its trim position, nose up positive).

- **Steady, not a gust.** The effort is filtered over ``TAU_S``. The caution
  rises only when the filtered effort has been past ``RAISE_PCT`` for
  ``RAISE_S`` of level flight.
- **Not in a turn.** A coordinated turn needs nose-up elevator, and trimming
  for it is wrong. In that flight a 22 deg bank swung the effort by 75
  points, from -55% to +21% and back. While the bank is past ``TURN_DEG`` the
  verdict is frozen: what shows stays, nothing new rises, nothing clears. The
  hold **pauses** through the turn rather than starting again, so the bank
  excursions of turbulence or a NAV correction do not keep it from ever
  rising (Safety and Compliance review F3: a 53% effort with a 1 s excursion
  every 8 s never rose in 600 s when the hold restarted).
- **Enough to trim by on its own.** The pilot may have no other trim cue (a
  simulator yoke has no feel). Once up, the caution follows the effort on a
  short filter (``FOLLOW_TAU_S``) every cycle and clears as soon as that is
  inside ``CLEAR_PCT``, so the pilot trims the way it says until it goes
  out, and a brisk trim run is not carried past zero by the slow filter's
  lag (review F2: on the 3 s filter, trimming at 10%/s cleared at +21% and
  rose the other way 19.5 s later). The way is the way the servo is
  pushing, which is the way to trim: holding nose down is "trim nose down".
  Garmin's G1000 elevator mistrim caution means the same (190-00595-00 Rev.
  A, page 323).
- **A gust is not trimmed.** It clears only after the follow filter has
  stayed inside ``CLEAR_PCT`` for ``CLEAR_DWELL_S`` (review F5: without the
  dwell, gusts in the elevator put the line out while still out of trim).
- **Lost data is not trimmed.** With the effort invalid while engaged, the
  verdict is frozen and the hold pauses: a caution showing stays (review
  F1: clearing on a dropout looked exactly like trimming it out).
- **A caution, never a lockout.** It refuses no mode, disengages nothing and
  never delays a disconnect. With the autopilot off there is nothing to say,
  and an inner loop that never reports an effort raises nothing.

The limits are design choices, not published numbers. The raise limit is
set from a measured release: on X-Plane's SR22 a release hands off at 20%
pitched the nose up 13.5 deg in 2 s, and at 4% 2.3 deg, about 0.7 deg per
point (APTRIM1 xp3, 2026-12-27). 8% keeps an unannounced release near the
5 deg in 2 s this design takes as minor; 3% clears inside the steady-trim
noise (about 2% standard deviation) without flickering off at 8%. AC 25.1329-1C para
45d(3)(b) (page 28) asks for a timely alert of a sustained pitch command and
para 45d(2) for thresholds that are not a nuisance, and names no values.
Each is a ``connections/guidance.yaml`` option; FGCDISC sets them again on
the real servo, in its own units.
"""

NONE, NOSE_UP, NOSE_DOWN = 0, 1, 2      # APTRIM: the way to trim

RAISE_PCT = 8.0     # the filtered effort past this, held RAISE_S, raises it
RAISE_S = 10.0
CLEAR_PCT = 3.0     # and inside this, on the follow filter, clears it
TAU_S = 3.0         # the effort's filter, for raising
FOLLOW_TAU_S = 0.5  # the effort's filter once the caution is up
CLEAR_DWELL_S = 1.0  # inside CLEAR_PCT this long before it clears
TURN_DEG = 10.0     # a bank past this is a turn: the verdict is frozen


def way(effort):
    return NOSE_UP if effort > 0 else NOSE_DOWN


class Trim:
    """One monitor, with its two filters and its hold."""

    def __init__(self, raise_pct=RAISE_PCT, raise_s=RAISE_S, clear_pct=CLEAR_PCT,
                 tau_s=TAU_S, turn_deg=TURN_DEG, follow_tau_s=FOLLOW_TAU_S,
                 clear_dwell_s=CLEAR_DWELL_S):
        self.raise_pct, self.raise_s, self.clear_pct = raise_pct, raise_s, clear_pct
        self.tau, self.follow_tau, self.turn_deg = tau_s, follow_tau_s, turn_deg
        self.clear_dwell = clear_dwell_s
        self.reset()

    def reset(self):
        self.effort = None          # filtered over tau, percent
        self.follow = None          # filtered over follow_tau, percent
        self.t = None
        self.held_s = 0.0           # level time past RAISE_PCT, paused in a turn
        self.inside_since = None    # when the follow filter came inside CLEAR_PCT
        self.state = NONE

    def update(self, effort, roll, engaged, now):
        """The way to trim this cycle: ``NONE``, ``NOSE_UP`` or ``NOSE_DOWN``.
        ``effort`` is ``ILPEFF`` and ``roll`` the EFIS's bank, each None when
        not valid; ``engaged`` is the autopilot's, not the flight director's."""
        if not engaged:
            self.reset()
            return NONE
        dt = 0.0 if self.t is None else max(0.0, now - self.t)
        self.t = now
        if effort is None:
            # Lost data: frozen, the hold paused. Never read as trimmed.
            return self.state
        if self.effort is None:
            self.effort = self.follow = float(effort)
        else:
            self.effort += (effort - self.effort) * min(1.0, dt / self.tau)
            self.follow += (effort - self.follow) * min(1.0, dt / self.follow_tau)
        if roll is None or abs(roll) > self.turn_deg:
            # A turn, or no bank to tell: frozen, the hold paused.
            return self.state
        if self.state != NONE:
            # Clears only after CLEAR_DWELL_S inside, so a gust's swing
            # through the band does not read as trimmed (Safety and
            # Compliance F5); a brisk overshoot flips the way instead.
            if abs(self.follow) < self.clear_pct:
                if self.inside_since is None:
                    self.inside_since = now
                if now - self.inside_since >= self.clear_dwell:
                    self.state, self.held_s, self.inside_since = NONE, 0.0, None
            else:
                self.inside_since = None
                self.state = way(self.follow)
            return self.state
        if abs(self.effort) < self.raise_pct:
            self.held_s = 0.0
            return NONE
        self.held_s += dt
        if self.held_s >= self.raise_s:
            self.state = way(self.effort)
        return self.state
