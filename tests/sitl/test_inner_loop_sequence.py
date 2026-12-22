"""The inner-loop sequence of the SITL harness (FGCCI), flown on the stand-in
inner loop: the half of the swappability test of doc/flight_guidance.md 3.5
that needs no simulator. The CI job flies the same sequence on ArduPlane SITL.
"""
import pytest

from tests.sitl import inner_loop_sequence as seq
from tests.sitl import run
from tests.sitl.standin_bus import StandInBus
from tests.standin_inner_loop import StandIn


def fly(standin=StandIn):
    bus = StandInBus(standin=standin)
    try:
        results = seq.run(bus)
    finally:
        bus.close()
    return results, bus


def failed(results):
    return [r["name"] for r in results if r["result"] in (seq.FAIL, seq.VOID)]


def test_the_sequence_passes_on_the_stand_in(database):
    """Every check passes on the stand-in, each inside its time limit."""
    results, bus = fly()
    assert seq.verdict(results) == seq.PASS, "\n".join(bus.lines)
    names = [r["name"] for r in results]
    assert "ENG: ILENG true" in names and "DISENG: ILENG false" in names
    assert sum("ILROLL and ROLL agree" in n for n in names) == 2
    assert sum("holds" in n for n in names) == 3
    assert "hold 3000 ft for 60 s: within 100 ft of 3000 ft" in names
    assert "descend 500 fpm after the 60 s hold, to 2700 ft: at 2700 ft within 50 ft" in names


class ReversedRoll(StandIn):
    """The planted fault: ILROLL with its sign reversed."""

    def publish(self):
        self.roll_cmd = -self.roll_cmd
        try:
            super().publish()
        finally:
            self.roll_cmd = -self.roll_cmd


def test_a_reversed_roll_sign_fails_the_turns(database):
    """An inner loop that reports its commanded bank the wrong way round
    fails both turns' ILROLL checks, and nothing about the climb."""
    results, _bus = fly(ReversedRoll)
    assert seq.verdict(results) == seq.FAIL
    bad = failed(results)
    assert bad == [
        "right 90: ILROLL past +5 deg",
        "right 90: ILROLL and ROLL agree in sign",
        "left back to 040: ILROLL past -5 deg",
        "left back to 040: ILROLL and ROLL agree in sign",
    ]


class NoTurn(StandIn):
    """A second planted fault: the lateral target is taken and never flown."""

    def _fly(self, dt):
        lat, self.lat = self.lat, None
        try:
            super()._fly(dt)
        finally:
            self.lat = lat


def test_a_turn_never_flown_fails_on_the_airplane_not_the_echo(database):
    """The echo alone proves nothing: a target held and never flown fails
    on the airplane's own bank and heading."""
    results, _bus = fly(NoTurn)
    bad = failed(results)
    assert "right 90: ILLAT echoes HDG 130.0 20" not in bad
    assert "right 90: the airplane banks past +10 deg" in bad
    assert "right 90: on heading 130 within 5 deg" in bad


class RefusesOneResend(StandIn):
    """Refuses one re-send of the climb and says so, flying on: what a late
    heartbeat did to ArduPlane's implementation on a CI runner."""

    vs_seen = 0

    def _act(self, request):
        if getattr(request, "verb", None) == "VS":
            self.vs_seen += 1
            if self.vs_seen == 3:
                self._say("VS refused: no heartbeat", self.t)
                return
        super()._act(request)


def test_a_message_while_engaged_is_a_note_not_a_failure(database):
    """A text on ILMSG while the inner loop flies on is kept, with its time,
    and fails nothing."""
    results, _bus = fly(RefusesOneResend)
    assert seq.verdict(results) == seq.PASS
    notes = [r for r in results if r["result"] == seq.NOTE]
    assert [n["ILMSG"] for n in notes] == ["VS refused: no heartbeat"]


class SaysItWasTakenOver(StandIn):
    """A release that reports a takeover instead of a release."""

    def _act(self, request):
        super()._act(request)
        if getattr(request, "verb", None) == "DISENG":
            self.foreign = "taken over"


def test_a_release_that_says_something_of_its_own_fails(database):
    """DISENG must leave nothing new on ILMSG."""
    results, _bus = fly(SaysItWasTakenOver)
    assert failed(results) == ["DISENG: no message of its own on ILMSG"]


@pytest.mark.parametrize("caps", [("HDG", "TRK"), ()])
def test_an_inner_loop_that_offers_no_climb_is_void_not_failed(database, caps):
    """A setup that failed is VOID: nothing was flown, so nothing passed or
    failed."""
    class Short(StandIn):
        CAPS = caps

    results, _bus = fly(Short)
    assert seq.verdict(results) == seq.VOID
    assert [r["name"] for r in results] == ["setup"]


class WoundUp(StandIn):
    """THR0's finding, planted: after a level hold of 30 s or more, a descent
    is taken and echoed, and the altitude it was asked at is held instead (a
    pitch-only inner loop whose throttle integrator has wound up)."""

    alt_since = frozen = None

    def _act(self, request):
        before = self.vert
        super()._act(request)
        v = self.vert
        if v is not before and v is not None:
            if v.verb == "ALT" and (before is None or before.verb != "ALT"):
                self.alt_since = self.t
            elif v.verb == "VS" and before is not None and before.verb == "ALT":
                held = self.alt_since is not None and self.t - self.alt_since >= 30.0
                self.frozen = self.alt_ft if held and v.values[0] < 0 else None

    def _rate_wanted(self):
        if self.frozen is not None and self.vert is not None and self.vert.verb == "VS":
            return self._hold(self.frozen)
        return super()._rate_wanted()


AFTER_HOLD = "descend 500 fpm after the 60 s hold, to 2700 ft"


def test_a_descent_that_never_starts_after_a_hold_fails_only_there(database):
    """The descent straight after the climb flies; the one after the 60 s
    hold is echoed and never flown, and fails on the airplane."""
    results, _bus = fly(WoundUp)
    assert failed(results) == [
        AFTER_HOLD + ": the airplane's VS past -250 fpm",
        AFTER_HOLD + ": at 2700 ft within 50 ft",
    ]


SITL_KNOWN = run.KNOWN_FAILURES[("inner_loop", "sitl")]


def test_a_known_failure_is_reported_and_passes_the_run(database):
    """On an inner loop with the limit, the known checks read ``known``, with
    the reason, and the run passes."""
    results, _bus = fly(WoundUp)
    results = run.mark_known(results, SITL_KNOWN, seq.FAIL)
    assert seq.verdict(results) == seq.PASS
    known = [r for r in results if r["result"] == run.KNOWN]
    assert [r["name"] for r in known] == [
        AFTER_HOLD + ": the airplane's VS past -250 fpm",
        AFTER_HOLD + ": at 2700 ft within 50 ft",
    ]
    assert all("THR0" in r["known"] for r in known)


def test_a_known_failure_that_passes_fails_the_run(database):
    """An inner loop that flies the descent after the hold fails the run while
    the entry stands: the gate never keeps a limit that is gone."""
    results, _bus = fly()
    results = run.mark_known(results, SITL_KNOWN, seq.FAIL)
    assert seq.verdict(results) == seq.FAIL
    assert failed(results) == ["known failure: descend 500 fpm after the 60 s hold"]


def test_a_known_failure_hides_no_other_failure(database):
    """Only the entry's own checks are excused: a turn never flown still fails."""
    class Both(WoundUp, NoTurn):
        pass

    results, _bus = fly(Both)
    results = run.mark_known(results, SITL_KNOWN, seq.FAIL)
    assert seq.verdict(results) == seq.FAIL
    assert "right 90: on heading 130 within 5 deg" in failed(results)
    assert not any(n.startswith(AFTER_HOLD) for n in failed(results))
