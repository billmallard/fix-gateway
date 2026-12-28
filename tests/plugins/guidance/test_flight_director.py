"""The flight director alone, and the autopilot engaging into its modes
(FGCFD, AER-8622; fix-gateway#622; doc/flight_guidance.md sections 4.2, 5,
6 and 7.2).

With the autopilot off, the stand-in's airplane is hand-flown: a pilot who
rolls toward FDROLL and pitches toward FDPITCH, so a mode test passes only
if the bars from the guidance computer's own laws fly the airplane where the mode says. Engaged,
the stand-in flies as in test_guidance.py.
"""

import math

import pytest

from fixgw.plugins.guidance import laws
from tests.plugins.guidance.test_guidance import Flight
from tests.standin_inner_loop import FT_TO_M, G_MPS2, KT_TO_MPS, StandIn


class HandFlown(StandIn):
    """The stand-in's airplane, flown by hand to the bars while the inner
    loop is off. Its flight path is its pitch: no angle of attack."""

    hand = True
    PITCH_RATE = 2.0        # deg/s toward the bar

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.pitch_set = False
        self.followed = 0   # cycles flown to a fresh bar

    def step(self, dt):
        super().step(dt)
        if not self.engaged:
            self._hand(dt)

    def _bar(self, key):
        item = self.parent.db_get_item(key)
        value, _ann, old, bad, fail, _sec = item.value
        return None if (not item.written or old or bad or fail) else value

    def _hand(self, dt):
        """Its accelerometer reads the pull the hands fly, as engaged
        (``_load_from``): at 1 g the guidance computer's air-data check,
        which runs with the flight director alone (FDAIR1), read a climb
        with no pull as a frozen static."""
        vs0 = self.vs_fpm
        self._fly_hand(dt)
        self._load_from(vs0, dt)

    def _fly_hand(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        if not self.pitch_set:
            self.pitch_cmd = math.degrees(math.atan(self.vs_fpm / 60.0 * FT_TO_M / v))
            self.pitch_set = True
        roll, pitch = self._bar("FDROLL"), self._bar("FDPITCH")
        if not (self._bar("FDENG") and roll is not None and pitch is not None):
            roll, pitch = self.bank, self.pitch_cmd     # no bars: hold
        else:
            self.followed += 1
        r = self.ROLL_RATE * dt
        self.bank += max(-r, min(r, roll - self.bank))
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        p = self.PITCH_RATE * dt
        self.pitch_cmd += max(-p, min(p, pitch - self.pitch_cmd))
        self.vs_fpm = v * math.tan(math.radians(self.pitch_cmd)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt


@pytest.fixture
def flight(database, level):
    def make(**kw):
        kw.setdefault("standin", HandFlown)
        kw.setdefault("level", level)
        return Flight(database, **kw)
    return make


def fd_on(f):
    f.press("FD")
    f.until(lambda: f.r("FDENG"), 1.0, "FD on")


def engaged_lines(f):
    return [line for line in f.lines if line.split()[1:2] == ["ENG"]]


# --------------------------------------------------------------------------
# FD on alone (sections 4.2, 5)
# --------------------------------------------------------------------------
def test_fd_alone_comes_on_in_rol_and_vs_at_the_current_rate(flight, database):
    f = flight(alt=5000.0, vs=480.0)
    f.set("ALTSEL", 8000)
    fd_on(f)
    f.step(0.3)
    assert (f.r("FDENG"), f.r("APENG")) == (True, False)
    assert (f.r("APLAT"), f.r("APVERT"), f.r("APVERTARM")) == ("ROL", "VS", "ALT")
    assert f.r("VSSEL") == 500, "the current rate, to 100 fpm, as AP engages (D2)"
    assert f.lines == [], "the inner loop is never asked"
    assert database.get_raw_item("FDROLL").writers == ["guidance"]
    assert database.get_raw_item("FDPITCH").writers == ["guidance"]
    assert f.r("FDPITCH") == pytest.approx(f.r("PITCH"), abs=0.5), "on the rate it has"


def test_fd_alone_rol_commands_wings_level_then_holds_the_track(flight):
    f = flight(heading=100.0)
    f.il.bank = 20.0
    f.write_sensors()
    f.step(0.2)
    fd_on(f)
    f.step(0.1)
    # Toward wings level at the roll rate, from the bank it had (ROLLIN1).
    assert 20.0 - 2 * laws.ROLL_RATE_DPS * 0.1 <= f.r("FDROLL") < 20.0, "rolling level"
    f.step(20.0 / laws.ROLL_RATE_DPS)
    assert f.r("FDROLL") == pytest.approx(0.0, abs=0.5), "wings level"
    f.until(lambda: f.gc.trk_hold is not None, 10.0, "rolled out")
    held = f.gc.trk_hold
    f.step(30.0)
    assert abs(laws.wrap180(f.il.heading - held)) < 1.0
    assert abs(f.il.bank) < 1.0
    assert f.il.followed > 0


def test_fd_alone_hdg_flies_the_bug_by_the_bars(flight):
    f = flight(heading=0.0, magvar=-10.0)
    f.set("HEADBUG", 90.0)
    fd_on(f)
    f.press("HDG")
    f.step(0.2)
    assert f.r("APLAT") == "HDG", "taken at once: no inner loop to take it"
    bank = laws.bank_limit(110.0)
    assert 0.0 < f.r("FDROLL") <= 2 * laws.ROLL_RATE_DPS * 0.2, "right, at the roll rate"
    f.step(bank / laws.ROLL_RATE_DPS)
    assert f.r("FDROLL") == pytest.approx(bank, abs=0.01), "right, to the bank limit"
    # 90 magnetic with 10 deg east variation is 100 true.
    f.until(lambda: abs(laws.wrap180(f.il.heading - 100.0)) < 2.0
            and abs(f.il.bank) < 2.0, 60.0, "on the bug")
    f.step(20.0)
    assert abs(laws.wrap180(f.il.heading - 100.0)) < 2.0
    assert f.lines == []


def test_fd_alone_vs_flies_the_selected_rate(flight):
    f = flight(alt=5000.0)
    f.set("ALTSEL", 9000)
    fd_on(f)
    assert f.r("APVERT") == "VS"
    f.set("VSSEL", 700)
    f.step(0.2)
    # Nose up at once, without the step: ATTLAW1's bars move toward a new
    # rate at its acceleration limit.
    assert f.r("FDPITCH") > f.r("PITCH") + 0.5, "nose up for the climb"
    f.until(lambda: abs(f.il.vs_fpm - 700.0) < 50.0, 20.0, "700 fpm")
    f.step(20.0)
    assert abs(f.il.vs_fpm - 700.0) < 50.0
    f.set("VSSEL", -500)
    f.until(lambda: abs(f.il.vs_fpm + 500.0) < 50.0, 30.0, "-500 fpm")


def test_fd_alone_captures_altsel_and_holds_it(flight):
    f = flight(alt=5000.0, vs=500.0)
    f.set("ALTSEL", 5600)
    fd_on(f)
    f.until(lambda: f.r("APALTCAP"), 120.0, "the capture")
    assert f.r("APVERTARM") == "", "capturing: no longer armed"
    f.until(lambda: f.r("APVERT") == "ALT" and not f.r("APALTCAP"), 120.0, "ALT")
    assert f.r("APALTREF") == 5600
    top = f.il.alt_ft
    for _ in range(300):
        f.step()
        top = max(top, f.il.alt_ft)
    assert top < 5600 + 50.0, "the capture's overshoot"
    assert abs(f.il.alt_ft - 5600.0) < 20.0


def test_fd_alone_alt_holds_the_altitude_at_the_press(flight):
    f = flight(alt=5000.0, vs=480.0)
    f.set("ALTSEL", 9000)
    fd_on(f)
    f.step(5.0)
    f.press("ALT")
    f.step(0.2)
    ref = f.r("APALTREF")
    assert f.r("APVERT") == "ALT" and ref == laws.round_to(ref, 10)
    f.step(40.0)
    assert abs(f.il.alt_ft - ref) < 20.0
    assert abs(f.il.vs_fpm) < 50.0


def test_fd_alone_lvl_still_engages_the_autopilot(flight):
    f = flight()
    fd_on(f)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert (f.r("APLAT"), f.r("APVERT"), f.r("FDENG")) == ("LVL", "LVL", True)


def test_fd_pressed_again_turns_it_off_and_the_bars_go_old(flight, database):
    f = flight()
    fd_on(f)
    f.step(0.5)
    f.press("FD")
    f.step(0.2)
    assert (f.r("FDENG"), f.r("APLAT"), f.r("APVERT")) == (False, "", "")
    stamp = database.get_raw_item("FDPITCH").timestamp
    f.step(1.2)
    assert database.get_raw_item("FDPITCH").timestamp == stamp, "not rewritten: goes old"


def test_a_mode_with_neither_ap_nor_fd_on_is_refused(flight):
    f = flight()
    f.set("HEADBUG", 90.0)
    f.press("HDG")
    f.step(0.2)
    assert f.r("APMSG") == "HDG refused: engage AP or FD first"
    assert f.r("APLAT") == ""


def test_fd_is_refused_with_no_attitude(flight, database):
    f = flight()
    f.sensors = False
    database.get_raw_item("PITCH").timestamp -= 5.0
    f.press("FD")
    f.step(0.2)
    assert f.r("FDENG") is False
    assert f.r("APMSG") == "No attitude: FD not available (PITCH)"


def test_fd_with_no_true_airspeed_shows_no_bars_and_says_so(flight, database):
    f = flight()
    fd_on(f)
    f.step(0.5)
    f.write_sensors, keep = (lambda: None), f.write_sensors
    database.get_raw_item("TAS").timestamp -= 5.0
    stamp = database.get_raw_item("FDPITCH").timestamp
    for _ in range(12):
        keep_tas = database.get_raw_item("TAS")
        for k in ("ROLL", "PITCH", "TRACK", "HEAD", "ALT", "VS"):
            database.write(k, database.read(k)[0])
        f.il.step(0.1)
        f.gc.tick()
    assert keep_tas.value[2], "TAS old"
    assert f.r("FDENG") is True
    assert f.r("APMSG") == "FD: no command"
    assert database.get_raw_item("FDPITCH").timestamp == stamp, "no bar from a stale law"
    f.write_sensors = keep


def test_fd_alone_needs_no_independent_monitor(flight, database):
    # The flight controller as the AHRS refuses AP (section 7.2); the
    # flight director alone asks no inner loop, so it is not refused.
    f = flight()
    database.get_raw_item("ILENG").writers.append("mavlink")
    database.get_raw_item("ROLL").writers.append("mavlink")
    fd_on(f)
    f.set("HEADBUG", 90.0)
    f.press("HDG")
    f.step(0.2)
    assert f.r("APLAT") == "HDG"
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Monitor not independent: ROLL from the inner loop"


def test_fd_can_be_turned_off_with_the_inner_loop_gone(flight, database):
    f = flight()
    fd_on(f)
    database.get_raw_item("ILENG").timestamp -= 5.0
    database.get_raw_item("ILCAPS").timestamp -= 5.0
    f.il.enabled = False            # the inner loop silent
    f.step(0.2)
    assert f.r("APCAPS") == "DISC"
    assert f.r("FDENG") is True, "the bars need no inner loop"
    f.press("FD")
    f.step(0.2)
    assert f.r("FDENG") is False


# --------------------------------------------------------------------------
# The autopilot and the flight director (sections 4.2, 5; para 27a(6))
# --------------------------------------------------------------------------
def test_ap_engages_into_the_fds_hdg_and_vs_with_their_targets(flight):
    f = flight(alt=5000.0, heading=0.0)
    f.set("ALTSEL", 9000)
    f.set("HEADBUG", 90.0)
    fd_on(f)
    f.press("HDG")
    f.set("VSSEL", 700)
    f.step(10.0)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert (f.r("APLAT"), f.r("APVERT"), f.r("APVERTARM")) == ("HDG", "VS", "ALT")
    assert f.r("VSSEL") == 700, "the FD's target, not re-taken from the airplane"
    assert f.il.lat.verb == "HDG" and f.il.lat.values[0] == pytest.approx(90.0, abs=1.0)
    assert f.il.vert.verb == "VS" and f.il.vert.values[0] == 700
    assert len(engaged_lines(f)) == 1
    f.until(lambda: abs(laws.wrap180(f.il.heading - 90.0)) < 2.0, 60.0, "the bug")


def test_ap_engages_into_the_fds_capture_without_dropping_it(flight):
    f = flight(alt=5000.0, vs=500.0)
    f.set("ALTSEL", 5600)
    fd_on(f)
    f.until(lambda: f.r("APALTCAP"), 120.0, "the capture")
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert f.r("APALTCAP") is True and f.r("APVERT") == "VS"
    assert f.il.vert.values[1] == 5600, "the capture's limit"
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "ALT")
    assert f.r("APALTREF") == 5600


def test_ap_engages_into_the_fds_alt_at_its_reference(flight):
    f = flight(alt=5000.0, vs=300.0)
    f.set("ALTSEL", 9000)
    fd_on(f)
    f.press("ALT")
    f.step(0.2)
    ref = f.r("APALTREF")
    f.step(10.0)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert (f.r("APVERT"), f.r("APALTREF")) == ("ALT", ref)
    assert f.il.vert.verb == "ALT" and f.il.vert.values[0] == ref


def test_ap_with_the_fd_off_still_engages_rol_and_vs_and_brings_the_fd_on(flight):
    f = flight(alt=5000.0, vs=480.0, standin=StandIn)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert (f.r("APLAT"), f.r("APVERT"), f.r("VSSEL")) == ("ROL", "VS", 500)
    assert f.r("FDENG") is True


def test_fd_stays_on_while_the_autopilot_is_engaged(flight):
    f = flight(standin=StandIn)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.press("FD")
    f.step(0.2)
    assert f.r("FDENG") is True
    assert f.r("APMSG") == "FD stays on while AP is engaged"


def test_fd_stays_on_in_its_modes_after_the_pilots_disconnect(flight):
    f = flight(heading=0.0)
    f.set("HEADBUG", 60.0)
    fd_on(f)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG")
    f.step(2.0)
    f.press("DISC")
    f.step(0.3)
    assert (f.r("APENG"), f.r("FDENG"), f.r("APLAT"), f.r("APVERT")) == (False, True, "HDG", "VS")
    assert f.r("APDISCSRC") == "PILOT"
    f.until(lambda: abs(laws.wrap180(f.il.heading - 60.0)) < 2.0, 60.0,
            "hand-flown to the bug on the bars")


def test_fd_stays_on_after_an_automatic_disconnect(flight):
    f = flight()
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.il.takeover("RC override")
    f.step(0.5)
    assert (f.r("APENG"), f.r("FDENG"), f.r("APLAT")) == (False, True, "ROL")
    assert f.r("APDISCSRC") == "AUTO"
    before = f.il.followed
    f.step(1.0)
    assert f.il.followed > before, "the bars keep coming, from the guidance computer's laws"


def test_an_engage_not_taken_leaves_the_fd_in_its_modes(flight):
    from tests.plugins.guidance.test_guidance import NeverEngages

    class HandNever(HandFlown, NeverEngages):
        pass

    f = flight(standin=HandNever)
    f.set("HEADBUG", 30.0)
    fd_on(f)
    f.press("HDG")
    f.press("AP")
    f.step(3.0)
    assert (f.r("APENG"), f.r("FDENG"), f.r("APLAT")) == (False, True, "HDG")
    assert "AP not taken" in f.r("APMSG")


# --------------------------------------------------------------------------
# The comparison (section 7.2's last row; FHA AP-5)
# --------------------------------------------------------------------------
class WrongBars(StandIn):
    """Flies right, and reports a roll command 15 deg off: the bars it would
    draw are wrong, and only the comparison sees it."""

    def publish(self):
        super().publish()
        if self.engaged:
            self.parent.db_write("ILROLL", round(self.roll_cmd + 15.0, 2))


def wrong_bars_said(level):
    """What sees WrongBars: FGCFD's comparison at target level; at attitude
    level that row compares one law with itself, and the attitude row sees
    the airplane 15 deg off the command it reports (9.11 item 4)."""
    if level == "attitude":
        return lambda m: m.startswith("ROL mistrack: bank ") and m.endswith(" from its command")
    return lambda m: m == "ROL mistrack: roll command 15 deg from the FD law's"


def test_the_inner_loops_command_far_from_the_fd_law_is_a_mistrack(flight, level):
    f = flight(standin=WrongBars)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.until(lambda: f.gc.status["mistracks"], 5.0, "a mistrack")
    assert len(f.gc.status["mistracks"]) == 1, f.gc.status["mistracks"]
    assert wrong_bars_said(level)(f.gc.status["mistracks"][0]), f.gc.status["mistracks"]
    assert f.r("APENG") is True, "a mistrack never disengages (7.2)"


def test_a_flight_with_turns_and_a_capture_raises_no_comparison(flight):
    f = flight(alt=5000.0, standin=StandIn)
    f.set("ALTSEL", 6000)
    f.set("HEADBUG", 120.0)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.press("HDG")
    f.set("VSSEL", 800)                     # VS follows the box
    f.until(lambda: f.r("APVERT") == "ALT" and not f.r("APALTCAP"), 180.0, "ALT")
    f.set("HEADBUG", 300.0)
    f.step(60.0)
    assert not [m for m in f.gc.status["mistracks"] if "FD law" in m], f.gc.status["mistracks"]


def test_vssel_is_written_on_fd_on_and_never_on_engaging_into_the_fds_vs(flight):
    f = flight(alt=5000.0, vs=480.0)
    writes = []
    put = f.gc.parent.db_write

    def counting(key, value):
        if key == "VSSEL":
            writes.append(value)
        put(key, value)

    f.gc.parent.db_write = counting
    f.set("ALTSEL", 9000)
    fd_on(f)                                # 4: FD pressed to turn it on
    assert writes == [500]
    f.set("VSSEL", 700)
    f.set("HEADBUG", 40.0)
    f.press("HDG")
    f.step(5.0)
    f.press("AP")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.step(5.0)
    f.press("DISC")
    f.step(5.0)
    assert writes == [500], "no VSSEL write without one of the four requests"
