"""The monitoring tiers at engage (ILMON1; doc/flight_guidance.md 9.13).

What the inner loop declares on ``ILMON`` is held against the installation's
``monitoring_tier`` when an engage is taken. A provider that declares nothing
brings nothing. On an axis at attitude level, outside a simulator's provider,
one with no bounds and limits, or no attitude of its own, is refused (Bill,
2026-12-28). Every other shortfall engages and is said once on ``APMSG``
(his default: "engage and say so").
"""

import pytest

from fixgw.inner_loop import ATTITUDE, TARGET, Levels, declared
from fixgw.plugins.guidance import tiers
from tests.plugins.guidance.test_guidance import Flight
from tests.standin_inner_loop import AttitudeFlown, StandIn

ATT = Levels(ATTITUDE, ATTITUDE)
TGT = Levels(TARGET, TARGET)


class Undeclared(AttitudeFlown):
    """A provider at attitude level that writes nothing on ILMON, as one
    from before the key, or a third party's, would."""

    MON_WORDS = ()


class UndeclaredTargets(StandIn):
    """The same at target level."""

    MON_WORDS = ()


class OwnSensors(AttitudeFlown):
    """A provider that declares all a Hard IFR installation asks of it."""

    MON_WORDS = ("BOUNDS", "LIMITS", "OWNATT", "OWNADC", "INERTIALV")


class BoundsOnly(AttitudeFlown):
    """Bounds and limits, no attitude of its own and no simulator: an
    aircraft's provider flying on the display's AHRS."""

    MON_WORDS = ("BOUNDS", "LIMITS")


class SimNoBounds(AttitudeFlown):
    """A simulator's provider (``SIMULATOR``) that brings no bounds."""

    SIMULATOR = True
    MON_WORDS = ("SIM",)


def flown(database, standin, tier=None):
    config = {} if tier is None else {"monitoring_tier": tier}
    return Flight(database, alt=6000.0, standin=standin, config=config)


def engaged(database, standin, tier=None, verb="AP"):
    f = flown(database, standin, tier)
    f.engage(verb)
    return f


def refused(database, standin, tier=None, verb="AP"):
    f = flown(database, standin, tier)
    f.press(verb)
    f.step(2.0)
    assert f.r("APENG") is False
    assert not any(" ENG" in line for line in f.lines), f.lines
    return f.r("APMSG")


# --------------------------------------------------------------------------
# The refusals (Bill, 2026-12-28, on AER-9300)
# --------------------------------------------------------------------------
def test_an_undeclared_provider_at_attitude_level_is_refused(database):
    """On dev it engaged, with nothing said."""
    assert refused(database, Undeclared) == "AP refused: servo controller has no limits of its own"


def test_the_same_is_refused_on_lvl(database):
    assert refused(database, Undeclared, verb="LVL") == (
        "LVL refused: servo controller has no limits of its own")


def test_a_provider_missing_one_word_is_refused_for_that_word(database):
    class NoLimits(AttitudeFlown):
        MON_WORDS = ("BOUNDS", "OWNATT")
    assert refused(database, NoLimits) == "AP refused: servo controller has no limits of its own"


def test_a_provider_on_the_displays_attitude_is_refused_as_not_independent(database):
    assert refused(database, BoundsOnly) == (
        "AP refused: servo controller has no attitude sensor of its own")


def test_the_sim_tier_does_not_exempt_a_provider_that_is_not_a_simulator(database):
    """The config's tier line is no exemption: one line would switch the
    refusal off on an airplane."""
    assert refused(database, Undeclared, tier="sim") == "AP refused: servo controller has no limits of its own"


def test_nor_one_on_the_displays_attitude(database):
    assert refused(database, BoundsOnly, tier="sim") == (
        "AP refused: servo controller has no attitude sensor of its own")


def test_a_simulators_provider_is_exempt_and_said(database):
    f = engaged(database, SimNoBounds)
    assert f.r("APENG") is True
    assert f.r("APMSG") == "AP on: servo controller has no limits of its own"


def test_an_offer_that_gains_attitude_while_engaging_is_refused(database):
    """Safety and Compliance's probe (AER-9321): the levels are picked again
    in the engaging window, so the contract is held again before engaged."""
    f = flown(database, UndeclaredTargets)
    f.step(0.5)
    caps = tuple(f.il.CAPS)
    f.press("AP")
    f.step(0.1)                     # engaging at target level
    f.il.offer(caps + ("PATT", "RATT"))
    f.step(3.0)
    assert not (f.r("APENG") and f.gc.levels is not None and f.gc.levels.attitude)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "AP refused: servo controller has no limits of its own"


def test_a_refused_engage_can_be_followed_by_a_good_one(database):
    f = flown(database, AttitudeFlown)
    f.il.mon = ()                   # planted: declares nothing
    f.step(0.5)
    f.press("AP")
    f.step(1.0)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "AP refused: servo controller has no limits of its own"
    f.il.mon = None                 # as built
    f.step(0.5)
    f.engage()
    assert f.r("APENG") is True


# --------------------------------------------------------------------------
# Engage and say so (Bill's default for every other cell)
# --------------------------------------------------------------------------
def test_a_provider_that_meets_soft_ifr_engages_and_nothing_is_said(database):
    f = engaged(database, AttitudeFlown, tier="soft_ifr")
    assert f.r("APENG") is True
    assert f.r("APMSG") == ""
    assert f.gc.mon_status.startswith("Soft IFR: met; declared BOUNDS,INERTIALV,LIMITS,OWNATT,SIM")
    assert "recommended, not brought: own air data" in f.gc.mon_status


def test_soft_ifr_asks_nothing_of_a_provider_that_flies_targets(database):
    f = engaged(database, UndeclaredTargets)
    assert f.r("APENG") is True
    assert f.r("APMSG") == ""


def test_hard_ifr_says_the_second_lane_first_and_what_the_provider_does_not_bring(database):
    f = engaged(database, AttitudeFlown, tier="hard_ifr")
    assert f.r("APENG") is True
    assert f.r("APMSG") == "AP on, not Hard IFR equipped: no backup computer, own air data"


def test_hard_ifr_with_everything_declared_is_short_only_of_the_lane(database):
    f = engaged(database, OwnSensors, tier="hard_ifr")
    assert f.r("APMSG") == "AP on, not Hard IFR equipped: no backup computer"


def test_a_long_shortfall_fits_apmsg():
    msg = tiers.message(tiers.HARD_IFR, frozenset(), ATT)
    assert msg == "AP on, not Hard IFR equipped: no backup computer, +4"
    assert len(msg) <= 64
    assert "own attitude sensor, own air data, air data cross-check" in tiers.status(
        tiers.HARD_IFR, frozenset(), ATT)


def test_the_sim_tier_asks_nothing_of_a_simulator(database):
    f = engaged(database, AttitudeFlown, tier="sim")
    assert f.r("APMSG") == ""
    assert f.gc.mon_status.startswith("Sim: met")


def test_the_sim_tier_says_a_target_level_provider_that_is_not_a_simulator(database):
    class AircraftTargets(StandIn):
        MON_WORDS = ("OWNATT",)
    f = engaged(database, AircraftTargets, tier="sim")
    assert f.r("APENG") is True
    assert f.r("APMSG") == "AP on: config says simulator, servo controller is real"


def test_soft_ifr_names_what_the_inner_loop_lacks():
    assert tiers.message(tiers.SOFT_IFR, {"LIMITS"}, ATT) == "AP on: servo controller has no limits of its own"
    assert tiers.message(tiers.SOFT_IFR, {"BOUNDS"}, ATT) == "AP on: servo controller has no limits of its own"


def test_the_tier_is_read_once_and_a_wrong_one_stops_the_start():
    assert tiers.tier(None) == tiers.SOFT_IFR
    assert tiers.tier("") == tiers.SOFT_IFR
    assert tiers.tier("Hard IFR") == tiers.HARD_IFR
    with pytest.raises(ValueError):
        tiers.tier("cat_ii")


def test_only_words_of_the_vocabulary_are_credited():
    assert declared(None) == frozenset()
    assert declared("") == frozenset()
    assert declared("BOUNDS,LIMITS,FAILSAFE") == {"BOUNDS", "LIMITS"}
    assert declared("bounds") == frozenset()


def test_what_each_tier_asks():
    assert tiers.asked(tiers.SIM_TIER, ATT) == (frozenset(), frozenset())
    assert tiers.asked(tiers.SOFT_IFR, ATT)[0] == {"BOUNDS", "LIMITS"}
    assert tiers.asked(tiers.SOFT_IFR, TGT)[0] == frozenset()
    assert tiers.asked(tiers.HARD_IFR, TGT)[0] == {"OWNATT", "OWNADC", "INERTIALV", "LANE"}
    assert tiers.asked(tiers.HARD_IFR, ATT)[0] == {"BOUNDS", "LIMITS", "OWNATT", "OWNADC",
                                                  "INERTIALV", "LANE"}


def test_the_stand_ins_declare_what_they_run(database):
    """A model is a simulator's; at attitude level it runs 9.11's bounds and
    limits through the shared ``_bounded``, flies on an attitude of its own,
    and checks its air data against the model's own rate."""
    f = Flight(database, standin=StandIn)
    assert f.r("ILMON") == "SIM"
    f.il.offer(("HDG", "TRK", "ALT", "VS", "PATT", "RATT"))
    f.step(0.2)
    assert f.r("ILMON") == "BOUNDS,LIMITS,OWNATT,INERTIALV,SIM"
