#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Is the airplane doing what the inner loop was asked? (SITLAP1, AER-8434;
#  FGCMON, AER-8623; doc/flight_guidance.md sections 4.6, 7.2 and 9.6;
#  the air-data check, ATTLAW2, AER-9183, section 3.6.4; the early
#  divergence rows, APMON1, fix-gateway#815.)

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
| heading or track change > 5 deg | bank toward it of half the law's bank for the change (HDGMON1) in 5 s | bank the wrong way for 2 s, or none toward it after 5 s; both later by the time the roll rate takes to unwind a bank the other way (ROLLIN1) |
| heading or track hold | within 5 deg | off by more than 10 deg for 10 s |
| vertical speed | within 30% or 200 fpm after 15 s | outside for 10 s, or the wrong sign for 5 s |
| altitude hold | within 100 ft | more than 200 ft off for 5 s |
| vertical target, early (APMON1, ``Diverge``) | the rate away from the target closing | over 300 fpm away and growing 100 fpm a second for 0.7 s, or not closing for 3 s; not while the pitch moves against it, nor before the target is first reached |
| LVL's arrest (APMON1, ``Arrest``) | 200 fpm less than the worst since the press within 4 s of the bank under 30 deg | not so |
| any (FGCFD) | the inner loop's command within 5 deg of the FD law's | more than 10 deg apart for 3 s |
| attitude level, per axis (``Response``; ATTBOUND1, 9.11 item 4) | within 3 deg of the band between the command as flown and its ``(s+1)^-2`` response | more than 5 deg off it for 3 s |

At attitude level the FGCFD row compares one law with itself, so it is not
judged on an axis flown at that level; the attitude row is.
"""

import collections
import math

from fixgw.plugins.guidance.laws import FD_BANK_GAIN, FPM_TO_MPS, G_MPS2, wrap180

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
# APMON1: the early divergence row (7.2; 9.11 and 9.12), for Safety and
# Compliance's review. Away from the mode's target faster than DIVERGE_FPM
# and, over the last DIVERGE_GROW_S, either still growing by
# DIVERGE_GROW_FPM for DIVERGE_S, or not closing by DIVERGE_CLOSE_FPM for
# DIVERGE_STEADY_S: a correct hold, a capture and a target change all close
# it. Not while the pitch has moved DIVERGE_PITCH_DEG against it over the
# same window: a correct law fighting a gust (the turbulence sweep in
# doc/evidence/apmon1/). Judged only once the rate away has been under
# DIVERGE_FPM since the target was set: one never reached is the window rows'.
DIVERGE_FPM = 300.0
DIVERGE_GROW_S = 1.0
DIVERGE_GROW_FPM = 100.0
DIVERGE_S = 0.7
DIVERGE_CLOSE_FPM = 50.0
DIVERGE_STEADY_S = 3.0
DIVERGE_PITCH_DEG = 0.3
# APMON1, LVL: a climb or descent of at least ARREST_MIN_FPM at the press
# that is not ARREST_FPM less than the worst since within ARREST_S, counted
# from the bank under ARREST_BANK_DEG (LVL rolls level before it pulls,
# 3.6.4). A healthy LVL's descent grows for about 2 s first: the pitch lags
# the command and the VSI the height.
ARREST_MIN_FPM = 500.0
ARREST_FPM = 200.0
ARREST_S = 4.0
ARREST_BANK_DEG = 30.0
# The reduction counts as the arrest only once it has held this long: one
# sample under it was a gust dip in AERO's review of fix-gateway#847, and a
# wrong law then went on descending with nothing said.
ARREST_HOLD_S = 1.0
# The pull holds it off no later than this from the bank under
# ARREST_BANK_DEG: a provider clipping a wrong law's descent raises the nose
# too, and a healthy recovery in a down-draft was reducing by 6.6 s in the
# turbulence of doc/evidence/apmon1/.
ARREST_PULL_S = 7.0
# Nor while the climb or descent is still growing this much over the last
# DIVERGE_GROW_S: a pull that is not slowing it is a provider's clip, not a
# recovery (doc/evidence/apmon1/).
ARREST_PULL_GROW_FPM = 150.0
COMPARE_OFF_DEG = 10.0
COMPARE_OFF_S = 3.0
RESPONSE_TAU_S = 1.0    # (s+1)^-2: two lags of this, the response every
                        # attitude provider must meet (3.6.1)
RESPONSE_OFF_DEG = 5.0
RESPONSE_OFF_S = 3.0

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

# ATTLAW2: the air-data response check (doc/own_inner_loop.md section 4, S&C 3),
# on a vertical speed no air pressure moves (Safety and Compliance's review of
# fix-gateway#801, option a).
AIR_WINDOW_S = 5.0      # the shortest window judged
AIR_HISTORY_S = 15.0    # and the longest
AIR_AGREE_FPM = 300.0   # the two changes of VS agree within this
AIR_BIAS_G = 0.02       # and, on an integrated accelerometer, this bias over the window
AIR_VSI_LAG_S = 1.0     # the reference lagged as an indicator lags (X-Plane's: 1.1 s)
AIR_SLOP_S = 1.0        # and this much of its rate allowed for an indicator's other lag
AIR_HOLD_S = 1.0        # the disagreement holds this long
AIR_SETTLE_S = 3.0      # on ANORM, no window starts this soon after the reference
                        # does: the indicator's lag is not known until then (AIRLAG1)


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
    the turn rules wait that much longer. ``gain``, the bank per degree of
    error the law asks near the target (ILOOP4's turn-rate law lowers it at
    low speed)."""

    def __init__(self, deg, bank, track, now, roll=0.0, roll_rate=0.0, gain=FD_BANK_GAIN):
        self.deg, self.bank, self.at = deg, bank, now
        self.turning = abs(wrap180(deg - track)) > TURN_MIN_DEG
        # HDGMON1 (Bill, 2026-12-28): half the bank the law commands for this
        # change, not half the limit. The law banks ``gain`` deg per deg of
        # error, so a 10 deg change is flown at 10 deg or less and never reached
        # half of a 25 deg limit (ATTEXIT1 e4: banked 9.5 deg toward it, mistrack).
        self.expect = min(bank, gain * abs(wrap180(deg - track))) / 2.0
        away = (roll or 0.0) * wrap180(deg - track) < 0
        self.grace = (max(0.0, abs(roll) - LEVEL_BANK_DEG) / roll_rate
                      if away and roll_rate > 0 else 0.0)
        self.banked = False         # banked toward it by self.expect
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
            if toward and abs(roll) >= self.expect:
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
        self.diverge = Diverge()
        self.established = False    # the rate away under DIVERGE_FPM since the target was set

    def sense(self, alt, vs):
        """+1 where away from the target is up, -1 where it is down: above
        or below the held altitude in a hold, faster or slower than the
        target's rate in VS."""
        if self.alt is not None:
            return -1.0 if alt < self.alt else 1.0
        return -1.0 if vs < self.rate else 1.0

    def check(self, alt, vs, now, pitch=None):
        """None, or (kind, text) for a mistrack. The window rows first: the
        divergence row is the earliest, and the later rows still say theirs.
        ``pitch``, the EFIS's, gates the divergence row (``Diverge``)."""
        sense = self.sense(alt, vs)
        away = sense * (vs - (self.rate if self.alt is None else 0.0))
        # A target not yet reached (a VS the airplane cannot fly, an ALT press
        # still arresting) is the window rows' to judge, not a divergence.
        self.established = self.established or away < DIVERGE_FPM
        diverging = self.established and self.diverge.check(away, sense, pitch, now)
        why = self._window(alt, vs, now)
        if why is not None or not diverging:
            return why
        if self.alt is not None:
            return "diverging", "diverging %+.0f fpm, check pitch" % vs
        return "diverging", "%+.0f fpm diverging from %+d, check pitch" % (vs, self.rate)

    def _window(self, alt, vs, now):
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


class Diverge:
    """APMON1's divergence row: a rate away from the mode's target over
    ``DIVERGE_FPM`` that has grown by ``DIVERGE_GROW_FPM`` over the last
    ``DIVERGE_GROW_S``, both for ``DIVERGE_S``; or one that has not closed by
    ``DIVERGE_CLOSE_FPM`` over it, for ``DIVERGE_STEADY_S``, a wrong law
    that settles into a steady rate away. No correct hold asks for a rate
    away, and one a disturbance gave it is closed again: a correct law
    shrinks the rate away, a wrong one grows or keeps it. A law that is
    pitching against it, ``DIVERGE_PITCH_DEG`` over the window, is correcting
    a disturbance and is not judged: in turbulence the rate away comes and
    goes while the pitch fights it, and a wrong law's pitch moves with the
    divergence or not at all. Held until the rate away is back under
    ``DIVERGE_FPM``. Only the EFIS's ``ALT``, ``VS`` and ``PITCH`` are read,
    never the law's command, so it judges a wrong law at either level."""

    def __init__(self):
        self.history = collections.deque()      # (t, rate away, pitch)
        self.growing = Timer()
        self.steady = Timer()
        self.on = False

    def check(self, away, sense, pitch, now):
        """True while diverging. ``sense`` +1 when the divergence is upward,
        -1 downward; ``pitch`` the EFIS's, or None for no pitch gate."""
        h = self.history
        h.append((now, away, pitch))
        # The reference is the newest sample at least DIVERGE_GROW_S old: on
        # a cycle that jitters, the oldest one kept inside the window is never
        # quite that old (X-Plane run m1, doc/evidence/apmon1/).
        while len(h) > 1 and now - h[1][0] >= DIVERGE_GROW_S - 1e-6:
            h.popleft()
        if self.on:
            self.on = away > DIVERGE_FPM
            return self.on
        full = now - h[0][0] >= DIVERGE_GROW_S - 1e-6
        change = away - h[0][1]
        against = (pitch is not None and h[0][2] is not None
                   and sense * (h[0][2] - pitch) > DIVERGE_PITCH_DEG)
        fast = away > DIVERGE_FPM and full and not against
        if (self.growing.held(fast and change > DIVERGE_GROW_FPM, now) >= DIVERGE_S - 1e-6
                or self.steady.held(fast and change > -DIVERGE_CLOSE_FPM, now)
                >= DIVERGE_STEADY_S - 1e-6):
            self.on = True
        return self.on


class Arrest:
    """APMON1, LVL (4.6): the climb or descent at the press is being
    arrested. ``vs`` at the press; from the moment the bank is under
    ``ARREST_BANK_DEG`` (LVL rolls level before it pulls), it must be
    ``ARREST_FPM`` less than the worst since the press within ``ARREST_S``,
    and it counts as arrested once it has stayed that much less for
    ``ARREST_HOLD_S``: a dip that comes back is not an arrest. At the time,
    a rate that is not that much less is said; one that is, but has not yet
    held, is waited for, and so is one while the pitch has moved
    ``DIVERGE_PITCH_DEG`` toward level over the last ``DIVERGE_GROW_S`` and
    the rate has not grown ``ARREST_PULL_GROW_FPM`` over it (a correct
    recovery in a down-draft is still pulling and slowing the descent; a
    wrong law holds its pitch, or the provider's clip raises it while the
    descent goes on growing), until ``ARREST_PULL_S``. An arrest whose rate grows back past the worst is judged again
    (an up-draft that eased a wrong law, AERO on fix-gateway#847). A rate
    under ``ARREST_MIN_FPM`` at the press is not judged. Said once;
    ``active`` until the arrest has held."""

    def __init__(self, vs, now):
        self.vs0 = vs
        self.worst = abs(vs)
        self.at = None              # the pull's start: the bank under ARREST_BANK_DEG
        self.judged = abs(vs) >= ARREST_MIN_FPM
        self.arrested = False
        self.active = False
        self.under = Timer()        # how long the rate has been ARREST_FPM under the worst
        self.history = collections.deque()      # (t, pitch, vs)

    def pulling(self, pitch, vs, now):
        """The pitch has moved toward level, against the climb or descent,
        by DIVERGE_PITCH_DEG over the last DIVERGE_GROW_S, and the climb or
        descent has not grown by ARREST_PULL_GROW_FPM over it."""
        if pitch is None:
            return False
        h = self.history
        h.append((now, pitch, vs))
        while len(h) > 1 and now - h[1][0] >= DIVERGE_GROW_S - 1e-6:
            h.popleft()
        up = 1.0 if self.vs0 < 0 else -1.0
        grown = -up * (vs - h[0][2])
        return up * (pitch - h[0][1]) > DIVERGE_PITCH_DEG and grown < ARREST_PULL_GROW_FPM

    def check(self, roll, vs, now, pitch=None):
        """None, or the text of a recovery that is not happening. ``pitch``,
        the EFIS's, holds it off while the recovery is pulling."""
        if not self.judged:
            return None
        pulling = self.pulling(pitch, vs, now)
        if self.arrested:
            if vs * self.vs0 > 0 and abs(vs) > self.worst:
                self.arrested = False       # grown back past the worst: judged again
                self.under = Timer()
            else:
                return None
        if vs * self.vs0 > 0:
            self.worst = max(self.worst, abs(vs))
        reduced = abs(vs) <= self.worst - ARREST_FPM or vs * self.vs0 <= 0
        if self.under.held(reduced, now) >= ARREST_HOLD_S - 1e-6:
            self.arrested, self.active = True, False     # not judged again
            return None
        if self.at is None:
            if abs(roll) >= ARREST_BANK_DEG:
                return None
            self.at = now
        late = now - self.at >= ARREST_PULL_S - 1e-6
        if self.active or reduced or (pulling and not late) or now - self.at < ARREST_S - 1e-6:
            return None
        self.active = True
        return "%s not reducing, check pitch" % ("descent" if self.vs0 < 0 else "climb")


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


class Response:
    """Section 7.2's attitude row (9.11 item 4), for the axes an inner loop
    flies at attitude level: the EFIS's attitude against the command as
    flown (``ILPITCH``, ``ILROLL``, after the provider's clip) and its
    required response ``(s+1)^-2``. 3.6.1 makes that response the slowest a
    provider may be, so the attitude is judged against the band between the
    two: a provider faster than it (X-Plane's roll, a stand-in that answers
    in a cycle) is inside, and one that does not fly what it says it flies
    is outside. A wrong law flown well is the target rows' to catch. Starts
    on the attitude flown, so an engage is no step. Said once per axis until
    it is back inside."""

    def __init__(self, roll, pitch, now):
        self.model = {"lat": [roll, roll], "vert": [pitch, pitch]}
        self.at = now
        self.off = {"lat": Timer(), "vert": Timer()}
        self.flagged = {"lat": False, "vert": False}

    def expected(self, axis):
        """The required response's attitude now."""
        return self.model[axis][1]

    def check(self, axes, il_roll, il_pitch, roll, pitch, now):
        """``axes``, the axes flown at attitude level ("lat", "vert").
        None, or (axis, text) for a mistrack."""
        k = 1.0 - math.exp(-max(0.0, now - self.at) / RESPONSE_TAU_S)
        self.at = now
        why = None
        for axis, cmd, flown in (("lat", il_roll, roll), ("vert", il_pitch, pitch)):
            m = self.model[axis]
            m[0] += k * (cmd - m[0])
            m[1] += k * (m[0] - m[1])
            if axis not in axes:
                continue
            lo, hi = min(cmd, m[1]), max(cmd, m[1])
            off = max(0.0, lo - flown, flown - hi)
            if self.off[axis].held(off > RESPONSE_OFF_DEG, now) < RESPONSE_OFF_S:
                if off <= RESPONSE_OFF_DEG:
                    self.flagged[axis] = False
                continue
            if not self.flagged[axis] and why is None:
                self.flagged[axis] = True
                why = axis, "%s %.0f deg from its command" % (
                    "bank" if axis == "lat" else "pitch", off)
        return why

    @property
    def active(self):
        return any(self.flagged.values())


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
    own law chases it. So the change of ``VS`` over each window of
    ``AIR_WINDOW_S`` to ``AIR_HISTORY_S`` is compared with the change of a
    vertical speed no air pressure moves. Disagreeing by more than
    ``AIR_AGREE_FPM`` for ``AIR_HOLD_S`` is air data lost.

    - **The reference**, by preference: the geometric vertical speed of the
      flight path against the ground, ``GS x tan(VPATH)``, where it is written
      (the simulators); else the normal accelerometer, ``ANORM``, integrated
      as ``g cos(path) (n cos(bank) - cos(path))``, with ``AIR_BIAS_G`` of
      bias allowed over the window. The path there is taken as the pitch, so
      no air data enters the reference: a blocked pitot's TAS did, through
      ``VS / TAS``. For a body-axis accelerometer in steady flight
      ``ANORM = cos(pitch)``, so the angle of attack costs nothing; what is
      left out is ``sin(pitch)`` times the acceleration along the body axis.
      That is 0.03 to 0.06 g in a takeoff's climb-out or a go-around (2 m/s/s
      at 11 deg of pitch: AIRLAG1), past the bias allowed, so where the
      longitudinal accelerometer ``along`` (``ALONG``: forward, ``sin(pitch)``
      at rest) is given the vertical acceleration is taken with the ball
      centred, ``g (along sin(pitch) + n cos(pitch) cos(bank) - 1)``; with
      ``along`` at ``sin(pitch)`` the two forms are the same. Both leave out
      the lateral term, ``ALAT sin(bank) cos(pitch)``: in a steady straight
      slip they read ``-g sin(bank)**2 cos(pitch)**2`` that is not there, and
      a slip held 12 deg wing low or more trips the check with true air data
      (Safety and Compliance on #857; dev the same). ALAT is not taken until
      its writers agree on what it is (stratux writes a slip proxy). With
      neither reference, no check (``check`` says so with None and
      ``source`` None).
    - **The reference starts on the indicator's own reading** (AIRLAG1).
      Started on the flight path with no rate, it read an indicator still
      catching up as a disagreement: X-Plane's VSI 680 fpm off the path
      after NOPT1's air start disconnected LVL with true air data, and so
      does any engage in a pull. On the flight path that is the whole
      indicator's state, so the first window starts there. On ``ANORM`` the
      integrated reference has no level of its own to start from, so how
      far the indicator is behind is not known; no window starts in the
      first ``AIR_SETTLE_S``, while the lagged reference settles as the
      indicator does. A static frozen before the engage is caught that much
      later there; one that freezes engaged, as before.
    - **The reference is lagged as an indicator lags** (``AIR_VSI_LAG_S``),
      and ``AIR_SLOP_S`` of its rate at each end of the window is allowed
      besides, so a pull is not a disagreement while the VSI catches up: an
      indicator lagging by other than ``AIR_VSI_LAG_S`` is off by that
      difference times the rate, at the window's start as at its end (a
      window starting in LVL's pull disconnected one indicator with no lag).
    - **Pitch is not an input.** An earlier form judged a pitch move against
      VS, and pitch is the path plus the angle of attack: it disconnected on a
      flap extension and a deceleration at a held altitude, and after a
      nose-high LVL recovery as the speed built (S&C and AERO on #801). A
      change of angle of attack at a steady path moves neither VS.

    ``at`` is the engage; ``since`` the reference's start, the first
    sample since the engage or since the reference changed."""

    def __init__(self, at):
        self.at = at
        self.source = None
        self.samples = collections.deque()      # (t, vs, reference lagged, its rate)
        self.ref = self.lagged = self.rate = 0.0
        self.last = self.since = None
        self.bad_since = None

    def _reset(self, source):
        self.source = source
        self.samples.clear()
        self.ref = self.lagged = self.rate = 0.0
        self.last = self.since = None
        self.bad_since = None

    def check(self, vs, now, geo=None, anorm=None, roll=0.0, pitch=0.0, along=None):
        """None, or the text of a loss. ``geo`` the geometric VS, fpm;
        ``anorm`` the normal load factor and ``along`` the longitudinal
        accelerometer, g (``along`` None: not written); ``roll`` and
        ``pitch`` deg."""
        source = "path" if geo is not None else ("ANORM" if anorm is not None else None)
        if source != self.source:
            self._reset(source)
        if source is None:
            return None
        dt = 0.0 if self.last is None else max(0.0, now - self.last)
        self.last = now
        if not self.samples:
            self.since = now
        if source == "path":
            ref = geo
        else:
            g, r = math.radians(pitch), math.radians(roll)
            if along is None:
                accel = G_MPS2 * math.cos(g) * (anorm * math.cos(r) - math.cos(g))
            else:
                accel = G_MPS2 * (along * math.sin(g) + anorm * math.cos(g) * math.cos(r) - 1.0)
            ref = (self.ref if self.samples else vs) + accel / FPM_TO_MPS * dt
        was = self.lagged
        if not self.samples:
            self.lagged = vs        # the indicator's own reading (AIRLAG1)
        else:
            self.lagged += (ref - self.lagged) * min(1.0, dt / AIR_VSI_LAG_S)
        self.rate = (self.lagged - was) / dt if dt > 0 else 0.0
        self.ref = ref
        s = self.samples
        s.append((now, vs, self.lagged, self.rate))
        while now - s[0][0] > AIR_HISTORY_S + 1e-6:
            s.popleft()
        first = max(self.at, self.since) + (AIR_SETTLE_S if source == "ANORM" else 0.0) - 1e-6
        bias = AIR_BIAS_G * G_MPS2 / FPM_TO_MPS if source == "ANORM" else 0.0
        worst = None
        for t0, v0, r0, rate0 in s:
            if t0 < first:
                continue
            w = now - t0
            if w < AIR_WINDOW_S - 1e-6:
                break
            off = (vs - v0) - (self.lagged - r0)
            tol = AIR_AGREE_FPM + bias * w + AIR_SLOP_S * (abs(self.rate) + abs(rate0))
            if abs(off) > tol and (worst is None or abs(off) - tol > worst[0]):
                worst = (abs(off) - tol, w, vs - v0, self.lagged - r0)
        if worst is None:
            self.bad_since = None
            return None
        if self.bad_since is None:
            self.bad_since = now
        if now - self.bad_since < AIR_HOLD_S - 1e-6:
            return None
        return "VS %+.0f fpm in %.0f s, %s %+.0f" % (
            worst[2], worst[1], "flight path" if source == "path" else "accelerometer", worst[3])
