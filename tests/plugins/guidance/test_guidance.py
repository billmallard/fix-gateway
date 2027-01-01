"""The guidance computer, stage 1 (SITLAP1, AER-8434; doc/flight_guidance.md).

Every mode is flown against the stand-in inner loop (tests/standin_inner_loop.py)
through the IL* keys, with the EFIS's sensors written from the stand-in's
airplane by a writer of their own, as an independent AHRS and air data
computer would. The pilot asks only on APCMD and sets HEADBUG, ALTSEL and
VSSEL, as the Tessera AUTOPILOT page and the pyEfis controls do.
"""

import logging

import pytest

import fixgw.plugin as plugin_base
from fixgw import autopilot, inner_loop
from fixgw.plugins.guidance import computer as gc
from fixgw.plugins.guidance.computer import Guidance
from tests.standin_inner_loop import StandIn

DT = 0.1


class Parent(plugin_base.PluginBase):
    """The plugin's database API on the real database."""

    def __init__(self, name):
        super().__init__(name, {}, {})
        self.log = logging.getLogger("test.%s" % name)


class Flight:
    """The stand-in, the sensors written from it, and the guidance computer,
    stepped together on the stand-in's clock."""

    def __init__(self, database, heading=0.0, alt=5000.0, vs=0.0, tas=110.0,
                 magvar=0.0, standin=StandIn, config=None, sensors=True, level=None):
        self.db = database
        self.magvar = magvar
        self.il = standin(Parent("standin"), heading=heading, alt_ft=alt, tas_kt=tas,
                          level=level)
        self.il.vs_fpm = vs
        self.sensors = sensors
        self.frozen = set()         # sensor keys a test has stopped writing
        self.write_sensors()
        self.write_sensors()        # the first-message rule: two writes
        self.il.publish()
        self.gc = Guidance(Parent("guidance"), config or {}, clock=lambda: self.il.t)
        assert self.gc.enabled
        self.lines = []             # every ILCMD the guidance computer wrote
        database.callback_add("test", "ILCMD", lambda k, v, u: self.lines.append(v[0]), None)
        self.cmds = []              # every ILPCMD and ILRCMD: (key, value, model time)
        for key in ("ILPCMD", "ILRCMD"):
            database.callback_add("test", key,
                                  lambda k, v, u: self.cmds.append((k, v[0], self.il.t)), None)
        self.step(0.2)              # the computer sees each input written twice

    def write_sensors(self):
        if not self.sensors:
            return
        il = self.il

        def w(key, value):
            if key not in self.frozen:
                self.db.write(key, value)

        w("ROLL", round(il.bank, 2))
        hand = getattr(il, "hand", False)       # hand-flown to the bars (FGCFD)
        w("PITCH", round(il.pitch_cmd if il.engaged or hand else 0.0, 2))
        w("TRACK", round(il.heading % 360.0, 2))
        w("HEAD", round((il.heading + self.magvar) % 360.0, 2))
        w("ALT", round(il.alt_ft, 1))
        w("VS", round(il.vs_fpm, 1))
        w("TAS", il.tas_kt)
        # IAS is TAS at the stand-in's sea level unless a test sets ``ias``.
        w("IAS", il.tas_kt if getattr(self, "ias", None) is None else self.ias)
        w("MAGVAR", self.magvar)
        if hasattr(il, "load"):
            w("ANORM", round(il.load, 3))       # its accelerometer (ATTLAW2's air-data check)

    def step(self, seconds=DT):
        for _ in range(max(1, int(round(seconds / DT)))):
            self.il.step(DT)
            self.write_sensors()
            self.gc.tick()

    def until(self, cond, limit_s, what=""):
        t = 0.0
        while not cond():
            assert t < limit_s, "not within %g s: %s" % (limit_s, what)
            self.step()
            t += DT
        return t

    def press(self, verb):
        line = self.db.read("APCMD")[0].split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.db.write("APCMD", "%d %s" % (seq + 1, verb))

    def set(self, key, value):
        self.db.write(key, value)

    def r(self, key):
        return self.db.read(key)[0]

    def state(self):
        return (self.r("APENG"), self.r("APLAT"), self.r("APVERT"))

    def engage(self, verb="AP"):
        self.press(verb)
        self.until(lambda: self.r("APENG"), 3.0, "engaged")


@pytest.fixture
def flight(database, level):
    def make(**kw):
        kw.setdefault("level", level)
        return Flight(database, **kw)
    return make


# --------------------------------------------------------------------------
# Engage (sections 4.1, 4.2; D2)
# --------------------------------------------------------------------------
def test_ap_engages_in_rol_and_vs_at_the_current_rate_synced_to_vssel(flight):
    f = flight(vs=480.0)
    f.set("ALTSEL", 8500)
    f.engage()
    assert f.state() == (True, "ROL", "VS")
    assert f.r("VSSEL") == 500
    assert f.r("APVERTARM") == "ALT"
    assert f.r("FDENG") is True
    assert f.il.lat.verb == "TRK" and f.il.vert.verb == "VS"
    assert f.il.vert.values == (500, 8500)


def test_ap_is_not_shown_engaged_before_the_inner_loop_takes_it(flight):
    f = flight()
    f.press("AP")
    f.gc.tick()                     # the request: ENG and targets sent
    assert f.r("APENG") is False
    assert any(line.endswith("ENG") for line in f.lines)
    f.step(0.3)
    assert f.r("APENG") is True


def test_ap_with_no_altsel_ahead_arms_nothing(flight):
    f = flight(vs=-480.0)
    f.set("ALTSEL", 8500)
    f.engage()
    assert f.r("VSSEL") == -500
    assert f.r("APVERTARM") == ""
    assert f.il.vert.values == (-500, -1000)


def test_ap_level_engages_vs_0_holding_the_altitude(flight):
    f = flight(vs=20.0, alt=4996.0)
    f.engage()
    assert f.r("VSSEL") == 0
    assert str(f.il.vert) == "VS 0 5000"


def test_ap_out_of_limits_is_refused_with_use_lvl(flight):
    f = flight()
    f.il.bank = 50.0
    f.write_sensors()
    f.write_sensors()
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Out of limits: use LVL"


class NeverEngages(StandIn):
    """Takes ENG and never engages: an inner loop that answers and does
    nothing."""

    def _act(self, request):
        if getattr(request, "verb", None) == "ENG":
            return
        super()._act(request)


def test_an_engage_the_inner_loop_never_takes_is_refused_and_disengaged(flight):
    f = flight(standin=NeverEngages)
    f.press("AP")
    f.step(2.5)
    assert f.r("APENG") is False
    assert f.r("APMSG").startswith("AP not taken")
    assert any(line.endswith("DISENG") for line in f.lines)


# --------------------------------------------------------------------------
# The level of each axis, picked at engage and fixed (section 3.6.3)
# --------------------------------------------------------------------------
def test_the_level_of_each_axis_is_picked_at_engage(flight, level):
    f = flight()
    f.engage()
    assert f.gc.levels == (level, level)
    attitude = level == inner_loop.ATTITUDE
    n = len(f.cmds)
    f.step(1.0)
    assert (len(f.cmds) > n) is attitude        # the command goes only at attitude level


def other_level_caps(f, level):
    words = ("PATT", "RATT")
    if level == inner_loop.ATTITUDE:
        return tuple(c for c in f.il.CAPS if c not in words)
    return f.il.CAPS + words


def test_a_level_changed_on_an_engaged_axis_is_an_automatic_disconnect(flight, level):
    """Never a hand-over in flight: the laws flying the airplane would change
    under the pilot."""
    f = flight()
    f.engage()
    f.step(1.0)
    f.il.offer(other_level_caps(f, level))
    f.step(0.3)
    assert f.r("APENG") is False
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Inner loop changed"
    assert any(line.endswith("DISENG") for line in f.lines)


def test_another_inner_loop_taking_the_keys_is_an_automatic_disconnect(flight):
    f = flight()
    f.engage()
    autopilot.release(inner_loop.INNER_LOOP_KEYS, f.il)
    autopilot.claim(inner_loop.INNER_LOOP_KEYS, "other", object())
    f.step(0.3)
    assert f.r("APENG") is False
    assert f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Inner loop changed"


def test_the_level_offered_while_disengaged_may_change(flight, level):
    f = flight()
    f.il.offer(other_level_caps(f, level))
    f.step(0.3)
    f.engage()
    other = inner_loop.TARGET if level == inner_loop.ATTITUDE else inner_loop.ATTITUDE
    assert f.gc.levels == (other, other)
    f.step(2.0)
    assert f.r("APENG") is True


# --------------------------------------------------------------------------
# HDG (section 4.3)
# --------------------------------------------------------------------------
def test_hdg_flies_the_bug_through_two_turns(flight):
    f = flight(heading=0.0)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG shown")
    f.until(lambda: abs(((f.il.heading - 90.0 + 180) % 360) - 180) < 2.0, 90.0, "090")
    assert f.il.lat.values[1] == pytest.approx(16.9, abs=0.2)   # standard rate at 110 KTAS
    f.set("HEADBUG", 300.0)
    f.until(lambda: abs(((f.il.heading - 300.0 + 180) % 360) - 180) < 2.0, 120.0, "300")
    assert f.state() == (True, "HDG", "VS")


def test_hdg_is_sent_true_with_a_large_variation(flight):
    # MAGVAR is positive west: MAG = TRUE + VAR. A bug of 090 magnetic with
    # 20 deg west is 070 true; ArduPilot navigates in true (section 3.1).
    f = flight(heading=50.0, magvar=20.0)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.step(0.5)
    assert str(f.il.lat).startswith("HDG 70.0 ")
    f.until(lambda: abs(f.r("HEAD") - 90.0) < 2.0, 60.0, "090 magnetic")


def test_a_bug_turned_past_180_turns_the_way_it_moved(flight):
    f = flight(heading=0.0)
    f.set("HEADBUG", 0.0)
    f.engage()
    f.press("HDG")
    f.step(1.0)
    for bug in range(10, 230, 10):      # the knob turned right, 220 deg
        f.set("HEADBUG", float(bug))
        f.step(0.1)
    banks = []
    for _ in range(100):
        f.step()
        banks.append(f.il.bank)
    assert min(banks) > -0.5, "turned left, the short way"
    assert max(banks) > 10.0
    f.until(lambda: abs(((f.il.heading - 220.0 + 180) % 360) - 180) < 2.0, 120.0, "220")


def test_hdg_pressed_in_hdg_cancels_to_rol(flight):
    f = flight()
    f.set("HEADBUG", 30.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "ROL", 3.0)
    assert f.il.lat.verb == "TRK"


def test_hdg_with_no_heading_bug_is_refused(flight):
    f = flight()
    f.engage()
    f.press("HDG")
    f.step(0.5)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "HDG refused: no heading bug"


class IgnoresHeading(StandIn):
    """Acknowledges nothing and never holds an HDG target: the request goes
    unanswered, as a command ACCEPTED and dropped would."""

    def _act(self, request):
        if getattr(request, "verb", None) == "HDG":
            return
        super()._act(request)


def test_a_heading_the_inner_loop_never_takes_is_refused_and_not_shown(flight):
    f = flight(standin=IgnoresHeading)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    shown = []
    for _ in range(30):
        f.step()
        shown.append(f.r("APLAT"))
    assert "HDG" not in shown
    assert f.r("APMSG") == "HDG not taken by the inner loop"
    assert f.r("APLAT") == "ROL"
    assert f.il.lat.verb == "TRK", "the ROL target is sent again"


class EchoesButWontTurn(StandIn):
    """Echoes every target and never banks: AFC8's param3 = 0 heading,
    ACCEPTED and flown at 0.3 deg. At attitude level, a bank command
    echoed as flown and never flown."""

    BANK_GAIN = 0.0
    BANK_FLOWN = 0.0


def test_a_heading_echoed_but_never_flown_is_a_mistrack(flight, level):
    f = flight(standin=EchoesButWontTurn)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.until(lambda: "HDG mistrack: no bank toward the target" in f.gc.status["mistracks"],
            7.0, "a mistrack")
    if level == inner_loop.TARGET:
        # FGCFD: the inner loop's 0 deg roll command against the FD law's
        # bank limit is said first, at 3 s (section 7.2's last row).
        assert f.gc.status["mistracks"][0] == "HDG mistrack: roll command 17 deg from the FD law's"
    else:
        # At attitude level that row is empty: the command flown is the FD
        # law's (section 9.11). The response check alone sees it.
        assert f.gc.status["mistracks"][0] == "HDG mistrack: no bank toward the target"
    assert f.r("APENG") is True, "a mistrack never disengages (7.2)"


# --------------------------------------------------------------------------
# VS, ALT and the capture (section 4.4)
# --------------------------------------------------------------------------
def test_vs_to_altsel_captures_without_passing_it(flight):
    f = flight(alt=5000.0)
    f.set("ALTSEL", 6000)
    f.engage()                      # VS 0, the engage default (D2)
    f.set("VSSEL", 700)             # the VS box: VS follows it
    f.until(lambda: f.il.vert is not None and f.il.vert.values[0] == 700, 3.0)
    caps, limits, alts = [], set(), []
    for _ in range(int(240 / DT)):
        f.step()
        caps.append(f.r("APALTCAP"))
        if f.il.vert.verb == "VS":
            limits.add(f.il.vert.values[1])
        alts.append(f.il.alt_ft)
        if f.r("APVERT") == "ALT" and not f.r("APALTCAP"):
            break
    assert True in caps
    assert limits == {6000}, "the target never passes ALTSEL"
    assert f.r("APVERT") == "ALT" and f.r("APALTREF") == 6000
    f.step(31.0)
    over = max(alts + [f.il.alt_ft]) - 6000
    assert over < 50.0, over
    assert f.gc.status["captures"], "the overshoot is measured"


@pytest.mark.parametrize("moved", [False, True])
def test_a_vs_descent_to_the_mda_levels_there_unless_altsel_moves_above(flight, moved):
    """GM-11 (pyEfis docs/going_missed_spike.md section 6), this side of it:
    VS -700 toward ALT SEL = the MDA (KTRI RNAV 09, 2120 ft) levels at the
    MDA. pyEfis's Fly the missed leaves ALT SEL there while descending
    (GOMISS5, pyEfis tests/flightplan/test_missed_altsel.py); *moved* is the
    fill the spike designed out, ALT SEL set to 4600 during the descent:
    nothing ahead to capture, and the descent goes on through the MDA."""
    f = flight(alt=2900.0)
    f.set("ALTSEL", 2120)
    f.engage()
    f.set("VSSEL", -700)
    f.until(lambda: f.il.vert is not None and f.il.vert.values == (-700, 2120), 3.0)
    if moved:
        f.step(20.0)                # still descending, well above the MDA
        assert f.il.alt_ft > 2400
        f.set("ALTSEL", 4600)
    f.step(120.0)
    if moved:
        assert f.il.alt_ft < 2120 - 300, "the hazard: through the MDA"
        assert f.r("APVERT") == "VS" and f.r("APVERTARM") != "ALT"
    else:
        assert f.r("APVERT") == "ALT" and f.r("APALTREF") == 2120
        assert abs(f.il.alt_ft - 2120) < 50.0, f.il.alt_ft


def test_the_capture_rate_falls_as_the_airplane_nears_altsel(flight):
    f = flight(alt=5000.0)
    f.set("ALTSEL", 5500)
    f.engage()
    f.set("VSSEL", 1000)
    rates = []
    f.until(lambda: f.r("APALTCAP"), 120.0, "capture")
    while f.r("APALTCAP"):
        f.step()
        rates.append(f.il.vert.values[0])
    assert rates[0] <= 1000 and rates[-1] < rates[0]


def test_a_new_altsel_during_the_capture_cancels_it(flight):
    f = flight(alt=5000.0)
    f.set("ALTSEL", 5500)
    f.engage()
    f.set("VSSEL", 800)
    f.until(lambda: f.r("APALTCAP"), 120.0, "capture")
    f.set("ALTSEL", 7000)
    f.step(0.6)                     # the next 2 Hz send, whatever its phase
    assert f.r("APALTCAP") is False
    assert f.r("APVERT") == "VS" and f.r("APVERTARM") == "ALT"
    assert f.il.vert.values == (800, 7000)


def test_another_vertical_mode_is_refused_during_the_capture_but_alt(flight):
    f = flight(alt=5000.0)
    f.set("ALTSEL", 5500)
    f.engage()
    f.set("VSSEL", 800)
    f.until(lambda: f.r("APALTCAP"), 120.0, "capture")
    f.press("VS")
    f.step(0.3)
    assert f.r("APMSG") == "VS refused: capturing ALT SEL"
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT" and not f.r("APALTCAP"), 3.0)


def test_alt_holds_the_current_altitude_to_10_ft_not_altsel(flight):
    f = flight(alt=6123.0)
    f.set("ALTSEL", 9000)
    f.engage()
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0)
    assert f.r("APALTREF") == 6120
    assert str(f.il.vert) == "ALT 6120"


def test_vs_with_vssel_unset_is_refused(flight, database):
    f = flight(alt=6000.0, vs=0.0)
    f.engage()
    f.set("VSSEL", 0)
    f.press("VS")
    f.step(0.3)
    # In VS 0 already: VS cancels to the engage default.
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0)
    f.set("VSSEL", 0)
    f.press("VS")
    f.step(0.3)
    assert f.r("APMSG") == "VS refused: no vertical speed set"


# --------------------------------------------------------------------------
# The vertical-speed limits (VSLIM1; section 9.11 item 2)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("entered, held, said", [
    (-6000, -2500, "VS limited to 2,500 fpm down"),
    (-2501, -2500, "VS limited to 2,500 fpm down"),
    (4001, 4000, "VS limited to 4,000 fpm up"),
    (30000, 4000, "VS limited to 4,000 fpm up"),
])
def test_a_vssel_past_either_limit_is_written_back_at_it_and_said(flight, entered, held, said):
    """An extreme entry is never carried: the key holds the limit, the
    target sent is the limit's, and the pilot is told."""
    f = flight(alt=6000.0)
    f.set("ALTSEL", 30000 if held > 0 else 1000)
    f.engage()                      # in VS, at the current rate
    f.set("VSSEL", entered)
    f.step(1.0)                     # two sends
    assert f.r("VSSEL") == held
    assert f.r("APMSG") == said
    assert f.il.vert.verb == "VS" and f.il.vert.values[0] == held
    assert all(abs(int(line.split()[2])) <= abs(held) for line in f.lines if " VS " in line)


def test_a_vssel_inside_the_limits_is_never_written(flight):
    f = flight(alt=6000.0)
    f.engage()
    for rate in (-2500, 4000, -100):
        f.set("VSSEL", rate)
        f.step(0.5)
        assert f.r("VSSEL") == rate
        assert not str(f.r("APMSG")).startswith("VS limited")


def test_an_entry_past_the_limit_is_held_with_the_autopilot_off(flight):
    f = flight(alt=6000.0)
    f.set("VSSEL", -9000)
    f.step(0.2)
    assert f.r("VSSEL") == -2500
    assert f.r("APMSG") == "VS limited to 2,500 fpm down"


def test_a_vs_engage_past_the_limit_engages_at_it_and_says_so(flight):
    f = flight(vs=-3180.0, alt=9000.0)
    f.engage()
    assert f.r("VSSEL") == -2500
    assert f.il.vert.values == (-2500, -1000)
    assert f.r("APMSG") == "VS limited to 2,500 fpm down"


def test_every_vertical_target_is_held_inside_the_limits(flight):
    """The speed protection's bound and any later mode's rate pass the same
    hold as the selection (``_limit_target``)."""
    f = flight()
    lt = f.gc._limit_target
    assert lt(inner_loop.Target("VS", (-3000, -1000))) == inner_loop.Target("VS", (-2500, -1000))
    assert lt(inner_loop.Target("VS", (5000, 60000))) == inner_loop.Target("VS", (4000, 60000))
    for t in (inner_loop.Target("VS", (-2500, -1000)), inner_loop.Target("ALT", (5000,)), None):
        assert lt(t) == t


# --------------------------------------------------------------------------
# LVL (section 4.6)
# --------------------------------------------------------------------------
def test_lvl_engages_from_a_bank_and_levels_on_both_axes(flight, level):
    f = flight(vs=-900.0)
    f.il.bank = 40.0
    f.write_sensors()
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    assert f.state() == (True, "LVL", "LVL")
    f.until(lambda: abs(f.il.bank) < 3.0 and abs(f.il.vs_fpm) < 100.0, 30.0, "level")
    f.step(5.0)
    assert f.state() == (True, "LVL", "LVL")
    assert f.il.vert.verb == "ALT"
    assert f.gc.status["lvl"], "the recovery is measured (4.6)"
    if level == inner_loop.TARGET:
        # Measured from when the inner loop took LVL, a step after the press;
        # the stand-in rolls at its ROLL_RATE, 5 deg/s.
        assert f.gc.status["lvl"][0].startswith("LVL: level from 39 deg bank, 0 deg pitch in ")
        assert f.gc.status["lvl"][0].endswith("slowest roll toward level 5.0 deg/s")
    else:
        # At attitude level the bank follows the command with the stand-in's
        # lag, faster at first: it has already rolled some way when LVL is
        # taken, and it is level within 4 s.
        said = f.gc.status["lvl"][0]
        assert said.startswith("LVL: level from 3"), said
        assert float(said.split(" in ")[1].split(" s")[0]) < 4.0, said


def test_lvl_can_be_kept_off_when_the_autopilot_is(flight):
    f = flight(config={"lvl_engages": False})
    f.press("LVL")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "LVL refused: engage AP first"


# --------------------------------------------------------------------------
# Disengage (APDISC1; section 2)
# --------------------------------------------------------------------------
def test_disc_and_ap_while_engaged_are_the_pilots_disconnect(flight):
    for verb in ("DISC", "AP"):
        autopilot.release_all()
        f = flight()
        f.engage()
        f.press(verb)
        f.step(0.3)
        assert f.r("APENG") is False
        assert f.r("APDISC") is True and f.r("APDISCSRC") == "PILOT"
        assert f.lines[-1].endswith("DISENG")
        f.step(3.0)
        assert f.r("APDISCSRC") == "PILOT", "no AUTO from the lagging ILENG"
        f.gc.tick()


def test_a_mode_the_guidance_computer_did_not_set_is_an_auto_disconnect(flight):
    f = flight()
    f.engage()
    f.il.takeover("Inner loop mode X")
    f.step(0.3)
    assert f.r("APENG") is False
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Inner loop mode X"


def test_the_inner_loop_going_old_is_an_auto_disconnect(flight, database):
    f = flight()
    f.engage()
    database.get_raw_item("ILENG").timestamp -= 5.0
    f.gc.tick()
    assert f.r("APENG") is False
    assert f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Inner loop lost"
    assert f.lines[-1].endswith("DISENG")


def test_commands_stopping_disengages_the_inner_loop(flight):
    f = flight()
    f.engage()
    for _ in range(30):             # the guidance computer stops; the inner loop runs
        f.il.step(DT)
        f.write_sensors()
    assert f.il.engaged is False and f.il.foreign == "Commands stopped"
    f.gc.tick()
    assert f.r("APENG") is False and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Commands stopped"


def test_a_change_of_leader_disengages_as_a_lane_change(flight):
    f = flight()
    f.engage()
    f.gc.parent.quorum.leader = False
    try:
        # Silent: no command, no write. Shorter than ATT_LOSS_S, so an inner
        # loop at attitude level has not let go by itself yet.
        f.step(0.3)
        n, m = len(f.lines), len(f.cmds)
        f.step(0.4)
        assert (len(f.lines), len(f.cmds)) == (n, m)
    finally:
        f.gc.parent.quorum.leader = True
    f.step(0.2)
    assert f.r("APENG") is False
    assert f.r("APDISCSRC") == "AUTO" and f.r("APMSG") == "Lane change"
    assert f.lines[-1].endswith("DISENG")


def test_an_inner_loop_engaged_at_start_is_disengaged(database):
    il = StandIn(Parent("standin"), heading=0.0, alt_ft=5000.0)
    database.write("ILCMD", "1 ENG")
    il.step(DT)
    assert il.engaged
    g = Guidance(Parent("guidance"), {}, clock=lambda: il.t)
    g.tick()
    assert database.read("ILCMD")[0].endswith("DISENG")
    assert database.read("APDISCSRC")[0] == "AUTO"


# --------------------------------------------------------------------------
# The monitor's inputs (sections 7.2, 7.3)
# --------------------------------------------------------------------------
def test_ap_is_refused_when_the_monitor_is_not_independent(flight, database):
    f = flight()
    database.get_raw_item("ILENG").writers.append("mavlink")
    database.get_raw_item("ROLL").writers.append("mavlink")
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Monitor not independent: ROLL from the inner loop"
    f.press("LVL")
    f.step(0.5)
    assert f.r("APENG") is False


def test_a_value_written_once_is_not_yet_the_airplane(database):
    il = StandIn(Parent("standin"), heading=0.0, alt_ft=5000.0)
    il.publish()
    others = (("PITCH", 0.0), ("TRACK", 0.0), ("ALT", 5000.0), ("VS", 0.0))
    for k, v in others:
        database.write(k, v)
    database.write("ROLL", 0.0)     # a connect-time 0, never followed
    g = Guidance(Parent("guidance"), {}, clock=lambda: il.t)
    g.tick()
    for k, v in others:             # every other input writes again
        database.write(k, v)
    database.write("APCMD", "1 AP")
    g.tick()
    assert database.read("APENG")[0] is False
    assert database.read("APMSG")[0] == "No attitude: AP not available (ROLL)"
    database.write("ROLL", 0.1)
    database.write("APCMD", "2 AP")
    g.tick()
    assert database.read("ILCMD")[0].split()[1] in ("TRK", "VS"), "engaging"


def test_a_lost_input_while_engaged_is_said_and_the_autopilot_stays_on(flight, database):
    f = flight()
    f.engage()
    f.sensors = False
    database.get_raw_item("ROLL").timestamp -= 5.0
    f.step(0.2)
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Monitor lost: ROLL"


# --------------------------------------------------------------------------
# APCAPS and the flight director (sections 5, 6)
# --------------------------------------------------------------------------
def test_apcaps_is_stage_2_and_fd_against_the_inner_loops_offer(flight, database):
    f = flight()
    f.step(0.2)
    assert f.r("APCAPS") == "AP,FD,LVL,HDG,NAV,VS,ALT,DISC"
    f.il.CAPS = ("TRK", "ALT", "VS")
    f.step(0.6)
    assert f.r("APCAPS") == "AP,FD,LVL,NAV,VS,ALT,DISC"
    f.gc.nav_keys = False           # a database with no navigator keys
    f.gc.vor_keys = False           # and no VOR keys (VORNAV1)
    f.step(0.6)
    assert f.r("APCAPS") == "AP,FD,LVL,VS,ALT,DISC"
    database.get_raw_item("ILENG").timestamp -= 5.0
    database.get_raw_item("ILCAPS").timestamp -= 5.0
    f.gc.tick()
    assert f.r("APCAPS") == "DISC"


def test_a_request_not_in_apcaps_is_refused(flight):
    f = flight()
    f.step(0.2)
    f.press("APR")
    f.step(0.2)
    assert f.r("APMSG") == "APR is not available on this autopilot"


def test_another_plugins_message_is_said_on_apmsg_while_engaged(flight):
    """XPAPOFF1: the xplane plugin, not the source, says through it."""
    f = flight()
    f.engage()
    assert autopilot.say("X-Plane's own FD came on: turned off") == "guidance"
    f.step(0.2)
    assert f.r("APMSG") == "X-Plane's own FD came on: turned off"
    assert f.r("APENG") is True


def test_the_fd_bars_are_the_inner_loops_command(flight, database):
    f = flight()
    f.set("HEADBUG", 60.0)
    f.engage()
    f.press("HDG")
    f.step(1.0)
    assert f.r("FDROLL") == pytest.approx(database.read("ILROLL")[0])
    assert f.r("FDPITCH") == pytest.approx(database.read("ILPITCH")[0])
    # FGCFD: the flight director stays on after the disconnect, its bars
    # now from our own laws; FD turns it off, and the bars go old.
    f.press("DISC")
    f.step(0.2)
    assert f.r("FDENG") is True and f.r("APENG") is False
    f.press("FD")
    f.step(0.2)
    assert f.r("FDENG") is False
    stamp = database.get_raw_item("FDROLL").timestamp
    f.step(1.0)
    assert database.get_raw_item("FDROLL").timestamp == stamp, "bars go old, not frozen"


def test_the_guidance_computer_writes_every_state_key(flight, database):
    f = flight()
    f.engage()
    f.press("ALT")
    f.step(1.0)
    for key in autopilot.STATE_KEYS + ("FDROLL", "FDPITCH"):
        if key in ("APALTREF",):
            continue
        assert "guidance" in database.get_raw_item(key).writers, key
    assert database.get_raw_item("ILCMD").writers == ["guidance"]


def test_a_second_autopilot_source_keeps_guidance_off(database, caplog):
    autopilot.claim(autopilot.AUTOPILOT_KEYS, "xplane", object())
    g = Guidance(Parent("guidance"), {})
    assert not g.enabled
    assert any("xplane already writes" in r.getMessage() for r in caplog.records)


def test_the_tick_rate_and_send_rate_are_the_briefs():
    from fixgw.plugins import guidance
    assert guidance.TICK_S == 0.1 and gc.SEND_S == 0.5


class CannotClimb(StandIn):
    """Takes every target and holds its altitude: the pitch-only rehearsal's
    airplane, short of power."""

    n = 0

    def _rate_wanted(self):
        self.n += 1
        return 0.4 if self.n % 2 else -0.4     # VS reads +0, -0, +0, ...

    def _pitch_attitude(self, dt):
        # At attitude level: the nose comes up as commanded, but no more
        # than 2 deg, and the airplane does not climb. A nose 3 deg up with
        # no climb is the guidance computer's air data lost (ATTLAW2).
        alt = self.alt_ft
        super()._pitch_attitude(dt)
        self.pitch_cmd = max(-2.0, min(2.0, self.pitch_cmd))
        self.vs_fpm, self.alt_ft = self._rate_wanted(), alt


def test_a_mistrack_is_said_once_not_on_every_wobble_of_its_number(flight, caplog, level):
    f = flight(standin=CannotClimb)
    f.engage()
    f.set("VSSEL", 500)
    with caplog.at_level(logging.WARNING):
        f.step(40.0)
    said = [r.getMessage() for r in caplog.records if "mistrack" in r.getMessage()]
    if level == inner_loop.ATTITUDE:
        # Its nose stops at 2 deg under a command that goes on up: the
        # attitude row says so once (9.11 item 4), beside the rate's once.
        row = [m for m in said if m.endswith("from its command")]
        assert len(row) == 1, said
        said = [m for m in said if m not in row]
    assert len(said) == 1 and said[0].startswith("guidance: VS mistrack: ")
    assert f.r("APENG") is True


class ExcessPower(StandIn):
    """Climbs at 500 fpm unless asked for less than the altitude it has:
    the pilot's throttle above level-flight power, pitch-only."""

    def _hold(self, alt):
        return max(-self.VS_HOLD_MAX, min(self.VS_HOLD_MAX, self.ALT_GAIN * (alt - self.alt_ft)))

    def _rate_wanted(self):
        if self.vert is not None and self.vert.verb == "VS" and self.vert.values[0] == 0 \
                and self.vert.values[1] >= self.alt_ft:
            return 500.0        # a target at or above it: the power wins
        return super()._rate_wanted()


def test_lvl_holds_its_0_fpm_target_at_the_press_not_where_the_airplane_is(flight):
    # SITL rehearsal 5: re-taken from the airplane, the target climbed with it.
    f = flight(alt=5000.0, vs=480.0, standin=ExcessPower)
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    limits = set()
    for _ in range(100):
        f.step()
        if f.il.vert is not None and f.il.vert.verb == "VS":
            limits.add(f.il.vert.values[1])
    assert len(limits) == 1, limits
    f.until(lambda: f.il.vert.verb == "ALT", 60.0, "ALT where the climb stopped")
    assert f.il.alt_ft < 5100.0


def test_vssel_is_written_only_on_the_three_pilot_requests(flight):
    # Elon on AER-8535 (the `on_request` echo grant): the guidance computer
    # writes VSSEL on AP pressed to engage, VS pressed in VS and ALT pressed
    # in ALT hold, and never otherwise.
    f = flight(alt=5000.0, vs=480.0)
    writes = []
    put = f.gc.parent.db_write

    def counting(key, value):
        if key == "VSSEL":
            writes.append(value)
        put(key, value)

    f.gc.parent.db_write = counting
    f.set("ALTSEL", 5800)
    f.engage()                              # 1: AP pressed to engage
    assert writes == [500]

    # A stretch with no such request: panel edits, a VS run, the capture,
    # ALT hold, a heading change.
    f.set("VSSEL", 700)                     # the panel's own edit
    f.set("HEADBUG", 40.0)
    f.press("HDG")
    f.until(lambda: f.r("APALTCAP"), 120.0, "capture")
    f.until(lambda: f.r("APVERT") == "ALT" and not f.r("APALTCAP"), 120.0, "ALT")
    f.step(20.0)                            # ALT hold
    f.set("VSSEL", -300)                    # edited again while in ALT
    f.step(2.0)
    assert writes == [500], "no VSSEL write without one of the three requests"

    f.press("ALT")                          # 2: ALT pressed in ALT hold
    f.until(lambda: f.r("APVERT") == "VS", 3.0, "VS, the engage default")
    assert len(writes) == 2
    assert writes[1] == 0, "the current rate, level"
    # A write that changes nothing is skipped, so the panel sets a rate the
    # airplane is not yet flying, and the pilot presses VS at once.
    f.set("ALTSEL", 9000)                   # far, so VS 300 is no capture
    f.set("VSSEL", 300)
    f.step(0.3)
    assert len(writes) == 2
    f.press("VS")                           # 3: VS pressed in VS
    f.step(0.3)
    assert len(writes) == 3 and abs(writes[2]) <= 100
