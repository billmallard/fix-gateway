"""The guidance computer over an inner loop at attitude level (ATTX1, on the
keys of ATTKEYS1; Bill, 2026-12-26: the seam moves to pitch and bank, D9,
D10; doc/flight_guidance.md section 3.6).

Each test runs on two stand-ins that fly the pitch and bank they are sent,
as X-Plane's servos do (XPB-034), and do nothing with the targets but echo
them. So a mode test passes only if the guidance computer's own laws fly the
airplane where the mode says. ``AttitudeFlown`` has no angle of attack and
no speed. ``SR22Fitted`` (ATTSIM1) has both, fitted to X-Plane's SR22, at
the recordings' speed.
"""

import collections
import math
import sys
import time

import pytest

from fixgw import inner_loop
from fixgw.plugins.guidance import laws
from tests.plugins.guidance.test_guidance import Flight
from tests.plugins.guidance.test_speed import SpeedFlight, climb_at_low_power
from tests.sr22_model import SR22Fitted
from tests.standin_inner_loop import FT_TO_M, G_MPS2, KT_TO_MPS, AttitudeFlown, StandIn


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

    def _load_from(self, vs0, dt):
        pass                # _air sets it from the wing, as an accelerometer reads it

    def _air(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        alpha = self.pitch_now - self.gamma
        n = (alpha - self.ALPHA_0) / self._alpha_g()
        self.load = n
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


@pytest.fixture(params=[AttitudeFlown, SR22Fitted], ids=["flown", "sr22"])
def flight(database, request):
    def make(**kw):
        kw.setdefault("standin", request.param)
        if request.param is SR22Fitted:
            kw.setdefault("tas", 150.0)
        return Flight(database, **kw)
    return make


def pairs(f):
    """The commands as written, (pitch, bank), one per ILRCMD write."""
    out, pitch = [], None
    for key, value, _t in f.cmds:
        if key == "ILPCMD":
            pitch = value
        else:
            out.append((pitch, value))
    return out


def test_the_command_goes_every_cycle_pitch_first(flight):
    f = flight()
    f.engage()
    n = len(f.cmds)
    f.step(2.0)
    new = f.cmds[n:]
    assert 19 <= len(new) // 2 <= 21
    assert [k for k, _v, _t in new] == ["ILPCMD", "ILRCMD"] * (len(new) // 2)
    assert all(a[2] == b[2] for a, b in zip(new[::2], new[1::2]))     # one cycle each
    assert not any("ATT" in line for line in f.lines)                   # retired from ILCMD


def test_no_command_goes_to_an_inner_loop_at_target_level(flight):
    f = flight(standin=StandIn)
    f.engage()
    f.step(2.0)
    assert f.cmds == []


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
    pitch, bank = pairs(f)[-1]
    assert abs(f.r("FDPITCH") - pitch) < 0.5
    assert abs(f.r("FDROLL") - bank) < 0.5


def test_no_command_lets_the_inner_loop_go_and_that_is_an_automatic_disconnect(flight, database):
    f = flight()
    f.engage()
    f.sensors = False               # the EFIS's sensors stop: no law, no command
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


def test_a_simulator_beside_another_attitude_source_is_still_refused(flight, database):
    """Section 9.11: the waiver is per key. A ROLL that a second plugin
    writes as well is not the simulator's own, and is checked."""
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.extend(["xplane", "ahrs"])
    f.il.SIMULATOR = True
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Monitor not independent: ROLL from the inner loop"


def test_a_simulators_waiver_covers_only_the_keys_it_writes_alone(flight, database):
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.append("xplane")
    database.get_raw_item("ALT").writers.extend(["adc", "xplane"])
    f.il.SIMULATOR = True
    f.press("AP")
    f.step(0.5)
    assert f.r("APMSG") == "Monitor not independent: ALT from the inner loop"


def test_an_input_older_than_0_2_s_stops_the_command_and_the_inner_loop_lets_go(flight):
    """Section 3.6.1: a command only from inputs sampled within 0.2 s, from
    the value's own write. VS has a tol of 2 s, so the database still calls
    it good; the inner loop flies the last pair, says the command is old,
    and lets go at 1 s, an automatic disconnect."""
    f = flight()
    f.engage()
    f.step(1.0)
    f.frozen = {"VS"}
    t0, said = f.il.t, set()
    for _ in range(20):
        f.step()
        said.add(f.r("ILMSG") if f.r("ILENG") else None)
    late = [t for k, _v, t in f.cmds if k == "ILRCMD" and t > t0 + inner_loop.LAW_AGE_S + 0.05]
    assert late == []
    assert "Commands old" in said
    assert f.r("APENG") is False
    assert f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Commands stopped"


def test_a_late_input_that_comes_back_in_time_keeps_the_autopilot(flight):
    f = flight()
    f.engage()
    f.step(1.0)
    f.frozen = {"VS"}
    said = set()
    for _ in range(6):              # 0.6 s: old to the inner loop, not lost
        f.step()
        said.add(f.r("ILMSG"))
    assert "Commands old" in said
    f.frozen = set()
    f.step(2.0)
    assert f.r("APENG") is True and f.il.engaged
    assert f.r("ILMSG") == ""


def test_a_1_hz_track_keeps_the_command(flight):
    """AERO on fix-gateway#792: TRACK is GPS ground track, which a receiver
    may write at 1 Hz. It feeds the outer loop on bank, so it need only be
    alive (ATT_LOSS_S), not within 0.2 s, or every lateral mode would drop
    on a 1 Hz receiver."""
    f = flight()
    f.engage()
    n = len(f.cmds)
    for i in range(100):            # 10 s of ROL, TRACK written once a second
        f.frozen = set() if i % 10 == 0 else {"TRACK"}
        f.step()
        assert f.r("ILMSG") == "", i
    assert f.r("APENG") is True
    assert len(f.cmds) - n >= 2 * 99          # a pair every cycle


def test_a_track_silent_past_1_s_stops_the_command(flight):
    f = flight()
    f.engage()
    f.step(0.5)
    f.frozen = {"TRACK"}
    f.step(inner_loop.ATT_LOSS_S + 1.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Commands stopped"


def test_ias_counts_only_while_it_shapes_the_command(flight):
    """AERO on fix-gateway#792: IAS is a feedback state while the speed
    protection flies a bound, or while NAV's stall-limited bank floor is
    open; otherwise a stale IAS does not withhold the command."""
    f = flight()
    f.engage()
    f.step(0.5)
    f.frozen = {"IAS"}
    f.step(0.5)
    inp, now = f.gc._inputs(), f.il.t
    assert f.gc._stale_input(inp, now) is None
    f.gc.spd_hold = "min"
    assert f.gc._stale_input(inp, now)[0] == "IAS"
    f.gc.spd_hold = None
    f.gc.lat, inp["NAVFLOOR"] = "GPS", 15.0
    assert f.gc._stale_input(inp, now)[0] == "IAS"
    # VORFRESH1: NAV on a VOR opens the same floor (_lateral), so the same gate.
    f.gc.lat = "VOR"
    assert f.gc._stale_input(inp, now)[0] == "IAS"
    inp["NAVFLOOR"] = 0.0
    assert f.gc._stale_input(inp, now) is None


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
    """ATTLAW1's first case. X-Plane's 12% short climb was the geometric
    rate, and the law reads the altimeter's (doc/evidence/attsim1/README.md).
    Held from 15 s on: the law moves to a new rate at 0.1 g and expects the
    airplane to follow in 2.5 s, so it arrives in about 12 s."""
    for rate, sel in ((500, 9000), (-500, 5000), (-1000, 3000)):
        f = sr22(alt=7000.0, tas=160.0)
        f.engage()
        f.set("ALTSEL", sel)
        f.set("VSSEL", rate)
        f.step(15.0)
        ias0, worst = f.il.air.ias_kt, 0.0
        for _ in range(600):
            f.step()
            worst = max(worst, abs(f.il.vs_fpm - rate))
        assert abs(f.il.air.ias_kt - ias0) > 5.0      # the speed did change
        assert worst <= 0.05 * abs(rate), (rate, worst)
        f.gc.close()
        f.il.close()


def test_lvl_from_attx1s_hand_over_settles_without_passing_300_fpm_the_other_way(sr22):
    """ATTLAW1's second case, from ATTX1's hand-over: pitch -9.4 deg,
    -1,946 fpm, 95 KIAS, unguided."""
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


# --------------------------------------------------------------------------
# ATTLAW1: the law on an airframe (fix-gateway#772)
# --------------------------------------------------------------------------
class AirFlight(Flight):
    """The airframe's sensors: ``VS`` from its indicator, and ``VPATH``
    unless ``vpath`` is False. ``VPATH`` is against the ground, as
    ``database/ahrs.yaml`` has it: in a ``headwind`` of that many knots
    (negative a tailwind) it is ``atan2(VS, GS)``, and ``GS`` is written
    beside it (ATTLAW3)."""

    def __init__(self, database, vpath=True, headwind=None, **kw):
        self.vpath = vpath
        self.headwind = headwind
        super().__init__(database, **kw)

    def write_sensors(self):
        super().write_sensors()
        il = self.il
        if il.vsi is not None:
            self.db.write("VS", round(il.vsi, 1))
        if not self.vpath or il.gamma is None:
            return
        if self.headwind is None:
            self.db.write("VPATH", round(il.gamma, 2))
            return
        g = math.radians(il.gamma)
        gs = il.tas_kt * math.cos(g) - self.headwind
        self.db.write("GS", round(gs, 1))
        self.db.write("VPATH", round(math.degrees(math.atan2(il.tas_kt * math.sin(g), gs)), 2))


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
    # ATTX1 lost 146 ft pulling 0.5 g. The provider's normal band holds LVL
    # inside the engage envelope to 0.2 g (9.11 item 2; ATTBOUND1): 161 ft.
    assert start - low < 170, start - low
    assert abs(f.il.vs_fpm) < 100


# ATTLAW3: a 30 kt wind, on the nose and behind, and 45 kt on the nose.
# VPATH is against the ground, the law's path against the air; read raw, LVL
# from the dive climbed to +301 fpm in the 30 kt headwind and +624 in the
# 45 (AERO's probe, fix-gateway#780: +365 and +555), against +10 in still air.
WINDS = pytest.mark.parametrize("headwind", (30.0, -30.0, 45.0),
                                ids=["head30", "tail30", "head45"])


@WINDS
def test_lvl_from_a_steep_descent_in_wind_stops_without_a_climb_past_300_fpm(database, headwind):
    f = airframe(database, alt=8000.0, tas=95.0, vs=-1900.0, standin=Diving,
                 headwind=headwind)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    top = max(f.il.vs_fpm for _ in range(300) if f.step() or True)
    assert top < 300, top
    assert abs(f.il.vs_fpm) < 100


@WINDS
def test_vs_holds_the_selected_rate_in_wind(database, headwind):
    f = airframe(database, alt=7400.0, tas=175.0, headwind=headwind)
    f.set("ALTSEL", 9900)
    f.engage()
    f.set("VSSEL", 500)
    f.step(20.0)
    low, high, _kt0, _kt1 = held(f, 40.0)
    assert 475 <= low and high <= 525, (low, high)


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
    f = flight(standin=StandIn)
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
    # ATTX1: 41 ft. The arrest at the provider's 0.2 g band, not 0.25 g
    # (9.11 item 2; ATTBOUND1): 45 ft.
    assert ref - low < 50, ref - low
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


# --------------------------------------------------------------------------
# ATTLAW2: the law's protections, moved from the inner loop (3.6.4)
# --------------------------------------------------------------------------
class Clipping(AttitudeFlown):
    """An inner loop that flies no more than ``LIMIT`` deg of pitch, and
    says so on ``ILPITCH``, the command as flown (3.6.1): a provider's own
    limit (9.11 item 2), across the bus from the guidance computer's trim."""

    LIMIT = 4.0

    def _pitch_attitude(self, dt):
        if self.att is not None:
            self.att = (max(-self.LIMIT, min(self.LIMIT, self.att[0])), self.att[1])
        super()._pitch_attitude(dt)


def test_a_provider_clip_winds_nothing_and_the_law_leaves_it_at_once(database, caplog):
    """3.6.4: theta_I back-calculated from ILPITCH. Read raw, the trim wound
    up against the clip to the pitch clamp (+15 deg sent, 4 flown), and VS 0
    took 12.7 s and 126 ft to stop the climb."""
    f = Flight(database, standin=Clipping, alt=5000.0, tas=110.0)
    f.set("ALTSEL", 9900)
    f.engage()
    f.set("VSSEL", 1500)                # about 7.7 deg: past the clip
    f.step(25.0)
    n = len(f.cmds)
    f.step(5.0)
    assert f.r("ILPITCH") == 4.0
    # The command over the limit, over the last 5 s: a sawtooth as each
    # clip re-arms (AERO on AER-9219), not a wind-up.
    over = [v - 4.0 for k, v, _t in f.cmds[n:] if k == "ILPCMD"]
    assert sum(over) / len(over) < 0.75 and max(over) < 1.5, (sum(over) / len(over), max(over))
    assert "the inner loop clips the pitch command" in caplog.text
    f.set("VSSEL", 0)
    start, t0 = f.il.alt_ft, f.il.t
    f.until(lambda: f.il.vs_fpm < 100.0, 6.0, "the climb stopped")
    top = max(f.il.alt_ft for _ in range(100) if f.step() or True)
    assert top - start < 50.0, top - start
    assert f.r("APENG") is True


def test_the_pitch_clamp_winds_nothing_and_the_law_leaves_it_at_once(database):
    """ATTLAW1's own clamp, +/-15 deg (``laws.fd_pitch``), held with a rate
    past it. The trim stops in the direction that drives further in, and so
    does the rate wanted: read raw, it ran on to the 4,000 fpm selected while
    the clamp flew 2,950, and VS 0 waited 5 s for it to come back. (Before
    that, VS 4,000 flew 1,000 fpm: the bound toward the limit was compared
    with ALT's 1,000 fpm cap, ``laws.rate_to_fly``.)"""
    f = Flight(database, standin=AttitudeFlown, alt=5000.0, tas=110.0)
    f.set("ALTSEL", 19900)
    f.engage()
    trim0 = f.gc.vlaw[2]
    f.set("VSSEL", 4000)                # 15 deg flies about 2,950 fpm here
    f.step(30.0)
    assert pairs(f)[-1][0] > laws.FD_PITCH_MAX_DEG - 1.0, pairs(f)[-1]
    assert f.gc.vlaw[0] - f.il.vs_fpm < 300.0, (f.gc.vlaw[0], f.il.vs_fpm)
    assert abs(f.gc.vlaw[2] - trim0) < 1.0, f.gc.vlaw[2] - trim0
    f.set("VSSEL", 0)
    f.step(1.0)
    assert pairs(f)[-1][0] < laws.FD_PITCH_MAX_DEG - 2.0, pairs(f)[-1]


def test_the_alt_entry_clamp_never_speeds_the_capture_up(database):
    """``doc/own_inner_loop.md`` step 1, AERO 8. ALT's tau_h, 5 s (ALTTAU1),
    beside a capture on a 5.8 s lag (tau 11.6 s): ALT asks for more than the
    capture was flying where it hands over. Read raw, under the plain law
    the rate wanted rose from 157 to 233 fpm at the switch, and VS from 177
    to 271."""
    f = airframe(database, alt=7400.0, tas=150.0, config={"capture_lag_s": 5.8})
    f.set("ALTSEL", 7800)
    f.engage()
    f.set("VSSEL", 500)
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    vs0, ref0 = f.il.vs_fpm, f.gc.vlaw[0]
    assert laws.alt_rate(7800 - f.il.alt_ft) > ref0 + 10.0     # the clamp binds
    vs, ref = [], []
    for _ in range(300):
        f.step()
        vs.append(f.il.vs_fpm)
        ref.append(f.gc.vlaw[0])
    assert max(ref) <= ref0 + 1.0, (ref0, max(ref))
    assert max(vs) <= vs0 + 5.0, (vs0, max(vs))
    assert abs(f.il.alt_ft - 7800) < 10


# --------------------------------------------------------------------------
# ALTTAU1 (AER-9254): ALT at attitude level holds on tau_h, 5 s, to 500 fpm
# (3.6.4's ALT row), on ATTSIM1's SR22
# --------------------------------------------------------------------------
@pytest.mark.parametrize("lag", [None, 5.8], ids=["xplane", "arduplane"])
def test_a_capture_hands_over_to_alt_and_passes_the_altitude_by_20_ft_at_most(sr22, lag):
    """Climbs at 500 and 1,000 fpm and descents at 500 to 1,500, captured on
    X-Plane's lag (3 s, tau 6 s) and on ArduPlane's (5.8 s, tau 11.6 s), then
    held for 60 s. Read raw: 10.1 ft past at most, at -1,500 on X-Plane's."""
    config = {} if lag is None else {"capture_lag_s": lag}
    for rate in (500, 1000, -500, -1000, -1500):
        sel = 7000 + (800 if rate > 0 else -800)
        f = sr22(alt=7000.0, config=config)
        f.engage()
        f.set("ALTSEL", sel)
        f.set("VSSEL", rate)
        f.until(lambda: f.r("APVERT") == "ALT", 300.0, "captured")
        past = 0.0
        for _ in range(600):
            f.step()
            past = max(past, (f.il.air.alt_ft - sel) * (1 if rate > 0 else -1))
        assert past <= 20.0, (lag, rate, past)
        assert abs(f.il.alt_ft - sel) < 10, (lag, rate, f.il.alt_ft)
        f.gc.close()
        f.il.close()


def test_alt_takes_back_a_200_ft_displacement_at_500_fpm_without_passing_20_ft(sr22):
    """The airplane moved 200 ft off the altitude ALT holds, up and down:
    ALT flies back at 500 fpm at most, on the VS it reads (the law's own
    rate wanted never passes 500), and past the altitude by no more than a
    tenth of the displacement. On the capture's tau it flew back at over
    900 fpm (dev, read raw: 933 and 913). The height itself, which the VSI
    lags, peaks 1% over (505 fpm read raw)."""
    for dh in (200.0, -200.0):
        f = sr22(alt=7500.0)
        f.engage()
        f.press("ALT")
        f.step(20.0)
        ref = f.r("APALTREF")
        f.il.air.alt_ft += dh
        f.il.air.alt_ind += dh          # the altimeter with it, so no rate spike
        f.il._sync()
        fastest = wanted = past = 0.0
        for _ in range(900):
            f.step()
            fastest = max(fastest, abs(f.il.vs_fpm))
            wanted = max(wanted, abs(f.gc.vlaw[0]))
            past = max(past, (ref - f.il.air.alt_ft) * (1 if dh > 0 else -1))
        assert f.r("APENG") is True and f.r("APVERT") == "ALT"
        assert wanted <= 500.0 + 1e-6, (dh, wanted)
        assert fastest <= 500.0, (dh, fastest)
        assert abs(f.il.air.vs_fpm) < 50.0 and abs(f.il.alt_ft - ref) < 10, (dh, f.il.alt_ft)
        assert past <= 0.1 * abs(dh), (dh, past)
        f.gc.close()
        f.il.close()


def test_a_speed_bound_is_reached_at_0_2_g(database):
    """S&C 8 on #731: the rate wanted moves at 0.2 g while FGCSPD flies a
    bound, not the normal 0.1 g (read raw: 193 fpm/s at most)."""
    f = SpeedFlight(database, power=0.55, level="attitude")
    climb_at_low_power(f)
    f.until(lambda: f.gc.spd_hold == "min", 120.0, "the protection holding")
    most, prev = 0.0, f.gc.vlaw[0]
    for _ in range(600):
        f.step()
        if f.gc.spd_hold:
            most = max(most, abs(f.gc.vlaw[0] - prev) / 0.1)
        prev = f.gc.vlaw[0]
    assert laws.accel_fpm_s(0.15) < most <= laws.accel_fpm_s(0.2) + 1.0, most


class FrozenStatic(AirFlight):
    """The static port blocked: from ``freeze()`` the altitude holds where it
    was and VS reads 0, written fresh and flagged good (S&C 3)."""

    blocked = None

    def freeze(self):
        self.blocked = round(self.il.alt_ft, 1)

    def write_sensors(self):
        super().write_sensors()
        if self.blocked is not None:
            self.db.write("ALT", self.blocked)
            self.db.write("VS", 0.0)


@pytest.mark.parametrize("ref", ("ANORM", "path"))
def test_a_frozen_static_port_stops_the_command_air_data_lost(database, ref):
    """3.6.4: at attitude level the guidance computer's law chases a frozen
    static, so it adds the inner loop's response check, against the
    accelerometer or, with VPATH and GS, the flight path. Read raw, the law
    took the descent at -500 fpm to the pitch clamp, -15 deg and 3,400
    fpm down, and stayed engaged."""
    f = FrozenStatic(database, standin=Airframe, alt=7800.0, tas=140.0, vpath=ref == "path",
                     headwind=0.0 if ref == "path" else None)
    f.set("ALTSEL", 1000)
    f.engage()
    f.set("VSSEL", -500)
    f.step(25.0)
    pitch0 = f.il.pitch_now
    assert f.gc.air_said == ref
    f.freeze()
    low = pitch0
    for _ in range(150):
        f.step()
        low = min(low, f.il.pitch_now)
        if not f.r("APENG"):
            break
    assert f.r("APENG") is False, "not within 15 s"
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Air data lost"
    assert pitch0 - low < 3.5, (pitch0, low)
    f.step()
    assert f.il.engaged is False            # DISENG sent: the command stops


def test_lvl_from_45_deg_of_bank_nose_low_unloads_rolls_level_then_pulls(sr22):
    """``doc/own_inner_loop.md`` section 4: no load factor over 1 g while the
    bank is over 30 deg. Read raw, LVL pulled 1.26 g at 40 deg of bank."""
    f = sr22(alt=8000.0, tas=150.0)
    f.il.trim_to(vs_fpm=-1500.0, pitch=-8.0, bank=45.0)
    f.write_sensors()
    f.press("LVL")
    n0 = len(f.cmds)
    banked, most, t0, level = 0.0, 0.0, f.il.t, None
    for _ in range(200):
        f.step()
        air = f.il.air
        if abs(air.bank) > 30.0:
            banked = max(banked, air.load)
        most = max(most, air.vs_fpm)
        if level is None and abs(air.vs_fpm) < 100 and abs(air.bank) < 3:
            level = f.il.t - t0
    assert banked < 1.05, banked
    # The pull comes in over the lead's time: on X-Plane the 0.25 g slew
    # switched on as the wings passed 30 deg and stepped the command +3.6 deg.
    sent = [v for k, v, _t in f.cmds[n0:] if k == "ILPCMD"]
    assert max(abs(a - b) for a, b in zip(sent, sent[1:])) < 0.5
    assert level is not None and level < 15.0, level
    assert most < 300.0, most
    assert f.r("APENG") is True and f.r("APLAT") == "LVL"


def test_the_recovery_band_pulls_at_0_5_g(sr22):
    """``doc/own_inner_loop.md`` section 4: outside the engage envelope the
    rate wanted moves at the recovery's +0.5 g (965 fpm/s), not LVL's
    0.25 g; and it keeps that rate until it arrives, so the lead does not
    step at the band's edge."""
    f = sr22(alt=8000.0, tas=150.0)
    f.il.trim_to(vs_fpm=-3000.0, pitch=-15.0)
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    most, n, prev = 0.0, 0.0, f.gc.vlaw[0]
    for _ in range(200):
        f.step()
        most = max(most, (f.gc.vlaw[0] - prev) / 0.1)
        n = max(n, f.il.air.load)
        prev = f.gc.vlaw[0]
    assert laws.accel_fpm_s(0.4) < most <= laws.accel_fpm_s(0.5) + 1.0, most
    assert n < 1.6, n
    assert abs(f.il.air.vs_fpm) < 100
    assert not f.gc.band.on and f.gc.slew_g is None


class LateEcho(AttitudeFlown):
    """``ILPITCH`` as ArduPlane's ``NAV_CONTROLLER_OUTPUT`` gives it: at
    5 Hz, ``LAG`` seconds old, with no limit at all (AERO on #801)."""

    LAG = 0.3
    DROP = 0                # every DROP-th echo lost, the last one kept (0: none)

    def publish(self):
        super().publish()
        if not hasattr(self, "_hist"):
            self._hist, self._next, self._echo, self._n = collections.deque(), 0.0, None, 0
        self._hist.append((self.t, self.att_cmd[0] if self.engaged else 0.0))
        if self.t >= self._next:
            self._next = self.t + 0.2
            self._n += 1
            old = [p for (t, p) in self._hist if t <= self.t - self.LAG]
            if old and not (self.DROP and self._n % self.DROP == 0):
                self._echo = old[-1]
        if self._echo is not None and self.engaged:
            self.parent.db_write("ILPITCH", round(self._echo, 2))


def test_a_late_echo_is_not_a_clip(database):
    """AERO on #801: judged against the last two commands only, an echo
    0.3 s late read as a clip, and the law limit-cycled between -9 and +15
    deg without reaching VS 1,000. Now against every command of the last
    ``ECHO_S``."""
    from fixgw.plugins.guidance.computer import ECHO_S
    assert ECHO_S == inner_loop.ATT_LOSS_S
    for lag in (0.0, 0.3, 0.5, 0.6):
        LateEcho.LAG = lag
        f = Flight(database, standin=LateEcho, alt=5000.0, tas=110.0)
        f.set("ALTSEL", 9900)
        f.engage()
        f.set("VSSEL", 0)
        f.step(10.0)
        f.set("VSSEL", 1000)
        f.step(40.0)
        assert abs(f.il.vs_fpm - 1000) < 50, (lag, f.il.vs_fpm)
        assert not f.gc.status["clips"], lag
        f.gc.close()
        f.il.close()


def alt_hold(sr22, tas):
    f = sr22(alt=7800.0, tas=tas)
    f.engage()
    f.press("ALT")
    f.step(20.0)
    assert f.gc.air_said == "ANORM"
    return f


@pytest.mark.parametrize("shift", (3.0, 6.0))
def test_a_flap_extension_in_alt_is_not_air_data_lost(sr22, monkeypatch, shift):
    """Safety and Compliance on #801: flap as a zero-lift shift over 6 s, true
    air data. Judged on pitch against VS, a 3 deg shift disconnected 8.8 s
    in: the nose came down at a steady path."""
    import tests.sr22_model as model
    f = alt_hold(sr22, 115.0)
    a0 = model.ALPHA0_DEG
    for i in range(600):
        monkeypatch.setattr(model, "ALPHA0_DEG", a0 - shift * min(1.0, i / 60.0))
        f.step()
        assert f.r("APENG"), (i / 10, f.r("APMSG"), f.gc.status["air"])


def test_an_idle_deceleration_in_alt_is_not_air_data_lost(sr22, monkeypatch):
    """Safety and Compliance on #801: judged on pitch against VS, power to
    near idle from 160 KTAS disconnected at 85 KTAS: the nose rose with the
    angle of attack at a held altitude."""
    import tests.sr22_model as model
    f = alt_hold(sr22, 160.0)
    monkeypatch.setattr(model, "THRUST_A", 5.0)
    for i in range(900):
        f.step()
        assert f.r("APENG"), (i / 10, f.il.air.tas_kt, f.gc.status["air"])
    assert f.il.air.tas_kt < 95.0


def test_lvl_from_nose_high_and_slow_stays_engaged_as_the_speed_builds(sr22):
    """AERO on #801: from 50 deg of bank, +1,500 fpm, pitch +18 at 100 KTAS,
    the pitch-based check disconnected 21 s after the press, 5 s after level,
    as the angle of attack fell with the speed."""
    f = sr22(alt=8000.0, tas=100.0)
    f.il.trim_to(vs_fpm=1500.0, pitch=18.0, bank=50.0)
    f.write_sensors()
    f.press("LVL")
    for _ in range(400):
        f.step()
    assert f.r("APENG") is True, (f.r("APMSG"), f.gc.status["air"])
    assert abs(f.il.air.vs_fpm) < 100


# --------------------------------------------------------------------------
# FDAIR1: the flight director alone, on the same check
# --------------------------------------------------------------------------
def fd_bars(il):
    """(FDPITCH, FDROLL) as a pilot reads them: None unless the flight
    director is on and both were written since the stand-in last looked.
    Faster than real time, a bar no longer written is not yet old on the
    database's clock, so its writes are what count."""
    db = il.parent
    stamps = tuple(db.db_get_item(k).timestamp for k in ("FDPITCH", "FDROLL"))
    seen, il._bar_stamps = getattr(il, "_bar_stamps", None), stamps
    if stamps == seen or not db.db_get_item("FDROLL").written:
        return None
    eng, pitch, roll = (db.db_get_item(k).value[0] for k in ("FDENG", "FDPITCH", "FDROLL"))
    return (pitch, roll) if eng else None


def bars_written(f, seconds):
    """How many cycles in ``seconds`` wrote FDPITCH."""
    n = 0
    for _ in range(int(round(seconds / 0.1))):
        stamp = f.db.get_raw_item("FDPITCH").timestamp
        f.step()
        n += f.db.get_raw_item("FDPITCH").timestamp != stamp
    return n


class BarsFlownAirframe(Airframe):
    """``Airframe`` with the autopilot off, flown by a pilot who follows the
    bars as its servos follow ``ILPCMD`` and ``ILRCMD``: the same delay, lag
    and rate. With no bars, hands off: it flies on as it was."""

    hand = True
    _on_bars = False

    def _air(self, dt):
        bars = None if (self.engaged or self._on_bars) else fd_bars(self)
        if bars is None:
            return super()._air(dt)
        self.att, self._on_bars = bars, True
        try:
            self._fly(dt)
        finally:
            self.att, self._on_bars = None, False


class BarsFlownSR22(SR22Fitted):
    """``SR22Fitted`` with the autopilot off, flown to the bars as its
    servos fly a command; with no bars, the last attitude held."""

    def step(self, dt):
        bars = None if self.engaged else fd_bars(self)
        if bars is not None:
            self.air.command(*bars)
        super().step(dt)


def fd_alone(f):
    f.press("FD")
    f.until(lambda: f.r("FDENG"), 1.0, "FD on")
    assert f.r("APENG") is False


def frozen_catch(f, ref, gone):
    """Seconds from a frozen static, at -500 fpm 25 s in, until ``gone()``;
    and the pitch lost meanwhile."""
    f.set("VSSEL", -500)
    f.step(25.0)
    assert f.gc.air_said == ref
    pitch0 = low = f.il.pitch_now
    f.freeze()
    t = 0.0
    while not gone():
        assert t < 15.0, "not within 15 s"
        f.step()
        t += 0.1
        low = min(low, f.il.pitch_now)
    return t, pitch0 - low


@pytest.mark.parametrize("ref", ("ANORM", "path"))
def test_fd_alone_takes_its_bars_away_on_a_frozen_static_as_fast_as_the_autopilot(database, ref):
    """FDAIR1 (S&C on #801): with the flight director alone the bars chased
    a frozen static as the law does engaged, and a pilot who followed them
    flew the same dive. Read raw, the bars took a pilot to the pitch clamp
    and the FD stayed on with them. Now they go as soon as the autopilot
    would disconnect, the modes stay, and APMSG says why."""
    kw = dict(alt=7800.0, tas=140.0, vpath=ref == "path",
              headwind=0.0 if ref == "path" else None)
    ap = FrozenStatic(database, standin=Airframe, **kw)
    ap.set("ALTSEL", 1000)
    ap.engage()
    t_ap, _ = frozen_catch(ap, ref, lambda: not ap.r("APENG"))
    ap.gc.close()
    ap.il.close()

    f = FrozenStatic(database, standin=BarsFlownAirframe, **kw)
    f.set("ALTSEL", 1000)
    fd_alone(f)
    t_fd, lost = frozen_catch(f, ref, lambda: f.gc.fd_air_lost)
    assert t_fd <= t_ap + 1e-6, (t_fd, t_ap)
    assert lost < 3.5, lost
    assert bars_written(f, 1.2) == 0, "no bar written since: they go old, as with no command"
    assert (f.r("FDENG"), f.r("APENG")) == (True, False)
    assert (f.r("APLAT"), f.r("APVERT")) == ("ROL", "VS"), "the modes stay"
    assert f.r("APMSG") == "Air data lost"
    assert f.gc.status["air"]


def test_the_bars_stay_away_until_fd_off_and_on_and_the_message_stays_up(database):
    """FDAIR1: the loss is held for the flight director, as an autopilot
    disconnect is: the bars do not come back on their own while the static
    is still blocked, and "Air data lost" outlasts a said message's time,
    below any newer one. FD off and on starts afresh."""
    f = FrozenStatic(database, standin=BarsFlownAirframe, alt=7800.0, tas=140.0, vpath=False)
    f.set("ALTSEL", 1000)
    fd_alone(f)
    frozen_catch(f, "ANORM", lambda: f.gc.fd_air_lost)
    assert bars_written(f, 30.0) == 0
    assert f.r("APMSG") == "Air data lost"
    f.gc._say("A newer message", f.gc.clock())
    f.step()
    assert f.r("APMSG") == "A newer message"
    f.press("FD")
    f.until(lambda: not f.r("FDENG"), 1.0, "FD off")
    fd_alone(f)
    assert bars_written(f, 1.0) == 10
    assert not f.gc.fd_air_lost and f.r("APMSG") != "Air data lost"


def test_after_the_autopilots_air_data_disconnect_the_fd_shows_no_bars(database):
    """FDAIR1: the autopilot's own check disconnects and the flight director
    stays on in its modes (section 5). Its bars, from the same law on the
    same frozen static, stay away with it; an engage taken clears it."""
    f = FrozenStatic(database, standin=BarsFlownAirframe, alt=7800.0, tas=140.0, vpath=False)
    f.set("ALTSEL", 1000)
    f.engage()
    frozen_catch(f, "ANORM", lambda: not f.r("APENG"))
    assert f.gc.fd_air_lost
    assert bars_written(f, 1.2) == 0
    assert (f.r("FDENG"), f.r("APENG"), f.r("APVERT")) == (True, False, "VS")
    assert f.r("APMSG") == "Air data lost"
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert not f.gc.fd_air_lost


def test_after_a_pilots_disconnect_the_fd_goes_on_with_the_autopilots_check(database):
    """FDAIR1: the check is handed over at a disconnect, not started again:
    started afresh, it judges nothing for its settling time and its
    shortest window, and its lagged reference starts on the path while the
    VSI is still catching up. Frozen while engaged and disconnected 2 s
    later, the bars go when the autopilot would have disconnected."""
    kw = dict(alt=7800.0, tas=140.0, vpath=False)
    ap = FrozenStatic(database, standin=Airframe, **kw)
    ap.set("ALTSEL", 1000)
    ap.engage()
    t_ap, _ = frozen_catch(ap, "ANORM", lambda: not ap.r("APENG"))
    ap.gc.close()
    ap.il.close()

    f = FrozenStatic(database, standin=BarsFlownAirframe, **kw)
    f.set("ALTSEL", 1000)
    f.engage()
    f.set("VSSEL", -500)
    f.step(25.0)
    f.freeze()
    f.step(2.0)
    f.press("DISC")
    t = 2.0
    while not f.gc.fd_air_lost:
        assert t < t_ap + 0.5, (t, t_ap)
        f.step()
        t += 0.1
        assert f.r("FDENG") is True
    assert f.r("APDISCSRC") == "PILOT"


def fd_alt_hold(database, tas):
    f = Flight(database, standin=BarsFlownSR22, alt=7800.0, tas=tas)
    fd_alone(f)
    f.press("ALT")
    f.step(20.0)
    assert f.gc.air_said == "ANORM"
    assert f.r("APVERT") == "ALT" and f.il.engaged is False
    return f


def bars_kept(f, i):
    assert not f.gc.fd_air_lost, (i / 10, f.gc.status["air"])
    assert bars_written(f, 0.1) == 1, i / 10


@pytest.mark.parametrize("shift", (3.0, 6.0))
def test_fd_alone_keeps_its_bars_through_a_flap_extension_in_alt(database, monkeypatch, shift):
    """FDAIR1: S&C's flap case on #801, hand-flown to the bars with true air
    data: the nose comes down at a steady path, and that is no loss."""
    import tests.sr22_model as model
    f = fd_alt_hold(database, 115.0)
    a0 = model.ALPHA0_DEG
    for i in range(600):
        monkeypatch.setattr(model, "ALPHA0_DEG", a0 - shift * min(1.0, i / 60.0))
        bars_kept(f, i)


def test_fd_alone_keeps_its_bars_through_an_idle_deceleration_in_alt(database, monkeypatch):
    """FDAIR1: S&C's deceleration case on #801, hand-flown to the bars:
    power to near idle from 160 KTAS, the nose rising at a held altitude."""
    import tests.sr22_model as model
    f = fd_alt_hold(database, 160.0)
    monkeypatch.setattr(model, "THRUST_A", 5.0)
    for i in range(900):
        bars_kept(f, i)
    assert f.il.air.tas_kt < 95.0


class Scripted(Flight):
    """``Flight`` with its sensors written from a phase of
    ``tests/plugins/guidance/airlag.py`` instead of the stand-in's airplane,
    one row a cycle: ``PITCH``, ``VS`` (its VSI), ``ANORM`` and ``ALONG``
    from a body-axis accelerometer, ``TAS`` and ``ALT``. The stand-in flies
    nothing: the flight director is on alone."""

    def __init__(self, database, rows, **kw):
        self.rows, self.i, self.alt = rows, 0, 1000.0
        super().__init__(database, alt=1000.0, tas=60.0, **kw)

    def write_sensors(self):
        t, vsi, path, anorm, along, pitch = self.rows[min(self.i, len(self.rows) - 1)]
        self.i += 1
        self.alt += path / 600.0
        kt = max(30.0, getattr(self, "kt", 60.0))
        for key, value in (("ROLL", 0.0), ("PITCH", round(pitch, 2)), ("TRACK", 0.0),
                           ("HEAD", 0.0), ("ALT", round(self.alt, 1)), ("VS", round(vsi, 1)),
                           ("TAS", kt), ("IAS", kt), ("MAGVAR", 0.0),
                           ("ANORM", round(anorm, 3)), ("ALONG", round(along, 3))):
            self.db.write(key, value)


@pytest.mark.parametrize("phase", ("takeoff", "go-around"))
def test_fd_alone_keeps_its_bars_through_a_takeoff_and_a_go_around(database, phase):
    """AIRLAG1, from Safety and Compliance on #826: FDAIR1 runs the check
    with the flight director alone through a takeoff, the roll at 5.5 kt/s
    and the rotation with the VSI 3 s behind, and a go-around at 2 m/s/s,
    on ``ANORM`` and ``ALONG`` integrated: the bars stay. On ``ANORM``
    alone both lost them, the acceleration along the body left out."""
    from tests.plugins.guidance import airlag
    prof = airlag.takeoff() if phase == "takeoff" else airlag.go_around(
        path0=-4.0, climb_deg=7.0, accel=2.0)
    rows = airlag.sensors(prof, 3.0)
    f = Scripted(database, [rows[0]] * 20 + rows)
    fd_alone(f)
    assert f.gc.air_said == "ANORM"
    for i in range(len(rows) - 30):
        f.kt = prof[min(len(prof) - 1, max(0, f.i - 20))][1] / airlag.KT
        bars_kept(f, i)


class SlewLimit(AttitudeFlown):
    """A provider that slews its command, then limits it (AERO's probe on
    AER-9216): the pitch it flies, and reports on ``ILPITCH``, starts at the
    airplane's and moves toward ``ILPCMD`` at ``SLEW_G`` of normal
    acceleration at its TAS, then holds ``LIMIT`` (none when None)."""

    SLEW_G = 0.5
    LIMIT = None

    def _pitch_attitude(self, dt):
        if self.att is None:
            self._flown = None
        else:
            if getattr(self, "_flown", None) is None:
                self._flown = self.pitch_cmd
            want = self.att[0]
            if self.LIMIT is not None:
                want = max(-self.LIMIT, min(self.LIMIT, want))
            rate = math.degrees(self.SLEW_G * G_MPS2 / max(self.tas_kt * KT_TO_MPS, 1.0))
            self._flown += max(-rate * dt, min(rate * dt, want - self._flown))
            self.att = (self._flown, self.att[1])
        super()._pitch_attitude(dt)


class SlewLate(LateEcho, SlewLimit):
    """``SlewLimit`` with ArduPlane's echo: 5 Hz, ``LAG`` seconds old."""


def dive(database, standin, pitch=-26.0, tas=150.0):
    f = Flight(database, standin=standin, alt=9000.0, tas=tas)
    v = tas * KT_TO_MPS
    f.il.pitch_cmd = pitch
    f.il.vs_fpm = v * math.tan(math.radians(pitch)) / FT_TO_M * 60.0
    f.write_sensors()
    f.write_sensors()
    return f


@pytest.mark.parametrize("echo", ("10hz", "5hz", "5hz_late", "5hz_lost"))
def test_lvl_on_a_slewing_provider_winds_no_trim(database, echo):
    """AERO on AER-9216: a provider that slews toward the command from the
    airplane's pitch is not a limit. Read as one, LVL from 26 deg nose down
    wound the trim to -15 deg and took 33 s to level with a 5 Hz echo; and
    a stale echo at the engage read as a +15 deg clip."""
    standin = SlewLimit if echo == "10hz" else SlewLate
    SlewLate.LAG = 0.3 if echo == "5hz_late" else 0.0
    SlewLate.DROP = 3 if echo == "5hz_lost" else 0
    f = dive(database, standin)
    f.press("LVL")
    t0, level = f.il.t, None
    for _ in range(300):
        f.step()
        if level is None and abs(f.il.vs_fpm) < 200.0:
            level = f.il.t - t0
    assert f.r("APENG") is True, (f.r("APMSG"), f.gc.status["air"])
    assert level is not None and level < 15.0, level
    assert abs(f.gc.vlaw[2]) < 1.0, f.gc.vlaw[2]


def test_a_slew_into_a_limit_is_still_a_clip_at_5_hz(database):
    """AERO's Q1: ATTBOUND1's 0.2 g slew into a pitch limit, echoed at 5 Hz.
    The limit is still back-calculated: VS 0 after the climb stops promptly."""
    SlewLate.LAG, SlewLate.DROP = 0.0, 0
    standin = type("SlewInto4", (SlewLate,), {"SLEW_G": 0.2, "LIMIT": 4.0})
    f = Flight(database, standin=standin, alt=5000.0, tas=110.0)
    f.set("ALTSEL", 9900)
    f.engage()
    f.set("VSSEL", 1500)
    f.step(30.0)
    assert f.gc.status["clips"]
    f.set("VSSEL", 0)
    start = f.il.alt_ft
    f.until(lambda: f.il.vs_fpm < 100.0, 7.0, "the climb stopped")
    top = max(f.il.alt_ft for _ in range(100) if f.step() or True)
    assert top - start < 60.0, top - start
