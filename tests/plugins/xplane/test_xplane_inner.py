"""X-Plane as the inner loop at attitude level (ATTX1;
src/fixgw/plugins/xplane/inner.py; XPB-034 and XPB-035).

The inner loop runs on the real database with a fake clock and a stand-in for
its UDP link: an X-Plane whose servos come on when asked, and whose override
flag reads back what is written.
"""

import logging

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import crossfill, inner
from fixgw.plugins.xplane.inner import (FD_PITCH, FD_ROLL, OVERRIDE, SERVOS_OFF, SERVOS_ON,
                                        XplaneInner)

DT = 0.05


class Parent(plugin_base.PluginBase):
    def __init__(self, name):
        super().__init__(name, {}, {})
        self.log = logging.getLogger("test.%s" % name)


class FakeLink:
    """X-Plane, as far as this plugin sees it."""

    def __init__(self, clock):
        self.clock = clock
        self.v = {"pitch": 1.5, "roll": -4.0, "servos": 0.0, "override": 0.0}
        self.at = None
        self.alive = True           # X-Plane answers
        self.servos_work = True     # servos_on takes
        self.d = {}                 # dataref -> last value written
        self.cmds = []

    def poll(self):
        if self.alive:
            self.at = self.clock()

    def dref(self, name, value):
        self.d[name] = value
        if name == OVERRIDE:
            self.v["override"] = float(value)

    def cmnd(self, name):
        self.cmds.append(name)
        if name == SERVOS_ON and self.servos_work:
            self.v["servos"] = 1.0
        if name == SERVOS_OFF:
            self.v["servos"] = 0.0

    def close(self):
        pass


class Bench:
    def __init__(self, database):
        self.db = database
        self.t = 100.0
        self.link = FakeLink(lambda: self.t)
        self.il = XplaneInner(Parent("xplane_inner"), self.link, clock=lambda: self.t)
        assert self.il.enabled
        self.seq = 0
        self.step(0.2)

    def step(self, seconds=DT):
        for _ in range(max(1, int(round(seconds / DT)))):
            self.t += DT
            self.il.tick()

    def send(self, text):
        self.seq += 1
        self.db.write("ILCMD", "%d %s" % (self.seq, text))

    def fly(self, seconds, pitch=2.0, bank=10.0):
        """Commands as the guidance computer sends them: ATT every 0.1 s."""
        for _ in range(int(round(seconds / 0.1))):
            self.send("ATT %g %g" % (pitch, bank))
            self.step(0.1)

    def r(self, key):
        return self.db.read(key)[0]

    def engage(self):
        self.send("ENG")
        self.send("TRK 90.0 20")
        self.send("VS -500 6000")
        self.fly(0.3)
        assert self.r("ILENG") is True


def test_it_offers_att_and_the_targets_it_echoes(database):
    b = Bench(database)
    assert b.r("ILCAPS") == "HDG,TRK,ALT,VS,ATT"
    assert b.r("ILENG") is False
    assert b.r("ILAPITCH") == 1.5 and b.r("ILAROLL") == -4.0
    assert b.r("ILDATUM") == 0.0


def test_eng_turns_the_servos_on_and_holds_the_attitude_until_the_first_att(database):
    b = Bench(database)
    b.send("ENG")
    b.step(0.1)
    assert SERVOS_ON in b.link.cmds
    assert b.link.d[OVERRIDE] == 1
    assert b.link.d[FD_PITCH] == 1.5 and b.link.d[FD_ROLL] == -4.0
    assert b.r("ILENG") is True
    assert b.r("ILPITCH") == 1.5 and b.r("ILROLL") == -4.0


def test_att_is_written_to_the_flight_director_and_reported_as_the_command(database):
    b = Bench(database)
    b.engage()
    b.fly(0.5, pitch=-2.5, bank=12.0)
    assert b.link.d[FD_PITCH] == -2.5 and b.link.d[FD_ROLL] == 12.0
    assert b.r("ILPITCH") == -2.5 and b.r("ILROLL") == 12.0
    assert b.link.d[OVERRIDE] == 1


def test_the_targets_are_held_and_echoed_not_flown(database):
    b = Bench(database)
    b.engage()
    assert b.r("ILLAT") == "TRK 90.0 20"
    assert b.r("ILVERT") == "VS -500 6000"
    b.send("ALT 6000")
    b.fly(0.2)
    assert b.r("ILVERT") == "ALT 6000"
    assert b.link.d[FD_PITCH] == 2.0        # the ATT, whatever the target says


def test_diseng_clears_the_override_and_turns_the_servos_off(database):
    b = Bench(database)
    b.engage()
    b.send("DISENG")
    b.step(0.2)
    assert b.r("ILENG") is False
    assert b.link.cmds[-1] == SERVOS_OFF
    assert b.link.d[OVERRIDE] == 0
    assert b.r("ILLAT") == "" and b.r("ILVERT") == ""
    assert b.r("ILMSG") == ""


def test_att_stopping_lets_go_with_commands_stopped(database):
    """XPB-035: X-Plane would fly the last command for ever."""
    b = Bench(database)
    b.engage()
    for _ in range(8):                      # the targets go on; ATT does not
        b.send("TRK 90.0 20")
        b.step(0.2)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Commands stopped"
    assert b.link.d[OVERRIDE] == 0 and b.link.cmds[-1] == SERVOS_OFF


def test_every_command_stopping_lets_go(database):
    b = Bench(database)
    b.engage()
    b.step(inner.COMMAND_LOSS_S + 0.3)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Commands stopped"
    assert b.link.d[OVERRIDE] == 0


def test_an_engage_with_no_att_lets_go(database):
    b = Bench(database)
    b.send("ENG")
    for _ in range(12):
        b.send("TRK 90.0 20")
        b.step(0.2)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "No attitude command"


def test_x_plane_going_silent_lets_go(database):
    b = Bench(database)
    b.engage()
    b.link.alive = False
    b.fly(inner.LINK_LOSS_S + 0.3)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "X-Plane link lost"
    assert b.r("ILCAPS") == ""


def test_the_sims_own_disconnect_lets_go(database):
    b = Bench(database)
    b.engage()
    b.link.v["servos"] = 0.0                # the pilot's disconnect, in the sim
    b.fly(inner.SERVO_DROP_S + 0.3)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "X-Plane autopilot disconnected"
    assert b.link.d[OVERRIDE] == 0


def test_servos_that_never_come_on_are_not_engaged(database):
    b = Bench(database)
    b.link.servos_work = False
    b.send("ENG")
    b.fly(inner.ENGAGE_S + 0.4)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "X-Plane servos did not engage"
    assert b.link.d[OVERRIDE] == 0


def test_eng_with_no_x_plane_is_refused(database):
    b = Bench(database)
    b.link.alive = False
    b.step(inner.LINK_LOSS_S + 0.2)
    b.send("ENG")
    b.step(0.2)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "ENG refused: no X-Plane"
    assert SERVOS_ON not in b.link.cmds


def test_att_with_no_eng_is_not_flown(database):
    b = Bench(database)
    b.fly(0.5)
    assert FD_PITCH not in b.link.d
    assert b.link.d[OVERRIDE] == 0
    assert SERVOS_ON not in b.link.cmds


def test_ias_is_not_offered(database):
    b = Bench(database)
    b.engage()
    b.send("IAS 110")
    b.fly(0.2)
    assert b.r("ILMSG") == "IAS is not available on this inner loop"
    assert b.r("ILVERT") == "VS -500 6000"


def test_close_lets_go(database):
    b = Bench(database)
    b.engage()
    b.il.close()
    assert b.link.cmds[-1] == SERVOS_OFF
    assert b.link.d[OVERRIDE] == 0


def test_a_restart_clears_an_override_left_set(database):
    b = Bench(database)
    assert b.link.d[OVERRIDE] == 0          # written at the first cycles, never engaged


def test_a_second_inner_loop_stays_off(database):
    b = Bench(database)
    other = XplaneInner(Parent("xplane_inner2"), FakeLink(lambda: b.t), clock=lambda: b.t)
    assert other.enabled is False


def test_the_crossfill_heartbeat_sees_the_override_held(database):
    """The in-sim plugin's flight director watchdog (ATTWDOG1) is armed from
    ENG until this inner loop lets go, through the inner-loop claim."""
    b = Bench(database)
    assert b.il.fd_override is False
    assert crossfill._inner_loop_holds_fd() is False
    b.send("ENG")
    b.step(DT)
    assert crossfill._inner_loop_holds_fd() is True     # writing the override already
    b.fly(0.3)
    assert crossfill._inner_loop_holds_fd() is True
    b.send("DISENG")
    b.step(0.1)
    assert crossfill._inner_loop_holds_fd() is False
    b.engage()
    b.link.alive = False                                # it lets go by itself too
    b.step(inner.LINK_LOSS_S + 0.2)
    assert b.r("ILENG") is False
    assert crossfill._inner_loop_holds_fd() is False
