"""AP TRIM, the out-of-trim caution (APTRIM1, AER-8979; fix-gateway#718;
doc/flight_guidance.md section 9.9, Bill's decision D8).

The verdict on its own (``trim.Trim``), then on the bus: the stand-in inner
loop holds a planted pitch effort on ``ILPEFF``, and the guidance computer
writes ``APTRIM``, which CAS raises its two lines from. The replay of the
2026-12-25 flight is tests/plugins/mavlink/test_aptrim_replay.py.
"""

import pytest

from fixgw.plugins.guidance import trim
from tests.plugins.guidance.test_guidance import Flight
from tests.standin_inner_loop import StandIn

DT = 0.1


def run(m, effort, seconds, roll=0.0, t0=0.0, engaged=True):
    """Feed ``effort`` (a number, or a function of time) for ``seconds``;
    the verdicts, one per 0.1 s."""
    out = []
    for i in range(int(round(seconds / DT))):
        t = t0 + i * DT
        e = effort(t) if callable(effort) else effort
        out.append(m.update(e, roll, engaged, t))
    return out


# --------------------------------------------------------------------------
# The verdict
# --------------------------------------------------------------------------
def test_a_steady_effort_past_the_limit_raises_it_after_the_hold_and_says_which_way():
    m = trim.Trim()
    got = run(m, -30.0, 20.0)
    first = got.index(trim.NOSE_DOWN) * DT
    # The filter starts at the first reading, then the 10 s hold.
    assert trim.RAISE_S <= first < trim.RAISE_S + 0.5
    m = trim.Trim()
    assert run(m, 30.0, 20.0)[-1] == trim.NOSE_UP


def test_an_effort_below_the_limit_never_raises_it():
    m = trim.Trim()
    assert set(run(m, -19.0, 120.0)) == {trim.NONE}


def test_a_gust_never_raises_it():
    # 60% for a second in each ten: filtered, it never holds past 20% for 10 s.
    m = trim.Trim()
    gusts = run(m, lambda t: -60.0 if t % 10.0 < 1.0 else 0.0, 120.0)
    assert set(gusts) == {trim.NONE}


def test_a_turn_never_raises_it():
    # The 2026-12-25 flight: a 22 deg bank took the effort from -55% to +21%.
    m = trim.Trim()
    assert set(run(m, 40.0, 120.0, roll=22.0)) == {trim.NONE}


def test_in_a_turn_the_verdict_is_frozen_and_the_hold_starts_again_after():
    m = trim.Trim()
    assert run(m, -30.0, 15.0)[-1] == trim.NOSE_DOWN
    # In the turn the effort goes nose up: the caution neither clears nor
    # turns round.
    assert set(run(m, 25.0, 30.0, roll=25.0, t0=15.0)) == {trim.NOSE_DOWN}
    # Wings level again, the live effort decides at once.
    assert run(m, 0.0, 5.0, t0=45.0)[-1] == trim.NONE
    m = trim.Trim()
    run(m, -30.0, 8.0)                          # 8 s of a 10 s hold...
    run(m, -30.0, 5.0, roll=25.0, t0=8.0)       # ...a turn...
    after = run(m, -30.0, 9.0, t0=13.0)         # ...and the hold starts again
    assert set(after) == {trim.NONE}


def test_it_follows_the_effort_live_and_clears_near_zero():
    m = trim.Trim()
    assert run(m, -40.0, 15.0)[-1] == trim.NOSE_DOWN
    # The pilot trims: the effort falls at 2%/s. It stays up below the raise
    # limit, so the pilot keeps trimming, and goes inside 5%.
    out = run(m, lambda t: min(0.0, -40.0 + 2.0 * (t - 15.0)), 30.0, t0=15.0)
    assert out[0] == trim.NOSE_DOWN
    cleared = out.index(trim.NONE) * DT + 15.0
    effort_then = min(0.0, -40.0 + 2.0 * (cleared - 15.0))
    assert abs(effort_then) < trim.CLEAR_PCT + 2.0 * trim.TAU_S, effort_then
    assert out[-1] == trim.NONE


def test_overtrimmed_through_zero_it_clears_and_needs_the_hold_again():
    m = trim.Trim()
    run(m, -40.0, 15.0)
    out = run(m, 30.0, 16.0, t0=15.0)
    assert trim.NONE in out, "cleared on the way through zero"
    assert out[-1] == trim.NOSE_UP, "and raised the other way after its own hold"


def test_off_or_without_an_effort_there_is_nothing_to_say():
    m = trim.Trim()
    run(m, -40.0, 15.0)
    assert m.update(-40.0, 0.0, False, 15.0) == trim.NONE
    assert m.update(-40.0, 0.0, True, 15.1) == trim.NONE, "the hold starts again"
    run(m, -40.0, 15.0, t0=15.2)
    assert m.update(None, 0.0, True, 30.3) == trim.NONE


# --------------------------------------------------------------------------
# On the bus
# --------------------------------------------------------------------------
@pytest.fixture
def flight(database):
    def make(**kw):
        return Flight(database, **kw)
    return make


def test_out_of_trim_raises_ap_trim_and_the_autopilot_stays_on(flight):
    f = flight()
    f.engage()
    assert f.r("APTRIM") == 0
    f.il.out_of_trim = -53.0        # the 2026-12-25 cruise
    f.until(lambda: f.r("APTRIM") == 2, trim.RAISE_S + 3.0, "AP TRIM, trim nose down")
    assert f.r("APENG") is True
    assert f.r("APMSG") in ("AP TRIM: trim nose down, the autopilot holds %d%% nose down" % p
                            for p in (52, 53))
    assert f.gc.status["trim"] == [f.r("APMSG")]
    assert (f.r("APMISTRK"), f.r("APMISCMP"), f.r("APLIMIT")) == (False, False, False)


def test_trimming_clears_it_and_a_disconnect_after_is_not_out_of_trim(flight):
    f = flight()
    f.engage()
    f.il.out_of_trim = 40.0
    f.until(lambda: f.r("APTRIM") == 1, trim.RAISE_S + 3.0, "AP TRIM, trim nose up")
    # The pilot trims nose up: the servo's effort falls.
    while f.r("APTRIM") == 1:
        f.il.out_of_trim = max(0.0, f.il.out_of_trim - 0.3)
        f.step()
        assert f.il.t < 120.0
    assert abs(f.il.out_of_trim) < trim.CLEAR_PCT
    f.press("DISC")
    f.step(0.3)
    assert f.r("APENG") is False
    assert f.r("APTRIM") == 0


def test_a_disconnect_is_never_held_by_it(flight):
    f = flight()
    f.engage()
    f.il.out_of_trim = -80.0
    f.until(lambda: f.r("APTRIM") == 2, trim.RAISE_S + 3.0, "AP TRIM")
    f.press("AP")                   # AP again: the pilot's disconnect
    f.step(0.2)
    assert f.r("APENG") is False
    assert f.r("APTRIM") == 0
    assert any(line.endswith("DISENG") for line in f.lines)


def test_it_refuses_nothing(flight):
    f = flight()
    f.il.out_of_trim = -80.0
    f.engage()
    f.until(lambda: f.r("APTRIM") == 2, trim.RAISE_S + 3.0, "AP TRIM")
    f.set("HEADBUG", 90.0)
    f.press("HDG")
    f.step(0.5)
    assert f.r("APLAT") == "HDG"
    f.press("LVL")
    f.step(0.5)
    assert f.r("APLAT") == "LVL" and f.r("APENG") is True


def test_the_flight_director_alone_holds_no_servo(flight):
    f = flight()
    f.il.out_of_trim = -80.0
    f.press("FD")
    f.step(trim.RAISE_S + 3.0)
    assert f.r("FDENG") is True and f.r("APENG") is False
    assert f.r("APTRIM") == 0


class NoEffort(StandIn):
    """An inner loop that cannot sense its effort: writes no ILPEFF."""

    def publish(self):
        w = self.parent.db_write
        self.parent.db_write = lambda k, v: None if k == "ILPEFF" else w(k, v)
        try:
            super().publish()
        finally:
            self.parent.db_write = w


def test_with_no_effort_sensed_there_is_no_ap_trim_and_the_rest_flies(flight):
    f = flight(standin=NoEffort)
    f.il.out_of_trim = -80.0
    f.engage()
    f.step(trim.RAISE_S + 3.0)
    assert f.r("APENG") is True
    assert f.r("APTRIM") == 0
    assert f.r("APMISTRK") is False, "an inner loop without the sense is not a lost monitor"
