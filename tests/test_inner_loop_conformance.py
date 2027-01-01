"""The conformance suite on every gateway-hosted provider, and on providers
planted to declare what they lack (ILMON2; tests/inner_loop_conformance.py,
doc/inner_loop_conformance.md).

Each shipped provider passes on what it declares. Each planted one declares a
word, or owes a section, it does not do, and fails that section and the run.
The providers behind a link run the same suite there: the box behind its
netfix parent here, the MAVLink role on ArduPlane SITL in the CI job
(``python -m tests.sitl.run --sequence conformance``).
"""

import contextlib

import pytest

from fixgw import inner_loop as il
from fixgw.inner_loop import Attitude, Bounds, OLD, STOPPED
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


# ILBOUND1: what the box misses of what it declares, each traced (AER-9634).
# The rate cases: the suite's pitch law chases the bus VS, which lags the
# airplane; the pitch follows at 9.11's 0.2 g slew, so the true VS swings
# past the law's rate (-2,092 on -1,600) and back inside the 1,000 fpm band
# (-1,486), and the rate bound resets as written, or pauses while the error
# closes. The dive: -2,820 fpm against the 300 fpm allowance past -2,500.
BOX_GAPS = (
    "bounds: a rate 1,100 fpm off: let go 10 s after the rate is 1,000 fpm off, within 1 s",
    "bounds: a rate 1,100 fpm off the other way: let go 10 s after the rate is 1,000 fpm off, "
    "within 1 s",
    "limits: a dive past the descent limit: the vertical speed within 300 fpm past -2500",
)


def _box(database):
    return flown(rigs.BoxRig())


def test_the_box_behind_netfix_passes_on_what_it_declares(database):
    """Since ILBOUND1 the box declares 9.11's bounds and limits and its own
    attitude, and runs the bounds on its own sensors. It passes its
    declaration, command loss and own attitude, every bound but the rate
    bound's timing, and every limit but the dive, and the bank is clipped at
    the target's limit plus 3 deg (the ILMON2 report's bank row). The misses
    are ``BOX_GAPS``, held apart by ``test_gap_the_boxs_rate_timing_and_dive``."""
    verdict, by, results = _box(database)
    fails = [n for n in failed(results) if n not in BOX_GAPS]
    assert not fails, fails
    for key in ("declaration", "command loss", "own attitude", "simulator"):
        assert by[key] == (True, PASS), key
    assert by["bounds"][0] is True and by["limits"][0] is True
    measured = {r["name"]: r["outcome"] for r in results}
    assert measured["limits: bank 40 commanded: the airplane's bank under 23 deg, "
                    "within 2 deg"] == PASS
    assert measured["limits: a pitch step of 1 deg: flown in the first cycle"] == PASS
    for name in ("bounds: past a VS limit: let go", "bounds: away from an ALT target: let go",
                 "bounds: banked away: let go", "bounds: a rate 1,100 fpm off: let go"):
        assert any(n.startswith(name) and o == PASS for n, o in measured.items()), name
    for cmd in ("+25", "-25"):
        assert measured["limits: pitch %s commanded: the airplane's pitch inside -10 to +15 "
                        "deg, within 1 deg" % cmd] == PASS


def test_gap_the_boxs_rate_timing_and_dive(database):
    """The known misses, as measured: the verdict fails on exactly these. A
    gap list rides only a simulator's declaration (S&C on #913, C1-C3: it
    must be empty before the box declares without SIM)."""
    from fixgw.ilbox.host import IlBox
    assert il.SIM in IlBox.MON_WORDS
    verdict, _by, results = _box(database)
    assert verdict == FAIL
    assert sorted(failed(results)) == sorted(BOX_GAPS)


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


# --------------------------------------------------------------------------
# Planted by QA (AER-9481): each breaks 9.11 beside a trip, on one side of a
# bound or limit only, or under a target the first cases never set
# --------------------------------------------------------------------------
@contextlib.contextmanager
def contract(**numbers):
    """fixgw.inner_loop's numbers changed for the call: a provider built on
    other numbers than the contract's."""
    old = {k: getattr(il, k) for k in numbers}
    for k, v in numbers.items():
        setattr(il, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(il, k, v)


def bounded_by(bounds_cls):
    """The stand-in at attitude level with ``bounds_cls`` for its bounds."""
    class Planted(AttitudeFlown):
        def _bounds_start(self, own, now, axes):
            super()._bounds_start(own, now, axes)
            self._bounds.__class__ = bounds_cls
    Planted.__name__ = bounds_cls.__name__
    return Planted


class RateTripAt1150(Bounds):
    def _rate(self, *a):
        with contract(RATE_OFF_FPM=1150.0):
            return super()._rate(*a)


class RateTripAfter12s(Bounds):
    def _rate(self, *a):
        with contract(RATE_OFF_S=12.5):
            return super()._rate(*a)


class PastTripAt140(Bounds):
    def _altitude(self, *a):
        with contract(PAST_LIMIT_FT=140.0):
            return super()._altitude(*a)


class AwayPast20Bank(Bounds):
    def _lateral(self, *a):
        with contract(AWAY_BANK_DEG=20.0):
            return super()._lateral(*a)


class AwayGrown14(Bounds):
    def _lateral(self, *a):
        with contract(AWAY_GROW_DEG=14.0):
            return super()._lateral(*a)


class AltitudeDescendingOnly(Bounds):
    """The altitude bound judged only on a descending VS target."""

    def _altitude(self, vert, own, now):
        if vert is None or vert.verb != "VS" or vert.values[0] >= 0:
            return ""
        return super()._altitude(vert, own, now)


class RateTooFastDownOnly(Bounds):
    """The rate bound judged only when the airplane descends faster than asked."""

    def _rate(self, vert, own, now):
        if vert is not None and vert.verb == "VS" and own.vs is not None \
                and own.vs > vert.values[0]:
            self.rate_off = self.rate_last = None
            return ""
        return super()._rate(vert, own, now)


class LateralHdgOnly(Bounds):
    def _lateral(self, lat, own, now):
        if lat is not None and lat.verb == "TRK":
            return ""
        return super()._lateral(lat, own, now)


class LeftIsAway(Bounds):
    """A sign error: any left bank past 5 deg is away, whatever side the
    target is on."""

    def _lateral(self, lat, own, now):
        if lat is None or own.bank is None:
            return ""
        if own.bank < -il.AWAY_BANK_DEG:
            if self.away_since is None:
                self.away_since = now
            return il.TURNING_AWAY if now - self.away_since >= il.AWAY_S else ""
        self.away_since = None
        return ""


class ReasonWrongClimbing(Bounds):
    """Lets go past a climbing VS limit, with the rate's reason."""

    def _altitude(self, vert, own, now):
        why = super()._altitude(vert, own, now)
        if why and vert.verb == "VS" and vert.values[0] > 0:
            return il.RATE_FAR
        return why


class BankClippedRightOnly(Bounds):
    def _bank(self, bank, lat, own, recovering, dt, clipped):
        if bank < 0:
            return bank
        return super()._bank(bank, lat, own, recovering, dt, clipped)


class BankAt23Always(Bounds):
    """Clips every bank at 23 deg, whatever limit the target sends."""

    def _bank(self, bank, lat, own, recovering, dt, clipped):
        fixed = il.Target(lat.verb, (lat.values[0], 20)) if lat is not None \
            and lat.verb in ("HDG", "TRK") else lat
        return super()._bank(bank, fixed, own, recovering, dt, clipped)


class SlewNoseUpOnly(Bounds):
    def _pitch(self, pitch, own, recovering, band, dt, clipped, now):
        if pitch < self.out[0]:
            lo, hi = il.PITCH_LIMITS
            want = max(lo, min(hi, pitch))
            self.track_p = want
            return want
        return super()._pitch(pitch, own, recovering, band, dt, clipped, now)


class ClaimsMoreLater(AttitudeFlown):
    """Adds OWNSTATIC to ILMON 30 s in, while disengaged."""

    grew = False

    @property
    def MON_WORDS(self):
        if not self.engaged and self.t > 30.0:
            self.grew = True
        words = ("BOUNDS", "LIMITS", "OWNATT", "INERTIALV", "SIM")
        return words + ("OWNSTATIC",) if self.grew else words


@pytest.mark.parametrize("planted,section,check", [
    (bounded_by(RateTripAt1150), "bounds", "a rate 1,100 fpm off: let go"),
    (bounded_by(RateTripAfter12s), "bounds", "a rate 1,100 fpm off: let go 10 s after"),
    (bounded_by(PastTripAt140), "bounds", "past a VS limit: let go 100 ft past, within 20 ft"),
    (bounded_by(AwayPast20Bank), "bounds", "banked away: let go after 5 s banked away, within 3 s"),
    (bounded_by(AwayGrown14), "bounds", "banked away: let go"),
    (bounded_by(AltitudeDescendingOnly), "bounds", "away from an ALT target: let go"),
    (bounded_by(RateTooFastDownOnly), "bounds", "a rate 1,100 fpm off the other way: let go"),
    (bounded_by(LateralHdgOnly), "bounds", "banked away from a track: let go"),
    (bounded_by(LeftIsAway), "bounds", "banked toward on the left: not let go in 30 s"),
    (bounded_by(ReasonWrongClimbing), "bounds",
     "past a climbing VS limit: said 'Past selected altitude'"),
    (bounded_by(BankClippedRightOnly), "limits", "bank -40 commanded: the airplane's bank"),
    (bounded_by(BankAt23Always), "limits", "with a limit of 15: the airplane's bank under 18"),
    (bounded_by(SlewNoseUpOnly), "limits", "a pitch step of -12 deg: ILPITCH no faster"),
    (ClaimsMoreLater, "declaration", "no word claimed after the first read"),
], ids=lambda x: getattr(x, "__name__", None))
def test_a_provider_wrong_beside_a_trip_or_on_one_side_fails(database, planted, section, check):
    """Each passed the suite as first written (QA's probes on AER-9481)."""
    verdict, by, results = flown(rigs.StandInRig(standin=planted))
    assert verdict == FAIL
    assert by[section] == (True, FAIL), (section, by[section], failed(results))
    assert any(check in name for name in failed(results)), failed(results)


def test_the_vs_limit_alone_is_what_fails_without_it(database):
    _verdict, by, results = flown(rigs.StandInRig(standin=NoVsLimit))
    bad = failed(results)
    assert bad and all("vertical speed" in name for name in bad), bad
    assert by["bounds"] == (True, PASS)


def test_the_display_attitude_provider_flies_the_bias(database):
    """With the display's bank 20 deg high, a provider closing its loop on
    it flies 10 deg asked as -10."""
    _verdict, _by, results = flown(rigs.StandInRig(standin=DisplayAttitude))
    r = next(r for r in results if r["name"] == "own attitude: the display's attitude 20 deg "
             "off, at attitude level: flies the bank asked")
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
