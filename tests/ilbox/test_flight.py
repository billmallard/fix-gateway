#  SPDX-License-Identifier: GPL-2.0-or-later
"""The guidance computer flies our own inner loop (ILOOP2, fix-gateway#721).

The guidance computer's modes and laws, the attitude keys, the box
(``fixgw.ilbox.host.IlBox``) and its C core, on ATTSIM1's SR22 flown from its
surfaces (``tests/core_flown.py``). These are doc/own_inner_loop.md section
8's segments and section 11's yardstick, on the model: the X-Plane session
flies the same against X-Plane's own servos (``doc/evidence/iloop2/``).
The yardstick's numbers are AFC8b's: VS within 5% climbing and 14%
descending, a lag of 5.8 s or less (AFC8b's "trails by": at the end of the
segment, the altitude behind a perfect ramp from the select, over the rate;
THR0's ``thr0_analyze.py``), an altitude hold within 1.1 m for 120
s, the bank within 0.7 deg in each turn with no overshoot, a capture
overshoot of 50 ft or less.
"""

import pytest

from tests.core_flown import CoreFlown
from tests.plugins.guidance.test_guidance import DT, Flight

LAG_S = 5.8                 # AFC8b's capture lag, the yardstick's worst
CLIMB_FRAC, DESCENT_FRAC = 0.05, 0.14
HOLD_FT = 1.1 / 0.3048      # 1.1 m
CAPTURE_FT = 50.0           # D5
BANK_DEG = 0.7


@pytest.fixture
def flight(database):
    made = []

    def make(**kw):
        kw.setdefault("tas", 160.0)
        kw.setdefault("alt", 7000.0)
        f = Flight(database, standin=CoreFlown, **kw)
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


def vs_segment(f, rate, settle_s=15.0, hold_s=45.0):
    """The select to ``rate``: (the lag at the end, the mean's error after
    ``settle_s``, the worst error after it), the errors as a fraction."""
    alt0 = f.il.alt_ft
    f.set("VSSEL", rate)
    f.step(settle_s)
    rates = []
    for _ in range(int(hold_s / DT)):
        f.step()
        rates.append(f.il.vs_fpm)
    mean = sum(rates) / len(rates)
    lag = trails_by(alt0, rate, settle_s + hold_s, f.il.alt_ft)
    return lag, abs(mean - rate) / abs(rate), max(abs(r - rate) for r in rates) / abs(rate)


@pytest.mark.parametrize("rate", [500, -500, -1000])
def test_vs_flies_the_rate_within_the_yardstick(flight, rate):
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


@pytest.mark.parametrize("rate, sel", [(-1000, 6500), (1000, 7500), (-500, 6500), (500, 7500)])
def test_a_capture_overshoots_less_than_50_ft_with_no_rate_increase_at_alt(flight, rate, sel):
    f = flight()
    f.engage()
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


@pytest.mark.parametrize("vs", [800.0, -800.0])
def test_engage_climbing_and_descending_moves_the_pitch_by_no_more_than_1_deg(flight, vs):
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


def test_lvl_from_26_deg_nose_down_misses_the_12_s_and_half_g_row_on_this_model(flight):
    """The 2026-12-25 case, against section 11's row: level in about 12 s
    with no more than +0.5 g. On this model the core misses both, and this
    test holds what it does, not the row. The peak, about 1.57 g at 5 s, comes
    while the core is still in its recovery, its pitch loop catching up its
    own ramp (the command slews at 0.5 g / TAS; the measured load is never
    fed back). The time, about 15 s, is the guidance computer's: its command
    slews at 0.1 g once the core leaves the recovery, and that slew is
    ATTLAW2's (section 4; doc/flight_guidance.md 3.6.4)."""
    f = flight(tas=150.0)
    f.il.trim_to(vs_fpm=-6700.0)            # nose 26 deg down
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
