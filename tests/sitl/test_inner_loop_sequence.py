"""The inner-loop sequence of the SITL harness (FGCCI), flown on the stand-in
inner loop: the half of the swappability test of doc/flight_guidance.md 3.5
that needs no simulator. The CI job flies the same sequence on ArduPlane SITL.
"""
import pytest

from tests.sitl import inner_loop_sequence as seq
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
    assert sum("holds" in n for n in names) == 2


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
