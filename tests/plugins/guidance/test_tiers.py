"""The monitoring tiers at engage (ILMON1; doc/flight_guidance.md 9.13).

What the inner loop declares on ``ILMON`` is held against the installation's
``monitoring_tier`` when an engage is taken. The autopilot engages either
way, and what the tier is short is said once on ``APMSG`` (Bill's default,
2026-12-28: "engage and say so"). A provider that declares nothing brings
nothing.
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
    """Bounds and limits, no simulator: an aircraft's provider."""

    MON_WORDS = ("BOUNDS", "LIMITS")


def engaged(database, standin, tier=None, verb="AP"):
    config = {} if tier is None else {"monitoring_tier": tier}
    f = Flight(database, alt=6000.0, standin=standin, config=config)
    f.engage(verb)
    return f


def test_an_undeclared_provider_at_attitude_level_engages_and_says_soft_ifr_is_short(database):
    f = engaged(database, Undeclared)
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Soft IFR not met: inner loop has no bounds or limits"
    assert f.gc.mon_status.startswith("Soft IFR: not met: no bounds, limits; declared nothing")


def test_the_same_is_said_on_lvl(database):
    f = engaged(database, Undeclared, verb="LVL")
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Soft IFR not met: inner loop has no bounds or limits"


def test_a_provider_with_its_bounds_and_limits_meets_soft_ifr_and_nothing_is_said(database):
    f = engaged(database, AttitudeFlown, tier="soft_ifr")
    assert f.r("APENG") is True
    assert f.r("APMSG") == ""
    assert f.gc.mon_status.startswith("Soft IFR: met; declared BOUNDS,INERTIALV,LIMITS,SIM")
    assert "recommended, not brought: own attitude, own air data" in f.gc.mon_status


def test_soft_ifr_asks_nothing_of_a_provider_that_flies_targets(database):
    f = engaged(database, UndeclaredTargets)
    assert f.r("APENG") is True
    assert f.r("APMSG") == ""


def test_hard_ifr_says_the_second_lane_first_and_what_the_provider_does_not_bring(database):
    f = engaged(database, AttitudeFlown, tier="hard_ifr")
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Hard IFR not met: no second lane, own attitude, own air data"


def test_hard_ifr_with_everything_declared_is_short_only_of_the_lane(database):
    f = engaged(database, OwnSensors, tier="hard_ifr")
    assert f.r("APMSG") == "Hard IFR not met: no second lane"


def test_an_undeclared_provider_in_hard_ifr_is_said_within_apmsg(database):
    f = engaged(database, Undeclared, tier="hard_ifr")
    msg = f.r("APMSG")
    assert msg == "Hard IFR not met: no second lane, bounds, limits, +3"
    assert len(msg) <= 64
    assert "own attitude, own air data, inertial check" in f.gc.mon_status


def test_the_sim_tier_asks_nothing_of_a_simulator(database):
    f = engaged(database, AttitudeFlown, tier="sim")
    assert f.r("APMSG") == ""
    assert f.gc.mon_status.startswith("Sim: met")


def test_the_sim_tier_says_a_provider_that_is_not_a_simulator(database):
    f = engaged(database, BoundsOnly, tier="sim")
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Sim tier: inner loop is not a simulator's"


def test_soft_ifr_names_what_the_inner_loop_lacks():
    assert tiers.message(tiers.SOFT_IFR, {"LIMITS"}, ATT) == "Soft IFR not met: inner loop has no bounds"
    assert tiers.message(tiers.SOFT_IFR, {"BOUNDS"}, ATT) == "Soft IFR not met: inner loop has no limits"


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
    limits through the shared ``_bounded``, with its air-data check against
    the model's own rate."""
    f = Flight(database, standin=StandIn)
    assert f.r("ILMON") == "SIM"
    f.il.offer(("HDG", "TRK", "ALT", "VS", "PATT", "RATT"))
    f.step(0.2)
    assert f.r("ILMON") == "BOUNDS,LIMITS,INERTIALV,SIM"
