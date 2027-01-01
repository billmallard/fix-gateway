"""ROLLIN1 (fix-gateway#719): the roll command's rate in ROL, HDG and NAV.

Bill, flying the Beelink bench on 2026-12-25: "The autopilot turns are very
abrupt." ArduPlane's GUIDED heading law asks a bank of 0.87 deg per degree of
heading error, clamped to the bank limit sent, so a turn of more than about
30 deg asked for the whole limit at once, and the SR22 under SITL rolled to it
at 25 to 30 deg/s. Here the stand-in is given that law and that roll rate
(``Brisk``), so the stand-in's own 5 deg/s roll no longer hides a step in
the command. The guidance computer must hold the command (``ILROLL``) and
the airplane (``ROLL``) to ``laws.ROLL_RATE_DPS`` outside LVL, and leave LVL
at the inner loop's full rate.
"""

import math

import pytest

from fixgw import inner_loop
from fixgw.plugins.guidance import laws
from tests.standin_inner_loop import StandIn

from .test_guidance import DT, Flight

RATE = laws.ROLL_RATE_DPS
# The command may lead the ramp by its limit's lead (laws.ROLL_LEAD_S), and
# through level it goes from the least limit one side to the other's.
STEP_MAX = RATE * DT + RATE * laws.ROLL_LEAD_S + laws.ROLL_FLOOR_DEG
# Over a second the rate may read those once, at one end of the second.
RATE_MAX = RATE + RATE * laws.ROLL_LEAD_S + laws.ROLL_FLOOR_DEG + 0.01


class Brisk(StandIn):
    """The stand-in with ArduPlane's heading law and the SR22's roll. At
    attitude level the same brisk roll: the bank follows the command with a
    quarter of a second's lag, not the stand-in's 1.2 s."""

    ROLL_RATE = 30.0
    BANK_GAIN = 0.87
    TAU = 0.25


def wrap(deg):
    return (deg + 180.0) % 360.0 - 180.0


class Trace:
    """ILROLL and the airplane's bank every tick."""

    def __init__(self, f):
        self.f, self.cmd, self.bank = f, [], []

    def step(self, seconds):
        for _ in range(int(round(seconds / DT))):
            self.f.step()
            self.cmd.append(self.f.r("ILROLL"))
            self.bank.append(self.f.il.bank)

    def until(self, cond, limit_s):
        t = 0.0
        while not cond():
            assert t < limit_s
            self.step(DT)
            t += DT
        return t

    @staticmethod
    def worst_step(xs):
        return max(abs(b - a) for a, b in zip(xs, xs[1:]))

    @staticmethod
    def worst_rate(xs, window_s=1.0):
        n = int(round(window_s / DT))
        return max(abs(xs[i + n] - xs[i]) / window_s for i in range(len(xs) - n))


def hdg_flight(database, level, heading=0.0, config=None, standin=Brisk):
    f = Flight(database, heading=heading, standin=standin, config=config, level=level)
    f.set("HEADBUG", heading)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG shown")
    f.step(2.0)
    return f


def test_a_90_deg_hdg_turn_rolls_in_and_out_at_the_roll_rate(database, level):
    f = hdg_flight(database, level)
    t = Trace(f)
    f.set("HEADBUG", 90.0)
    t.until(lambda: abs(wrap(f.il.heading - 90.0)) < 1.0 and abs(f.il.bank) < 1.0, 90.0)
    t.step(5.0)
    limit = laws.bank_limit(110.0)
    assert max(t.bank) == pytest.approx(limit, abs=0.5), "it still reaches the limit"
    assert t.worst_step(t.cmd) <= STEP_MAX
    assert t.worst_rate(t.cmd) <= RATE_MAX
    assert t.worst_rate(t.bank) <= RATE_MAX
    # The roll-in takes limit / rate, not the airplane's second.
    reach = next(i for i, b in enumerate(t.bank) if b >= limit - 0.5) * DT
    assert reach == pytest.approx(limit / RATE, abs=0.6)
    assert f.r("APMISTRK") is False and not f.gc.status["mistracks"]


def test_without_the_roll_rate_the_same_turn_steps_to_the_limit(database, level):
    """The baseline: roll_rate_dps 0 is the computer before ROLLIN1. At
    attitude level the provider's own limit (9.11 item 2) holds a growing
    bank to its slew, twice the roll rate: the step is the guidance
    computer's, the slew the provider's."""
    f = hdg_flight(database, level, config={"roll_rate_dps": 0})
    t = Trace(f)
    f.set("HEADBUG", 90.0)
    t.step(3.0)
    if level == "attitude":
        assert t.worst_step(t.cmd) == pytest.approx(inner_loop.ROLL_SLEW * DT, abs=0.02)
        assert t.worst_rate(t.cmd) > 1.5 * RATE
        return
    assert t.worst_step(t.cmd) >= laws.bank_limit(110.0) - 0.5
    assert t.worst_rate(t.bank) > 2 * RATE


def test_a_reversal_unwinds_through_level_with_no_jump(database, level):
    """The bug turned to the other side mid-turn: the bank comes back through
    level at the roll rate, never at once, and is not a mistrack."""
    f = hdg_flight(database, level)
    t = Trace(f)
    f.set("HEADBUG", 90.0)
    t.until(lambda: f.il.bank > laws.bank_limit(110.0) - 0.5, 10.0)
    t.step(2.0)
    f.set("HEADBUG", (round(f.il.heading) - 60.0) % 360.0)
    t.step(15.0)
    assert min(t.cmd) < -laws.bank_limit(110.0) + 0.5, "it banks the other way"
    assert t.worst_step(t.cmd) <= STEP_MAX
    assert t.worst_rate(t.bank) <= RATE_MAX
    assert f.r("APMISTRK") is False and not f.gc.status["mistracks"]


def test_a_small_mode_change_does_not_jump_the_bank(database, level):
    """HDG to ROL in a turn: ROL takes the track it has, which asks no bank
    at once; the roll-out is at the roll rate."""
    f = hdg_flight(database, level)
    t = Trace(f)
    f.set("HEADBUG", 90.0)
    t.until(lambda: f.il.bank > 10.0, 10.0)
    f.press("HDG")              # HDG active: cancels to ROL
    t.until(lambda: f.r("APLAT") == "ROL", 3.0)
    t.until(lambda: abs(f.il.bank) < 1.0, 10.0)
    t.step(3.0)
    assert t.worst_step(t.cmd) <= STEP_MAX
    assert t.worst_rate(t.bank) <= RATE_MAX


def test_engaged_in_a_bank_ap_rolls_level_at_the_roll_rate(database, level):
    f = Flight(database, heading=100.0, standin=Brisk, level=level)
    f.il.bank = 20.0
    f.write_sensors()
    f.write_sensors()
    t = Trace(f)
    f.press("AP")
    t.step(8.0)
    assert f.state()[:2] == (True, "ROL")
    assert abs(f.il.bank) < 1.0
    assert t.worst_rate(t.bank) <= RATE_MAX


def test_lvl_keeps_the_inner_loops_full_rate(database, level):
    """LVL is the recovery (4.6): the guidance computer puts no roll rate on it."""
    f = hdg_flight(database, level)
    t = Trace(f)
    f.set("HEADBUG", 90.0)
    t.until(lambda: f.il.bank > laws.bank_limit(110.0) - 0.5, 10.0)
    t.cmd, t.bank = [], []
    f.press("LVL")
    t.step(3.0)
    assert t.worst_step(t.cmd) > 10.0, "the command goes level at once"
    assert t.worst_rate(t.bank) > 2 * RATE
    assert abs(f.il.bank) < 1.0


def test_the_flight_director_alone_shows_the_slewed_roll(database, level):
    f = Flight(database, heading=0.0, standin=Brisk, level=level)
    f.set("HEADBUG", 0.0)
    f.press("FD")
    f.step(0.3)
    f.press("HDG")
    f.step(0.3)
    f.set("HEADBUG", 90.0)
    bars = []
    for _ in range(40):
        f.step()
        bars.append(f.r("FDROLL"))
    assert max(abs(b - a) for a, b in zip(bars, bars[1:])) <= RATE * DT + 0.05
    assert bars[-1] == pytest.approx(laws.bank_limit(110.0), abs=0.1)


def closing_time(database, level, tas):
    """Seconds a 20 deg HDG change takes from 8 deg to go to 3."""
    f = Flight(database, heading=0.0, standin=Brisk, level=level, tas=tas)
    f.set("HEADBUG", 0.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG shown")
    f.step(2.0)
    f.set("HEADBUG", 20.0)
    f.until(lambda: wrap(20.0 - f.il.heading) <= 8.0, 30.0, "8 deg to go")
    t0 = f.il.t
    f.until(lambda: wrap(20.0 - f.il.heading) <= 3.0, 30.0, "3 deg to go")
    assert f.r("APMISTRK") is False
    return f.il.t - t0


@pytest.mark.parametrize("tas", [100.0, 150.0])
def test_at_attitude_level_hdg_closes_on_the_same_time_at_any_speed(database, tas):
    """The guidance computer's own law banks for a turn rate (3.6.4), so the heading
    closes on ``laws.TURN_TAU_S`` at 100 KTAS as at 150. The fixed 1 deg per
    deg closed it in 4.9 s at 100 KTAS."""
    took = closing_time(database, "attitude", tas)
    assert took == pytest.approx(laws.TURN_TAU_S * math.log(8.0 / 3.0), abs=1.0), took


def test_at_target_level_the_roll_command_keeps_the_fixed_gain(database):
    """A provider that flies the target banks by its own law (ArduPlane's
    0.87 deg per deg). The roll command that shapes it keeps 1 deg per deg,
    so the provider's bank never steps up where the ramp ends (ROLLIN1)."""
    f = hdg_flight(database, "target")
    t = Trace(f)
    f.set("HEADBUG", 10.0)
    t.step(3.0)
    assert t.worst_step(t.cmd) <= STEP_MAX
    assert f.gc._turn_gain({"TAS": 100.0}) == laws.FD_BANK_GAIN


# --------------------------------------------------------------------------
# laws.shape_turn
# --------------------------------------------------------------------------
def test_shape_caught_up_sends_the_mode_target_at_its_limit():
    assert laws.shape_turn(90.0, 17.0, 10.0, 17.0, 17.0) == (90.0, 17.0)
    assert laws.shape_turn(12.0, 17.0, 10.0, 2.0, 2.0) == (12.0, 17.0)


def test_shape_rolling_in_limits_the_bank_to_the_ramp():
    deg, bank = laws.shape_turn(90.0, 17.0, 0.0, 4.0, 17.0)
    assert deg == 90.0
    assert bank == pytest.approx(4.0 + RATE * laws.ROLL_LEAD_S)
    assert laws.shape_turn(90.0, 17.0, 0.0, 0.0, 17.0)[1] == laws.ROLL_FLOOR_DEG


def test_shape_rolling_back_aims_on_the_rolls_side():
    # Banked 10 right, the target now left: an aim right of the heading.
    deg, bank = laws.shape_turn(300.0, 17.0, 0.0, 10.0, -17.0)
    assert deg == pytest.approx(laws.AIM_PER_DEG * 10.0)
    assert bank == pytest.approx(10.0 + RATE * laws.ROLL_LEAD_S)
    # Rolling out to a track already reached: the same.
    deg, bank = laws.shape_turn(45.0, 17.0, 45.0, -8.0, 0.0)
    assert deg == pytest.approx(45.0 - laws.AIM_PER_DEG * 8.0)
