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
  rises only when the filtered effort has stayed past ``RAISE_PCT`` for
  ``RAISE_S``.
- **Not in a turn.** A coordinated turn needs nose-up elevator, and trimming
  for it is wrong. In that flight a 22 deg bank swung the effort by 75
  points, from -55% to +21% and back. While the bank is past ``TURN_DEG`` the
  verdict is frozen: what shows stays, nothing new rises, nothing clears, and
  the timer does not run.
- **Enough to trim by on its own.** The pilot may have no other trim cue (a
  simulator yoke has no feel). Once up, the caution follows the filtered
  effort every cycle and clears as soon as it is inside ``CLEAR_PCT``, so the
  pilot trims the way it says until it goes out. The way is the way the
  servo is pushing, which is the way to trim: holding nose down is "trim
  nose down". Garmin's G1000 elevator mistrim caution means the same
  (190-00595-00 Rev. A, page 323).
- **A caution, never a lockout.** It refuses no mode, disengages nothing and
  never delays a disconnect. With the autopilot off, or no valid effort,
  there is nothing to say.

The limits are design choices, not published numbers. AC 25.1329-1C para
45d(3)(b) (page 28) asks for a timely alert of a sustained pitch command and
para 45d(2) for thresholds that are not a nuisance, and names no values.
Each is a ``connections/guidance.yaml`` option; FGCDISC sets them again on
the real servo, in its own units.
"""

NONE, NOSE_UP, NOSE_DOWN = 0, 1, 2      # APTRIM: the way to trim

RAISE_PCT = 20.0    # the filtered effort past this, held RAISE_S, raises it
RAISE_S = 10.0
CLEAR_PCT = 5.0     # and inside this clears it
TAU_S = 3.0         # the effort's filter
TURN_DEG = 10.0     # a bank past this is a turn: the verdict is frozen


class Trim:
    """One monitor, with its filter and timer."""

    def __init__(self, raise_pct=RAISE_PCT, raise_s=RAISE_S, clear_pct=CLEAR_PCT,
                 tau_s=TAU_S, turn_deg=TURN_DEG):
        self.raise_pct, self.raise_s, self.clear_pct = raise_pct, raise_s, clear_pct
        self.tau, self.turn_deg = tau_s, turn_deg
        self.reset()

    def reset(self):
        self.effort = None          # filtered, percent
        self.t = None
        self.past_since = None      # when the filtered effort went past RAISE_PCT
        self.state = NONE

    def update(self, effort, roll, engaged, now):
        """The way to trim this cycle: ``NONE``, ``NOSE_UP`` or ``NOSE_DOWN``.
        ``effort`` is ``ILPEFF`` and ``roll`` the EFIS's bank, each None when
        not valid; ``engaged`` is the autopilot's, not the flight director's."""
        if not engaged or effort is None:
            self.reset()
            return NONE
        if self.effort is None:
            self.effort = float(effort)
        else:
            dt = max(0.0, now - self.t)
            self.effort += (effort - self.effort) * min(1.0, dt / self.tau)
        self.t = now
        if roll is None or abs(roll) > self.turn_deg:
            # A turn, or no bank to tell: frozen, and the timer starts again
            # after it.
            self.past_since = None
            return self.state
        e = self.effort
        if self.state != NONE:
            if abs(e) < self.clear_pct:
                self.state, self.past_since = NONE, None
            else:
                self.state = NOSE_UP if e > 0 else NOSE_DOWN
            return self.state
        if abs(e) < self.raise_pct:
            self.past_since = None
            return NONE
        if self.past_since is None:
            self.past_since = now
        if now - self.past_since >= self.raise_s:
            self.state = NOSE_UP if e > 0 else NOSE_DOWN
        return self.state
