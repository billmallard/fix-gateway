"""The guidance computer over an inner loop that offers ``ATT`` (ATTX1; Bill,
2026-12-26: the seam moves to pitch and bank; doc/flight_guidance.md
section 3.6).

Each test runs on two stand-ins that fly the pitch and bank they are sent,
as X-Plane's servos do (XPB-034), and do nothing with the targets but echo
them. So a mode test passes only if the guidance computer's own laws fly the
airplane where the mode says. ``AttitudeFlown`` has no angle of attack and
no speed. ``SR22Fitted`` (ATTSIM1) has both, fitted to X-Plane's SR22, at
the recordings' speed.
"""

import sys
import time

import pytest

from fixgw import inner_loop
from tests.plugins.guidance.test_guidance import Flight
from tests.sr22_model import SR22Fitted
from tests.standin_inner_loop import AttitudeFlown, StandIn


@pytest.fixture(params=[AttitudeFlown, SR22Fitted], ids=["flown", "sr22"])
def flight(database, request):
    def make(**kw):
        kw.setdefault("standin", request.param)
        if request.param is SR22Fitted:
            kw.setdefault("tas", 150.0)
        return Flight(database, **kw)
    return make


def att_lines(f):
    return [line for line in f.lines if line.split()[1:2] == ["ATT"]]


def test_att_goes_every_cycle_to_an_inner_loop_that_offers_it(flight):
    f = flight()
    f.engage()
    n = len(att_lines(f))
    f.step(2.0)
    assert 19 <= len(att_lines(f)) - n <= 21


def test_att_never_goes_to_an_inner_loop_that_does_not_offer_it(flight):
    f = flight(standin=StandIn)
    f.engage()
    f.step(2.0)
    assert att_lines(f) == []


def test_the_targets_still_go_and_the_mode_shown_is_the_mode_taken(flight):
    f = flight(vs=480.0)
    f.set("ALTSEL", 8500)
    f.engage()
    assert f.state() == (True, "ROL", "VS")
    assert f.il.lat.verb == "TRK" and f.il.vert.values == (500, 8500)
    assert f.r("APCAPS") == "AP,FD,LVL,HDG,NAV,VS,ALT,DISC"


def test_vs_flies_the_selected_rate_on_our_own_law(flight):
    f = flight()
    f.engage()
    f.set("VSSEL", -500)
    f.until(lambda: abs(f.il.vs_fpm + 500) < 50, 15.0, "-500 fpm")
    worst = 0.0
    for _ in range(300):
        f.step()
        worst = max(worst, abs(f.il.vs_fpm + 500))
    assert worst < 75
    assert f.state() == (True, "ROL", "VS")
    assert f.r("APMISTRK") is False


def test_a_climb_captures_altsel_and_holds_it(flight):
    f = flight(alt=5000.0)
    f.engage()
    f.set("ALTSEL", 5400)
    f.set("VSSEL", 500)
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    top = f.il.alt_ft
    for _ in range(300):
        f.step()
        top = max(top, f.il.alt_ft)
    assert top - 5400 < 40
    assert abs(f.il.alt_ft - 5400) < 30
    assert f.r("APALTREF") == 5400


def test_hdg_turns_to_the_bug_inside_the_bank_limit(flight):
    f = flight(heading=0.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG taken")
    most = 0.0

    def there():
        nonlocal most
        most = max(most, abs(f.il.bank))
        return abs(f.il.heading - 90.0) < 2.0 and abs(f.il.bank) < 2.0
    f.until(there, 90.0, "on the bug")
    assert most <= 25.5
    assert f.r("APMISTRK") is False


def test_alt_holds_the_altitude_at_the_press(flight):
    f = flight(alt=6200.0, vs=300.0)
    f.engage()
    f.step(3.0)
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT taken")
    ref = f.r("APALTREF")
    f.step(40.0)
    assert abs(f.il.alt_ft - ref) < 30


def test_the_bars_are_the_command_the_inner_loop_flies(flight):
    f = flight()
    f.engage()
    f.set("VSSEL", 400)
    f.step(5.0)
    line = att_lines(f)[-1].split()
    assert abs(f.r("FDPITCH") - float(line[2])) < 0.5
    assert abs(f.r("FDROLL") - float(line[3])) < 0.5


def test_no_command_lets_the_inner_loop_go_and_that_is_an_automatic_disconnect(flight, database):
    f = flight()
    f.engage()
    f.sensors = False               # the EFIS's sensors stop: no law, no ATT
    for key in ("ROLL", "PITCH", "TRACK", "ALT", "VS", "TAS"):
        database.get_raw_item(key).fail = True
    f.step(inner_loop.ATT_LOSS_S + 0.6)
    assert f.il.engaged is False
    assert f.r("APENG") is False
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Commands stopped"


def test_a_simulators_inner_loop_needs_no_independent_monitor(flight, database):
    """X-Plane is the airplane, the servos and the sensors: the inner loop's
    own plugin writes ROLL. A declared simulator is not refused for it."""
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.append("xplane")
    f.il.SIMULATOR = True
    f.engage()
    assert f.r("APENG") is True


def test_an_inner_loop_that_is_not_a_simulator_still_needs_one(flight, database):
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.append("xplane")
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Monitor not independent: ROLL from the inner loop"


# --------------------------------------------------------------------------
# On the fitted SR22 alone (ATTSIM1): the recordings, and ATTLAW1's cases
# --------------------------------------------------------------------------
# What X-Plane's SR22 flew under ATTX1, on this law (doc/evidence/attx1/,
# re-measured in doc/evidence/attsim1/compare.py): the rate on the altimeter,
# which is what the law reads, the pitch, and the IAS at the step's end.
ATTX1_DESCENT = dict(rate=-489, pitch=-2.70, ias_to=164.0)
ATTX1_CLIMB = dict(rate=485, pitch=0.76, ias_to=145.0)
FIT_RATE_FRAC = 0.03        # the model's rate within 3% of the recording's
FIT_PITCH_DEG = 0.4         # its pitch within this
FIT_IAS_KT = 8.0            # its IAS within this


@pytest.fixture
def sr22(database):
    def make(**kw):
        kw.setdefault("tas", 150.0)
        return Flight(database, standin=SR22Fitted, **kw)
    return make


def fly_vs(f, sel, rate):
    """VS at ``rate`` toward ``sel``, as ATTX1's script flew it: the rate
    held after 90% of it, less its first quarter, until the capture; the
    pitch over the same; the IAS when ALT is taken."""
    f.set("ALTSEL", sel)
    f.set("VSSEL", rate)
    f.press("VS")
    f.until(lambda: f.r("APVERT") == "VS", 3.0, "VS taken")
    f.until(lambda: f.il.air.vs_fpm / rate >= 0.9, 20.0, "90% of the rate")
    rates, pitch = [], []
    while not f.r("APALTCAP"):
        f.step()
        rates.append(f.il.vs_fpm)
        pitch.append(f.il.air.pitch)
        assert len(rates) < 2000, "no capture"
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    q = len(rates) // 4
    return dict(rate=sum(rates[q:]) / len(rates[q:]), pitch=sum(pitch[q:]) / len(pitch[q:]),
                ias_to=f.il.air.ias_kt)


def test_the_model_flies_attx1s_descent_and_climb_inside_the_fit(sr22):
    """The fit's bounds, flown closed loop on this law from ATTX1's start:
    ALT at 7,880 ft and 140 KIAS, VS -500 to 7,400, then VS +500 to 7,800."""
    f = sr22(alt=7880.0, tas=140.0 * 1.123)
    f.engage()
    f.press("ALT")
    f.step(1.0)
    for got, want in ((fly_vs(f, 7400, -500), ATTX1_DESCENT), (fly_vs(f, 7800, 500), ATTX1_CLIMB)):
        assert abs(got["rate"] - want["rate"]) <= FIT_RATE_FRAC * abs(want["rate"]), got
        assert abs(got["pitch"] - want["pitch"]) <= FIT_PITCH_DEG, got
        assert abs(got["ias_to"] - want["ias_to"]) <= FIT_IAS_KT, got


def test_vs_holds_the_selected_rate_within_5_percent_while_the_speed_changes(sr22):
    """ATTLAW1's first case. It holds on this law already: X-Plane's 12%
    short climb was the geometric rate, and the law reads the altimeter's
    (doc/evidence/attsim1/README.md)."""
    for rate, sel in ((500, 9000), (-500, 5000), (-1000, 3000)):
        f = sr22(alt=7000.0, tas=160.0)
        f.engage()
        f.set("ALTSEL", sel)
        f.set("VSSEL", rate)
        f.step(10.0)
        ias0, worst = f.il.air.ias_kt, 0.0
        for _ in range(600):
            f.step()
            worst = max(worst, abs(f.il.vs_fpm - rate))
        assert abs(f.il.air.ias_kt - ias0) > 5.0      # the speed did change
        assert worst <= 0.05 * abs(rate), (rate, worst)
        f.gc.close()
        f.il.close()


@pytest.mark.xfail(strict=True, reason="ATTLAW1 (fix-gateway#772): here +870 fpm, X-Plane "
                                       "+1,022")
def test_lvl_from_attx1s_hand_over_settles_without_passing_300_fpm_the_other_way(sr22):
    """ATTLAW1's second case, from ATTX1's hand-over: pitch -9.4 deg,
    -1,946 fpm, 95 KIAS, unguided. Strict: when ATTLAW1 passes it, the
    marker goes."""
    f = sr22(alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    f.press("LVL")
    most = 0.0
    for _ in range(400):
        f.step()
        most = max(most, f.il.air.vs_fpm)
    assert f.r("APENG") is True
    assert most < 300.0, most


@pytest.mark.xfail(strict=True, reason="ATTLAW1 (fix-gateway#772): here 26.5 deg on a 25 deg "
                                       "limit, X-Plane 26.7")
def test_the_bank_flown_stays_inside_the_limit(sr22):
    """ATTLAW1's fourth case: HDG through 60 deg at 150 kt TAS, the bank
    limit 25 deg."""
    f = sr22(heading=30.0, tas=170.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    most = 0.0
    for _ in range(400):
        f.step()
        most = max(most, abs(f.il.air.bank))
    assert most <= 25.0, most


def test_five_minutes_of_flight_take_under_five_seconds(sr22):
    """Faster than real time: the guidance computer and the model, 300 s of
    a climb, a capture and a turn. Not timed under a tracer (coverage)."""
    f = sr22(alt=7400.0)
    f.engage()
    f.set("ALTSEL", 7900)
    f.set("VSSEL", 500)
    f.set("HEADBUG", 120)
    f.press("HDG")
    t0 = time.perf_counter()
    f.step(300.0)
    took = time.perf_counter() - t0
    assert f.r("APVERT") == "ALT" and abs(f.il.alt_ft - 7900) < 30
    assert abs(f.il.heading - 120) < 2
    if sys.gettrace() is None:
        assert took < 5.0, took
