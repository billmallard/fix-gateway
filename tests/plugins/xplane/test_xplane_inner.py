"""X-Plane as the inner loop at attitude level (ATTX1, on the keys of
ATTKEYS1; src/fixgw/plugins/xplane/inner.py; XPB-034 and XPB-035).

The inner loop runs on the real database with a fake clock and a stand-in for
its UDP link: an X-Plane whose servos come on when asked, and whose override
flag reads back what is written. Its airplane sits still at 150 KTAS: the
command goes through the bounds and limits of section 9.11 (ATTBOUND1), so a
step in it is slewed at the 0.2 g band's pitch rate, about 1.5 deg/s there,
and a growing bank at 10 deg/s.
"""

import logging
import math

import pytest

import fixgw.plugin as plugin_base
from fixgw import inner_loop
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
        self.v = {"pitch": 1.5, "roll": -4.0, "servos": 0.0, "override": 0.0,
                  "alt": 6500.0, "vs": 0.0, "heading": 90.0, "track": 90.0,
                  "tas": 150.0 * inner.MPS_PER_KT, "vy": 0.0}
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

    def command(self, pitch=2.0, bank=10.0, keys=("ILPCMD", "ILRCMD")):
        """One cycle's command as the guidance computer writes it: ILPCMD,
        then ILRCMD."""
        for key in keys:
            self.db.write(key, pitch if key == "ILPCMD" else bank)

    def fly(self, seconds, pitch=2.0, bank=10.0, keys=("ILPCMD", "ILRCMD")):
        """Commands every 0.1 s, on ``keys`` only, and the lateral target
        again every 0.5 s, as the guidance computer sends it at 2 Hz."""
        for i in range(int(round(seconds / 0.1))):
            self.command(pitch, bank, keys)
            if i % 5 == 4:
                self.send("TRK 90.0 20")
            self.step(0.1)

    def r(self, key):
        return self.db.read(key)[0]

    def engage(self):
        """Engaged, flying 2 deg and 10 deg, slewed there from the attitude
        at ENG."""
        self.send("ENG")
        self.send("TRK 90.0 20")
        self.send("VS -500 6000")
        self.fly(2.0)
        assert self.r("ILENG") is True
        assert (self.r("ILPITCH"), self.r("ILROLL")) == (2.0, 10.0)


def test_it_declares_the_bounds_limits_and_inertial_check_it_runs_and_that_it_is_a_simulator(database):
    """ILMON1 (section 9.13): not OWNATT or OWNADC, since its attitude,
    altimeter and VSI are the same program's as the bus's."""
    b = Bench(database)
    assert b.r("ILMON") == "BOUNDS,LIMITS,INERTIALV,SIM"
    assert inner_loop.declared(b.r("ILMON")) == {"BOUNDS", "LIMITS", "INERTIALV", "SIM"}


def test_it_offers_the_attitude_on_both_axes_and_the_targets_it_echoes(database):
    b = Bench(database)
    assert b.r("ILCAPS") == "HDG,TRK,ALT,VS,IAS,PATT,RATT"
    assert b.r("ILENG") is False
    assert b.r("ILAPITCH") == 1.5 and b.r("ILAROLL") == -4.0
    assert b.r("ILDATUM") == 0.0


def test_eng_turns_the_servos_on_and_holds_the_attitude_until_the_first_command(database):
    b = Bench(database)
    b.send("ENG")
    b.step(0.1)
    assert SERVOS_ON in b.link.cmds
    assert b.link.d[OVERRIDE] == 1
    assert b.link.d[FD_PITCH] == 1.5 and b.link.d[FD_ROLL] == -4.0
    assert b.r("ILENG") is True
    assert b.r("ILPITCH") == 1.5 and b.r("ILROLL") == -4.0


def test_the_command_is_written_to_the_flight_director_and_reported_as_flown(database):
    b = Bench(database)
    b.engage()
    b.fly(4.0, pitch=-2.5, bank=12.0)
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
    assert b.link.d[FD_PITCH] == 2.0        # the command, whatever the target says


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


def test_the_command_stopping_lets_go_with_commands_stopped(database):
    """XPB-035: X-Plane would fly the last command for ever."""
    b = Bench(database)
    b.engage()
    for _ in range(8):                      # the targets go on; the command does not
        b.send("TRK 90.0 20")
        b.step(0.2)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Commands stopped"
    assert b.link.d[OVERRIDE] == 0 and b.link.cmds[-1] == SERVOS_OFF


def run_one_key(b, key, seconds):
    """Both keys, then ``key`` alone, the targets going on: (ILMSG while
    engaged, the time it let go after the other key stopped)."""
    said, gone = set(), None
    for i in range(int(round(seconds / 0.1))):
        b.command(pitch=-1.0, bank=5.0, keys=(key,))
        if i % 5 == 0:
            b.send("TRK 90.0 20")
        b.step(0.1)
        if b.r("ILENG"):
            said.add(b.r("ILMSG"))
        elif gone is None:
            gone = (i + 1) * 0.1
    return said, gone


def test_either_key_stopping_alone_lets_go_of_both_axes(database):
    """Section 3.6.1: old at the tol, flown as the last pair and said; let go
    at ATT_LOSS_S. ENG engages pitch and roll together, so one key stopped
    lets go of both."""
    for stays in ("ILPCMD", "ILRCMD"):
        b = Bench(database)
        b.engage()
        said, gone = run_one_key(b, stays, 2.0)
        assert "Commands old" in said, stays
        assert inner_loop.ATT_LOSS_S - 0.15 <= gone <= inner_loop.ATT_LOSS_S + 0.25, (stays, gone)
        assert b.r("ILMSG") == "Commands stopped"
        assert b.link.d[OVERRIDE] == 0 and b.link.cmds[-1] == SERVOS_OFF
        b.il.close()


def test_an_old_command_is_flown_as_the_last_pair(database):
    b = Bench(database)
    b.engage()
    b.fly(4.0, pitch=-3.0, bank=8.0)
    b.step(0.5)                             # no command for 0.5 s: old, not lost
    assert b.r("ILENG") is True
    assert b.r("ILMSG") == "Commands old"
    assert b.link.d[FD_PITCH] == -3.0 and b.link.d[FD_ROLL] == 8.0
    b.fly(0.2, pitch=-2.9, bank=4.0)        # fresh again
    assert b.r("ILMSG") == ""
    assert b.link.d[FD_PITCH] == -2.9


def test_the_pair_is_taken_on_the_bank_write(database):
    """A provider that sees only the ILPCMD half flies the previous pair."""
    b = Bench(database)
    b.engage()
    b.fly(0.2, pitch=2.0, bank=10.0)
    b.db.write("ILPCMD", 6.0)               # the pitch half alone
    b.step(0.1)
    assert (b.link.d[FD_PITCH], b.link.d[FD_ROLL]) == (2.0, 10.0)
    assert (b.r("ILPITCH"), b.r("ILROLL")) == (2.0, 10.0)
    b.db.write("ILRCMD", 9.0)               # the bank: now the pair
    b.step(0.1)
    assert b.link.d[FD_ROLL] == 9.0
    # 6 deg asked: it leads the slew by PITCH_STEP_DEG at most (9.11 item 2).
    assert 3.4 < b.link.d[FD_PITCH] <= 3.65


def test_a_command_that_reads_bad_counts_as_old(database):
    """The database refuses a non-finite write and flags the key bad
    (NANKEY1); a write flagged bad is not heard either."""
    b = Bench(database)
    b.engage()
    b.fly(0.2, pitch=2.0, bank=10.0)
    for i in range(15):
        if i % 2:
            b.db.write("ILPCMD", math.nan)
        else:
            b.db.get_raw_item("ILPCMD").set(7.0, bad=True)     # one update
        b.db.write("ILRCMD", -5.0)
        b.step(0.1)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Commands stopped"
    assert b.link.d.get(FD_PITCH) != 7.0


def test_a_command_from_before_eng_is_never_flown(database):
    b = Bench(database)
    b.command(pitch=9.0, bank=30.0)         # left on the bus
    b.send("ENG")
    b.step(0.1)
    assert (b.link.d[FD_PITCH], b.link.d[FD_ROLL]) == (1.5, -4.0)   # the attitude held


def test_the_rate_is_never_below_10_hz():
    """ILPITCH and ILROLL at 10 Hz or faster: the guidance computer's
    anti-windup reads them (3.6.1)."""
    assert inner.Plugin("xplane_inner", {"rate_hz": 5}, {}).rate_hz == 10
    assert inner.Plugin("xplane_inner", {}, {}).rate_hz == inner.RATE_HZ


def test_every_command_stopping_lets_go(database):
    b = Bench(database)
    b.engage()
    b.step(inner.COMMAND_LOSS_S + 0.3)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Commands stopped"
    assert b.link.d[OVERRIDE] == 0


def test_an_engage_with_no_command_lets_go(database):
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


def test_a_command_with_no_eng_is_not_flown(database):
    b = Bench(database)
    b.fly(0.5)
    assert FD_PITCH not in b.link.d
    assert b.link.d[OVERRIDE] == 0
    assert SERVOS_ON not in b.link.cmds


def test_an_ias_target_is_held_and_echoed(database):
    """ILOOP5: IAS is the guidance computer's law; the inner loop holds the
    target as its bound and echoes it, as any other."""
    b = Bench(database)
    b.engage()
    b.send("IAS 110")
    b.fly(0.2)
    assert b.r("ILVERT") == "IAS 110"
    assert b.r("ILMSG") == ""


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


# --------------------------------------------------------------------------
# The bounds and limits (section 9.11; ATTBOUND1)
# --------------------------------------------------------------------------
def test_it_reads_its_own_state_for_the_bounds():
    names = dict(inner.DREFS)
    assert names["alt"] == "sim/cockpit2/gauges/indicators/altitude_ft_pilot"
    assert names["vs"] == "sim/cockpit2/gauges/indicators/vvi_fpm_pilot"
    assert names["heading"] == "sim/flightmodel/position/psi"
    assert names["track"] == "sim/flightmodel/position/hpath"
    assert names["tas"] == "sim/flightmodel/position/true_airspeed"
    assert names["vy"] == "sim/flightmodel/position/local_vy"
    own = XplaneInner.own({"alt": 6500.0, "vs": -300.0, "heading": 91.0, "track": 93.0,
                           "pitch": 1.0, "roll": 2.0, "tas": 77.1666, "vy": -1.524})
    assert own[:7] == (6500.0, -300.0, 91.0, 93.0, 1.0, 2.0, own.tas)
    assert abs(own.geo + 300.0) < 0.01
    assert abs(own.tas - 150.0) < 0.01


def test_a_bank_past_the_limit_is_clipped_and_said(database):
    b = Bench(database)
    b.engage()
    b.fly(4.0, pitch=2.0, bank=40.0)        # TRK 90.0 20: 23 at most
    assert b.link.d[FD_ROLL] == 23.0
    assert b.r("ILROLL") == 23.0
    assert b.r("ILMSG") == "Command clipped: bank"
    assert b.r("ILENG") is True


def test_a_pitch_past_the_limit_is_clipped(database):
    """At 120 KTAS, where VSLIM1's descent limit is past -10 deg: the pitch
    limit holds."""
    b = Bench(database)
    b.link.v["tas"] = 120.0 * inner.MPS_PER_KT
    b.engage()
    b.fly(12.0, pitch=-20.0)
    assert b.link.d[FD_PITCH] == -10.0
    assert b.r("ILPITCH") == -10.0


def test_a_dive_past_the_descent_limit_is_clipped(database):
    """VSLIM1: at 150 KTAS level, 1.5 deg nose up, the pitch that flies
    2,500 fpm down plus the 250 fpm margin is above -10 deg, and X-Plane is
    written that, not the command."""
    b = Bench(database)
    b.engage()
    b.fly(12.0, pitch=-20.0)
    v = 150.0 * inner_loop.FPM_PER_KT
    want = 1.5 + math.degrees(math.asin((inner_loop.VS_LIMITS[0] - inner_loop.VS_LIMIT_MARGIN_FPM) / v))
    assert b.link.d[FD_PITCH] == pytest.approx(want, abs=0.01)
    assert b.r("ILPITCH") == pytest.approx(want, abs=0.01)


def test_past_the_selected_altitude_lets_go(database):
    """VS -500 6000, and X-Plane's own altimeter 150 ft below it, still
    descending: the provider lets go, servos off, with the reason. A target
    is judged from 3 s after it is first held (the arrest's time)."""
    b = Bench(database)
    b.engage()
    b.fly(1.5)
    b.link.v.update(alt=5850.0, vs=-800.0)
    b.fly(0.3)
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Past selected altitude"
    assert b.link.cmds[-1] == SERVOS_OFF and b.link.d[OVERRIDE] == 0


def test_a_frozen_vsi_is_air_data_lost(database, caplog):
    """X-Plane's inertial vertical velocity goes to -1,500 fpm while its VSI
    stays at 0: the two disagree, and it lets go. The check's numbers go to
    the log as a warning (AIRLAG1: Bill's bench release left only "Air data
    lost")."""
    b = Bench(database)
    b.engage()
    for i in range(80):
        b.link.v["vy"] = -min(1500.0, 300.0 * i * 0.1) * inner.M_PER_FT / 60.0
        if i % 5 == 0:
            b.send("TRK 90.0 20")
        b.fly(0.1)
        if not b.r("ILENG"):
            break
    assert b.r("ILENG") is False
    assert b.r("ILMSG") == "Air data lost"
    said = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("inner loop: air data lost: VS +0 fpm in" in m for m in said), said
