"""The conformance suite on every gateway-hosted provider, and on providers
planted to declare what they lack (ILMON2; tests/inner_loop_conformance.py,
doc/inner_loop_conformance.md).

Each shipped provider passes on what it declares. Each planted one declares a
word, or owes a section, it does not do, and fails that section and the run.
The providers behind a link run the same suite there: the box behind its
netfix parent here, the MAVLink role on ArduPlane SITL in the CI job
(``python -m tests.sitl.run --sequence conformance``).
"""

import pytest

from fixgw.inner_loop import Attitude, OLD, STOPPED
from tests import conformance_rigs as rigs
from tests import inner_loop_conformance as suite
from tests.inner_loop_conformance import FAIL, NA, PASS, UNTESTABLE
from tests.standin_inner_loop import AttitudeFlown, StandIn


def flown(rig):
    """The suite on ``rig``: (verdict, {section: (required, outcome)}, results)."""
    try:
        results = suite.run(rig)
    finally:
        rig.close()
    return suite.verdict(results), suite.sections(results), results


def failed(results):
    return [r["name"] for r in results if r["required"] and r["outcome"] != PASS]


# --------------------------------------------------------------------------
# The shipped providers
# --------------------------------------------------------------------------
def test_the_stand_in_at_attitude_level_passes_on_all_it_declares(database):
    verdict, by, results = flown(rigs.StandInRig())
    assert verdict == PASS, failed(results)
    for key in ("declaration", "bounds", "limits", "air-data cross-check", "own attitude",
                "simulator", "command loss"):
        assert by[key] == (True, PASS), key


def test_the_stand_in_at_target_level_passes_on_all_it_declares(database):
    verdict, by, results = flown(rigs.StandInRig(standin=StandIn))
    assert verdict == PASS, failed(results)
    assert by["simulator"] == (True, PASS)
    assert by["command loss"] == (True, PASS)
    assert by["bounds"] == (False, NA)      # no attitude level


def test_x_planes_provider_passes_on_all_it_declares(database):
    verdict, by, results = flown(rigs.XplaneRig())
    assert verdict == PASS, failed(results)
    for key in ("declaration", "bounds", "limits", "air-data cross-check", "simulator",
                "command loss"):
        assert by[key] == (True, PASS), key
    assert by["own attitude"][0] is False and by["own air data"][0] is False


def test_the_box_behind_netfix_passes_on_what_it_declares(database):
    """The box declares only SIM: it owes the declaration and command loss,
    which it passes over its netfix parent. What it does not declare is
    measured: no bounds (ILBOUND1), no vertical-speed limit (VSLIM1), and
    the bank clamped at the core's fixed 60 deg, not the target's limit plus
    3 deg (ILBOUND1); its pitch limits held."""
    verdict, by, results = flown(rigs.BoxRig())
    assert verdict == PASS, failed(results)
    assert by["declaration"] == (True, PASS) and by["command loss"] == (True, PASS)
    assert by["bounds"] == (False, FAIL) and by["limits"] == (False, FAIL)
    measured = {r["name"]: r["outcome"] for r in results}
    assert measured["limits: the vertical speed within 300 fpm past -2500"] == FAIL
    assert measured["limits: the airplane's bank under 23 deg, within 2 deg"] == FAIL
    assert measured["limits: the airplane's pitch inside -10 to +15 deg, within 1 deg"] == PASS


# --------------------------------------------------------------------------
# Planted: each declares, or owes, what it does not do
# --------------------------------------------------------------------------
class NoBounds(AttitudeFlown):
    """Declares 9.11's bounds and limits and flies every command as sent."""

    def _bounded(self, a, lat, vert, own, now):
        return a.pitch, a.bank, ""


class NoVsLimit(AttitudeFlown):
    """Declares LIMITS and holds all of item 2 but the vertical-speed limit,
    as the box's core does today."""

    def _bounds_start(self, own, now, axes):
        super()._bounds_start(own, now, axes)
        self._bounds.vs_limits = (-30000.0, 30000.0)


class DisplayAttitude(AttitudeFlown):
    """Declares OWNATT and flies on the display's ROLL and PITCH: its loop
    closes on them, and it reports them as its own."""

    def _shown(self, key):
        v = self.parent.db_read(key)
        return float(v[0] if isinstance(v, tuple) else v)

    def _roll_attitude(self, dt):
        bank = self.att[1] if self.att is not None else self.att_cmd[1]
        self.att_cmd = (self.att_cmd[0], bank)
        self.bank += (bank - self._shown("ROLL")) * min(1.0, dt / self.TAU)
        self._turn(dt)

    def publish(self):
        super().publish()
        if self.enabled:
            self.parent.db_write("ILAROLL", round(self._shown("ROLL"), 2))
            self.parent.db_write("ILAPITCH", round(self._shown("PITCH"), 2))


class NoAirCheck(AttitudeFlown):
    """Declares INERTIALV and gives its bounds no inertial rate, so the
    air-data check never runs."""

    def own(self):
        return super().own()._replace(geo=None)


class NeverLetsGo(AttitudeFlown):
    """Flies the last command for ever when the commands stop."""

    def step(self, dt):
        self.heard = self.t
        super().step(dt)

    def _attitude(self, since, now):
        a = super()._attitude(since, now)
        if a.why == STOPPED and self._cmd_pair is not None:
            return Attitude(self._cmd_pair[0], self._cmd_pair[1], OLD)
        return a


class UnknownWord(AttitudeFlown):
    MON_WORDS = ("BOUNDS", "LIMITS", "OWNATT", "INERTIALV", "SIM", "FDIR")


class ClaimsOwnStatic(AttitudeFlown):
    """Declares OWNSTATIC, which no rig here can show."""

    MON_WORDS = ("BOUNDS", "LIMITS", "OWNATT", "OWNSTATIC", "INERTIALV", "SIM")


class Withdrawing(AttitudeFlown):
    """Withdraws OWNATT 3 s into an engagement, and keeps flying."""

    @property
    def MON_WORDS(self):
        words = ("BOUNDS", "LIMITS", "OWNATT", "INERTIALV", "SIM")
        if self.engaged and self.since is not None and self.t - self.since > 3.0:
            return tuple(w for w in words if w != "OWNATT")
        return words


@pytest.mark.parametrize("planted,section", [
    (NoBounds, "bounds"),
    (NoBounds, "limits"),
    (NoBounds, "air-data cross-check"),
    (NoVsLimit, "limits"),
    (DisplayAttitude, "own attitude"),
    (NoAirCheck, "air-data cross-check"),
    (NeverLetsGo, "command loss"),
    (UnknownWord, "declaration"),
    (Withdrawing, "declaration"),
])
def test_a_provider_that_lacks_what_it_declares_fails(database, planted, section):
    verdict, by, results = flown(rigs.StandInRig(standin=planted))
    assert verdict == FAIL
    assert by[section] == (True, FAIL), (section, by[section], failed(results))


def test_the_vs_limit_alone_is_what_fails_without_it(database):
    _verdict, by, results = flown(rigs.StandInRig(standin=NoVsLimit))
    bad = failed(results)
    assert bad and all("vertical speed" in name for name in bad), bad
    assert by["bounds"] == (True, PASS)


def test_the_display_attitude_provider_flies_the_bias(database):
    """With the display's bank 20 deg high, a provider closing its loop on
    it flies 10 deg asked as -10."""
    _verdict, _by, results = flown(rigs.StandInRig(standin=DisplayAttitude))
    r = next(r for r in results if r["name"] == "own attitude: flies the bank asked")
    assert r["outcome"] == FAIL and r["bank"] == pytest.approx(-10.0, abs=1.0)


def test_a_declared_word_no_rig_can_show_is_a_failure(database):
    verdict, by, _results = flown(rigs.StandInRig(standin=ClaimsOwnStatic))
    assert verdict == FAIL
    assert by["own static"] == (True, UNTESTABLE)


def test_a_word_not_declared_is_measured_not_counted(database):
    _verdict, by, results = flown(rigs.StandInRig())
    assert by["own static"] == (False, NA)
    assert all(r["result"] == suite.NOTE for r in results if not r["required"])


# --------------------------------------------------------------------------
# The suite itself
# --------------------------------------------------------------------------
def test_there_is_a_section_for_every_word():
    from fixgw.inner_loop import MON
    assert {s.word for s in suite.SECTIONS if s.word} == set(MON)


def test_the_report_says_what_was_declared_and_each_outcome(database):
    rig = rigs.StandInRig()
    offer, mon = rig.read("ILCAPS"), rig.read("ILMON")
    _verdict, _by, results = flown(rig)
    text = suite.report(results, "stand-in", offer, mon)
    assert text.startswith("### stand-in: PASS")
    assert "`ILMON` `BOUNDS,LIMITS,OWNATT,INERTIALV,SIM`" in text
    assert "| The bounds (9.11 item 1) | BOUNDS | yes | pass |" in text
    assert "| Its own static source (9.13) | OWNSTATIC | no, measured | n/a |" in text
