"""APMON1's early caution (fix-gateway#815; doc/flight_guidance.md 7.2, 9.11
and 9.12): the airplane diverging from the mode's vertical target, said as
``AP MISTRACK`` on ``APMISTRK`` and ``APMSG`` while the autopilot stays on.

APMEAS1 (``doc/evidence/apmeas1/``) counted 9.11's wrong-law cases by AC
23-17C's method, from the pilot's recognition, and found the system said
nothing before the release out of ALT and in LVL, and ``AP MISTRACK`` only
at about 12 s in VS. Each of those cases is flown here on ATTSIM1's fitted
SR22 (``tests/sr22_model.py``) with the pitch law replaced by one asking
-10 deg, as ``doc/evidence/attbound1/residual.py`` does, and the caution
must come within ``WITHIN_S`` of the law going wrong. The nuisance cases are
priced the same way: turbulence, target changes, captures, an ALT press in
a climb or descent, power changes, the speed protection giving up height,
and healthy LVL recoveries.
"""

import math
import random

import pytest

from fixgw.plugins.guidance import monitor
from fixgw.plugins.guidance.monitor import Arrest, Diverge, Vertical
from tests.plugins.guidance.test_guidance import DT, Flight
from tests.plugins.guidance.test_speed import SpeedFlight
from tests.sr22_model import (DRAG_B, DRAG_C, IDLE_THRUST_A, TAS_PER_IAS, THROTTLE_FIT,
                              THRUST_A, SR22Fitted)
from tests.standin_inner_loop import G_MPS2, KT_TO_MPS, StandIn

WITHIN_S = 4.0          # APMON1's target: within 4 s of a -10 deg wrong law
WRONG_PITCH = -10.0
APPROACH_TAS = 95.0 * TAS_PER_IAS       # 95 KIAS on the model, as APMEAS1's stand-ins


def trim_power(tas, vs_fpm):
    """The throttle that holds ``tas`` on ``vs_fpm``, from the model's speed
    equation: ``doc/evidence/apmeas1/ac23_17c_loss.py``'s."""
    v = tas * KT_TO_MPS
    gamma = math.asin(vs_fpm * 0.3048 / 60.0 / v)
    n = math.cos(gamma)
    thrust = v * (DRAG_B * v * v + DRAG_C * n * n / (v * v) + G_MPS2 * math.sin(gamma))
    return (thrust - IDLE_THRUST_A) / (THRUST_A - IDLE_THRUST_A) * THROTTLE_FIT


def sr22(database, tas=145.0, power=None, standin=SR22Fitted, **kw):
    f = Flight(database, standin=standin, alt=8000.0, tas=tas, **kw)
    f.il.power = power
    return f


def diverging(f):
    return [m for m in f.gc.status["mistracks"]
            if "diverging" in m or "not reducing" in m]


def wrong(f, pitch=WRONG_PITCH):
    f.gc._pitch = lambda inp, want: pitch


def caution_after(f, limit_s):
    """Fly until AP MISTRACK: the time it took, the autopilot still on."""
    t = f.until(lambda: f.r("APMISTRK"), limit_s, "AP MISTRACK")
    assert f.r("APENG") is True, "a caution, not a release (7.2)"
    return t


def alt_hold(f):
    f.engage()
    f.press("ALT")
    f.step(10.0)
    assert f.r("APVERT") == "ALT"


def vs_toward_3000(f, rate):
    f.engage()
    f.set("ALTSEL", 3000)
    f.set("VSSEL", rate)
    f.step(30.0)
    assert f.r("APVERT") == "VS" and not f.r("APMISTRK")


# --------------------------------------------------------------------------
# APMEAS1's cases: the caution within WITHIN_S
# --------------------------------------------------------------------------
@pytest.mark.parametrize("tas, power", [(145.0, None), (APPROACH_TAS, "trim")],
                         ids=["cruise 145 KTAS", "approach 95 KIAS"])
def test_a_law_diving_out_of_alt_hold_is_cautioned_within_4_s(database, tas, power):
    f = sr22(database, tas, trim_power(tas, 0.0) if power else None)
    alt_hold(f)
    ref = f.r("APALTREF")
    wrong(f)
    t = caution_after(f, WITHIN_S)
    assert f.r("APMSG").startswith("ALT mistrack: diverging -"), f.r("APMSG")
    assert f.r("APMSG").endswith("check pitch")
    assert ref - f.il.alt_ft < 30.0, "said before 30 ft are lost"
    assert 2.0 < t, t


@pytest.mark.parametrize("rate, tas, power", [(-500, 145.0, None), (-1000, 145.0, None),
                                              (-500, APPROACH_TAS, "trim")],
                         ids=["VS -500 145 KTAS", "VS -1000 145 KTAS", "VS -500 95 KIAS"])
def test_a_law_diving_in_vs_is_cautioned_within_4_s(database, rate, tas, power):
    f = sr22(database, tas, trim_power(tas, rate) if power else None)
    vs_toward_3000(f, rate)
    wrong(f)
    caution_after(f, WITHIN_S)
    assert f.r("APMSG").startswith("VS mistrack: -"), f.r("APMSG")
    assert "diverging from %+d, check pitch" % rate in f.r("APMSG")


def lvl_from_attx1(database, pitch=None, standin=SR22Fitted):
    """LVL pressed at ATTX1's hand-over: -9.4 deg, -1,946 fpm, 95 KIAS."""
    f = Flight(database, standin=standin, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=-1946.0, pitch=-9.4, bank=1.8)
    f.write_sensors()
    if pitch is not None:
        wrong(f, pitch)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    return f


def test_a_law_diving_in_lvl_is_cautioned_4_s_into_the_recovery(database):
    f = lvl_from_attx1(database, WRONG_PITCH)
    t = caution_after(f, WITHIN_S + 0.3)
    assert t > WITHIN_S - 0.3, "not before a healthy recovery's own 4 s"
    assert f.r("APMSG") == "LVL mistrack: descent not reducing, check pitch"


def test_a_law_settled_into_a_steady_sink_is_cautioned_long_before_the_release(database):
    """The wrong law most critical for the rate row: -2 deg out of ALT at
    145 KTAS sinks at a steady 500 fpm, never growing fast enough for the
    first arm, and the altitude bound lets go after about 33 s. The second
    arm, a rate away that does not close for 3 s, says it first."""
    f = sr22(database)
    alt_hold(f)
    ref = f.r("APALTREF")
    wrong(f, -2.0)
    t = caution_after(f, 10.0)
    assert f.r("APMSG").startswith("ALT mistrack: diverging -")
    assert ref - f.il.alt_ft < 60.0, ref - f.il.alt_ft
    assert t > WITHIN_S, "the steady arm, not the first"


class Runaway(StandIn):
    """At target level, a provider whose own vertical law runs away: it
    flies -3,000 fpm whatever it is sent, and pitches for it."""

    runaway = False

    def _rate_wanted(self):
        return -3000.0 if self.runaway else super()._rate_wanted()


def test_a_providers_own_law_running_away_is_cautioned_at_target_level(database):
    f = Flight(database, standin=Runaway, alt=5000.0)
    f.engage()
    f.press("ALT")
    f.step(5.0)
    f.il.runaway = True
    t = caution_after(f, 3.0)
    assert f.r("APMSG").startswith("ALT mistrack: diverging -")
    assert t < 2.5, t


# --------------------------------------------------------------------------
# The rows, alone
# --------------------------------------------------------------------------
def feed(d, rate_of, seconds, pitch_of=lambda t: 0.0, sense=-1.0):
    """Diverge fed at 10 Hz: the first time it says diverging, or None."""
    for i in range(int(round(seconds / DT)) + 1):
        t = i * DT
        if d.check(rate_of(t), sense, pitch_of(t), t):
            return t
    return None


def test_a_rate_away_growing_is_diverging_after_0_7_s():
    t = feed(Diverge(), lambda t: 250.0 * t, 10.0)
    # Over 300 fpm at 1.2 s, and the window full; then 0.7 s.
    assert t == pytest.approx(1.9, abs=0.15)


@pytest.mark.parametrize("period, jitter", [(0.1, 0.02), (0.2, 0.05)], ids=["10 Hz", "5 Hz"])
def test_a_rate_away_growing_is_diverging_on_a_cycle_that_jitters(period, jitter):
    """The gateway's cycle is the wall clock's: a window whose oldest sample
    had to be a full second old never filled on X-Plane (run m1)."""
    rng = random.Random(3)
    d, t, said = Diverge(), 0.0, None
    while t < 10.0 and said is None:
        if d.check(250.0 * t, -1.0, 0.0, t):
            said = t
        t += period + rng.uniform(-jitter, jitter)
    assert said == pytest.approx(1.9, abs=period + jitter)


def test_a_rate_away_closing_is_never_diverging():
    assert feed(Diverge(), lambda t: max(0.0, 2000.0 - 200.0 * t), 15.0) is None


def test_a_steady_rate_away_is_diverging_after_3_s():
    assert feed(Diverge(), lambda t: 400.0, 10.0) == pytest.approx(
        monitor.DIVERGE_GROW_S + monitor.DIVERGE_STEADY_S, abs=0.15)


def test_a_pitch_fighting_the_divergence_holds_it_off():
    """Sinking away, the nose coming up 1 deg/s: a correct law in a gust."""
    assert feed(Diverge(), lambda t: 250.0 * t, 6.0, pitch_of=lambda t: 1.0 * t) is None
    # The same with the nose going down, or still: diverging.
    assert feed(Diverge(), lambda t: 250.0 * t, 6.0, pitch_of=lambda t: -1.0 * t) is not None
    assert feed(Diverge(), lambda t: 250.0 * t, 6.0, pitch_of=lambda t: 0.0) is not None


def test_the_pitch_gate_reads_the_way_away():
    """Climbing away the gate is the nose going down."""
    up = Diverge()
    assert feed(up, lambda t: 250.0 * t, 6.0, pitch_of=lambda t: -1.0 * t, sense=1.0) is None


def test_diverging_holds_until_the_rate_away_is_under_300_fpm():
    d = Diverge()
    t = feed(d, lambda t: 250.0 * t, 10.0)
    assert d.check(400.0, -1.0, 0.0, t + 0.1) is True, "held at a steady rate away"
    assert d.check(200.0, -1.0, 0.0, t + 0.2) is False


def test_the_vertical_row_reads_the_rate_away_from_the_target():
    hold = Vertical(None, 5000, 0.0)
    assert hold.sense(4990.0, 0.0) == -1.0 and hold.sense(5010.0, 0.0) == 1.0
    vs = Vertical(-500, None, 0.0)
    assert vs.sense(0.0, -900.0) == -1.0 and vs.sense(0.0, -100.0) == 1.0


def test_an_arrest_not_coming_is_said_once_4_s_into_the_pull():
    a = Arrest(-2000.0, 0.0)
    said = [t / 10.0 for t in range(60) if a.check(0.0, -2000.0 - 10.0 * t, t / 10.0)]
    assert said == [pytest.approx(monitor.ARREST_S)]
    assert a.active


def test_an_arrest_counts_from_the_worst_rate_and_waits_for_the_roll():
    a = Arrest(-2000.0, 0.0)
    # Banked 60 deg for the first 2 s: the pull has not started.
    for i in range(20):
        assert a.check(60.0, -2000.0 - 30.0 * i, i / 10.0) is None
    assert a.at is None
    # Level; the descent still grows for 1 s, then reduces 300 fpm a second.
    for i in range(20, 60):
        t = i / 10.0
        vs = -2600.0 - 30.0 * (i - 20) if i < 30 else -2900.0 + 30.0 * (i - 30)
        assert a.check(0.0, vs, t) is None
    assert a.arrested and not a.active


def test_a_dip_under_the_worst_that_comes_back_is_not_an_arrest():
    """AERO's review of fix-gateway#847: a gust dip 200 fpm under the worst
    latched the arrest, and the wrong law went on descending unsaid."""
    a = Arrest(-2000.0, 0.0)
    rates = [-2000.0 - 50.0 * i for i in range(10)] + [-2200.0] * 3 + [-2600.0 - 20.0 * i for i in range(47)]
    said = [i / 10.0 for i, vs in enumerate(rates) if a.check(0.0, vs, i / 10.0)]
    assert said == [pytest.approx(monitor.ARREST_S)]
    assert not a.arrested


def test_an_arrest_still_dipping_at_the_time_is_waited_for():
    """Reduced, but not yet held for 1 s, at 4 s: not said, and arrested
    once it holds."""
    a = Arrest(-2000.0, 0.0)
    rates = [-2400.0] * 35 + [-2100.0] * 20
    said = [i for i, vs in enumerate(rates) if a.check(0.0, vs, i / 10.0)]
    assert said == [] and a.arrested


def test_an_arrest_from_a_small_rate_is_not_judged():
    a = Arrest(-400.0, 0.0)
    assert all(a.check(0.0, -400.0, t / 10.0) is None for t in range(100))


def test_a_target_never_reached_is_the_window_rows_not_diverging(database):
    """VS +500 on an airplane that cannot climb: never established on the
    target, so it is the VS row's mistrack after 15 s, said once, and not
    called a divergence."""
    from tests.plugins.guidance.test_guidance import CannotClimb
    f = Flight(database, standin=CannotClimb)
    f.engage()
    f.set("VSSEL", 500)
    f.step(40.0)
    assert f.gc.status["mistracks"] == ["VS mistrack: +0 fpm, not +500"]
    w = Vertical(500, None, 0.0)
    assert all(w.check(5000.0, 0.0, t / 10.0, 0.0) in (None, ("off", "+0 fpm, not +500"))
               for t in range(400))
    assert not w.established


# --------------------------------------------------------------------------
# Nuisance: none of these may say it
# --------------------------------------------------------------------------
def dryden_w_gain(dt, T, n=50000):
    """The scale that gives ``Turbulent``'s discrete filter a unit standard
    deviation at this step and time constant, measured once."""
    key = (round(dt, 4), round(T, 2))
    if key not in _GAIN:
        rng, x1, x2, acc = random.Random(0), 0.0, 0.0, 0.0
        for i in range(n + 5000):
            x1, x2, y = _dryden_step(x1, x2, rng.gauss(0.0, 1.0), dt, T)
            if i >= 5000:
                acc += y * y
        _GAIN[key] = 1.0 / math.sqrt(acc / n)
    return _GAIN[key]


_GAIN = {}


def _dryden_step(x1, x2, noise, dt, T):
    """One step of ``(1 + sqrt3 T s) / (1 + T s)^2`` on white noise."""
    x1 += dt / T * (noise / math.sqrt(dt) - x1)
    old = x2
    x2 += dt / T * (x1 - x2)
    return x1, x2, x2 + math.sqrt(3.0) * T * (x2 - old) / dt


class Turbulent(SR22Fitted):
    """The fitted SR22 in a vertical gust: MIL-F-8785C's Dryden vertical
    spectrum, ``(1 + sqrt3 (L/V) s) / (1 + (L/V) s)^2``, at ``sigma`` m/s over
    the scale length ``scale_m`` (1,750 ft above 2,000 ft; the height at low
    altitude), seeded. AERO's review of fix-gateway#847: the first-order form
    under-prices the change over 1 s by about 20%, the band the divergence row
    reads, and invents slow drafts. ``draft`` adds a sustained vertical wind,
    m/s against the model's time."""

    sigma = 3.0
    scale_m = 533.0
    seed = 1
    draft = None

    def __init__(self, *a, **kw):
        self.rng = random.Random(self.seed)
        self.x1 = self.x2 = 0.0
        self.k = None
        super().__init__(*a, **kw)

    def step(self, dt):
        w = 0.0
        if self.sigma:
            T = self.scale_m / self.air.v
            if self.k is None:
                self.k = self.sigma * dryden_w_gain(dt, T)
            self.x1, self.x2, y = _dryden_step(self.x1, self.x2, self.rng.gauss(0.0, 1.0), dt, T)
            w = self.k * y
        if self.draft is not None:
            w += self.draft(self.t)
        self.air.gust = w
        super().step(dt)


def turbulent_flight(f, seconds):
    loads = []
    for _ in range(int(round(seconds / DT))):
        f.step()
        loads.append(abs(f.il.load - 1.0))
        assert f.r("APENG"), f.r("APMSG")
    return sorted(loads)[int(0.99 * len(loads))]


@pytest.mark.parametrize("mode", ["ALT", "VS -500"])
def test_moderate_turbulence_is_not_diverging(database, mode):
    """sigma 3 m/s over 533 m at 145 KTAS, MIL-F-8785C's vertical gust: about
    0.5 g at the 99th percentile. The rate row alone, without the pitch gate,
    trips here (doc/evidence/apmon1/sweep.md)."""
    f = sr22(database, standin=Turbulent)
    if mode == "ALT":
        alt_hold(f)
    else:
        f.engage()
        f.set("ALTSEL", 2000)
        f.set("VSSEL", -500)
        f.step(20.0)
    p99 = turbulent_flight(f, 300.0)
    assert p99 > 0.3, "the turbulence is moderate: %.2f g" % p99
    assert not diverging(f), diverging(f)


@pytest.mark.parametrize("tas, power", [(145.0, None), (APPROACH_TAS, "trim")],
                         ids=["145 KTAS", "95 KIAS"])
def test_vs_changes_are_not_diverging(database, tas, power):
    f = sr22(database, tas, trim_power(tas, -500) if power else None)
    f.engage()
    f.set("ALTSEL", 2000)
    f.set("VSSEL", -500)
    f.step(20.0)
    for rate in (-1500, -300, 0, -800):
        f.set("VSSEL", rate)
        f.step(25.0)
    assert not diverging(f), diverging(f)


@pytest.mark.parametrize("sel, rate", [(7000, -1000), (9000, 1000)])
def test_a_capture_into_alt_is_not_diverging(database, sel, rate):
    f = sr22(database)
    f.engage()
    f.set("ALTSEL", sel)
    f.set("VSSEL", rate)
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    f.step(20.0)
    assert not diverging(f), diverging(f)


@pytest.mark.parametrize("rate", [1500, -1500, -2000])
def test_alt_pressed_in_a_climb_or_descent_is_not_diverging(database, rate):
    """The airplane goes on away from the altitude at the press while the
    hold arrests it: a rate away that closes."""
    f = sr22(database)
    f.engage()
    f.set("ALTSEL", 12000 if rate > 0 else 3000)
    f.set("VSSEL", rate)
    f.step(20.0)
    f.press("ALT")
    f.step(40.0)
    assert not diverging(f), diverging(f)


@pytest.mark.parametrize("power", [1.0, 0.3])
def test_power_changes_in_alt_are_not_diverging(database, power):
    f = sr22(database, power=0.58)
    alt_hold(f)
    f.il.power = power
    f.step(60.0)
    assert not diverging(f), diverging(f)


def test_the_speed_protection_giving_up_height_is_not_diverging(database):
    """FGCSPD at idle in ALT: the protection flies its bound, not the mode's
    target, and the watch stands aside (7.2); then power back, and the
    climb back to the altitude is closing."""
    f = SpeedFlight(database, power=0.75)
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    f.il.power = 0.0
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the protection holding")
    f.step(60.0)
    f.il.power = 1.0
    f.until(lambda: f.gc.spd_hold is None, 300.0, "ALT again")
    f.step(30.0)
    assert not diverging(f), diverging(f)


@pytest.mark.parametrize("pitch, vs, bank", [(-9.4, -1946.0, 1.8), (-9.4, -1946.0, 60.0),
                                             (-15.0, -3000.0, 45.0), (12.0, 2000.0, 0.0),
                                             (-3.0, -700.0, 0.0)],
                         ids=["ATTX1", "ATTX1 at 60 deg", "-3000 at 45 deg", "+2000", "-700"])
def test_a_healthy_lvl_is_not_diverging(database, pitch, vs, bank):
    f = Flight(database, standin=SR22Fitted, alt=7984.0, tas=114.6)
    f.il.trim_to(vs_fpm=vs, pitch=pitch, bank=bank)
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.step(20.0)
    assert not diverging(f), diverging(f)


def one_minus_cosine(peak, ramp_s, start_s, hold_s):
    """A sustained vertical wind: up to ``peak`` m/s over ``ramp_s``, held
    ``hold_s``, and off over ``ramp_s``."""
    def w(t):
        x = t - start_s
        if x <= 0.0 or x >= 2.0 * ramp_s + hold_s:
            return 0.0
        if x < ramp_s:
            return peak * 0.5 * (1.0 - math.cos(math.pi * x / ramp_s))
        if x <= ramp_s + hold_s:
            return peak
        return peak * 0.5 * (1.0 + math.cos(math.pi * (x - ramp_s - hold_s) / ramp_s))
    return w


@pytest.mark.parametrize("tas", [145.0, APPROACH_TAS], ids=["145 KTAS", "95 KIAS"])
@pytest.mark.parametrize("mode", ["ALT", "VS -500"])
@pytest.mark.parametrize("ramp_s", [1.0, 4.0])
@pytest.mark.parametrize("peak", [5.0, -5.0, 8.0, -8.0])
def test_a_sustained_draft_is_not_diverging(database, peak, ramp_s, mode, tas):
    """AERO's review of fix-gateway#847: 1,000 and 1,600 fpm drafts, up and
    down, ramped in over 1 s and 4 s and held 30 s. A correct law fights
    them, and its pitch says so. (A window row may say an airplane that the
    draft keeps off its rate; that is a true mistrack.)"""
    class Draft(Turbulent):
        sigma = 0.0
    f = sr22(database, tas, trim_power(tas, 0.0 if mode == "ALT" else -500) if tas != 145.0 else None,
             standin=Draft)
    if mode == "ALT":
        alt_hold(f)
    else:
        f.engage()
        f.set("ALTSEL", 2000)
        f.set("VSSEL", -500)
        f.step(20.0)
    f.il.draft = one_minus_cosine(peak, ramp_s, f.il.t + 1.0, 30.0)
    f.step(2.0 * ramp_s + 40.0)
    assert f.r("APENG") is True, f.r("APMSG")
    assert not diverging(f), diverging(f)


def test_a_second_divergence_on_the_same_target_is_said_again(database):
    f = Flight(database, standin=Runaway, alt=5000.0)
    f.engage()
    f.press("ALT")
    f.step(5.0)
    f.il.runaway = True
    caution_after(f, 3.0)
    f.il.runaway = False
    f.until(lambda: not f.gc.active["vert"], 30.0, "the divergence over")
    f.step(5.0)
    f.il.runaway = True
    f.step(3.0)
    assert len([m for m in f.gc.status["mistracks"] if "diverging" in m]) == 2, f.gc.status["mistracks"]


def test_the_max_speed_protection_handing_back_to_vs_is_not_diverging(database, level):
    """AERO's review of fix-gateway#847: FGCSPD holding 150 kt in a VS -2,000
    descent, then the power back. The mode's target is judged again from a
    new watch, which is not established until the rate has come within 300
    fpm of it, so the hand-back cannot trip the steady arm."""
    f = SpeedFlight(database, power=0.95, tas=140.0, level=level)
    f.engage()
    f.set("ALTSEL", 1000)
    f.set("VSSEL", -2000)
    f.until(lambda: f.gc.spd_hold == "max", 120.0, "the protection holding")
    f.step(30.0)
    f.il.power = 0.0
    f.until(lambda: f.gc.spd_hold is None, 300.0, "VS again")
    f.step(40.0)
    assert not diverging(f), diverging(f)


ATTX1_SEEDS = range(1, 13)


@pytest.mark.parametrize("seed", ATTX1_SEEDS)
def test_a_law_diving_in_lvl_is_said_in_moderate_turbulence(database, seed):
    """AERO's review of fix-gateway#847, condition C1: in MIL-F-8785C's gust
    the first 200 fpm dip latched the arrest, and the -10 deg law went on
    unsaid. Each seed is now cautioned, or released by the system with its
    own warning, before nothing is said: 8 of these 12 at 4.0 s, two later
    (an up-draft eased the descent, which then grew back), and two released
    first (doc/evidence/apmon1/README.md)."""
    class Moderate(Turbulent):
        sigma, scale_m = 3.0, 533.0
    Moderate.seed = seed
    f = lvl_from_attx1(database, WRONG_PITCH, standin=Moderate)
    f.until(lambda: diverging(f) or not f.r("APENG"), 15.0, "caution or release")
    if diverging(f):
        assert f.r("APENG") is True, "the caution comes while engaged"


@pytest.mark.parametrize("seed", ATTX1_SEEDS)
def test_a_healthy_lvl_in_moderate_turbulence_is_not_cautioned(database, seed):
    class Moderate(Turbulent):
        sigma, scale_m = 3.0, 533.0
    Moderate.seed = seed
    f = lvl_from_attx1(database, standin=Moderate)
    f.step(15.0)
    assert not diverging(f), diverging(f)


def test_both_levels_fly_a_target_change_and_a_capture_quietly(flight_both):
    f = flight_both()
    f.engage()
    f.set("ALTSEL", 6000)
    f.set("VSSEL", 1500)
    f.step(5.0)
    f.set("VSSEL", 500)
    f.until(lambda: f.r("APVERT") == "ALT", 300.0, "captured")
    f.set("ALTSEL", 4000)
    f.set("VSSEL", -2000)
    f.press("VS")
    f.step(10.0)
    f.press("ALT")
    f.step(30.0)
    assert not diverging(f), diverging(f)


@pytest.fixture
def flight_both(database, level):
    def make(**kw):
        kw.setdefault("level", level)
        return Flight(database, **kw)
    return make
