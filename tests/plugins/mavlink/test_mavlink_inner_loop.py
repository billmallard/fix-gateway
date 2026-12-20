"""ArduPlane as the inner loop (FGC1, AER-8479; doc/flight_guidance.md
sections 3.4 and 8), against a stand-in MAVLink vehicle: what it sends for
each ILCMD request, what it reports on the IL* keys, the throttle refusal,
and that in this role the plugin writes no AP* key.
"""

import logging
import math
from types import SimpleNamespace

import pytest

import fixgw.plugin as plugin_base
from fixgw import inner_loop
from fixgw.inner_loop import Target
from fixgw.plugins import mavlink as mav_plugin
from fixgw.plugins.mavlink import inner_loop as mil

MANUAL, FBWA, GUIDED = 0, 5, 15
FT = 0.3048


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Recorder(plugin_base.PluginBase):
    def __init__(self, name="mavlink", leader=True):
        super().__init__(name, {}, {})
        self.writes = []
        self.log = logging.getLogger("test.%s" % name)
        self.quorum = SimpleNamespace(leader=leader)

    def db_write(self, key, value):
        self.writes.append(key)
        super().db_write(key, value)


class Vehicle:
    """A stand-in ArduPlane on the far side of ``MavLink``: it answers
    parameter reads from ``servos``, takes a mode change at its next
    heartbeat (unless ``stubborn``), and records what it was sent."""

    def __init__(self, servos=None, armed=True):
        self.servos = {n: 0 for n in range(1, 17)}
        self.servos.update({1: 4, 2: 19, 4: 21})       # aileron, elevator, rudder
        self.servos.update(servos or {})
        self.mode, self.armed = MANUAL, armed
        self.asked, self.sent = [], []
        self.stubborn = False
        self.alt_m = 8350 * FT          # where it is, ArduPlane's datum (make's own)
        self.alt_target_m = None        # the altitude target it flies
        self.deaf = False               # acknowledges an altitude and keeps the old one

    # MavLink's methods
    def set_mode(self, mode):
        self.sent.append(("mode", mode))
        if not self.stubborn:
            self.mode = mode

    def change_heading(self, course, deg, accel):
        self.sent.append(("heading", course, deg, accel))

    def change_altitude(self, amsl_m):
        self.sent.append(("alt", amsl_m))
        if not self.deaf:
            self.alt_target_m = amsl_m

    def param_request(self, name):
        self.asked.append(name)

    # What it sends back
    def answer(self, loop):
        for name in self.asked:
            n = int(name[len("SERVO"):-len("_FUNCTION")])
            if n in self.servos:
                loop.param(name, float(self.servos[n]))
        self.asked = []

    def beat(self, loop):
        loop.heartbeat(self.mode, self.armed)

    def nav(self, loop, roll=0.0, pitch=0.0):
        """NAV_CONTROLLER_OUTPUT: alt_error is its target less its altitude."""
        target = self.alt_m if self.alt_target_m is None else self.alt_target_m
        loop.nav_controller(roll, pitch, target - self.alt_m)

    def commands(self):
        return [s for s in self.sent if s[0] != "mode"]


def send(database, what):
    line = database.read("ILCMD")[0].split()
    seq = int(line[0]) if line and line[0].isdigit() else 0
    database.write("ILCMD", inner_loop.request_line(seq + 1, what))


def make(database, servos=None, armed=True, leader=True, indicated=8500.0, own=8350.0):
    """The inner loop, its vehicle and clock, with servo outputs read and an
    altitude datum (EFIS ALT ``indicated``, ArduPlane at ``own``)."""
    parent = Recorder(leader=leader)
    clock = Clock()
    loop = mil.InnerLoop(parent, clock=clock)
    vehicle = Vehicle(servos, armed)
    database.write("BARO", 29.92)
    database.write("ALT", indicated)
    vehicle.beat(loop)
    loop.poll(vehicle)
    vehicle.answer(loop)
    for _ in range(3):              # the first offset: readings over 2 s
        loop.position(int(round(own * 304.8)))
        clock.t += 1.0
        vehicle.beat(loop)
    loop.poll(vehicle)
    return loop, vehicle, clock, parent


def engage(database, loop, vehicle, clock):
    send(database, "ENG")
    loop.poll(vehicle)
    clock.t += 0.1
    vehicle.beat(loop)
    loop.poll(vehicle)


def run(loop, vehicle, clock, seconds, dt=0.1, resend=None):
    """Poll for ``seconds``. With ``resend`` (database, what), ``what`` is
    sent again every 0.5 s, as the guidance computer does while engaged."""
    for i in range(int(round(seconds / dt))):
        if resend is not None and i % 5 == 4:
            send(*resend)
        clock.t += dt
        loop.poll(vehicle)


# --------------------------------------------------------------------------
# The servo outputs, read first; the throttle refused
# --------------------------------------------------------------------------
def test_it_reads_every_servo_function_before_it_flies(database):
    parent = Recorder()
    clock = Clock()
    loop = mil.InnerLoop(parent, clock=clock)
    vehicle = Vehicle()
    vehicle.beat(loop)
    loop.poll(vehicle)
    assert vehicle.asked == ["SERVO%d_FUNCTION" % n for n in range(1, 33)]
    assert database.read("ILCAPS")[0] == ""
    assert database.read("ILMSG")[0] == "Reading the servo outputs"
    send(database, "ENG")
    loop.poll(vehicle)
    assert vehicle.sent == []
    assert loop.msg == "ENG refused: servo outputs not read yet"
    vehicle.answer(loop)
    clock.t += 0.6
    loop.refresh()
    # No altitude datum yet (SITLAP1): no vertical target is offered.
    assert database.read("ILCAPS")[0] == "HDG,TRK"
    assert database.read("ILMSG")[0] == "ENG refused: servo outputs not read yet"
    database.write("BARO", 29.92)
    database.write("ALT", 8500.0)
    for _ in range(3):
        loop.position(int(round(8350 * 304.8)))
        clock.t += 1.0
        vehicle.beat(loop)
    assert database.read("ILCAPS")[0] == "HDG,TRK,ALT,VS"


def test_until_the_datum_is_taken_ilcaps_offers_no_vertical_target(database):
    # SITLAP1 rehearsal 6: APCAPS offered AP a second after the link opened,
    # and the engage was refused for want of the altitude datum.
    parent = Recorder()
    clock = Clock()
    loop = mil.InnerLoop(parent, clock=clock)
    vehicle = Vehicle()
    vehicle.beat(loop)
    loop.poll(vehicle)
    vehicle.answer(loop)
    clock.t += 0.6
    vehicle.beat(loop)
    assert database.read("ILCAPS")[0] == "HDG,TRK"
    assert database.read("ILMSG")[0] == "No altitude datum yet"


def test_an_unanswered_servo_is_asked_again_and_17_to_32_only_once(database):
    parent = Recorder()
    clock = Clock()
    loop = mil.InnerLoop(parent, clock=clock)
    vehicle = Vehicle()
    loop.poll(vehicle)
    vehicle.asked = []
    clock.t += mil.PARAM_ASK_S
    loop.poll(vehicle)
    assert vehicle.asked == ["SERVO%d_FUNCTION" % n for n in range(1, 17)]


@pytest.mark.parametrize("function, what", [
    (70, "the throttle"), (73, "the left throttle"), (74, "the right throttle"),
    (81, "the boost throttle"), (33, "a motor"), (67, "the ignition"),
    (69, "the starter"),
])
def test_an_engine_output_refuses_the_inner_loop(database, caplog, function, what):
    with caplog.at_level(logging.ERROR):
        loop, vehicle, clock, _parent = make(database, servos={3: function})
    assert database.read("ILCAPS")[0] == ""
    assert database.read("ILMSG")[0] == "Refused: SERVO3 is " + what
    assert any("inner loop refused: SERVO3 is " + what in m for m in caplog.messages)
    engage(database, loop, vehicle, clock)
    send(database, Target("HDG", (90.0, 25.0)))
    run(loop, vehicle, clock, 2)
    assert vehicle.sent == []
    assert database.read("ILENG")[0] is False


def test_arduplanes_default_throttle_on_servo3_is_refused(database):
    """ArduPlane ships SERVO3_FUNCTION 70: an installation that has not
    changed it is refused, not flown."""
    loop, _vehicle, _clock, _parent = make(database, servos={3: 70})
    assert loop.refused


def test_a_throttle_found_while_engaged_disengages(database):
    loop, vehicle, clock, _parent = make(database, servos={})
    engage(database, loop, vehicle, clock)
    assert database.read("ILENG")[0] is True
    loop.param("SERVO20_FUNCTION", 70.0)        # a late answer from 17-32
    loop.poll(vehicle)
    assert vehicle.sent[-1] == ("mode", MANUAL)
    vehicle.beat(loop)
    assert database.read("ILENG")[0] is False
    assert database.read("ILMSG")[0] == "Refused: SERVO20 is the throttle"


# --------------------------------------------------------------------------
# Engage and disengage
# --------------------------------------------------------------------------
def test_eng_is_guided_and_ileng_follows_the_heartbeat(database):
    loop, vehicle, clock, _parent = make(database)
    send(database, "ENG")
    loop.poll(vehicle)
    assert vehicle.sent == [("mode", GUIDED)]
    assert database.read("ILENG")[0] is False      # asked, not yet reported
    clock.t += 0.5
    vehicle.beat(loop)
    assert database.read("ILENG")[0] is True
    assert database.read("ILMSG")[0] == ""


def test_eng_disarmed_is_refused_and_nothing_is_armed(database):
    loop, vehicle, _clock, _parent = make(database, armed=False)
    send(database, "ENG")
    loop.poll(vehicle)
    assert vehicle.sent == []
    assert database.read("ILMSG")[0] == "ENG refused: not armed"


def test_eng_not_taken_is_said_after_retries(database):
    loop, vehicle, clock, _parent = make(database)
    vehicle.stubborn = True
    send(database, "ENG")
    loop.poll(vehicle)
    for i in range(70):
        if i % 5 == 4:      # the guidance computer's 2 Hz targets
            send(database, Target("ALT", (8500,)))
        clock.t += 0.1
        if round(clock.t * 10) % 10 == 0:
            vehicle.beat(loop)
        loop.poll(vehicle)
    modes = [s for s in vehicle.sent if s[0] == "mode"]
    assert 4 <= len(modes) <= 7
    assert database.read("ILMSG")[0] == "ENG not taken: ArduPlane stayed in MANUAL"
    assert database.read("ILENG")[0] is False


def test_diseng_is_manual_and_drops_the_targets(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("HDG", (90.0, 25.0)))
    send(database, "DISENG")
    loop.poll(vehicle)
    assert vehicle.sent[-1] == ("mode", MANUAL)
    vehicle.beat(loop)
    assert database.read("ILENG")[0] is False
    assert database.read("ILLAT")[0] == ""
    assert database.read("ILMSG")[0] == ""


def test_a_mode_we_did_not_set_disengages_and_is_never_undone(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("HDG", (90.0, 25.0)))
    loop.poll(vehicle)
    vehicle.mode = FBWA                             # the transmitter's switch
    clock.t += 1.0
    vehicle.beat(loop)
    assert database.read("ILENG")[0] is False
    assert database.read("ILLAT")[0] == ""
    assert database.read("ILMSG")[0] == "ArduPlane mode FBWA"
    vehicle.sent = []
    # The guidance computer keeps sending its target: nothing goes out.
    send(database, Target("HDG", (95.0, 25.0)))
    run(loop, vehicle, clock, 3)
    assert vehicle.sent == []
    assert vehicle.mode == FBWA


def test_a_mode_change_while_guided_is_asked_for_is_not_overridden(database):
    loop, vehicle, clock, _parent = make(database)
    vehicle.stubborn = True
    send(database, "ENG")
    loop.poll(vehicle)
    vehicle.mode = FBWA
    clock.t += 0.5
    vehicle.beat(loop)
    vehicle.sent = []
    run(loop, vehicle, clock, 6)
    assert vehicle.sent == []
    assert database.read("ILMSG")[0] == "ArduPlane mode FBWA"


# --------------------------------------------------------------------------
# The targets
# --------------------------------------------------------------------------
def test_hdg_and_trk_are_a_heading_change_at_g_tan_bank(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("HDG", (241.0, 25.0)))
    loop.poll(vehicle)
    send(database, Target("TRK", (180.0, 15.0)))
    loop.poll(vehicle)
    (_, c1, d1, a1), (_, c2, d2, a2) = vehicle.commands()
    assert (c1, d1) == (False, 241.0)
    assert a1 == pytest.approx(9.80665 * math.tan(math.radians(25)))
    assert (c2, d2) == (True, 180.0)
    assert a2 == pytest.approx(9.80665 * math.tan(math.radians(15)))
    assert database.read("ILLAT")[0] == "TRK 180.0 15"


def test_targets_given_before_guided_are_sent_on_entry(database):
    loop, vehicle, clock, _parent = make(database)
    send(database, "ENG")
    send(database, Target("HDG", (241.0, 25.0)))
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    assert vehicle.commands() == []
    clock.t += 0.5
    vehicle.beat(loop)
    loop.poll(vehicle)
    kinds = [s[0] for s in vehicle.commands()]
    assert kinds == ["heading", "alt"]


def test_alt_is_sent_in_arduplanes_datum(database):
    """EFIS 8500 indicated with ArduPlane at 8350: offset 150 ft, so 9000
    indicated is 8850 ft in ArduPlane's datum, AMSL, in metres."""
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    assert vehicle.commands() == [("alt", pytest.approx(8850 * FT))]
    clock.t += 0.6
    vehicle.nav(loop)
    loop.refresh()
    assert database.read("ILVERT")[0] == "ALT 9000"


def test_ilvert_is_what_arduplane_reports_flying_not_what_was_sent(database):
    # SITLAP1: alt_error read back. A command acknowledged and not taken
    # leaves ArduPlane on its old target, and ILVERT says so.
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    vehicle.nav(loop)
    clock.t += 0.6
    vehicle.beat(loop)
    assert database.read("ILVERT")[0] == "", "no vertical target yet"
    vehicle.deaf = True
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    vehicle.nav(loop)
    clock.t += 0.6
    vehicle.beat(loop)
    assert database.read("ILVERT")[0] == "ALT 8500", "its own altitude, made indicated"
    vehicle.deaf = False
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    vehicle.nav(loop)
    clock.t += 0.6
    vehicle.beat(loop)
    assert database.read("ILVERT")[0] == "ALT 9000"
    # Old NAV_CONTROLLER_OUTPUT is no echo.
    clock.t += mil.NAV_HOLD_S + 0.1
    vehicle.beat(loop)
    assert database.read("ILVERT")[0] == ""


def test_vs_is_a_ramp_at_2_hz_stopped_at_the_altitude(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("VS", (600, 8600)))       # own datum limit 8450
    loop.poll(vehicle)
    run(loop, vehicle, clock, 15, resend=(database, Target("VS", (600, 8600))))
    alts = [s[1] / FT for s in vehicle.commands()]
    assert alts[0] == pytest.approx(8350.0)          # from ArduPlane's altitude
    steps = [b - a for a, b in zip(alts, alts[1:]) if b > a]
    assert steps and max(steps) == pytest.approx(600 / 60 * 0.5, abs=0.2)
    assert max(alts) == pytest.approx(8450.0)        # never past the limit
    assert 25 <= len(alts) <= 32                     # 2 Hz over 15 s
    vehicle.nav(loop)
    vehicle.beat(loop)
    assert database.read("ILVERT")[0] == "VS 600 8600"


def test_the_2_hz_resend_does_not_restart_the_ramp(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    for _ in range(10):
        send(database, Target("VS", (600, 9000)))
        run(loop, vehicle, clock, 0.5)
    alts = [s[1] / FT for s in vehicle.commands()]
    assert alts[-1] == pytest.approx(8350 + 600 / 60 * 5, abs=6)


def test_with_alt_invalid_the_target_is_held_and_never_recomputed(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    database.get_raw_item("ALT").bad = True
    vehicle.sent = []
    send(database, Target("ALT", (9000,)))          # the re-send: held
    loop.poll(vehicle)
    send(database, Target("ALT", (9500,)))          # a new one: refused
    loop.poll(vehicle)
    assert vehicle.sent == [("alt", pytest.approx(8850 * FT))]
    assert database.read("ILMSG")[0] == "ALT refused: no altitude"
    vehicle.nav(loop)
    clock.t += 0.6
    loop.refresh()
    assert database.read("ILVERT")[0] == "ALT 9000"
    # And the offset does not follow while ALT is bad.
    loop.position(int(round(8000 * 304.8)))
    assert loop.datum.offset == pytest.approx(150.0)


def test_ias_is_not_offered(database):
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("IAS", (110.0,)))
    loop.poll(vehicle)
    assert vehicle.commands() == []
    assert database.read("ILMSG")[0] == "IAS is not available on this inner loop"


def test_no_altitude_datum_refuses_a_vertical_target(database):
    parent = Recorder()
    clock = Clock()
    loop = mil.InnerLoop(parent, clock=clock)
    vehicle = Vehicle()
    vehicle.beat(loop)
    loop.poll(vehicle)
    vehicle.answer(loop)
    engage(database, loop, vehicle, clock)
    send(database, Target("ALT", (9000,)))
    loop.poll(vehicle)
    assert vehicle.commands() == []
    assert database.read("ILMSG")[0] == "ALT refused: no altitude datum yet"


# --------------------------------------------------------------------------
# The commanded attitude, the follower, and the keys it writes
# --------------------------------------------------------------------------
def test_ilroll_and_ilpitch_are_nav_controller_output_while_fresh(database):
    loop, vehicle, clock, _parent = make(database)
    loop.nav_controller(-12.5, 3.25)
    vehicle.beat(loop)
    assert database.read("ILROLL")[0] == -12.5
    assert database.read("ILPITCH")[0] == 3.25
    clock.t += mil.NAV_HOLD_S + 0.1
    database.write("ILROLL", 0.0)
    vehicle.beat(loop)
    assert database.read("ILROLL")[0] == 0.0         # not rewritten when old


def test_a_follower_reports_but_never_commands(database):
    loop, vehicle, clock, _parent = make(database, leader=False)
    send(database, "ENG")
    send(database, Target("HDG", (90.0, 25.0)))
    run(loop, vehicle, clock, 2)
    assert vehicle.sent == []
    assert database.read("ILCAPS")[0] == "HDG,TRK,ALT,VS"


def test_it_writes_only_inner_loop_keys(database):
    loop, vehicle, clock, parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("VS", (500, 9000)))
    run(loop, vehicle, clock, 2)
    vehicle.mode = FBWA
    vehicle.beat(loop)
    written = set(parent.writes) - {"BARO", "ALT"}
    assert written <= set(inner_loop.STATE_KEYS)
    assert not any(k.startswith(("AP", "FD", "YD")) for k in parent.writes)


def test_the_keys_go_quiet_without_a_heartbeat(database):
    loop, vehicle, clock, parent = make(database)
    clock.t += mil.HOLD_S + 0.1
    parent.writes = []
    loop.refresh()
    loop.poll(vehicle)
    assert parent.writes == []


def test_inner_loop_true_turns_the_autopilot_source_off(database, caplog):
    config = {"type": "serial", "options": {"inner_loop": True, "autopilot": True}}
    plugin = mav_plugin.Plugin("mavlink", config, {})
    plugin.quorum = SimpleNamespace(leader=True)
    thread = plugin.thread
    thread.getout = True        # build the sources, then leave the loop
    with caplog.at_level(logging.INFO):
        thread.run()
    assert thread.autopilot is None
    assert isinstance(thread.inner_loop, mil.InnerLoop)
    assert any("autopilot source off: inner_loop is set" in m for m in caplog.messages)


def test_without_inner_loop_the_plugin_is_the_autopilot_source(database):
    config = {"type": "serial", "options": {}}
    plugin = mav_plugin.Plugin("mavlink", config, {})
    thread = plugin.thread
    thread.getout = True
    thread.run()
    assert thread.inner_loop is None
    assert thread.autopilot is not None


def test_engaged_with_no_ilcmd_for_2_s_it_goes_back_to_manual(database):
    # SITLAP1: ArduPlane holds its last target in GUIDED with no timeout
    # (AFC8). With the guidance computer gone quiet, the inner loop lets go.
    loop, vehicle, clock, _parent = make(database)
    engage(database, loop, vehicle, clock)
    send(database, Target("HDG", (90.0, 20.0)))
    for _ in range(6):
        run(loop, vehicle, clock, 1.0, resend=(database, Target("HDG", (90.0, 20.0))))
        vehicle.beat(loop)
    assert vehicle.mode == GUIDED, "the 2 Hz send keeps it engaged"
    assert database.read("ILENG")[0] is True
    run(loop, vehicle, clock, 1.0)
    vehicle.beat(loop)
    run(loop, vehicle, clock, inner_loop.COMMAND_LOSS_S - 0.8)
    assert vehicle.sent[-1] == ("mode", MANUAL)
    vehicle.beat(loop)
    assert database.read("ILENG")[0] is False
    assert database.read("ILMSG")[0] == "Commands stopped"
    # Asked to engage and never sent a target: the same.
    loop, vehicle, clock, _parent = make(database)
    vehicle.stubborn = True
    send(database, "ENG")
    loop.poll(vehicle)
    run(loop, vehicle, clock, inner_loop.COMMAND_LOSS_S + 0.2)
    assert loop.wanted is False
