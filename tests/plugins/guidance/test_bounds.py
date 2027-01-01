"""What replaces the target-level protection at attitude level (ATTBOUND1;
doc/flight_guidance.md section 9.11), flown end to end: the guidance
computer, a stand-in or ATTSIM1's fitted SR22 (``tests/sr22_model.py``), and
the bounds and limits every gateway-hosted provider runs
(``fixgw.inner_loop.Bounds``, unit-tested in ``tests/test_inner_loop_bounds.py``).

A wrong law is planted by replacing the guidance computer's own pitch or
bank law: the targets it sends stay right, as 9.11 assumes ("they protect
against a wrong law, not a wrong target").
"""

import gzip
import json
import os

import pytest

from fixgw.inner_loop import ATTITUDE
from fixgw.plugins.guidance import monitor
from fixgw.plugins.guidance.monitor import Response
from tests.plugins.guidance.test_guidance import Flight
from tests.plugins.guidance.test_monitors import Hardover
from tests.plugins.guidance.test_speed import VMIN, SpeedFlight
from tests.sr22_model import SR22Fitted
from tests.standin_inner_loop import AttitudeFlown

ATTX1 = os.path.join(os.path.dirname(__file__), "..", "..", "..",
                     "doc", "evidence", "attx1", "flight", "truth.jsonl.gz")


def sr22(database, **kw):
    kw.setdefault("tas", 145.0)
    kw.setdefault("alt", 8000.0)
    return Flight(database, standin=SR22Fitted, **kw)


def disconnected(f, why):
    assert f.r("APENG") is False
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == why


def run_until_off(f, limit_s):
    """Step until the autopilot lets go: the time it took."""
    return f.until(lambda: not f.r("APENG"), limit_s, "released")


# --------------------------------------------------------------------------
# A wrong law, released by the bound behind it (9.11 item 1)
# --------------------------------------------------------------------------
def test_a_law_diving_out_of_alt_hold_is_released_at_200_ft(database):
    """9.11's first residual case: a law slewing to -10 deg out of ALT at
    145 KTAS. The provider flies it at the 0.2 g band and lets go 200 ft
    below, still descending."""
    f = sr22(database)
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    f.step(5.0)
    ref = f.r("APALTREF")
    f.gc._pitch = lambda inp, want: -10.0
    t = run_until_off(f, 30.0)
    disconnected(f, "Past selected altitude")
    assert 5.0 < t < 15.0, t
    assert 200.0 < ref - f.il.alt_ft < 230.0, ref - f.il.alt_ft


def test_a_law_diving_in_vs_toward_a_distant_altsel_is_released_on_the_rate(database):
    """9.11's second residual case: VS -1000 toward 3,000 ft, the same law."""
    f = sr22(database)
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", -1000)
    f.step(30.0)
    f.gc._pitch = lambda inp, want: -10.0
    t = run_until_off(f, 40.0)
    disconnected(f, "Rate far from target")
    assert 10.0 < t < 20.0, t


def test_a_law_turning_the_wrong_way_is_released(database):
    """HDG 090 from 000: the law banks left at the limit. The provider's
    clip holds the bank inside it; the lateral bound lets go."""
    f = sr22(database, heading=0.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG")
    f.gc._wish = lambda lat, inp: -lat.values[1]
    t = run_until_off(f, 20.0)
    disconnected(f, "Turning away from target")
    assert t < 12.0, t


def test_a_hardover_turning_away_is_released_before_ap_limit(database):
    """A servo hardover to 50 deg in ROL, away from the track held: the
    lateral bound lets go about 6 s in, before the envelope monitor's AP
    LIMIT (35 deg for 2 s, about 9 s in), which the same fault toward a
    heading target still meets (test_monitors.py)."""
    f = Flight(database, standin=Hardover, level=ATTITUDE)
    f.engage()
    f.step(2.0)
    f.il.hard = 50.0
    t = run_until_off(f, 15.0)
    disconnected(f, "Turning away from target")
    assert f.r("APLIMIT") is False
    assert t < 8.0, t


def test_a_frozen_static_port_chased_by_the_law_is_air_data_lost(database):
    """The altimeter and VSI freeze, flagged valid: VS -500 asks for a
    descent the frozen VSI never shows, the law pitches down after it, and
    the provider's own response check lets go."""
    f = sr22(database)
    f.engage()
    f.set("ALTSEL", 3000)
    f.step(5.0)
    frozen = (f.il.alt_ft, f.il.vs_fpm)
    il = f.il

    def write_sensors():
        Flight.write_sensors(f)
        f.db.write("ALT", round(frozen[0], 1))
        f.db.write("VS", round(frozen[1], 1))
    f.write_sensors = write_sensors
    il.own = lambda: type(SR22Fitted.own(il))(frozen[0], frozen[1], *SR22Fitted.own(il)[2:])
    f.set("VSSEL", -500)
    run_until_off(f, 40.0)
    disconnected(f, "Air data lost")


def test_a_bank_past_the_limit_is_clipped_and_the_autopilot_stays(database):
    f = sr22(database, heading=0.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG")
    f.gc._wish = lambda lat, inp: 45.0
    seen = set()
    for _ in range(100):
        f.step()
        seen.add(f.r("ILMSG"))
    limit = f.il.lat.values[1]
    assert f.r("ILROLL") == pytest.approx(limit + 3.0, abs=0.01)
    assert abs(f.il.air.bank) < limit + 5.0
    assert "Command clipped: bank" in seen
    assert f.r("APENG") is True


# --------------------------------------------------------------------------
# The vertical-speed limit (VSLIM1; 9.11 item 2)
# --------------------------------------------------------------------------
STATED_MARGIN_FPM = 300.0   # past the limit, at most: the provider's 250 and the lag


def deepest_until_off(f, limit_s):
    """Step until the autopilot lets go: the deepest rate the airplane
    flew (its own, not the VSI's) and every ILMSG seen."""
    deepest, said, t = 0.0, set(), 0.0
    while f.r("APENG"):
        f.step()
        t += 0.1
        air = getattr(f.il, "air", None)
        deepest = min(deepest, air.vs_fpm if air is not None else f.il.vs_fpm)
        said.add(f.r("ILMSG"))
        assert t < limit_s, "never released"
    return deepest, said


@pytest.mark.parametrize("standin, tas", [(AttitudeFlown, 250.0), (SR22Fitted, 190.0)])
def test_a_law_diving_at_high_speed_does_not_pass_the_descent_limit(database, standin, tas):
    """The pitch law asking -10 deg in VS -500 toward a distant ALTSEL, 250
    KTAS on the stand-in (about 4,400 fpm at -10 deg; it reached 4,446 before
    VSLIM1) and 190 on ATTSIM1's SR22 (its VSI lags). The provider holds its
    own rate within the stated margin past 2,500 fpm, and says why, until
    the rate bound lets go as before."""
    f = Flight(database, standin=standin, tas=tas, alt=8000.0, level=ATTITUDE)
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", -500)
    f.step(5.0)
    f.gc._pitch = lambda inp, want: -10.0
    deepest, said = deepest_until_off(f, 40.0)
    disconnected(f, "Rate far from target")
    assert -2500.0 - STATED_MARGIN_FPM < deepest < -2500.0, deepest
    assert "Command clipped: descent rate" in said


def test_a_vs_selected_at_the_limit_is_flown_with_no_clip(database):
    f = sr22(database)
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", -2500)
    said = set()
    for _ in range(400):
        f.step()
        said.add(f.r("ILMSG"))
    assert f.r("APENG") is True
    assert -2650.0 < f.il.air.vs_fpm < -2400.0, f.il.air.vs_fpm
    assert not any(m.startswith("Command clipped") for m in said), said


def test_lvl_pressed_in_a_dive_past_the_limit_recovers_and_is_not_released(database):
    """-4,500 fpm at -15 deg and 160 KTAS: LVL's recovery pulls the nose up
    as it did before VSLIM1; the limit only joins it, and says nothing."""
    f = sr22(database, tas=160.0)
    f.il.trim_to(vs_fpm=-4500.0, pitch=-15.0, bank=0.0)
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    said = set()
    for _ in range(300):
        f.step()
        said.add(f.r("ILMSG"))
        assert f.r("APENG") is True, f.r("APMSG")
    assert abs(f.il.air.vs_fpm) < 150.0, f.il.air.vs_fpm
    assert "Command clipped: descent rate" not in said


# --------------------------------------------------------------------------
# The speed bound (9.11 item 1, "Speed bounds"): ALT at idle on ATTSIM1
# --------------------------------------------------------------------------
def test_alt_at_idle_on_attsim1_settles_at_the_minimum_speed_with_no_disconnect(database):
    f = SpeedFlight(database, standin=SR22Fitted, power=0.75, tas=140.0, alt=8000.0)
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    held = f.gc.altref
    f.il.power = 0.0                        # the engine stops
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the protection holding")
    start, worst, said = f.il.alt_ft, f.il.tas_kt, set()
    for _ in range(1500):
        f.step()
        worst = min(worst, f.il.tas_kt)
        said.add(f.r("ILMSG"))
        assert f.r("APENG") is True, f.r("APMSG")
    assert f.il.vert.verb == "VS" and f.il.vert.values[1] == -1000     # the far end
    assert worst > VMIN - 3.0, worst
    assert abs(f.il.tas_kt - VMIN) < 2.0, f.il.tas_kt
    assert f.il.alt_ft < start - 1000, "it glides"
    # The model's idle is fitted to the POH's 8.8:1: holding 78 kt takes
    # more than the 1,000 fpm that rate_to_fly once capped a far-limit VS
    # target at, and with that cap it bled to 65 kt (AERO, AER-9204).
    assert -1250.0 < f.il.vs_fpm < -1000.0, f.il.vs_fpm
    assert f.r("APVERT") == "ALT" and f.gc.altref == held
    assert not said & {"Past selected altitude", "Rate far from target", "Air data lost",
                       "Command clipped: descent rate"}


# --------------------------------------------------------------------------
# LVL's vertical target at attitude level: where its own arrest stops (9.11)
# --------------------------------------------------------------------------
def test_lvl_at_attitude_level_is_bounded_where_its_arrest_stops(database):
    """Fixed at the press, as at target level (3.1's F10), but at the
    altitude the 0.2 g arrest is expected to reach: ATTX1's hand-over on
    ATTSIM1 is not released, and a law that keeps descending is, 200 ft past
    that, as from an ALT target."""
    f = sr22(database, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    stop = f.il.vert.values[1]
    assert f.il.vert.values[0] == 0 and 7984 - 230 < stop < 7984 - 120, stop
    low, said = 1e9, set()
    for _ in range(400):
        f.step()
        low = min(low, f.il.air.alt_ft)
        said.add(f.r("ILMSG"))
    assert f.r("APENG") is True
    assert stop - 100.0 < low < stop, (low, stop)     # 70 ft past it: the model lags more
    assert "Command clipped: descent rate" not in said      # VSLIM1's limit: not touched


def test_a_law_that_keeps_lvl_descending_is_released(database):
    f = sr22(database, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    f.gc._pitch = lambda inp, want: -2.5   # under 1,000 fpm: the altitude bound's
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    stop = f.il.vert.values[1]
    run_until_off(f, 60.0)
    disconnected(f, "Past selected altitude")
    assert stop - 230.0 < f.il.alt_ft < stop - 200.0


# --------------------------------------------------------------------------
# The attitude row (7.2; 9.11 item 4)
# --------------------------------------------------------------------------
class HalfServo(AttitudeFlown):
    """Says it flies its command and flies half the bank: a provider that
    does not meet ``(s+1)^-2``. Its command is the FD law's, so the FGCFD
    row cannot see it."""

    BANK_FLOWN = 0.5


def test_a_provider_that_does_not_fly_its_command_is_ap_mistrack(database):
    f = Flight(database, standin=HalfServo, heading=0.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    f.until(lambda: any(m.startswith("HDG mistrack: bank") and m.endswith("from its command")
                        for m in f.gc.status["mistracks"]), 15.0, "the attitude row")
    assert f.r("APMISTRK") is True
    assert f.r("APENG") is True, "a mistrack never disengages (7.2)"


def replay_attx1(tau):
    """The attitude row over ATTX1's recording (20 Hz), engaged rows only:
    the longest run more than 5 deg off, and whether it tripped."""
    rows = [json.loads(line) for line in gzip.open(ATTX1, "rt")]
    was = monitor.RESPONSE_TAU_S
    monitor.RESPONSE_TAU_S = tau
    try:
        row, longest, start, tripped = None, 0.0, None, []
        for r in rows:
            if not (r["servos"] > 0.5 and r["ov_fd"] > 0.5):
                row, start = None, None
                continue
            if row is None:
                row = Response(r["roll"], r["pitch"], r["t"])
            why = row.check(("lat", "vert"), r["fd_r"], r["fd_p"], r["roll"], r["pitch"], r["t"])
            if why:
                tripped.append(why)
            off = max(max(0.0, min(c, row.expected(a)) - x, x - max(c, row.expected(a)))
                      for a, c, x in (("lat", r["fd_r"], r["roll"]), ("vert", r["fd_p"], r["pitch"])))
            if off > monitor.RESPONSE_OFF_DEG:
                start = r["t"] if start is None else start
                longest = max(longest, r["t"] - start)
            else:
                start = None
        return longest, tripped
    finally:
        monitor.RESPONSE_TAU_S = was


def test_the_attitude_row_replayed_on_attx1_does_not_trip():
    longest, tripped = replay_attx1(monitor.RESPONSE_TAU_S)
    assert tripped == []
    assert longest < 0.5, longest           # never more than 5 deg outside the band


def test_against_the_raw_command_attx1_would_have_tripped():
    """The control: with no required response between them, LVL's recovery
    sat more than 5 deg from its command for 5.0 s (9.11)."""
    longest, tripped = replay_attx1(1e-6)
    assert tripped, longest
    assert 4.5 < longest < 5.5, longest
