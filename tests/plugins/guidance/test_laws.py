"""The guidance computer's laws (SITLAP1; doc/flight_guidance.md 4.3, 4.4)."""

import math

import pytest

from fixgw.plugins.guidance import laws


def test_magvar_is_positive_west():
    # database/ahrs.yaml: MAG = TRUE + VAR.
    assert laws.mag_to_true(90.0, 20.0) == 70.0
    assert laws.mag_to_true(10.0, 20.0) == 350.0
    assert laws.true_to_mag(70.0, 20.0) == 90.0
    assert laws.mag_to_true(90.0, -15.0) == 105.0


def test_the_bank_limit_is_the_lesser_of_25_deg_and_standard_rate():
    assert laws.bank_limit(110.0) == pytest.approx(16.9, abs=0.1)
    assert laws.bank_limit(200.0) == 25.0
    # No valid TAS: 15 deg, never bank_max (Bill, 2026-12-22, AER-8624).
    assert laws.bank_limit(None) == 15.0
    assert laws.bank_limit(0.0) == 15.0
    assert laws.bank_limit(20.0) == laws.BANK_FLOOR_DEG
    assert laws.bank_limit(110.0, bank_max=15.0) == 15.0


@pytest.mark.parametrize("old, new, heading, was, now", [
    (260.0, 275.0, 90.0, None, 1),      # right, through 270: past the short way
    (269.0, 270.0, 90.0, None, 1),      # one click onto the far point
    (275.0, 265.0, 90.0, 1, None),      # and back again: the short way
    (90.0, 91.0, 90.0, None, None),     # a click near the heading
    (300.0, 320.0, 90.0, None, None),   # toward the heading the short way
    (100.0, 80.0, 270.0, None, -1),     # left, through 90
    (200.0, 210.0, 90.0, 1, 1),         # already past: still right
])
def test_the_turn_direction_follows_the_bug_through_the_far_point(old, new, heading, was, now):
    assert laws.long_way(old, new, heading, was) == now


def test_a_bug_past_180_is_flown_150_deg_ahead_until_the_short_way():
    # Heading 000, the bug turned right to 220: fly 150 right, not 140 left.
    assert laws.heading_to_fly(220.0, 0.0, 1) == (150.0, 1)
    assert laws.heading_to_fly(220.0, 100.0, 1) == (220.0, None)
    assert laws.heading_to_fly(220.0, 0.0, None) == (220.0, None)
    # Left, from 180, a bug turned left to 300 (240 deg left).
    assert laws.heading_to_fly(300.0, 180.0, -1) == (30.0, -1)


def test_the_capture_starts_at_rate_times_tau():
    tau = laws.capture_tau(5.8)
    assert tau == pytest.approx(11.6)
    # 500 fpm, tau 11.6 s: about 97 ft below.
    assert not laws.capture_starts(100.0, 500, tau)
    assert laws.capture_starts(90.0, 500, tau)
    assert laws.capture_starts(-90.0, -500, tau)
    assert not laws.capture_starts(-90.0, 500, tau), "only toward the target"
    assert not laws.capture_starts(50.0, 0, tau)


def test_the_capture_rate_falls_with_the_height_to_go_and_has_a_floor():
    tau = 12.0
    assert laws.capture_rate(100.0, 500, tau) == 500
    assert laws.capture_rate(60.0, 500, tau) == 300
    assert laws.capture_rate(-60.0, -500, tau) == -300
    assert laws.capture_rate(5.0, 500, tau) == laws.CAPTURE_FLOOR_FPM
    assert laws.capture_rate(0.0, 500, tau) == 0


def test_round_to():
    assert laws.round_to(6123.0, 10) == 6120
    assert laws.round_to(480.0, 100) == 500
    assert laws.round_to(-449.0, 100) == -400


# --------------------------------------------------------------------------
# ATTLAW2: the protections that moved with the law (3.6.4)
# --------------------------------------------------------------------------
def test_vs_past_1000_fpm_is_flown_until_the_bound_toward_its_limit():
    # ALT's 1,000 fpm cap is not the bound |a - h| / tau toward a VS limit.
    assert laws.rate_to_fly("VS", (2000, 20000), 5000.0, 6.0) == 2000.0
    assert laws.rate_to_fly("VS", (2000, 5150), 5000.0, 6.0) == pytest.approx(1500.0)
    assert laws.rate_to_fly("VS", (-1500, 1000), 5000.0, 6.0) == -1500.0
    assert laws.rate_to_fly("VS", (500, 4900), 5000.0, 6.0) == -1000.0     # behind it: hold
    assert laws.rate_to_fly("ALT", (9000,), 5000.0, 6.0) == laws.HOLD_VS_MAX_FPM


def test_alt_at_attitude_level_holds_on_twice_the_flight_path_loops_lag():
    # ALTTAU1: tau_h is ours, 2 x PATH_LAG_S, whatever the provider's lag.
    assert laws.ALT_TAU_S == 2.0 * laws.PATH_LAG_S == 5.0
    assert laws.alt_rate(20.0) == pytest.approx(240.0)
    assert laws.alt_rate(-200.0) == -500.0
    assert laws.alt_rate(2000.0) == 500.0


def test_the_recovery_moves_the_rate_wanted_at_its_own_g_each_way():
    up, down = laws.accel_fpm_s(0.5), laws.accel_fpm_s(0.3)
    assert laws.rate_toward(-3000.0, 0.0, 0.1, 0.5, 0.3) == pytest.approx(-3000.0 + 0.1 * up)
    assert laws.rate_toward(3000.0, 0.0, 0.1, 0.5, 0.3) == pytest.approx(3000.0 - 0.1 * down)
    assert laws.rate_toward(3000.0, 0.0, 0.1, 0.5) == pytest.approx(3000.0 - 0.1 * up)


def test_a_clip_is_a_pitch_flown_past_every_command_just_sent():
    assert laws.clipped(4.0, [5.5, 6.0]) == pytest.approx(-1.5)
    assert laws.clipped(-8.0, [-11.0, -12.0]) == pytest.approx(3.0)
    assert laws.clipped(5.7, [5.5, 6.0]) == 0.0         # one on its way
    assert laws.clipped(6.05, [5.5, 6.0]) == 0.0        # ILPITCH is written to 0.01
    assert laws.clipped(None, [5.5]) == 0.0
    assert laws.clipped(4.0, []) == 0.0


def test_the_alt_entry_clamp_starts_at_the_entry_rate_and_only_falls():
    # 3.6.4's ALT law asks 456 fpm 38 ft out; the capture was flying 200.
    rate, clamp = laws.entry_clamp(200.0, 38.0, 456.0)
    assert (rate, clamp) == (200.0, 200.0)
    rate, clamp = laws.entry_clamp(clamp, 15.0, 180.0)
    assert (rate, clamp) == (180.0, 180.0)
    rate, clamp = laws.entry_clamp(clamp, 12.0, 300.0)       # a gust: never back up
    assert (rate, clamp) == (180.0, 180.0)
    assert laws.entry_clamp(150.0, 30.0, 60.0) == (60.0, laws.CAPTURE_FLOOR_FPM)
    assert laws.entry_clamp(clamp, 8.0, 96.0) == (96.0, None)        # there: ended
    assert laws.entry_clamp(clamp, 30.0, -200.0) == (-200.0, None)   # asked away: ended
    assert laws.entry_clamp(None, 30.0, 300.0) == (300.0, None)


def test_the_recovery_band_is_keyed_on_the_state():
    band = laws.RecoveryBand()
    assert band.update(20.0, -5.0, 0.0) is False         # a VS change lagged: no recovery
    assert band.update(46.0, -5.0, 1.0) is True          # past 45 deg of bank
    assert band.update(38.0, -9.0, 2.0) is True          # inside the entry, not the exit
    assert band.update(38.0, -7.0, 3.0) is True
    assert band.update(38.0, -7.0, 4.9) is True
    assert band.update(38.0, -7.0, 5.0) is False         # 2 s inside the exit limits
    assert band.update(0.0, 16.0, 6.0) is True           # nose high
    assert band.update(0.0, 14.0, 7.0) is True           # out of the exit's 13 deg
    assert band.update(0.0, 12.0, 8.0) is True
    assert band.update(0.0, 12.0, 10.0) is False


# --------------------------------------------------------------------------
# ILOOP4 (fix-gateway#760): the turn-rate law of 3.6.4 (AERO 12a on #731)
# --------------------------------------------------------------------------
def test_the_turn_rate_laws_gain_is_one_at_145_ktas_and_falls_with_the_speed():
    assert laws.turn_gain(145.0) == pytest.approx(1.0, abs=0.01)
    assert laws.turn_gain(100.0) == pytest.approx(0.69, abs=0.01)
    # Held within ROLLIN1's 0.5 to 1 deg per deg.
    assert laws.turn_gain(200.0) == 1.0
    assert laws.turn_gain(60.0) == 0.5
    # No true airspeed: the fixed gain from before.
    assert laws.turn_gain(None) == laws.FD_BANK_GAIN
    assert laws.turn_gain(0.0) == laws.FD_BANK_GAIN


@pytest.mark.parametrize("tas", [80.0, 100.0, 120.0, 140.0])
def test_inside_its_bounds_the_turn_closes_the_heading_on_tau_at_any_speed(tas):
    """g tan(phi) / V, the turn rate the bank flies, is the error over tau."""
    for err in (2.0, 5.0, 10.0):
        phi = laws.turn_roll(err, 0.0, 30.0, tas)
        rate = math.degrees(laws.G_MPS2 * math.tan(math.radians(phi)) / (tas * laws.KT_TO_MPS))
        assert rate == pytest.approx(err / laws.TURN_TAU_S, rel=1e-6)
        assert laws.turn_roll(-err, 0.0, 30.0, tas) == pytest.approx(-phi)


def test_the_turn_rate_law_is_clamped_to_the_bank_limit():
    assert laws.turn_roll(90.0, 0.0, 17.0, 110.0) == 17.0
    assert laws.turn_roll(0.0, 90.0, 17.0, 110.0) == -17.0
    assert laws.turn_roll(359.0, 1.0, 17.0, 145.0) < 0       # the short way
    # No true airspeed: fd_roll, as before.
    assert laws.turn_roll(10.0, 0.0, 15.0, None) == laws.fd_roll(10.0, 0.0, 15.0)
