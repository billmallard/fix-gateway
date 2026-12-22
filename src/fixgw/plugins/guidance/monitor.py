#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Is the airplane doing what the inner loop was asked? (SITLAP1, AER-8434;
#  doc/flight_guidance.md sections 4.6 and 7.2.)

"""The response check of section 7.2, and LVL's recovery, measured.

Both read only the EFIS's own sensors (``ROLL``, ``TRACK``, ``ALT``, ``VS``),
never the inner loop's estimates. In this stage they are measurements, not
alerts: a mistrack is said on ``APMSG`` and logged, and never disengages
(section 7.2: "a mistrack in turbulence is not a failure"). Raising
``AP MISTRACK`` on CAS, and LVL's trend test as a limit, are FGCMON's.

The windows are section 7.2's proposals, from AFC8b, for decision D5:

| Request | Expected within | Mistrack when |
|---|---|---|
| heading or track change > 5 deg | bank toward it of half the limit in 5 s | bank the wrong way for 2 s, or none toward it after 5 s |
| heading or track hold | within 5 deg | off by more than 10 deg for 10 s |
| vertical speed | within 30% or 200 fpm after 15 s | outside for 10 s, or the wrong sign for 5 s |
| altitude hold | within 100 ft | more than 200 ft off for 5 s |
| any (FGCFD) | the inner loop's command within 5 deg of the FD law's | more than 10 deg apart for 3 s |
"""

from fixgw.plugins.guidance.laws import wrap180

TURN_MIN_DEG = 5.0
TURN_EXPECT_S = 5.0
WRONG_WAY_S = 2.0
HOLD_OFF_DEG = 10.0
HOLD_OFF_S = 10.0
HOLD_NEAR_DEG = 5.0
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
    """One lateral target, true degrees, watched from when it was set."""

    def __init__(self, deg, bank, track, now):
        self.deg, self.bank, self.at = deg, bank, now
        self.turning = abs(wrap180(deg - track)) > TURN_MIN_DEG
        self.banked = False         # banked toward it by half the limit
        self.wrong = Timer()
        self.off = Timer()
        self.flagged = None

    def check(self, roll, track, now):
        """None, or (kind, text) for a mistrack: said once per kind."""
        err = wrap180(self.deg - track)
        if self.turning and abs(err) > HOLD_NEAR_DEG:
            toward = roll * err > 0
            if toward and abs(roll) >= self.bank / 2.0:
                self.banked = True
            away = roll * err < 0 and abs(roll) > LEVEL_BANK_DEG
            if self.wrong.held(away, now) >= WRONG_WAY_S:
                return "wrong", "turning the wrong way"
            if not self.banked and now - self.at >= TURN_EXPECT_S:
                return "no bank", "no bank toward the target"
            return None
        self.turning = False
        if self.off.held(abs(err) > HOLD_OFF_DEG, now) >= HOLD_OFF_S:
            return "off", "%.0f deg off" % abs(err)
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
