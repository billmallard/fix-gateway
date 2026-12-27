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
SETTLED = trim.ENGAGE_SETTLE_S + trim.RAISE_S + 3.0     # a bus test's wait for a raise


def T(**kw):
    """The verdict with no engage settle, for the cases that are not about
    the engage."""
    kw.setdefault("engage_settle_s", 0.0)
    return trim.Trim(**kw)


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
    m = T()
    got = run(m, -30.0, 20.0)
    first = got.index(trim.NOSE_DOWN) * DT
    # The filter starts at the first reading, then the 10 s hold.
    assert trim.RAISE_S <= first < trim.RAISE_S + 0.5
    m = T()
    assert run(m, 30.0, 20.0)[-1] == trim.NOSE_UP


def test_an_effort_below_the_limit_never_raises_it():
    m = T()
    assert set(run(m, -4.5, 120.0)) == {trim.NONE}


def test_a_gust_never_raises_it():
    # 60% for a second in each ten: filtered, it never holds past the limit for 10 s.
    m = T()
    gusts = run(m, lambda t: -60.0 if t % 10.0 < 1.0 else 0.0, 120.0)
    assert set(gusts) == {trim.NONE}


def test_a_turn_never_raises_it():
    # The 2026-12-25 flight: a 22 deg bank took the effort from -55% to +21%.
    m = T()
    assert set(run(m, 40.0, 120.0, roll=22.0)) == {trim.NONE}


def test_in_a_turn_the_verdict_is_frozen_and_the_hold_pauses():
    m = T()
    assert run(m, -30.0, 15.0)[-1] == trim.NOSE_DOWN
    # In the turn the effort goes nose up: the caution neither clears nor
    # turns round.
    assert set(run(m, 25.0, 30.0, roll=25.0, t0=15.0)) == {trim.NOSE_DOWN}
    # Wings level again, the live effort decides at once.
    assert run(m, 0.0, 5.0, t0=45.0)[-1] == trim.NONE
    m = T()
    run(m, -30.0, 8.0)                          # 8 s of a 10 s hold...
    assert set(run(m, -30.0, 5.0, roll=25.0, t0=8.0)) == {trim.NONE}   # ...a turn...
    after = run(m, -30.0, 4.0, t0=13.0)         # ...and the hold goes on from 8 s
    assert after[-1] == trim.NOSE_DOWN
    assert after.index(trim.NOSE_DOWN) * DT < 2.5


def test_bank_excursions_in_turbulence_do_not_keep_it_down():
    # Safety and Compliance review F3: 53% held, a 1 s excursion to 15 deg
    # every 8 s. When each excursion restarted the hold, it never rose in
    # 600 s.
    m = T()
    out = []
    for i in range(int(60.0 / DT)):
        t = i * DT
        out.append(m.update(-53.0, 15.0 if t % 8.0 < 1.0 else 0.0, True, t))
    assert trim.NOSE_DOWN in out
    assert out.index(trim.NOSE_DOWN) * DT < 15.0


def test_lost_effort_while_it_shows_is_not_read_as_trimmed():
    # Review F1: ILPEFF going invalid must not clear the line.
    m = T()
    assert run(m, -40.0, 15.0)[-1] == trim.NOSE_DOWN
    assert set(run(m, None, 20.0, t0=15.0)) == {trim.NOSE_DOWN}
    # Back, still out of trim: still up; trimmed: out.
    assert run(m, -40.0, 1.0, t0=35.0)[-1] == trim.NOSE_DOWN
    assert run(m, 0.0, 3.0, t0=36.0)[-1] == trim.NONE


def test_lost_effort_pauses_the_hold():
    m = T()
    run(m, -40.0, 8.0)
    assert set(run(m, None, 30.0, t0=8.0)) == {trim.NONE}
    assert run(m, -40.0, 2.5, t0=38.0)[-1] == trim.NOSE_DOWN


@pytest.mark.parametrize("rate", [0.7, 2.0, 5.0, 10.0])
def test_a_brisk_trim_run_clears_near_zero_and_does_not_hunt(rate):
    # Review F2: on the 3 s filter, trimming at 10%/s cleared at +21% and
    # rose the other way 19.5 s later. The caution follows on 0.5 s. With
    # the 1 s clear dwell (F5) a brisk run overshoots and the caution turns
    # round instead of clearing; the pilot trims the way it says, and
    # halves the rate each time it turns, as a person does.
    m = T()
    run(m, -40.0, 15.0)
    t, raw, shown, r = 15.0, -40.0, trim.NOSE_DOWN, rate
    while m.state != trim.NONE:
        if m.state != shown:
            shown, r = m.state, r / 2.0
        t += DT
        raw += (r if m.state == trim.NOSE_DOWN else -r) * DT
        m.update(raw, 0.0, True, t)
        assert t < 120.0
    # The pilot trims on through the 1 s dwell, so a brisk run ends a
    # little past the band (Safety's own run of the dwell: -6% at 10%/s).
    assert abs(raw) < 2.0 * trim.CLEAR_PCT, (rate, raw)
    # The pilot stops there: nothing rises either way.
    assert set(run(m, raw, 60.0, t0=t + DT)) == {trim.NONE}


def test_it_follows_the_effort_live_and_clears_near_zero():
    m = T()
    assert run(m, -40.0, 15.0)[-1] == trim.NOSE_DOWN
    # The pilot trims: the effort falls at 2%/s. It stays up below the raise
    # limit, so the pilot keeps trimming, and goes inside 5%.
    out = run(m, lambda t: min(0.0, -40.0 + 2.0 * (t - 15.0)), 30.0, t0=15.0)
    assert out[0] == trim.NOSE_DOWN
    cleared = out.index(trim.NONE) * DT + 15.0
    effort_then = min(0.0, -40.0 + 2.0 * (cleared - 15.0))
    assert abs(effort_then) < trim.CLEAR_PCT, effort_then
    assert out[-1] == trim.NONE


def test_overtrimmed_through_zero_it_turns_round():
    # With the clear dwell, a trim run straight through zero says the other
    # way at once rather than going dark: the pilot is still out of trim.
    m = T()
    run(m, -40.0, 15.0)
    out = run(m, 30.0, 3.0, t0=15.0)
    assert trim.NONE not in out
    assert out[-1] == trim.NOSE_UP


def test_off_or_without_an_effort_there_is_nothing_to_say():
    m = T()
    run(m, -40.0, 15.0)
    assert m.update(-40.0, 0.0, False, 15.0) == trim.NONE
    assert m.update(-40.0, 0.0, True, 15.1) == trim.NONE, "the hold starts again"
    m = T()
    assert set(run(m, None, 30.0)) == {trim.NONE}, "no effort ever: nothing raised"


# --------------------------------------------------------------------------
# On the bus
# --------------------------------------------------------------------------
@pytest.fixture
def flight(database, level):
    def make(**kw):
        kw.setdefault("level", level)
        return Flight(database, **kw)
    return make


def test_out_of_trim_raises_ap_trim_and_the_autopilot_stays_on(flight):
    f = flight()
    f.engage()
    assert f.r("APTRIM") == 0
    f.il.out_of_trim = -53.0        # the 2026-12-25 cruise
    f.until(lambda: f.r("APTRIM") == 2, SETTLED, "AP TRIM, trim nose down")
    assert f.r("APENG") is True
    # The 3 s filter is still settling on the step when the hold runs out.
    assert f.r("APMSG") in ("AP TRIM: trim nose down, the autopilot holds %d%% nose down" % p
                            for p in range(48, 54))
    assert f.gc.status["trim"] == [f.r("APMSG")]
    assert (f.r("APMISTRK"), f.r("APMISCMP"), f.r("APLIMIT")) == (False, False, False)


def test_trimming_clears_it_and_a_disconnect_after_is_not_out_of_trim(flight):
    f = flight()
    f.engage()
    f.il.out_of_trim = 40.0
    f.until(lambda: f.r("APTRIM") == 1, SETTLED, "AP TRIM, trim nose up")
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
    f.until(lambda: f.r("APTRIM") == 2, SETTLED, "AP TRIM")
    f.press("AP")                   # AP again: the pilot's disconnect
    f.step(0.2)
    assert f.r("APENG") is False
    assert f.r("APTRIM") == 0
    assert any(line.endswith("DISENG") for line in f.lines)


def test_it_refuses_nothing(flight):
    f = flight()
    f.il.out_of_trim = -80.0
    f.engage()
    f.until(lambda: f.r("APTRIM") == 2, SETTLED, "AP TRIM")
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
    f.step(SETTLED)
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
    f.step(SETTLED)
    assert f.r("APENG") is True
    assert f.r("APTRIM") == 0
    assert f.r("APMISTRK") is False, "an inner loop without the sense is not a lost monitor"


class EffortDropsOut(NoEffort):
    """Writes ILPEFF until ``silent`` is set: a sense that fails in flight."""

    silent = False

    def publish(self):
        if self.silent:
            NoEffort.publish(self)
        else:
            StandIn.publish(self)


def test_an_effort_that_goes_old_while_ap_trim_shows_keeps_it_up(flight):
    # Review F1, on the bus: ILPEFF stops (tol 1 s) with the caution up.
    f = flight(standin=EffortDropsOut)
    f.engage()
    f.il.out_of_trim = -53.0
    f.until(lambda: f.r("APTRIM") == 2, SETTLED, "AP TRIM")
    f.il.silent = True
    # The database ages a key on the wall clock, and this flight runs on the
    # stand-in's: mark it old, as its tol would after 1 s of silence.
    f.db.get_raw_item("ILPEFF").old = True
    f.step(10.0)
    assert f.r("APTRIM") == 2, "lost data is not trimmed"
    assert f.r("APENG") is True


def test_a_gusty_standing_effort_keeps_the_caution_up():
    # Review F5: gusts swinging the elevator through the clear band must not
    # put the line out while the airplane is still out of trim.
    import random
    rng = random.Random(7)
    m = T()
    assert run(m, -15.0, 15.0)[-1] == trim.NOSE_DOWN
    dark, gust = 0, 0.0
    for i in range(int(300.0 / DT)):
        if i % 10 == 0:                     # 1 s-correlated, sd 6 points
            gust = rng.gauss(0.0, 6.0)
        if m.update(-15.0 + gust, 0.0, True, 15.0 + i * DT) == trim.NONE:
            dark += 1
    assert dark * DT < 10.0, "dark %.1f s of 300 with the effort at -15%%" % (dark * DT)



def test_the_engage_pull_out_is_not_out_of_trim():
    # xp4 (2026-12-27), as logged at 5 Hz from the engage: released from the
    # hold in a 3000 fpm dive, the inner loop pulled out at 34 to 40% nose up
    # for 4 s, then settled near 0. At 5% with no settle the filtered
    # pull-out outlasted the hold and AP TRIM blinked on at 10 s.
    m = trim.Trim()
    out = [m.update(e, roll, True, t) for t, e, roll in XP4_ENGAGE]
    assert set(out) == {trim.NONE}
    # A real out-of-trim from the engage on still rises once settled.
    m = trim.Trim()
    out = run(m, -20.0, 30.0)
    first = out.index(trim.NOSE_DOWN) * DT
    assert trim.ENGAGE_SETTLE_S + trim.RAISE_S - 2 * DT <= first < trim.ENGAGE_SETTLE_S + trim.RAISE_S + 1.0


# (s from the engage, ILPEFF percent, ROLL deg): doc/evidence/aer-8979-aptrim/xp4/run/keys.csv
XP4_ENGAGE = [(0.0, 33.8, 1.6), (0.2, 33.8, 1.1), (0.41, 33.8, 0.7), (0.62, 21.0, 0.3), (0.83, 21.0, 0.2), (1.04, 27.5, 0.2), (1.24, 30.2, 0.2), (1.45, 32.5, 0.1), (1.65, 33.2, 0.1), (1.86, 33.2, 0.1), (2.08, 36.5, 0.1), (2.28, 36.5, 0.1), (2.5, 38.8, 0.1), (2.71, 39.2, 0.1), (2.91, 39.2, 0.1), (3.12, 40.0, 0.1), (3.32, 40.0, 0.0), (3.53, 36.0, 0.0), (3.74, 30.0, -0.0), (3.94, 18.0, -0.1), (4.15, 18.0, -0.1), (4.36, 18.0, -0.1), (4.57, 12.8, -0.1), (4.78, 10.5, -0.1), (4.99, 8.0, -0.1), (5.21, 8.0, -0.1), (5.44, 8.0, -0.1), (5.65, 5.2, -0.1), (5.86, 5.2, -0.2), (6.07, 4.0, -0.2), (6.27, 4.0, -0.2), (6.47, 3.5, -0.2), (6.69, 3.0, -0.1), (6.89, 3.0, -0.1), (7.1, 1.0, -0.1), (7.3, 1.0, -0.1), (7.51, -0.5, -0.1), (7.72, -0.5, -0.2), (7.92, -0.5, -0.2), (8.13, -1.2, -0.2), (8.34, -1.2, -0.2), (8.55, -1.5, -0.2), (8.76, -1.5, -0.2), (8.96, -1.5, -0.2), (9.17, -1.0, -0.2), (9.38, -1.0, -0.2), (9.59, 0.0, -0.2), (9.8, 0.0, -0.2), (10.0, 0.0, -0.2), (10.21, 1.0, -0.2), (10.42, 1.0, -0.2), (10.62, 2.0, -0.2), (10.83, 2.0, -0.2), (11.05, 3.0, -0.2), (11.25, 3.0, -0.2), (11.46, 3.0, -0.2), (11.67, 3.8, -0.2), (11.88, 3.8, -0.2), (12.09, 4.0, -0.2), (12.3, 4.0, -0.2), (12.51, 4.0, -0.2), (12.71, 4.2, -0.2), (12.93, 4.2, -0.2), (13.14, 4.0, -0.2), (13.35, 4.0, -0.2), (13.55, 4.0, -0.2), (13.75, 4.0, -0.2), (13.96, 4.0, -0.2), (14.17, 3.8, -0.3), (14.38, 3.8, -0.3), (14.59, 3.5, -0.3), (14.79, 3.5, -0.3), (15.0, 3.2, -0.3), (15.21, 3.2, -0.3), (15.42, 3.2, -0.3), (15.62, 3.0, -0.3), (15.83, 3.0, -0.3), (16.04, 2.5, -0.3), (16.24, 2.5, -0.3), (16.44, 2.5, -0.3), (16.65, 2.2, -0.3), (16.85, 2.2, -0.3), (17.06, 2.0, -0.3), (17.26, 2.0, -0.3), (17.47, 2.0, -0.3), (17.67, 1.8, -0.3), (17.88, 1.8, -0.3), (18.08, 1.5, -0.3), (18.29, 1.5, -0.3), (18.49, 1.2, -0.3), (18.71, 1.2, -0.3), (18.91, 1.2, -0.3), (19.12, 1.0, -0.3), (19.32, 1.0, -0.3), (19.53, 1.0, -0.3), (19.73, 1.0, -0.3), (19.94, 1.0, -0.3), (20.14, 0.8, -0.3), (20.42, 0.8, -0.3), (20.63, 0.8, -0.3), (20.83, 0.8, -0.3), (21.04, 0.8, -0.3), (21.26, 0.5, -0.3), (21.47, 0.5, -0.3), (21.68, 0.5, -0.3), (21.89, 0.5, -0.3), (22.09, 0.2, -0.3), (22.31, 0.2, -0.3), (22.53, 0.2, -0.3), (22.73, 0.2, -0.3), (22.94, 0.2, -0.3), (23.14, 0.0, -0.3), (23.35, 0.0, -0.3), (23.59, 0.5, -0.3), (23.79, 0.5, -0.3), (24.0, 0.5, -0.3), (24.22, 0.2, -0.3), (24.43, 0.2, -0.3), (24.64, 0.0, -0.3), (24.85, 0.0, -0.3), (25.06, 0.0, -0.3), (25.26, -0.5, -0.3), (25.47, -0.5, -0.3), (25.68, -0.8, -0.4), (25.89, -0.8, -0.4), (26.09, -0.8, -0.4), (26.3, -1.0, -0.4), (26.51, -1.0, -0.4), (26.71, -1.0, -0.4), (26.92, -1.0, -0.4), (27.14, -1.5, -0.4), (27.34, -1.5, -0.4), (27.55, -1.5, -0.4), (27.76, -1.5, -0.4), (27.96, -1.5, -0.4), (28.17, -1.8, -0.4), (28.37, -1.8, -0.4), (28.61, -1.8, -0.4), (28.81, -1.8, -0.4), (29.02, -1.8, -0.4), (29.23, -1.8, -0.4), (29.44, -1.8, -0.4), (29.64, -2.0, -0.4), (29.85, -2.0, -0.4), (30.05, -2.0, -0.4), (30.26, -2.0, -0.4), (30.47, -2.0, -0.4), (30.67, -2.0, -0.4), (30.88, -2.0, -0.4), (31.08, -2.0, -0.4)]
