#  SPDX-License-Identifier: GPL-2.0-or-later
"""The guidance computer flies our own inner loop (ILOOP2, fix-gateway#721;
ILOOP3, fix-gateway#754).

The guidance computer's modes and laws, the attitude keys, the box
(``fixgw.ilbox.host.IlBox``) and its C core, on three airframes flown from
their surfaces: ATTSIM1's SR22 (``tests/core_flown.py``) on ILOOP2's
hand-tuned gains, the same SR22 on the tune sequence's gains, and JSBSim's
c172 (``tests/c172_jsbsim.py``) on the tune sequence's gains, each tuned from
scratch on its own airframe (``fixgw.ilbox.tune``). These are
doc/own_inner_loop.md section 8's segments and section 11's yardstick, on the
models: the X-Plane sessions fly the same against X-Plane's own servos
(``doc/evidence/iloop2/``, ``doc/evidence/iloop3/``).
The yardstick's numbers are AFC8b's: VS within 5% climbing and 14%
descending, a lag of 5.8 s or less (AFC8b's "trails by": at the end of the
segment, the altitude behind a perfect ramp from the select, over the rate;
THR0's ``thr0_analyze.py``), an altitude hold within 1.1 m for 120
s, the bank within 0.7 deg in each turn with no overshoot, a capture
overshoot of 50 ft or less.
"""

import os

import pytest

from tests.core_flown import CoreFlown, sr22_tuned
from tests.plugins.guidance.test_guidance import DT, Flight

LAG_S = 5.8                 # AFC8b's capture lag, the yardstick's worst
CLIMB_FRAC, DESCENT_FRAC = 0.05, 0.14
HOLD_FT = 1.1 / 0.3048      # 1.1 m
CAPTURE_FT = 50.0           # D5
BANK_DEG = 0.7


def _c172():
    if not os.environ.get("CI"):
        pytest.importorskip("jsbsim")       # CI installs it (.[sim]); it never skips there
    from tests.c172_jsbsim import C172Flown, tuned
    return C172Flown, tuned


def _tuned(result):
    assert result["status"] == "done", result.get("why")
    return {k: float(v) for k, v in result["params"].items()}


# Each airframe the section 8 tests fly: its stand-in, its gains, and the
# conditions that are its own (its cruise, a climb and a descent it can
# trim on, and 26 deg nose down). "sr22" is ILOOP2's hand-tuned SR22;
# "sr22-tuned" and "c172" fly the tune sequence's gains (ILOOP3), each tuned
# from scratch on its own airframe (doc/own_inner_loop.md section 7).
AIRFRAMES = ("sr22", "sr22-tuned", "c172")


def airframe(name):
    if name == "sr22":
        return dict(standin=CoreFlown, params={}, tas=160.0, alt=7000.0, engage_vs=800.0,
                    lvl_tas=150.0, lvl=dict(vs_fpm=-6700.0))
    if name == "sr22-tuned":
        return dict(standin=CoreFlown, params=_tuned(sr22_tuned()), tas=160.0, alt=7000.0,
                    engage_vs=800.0, lvl_tas=150.0, lvl=dict(vs_fpm=-6700.0))
    standin, tuned = _c172()
    # JSBSim's model cannot trim 26 deg down, so the c172 starts there out of
    # trim, on its cruise trim: the 2026-12-25 case, a pilot's hand let go.
    return dict(standin=standin, params=_tuned(tuned()), tas=113.0, alt=5000.0, engage_vs=500.0,
                lvl_tas=113.0, lvl=dict(vs_fpm=-5000.0, pitch=-26.0))


@pytest.fixture(params=AIRFRAMES)
def plane(request):
    return dict(airframe(request.param), name=request.param)


@pytest.fixture
def flight(database, plane):
    made = []

    def make(**kw):
        kw.setdefault("tas", plane["tas"])
        kw.setdefault("alt", plane["alt"])
        params = plane["params"]
        standin = plane["standin"]

        def build(*a, **k):
            return standin(*a, **dict(k, **params))
        f = Flight(database, standin=build, **kw)
        made.append(f)
        return f
    yield make
    for f in made:
        f.gc.close()
        f.il.close()


def trails_by(alt0, rate, seconds, alt):
    """AFC8b's lag: how far ``alt`` is behind the ramp at ``rate`` from
    ``alt0`` after ``seconds``, in seconds of the rate."""
    return (alt0 + rate / 60.0 * seconds - alt) / (rate / 60.0)


def vs_segment(f, rate, settle_s=15.0, hold_s=45.0, track=None):
    """The select to ``rate``: (the lag at the end, the mean's error after
    ``settle_s``, the worst error after it), the errors as a fraction.
    ``track``, a list, gets how far the pitch was from the guidance
    computer's command at each step after ``settle_s``."""
    alt0 = f.il.alt_ft
    f.set("VSSEL", rate)
    f.step(settle_s)
    rates = []
    for _ in range(int(hold_s / DT)):
        f.step()
        rates.append(f.il.vs_fpm)
        if track is not None:
            track.append(f.il.air.pitch - f.r("ILPCMD"))
    mean = sum(rates) / len(rates)
    lag = trails_by(alt0, rate, settle_s + hold_s, f.il.alt_ft)
    return lag, abs(mean - rate) / abs(rate), max(abs(r - rate) for r in rates) / abs(rate)


# Rows an airframe misses, with the reason. The c172's VS +500 missed by a
# hair (its worst sample 5.0% short) until ILBOUND1 gave the core's pitch
# slew its lead step: now 4.9% (test_the_c172s_climb_is_inside_the_yardstick_
# by_a_hair; doc/own_inner_loop.md, "As built (ILOOP3)").
KNOWN_MISSES = {}


@pytest.mark.parametrize("rate", [500, -500, -1000])
def test_vs_flies_the_rate_within_the_yardstick(flight, plane, rate, request):
    miss = KNOWN_MISSES.get((plane["name"], rate))
    if miss:
        request.applymarker(pytest.mark.xfail(reason=miss, strict=True))
    f = flight()
    f.engage()
    f.set("ALTSEL", 12000 if rate > 0 else 2000)
    lag, mean, worst = vs_segment(f, rate)
    frac = CLIMB_FRAC if rate > 0 else DESCENT_FRAC
    assert lag <= LAG_S, lag
    assert mean <= frac, mean
    assert worst <= frac, worst
    assert f.r("APENG") and f.r("ILENG")
    assert not f.r("APMISTRK")


@pytest.mark.parametrize("plane", ["c172"], indirect=True)
def test_the_c172s_climb_is_inside_the_yardstick_by_a_hair(flight):
    """VS +500 on the c172: the rate's worst sample after 15 s is 4.9% short,
    against the yardstick's 5%, while the core holds the guidance computer's
    pitch command within 0.1 deg. Before ILBOUND1 it was 5.0%, a miss: the
    core's pitch slew then slewed the guidance law's own lead step, which it
    now lets through (9.11 item 2). The rest of the shortfall is the guidance
    computer's: the c172 loses 20 kt in the minute, so the pitch the path
    needs ramps up, about 0.04 deg/s, and its integrator (``K_gi`` 0.3 /s,
    ATTLAW1) trails a ramp by its rate over the gain, about 0.13 deg of
    path. The margin is a tenth of a percent: a law change that costs it
    shows here first."""
    f = flight()
    f.engage()
    f.set("ALTSEL", 12000)
    track = []
    lag, mean, worst = vs_segment(f, 500, track=track)
    assert lag <= LAG_S and mean <= CLIMB_FRAC
    assert 0.045 < worst <= CLIMB_FRAC, worst
    assert max(abs(e) for e in track) < 0.1, max(abs(e) for e in track)


def test_a_descent_after_60_s_level_starts_and_raises_no_mistrack(flight):
    """THR0's failure: ArduPlane pitch-only never started this descent."""
    f = flight()
    f.engage()
    f.press("ALT")
    mistrack = []
    for _ in range(int(60 / DT)):
        f.step()
        mistrack.append(f.r("APMISTRK"))
    f.set("ALTSEL", 3000)
    f.set("VSSEL", -500)
    f.press("VS")
    f.until(lambda: f.r("APVERT") == "VS", 2.0, "VS taken")
    alt0, t, rates = f.il.alt_ft, 0.0, []
    while t < 60.0 - 1e-9:
        f.step()
        t += DT
        mistrack.append(f.r("APMISTRK"))
        if t >= 15.0:
            rates.append(f.il.vs_fpm)
    lag = trails_by(alt0, -500, t, f.il.alt_ft)
    assert lag <= LAG_S, lag
    assert max(abs(r + 500) for r in rates) <= DESCENT_FRAC * 500
    assert not any(mistrack)


@pytest.mark.parametrize("rate", [-1000, 1000, -500, 500])
def test_a_capture_overshoots_less_than_50_ft_with_no_rate_increase_at_alt(flight, rate):
    f = flight()
    f.engage()
    sel = round(f.il.alt_ft) + (500 if rate > 0 else -500)
    f.set("ALTSEL", sel)
    f.set("VSSEL", rate)
    f.until(lambda: f.r("APVERT") == "ALT", 180.0, "captured")
    at_switch = abs(f.il.vs_fpm)
    past, faster = 0.0, 0.0
    for _ in range(int(60 / DT)):
        f.step()
        past = max(past, (f.il.alt_ft - sel) * (1 if rate > 0 else -1))
        faster = max(faster, abs(f.il.vs_fpm) - at_switch)
    assert past <= CAPTURE_FT, past
    assert faster <= 10.0, faster
    assert abs(f.il.alt_ft - sel) < 20.0


def test_alt_holds_within_1_1_m_for_120_s(flight):
    f = flight()
    f.engage()
    f.press("ALT")
    f.step(5.0)
    ref = f.r("APALTREF")
    worst = 0.0
    for _ in range(int(120 / DT)):
        f.step()
        worst = max(worst, abs(f.il.alt_ft - ref))
    assert worst <= HOLD_FT, worst


@pytest.mark.parametrize("limit, turn", [(15, 90), (25, -90), (25, 180)])
def test_the_three_turns_hold_the_bank_with_no_overshoot_and_the_height(flight, limit, turn):
    f = flight(heading=0.0, config={"bank_max_deg": limit, "standard_rate_dps": 10.0})
    f.engage()
    f.press("ALT")
    f.step(5.0)
    alt0 = f.il.alt_ft
    bug = turn % 360
    f.set("HEADBUG", bug)
    f.press("HDG")
    banks, past, height, near, way = [], 0.0, 0.0, False, None
    for _ in range(int((abs(turn) / 3.0 + 60) / DT)):
        f.step()
        if way is None and abs(f.il.bank) > 5.0:
            way = 1 if f.il.bank > 0 else -1        # 180 deg may go either way
        err = (f.il.heading - bug + 180) % 360 - 180
        near = near or abs(err) < 10.0
        if near and way is not None:
            past = max(past, err * way)             # past the bug, the way it turned
        height = max(height, abs(f.il.alt_ft - alt0))
        if abs(f.r("ILRCMD")) >= limit - 0.05 and abs(f.il.bank) > 2:
            banks.append(abs(f.il.bank))
    steady = banks[int(5 / DT):]        # once rolled in
    assert steady, "never held the limit"
    assert max(abs(b - limit) for b in steady) <= BANK_DEG, (min(steady), max(steady))
    assert near and past <= 1.0, past   # no heading overshoot
    assert height <= 50.0, height


@pytest.mark.parametrize("way", [1, -1])
def test_engage_climbing_and_descending_moves_the_pitch_by_no_more_than_1_deg(flight, plane, way):
    vs = way * plane["engage_vs"]
    f = flight(vs=vs)
    p0, trend = f.il.air.pitch, f.il.air.q
    f.press("AP")
    moved = 0.0
    for i in range(int(2.0 / DT)):
        f.step()
        moved = max(moved, abs(f.il.air.pitch - (p0 + trend * (i + 1) * DT)))
    assert f.r("ILENG")
    assert moved <= 1.0, (vs, moved)


def test_the_pilot_holding_the_yoke_winds_nothing_up(flight):
    f = flight()
    f.engage()
    f.press("ALT")
    f.step(3.0)
    f.il.link.yoke = (0.08, 0.0)            # the pilot pulls, against the box
    f.step(10.0)
    assert abs(f.il.core.state.de_i) < 0.01
    f.il.link.yoke = (0.0, 0.0)             # and lets go
    p_trace = []
    for _ in range(int(10 / DT)):
        f.step()
        p_trace.append(f.il.air.pitch)
    assert f.r("ILENG")
    assert max(p_trace) - min(p_trace) < 4.0


def test_less_power_in_alt_holds_the_height_and_ilpeff_moves_nose_up(flight):
    f = flight()
    f.engage()
    f.press("ALT")
    f.step(10.0)
    ref, eff0 = f.r("APALTREF"), f.r("ILPEFF")
    f.il.air.power = 0.75
    worst = 0.0
    for _ in range(int(60 / DT)):
        f.step()
        worst = max(worst, abs(f.il.alt_ft - ref))
    assert worst <= 50.0, worst
    assert f.r("ILPEFF") > eff0 + 0.5


def test_lvl_from_26_deg_nose_down_misses_the_12_s_and_half_g_row_on_this_model(flight, plane):
    """The 2026-12-25 case, against section 11's row: level in about 12 s
    with no more than +0.5 g. On this model the core misses both, and this
    test holds what it does, not the row. The peak, about 1.57 g at 5 s, comes
    while the core is still in its recovery, its pitch loop catching up its
    own ramp (the command slews at 0.5 g / TAS; the measured load is never
    fed back). The time, about 15 s, is the guidance computer's: its command
    slews at 0.1 g once the core leaves the recovery, and that slew is
    ATTLAW2's (section 4; doc/flight_guidance.md 3.6.4)."""
    f = flight(tas=plane["lvl_tas"])
    f.il.trim_to(**plane["lvl"])            # nose 26 deg down
    f.write_sensors()
    assert f.il.air.pitch < -25.0
    most, most_at, t, level_at = 0.0, 0.0, 0.0, None
    f.press("LVL")
    while t < 30.0:
        f.step()
        t += DT
        if f.il.air.load > most:
            most, most_at = f.il.air.load, t
        if level_at is None and abs(f.il.vs_fpm) < 200.0:
            level_at = t
    assert f.r("APENG") and f.r("ILENG")
    assert level_at is not None and level_at < 20.0, level_at
    assert most <= 1.6, most
    assert most_at < 8.0, most_at           # in the core's recovery, not the 0.1 g slew
    assert abs(f.il.vs_fpm) < 200.0


def test_a_6_deg_pitch_bias_in_the_box_raises_ap_miscompare(flight):
    f = flight()
    f.engage()
    f.step(2.0)
    assert not f.r("APMISCMP")
    f.il.box.pitch_bias = 6.0
    seen = False
    for _ in range(int(3.0 / DT)):
        f.step()
        seen = seen or f.r("APMISCMP")
    assert seen


def test_a_frozen_static_disengages_with_air_data_lost(flight):
    f = flight()
    f.engage()
    f.press("ALT")
    f.step(3.0)
    link = f.il.link
    link.frozen = (f.il.air.alt_ind, f.il.air.vsi_fpm)
    f.set("ALTSEL", 3000)
    f.set("VSSEL", -1500)
    f.press("VS")
    worst = 0.0
    for _ in range(int(20 / DT)):
        f.step()
        worst = min(worst, f.il.air.pitch)
        if not f.r("ILENG"):
            break
    assert not f.r("ILENG")
    assert "Air data lost" in f.r("ILMSG")
    assert worst > -10.0
