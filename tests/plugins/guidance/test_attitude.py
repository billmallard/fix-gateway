"""The guidance computer over an inner loop that offers ``ATT`` (ATTX1; Bill,
2026-12-26: the seam moves to pitch and bank; doc/flight_guidance.md
section 3.6).

The stand-in here flies the pitch and bank it is sent, with a lag, as
X-Plane's servos do (XPB-034), and does nothing with the targets but echo
them. So a mode test passes only if the guidance computer's own laws fly the
airplane where the mode says.
"""

import collections
import math

import pytest

from fixgw import inner_loop
from tests.plugins.guidance.test_guidance import Flight
from tests.standin_inner_loop import FT_TO_M, G_MPS2, KT_TO_MPS, StandIn


class AttitudeFlown(StandIn):
    """Flies ``ATT``. Its flight path is its pitch: no angle of attack."""

    CAPS = ("HDG", "TRK", "ALT", "VS", "ATT")
    hand = True             # the sensors read its pitch engaged or not
    TAU = 1.2               # s, the attitude's lag behind the command

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.att = self.att_at = None
        self.att_cmd = (0.0, 0.0)

    def _act(self, request):
        if getattr(request, "verb", None) == "ATT":
            if self.engaged:
                self.att, self.att_at = request.target.values, self.t
            return
        super()._act(request)
        if getattr(request, "verb", None) in ("ENG", "DISENG"):
            self.att = self.att_at = None

    def step(self, dt):
        if self.engaged and self.att_at is not None \
                and self.t - self.att_at > inner_loop.ATT_LOSS_S:
            self.takeover("Commands stopped")
        super().step(dt)

    def _fly(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        pitch, bank = self.att if self.att is not None else (self.pitch_cmd, self.bank)
        self.att_cmd = (pitch, bank)
        k = min(1.0, dt / self.TAU)
        self.bank += (bank - self.bank) * k
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        self.pitch_cmd += (pitch - self.pitch_cmd) * k      # the model's pitch
        self.vs_fpm = v * math.tan(math.radians(self.pitch_cmd)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt

    def publish(self):
        super().publish()
        if self.enabled and self.engaged:
            self.parent.db_write("ILPITCH", round(self.att_cmd[0], 2))
            self.parent.db_write("ILROLL", round(self.att_cmd[1], 2))


class Airframe(AttitudeFlown):
    """``ATT`` flown as X-Plane's SR22 flew ATTX1 (doc/evidence/attx1/), the
    throttle fixed (ATTLAW1, fix-gateway#772). What the plain stand-in
    leaves out, and the laws must cope with:

    - **The servos.** The pitch follows the command late and with a lag,
      at no more than X-Plane's pitch rate (ATTX1's LVL: nothing for half a
      second, then 4.2 deg/s), and holds a little below it, as ATTX1's
      0.2 deg average. The bank holds 7% past
      the command: 26.8 deg on 25 in ATTX1, 0.7 to 1.1 past 15 in XPB-034.
    - **The wing.** The flight path is the pitch less the angle of attack,
      and the angle of attack the load factor needs: more as the speed
      falls, and more in a pull: about 10 deg a g at 105 KTAS in ATTX1's
      LVL, and 0.04 deg a knot in its climb. So the path lags the pitch,
      and holding a rate while the speed changes takes a pitch that keeps
      moving.
    - **The sensors.** ``VS`` is its vertical speed indicator, which lags
      the airplane by ``VSI_LAG`` (X-Plane's ``vh_ind_fpm`` by about a
      second in ATTLAW1's first flight), and ``VPATH`` its flight path, as
      an inertial source writes it (``AirFlight``).
    - **The energy.** At a fixed throttle the speed seeks ``LEVEL_KT`` less
      what the climb takes, as the stand-in's ``power``: a climb slows it, a
      descent speeds it up, as ATTX1's did (0.4 kt/s at +440 fpm, 0.5 at
      -520).

    It declares what X-Plane's inner loop declares: its capture lag and how
    far past a bank it flies (``fixgw.plugins.xplane.inner``)."""

    DELAY = 0.4             # s before the pitch answers a command
    TAU = 1.0               # s, the pitch's lag behind the command
    PITCH_RATE = 4.0        # deg/s at most
    PITCH_DROOP = 0.25      # deg below the command, held
    BANK_TAU = 0.8          # s
    BANK_PAST = 0.07        # the bank held past the command, a fraction of it
    ALPHA_G = 10.0          # deg of angle of attack per g at 110 KTAS
    ALPHA_0 = -9.0          # deg, the pitch less the path at no lift
    LEVEL_KT = 180.0        # the fixed throttle's level speed, KTAS
    SPEED_GAIN = 0.01       # 1/s toward it
    CAPTURE_LAG_S = 3.0
    BANK_OVERSHOOT = 0.1
    N0 = 1.0                # the load factor it starts at
    VSI_LAG = 1.1           # s, the vertical speed indicator behind the airplane

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.gamma = None       # set from vs_fpm, which a test may set, at the first step
        self.vsi = None         # the indicator's vertical speed
        self.sent = collections.deque()     # (t, pitch) on its way to the servos

    def _alpha_g(self):
        return self.ALPHA_G * (110.0 / max(self.tas_kt, 30.0)) ** 2

    def step(self, dt):
        if self.gamma is None:
            v = max(self.tas_kt * KT_TO_MPS, 1.0)
            self.gamma = math.degrees(math.asin(self.vs_fpm * FT_TO_M / 60.0 / v))
            self.pitch_now = self.pitch_cmd = self.gamma + self.ALPHA_0 + self.N0 * self._alpha_g()
        super().step(dt)
        if not self.engaged:
            self._air(dt)       # hand off: it flies on as it was

    def _fly(self, dt):
        pitch, bank = self.att if self.att is not None else (self.pitch_now, self.bank)
        self.att_cmd = (pitch, bank)
        self.bank += (bank * (1.0 + self.BANK_PAST) - self.bank) * min(1.0, dt / self.BANK_TAU)
        self.sent.append((self.t, pitch))
        while len(self.sent) > 1 and self.t - self.sent[1][0] >= self.DELAY:
            self.sent.popleft()
        want = self.sent[0][1] - self.PITCH_DROOP
        q = (want - self.pitch_now) / self.TAU
        self.pitch_now += max(-self.PITCH_RATE, min(self.PITCH_RATE, q)) * dt
        self._air(dt)

    def _air(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        alpha = self.pitch_now - self.gamma
        n = (alpha - self.ALPHA_0) / self._alpha_g()
        g = math.radians(self.gamma)
        self.gamma += math.degrees(G_MPS2 / v * (n * math.cos(math.radians(self.bank))
                                                 - math.cos(g))) * dt
        accel = self.SPEED_GAIN * (self.LEVEL_KT - self.tas_kt) * KT_TO_MPS - G_MPS2 * math.sin(g)
        self.tas_kt = max(30.0, self.tas_kt + accel / KT_TO_MPS * dt)
        self.vs_fpm = v * math.sin(math.radians(self.gamma)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt
        if self.vsi is None:
            self.vsi = self.vs_fpm
        self.vsi += (self.vs_fpm - self.vsi) * min(1.0, dt / self.VSI_LAG)
        self.pitch_cmd = self.pitch_now     # the sensors' PITCH


@pytest.fixture
def flight(database):
    def make(**kw):
        kw.setdefault("standin", AttitudeFlown)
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
# ATTLAW1: the law on an airframe (fix-gateway#772)
# --------------------------------------------------------------------------
class AirFlight(Flight):
    """The airframe's sensors: ``VS`` from its indicator, and ``VPATH``
    unless ``vpath`` is False."""

    def __init__(self, database, vpath=True, **kw):
        self.vpath = vpath
        super().__init__(database, **kw)

    def write_sensors(self):
        super().write_sensors()
        il = self.il
        if il.vsi is not None:
            self.db.write("VS", round(il.vsi, 1))
        if self.vpath and il.gamma is not None:
            self.db.write("VPATH", round(il.gamma, 2))


def airframe(database, **kw):
    kw.setdefault("standin", Airframe)
    f = AirFlight(database, **kw)
    f.set("ALTSEL", 1000)               # far away: VS flies the rate
    return f


def held(f, seconds):
    """(lowest, highest) VS and the speeds at the start and end over
    ``seconds``."""
    vs, kt0 = [], f.il.tas_kt
    for _ in range(int(seconds / 0.1)):
        f.step()
        vs.append(f.il.vs_fpm)
    return min(vs), max(vs), kt0, f.il.tas_kt


def test_vs_holds_the_selected_rate_climbing_while_the_speed_falls(database):
    f = airframe(database, alt=7400.0, tas=175.0)
    f.set("ALTSEL", 9900)
    f.engage()
    f.set("VSSEL", 500)
    f.step(20.0)
    low, high, kt0, kt1 = held(f, 40.0)
    assert kt0 - kt1 > 5.0, "the speed falls through the climb"
    assert 475 <= low and high <= 525, (low, high)


@pytest.mark.parametrize("rate", (-500, -1000))
def test_vs_holds_the_selected_rate_descending_while_the_speed_rises(database, rate):
    f = airframe(database, alt=7800.0, tas=160.0)
    f.engage()
    f.set("VSSEL", rate)
    f.step(20.0)
    low, high, kt0, kt1 = held(f, 30.0)
    assert kt1 - kt0 > 5.0, "the speed rises through the descent"
    assert 1.05 * rate <= low and high <= 0.95 * rate, (low, high)


class Diving(Airframe):
    """ATTX1's hand-over: pitch -9 deg, -1,900 fpm, 95 KIAS, the nose still
    going down at 0.8 g."""

    N0 = 0.8


def test_lvl_from_a_steep_descent_stops_it_without_a_climb_past_300_fpm(database):
    f = airframe(database, alt=8000.0, tas=95.0, vs=-1900.0, standin=Diving)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    start = f.il.alt_ft
    top, low = -1e9, start
    for _ in range(300):
        f.step()
        top, low = max(top, f.il.vs_fpm), min(low, f.il.alt_ft)
    assert top < 300, top
    assert start - low < 160, start - low     # ATTX1: 146 ft
    assert abs(f.il.vs_fpm) < 100


def test_a_large_rate_change_settles_without_passing_300_fpm_the_other_way(database):
    f = airframe(database, alt=7800.0, tas=140.0, vs=-1000.0)
    f.set("ALTSEL", 9900)
    f.engage()
    assert f.r("VSSEL") == -1000
    f.set("VSSEL", 500)
    top = max(f.il.vs_fpm for _ in range(300) if f.step() or True)
    assert top < 800, top
    low, high, _kt0, _kt1 = held(f, 10.0)
    assert 475 <= low and high <= 525, (low, high)


def test_the_capture_starts_on_the_inner_loops_own_lag(database):
    f = airframe(database, alt=7400.0, tas=150.0)
    assert f.gc._lag() == (3.0, "the inner loop's")
    f.set("ALTSEL", 7800)
    f.engage()
    f.set("VSSEL", 500)
    f.until(lambda: f.gc.capturing, 120.0, "capturing")
    # 500 fpm over twice 3.0 s is 50 ft; ArduPlane's 5.8 s would be 97.
    assert 40 < 7800 - f.il.alt_ft <= 50
    f.until(lambda: f.r("APVERT") == "ALT", 60.0, "captured")
    top = f.il.alt_ft
    for _ in range(300):
        f.step()
        top = max(top, f.il.alt_ft)
    assert top - 7800 < 20
    assert abs(f.il.alt_ft - 7800) < 10


def test_the_capture_lag_in_the_config_wins(database):
    f = airframe(database, config={"capture_lag_s": 4.0})
    assert f.gc._lag() == (4.0, "the config's")
    assert f.gc.tau == 8.0


def test_an_inner_loop_that_states_no_lag_gets_arduplanes(flight):
    f = flight()
    assert f.gc._lag() == (5.8, "the default")
    assert f.gc.tau == 11.6


def test_hdg_banks_inside_the_limit_on_an_inner_loop_that_flies_past_it(database):
    # ATTX1's 178 KTAS: standard rate is past 25 deg, so the limit is 25.
    f = airframe(database, heading=30.0, tas=178.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    most = 0.0

    def there():
        nonlocal most
        most = max(most, abs(f.il.bank))
        return abs(f.il.heading - 90.0) < 1.0 and abs(f.il.bank) < 1.0
    f.until(there, 90.0, "on the bug")
    assert 22.0 < most <= 25.0, most


def test_alt_pressed_in_a_descent_stops_close_and_comes_back(database):
    f = airframe(database, alt=7800.0, tas=150.0)
    f.engage()
    f.set("VSSEL", -1000)
    f.step(30.0)
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT taken")
    ref = f.r("APALTREF")
    low = min(f.il.alt_ft for _ in range(300) if f.step() or True)
    assert ref - low < 35, ref - low      # ATTX1: 41 ft
    assert abs(f.il.alt_ft - ref) < 10


def test_with_no_vpath_the_law_flies_on_the_vertical_speed_alone(database):
    f = airframe(database, alt=7400.0, tas=175.0, vpath=False)
    f.set("ALTSEL", 9900)
    f.engage()
    f.set("VSSEL", 500)
    f.step(20.0)
    low, high, _kt0, _kt1 = held(f, 40.0)
    assert 475 <= low and high <= 525, (low, high)


class Pulling(Airframe):
    """Engaged in a 1.6 g pull: the trim starts several degrees from the one
    level flight needs, so the path error is past a degree for a while."""

    N0 = 1.6


def test_lvl_engaged_in_a_pull_levels_and_stays_level(database):
    # AERO, fix-gateway#780: a trim that only integrated within 1 deg of the
    # path wanted froze there, and LVL climbed away at +164 fpm.
    f = airframe(database, alt=8000.0, tas=120.0, vs=0.0, standin=Pulling)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.step(60.0)
    start = f.il.alt_ft
    low, high, _kt0, _kt1 = held(f, 60.0)
    assert -100 < low and high < 100, (low, high)
    assert abs(f.il.alt_ft - start) < 50, f.il.alt_ft - start
