"""The guidance computer's laws (SITLAP1; doc/flight_guidance.md 4.3, 4.4)."""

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
