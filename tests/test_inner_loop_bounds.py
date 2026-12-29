"""The bounds and limits of an attitude-level provider (ATTBOUND1;
doc/flight_guidance.md section 9.11, items 1 and 2): ``fixgw.inner_loop.
Bounds``, with no database and no provider, on a clock the test moves.

Each bound has a case that trips it and a case beside it that must not: a
bound that releases a real manoeuvre is an automatic disconnect out of trim
(AP-10), so the near misses matter as much as the trips.
"""

import math

import pytest

from fixgw import inner_loop
from fixgw.inner_loop import (AIR_DATA_LOST, PAST_ALTITUDE, RATE_FAR, TURNING_AWAY, Bounds,
                              Own, Target)

DT = 0.1
G = 9.80665
KT = 0.514444


def own(alt=6000.0, vs=0.0, heading=90.0, track=None, pitch=0.0, bank=0.0, tas=150.0, geo=None):
    return Own(alt, vs, heading, heading if track is None else track, pitch, bank, tas, geo)


def fly(b, seconds, pitch=0.0, bank=0.0, lat=None, vert=None, state=None, t0=0.0, each=None):
    """``seconds`` of 10 Hz cycles from ``t0``: the last ``Bounded``, and
    the first trip's time (None for none). ``each(t)`` gives an ``Own`` per
    cycle, else ``state`` holds."""
    first, out = None, None
    for i in range(1, int(round(seconds / DT)) + 1):
        t = t0 + i * DT
        out = b.fly(pitch, bank, lat, vert, each(t) if each else state or own(), t)
        if out.why and first is None:
            first = t
    return out, first


def q_band(n, tas_kt=150.0):
    """deg/s of pitch command for ``n`` g at ``tas_kt``."""
    return math.degrees(n * G / (tas_kt * KT))


# --------------------------------------------------------------------------
# Item 1: altitude
# --------------------------------------------------------------------------
VS_DOWN = Target("VS", (-500, 6000))
ALT_6000 = Target("ALT", (6000,))
SETTLED = 10.0


def settled(vert, alt):
    """Bounds that have held ``vert`` for ``SETTLED`` s, level at ``alt``:
    the altitude bound judges a target from its arrest time after it
    changes."""
    b = Bounds(0.0, 0.0, 0.0)
    fly(b, SETTLED, vert=vert, state=own(alt=alt, vs=0.0))
    return b


def test_100_ft_past_a_vs_limit_still_going_releases():
    b = settled(VS_DOWN, 6000.0)
    out, t = fly(b, 0.3, vert=VS_DOWN, state=own(alt=5895.0, vs=-300.0), t0=SETTLED)
    assert out.why == PAST_ALTITUDE and t == pytest.approx(SETTLED + 0.1)


@pytest.mark.parametrize("alt,vs", [(5905.0, -300.0),      # inside 100 ft
                                    (5850.0, 100.0),       # past, coming back
                                    (5850.0, -40.0),       # past, all but stopped
                                    (6200.0, -300.0)])     # above it: not yet there
def test_a_vs_limit_inside_100_ft_or_coming_back_holds(alt, vs):
    b = settled(VS_DOWN, 6000.0)
    out, t = fly(b, 2.0, vert=VS_DOWN, state=own(alt=alt, vs=vs), t0=SETTLED)
    assert t is None, out


def test_vs_0_holds_its_limit_either_way_as_alt_does():
    hold = Target("VS", (0, 5000))
    for alt, vs in ((5205.0, 200.0), (4795.0, -200.0)):
        b = settled(hold, 5000.0)
        out, _t = fly(b, 0.2, vert=hold, state=own(alt=alt, vs=vs), t0=SETTLED)
        assert out.why == PAST_ALTITUDE, (alt, vs)
    b = settled(hold, 5000.0)
    assert fly(b, 2.0, vert=hold, state=own(alt=4850.0, vs=-500.0), t0=SETTLED)[1] is None


def test_200_ft_from_an_alt_target_moving_away_releases():
    b = settled(ALT_6000, 6000.0)
    t0 = SETTLED
    assert fly(b, 0.2, vert=ALT_6000, state=own(alt=6190.0, vs=500.0), t0=t0)[1] is None
    assert fly(b, 0.2, vert=ALT_6000, state=own(alt=6210.0, vs=-500.0), t0=t0 + 1.0)[1] is None
    assert fly(b, 0.2, vert=ALT_6000, state=own(alt=6210.0, vs=500.0), t0=t0 + 2.0)[0].why \
        == PAST_ALTITUDE


def test_a_target_that_comes_back_far_away_is_judged_after_the_arrest():
    """The speed bound hands ALT back 1,500 ft above a glide at -650 fpm:
    judged from 3 s plus 650 / 193 s after the change, so the law has time
    to turn the airplane round; still going away then, it is released."""
    glide = Target("VS", (-650, -1000))
    b = settled(glide, 4500.0)
    wait = inner_loop.ARREST_LAG_S + 650.0 / inner_loop.ARREST_FPM_S
    out, t = fly(b, 10.0, vert=ALT_6000, state=own(alt=4500.0, vs=-650.0), t0=SETTLED)
    assert out.why == PAST_ALTITUDE
    assert t == pytest.approx(SETTLED + DT + wait, abs=0.11)   # seen at its first cycle
    b = settled(glide, 4500.0)
    assert fly(b, 10.0, vert=ALT_6000, t0=SETTLED,
               each=lambda t: own(alt=4500.0, vs=-650.0 + 193.0 * (t - SETTLED)))[1] is None


# --------------------------------------------------------------------------
# Item 1: rate
# --------------------------------------------------------------------------
FAR = Target("VS", (-500, -1000))


def flying_far():
    """Bounds that have flown VS -500 toward a far limit for 10 s."""
    b = Bounds(0.0, 0.0, 0.0)
    fly(b, SETTLED, vert=FAR, state=own(alt=6000.0, vs=-500.0))
    return b


def test_a_rate_1000_fpm_off_for_10_s_releases():
    b = flying_far()
    out, t = fly(b, 12.0, vert=FAR, state=own(alt=6000.0, vs=-1600.0), t0=SETTLED)
    assert out.why == RATE_FAR
    assert t == pytest.approx(SETTLED + 10.1)   # the first cycle off is 0.1


def test_a_rate_that_comes_back_inside_restarts_the_10_s():
    b = flying_far()
    t0 = SETTLED
    fly(b, 9.0, vert=FAR, state=own(vs=-1600.0), t0=t0)
    fly(b, 0.2, vert=FAR, state=own(vs=-1400.0), t0=t0 + 9.0)
    assert fly(b, 9.0, vert=FAR, state=own(vs=-1600.0), t0=t0 + 9.2)[1] is None


def test_a_large_change_flown_closing_is_not_timed():
    """VS 0 to 4,000 at 110 kt: a law reaches it at 0.1 g (193 fpm/s), and
    the pitch limit holds it to about 2,950 fpm. An airplane closing on it
    3 s late is not released; one that stays level is, 10 s after the first
    cycle off and not closing."""
    up = Target("VS", (4000, 19900))
    cap = 110.0 * inner_loop.FPM_PER_KT * math.sin(math.radians(15.0))

    def follow(t):
        return own(alt=5000.0, vs=min(cap, 193.0 * max(0.0, t - SETTLED - 3.0)), tas=110.0)
    b = settled(Target("VS", (0, 5000)), 5000.0)
    assert fly(b, 40.0, vert=up, t0=SETTLED, each=follow)[1] is None
    b = settled(Target("VS", (0, 5000)), 5000.0)
    out, t = fly(b, 40.0, vert=up, t0=SETTLED, state=own(alt=5000.0, vs=0.0, tas=110.0))
    assert out.why == RATE_FAR
    assert t == pytest.approx(SETTLED + 10.1, abs=0.15)


def test_a_rate_swinging_far_off_is_released_closing_only_pauses_the_time():
    """S&C on AER-9203: -2,500 +/- 300 fpm against VS -500, swinging at
    0.1 g. It closes for part of each swing; reset there, the 10 s never
    ran out. Paused there, it does."""
    w = 193.0 / 300.0                       # rad/s: a 300 fpm swing at 0.1 g
    b = flying_far()
    out, t = fly(b, 40.0, vert=FAR, t0=SETTLED,
                 each=lambda t: own(alt=6000.0, vs=-2500.0 + 300.0 * math.sin(w * (t - SETTLED))))
    assert out.why == RATE_FAR
    assert SETTLED + 10.0 < t < SETTLED + 25.0, t


def test_a_wrong_law_wandering_200_fpm_is_released():
    """AERO on AER-9204: VS -1,000 toward 3,000 ft at 150 KTAS, a wrong law
    at -2,400 fpm wandering +/- 200 fpm with a 6 s period (about +/- 0.75
    deg of pitch). Reset while closing, it ran to the altitude bound 5,100
    ft down; paused, the rate bound releases it."""
    down = Target("VS", (-1000, 3000))
    b = Bounds(0.0, 0.0, 0.0)
    fly(b, SETTLED, vert=down, state=own(alt=8000.0, vs=-1000.0))
    out, t = fly(b, 40.0, vert=down, t0=SETTLED, each=lambda t: own(
        alt=8000.0 - 2400.0 / 60.0 * (t - SETTLED),
        vs=-2400.0 + 200.0 * math.sin(2.0 * math.pi * (t - SETTLED) / 6.0)))
    assert out.why == RATE_FAR
    assert SETTLED + 10.0 < t < SETTLED + 20.0, t


def test_a_rate_going_further_off_is_timed_from_its_first_second():
    """LVL's VS 0 from -1,946 fpm with a law diving on: no grace for the
    target's change (Safety and Compliance, C2: arming it made LVL later)."""
    hold = Target("VS", (0, 7800))
    b = Bounds(0.0, 0.0, 0.0)
    fly(b, SETTLED, vert=Target("VS", (-1900, -1000)), state=own(alt=8000.0, vs=-1946.0))
    out, t = fly(b, 15.0, vert=hold, t0=SETTLED,
                 each=lambda t: own(alt=8000.0, vs=-1946.0 - 80.0 * (t - SETTLED)))
    assert out.why == RATE_FAR
    assert t == pytest.approx(SETTLED + 10.1, abs=0.15)


def test_near_its_limit_a_vs_target_asks_less_and_is_judged_so():
    """VS -2000 toward 6000, the airplane levelling 50 ft above it: the
    target asks 600 fpm there, so level flight is inside the bound."""
    b = Bounds(0.0, 0.0, 0.0)
    out, t = fly(b, 20.0, vert=Target("VS", (-2000, 6000)), state=own(alt=6050.0, vs=0.0))
    assert t is None, out


# --------------------------------------------------------------------------
# Item 1: lateral
# --------------------------------------------------------------------------
HDG_90 = Target("HDG", (90.0, 25.0))


def turning(rate_dps, bank, start=80.0):
    return lambda t: own(heading=(start + rate_dps * t) % 360.0, bank=bank)


def test_banked_away_with_the_error_growing_releases():
    """Heading 80 for 90, banked 15 deg left and turning left at 3 deg/s:
    away for 5 s with the error grown 15 deg."""
    b = Bounds(0.0, 0.0, 0.0)
    out, t = fly(b, 8.0, lat=HDG_90, each=turning(-3.0, -15.0))
    assert out.why == TURNING_AWAY
    assert t == pytest.approx(5.1)


def test_banked_toward_the_target_holds():
    b = Bounds(0.0, 0.0, 0.0)
    assert fly(b, 15.0, lat=HDG_90, each=turning(2.0, 15.0, start=50.0))[1] is None


def test_a_slow_drift_away_holds():
    """Away, but the error grows under 10 deg in 5 s: 7.2's hold row
    cautions; the release waits for a turn."""
    b = Bounds(0.0, 0.0, 0.0)
    assert fly(b, 20.0, lat=HDG_90, each=turning(-1.5, -8.0))[1] is None


def test_a_bug_turned_the_other_way_is_not_a_turn_away():
    """In a right turn at 25 deg and 3 deg/s, the target moves behind the
    airplane to the left. The roll reversal at 5 deg/s leaves it banked
    away for 4 s while the heading still moves away, under 10 deg."""
    b = Bounds(0.0, 0.0, 0.0)
    fly(b, 5.0, lat=Target("HDG", (120.0, 25.0)), each=turning(3.0, 25.0, start=60.0))
    left = Target("HDG", (40.0, 25.0))

    def reversal(t):
        s = t - 5.0
        bank = 25.0 - 5.0 * s                          # through level at 5 s
        heading = 75.0 + sum(3.0 * math.tan(math.radians(25.0 - 5.0 * k * DT))
                             / math.tan(math.radians(25.0)) * DT for k in range(int(s / DT)))
        return own(heading=heading, bank=bank)
    assert fly(b, 9.0, lat=left, each=reversal, t0=5.0)[1] is None


def test_trk_judges_the_track_and_hdg_the_heading():
    """A 20 deg crab: the heading turns away from a TRK target while the
    track does not, and TRK is not released."""
    b = Bounds(0.0, 0.0, 0.0)
    trk = Target("TRK", (90.0, 25.0))
    assert fly(b, 8.0, lat=trk,
               each=lambda t: own(heading=70.0 - 3.0 * t, track=90.0, bank=-15.0))[1] is None
    out, _t = fly(b, 8.0, lat=trk, t0=10.0,
                  each=lambda t: own(heading=90.0, track=80.0 - 3.0 * (t - 10.0), bank=-15.0))
    assert out.why == TURNING_AWAY


# --------------------------------------------------------------------------
# Item 1: the provider's own air-data check (the guidance computer's AirData)
# --------------------------------------------------------------------------
def descending(vs_of_t, geo_of_t, pitch_of_t=lambda t: 0.0):
    return lambda t: own(pitch=pitch_of_t(t), vs=vs_of_t(t), geo=geo_of_t(t))


def ramp(t):
    """A descent started at 1 s: 0 to -1,500 fpm at 300 fpm/s."""
    return -min(1500.0, 300.0 * max(0.0, t - 1.0))


def test_a_frozen_static_port_is_air_data_lost():
    """The inertial rate goes to -1,500 fpm; the baro VS stays at 0."""
    b = Bounds(0.0, 0.0, 0.0)
    out, t = fly(b, 12.0, each=descending(lambda t: 0.0, ramp))
    assert out.why == AIR_DATA_LOST
    assert t < 8.0, t


def test_air_data_that_agrees_holds():
    b = Bounds(0.0, 0.0, 0.0)
    assert fly(b, 20.0, each=descending(ramp, ramp))[1] is None


def test_pitch_is_not_an_input():
    """A deceleration at a held altitude: the nose rises 0.6 deg/s while
    both rates stay at 0. The pitch-against-VS form released this (S&C and
    AERO on #801); the inertial one does not."""
    b = Bounds(0.0, 0.0, 0.0)
    out, t = fly(b, 20.0, each=descending(lambda t: 0.0, lambda t: 0.0,
                                          lambda t: min(12.0, 0.6 * t)))
    assert t is None, out


def test_with_no_inertial_reference_there_is_no_check():
    b = Bounds(0.0, 0.0, 0.0)
    assert fly(b, 20.0, each=lambda t: own(vs=0.0, pitch=-5.0))[1] is None


def test_an_engage_in_nopt1_f3s_air_start_holds():
    """AIRLAG1: VSLIM1's s2 press released "Air data lost" by this copy of
    the check 5 to 6 s into LVL's recovery from the air start. NOPT1 f3's
    recording, X-Plane's VSI against its inertial rate: an engage each
    second of the first 40 s, each flown 30 s, none trips; the provider's
    reference starts on its own VS."""
    from tests.plugins.guidance.test_monitors import f3_rows
    rows = f3_rows()
    for start in range(40):
        b, at = None, None
        for t, vsi, path in rows:
            if t < start or t > start + 30.0:
                continue
            if b is None:
                b, at = Bounds(0.0, 0.0, t), t
            out = b.fly(0.0, 0.0, None, None, own(vs=vsi, geo=path), t)
            assert out.why != AIR_DATA_LOST, (start, t, b.air_why)


def test_a_loss_keeps_the_checks_numbers():
    """The text the check gives, for the provider's log (ILMSG has room only
    for "Air data lost")."""
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 12.0, each=descending(lambda t: 0.0, ramp))
    assert out.why == AIR_DATA_LOST
    assert b.air_why.startswith("VS +0 fpm in ") and "flight path -" in b.air_why, b.air_why


# --------------------------------------------------------------------------
# Item 2: bank
# --------------------------------------------------------------------------
TRK_20 = Target("TRK", (90.0, 20.0))


def test_a_bank_command_is_clipped_to_the_limit_plus_3():
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 5.0, bank=40.0, lat=TRK_20)
    assert out.bank == 23.0 and "bank" in out.clipped
    out, _t = fly(b, 3.0, bank=-22.0, lat=TRK_20, t0=5.0)
    assert out.bank == -22.0 and "bank" not in out.clipped      # continuous at the limit


def test_past_the_limit_no_command_of_the_other_sign():
    """Banked 40 deg right (an overbank, or a recovery): a command to roll
    through to the left is held 3 deg past level; one toward level is
    flown as sent."""
    b = Bounds(0.0, 40.0, 0.0)
    out, _t = fly(b, 1.0, bank=-20.0, lat=TRK_20, state=own(bank=40.0))
    assert out.bank == -3.0
    b = Bounds(0.0, 40.0, 0.0)
    out, _t = fly(b, 0.1, bank=10.0, lat=TRK_20, state=own(bank=40.0))
    assert out.bank == 10.0


def test_a_growing_bank_is_slewed_a_falling_one_is_not():
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 1.0, bank=20.0, lat=TRK_20)
    assert out.bank == pytest.approx(inner_loop.ROLL_SLEW * 1.0)
    out, _t = fly(b, 0.1, bank=0.0, lat=TRK_20, t0=1.0)
    assert out.bank == 0.0


# --------------------------------------------------------------------------
# Item 2: pitch, and the two load-factor bands
# --------------------------------------------------------------------------
def test_the_pitch_limits():
    b = Bounds(0.0, 0.0, 0.0)
    assert fly(b, 20.0, pitch=25.0)[0].pitch == 15.0
    assert fly(b, 30.0, pitch=-25.0, t0=20.0)[0].pitch == -10.0


STEP = inner_loop.PITCH_STEP_DEG


def test_the_normal_band_is_0_2_g_of_pitch_rate():
    """A step leads the slew by ``PITCH_STEP_DEG`` at most; the slew moves
    at 0.2 g of pitch rate."""
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 1.0, pitch=8.0, state=own(tas=150.0))
    assert out.pitch == pytest.approx(q_band(0.2) + STEP, rel=1e-6)
    assert "pitch rate" in out.clipped
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 1.0, pitch=-8.0, state=own(tas=100.0))
    assert out.pitch == pytest.approx(-q_band(0.2, 100.0) - STEP, rel=1e-6)


def test_the_laws_own_lead_step_is_not_a_clip():
    """The guidance computer's lead steps its command about 1 deg when a
    rate change starts (ATTLAW1): a slew alone read that as a clip."""
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 0.1, pitch=1.2, state=own(tas=110.0))
    assert out.pitch == 1.2 and "pitch rate" not in out.clipped


def test_the_recovery_rates_hold_until_the_command_has_caught_up():
    """The guidance computer holds its recovery slew until it arrives
    (ATTLAW2); dropping to 0.2 g at the state's exit clipped it."""
    b = Bounds(-15.0, 0.0, 0.0)
    fly(b, 0.5, pitch=12.0, state=own(pitch=-15.0))
    fly(b, 2.5, pitch=12.0, state=own(pitch=-5.0), t0=0.5)
    assert not b.recovering and b.band_held
    out, _t = fly(b, 0.1, pitch=12.0, state=own(pitch=-5.0), t0=3.0)
    assert out.pitch - b.out[0] == 0.0
    before = out.pitch
    out, _t = fly(b, 0.1, pitch=12.0, state=own(pitch=-5.0), t0=3.1)
    assert out.pitch - before == pytest.approx(q_band(0.5) * 0.1, rel=1e-6)


def test_in_a_recovery_the_band_is_0_5_up_and_0_3_down():
    """Pitch -15 deg: outside the limits, a recovery. The command starts at
    the attitude and comes up at 0.5 g, never held at -10 on the way."""
    b = Bounds(-15.0, 0.0, 0.0)
    out, _t = fly(b, 1.0, pitch=0.0, state=own(pitch=-15.0))
    assert out.pitch == pytest.approx(-15.0 + q_band(0.5) + STEP, rel=1e-6)
    b = Bounds(18.0, 0.0, 0.0)
    out, _t = fly(b, 1.0, pitch=0.0, state=own(pitch=18.0))
    assert out.pitch == pytest.approx(18.0 - q_band(0.3) - STEP, rel=1e-6)


def test_in_a_recovery_past_30_deg_of_bank_no_pull():
    """Unload, roll level, then pull: nose-low at 50 deg of bank, the pitch
    command does not rise until the bank is under 30."""
    b = Bounds(-15.0, 50.0, 0.0)
    out, _t = fly(b, 2.0, pitch=0.0, bank=0.0, state=own(pitch=-15.0, bank=50.0))
    assert out.pitch == -15.0                   # no step nose up either
    out, _t = fly(b, 1.0, pitch=0.0, bank=0.0, state=own(pitch=-15.0, bank=25.0), t0=2.0)
    assert out.pitch == pytest.approx(-15.0 + q_band(0.5) + STEP, rel=1e-6)


def test_the_recovery_ends_2_s_inside_its_exit():
    b = Bounds(-15.0, 0.0, 0.0)
    fly(b, 0.5, pitch=0.0, state=own(pitch=-15.0))
    assert b.recovering
    fly(b, 1.9, pitch=0.0, state=own(pitch=-5.0), t0=0.5)
    assert b.recovering
    fly(b, 0.3, pitch=0.0, state=own(pitch=-5.0), t0=2.4)
    assert not b.recovering
    b = Bounds(-15.0, 0.0, 0.0)
    fly(b, 0.5, pitch=0.0, state=own(pitch=-15.0))
    fly(b, 5.0, pitch=0.0, state=own(pitch=-9.0), t0=0.5)   # inside -10, not -8
    assert b.recovering


# --------------------------------------------------------------------------
# Item 2: the vertical-speed limits (VSLIM1)
# --------------------------------------------------------------------------
FAST = 250.0                    # KTAS: -10 deg is about 4,400 fpm here


def path_deg(fpm, tas_kt=FAST):
    return math.degrees(math.asin(fpm / (tas_kt * inner_loop.FPM_PER_KT)))


DOWN = inner_loop.VS_LIMITS[0] - inner_loop.VS_LIMIT_MARGIN_FPM
UP = inner_loop.VS_LIMITS[1] + inner_loop.VS_LIMIT_MARGIN_FPM


def test_the_limits_are_bills_defaults():
    assert inner_loop.VS_LIMITS == (-2500, 4000)


def test_a_dive_at_250_kt_is_held_at_the_descent_limit():
    """A command of -10 deg at 250 KTAS, level with 2 deg of angle of
    attack: held at the pitch that flies the limit plus the margin, inside
    the pitch limits, and said."""
    b = Bounds(2.0, 0.0, 0.0)
    out, t = fly(b, 15.0, pitch=-10.0, state=own(pitch=2.0, tas=FAST))
    assert out.pitch == pytest.approx(2.0 + path_deg(DOWN), abs=1e-6)
    assert "descent rate" in out.clipped and "descent rate" in inner_loop.LIMIT_CLIPS
    assert t is None, "a clip, never a release"


def test_a_climb_at_250_kt_is_held_at_the_climb_limit():
    b = Bounds(2.0, 0.0, 0.0)
    out, _t = fly(b, 15.0, pitch=15.0, state=own(pitch=2.0, tas=FAST))
    assert out.pitch == pytest.approx(2.0 + path_deg(UP), abs=1e-6)
    assert "climb rate" in out.clipped and "climb rate" in inner_loop.LIMIT_CLIPS


def test_the_limit_is_taken_at_the_angle_of_attack_the_airplane_has():
    """Descending at 1,000 fpm with the nose 3 deg up of the path: the
    command may go 3 deg above the limit's path, not to it."""
    alpha = 3.0
    state = own(vs=-1000.0, pitch=path_deg(-1000.0) + alpha, tas=FAST)
    b = Bounds(state.pitch, 0.0, 0.0)
    out, _t = fly(b, 15.0, pitch=-10.0, state=state)
    assert out.pitch == pytest.approx(alpha + path_deg(DOWN), abs=1e-6)


def test_the_guidance_computers_law_at_the_limit_is_not_clipped():
    """Flying the 2,500 fpm selection, with its normal overshoot, inside the
    margin: the command passes untouched."""
    for fpm in (-2500.0, -2700.0, 4000.0, 4200.0):
        state = own(vs=fpm, pitch=path_deg(fpm) + 1.0, tas=FAST)
        b = Bounds(state.pitch, 0.0, 0.0)
        out, _t = fly(b, 2.0, pitch=state.pitch, state=state)
        assert out.clipped == () and out.pitch == pytest.approx(state.pitch), fpm


def test_a_recovery_toward_the_limit_is_logged_not_said():
    """Past the limit at -4,000 fpm, a command already raising the nose
    (LVL pressed in a dive) is raised to the limit's pitch, at the band's
    rate, and logged only; one pushing the nose further down is said."""
    state = own(vs=-4000.0, pitch=-8.0, tas=FAST)
    floor = -8.0 - path_deg(-4000.0) + path_deg(DOWN)
    b = Bounds(-8.0, 0.0, 0.0)
    out, _t = fly(b, 0.1, pitch=-7.5, state=state)
    assert out.clipped[0] == "descent rate, recovering"
    assert "descent rate, recovering" not in inner_loop.LIMIT_CLIPS
    out, _t = fly(b, 20.0, pitch=-7.5, state=state, t0=0.1)
    assert out.pitch == pytest.approx(floor, abs=1e-6)
    b = Bounds(-8.0, 0.0, 0.0)
    out, _t = fly(b, 0.1, pitch=-9.0, state=state)
    assert out.clipped[0] == "descent rate"


def test_the_rate_is_the_inertial_one_where_there_is_one():
    """A VSI that lags still reads level as the airplane passes the limit:
    the provider's inertial rate is the one judged."""
    state = own(vs=0.0, geo=-4000.0, pitch=-8.0, tas=FAST)
    b = Bounds(-8.0, 0.0, 0.0)
    out, _t = fly(b, 20.0, pitch=-9.0, state=state)
    assert out.pitch == pytest.approx(-8.0 - path_deg(-4000.0) + path_deg(DOWN), abs=1e-6)


def test_with_no_airspeed_or_rate_only_the_pitch_limits():
    for state in (own(pitch=2.0, tas=None), own(pitch=2.0, vs=None, tas=FAST)):
        b = Bounds(2.0, 0.0, 0.0)
        out, _t = fly(b, 30.0, pitch=-12.0, state=state)
        assert out.pitch == pytest.approx(-10.0) and "descent rate" not in out.clipped


def test_the_rate_limit_never_passes_the_pitch_limits():
    """Slow, the limits' path is past the pitch limits: they hold."""
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 30.0, pitch=-12.0, state=own(pitch=0.0, tas=90.0))
    assert out.pitch == pytest.approx(-10.0) and "descent rate" not in out.clipped
    state = own(vs=-10000.0, pitch=0.0, tas=FAST)      # the floor's estimate above +15
    b = Bounds(0.0, 0.0, 0.0)
    out, _t = fly(b, 60.0, pitch=0.0, state=state)
    assert out.pitch == pytest.approx(15.0)


@pytest.mark.parametrize("bleed", [0.6, 0.4, 0.2])
def test_the_descent_limit_yields_to_a_falling_speed(bleed):
    """A downdraft at the speed bound's minimum: sinking at 3,500 fpm with
    the nose where the guidance computer holds the speed. Once the speed is
    1 kt below where it was when the clip began, the command is flown as
    sent, however slowly it bleeds: at 0.4 and 0.2 kt/s a 2 s window never
    tripped and the clip pulled to +4.5 deg (S&C and AERO on #827)."""
    b = Bounds(-2.0, 0.0, 0.0)
    out, _t = fly(b, 20.0, pitch=-4.0, each=lambda t: own(vs=-3500.0, pitch=-2.0, tas=80.0 - bleed * t))
    assert out.pitch == pytest.approx(-4.0) and out.clipped == ("descent rate, yielding to the speed",)
    assert "descent rate, yielding to the speed" not in inner_loop.LIMIT_CLIPS


def test_a_dive_that_gains_speed_never_yields():
    """A wrong law's dive: the speed rises under the clip, and the clip
    holds."""
    state = lambda t: own(vs=-3500.0, pitch=-2.0, tas=150.0 + 0.5 * t)
    b = Bounds(-2.0, 0.0, 0.0)
    out, _t = fly(b, 20.0, pitch=-9.0, each=state)
    assert out.clipped == ("descent rate",)
    assert out.pitch > -2.0


def test_a_clip_that_resumes_after_a_yield_is_logged_not_said():
    """The speed falls 2 kt (yield), comes back (the clip resumes), all in
    one episode: logged. Back above the limit for 2 s ends the episode, and
    the next clip is said again."""
    b = Bounds(-2.0, 0.0, 0.0)
    fly(b, 1.0, pitch=-4.0, state=own(vs=-3500.0, pitch=-2.0, tas=80.0))
    out, _t = fly(b, 1.0, pitch=-4.0, state=own(vs=-3500.0, pitch=-2.0, tas=78.0), t0=1.0)
    assert out.clipped[0] == "descent rate, yielding to the speed"
    out, _t = fly(b, 1.0, pitch=-4.0, state=own(vs=-3500.0, pitch=-2.0, tas=79.5), t0=2.0)
    assert out.clipped[0] == "descent rate, after yielding"
    assert "descent rate, after yielding" not in inner_loop.LIMIT_CLIPS
    fly(b, 2.5, pitch=20.0, state=own(vs=-3500.0, pitch=-2.0, tas=79.5), t0=3.0)     # above the limit
    out, _t = fly(b, 0.1, pitch=-4.0, state=own(vs=-3500.0, pitch=-2.0, tas=79.5), t0=5.5)
    assert out.clipped[0] == "descent rate"


def test_the_limits_are_the_providers_to_set():
    b = Bounds(2.0, 0.0, 0.0, vs_limits=(-1500, 2000))
    out, _t = fly(b, 15.0, pitch=-10.0, state=own(pitch=2.0, tas=FAST))
    assert out.pitch == pytest.approx(2.0 + path_deg(-1500 - inner_loop.VS_LIMIT_MARGIN_FPM),
                                      abs=1e-6)


# --------------------------------------------------------------------------
# Per axis
# --------------------------------------------------------------------------
def test_an_axis_flown_at_target_level_is_not_bounded():
    b = Bounds(0.0, 0.0, 0.0, pitch_axis=False)
    out, _t = fly(b, 1.0, pitch=25.0, bank=40.0, lat=TRK_20, vert=VS_DOWN,
                  state=own(alt=5800.0, vs=-500.0))
    assert out.pitch == 25.0 and out.why == ""
    assert out.bank == pytest.approx(10.0)
    b = Bounds(0.0, 0.0, 0.0, roll_axis=False)
    out, _t = fly(b, 8.0, bank=40.0, lat=HDG_90, each=turning(-3.0, -15.0))
    assert out.bank == 40.0 and out.why == ""
