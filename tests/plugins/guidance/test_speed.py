"""The speed protection while coupled (FGCSPD, AER-8762; fix-gateway#623;
doc/flight_guidance.md section 9.7).

The stand-in is given a speed (``power``): a climb at too little power
slows, and at idle the speed holds only in a descent. The EFIS's air data is
written as an independent air data computer would, with the wind triangle's
wind computed from the sensed TAS, as compute's ``wind_triangle`` does, so a
planted blocked pitot reaches the wind too. A pitot blocked with the static
port clear (FHA ADS-1) reads high in a climb and low in a descent.
"""

import logging
import math

import pytest

from fixgw.plugins.guidance import laws, speed
from tests.plugins.guidance.test_guidance import Flight

KT = laws.KT_TO_MPS
RHO0 = 1.225

VS_KT, VNE_KT = 60.0, 160.0
VMIN = 1.3 * VS_KT              # 78 KIAS wings level
VMAX = VNE_KT - 10.0            # 150 KIAS
CONFIG = {"stall_vs_kias": VS_KT}


def static_pa(alt_ft):
    return 101325.0 * (1.0 - 2.25577e-5 * alt_ft * 0.3048) ** 5.25588


def blocked_pitot_ias(ias0_kt, alt0_ft, alt_ft):
    """The trapped total pressure less today's static."""
    v0 = ias0_kt * KT
    q = max(0.0, static_pa(alt0_ft) + 0.5 * RHO0 * v0 * v0 - static_pa(alt_ft))
    return math.sqrt(2.0 * q / RHO0) / KT


class SpeedFlight(Flight):
    """Flight with a speed, a wind along the heading (from ``wind_from``,
    true; no drift, so a track is still a heading), GS, the triangle's wind,
    and the planted faults: ``pitot`` (blocked at an IAS and altitude),
    ``aoa`` (fitted; ``aoa_bias`` a wrong vane)."""

    def __init__(self, database, power=0.75, wind_kt=0.0, gs=True, aoa=False,
                 vs=VS_KT, vs0=None, vne=VNE_KT, aoa_cal=True, config=None, **kw):
        self.wind_kt, self.gs_on, self.aoa_on = wind_kt, gs, aoa
        self.pitot = None
        self.ias_bias = 0.0             # a pitot reading this many kt low, constantly
        self.aoa_bias = 0.0
        self.triangle = True
        item = database.get_raw_item("IAS")
        if vs is not None:
            item.set_aux_value("Vs", vs)
        if vs0 is not None:
            item.set_aux_value("Vs0", vs0)
        if vne is not None:
            item.set_aux_value("Vne", vne)
        if aoa_cal:
            a = database.get_raw_item("AOA")
            a.set_aux_value("0g", 0.0)
            a.set_aux_value("Stall", 16.0)
        cfg = dict(CONFIG)
        cfg.update(config or {})
        super().__init__(database, config=cfg, **kw)
        self.il.power = power

    def sensed_ias(self):
        if self.pitot is None:
            return max(0.0, self.il.tas_kt - self.ias_bias)
        return blocked_pitot_ias(self.pitot[0], self.pitot[1], self.il.alt_ft)

    def write_sensors(self):
        self.ias = self.sensed_ias()
        super().write_sensors()
        w, il = self.db.write, self.il
        w("TAS", round(self.ias, 2))            # sea level: TAS is IAS
        gs = il.tas_kt - self.wind_kt           # a headwind along the heading
        if self.gs_on:
            w("GS", round(gs, 2))
        if self.triangle:
            # The triangle: ground vector less the SENSED air vector.
            w("WINDSPD", round(abs(self.ias - gs), 2))
            w("WINDDIR", round(il.heading % 360.0 if self.ias >= gs
                               else (il.heading + 180.0) % 360.0, 2))
        if self.aoa_on:
            # The AOA the true speed asks for: r = (Vs / V)^2 at 1 g.
            r = (VS_KT / max(il.tas_kt, 1.0)) ** 2
            w("AOA", round(16.0 * r + self.aoa_bias, 3))

    def block_pitot(self):
        self.pitot = (self.sensed_ias(), self.il.alt_ft)

    def apspd(self):
        return self.r("APSPD")


@pytest.fixture
def sflight(database, level):
    def make(**kw):
        kw.setdefault("level", level)
        return SpeedFlight(database, **kw)
    return make


def vert(f):
    return f.il.vert


# --------------------------------------------------------------------------
# The laws
# --------------------------------------------------------------------------
def test_the_limits():
    assert laws.min_speed(60.0, 1.3, 1.0) == pytest.approx(78.0)
    # A 30 deg bank: n 1.155, the limit up by sqrt(n), 7.5%.
    assert laws.min_speed(60.0, 1.3, laws.load_factor(30.0)) == pytest.approx(83.8, abs=0.1)
    assert laws.load_factor(80.0) == pytest.approx(2.0)     # n taken at 60 deg at most
    assert laws.max_speed(160.0) == 150.0


def test_the_speed_law_trades_height_for_speed():
    # Level at the limit, steady: nothing to change.
    assert laws.speed_rate(0.0, 78.0, 0.0, 78.0, 78.0) == pytest.approx(0.0)
    # 5 kt slow, steady: descend; V/g x 0.257 m/s^2 at 73 kt, about 190 fpm.
    rate = laws.speed_rate(0.0, 73.0, 0.0, 78.0, 73.0)
    assert -250 < rate < -150
    # At the limit but slowing 1 kt/s: about 410 fpm less than now.
    assert laws.speed_rate(500.0, 78.0, -1.0, 78.0, 78.0) == pytest.approx(86.0, abs=5.0)
    # 10 kt fast at the maximum, steady: climb (the computer caps a floor at level).
    assert laws.speed_rate(-1000.0, 160.0, 0.0, 150.0, 160.0) > -1000.0
    # Clamped.
    assert laws.speed_rate(0.0, 78.0, -10.0, 78.0, 78.0) == -laws.SPEED_VS_MAX_FPM


def test_the_second_sources():
    # A headwind of 20 kt: GS 90 is TAS 110.
    assert laws.air_from_ground(90.0, 0.0, 20.0, 0.0) == pytest.approx(110.0)
    assert laws.air_from_ground(130.0, 0.0, 20.0, 180.0) == pytest.approx(110.0)
    assert laws.air_from_ground(100.0, 90.0, 0.0, 0.0) == pytest.approx(100.0)
    # AOA: halfway to the stall AOA at 1 g is Vs sqrt(2).
    assert laws.aoa_speed(8.0, 0.0, 16.0, 60.0, 1.0) == pytest.approx(84.85, abs=0.01)
    assert laws.aoa_speed(1.0, 0.0, 16.0, 60.0, 1.0) is None        # too fast to say
    assert laws.aoa_speed(8.0, 16.0, 0.0, 60.0, 1.0) is None        # aux the wrong way round


def test_the_reference_wind_follows_slowly():
    ref = laws.wind_toward(None, 20.0, 0.0, 0.0, 0.1)
    assert ref == pytest.approx((20.0, 0.0))
    ref = laws.wind_toward(ref, 50.0, 0.0, 10.0, 0.1)    # 30 kt more, 10 s
    assert ref == pytest.approx((21.0, 0.0))
    assert laws.wind_of((0.0, 10.0)) == pytest.approx((10.0, 90.0))


def inputs(**kw):
    s = {"IAS": 110.0, "TAS": 110.0, "VS": 0.0, "GS": 110.0, "TRACKM": 0.0,
         "AOA": None, "AOA0G": None, "AOASTALL": None, "N": 1.0,
         "VSTALL": VS_KT, "VNE": VNE_KT}
    s.update(kw)
    return s


def test_the_verdict():
    p = speed.Speed()
    assert p.update(inputs(VSTALL=None, VNE=None), 0.0) is speed.OFF
    v = p.update(inputs(), 0.0)
    assert v.state == speed.MISCOMPARE and v.why == "no cross-check"    # no wind yet
    p.learn_wind(0.0, 0.0, 0.0)
    v = p.update(inputs(), 0.1)
    assert (v.state, v.vmin, v.vmax, v.ceiling, v.floor) == (speed.NORMAL, 78.0, 150.0, None, None)
    v = p.update(inputs(IAS=82.0, TAS=82.0, GS=82.0), 0.2)
    assert v.state == speed.LOW and v.ceiling is not None
    v = p.update(inputs(IAS=84.0, TAS=84.0, GS=84.0), 0.3)
    assert v.state == speed.LOW, "clears 2 kt past where it started"
    v = p.update(inputs(IAS=85.5, TAS=85.5, GS=85.5), 0.4)
    assert v.state == speed.NORMAL
    v = p.update(inputs(IAS=148.0, TAS=148.0, GS=148.0, VS=-1000.0), 0.5)
    assert v.state == speed.HIGH and v.floor <= 0.0
    assert p.update(inputs(IAS=None), 0.6).why == "no airspeed"


def test_every_source_must_say_the_speed_is_low():
    p = speed.Speed()
    p.learn_wind(0.0, 0.0, 0.0)
    # IAS 80, the ground says 92: 12 kt apart, inside the miscompare, and
    # the ground is not near the limit: nothing.
    for i in range(30):
        v = p.update(inputs(IAS=80.0, TAS=80.0, GS=92.0), 0.1 * i)
    assert v.state == speed.NORMAL and v.ceiling is None


def test_the_miscompare_holds_2_s_and_clears_after_10_s_together():
    p = speed.Speed()
    p.learn_wind(0.0, 0.0, 0.0)
    t = 0.0
    for _ in range(19):
        v = p.update(inputs(IAS=110.0, GS=90.0), t)
        t += 0.1
    assert v.state == speed.NORMAL, "1.9 s apart"
    for _ in range(2):
        v = p.update(inputs(IAS=110.0, GS=90.0), t)
        t += 0.1
    assert v.state == speed.MISCOMPARE and v.why == "airspeed miscompare"
    for _ in range(99):
        v = p.update(inputs(), t)
        t += 0.1
    assert v.state == speed.MISCOMPARE
    for _ in range(3):
        v = p.update(inputs(), t)
        t += 0.1
    assert v.state == speed.NORMAL


def test_aoa_is_a_second_source_on_its_own():
    p = speed.Speed()
    aoa = dict(GS=None, AOA0G=0.0, AOASTALL=16.0)
    # 80 KIAS at 1 g asks for r = (60/80)^2: AOA 9.0. It agrees.
    v = p.update(inputs(IAS=80.0, TAS=80.0, AOA=9.0, **aoa), 0.0)
    assert v.state == speed.LOW
    # The vane says 4.0 (120 kt): 50% apart, a miscompare in 2 s.
    for i in range(1, 25):
        v = p.update(inputs(IAS=80.0, TAS=80.0, AOA=4.0, **aoa), 0.1 * i)
    assert v.state == speed.MISCOMPARE


# --------------------------------------------------------------------------
# Closed loop on the stand-in
# --------------------------------------------------------------------------
def slow_through_the_limit(f):
    f.engage()
    f.set("VSSEL", 700)
    # Engaged in VS: the rate follows VSSEL (a press would cancel to the current rate).
    f.until(lambda: f.il.tas_kt < VMIN - 10, 120.0, "slowed through the limit")


def test_off_with_no_stall_speed_or_vne(sflight, caplog):
    f = sflight(config={"stall_vs_kias": None}, vs=None, vne=None, power=0.3)
    slow_through_the_limit(f)
    assert f.apspd() == 0
    assert vert(f).values[0] == 700, "nothing acted"
    assert f.gc.spd_off.startswith("Speed protection off: minimum speed off: no stall speed")
    assert "minimum speed off: no stall speed" in caplog.text
    assert "maximum speed off: no Vne" in caplog.text


def test_the_profiles_vs_alone_arms_the_minimum_speed(sflight, caplog):
    # STALLPROF1 (AER-8909): the owner's IAS.Vs, with no stall_vs_kias
    # beside it, is the stall speed. It was off until both were set.
    f = sflight(config={"stall_vs_kias": None}, power=0.55)
    climb_at_low_power(f)
    f.until(lambda: f.gc.spd_hold == "min", 180.0, "the protection holding")
    assert f.r("APMSG") == "Min speed: holding 78 kt"
    assert "minimum speed off" not in caplog.text


def test_the_shipped_defaults_alone_arm_neither_side(sflight, database, caplog):
    # default.ini as the gateway loads it, its copy beside the package's:
    # IAS.Vs 45, Vs0 40 and Vne 140 are no one's airplane, so no limit.
    ini = "{CONFIG}/init_data/default.ini"
    path = database.shipped_init_file(ini)
    database.load_init_file(path, shipped=database.shipped_init_file(ini))
    item = database.get_raw_item("IAS")
    assert (item.aux["Vs"], item.aux["Vs0"], item.aux["Vne"]) == (45.0, 40.0, 140.0)
    f = sflight(config={"stall_vs_kias": None}, vs=None, vne=None, power=0.3)
    slow_through_the_limit(f)
    assert f.gc.spd is speed.OFF
    assert f.apspd() == 0 and vert(f).values[0] == 700, "nothing acted"
    assert "minimum speed off: no stall speed" in caplog.text
    assert "maximum speed off: no Vne" in caplog.text


def test_the_owners_vs0_alone_never_sets_the_minimum(sflight, database, caplog):
    # Review on AER-8937, R1: with the shipped Vs, an owner's Vs0 42 alone
    # would set the minimum at 1.3 x the flapped stall. It needs a clean
    # stall speed; Vs0 only raises one.
    ini = "{CONFIG}/init_data/default.ini"
    database.load_init_file(database.shipped_init_file(ini),
                            shipped=database.shipped_init_file(ini))
    database.write("IAS.Vs0", 42.0)
    f = sflight(config={"stall_vs_kias": None}, vs=None, power=0.3)
    slow_through_the_limit(f)
    assert f.gc.spd.vmin is None and f.gc.spd.vmax == VMAX
    assert vert(f).values[0] == 700, "nothing acted"
    assert "minimum speed off: IAS.Vs0 alone is the flapped stall" in caplog.text


def test_vs0_raises_a_clean_stall_speed(sflight):
    # A stated 50 and the profile's Vs0 55, no profile Vs: the larger.
    f = sflight(config={"stall_vs_kias": 50.0}, vs=None, vs0=55.0)
    assert f.gc._stall_speed() == (55.0, None)


def test_the_owners_vs_under_the_shipped_vs0_is_bad_data(sflight, database, caplog):
    # Review on AER-8937, N2: the order check runs on the values as loaded,
    # the shipped ones too, so Vs 38 under the shipped Vs0 40 is off, and said.
    ini = "{CONFIG}/init_data/default.ini"
    database.load_init_file(database.shipped_init_file(ini),
                            shipped=database.shipped_init_file(ini))
    database.write("IAS.Vs", 38.0)
    f = sflight(config={"stall_vs_kias": None}, vs=None, power=0.3)
    slow_through_the_limit(f)
    assert f.gc.spd.vmin is None
    assert "minimum speed off: IAS.Vs0 40.0 above IAS.Vs 38.0" in caplog.text


def test_vs0_above_vs_turns_the_minimum_speed_off_and_says_so(sflight, caplog):
    f = sflight(config={"stall_vs_kias": None}, vs0=VS_KT + 5.0, power=0.3)
    slow_through_the_limit(f)
    assert f.gc.spd.vmin is None and f.gc.spd.vmax == VMAX, "only the minimum is off"
    assert vert(f).values[0] == 700, "nothing acted"
    assert "minimum speed off: IAS.Vs0 65.0 above IAS.Vs 60.0" in caplog.text
    assert "maximum speed off" not in caplog.text


def climb_at_low_power(f):
    f.engage()
    f.set("ALTSEL", 9000)
    f.set("VSSEL", 700)
    f.until(lambda: f.r("APVERT") == "VS" and vert(f).values[0] == 700, 3.0, "VS 700")


def test_vs_climb_at_too_little_power_holds_the_minimum_speed(sflight):
    f = sflight(power=0.55)                 # level at 82 kt
    climb_at_low_power(f)
    f.until(lambda: f.apspd() == speed.LOW, 120.0, "the caution")
    # Entered on the speed 2 s ahead: above the band, but slowing into it.
    assert VMIN + 5.0 < f.il.tas_kt < VMIN + 10.0
    assert f.gc.speed.ias_rate < -1.0
    f.until(lambda: f.gc.spd_hold == "min", 60.0, "the protection holding")
    assert f.r("APMSG") == "Min speed: holding 78 kt"
    worst = f.il.tas_kt
    for _ in range(1200):                   # two minutes
        f.step()
        worst = min(worst, f.il.tas_kt)
    assert worst > VMIN - 3.0, worst
    assert abs(f.il.tas_kt - VMIN) < 2.0
    assert f.state() == (True, "ROL", "VS"), "the mode shown does not change"
    assert f.apspd() == speed.LOW
    assert vert(f).verb == "VS" and vert(f).values[0] < 700
    assert not f.r("APMISTRK"), "the protection is not a mistrack"
    # Full power climbs about 600 fpm at 78 kt: still held there.
    f.il.power = 1.0
    f.step(60.0)
    assert 550 < vert(f).values[0] < 650 and abs(f.il.tas_kt - VMIN) < 1.0
    # A smaller rate selected: the mode's own target is flown again, and the
    # speed comes back above the caution.
    f.set("VSSEL", 400)
    f.until(lambda: vert(f).values == (400, 9000), 30.0, "VS 400")
    f.until(lambda: f.apspd() == speed.NORMAL, 120.0, "the caution clears")
    assert f.gc.spd_hold is None


@pytest.mark.parametrize("mode", ["ALT", "LVL"])
def test_alt_and_lvl_at_idle_give_up_altitude_to_hold_the_minimum_speed(sflight, mode):
    f = sflight(power=0.75)
    if mode == "ALT":
        f.engage()
        f.press("ALT")
        f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    else:
        f.engage("LVL")
        f.until(lambda: f.gc.lvl_alt, 30.0, "LVL holding")
    held = f.gc.altref
    f.il.power = 0.0                        # the engine stops
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the protection holding")
    start = f.il.alt_ft
    worst = f.il.tas_kt
    for _ in range(1200):
        f.step()
        worst = min(worst, f.il.tas_kt)
    assert worst > VMIN - 3.0, worst
    assert abs(f.il.tas_kt - VMIN) < 2.0
    assert f.il.alt_ft < start - 800, "it glides"
    assert -900 < f.il.vs_fpm < -400
    assert f.r("APVERT") == mode and f.gc.altref == held
    assert "Min speed: holding 78 kt" in f.gc.status["speed"]
    # Power back: the mode climbs back toward the altitude it held.
    f.il.power = 1.0
    f.until(lambda: f.gc.spd_hold is None and vert(f).verb == "ALT", 300.0, "ALT again")
    assert vert(f).values[0] == held


def test_a_descent_at_cruise_power_is_held_off_the_maximum_speed(sflight):
    f = sflight(power=0.95, tas=140.0)      # level at 142 kt
    f.engage()
    f.set("ALTSEL", 1000)
    f.set("VSSEL", -2000)
    f.until(lambda: f.gc.spd_hold == "max", 120.0, "the protection holding")
    assert f.r("APMSG") == "Max speed: holding 150 kt"
    best = 0.0
    for _ in range(600):
        f.step()
        best = max(best, f.il.tas_kt)
    assert best < VMAX + 3.0, best
    assert f.il.vs_fpm > -2000 + 300, "the descent is slowed"
    assert f.apspd() == speed.HIGH


def test_the_over_speed_protection_never_climbs(sflight):
    # Level at 158 kt in ALT hold: the caution only, the altitude held.
    f = sflight(power=1.0, tas=155.0, config={"stall_vs_kias": VS_KT})
    f.il.LEVEL_KT = 158.0
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    f.step(60.0)
    assert f.apspd() == speed.HIGH
    assert vert(f).verb == "ALT"
    assert abs(f.il.vs_fpm) < 50


def test_a_capture_at_too_little_power_is_bounded_too(sflight):
    # Level at 105 kt: VS 1500 slows to the minimum within 200 ft, where the
    # power holds about 220 fpm, so the capture starts with the bound on.
    f = sflight(power=0.7, tas=100.0)
    f.engage()
    f.set("ALTSEL", 5600)
    f.set("VSSEL", 1500)
    f.until(lambda: f.gc.capturing and f.gc.spd_hold == "min", 300.0,
            "the protection holding in the capture")
    assert f.r("APALTCAP") is True and f.r("APVERT") == "VS"
    f.until(lambda: f.r("APVERT") == "ALT", 300.0, "captured")
    assert f.r("APALTREF") == 5600
    assert f.il.tas_kt > VMIN - 3.0


# --------------------------------------------------------------------------
# The blocked pitot (FHA ADS-1, review F7)
# --------------------------------------------------------------------------
def descend_with_a_blocked_pitot(f):
    f.engage()
    f.set("ALTSEL", 1000)
    f.set("VSSEL", -1000)
    f.until(lambda: vert(f).values[0] == -1000, 3.0, "VS -1000")
    f.step(5.0)
    f.block_pitot()
    seen = {"hold": False, "low": False, "vs": []}
    for _ in range(600):
        f.step()
        seen["hold"] |= f.gc.spd_hold is not None
        seen["low"] |= f.apspd() == speed.LOW
        seen["vs"].append(f.il.vs_fpm)
    return seen


def held_within(seen, want, frac):
    """The vertical speed flown, every cycle, within ``frac`` of ``want``."""
    worst = max(seen["vs"], key=lambda v: abs(v - want))
    return abs(worst - want) <= frac * abs(want), worst


def test_a_blocked_pitot_in_a_descent_is_caught_not_acted_on(sflight, level, caplog):
    # Cruise power, 85 kt true, descending: the blocked pitot reads lower at
    # each foot, through the minimum speed within about 30 ft.
    f = sflight(power=0.5, tas=85.0, wind_kt=15.0)
    with caplog.at_level(logging.WARNING):
        seen = descend_with_a_blocked_pitot(f)
    # At attitude level the law's gain is TAS. While the cross-check reads
    # miscompare it is the ground vector's, not the pitot's (TASGAIN1): on
    # the pitot's own TAS, falling to 0, it flew 2,500 fpm for the 1,000
    # selected and the provider's rate bound let go.
    ok, worst = held_within(seen, -1000, 0.2)
    assert ok, "flew %.0f fpm for -1000" % worst
    assert f.r("APENG") is True
    assert f.ias < VMIN - 20, "the pitot reads well under the minimum"
    assert f.il.tas_kt > VMIN, "the airplane is not slow"
    assert not seen["hold"], "the protection must never pitch down on the pitot alone"
    assert not seen["low"]
    assert f.apspd() == speed.MISCOMPARE
    assert f.gc.status["speed"] == ["Speed protection off: airspeed miscompare"]
    assert vert(f).values[0] == -1000


def test_a_blocked_pitot_in_a_climb_is_caught_too(sflight):
    # It reads high in the climb: the over-speed side must not act either.
    f = sflight(power=0.9, tas=140.0, vne=165.0)        # VMAX 155
    f.engage()
    f.set("ALTSEL", 9000)
    f.set("VSSEL", 800)
    f.until(lambda: vert(f).values[0] == 800, 3.0, "VS 800")
    f.block_pitot()
    held = False
    for _ in range(900):
        f.step()
        held |= f.gc.spd_hold is not None
    assert f.ias > VMAX + 10
    assert not held
    assert f.apspd() == speed.MISCOMPARE
    assert vert(f).values[0] == 800


def test_mutant_ias_alone_would_pitch_down_on_the_blocked_pitot(sflight, monkeypatch):
    # The cross-check removed (every source said to agree with IAS): the
    # same case pitches the airplane down. The test above can fail.
    monkeypatch.setattr(speed.Speed, "_cross_check",
                        lambda self, s: {"ground": (s["IAS"], False)})
    f = sflight(power=0.5, tas=85.0, wind_kt=15.0)
    seen = descend_with_a_blocked_pitot(f)
    assert seen["hold"]


def test_mutant_a_live_wind_absorbs_the_pitot_and_the_check_agrees(sflight, monkeypatch):
    # The reference wind made the live wind: the triangle's wind takes up the
    # pitot's error, the ground agrees with it, and the protection acts.
    monkeypatch.setattr(speed, "WIND_SLEW_KTS", 1000.0)
    f = sflight(power=0.5, tas=85.0, wind_kt=15.0)
    seen = descend_with_a_blocked_pitot(f)
    assert seen["hold"]


@pytest.mark.parametrize("level", ["attitude"])
def test_mutant_the_pitots_own_tas_as_the_gain_dives(sflight, monkeypatch, caplog):
    # TASGAIN1 removed: the law takes the blocked pitot's TAS as its gain,
    # dives and is let go. The test above can fail.
    monkeypatch.setattr(speed.Speed, "law_tas", lambda self, tas: tas)
    f = sflight(power=0.5, tas=85.0, wind_kt=15.0)
    with caplog.at_level(logging.WARNING):
        seen = descend_with_a_blocked_pitot(f)
    ok, worst = held_within(seen, -1000, 0.2)
    assert not ok and worst < -2000, worst
    assert "autopilot disconnected: Rate far from target" in caplog.text


def test_with_no_ground_vector_the_gain_is_the_last_agreed_tas(sflight):
    # AOA the only second source: the blocked pitot is caught on it, and the
    # law's gain is the last TAS AOA agreed with, so the rate still holds.
    f = sflight(power=0.5, tas=85.0, gs=False, aoa=True)
    f.triangle = False
    seen = descend_with_a_blocked_pitot(f)
    assert f.apspd() == speed.MISCOMPARE
    assert f.gc.speed.tas_ground is None
    assert f.gc.speed.law_tas(f.ias) == f.gc.speed.tas_agreed
    assert abs(f.gc.speed.tas_agreed - 85.0) < 25.0
    ok, worst = held_within(seen, -1000, 0.2)
    assert ok, "flew %.0f fpm for -1000" % worst
    assert not seen["hold"]


def test_the_gain_is_the_pitots_while_the_check_agrees():
    s = speed.Speed()
    s.tas_ground, s.tas_agreed = 120.0, 90.0
    assert s.law_tas(100.0) == 100.0
    s.miscompare = True
    assert s.law_tas(100.0) == 120.0
    s.tas_ground = None
    assert s.law_tas(100.0) == 90.0
    assert s.law_tas(None) is None


def test_a_constant_pitot_error_stays_caught(sflight, level):
    # A pitot reading 40 kt low and staying there (an obstruction or a leak),
    # VS 0 at 6,000 ft. The triangle's wind carries the error: a reference
    # that kept following it walked onto the pitot in about 4 min, cleared
    # the miscompare, and the minimum-speed ceiling flew the airplane down
    # 3,570 ft in 15 min (Safety and Compliance on #845). Held while apart or
    # in miscompare, it never clears. The error comes in at 2 kt/s: a step
    # enters LOW for a moment on the speed's lead first (FGCSPD).
    f = sflight(power=0.6, tas=110.0, wind_kt=15.0, alt=6000.0)
    f.engage()
    f.set("ALTSEL", 1000)
    f.set("VSSEL", 0)
    f.step(10.0)
    while f.ias_bias < 40.0:
        f.ias_bias = min(40.0, f.ias_bias + 0.2)
        f.step()
    f.until(lambda: f.apspd() == speed.MISCOMPARE, 5.0, "caught")
    low = held = False
    alt_off = 0.0
    for _ in range(9000):           # 15 min
        f.step()
        assert f.apspd() == speed.MISCOMPARE, "cleared at %.0f s" % f.il.t
        low |= f.apspd() == speed.LOW
        held |= f.gc.spd_hold is not None
        alt_off = max(alt_off, abs(f.il.alt_ft - 6000.0))
    assert not low and not held
    assert alt_off < 50.0, alt_off
    assert abs(f.gc.speed.tas_ground - f.il.tas_kt) < 2.0
    assert f.r("APENG") is True


def test_with_no_second_source_it_does_nothing_and_says_so(sflight):
    f = sflight(power=0.3, gs=False)
    f.triangle = False
    f.engage()
    f.set("VSSEL", 700)
    f.until(lambda: f.il.tas_kt < VMIN - 5, 120.0, "slowed through the limit")
    assert f.apspd() == speed.MISCOMPARE
    assert f.gc.status["speed"] == ["Speed protection off: no cross-check"]
    assert vert(f).values[0] == 700


def test_aoa_alone_is_enough_and_a_bad_vane_is_caught(sflight):
    f = sflight(power=0.0, gs=False, aoa=True)
    f.triangle = False
    f.engage()
    f.press("ALT")
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "held on IAS and AOA")
    f.step(60.0)
    assert abs(f.il.tas_kt - VMIN) < 2.0
    f.aoa_bias = -6.0                       # the vane reads low: fast
    f.step(5.0)
    assert f.apspd() == speed.MISCOMPARE and f.gc.spd_hold is None


def test_a_shipped_aoa_calibration_is_no_second_source(sflight, database, caplog):
    # AER-8909, sp2 on the Beelink: default.ini's AOA.0g -1 and Stall 15.5
    # are no one's airplane. With the profile's Vs they made the AOA check
    # run, 15% off at cruise, and the protection stood in miscompare.
    ini = "{CONFIG}/init_data/default.ini"
    database.load_init_file(database.shipped_init_file(ini),
                            shipped=database.shipped_init_file(ini))
    item = database.get_raw_item("AOA")
    assert (item.aux["0g"], item.aux["Stall"]) == (-1.0, 15.5)
    f = sflight(power=0.75, gs=False, aoa=True, aoa_cal=False)
    f.triangle = False
    f.engage()
    f.step(5.0)
    assert "AOA" not in f.gc.speed.estimates
    assert f.apspd() == speed.MISCOMPARE
    assert f.gc.spd.why == "no cross-check"
    assert "AOA cross-check off: no AOA.0g and Stall of this airplane's" in caplog.text


def test_the_owners_aoa_calibration_is_a_second_source(sflight, database):
    ini = "{CONFIG}/init_data/default.ini"
    database.load_init_file(database.shipped_init_file(ini),
                            shipped=database.shipped_init_file(ini))
    f = sflight(power=0.75, gs=False, aoa=True)      # 0g 0, Stall 16: written
    f.triangle = False
    f.engage()
    f.step(5.0)
    assert "AOA" in f.gc.speed.estimates


def test_a_fast_deceleration_is_met_before_the_band_and_sent_at_once(sflight):
    # Idle from 110 kt in ALT: the band is entered on the trend, and the
    # bound reaches the inner loop on the cycle it starts, not at the next
    # 2 Hz send.
    f = sflight(power=0.75)
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT")
    f.il.power = 0.0
    f.il.SPEED_GAIN = 0.2               # a draggy airplane: about 4 kt/s
    f.until(lambda: f.gc.spd_hold == "min", 60.0, "the protection holding")
    assert f.il.tas_kt > VMIN + 5.0, "met before the speed reached the band"
    f.step()
    assert vert(f).verb == "VS", "the bound sent the cycle it started"
