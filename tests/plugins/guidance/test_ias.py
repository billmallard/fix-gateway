"""IAS on our pitch loop (ILOOP5, fix-gateway#761; doc/own_inner_loop.md
section 3; doc/flight_guidance.md 4.7).

IAS is the guidance computer's own law, flown through an inner loop at
attitude level, inside the speed protection's limits and only on an airspeed
its cross-check confirms (section 9.7). The airplane is ``SR22Fitted``
(ATTSIM1), X-Plane's SR22 fitted, with the throttle where a test sets it;
the air data and the cross-check's sources are ``SpeedFlight``'s, so IAS is
TAS, at the stand-in's sea level.
"""

import random

import pytest

from fixgw import inner_loop
from fixgw.plugins.guidance import laws, speed
from tests.plugins.guidance.test_speed import SpeedFlight
from tests.sr22_model import SR22Fitted

VNE = 200.0                     # the SR22's 200 KIAS: IAS flies 83 to 185 kt
HOLD_KT = 2.0                   # the done-when: within 2 kt ...
SETTLE_S = 30.0                 # ... after 30 s
# The model's thrust is fitted at one throttle, 0.58, which already climbs
# 1,120 fpm at 110 KTAS; past it the line is an assumption (tests/sr22_model.py).
# At 1.0 the line climbs 2,860 fpm at 110 KTAS, which takes about 18 deg of
# pitch, past the law's 15: no SR22 climbs so (the POH's best is about 1,400
# fpm at sea level). The climb power here is 0.7: 1,620 fpm at 110 KTAS,
# steeper than the SR22's full-power climb, inside the pitch limit.
# X-Plane's own full power is the bench's (doc/evidence/iloop5/).
CLIMB_POWER = 0.7


def ias_flight(database, power=None, tas=130.0, alt=7000.0, **kw):
    """At the recordings' throttle unless ``power`` is set (0 idle, 1 full)."""
    kw.setdefault("standin", SR22Fitted)
    kw.setdefault("level", inner_loop.ATTITUDE)
    kw.setdefault("vne", VNE)
    return SpeedFlight(database, power=power, tas=tas, alt=alt, **kw)


def ias(f):
    return f.r("IAS")


def press_ias(f, kt):
    f.set("IASSEL", kt)
    f.press("IAS")
    f.until(lambda: f.r("APVERT") == "IAS", 3.0, "IAS taken")


def worst_off(f, kt, seconds):
    """The most the IAS is off ``kt`` over ``seconds``."""
    worst = 0.0
    for _ in range(int(round(seconds / 0.1))):
        f.step()
        worst = max(worst, abs(ias(f) - kt))
    return worst


# --------------------------------------------------------------------------
# The law
# --------------------------------------------------------------------------
def test_the_hold_is_the_protections_energy_law_toward_the_target():
    h = speed.Hold()
    # On the speed, steady: the rate it has.
    assert h.rate(500.0, 110.0, 0.0, 110.0, 110.0, 0.0, -2500, 4000) == pytest.approx(500.0)
    # 10 kt slow, steady: less climb, as speed_rate asks over IAS_TAU_S.
    want = laws.speed_rate(500.0, 100.0, 0.0, 110.0, 100.0, laws.IAS_TAU_S)
    assert h.rate(500.0, 100.0, 0.0, 110.0, 100.0, 0.1, -2500, 4000) == pytest.approx(want)
    assert want < 0.0
    # Slowing already at the rate wanted: nothing more to change.
    assert speed.Hold().rate(0.0, 100.0, 1.0, 110.0, 100.0, 0.0, -2500, 4000) == pytest.approx(0.0)


def test_the_integral_takes_out_a_steady_error_and_stops_against_a_bound():
    h = speed.Hold()
    for i in range(1000):            # 100 s, 1 kt fast and steady
        out = h.rate(0.0, 111.0, 0.0, 110.0, 110.0, 0.1 * i, -2500, 4000)
    assert out == pytest.approx(laws.speed_rate(0.0, 111.0, 0.0, 110.0, 110.0, laws.IAS_TAU_S)
                                + laws.IAS_KI_FPM_PER_KTS * 100.0, rel=0.02)
    for i in range(1000, 3000):      # it stops at its most
        h.rate(0.0, 111.0, 0.0, 110.0, 110.0, 0.1 * i, -2500, 4000)
    assert laws.IAS_KI_FPM_PER_KTS * h.integral == pytest.approx(laws.IAS_KI_MAX_FPM)
    # Held at 0 fpm by a bound, too fast, it winds no further that way.
    h = speed.Hold()
    for i in range(300):
        assert h.rate(0.0, 113.0, 0.0, 110.0, 110.0, 0.1 * i, -2500, 0.0) == 0.0
    assert h.integral == 0.0
    # Far from the target it does not integrate: a step's error is the law's.
    h = speed.Hold()
    for i in range(300):
        h.rate(0.0, 120.0, 0.0, 110.0, 110.0, 0.1 * i, -2500, 4000)
    assert h.integral == 0.0


def test_the_speeds_ias_may_fly_sit_inside_the_cautions():
    v = speed.Verdict(speed.NORMAL, 78.0, 190.0, None, None, None)
    assert speed.ias_limits(v) == (83.0, 185.0)
    assert speed.cannot_hold(v) is None
    assert speed.cannot_hold(speed.OFF) == "no minimum speed"
    assert speed.cannot_hold(v._replace(state=speed.MISCOMPARE, why="no cross-check")) \
        == "no cross-check"
    assert speed.cannot_hold(v._replace(vmin=None)) == "no minimum speed"


# --------------------------------------------------------------------------
# What is offered, and what refuses it
# --------------------------------------------------------------------------
def test_ias_is_offered_over_an_attitude_level_inner_loop_with_the_speed_protection(database):
    f = ias_flight(database)
    assert "IAS" in f.r("APCAPS").split(",")
    assert f.r("APCAPS") == "AP,FD,LVL,HDG,NAV,IAS,VS,ALT,DISC"


def test_ias_is_not_offered_over_an_inner_loop_that_flies_its_own_targets(database):
    """A provider flying its own speed law to an IAS target has nothing here
    cross-checking its pitot: not offered, even if it says IAS."""
    f = ias_flight(database, level=inner_loop.TARGET, standin=SR22Fitted)
    f.il.offer(("HDG", "TRK", "ALT", "VS", "IAS"))
    f.step(0.5)
    assert "IAS" not in f.r("APCAPS").split(",")
    f.engage()
    f.set("IASSEL", 120)
    f.press("IAS")
    f.step(0.3)
    assert f.r("APMSG") == "IAS is not available on this autopilot"
    assert f.r("APVERT") == "VS"


def test_ias_is_not_offered_with_no_stall_speed(database):
    f = ias_flight(database, vs=None, config={"stall_vs_kias": None})
    assert "IAS" not in f.r("APCAPS").split(",")


def test_ias_is_refused_with_no_airspeed_set(database):
    f = ias_flight(database)
    f.engage()
    f.press("IAS")
    f.step(0.3)
    assert f.r("APMSG") == "IAS refused: no airspeed set"
    assert f.r("APVERT") == "VS"


def test_ias_is_refused_on_an_airspeed_nothing_confirms(database):
    """No ground speed and no AOA: the protection cannot act, so IAS, which
    flies the pitot, is not flown either (9.7, review F7)."""
    f = ias_flight(database, gs=False)
    f.engage()
    f.set("IASSEL", 120)
    f.press("IAS")
    f.step(0.3)
    assert f.r("APMSG") == "IAS refused: no cross-check"
    assert f.r("APVERT") == "VS"


def test_a_press_in_ias_cancels_it_to_vs_at_the_current_rate(database):
    f = ias_flight(database)
    f.engage()
    press_ias(f, 125)
    f.step(20.0)
    vs = f.r("VS")
    f.press("IAS")
    f.until(lambda: f.r("APVERT") == "VS", 3.0, "VS taken")
    assert abs(f.r("VSSEL") - vs) <= laws.VS_ROUND_FPM


# --------------------------------------------------------------------------
# The done-when, on the fitted SR22
# --------------------------------------------------------------------------
def test_10_kt_steps_up_and_down_hold_within_2_kt_after_30_s(database):
    """At the recordings' throttle, from 130 kt: the speed held, then 10 kt
    faster, then 10 kt slower, each judged from 30 s after its step for
    30 s more. Flown with no ALT SEL, so IAS trades height freely."""
    f = ias_flight(database)
    f.engage()
    kt = round(ias(f))
    press_ias(f, kt)
    f.step(SETTLE_S)
    assert worst_off(f, kt, 30.0) <= HOLD_KT
    for step in (10, -10):
        kt += step
        f.set("IASSEL", kt)
        f.step(SETTLE_S)
        worst = worst_off(f, kt, 30.0)
        assert worst <= HOLD_KT, (step, worst)
    assert f.r("APVERT") == "IAS" and f.r("APENG") is True


def test_a_climb_at_climb_power_holds_its_speed_and_captures_alt_sel(database):
    """Level at 110 kt on low power, IAS 110 with ALT SEL above, then the
    power up to climb power, as a pilot flies a climb: from 30 s after the
    power, the speed holds within 2 kt until the capture."""
    f = ias_flight(database, power=0.3, tas=110.0)
    f.set("ALTSEL", 10000)
    f.engage()
    press_ias(f, 110)
    assert f.r("APVERTARM") == "ALT"
    f.step(30.0)
    f.il.power = CLIMB_POWER
    f.step(SETTLE_S)
    worst, rates = 0.0, []
    while not f.r("APALTCAP"):
        f.step()
        worst = max(worst, abs(ias(f) - 110))
        rates.append(f.il.vs_fpm)
        assert len(rates) < 3000, "no capture"
    assert len(rates) > 300, "held for 30 s at least"
    assert worst <= HOLD_KT, worst
    assert min(rates) > 1000, "a climb, on climb power"
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    f.step(20.0)
    assert abs(f.il.alt_ft - 10000) < 50


def test_ias_never_flies_away_from_alt_sel(database):
    """Idle, ALT SEL above: holding 110 kt would ask for a descent. IAS holds
    level instead, and the speed falls to the protection's minimum, which
    gives up height to hold it (9.7)."""
    f = ias_flight(database, power=0.0, tas=125.0)
    f.set("ALTSEL", 9000)
    f.engage()
    press_ias(f, 110)
    for _ in range(600):
        f.step()
        if f.gc.spd_hold is None:
            assert f.il.air.vs_fpm > -300.0     # the hold at 0 fpm, not a descent
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the minimum held")
    assert "Min speed: holding 78 kt" in f.gc.status["speed"]
    assert f.r("APVERT") == "IAS"


def test_a_selection_below_the_minimum_is_flown_at_it_and_said(database):
    # At 0.58, 83 kt climbs past the pitch limit: a lower power holds it.
    f = ias_flight(database, power=0.4, tas=100.0)
    f.engage()
    press_ias(f, 70)
    assert f.r("APMSG") == "IAS limited to 83 kt"
    assert str(f.il.vert) == "IAS 83"
    assert f.r("IASSEL") == 70, "never written back"
    f.step(60.0)
    assert abs(ias(f) - 83.0) <= HOLD_KT
    assert f.gc.spd_hold is None


def test_the_minimum_rises_with_the_bank(database):
    f = ias_flight(database, tas=110.0)
    f.engage()
    press_ias(f, 84)
    assert str(f.il.vert) == "IAS 84"
    f.set("HEADBUG", 120)
    f.press("HDG")
    f.until(lambda: abs(f.r("ROLL")) > 15.0, 30.0, "banked")
    # 1.3 x 60 x sqrt(1/cos(15+)) + 5 kt is over 84.4: 85, to the knot up.
    f.step(1.0)
    assert f.il.vert.values[0] >= 85


# --------------------------------------------------------------------------
# The pitot
# --------------------------------------------------------------------------
def blocked_in_a_climb(f):
    """IAS 105 in a climb at the recordings' throttle, then the pitot
    blocked: the lowest true airspeed and highest pitch over 2 min."""
    f.set("ALTSEL", 14000)
    f.engage()
    press_ias(f, 105)
    f.step(40.0)
    f.block_pitot()
    lowest, highest = f.il.tas_kt, f.il.air.pitch
    for _ in range(1200):
        f.step()
        lowest, highest = min(lowest, f.il.tas_kt), max(highest, f.il.air.pitch)
    return lowest, highest


def test_a_blocked_pitot_in_an_ias_climb_drops_it_to_vs(database):
    """A pitot blocked with the static clear reads high in a climb: IAS on
    it alone pitches up toward a real stall. The cross-check's miscompare
    takes the mode away and says why, to VS at the rate IAS flew while on
    its speed, which at the same power holds it. The 5 kt lost here is this
    case's 8 s before the miscompare holds, not a bound: an error under the
    miscompare's 15 kt is never caught (on the model: 99.6 kt at 12 deg,
    against the mutant's 90.4 at its 15 deg limit)."""
    f = ias_flight(database, tas=115.0)
    lowest, highest = blocked_in_a_climb(f)
    assert f.r("APVERT") == "VS"
    assert "IAS lost: airspeed miscompare" in f.gc.status["speed"]
    assert lowest > 98.0, lowest
    assert abs(f.r("VSSEL") - 1200) <= 100, "the rate held at 105 kt, not the rate at the loss"
    assert highest < laws.FD_PITCH_MAX_DEG - 1.0, highest


def test_mutant_ias_held_on_the_pitot_alone_pins_the_nose_up(database, monkeypatch):
    """The same climb with the guard stubbed: the law pitches to its 15 deg
    limit and holds it there while the pitot reads ever faster, the true
    speed 15 kt under the selection, and nothing protects the minimum: in
    miscompare the protection does not act. Only the pitch limit stops it."""
    monkeypatch.setattr(speed, "cannot_hold", lambda v: None)
    f = ias_flight(database, tas=115.0)
    lowest, highest = blocked_in_a_climb(f)
    assert f.r("APVERT") == "IAS"
    assert highest >= laws.FD_PITCH_MAX_DEG - 0.1, highest
    assert lowest < 95.0, lowest


# --------------------------------------------------------------------------
# After review (AERO and Safety and Compliance on fix-gateway#856)
# --------------------------------------------------------------------------
def test_the_integral_stops_against_a_pitch_clip():
    h = speed.Hold()
    for i in range(400):            # 2.4 kt fast and steady, the pitch at its top
        h.rate(500.0, 90.4, 0.0, 88.0, 90.4, 0.1 * i, -2500, 4000, clipped=1)
    assert h.integral == 0.0
    for i in range(400, 800):       # the other way it still integrates
        h.rate(500.0, 87.0, 0.0, 88.0, 87.0, 0.1 * i, -2500, 4000, clipped=1)
    assert h.integral < 0.0


def test_a_speed_held_at_the_pitch_clamp_winds_nothing_for_a_power_cut(database):
    """AERO's probe: IAS 88 from 105 kt at the recordings' throttle sits on
    the 15 deg clamp a few knots fast. Wound there, the integral held 500
    fpm, and a power cut to 0.4 took the speed 8 kt under the selection."""
    f = ias_flight(database, tas=105.0)
    f.set("ALTSEL", 14000)
    f.engage()
    press_ias(f, 88)
    clamped = 0
    for _ in range(600):
        f.step()
        clamped += f.gc.fd_cmd is not None and f.gc.fd_cmd[1] >= laws.FD_PITCH_MAX_DEG - 0.01
    assert clamped > 100, "the pitch sat on its clamp"
    assert laws.IAS_KI_FPM_PER_KTS * f.gc.ias_hold.integral < 50.0
    f.il.power = 0.4
    lowest = ias(f)
    for _ in range(900):
        f.step()
        lowest = min(lowest, ias(f))
    assert lowest >= 88.0 - HOLD_KT, lowest


def test_a_stale_held_rate_is_never_flown_after_a_power_cut(database):
    """Safety and Compliance's C1: IAS 105 in a climb holds 1,200 fpm; idle
    for 60 s flies the minimum's bound at -1,100 fpm; then a 25 kt wind shift
    with the pitot right puts the cross-check apart and IAS is lost. The
    rate held before the cut, +1,200 at idle with the protection off, took
    the true speed to 52.7 kt. The rate now is flown instead."""
    f = ias_flight(database, tas=115.0)
    f.set("ALTSEL", 14000)
    f.engage()
    press_ias(f, 105)
    f.step(40.0)
    assert f.gc.ias_held_vs > 1000
    f.il.power = 0.0
    f.step(60.0)
    f.wind_kt = 25.0
    lowest = f.il.tas_kt
    f.until(lambda: f.r("APVERT") == "VS", 60.0, "IAS lost")
    assert f.r("VSSEL") <= 0, "no climb commanded at idle"
    for _ in range(600):
        f.step()
        lowest = min(lowest, f.il.tas_kt)
    assert lowest >= 78.0 - 5.0, lowest


# --------------------------------------------------------------------------
# The power cue (AERO's option (2) on fix-gateway#856)
# --------------------------------------------------------------------------
def cue_said(f):
    return [t for t in f.gc.status["speed"] if t.startswith("IAS: ")]


def noisy(f, sigma_kt, seed=761):
    """The needle's own noise, Gaussian at the sensors' 10 Hz (Safety and
    Compliance's C3 probe on fix-gateway#856)."""
    rng = random.Random(seed)
    clean = f.sensed_ias
    f.sensed_ias = lambda: max(0.0, clean() + rng.gauss(0.0, sigma_kt))


@pytest.mark.parametrize("sigma", (0.0, 0.5))
def test_power_back_in_a_climb_holds_level_and_says_add_power(database, sigma):
    """f5's case on the model: IAS 110 climbing, then too little power to
    climb at 110 with ALT SEL above. IAS holds the altitude, the speed goes,
    and "IAS: add power" is said once, well before the protection's band."""
    f = ias_flight(database, power=0.4, tas=110.0)
    noisy(f, sigma)
    f.set("ALTSEL", 14000)
    f.engage()
    press_ias(f, 110)
    f.step(40.0)
    assert cue_said(f) == []
    f.il.power = 0.25
    f.until(lambda: cue_said(f), 120.0, "the cue")
    assert f.r("APMSG") == "IAS: add power"
    assert f.il.tas_kt > 78.0 + 5.0 + 5.0, "said before the protection's band"
    assert f.gc.spd.state == speed.NORMAL
    f.step(60.0)
    assert cue_said(f) == ["IAS: add power"], "once"
    f.il.power = 0.4
    f.until(lambda: abs(f.il.tas_kt - 110.0) <= 1.0, 180.0, "back on speed")
    f.step(0.5)
    assert f.gc.ias_cue is None


@pytest.mark.parametrize("sigma", (0.0, 0.5))
def test_an_ordinary_level_acceleration_says_nothing(database, sigma):
    """110 to 120 at a power that levels near 133 kt: the ALT SEL rule holds
    the rate while the speed gains at the power's excess, more than 1 kt in
    any 10 s: no cue, with or without needle noise. (At 0.35, levelling near
    125 kt, the noisy needle's climb, rectified by the rule's one-sided
    clip, slowed the gain under 1 kt in 10 s 4 kt short, and the cue came:
    rightly, by its definition.)"""
    f = ias_flight(database, power=0.4, tas=110.0)
    noisy(f, sigma)
    f.set("ALTSEL", 14000)
    f.engage()
    press_ias(f, 110)
    f.step(40.0)
    f.set("IASSEL", 120)
    f.step(120.0)
    assert cue_said(f) == []
    assert abs(f.il.tas_kt - 120.0) <= 2.0


def test_cruise_power_with_alt_sel_below_says_reduce_power(database):
    """AERO's case (c): cruise power, ALT SEL below, IAS 120. IAS holds the
    altitude rather than climb away, the speed runs up, and "IAS: reduce
    power" is said once; the protection's maximum still bounds it."""
    f = ias_flight(database, tas=120.0)
    f.set("ALTSEL", 3000)
    f.engage()
    press_ias(f, 120)
    f.until(lambda: cue_said(f), 120.0, "the cue")
    assert cue_said(f) == ["IAS: reduce power"]
    assert ias(f) - 120.0 >= laws.IAS_SHORT_KT
    assert f.il.air.vs_fpm < 150.0, "not climbing away from ALT SEL"


def test_the_cue_never_covers_a_speed_protection_caution(database):
    """Idle, ALT SEL above: the cue comes first; once the protection's band
    is entered its line is the one on APMSG, and the cue is not said again."""
    f = ias_flight(database, power=0.0, tas=125.0)
    f.set("ALTSEL", 9000)
    f.engage()
    press_ias(f, 110)
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the minimum held")
    f.step(1.0)
    assert f.r("APMSG").startswith("Min speed") or f.r("APMSG").startswith("Speed low")
    assert cue_said(f) in ([], ["IAS: add power"])
    f.step(30.0)
    assert not f.r("APMSG").startswith("IAS:")
