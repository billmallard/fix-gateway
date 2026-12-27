#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Is the airplane doing what the inner loop was asked? (SITLAP1, AER-8434;
#  FGCMON, AER-8623; doc/flight_guidance.md sections 4.6, 7.2 and 9.6;
#  the air-data check, ATTLAW2, AER-9183, section 3.6.4.)

"""The three monitors of section 9.6, LVL's recovery, measured, and the
air-data response check (``AirData``, 3.6.4).

- **The response check** (7.2, ``Lateral`` and ``Vertical``) reads only the
  EFIS's own sensors (``ROLL``, ``TRACK``, ``ALT``, ``VS``), never the inner
  loop's estimates. A mistrack is said on ``APMSG``, logged, and raised as
  ``AP MISTRACK``, a caution; it never disengages (section 7.2: "a mistrack
  in turbulence is not a failure").
- **The attitude and datum comparison** (9.6 item 2, 3.1, ``Miscompare``):
  the inner loop's own attitude against the EFIS's ``ROLL`` and ``PITCH``,
  and its altitude datum's drift. ``AP MISCOMPARE``, a warning; it never
  disengages.
- **The envelope monitor** (9.6 item 3, ``Envelope``) trusts no command: a
  bank past the limit plus 10 deg or a pitch past 20 deg, for 2 s. ``AP
  LIMIT``, a warning; the guidance computer disengages and stops its
  heartbeat (9.5). While a recovery is under way (LVL, or AP engaged outside
  the envelope) it tests the trend toward level instead (4.6).

The windows are section 7.2's proposals, from AFC8b, for decision D5:

| Request | Expected within | Mistrack when |
|---|---|---|
| heading or track change > 5 deg | bank toward it of half the limit in 5 s | bank the wrong way for 2 s, or none toward it after 5 s; both later by the time the roll rate takes to unwind a bank the other way (ROLLIN1) |
| heading or track hold | within 5 deg | off by more than 10 deg for 10 s |
| vertical speed | within 30% or 200 fpm after 15 s | outside for 10 s, or the wrong sign for 5 s |
| altitude hold | within 100 ft | more than 200 ft off for 5 s |
| any (FGCFD) | the inner loop's command within 5 deg of the FD law's | more than 10 deg apart for 3 s |
"""

import collections
import math

from fixgw.plugins.guidance.laws import FPM_TO_MPS, G_MPS2, path_angle, wrap180

TURN_MIN_DEG = 5.0
TURN_EXPECT_S = 5.0
WRONG_WAY_S = 2.0
HOLD_OFF_DEG = 10.0
HOLD_OFF_S = 10.0
HOLD_NEAR_DEG = 5.0
# In NAV, a target that moves (the intercept winding back toward the
# course) is judged by the turn rules, and by the hold rule only once it has
# stayed within TARGET_MOVE_DEG for TARGET_STEADY_S. HDG is unchanged (Bill,
# AER-8623, 2026-12-22: X-Plane run xp2 tripped the hold rule on a NAV
# capture flown 11 deg behind).
TARGET_MOVE_DEG = 2.0
TARGET_STEADY_S = 10.0
VS_SETTLE_S = 15.0
VS_OFF_S = 10.0
VS_WRONG_SIGN_S = 5.0
VS_TOL_FRAC = 0.30
VS_TOL_FPM = 200.0
ALT_OFF_FT = 200.0
ALT_OFF_S = 5.0
COMPARE_OFF_DEG = 10.0
COMPARE_OFF_S = 3.0

LEVEL_BANK_DEG = 3.0    # section 4.6: level is a bank under this
LEVEL_PITCH_DEG = 5.0
LEVEL_HOLD_S = 2.0

# FGCMON (sections 3.1, 4.6, 9.6), for decision D5.
MISCOMPARE_DEG = 5.0    # the inner loop's attitude against the EFIS's (AFC8b: < 1 deg)
MISCOMPARE_S = 2.0
DATUM_FT = 100.0        # the datum offset's drift (inner_loop.MISCOMPARE_FT)
ENVELOPE_MARGIN_DEG = 10.0  # a bank past the bank limit by this
ENVELOPE_PITCH_DEG = 20.0
ENVELOPE_S = 2.0
AWAY_DEG = 3.0          # recovering: further from level than the best reached
AWAY_S = 2.0
RECOVER_S = 10.0        # recovering: inside the envelope within this

# ATTLAW2: the air-data response check (doc/own_inner_loop.md section 4, S&C 3).
AIR_WINDOW_S = 5.0      # the vertical speed answers a pitch move within this
AIR_HISTORY_S = 15.0    # and the move is measured over up to this
AIR_PITCH_DEG = 3.0     # a pitch move this large
AIR_FRAC = 0.5          # with less than this of TAS x sin(move) is air data lost
AIR_ANSWER_S = 2.5      # a move counts once this old: the path and the indicator lag
AIR_BANK_DEG = 30.0     # banked past this, a pitch move is the turn's, not the path's
AIR_STEADY_G = 0.15     # a window starts in steady flight: VS changing by less than this


class Timer:
    """How long a condition has held."""

    def __init__(self):
        self.since = None

    def held(self, cond, now):
        if not cond:
            self.since = None
            return 0.0
        if self.since is None:
            self.since = now
        return now - self.since


class Lateral:
    """One lateral target, true degrees, watched from when it was set.
    ``roll``, the bank then, and ``roll_rate``, the guidance computer's
    (ROLLIN1): a bank away from the target is unwound at that rate first, so
    the turn rules wait that much longer."""

    def __init__(self, deg, bank, track, now, roll=0.0, roll_rate=0.0):
        self.deg, self.bank, self.at = deg, bank, now
        self.turning = abs(wrap180(deg - track)) > TURN_MIN_DEG
        away = (roll or 0.0) * wrap180(deg - track) < 0
        self.grace = (max(0.0, abs(roll) - LEVEL_BANK_DEG) / roll_rate
                      if away and roll_rate > 0 else 0.0)
        self.banked = False         # banked toward it by half the limit
        self.wrong = Timer()
        self.off = Timer()
        self.idle = Timer()         # moving target: not banked toward it
        self.flagged = None
        self.anchor = deg           # where the target last settled
        self.moved = None           # when it last moved from there

    def target(self, deg, now, moving_ok=False):
        """The target, as the guidance computer sends it now. With moving_ok
        (NAV), one that moves TARGET_MOVE_DEG from where it settled is moving
        until it has stayed put for TARGET_STEADY_S; otherwise the hold rule
        judges it as before."""
        self.deg = deg
        if moving_ok and abs(wrap180(deg - self.anchor)) > TARGET_MOVE_DEG:
            self.anchor, self.moved = deg, now

    def check(self, roll, track, now):
        """None, or (kind, text) for a mistrack: said once per kind."""
        err = wrap180(self.deg - track)
        if self.moved is not None and now - self.moved < TARGET_STEADY_S:
            return self._moving(roll, err, now)
        if self.turning and abs(err) > HOLD_NEAR_DEG:
            toward = roll * err > 0
            if toward and abs(roll) >= self.bank / 2.0:
                self.banked = True
            away = roll * err < 0 and abs(roll) > LEVEL_BANK_DEG
            if self.wrong.held(away, now) >= WRONG_WAY_S + self.grace:
                return "wrong", "turning the wrong way"
            if not self.banked and now - self.at >= TURN_EXPECT_S + self.grace:
                return "no bank", "no bank toward the target"
            return None
        self.turning = False
        if self.off.held(abs(err) > HOLD_OFF_DEG, now) >= HOLD_OFF_S:
            return "off", "%.0f deg off" % abs(err)
        return None

    def _moving(self, roll, err, now):
        """The turn rules against a moving target: banked the wrong way for
        WRONG_WAY_S, or not banked toward it for TURN_EXPECT_S. Lagging it is
        not a mistrack while the airplane turns after it."""
        self.off.held(False, now)
        self.turning = False
        if abs(err) <= HOLD_NEAR_DEG:
            self.wrong.held(False, now)
            self.idle.held(False, now)
            return None
        toward = roll * err > 0 and abs(roll) >= LEVEL_BANK_DEG
        away = roll * err < 0 and abs(roll) > LEVEL_BANK_DEG
        if self.wrong.held(away, now) >= WRONG_WAY_S + self.grace:
            return "wrong", "turning the wrong way"
        if self.idle.held(not toward, now) >= TURN_EXPECT_S + self.grace:
            return "no bank", "no bank toward the target"
        return None


class Vertical:
    """One vertical target: a rate (fpm) or an altitude (ft)."""

    def __init__(self, rate, alt, now):
        self.rate, self.alt, self.at = rate, alt, now
        self.off = Timer()
        self.sign = Timer()
        self.flagged = None

    def check(self, alt, vs, now):
        if self.alt is not None:
            if self.off.held(abs(alt - self.alt) > ALT_OFF_FT, now) >= ALT_OFF_S:
                return "off", "%.0f ft off" % abs(alt - self.alt)
            return None
        wrong = self.rate != 0 and vs * self.rate < 0 and abs(vs) > VS_TOL_FPM
        if self.sign.held(wrong, now) >= VS_WRONG_SIGN_S:
            return "sign", ("climbing the wrong way" if vs > 0 else "descending the wrong way")
        if now - self.at < VS_SETTLE_S:
            return None
        tol = max(VS_TOL_FRAC * abs(self.rate), VS_TOL_FPM)
        if self.off.held(abs(vs - self.rate) > tol, now) >= VS_OFF_S:
            return "off", "%+.0f fpm, not %+d" % (vs, self.rate)
        return None


class Compare:
    """The inner loop's commanded attitude against the flight director law's,
    run on the same targets (section 7.2's last row; FHA row AP-5): a large
    difference means one of them is wrong. Said once until they agree."""

    def __init__(self):
        self.off = Timer()
        self.flagged = False

    def check(self, il_roll, il_pitch, fd_roll, fd_pitch, now):
        """None, or (axis, text) for a mistrack: axis "lat" or "vert"."""
        roll = abs(wrap180(il_roll - fd_roll))
        pitch = abs(il_pitch - fd_pitch)
        apart = max(roll, pitch) > COMPARE_OFF_DEG
        held = self.off.held(apart, now)
        if not apart:
            self.flagged = False
            return None
        if self.flagged or held < COMPARE_OFF_S:
            return None
        self.flagged = True
        if roll >= pitch:
            return "lat", "roll command %.0f deg from the FD law's" % roll
        return "vert", "pitch command %.0f deg from the FD law's" % pitch


class Recovery:
    """LVL's recovery, measured (section 4.6), from the moment the inner loop
    has taken LVL (the bank at the press is the pilot's and the last mode's):
    the bank and pitch then, the worst bank after, the slowest roll toward
    level over any 1 s while banked, and the time until level (bank under
    3 deg, pitch under 5 deg) has held for LEVEL_HOLD_S. FGCMON's trend
    bound comes from these numbers."""

    def __init__(self, roll, pitch, now):
        self.roll0, self.pitch0, self.at = roll, pitch, now
        self.worst = abs(roll)
        self.last = (abs(roll), now)
        self.slowest = None
        self.level_since = None

    def update(self, roll, pitch, now):
        bank = abs(roll)
        self.worst = max(self.worst, bank)
        if now - self.last[1] >= 1.0:
            if self.last[0] > LEVEL_BANK_DEG:
                rate = (self.last[0] - bank) / (now - self.last[1])
                if self.slowest is None or rate < self.slowest:
                    self.slowest = rate
            self.last = (bank, now)
        if bank >= LEVEL_BANK_DEG or abs(pitch) >= LEVEL_PITCH_DEG:
            self.level_since = None
            return None
        if self.level_since is None:
            self.level_since = now
        if now - self.level_since < LEVEL_HOLD_S:
            return None
        return ("LVL: level from %.0f deg bank, %.0f deg pitch in %.1f s (worst %.0f deg);"
                " slowest roll toward level %s" % (
                    self.roll0, self.pitch0, self.level_since - self.at, self.worst,
                    "n/a" if self.slowest is None else "%.1f deg/s" % self.slowest))


class Miscompare:
    """Section 9.6 item 2 and section 3.1: two attitude sources that
    disagree, or an altitude datum that drifted, for ``MISCOMPARE_S``."""

    def __init__(self):
        self.held = Timer()

    def check(self, il_roll, il_pitch, datum, roll, pitch, now):
        """None, or the text of a miscompare that has held."""
        why = None
        if abs(wrap180(il_roll - roll)) > MISCOMPARE_DEG:
            why = "bank %.0f deg, inner loop %.0f" % (roll, il_roll)
        elif abs(il_pitch - pitch) > MISCOMPARE_DEG:
            why = "pitch %.0f deg, inner loop %.0f" % (pitch, il_pitch)
        elif datum > DATUM_FT:
            why = "altitude datum %.0f ft" % datum
        if self.held.held(why is not None, now) >= MISCOMPARE_S:
            return why
        return None


class Envelope:
    """Section 9.6 item 3: the one monitor that trusts no command. ``bank``
    is the bank limit the envelope is the margin past.

    ``recovering`` (section 4.6): LVL, or AP engaged outside the envelope
    (AP engages to 45 deg of bank), starts outside it. Testing the limit
    then would disengage a recovery 2 s in. So until the attitude is first
    inside the envelope, bank and pitch must not stay ``AWAY_DEG`` further
    from level than the best reached for ``AWAY_S``, and must be inside it
    within ``RECOVER_S``. From then on, the limit."""

    def __init__(self, bank, roll, pitch, now):
        self.bank = bank + ENVELOPE_MARGIN_DEG
        self.at = now
        self.recovering = self.outside(roll, pitch)
        self.best = (abs(roll), abs(pitch))
        self.away = Timer()
        self.held = Timer()

    def outside(self, roll, pitch):
        return abs(roll) > self.bank or abs(pitch) > ENVELOPE_PITCH_DEG

    def check(self, roll, pitch, now):
        """None, or the text of a trip."""
        out = self.outside(roll, pitch)
        if self.recovering:
            if not out:
                self.recovering = False
                self.held.held(False, now)
                return None
            b, p = abs(roll), abs(pitch)
            self.best = (min(self.best[0], b), min(self.best[1], p))
            away = b > self.best[0] + AWAY_DEG or p > self.best[1] + AWAY_DEG
            if self.away.held(away, now) >= AWAY_S:
                return "recovery diverging: bank %.0f deg, pitch %.0f deg" % (roll, pitch)
            if now - self.at >= RECOVER_S:
                return "not recovered in %.0f s: bank %.0f deg, pitch %.0f deg" % (
                    RECOVER_S, roll, pitch)
            return None
        if self.held.held(out, now) >= ENVELOPE_S:
            return "bank %.0f deg, pitch %.0f deg" % (roll, pitch)
        return None


class AirData:
    """ATTLAW2: the air-data response check, the guidance computer's beside
    the inner loop's (``doc/own_inner_loop.md`` section 4, S&C 3;
    ``doc/flight_guidance.md`` 3.6.4). A blocked static port is neither old
    nor bad: the altitude freezes and VS reads 0, and at attitude level our
    own law chases it. So when the pitch has moved more than
    ``AIR_PITCH_DEG`` and VS less than ``AIR_FRAC`` of ``TAS x sin(move)``,
    air data counts as lost. VS is taken as the flight path it gives at the
    TAS of its moment, so a climb that holds its rate while the speed bleeds
    off, with the nose rising, is not a loss (FGCSPD's capture at too little
    power, on the stand-in).

    - **Each part of the move is given time to answer**: it counts once it
      is ``AIR_ANSWER_S`` old, so the path (about 0.6 s behind the pitch at
      cruise) and the indicator (about 1 s) have answered it.
    - **The move is measured over ``AIR_WINDOW_S`` to ``AIR_HISTORY_S``.**
      The law chases a frozen static with its trim, at most 0.6 deg/s
      (``laws.PATH_TRIM_PER_S``): under 3 deg in any 5 s, so a 5 s window
      alone let it fly to the pitch clamp unseen.
    - **A window starts in steady flight**, with VS changing by less than
      ``AIR_STEADY_G``. The pitch an unload from a pull gives back is the
      angle of attack's, not the path's (10 deg a g at 105 KTAS in ATTX1).
      From steady flight a pitch move held 2.5 s is a path change, or a load
      factor that changes the path faster still. For the same reason the
      first ``AIR_ANSWER_S`` after the engage, ``at``, are not judged: LVL
      engaged in a 1.6 g pull gives back 4 deg of pitch at a steady path
      while it unloads (ATTLAW1's case).
    - **No window spans a bank past ``AIR_BANK_DEG``**: there the pitch
      carries the turn's load factor at a steady path.

    ``PITCH`` is the EFIS's attitude, which no air pressure moves."""

    def __init__(self, at):
        self.at = at
        self.samples = collections.deque()      # [t, pitch, path, vs, steady or None]
        self.judged = 0                         # samples whose steadiness is known

    def check(self, pitch, vs, tas, roll, now):
        """None, or the text of a loss."""
        if now - self.at < AIR_ANSWER_S - 1e-6:
            return None
        s = self.samples
        if abs(roll) > AIR_BANK_DEG:
            s.clear()
            self.judged = 0
            return None
        path = path_angle(vs, tas) if tas else None
        s.append([now, pitch, path, vs, None])
        while now - s[0][0] > AIR_HISTORY_S + 1e-6:
            s.popleft()
            self.judged = max(0, self.judged - 1)
        steady = AIR_STEADY_G * G_MPS2 / FPM_TO_MPS
        while self.judged < len(s) and now - s[self.judged][0] >= 1.0 - 1e-6:
            s[self.judged][4] = abs(vs - s[self.judged][3]) <= steady
            self.judged += 1
        if path is None:
            return None
        answered = next((p for t, p, _g, _v, _s in reversed(s) if now - t >= AIR_ANSWER_S - 1e-6),
                        None)
        if answered is None:
            return None
        for t0, p0, g0, v0, calm in s:
            if now - t0 < AIR_WINDOW_S - 1e-6:
                break
            move = answered - p0
            if not calm or g0 is None or abs(move) <= AIR_PITCH_DEG or abs(pitch - p0) <= AIR_PITCH_DEG:
                continue
            # TAS x sin(move) of VS, as a flight path: the move itself.
            moved = (path - g0) * (1.0 if move > 0 else -1.0)
            if moved < AIR_FRAC * abs(move):
                return "pitch %+.0f deg in %.0f s, VS %+.0f fpm" % (
                    pitch - p0, now - t0, vs - v0)
        return None
