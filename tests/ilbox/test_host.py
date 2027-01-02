#  SPDX-License-Identifier: GPL-2.0-or-later
"""The box's host: one writer both ways, X-Plane's servo entry, and the
netfix parent (ILOOP2, fix-gateway#721; doc/own_inner_loop.md section 1)."""

import logging
import time

import pytest

from fixgw import inner_loop
from fixgw.ilbox.netfix_parent import BUS, NetfixParent
from fixgw.plugins.xplane.inner import XplaneInner
from tests.core_flown import CoreFlown
from tests.plugins.guidance.test_guidance import Flight, Parent


@pytest.fixture
def flight(database):
    made = []

    def make(**kw):
        kw.setdefault("tas", 160.0)
        kw.setdefault("alt", 7000.0)
        f = Flight(database, standin=CoreFlown, **kw)
        made.append(f)
        return f
    yield make
    for f in made:
        f.gc.close()
        f.il.close()


# --------------------------------------------------------------------------
# X-Plane's servo entry (XPB-036)
# --------------------------------------------------------------------------
class ShippedBox(CoreFlown):
    """The box with its own declaration, none planted."""

    PLANTED = None


class SimOnlyBox(CoreFlown):
    """The box as it declared itself before ILBOUND1."""

    PLANTED = ("SIM",)


@pytest.fixture
def shipped(database):
    made = []

    def make(standin=ShippedBox):
        f = Flight(database, standin=standin, tas=160.0, alt=7000.0)
        made.append(f)
        return f
    yield make
    for f in made:
        f.gc.close()
        f.il.close()


def test_it_declares_its_bounds_limits_and_own_attitude(shipped):
    """ILMON1 (section 9.13), as ILBOUND1 makes them true: every command goes
    through 9.11's items 1 and 2 on the box's own sensors, and its attitude is
    its own read of X-Plane, not the bus's (Bill, 2027-01-01). Not OWNADC:
    its air data is X-Plane's."""
    f = shipped()
    f.step(0.5)
    assert f.r("ILMON") == "BOUNDS,LIMITS,OWNATT,SIM"


def test_the_shipped_box_engages_at_the_soft_ifr_tier(shipped):
    """The guidance computer's default tier, with no planted words: AP
    engages the box at attitude level."""
    f = shipped()
    assert f.gc.tier == "soft_ifr"
    f.press("AP")
    f.step(2.0)
    assert f.r("APENG") is True and f.r("ILENG") is True
    assert f.il.box.engaged is True


def test_a_box_that_declares_only_sim_is_still_refused(shipped):
    """Bill, 2026-12-28 (AER-9300): no bounds, no engage, whatever the tier
    says: the refusal the box met before ILBOUND1 still stands."""
    f = shipped(SimOnlyBox)
    f.press("AP")
    f.step(2.0)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "AP refused: servo controller has no limits of its own"
    assert f.il.box.engaged is False


def test_engaged_it_drives_the_servo_entry_and_let_go_it_clears_it(flight):
    f = flight()
    f.engage()
    f.step(1.0)
    link = f.il.link
    assert link.override == 1.0
    assert f.r("ILENG") is True
    assert f.r("ILCAPS") == "HDG,TRK,ALT,VS,IAS,PATT,RATT"
    f.press("DISC")
    f.step(1.0)
    assert f.r("ILENG") is False
    assert link.override == 0.0 and link.servo == [0.0, 0.0]
    assert f.r("ILPEFF") == 0.0


def test_it_turns_x_planes_own_servos_off_before_it_flies(flight):
    f = flight()
    f.il.link.servos_on = True
    f.engage()
    f.step(1.0)
    assert f.il.link.servos_on is False
    assert f.r("ILENG") is True


def test_x_planes_servos_that_stay_on_are_a_release(flight):
    f = flight()
    link = f.il.link
    link.cmnd = lambda name: None           # X-Plane ignores the servos-off command
    link.servos_on = True
    f.press("AP")
    f.step(3.0)
    assert f.r("ILENG") is False
    assert "X-Plane servos stayed on" in (f.r("ILMSG") + f.il.box.dropped)


def test_a_packet_stamped_after_the_cycle_began_is_fresh(flight):
    """The poll stamps a packet after the cycle's own time: a negative age
    (the bench rehearsal's "Pitch sensor lost" at every engage)."""
    f = flight()
    link = f.il.link
    real = link.poll

    def late():
        real()
        link.at = f.il.t + 0.001
    link.poll = late
    f.engage()
    f.step(1.0)
    assert f.r("ILENG") is True


def test_x_plane_going_silent_lets_go(flight):
    f = flight()
    f.engage()
    f.step(1.0)
    f.il.link.silent = True
    f.step(2.0)
    assert f.il.box.engaged is False
    # No frames, no simulator clock: the link's loss (1 s) lets go.
    assert f.il.box.dropped == "X-Plane link lost"


def test_a_frozen_simulator_is_no_sensor_loss(flight):
    """Session s1: X-Plane froze for 0.69 s of wall time and 0.06 s of its
    own. Frames late on the wall clock, with the simulator's clock stopped
    too, are no loss: the airplane did not move."""
    f = flight()
    f.engage()
    f.step(1.0)
    f.il.paused = True                      # wall time runs, X-Plane's clock does not
    f.il.link.silent = True                 # and no frames come
    f.step(0.7)
    f.il.link.silent = False
    f.il.paused = False
    f.step(1.0)
    assert f.r("ILENG") is True and f.il.box.engaged


def test_frames_lost_while_the_simulator_moves_are_a_sensor_loss(flight):
    """The simulator's clock moved 0.3 s between two frames the core saw:
    it flew blind that long, past the 0.2 s timeout."""
    f = flight()
    f.engage()
    f.step(1.0)
    f.il.link.simt += 0.3
    f.step(0.1)
    assert f.il.box.dropped == "Pitch sensor lost"


def test_eng_with_no_x_plane_is_refused(flight):
    f = flight()
    f.il.link.silent = True
    f.il.link.at = None
    f.il.link.v = {}
    f.press("AP")
    f.step(1.0)
    assert f.r("ILENG") is False


def test_a_sim_pause_holds_everything_and_drops_nothing(flight):
    f = flight()
    f.engage()
    f.step(1.0)
    link = f.il.link
    f.il.paused = True                      # the clock runs, X-Plane's does not
    f.step(0.1)                             # the frame before the pause, taken
    de = list(link.servo)
    f.step(0.5)                             # inside ILPCMD's tol: the commands keep coming
    assert f.r("ILENG") is True
    assert link.servo == pytest.approx(de, abs=1e-6)


# --------------------------------------------------------------------------
# One writer, both ways
# --------------------------------------------------------------------------
def test_a_gateway_inner_loop_does_not_open_while_another_writes_the_keys(database):
    """The in-gateway half of the claim: X-Plane's inner loop stays off
    while the box's writes are fresh in the database."""
    netfix = _as_plugin("netfix")
    netfix(database.write, "ILPITCH", 1.5)
    assert database.get_raw_item("ILPITCH").writers == ["netfix"]
    xp = XplaneInner(Parent("xplane_inner"), link=_NoLink())
    assert xp.enabled is False


def test_a_gateway_inner_loop_opens_once_the_others_writes_are_old(database, monkeypatch):
    _as_plugin("netfix")(database.write, "ILENG", False)
    later = time.time() + 5.0
    monkeypatch.setattr(inner_loop.time, "time", lambda: later)
    xp = XplaneInner(Parent("xplane_inner"), link=_NoLink())
    assert xp.enabled is True
    xp.close()


def _as_plugin(module):
    """A call made from a module of ``fixgw.plugins.<module>``: the
    database credits its writes to that plugin (database._writer)."""
    g = {"__name__": "fixgw.plugins." + module}
    exec("def call(fn, *a):\n    return fn(*a)\n", g)
    return g["call"]


class _NoLink:
    v, at = {}, None

    def poll(self):
        pass

    def dref(self, *a):
        pass

    def cmnd(self, *a):
        pass


class FakeClient:
    """``fixgw.netfix.Client``'s calls, over a dict, with the gateway's
    sentences pushed by the test."""

    TYPES = {"ILENG": "bool", "ILCMD": "str", "ILCAPS": "str", "ILMSG": "str",
             "ILLAT": "str", "ILVERT": "str"}

    def __init__(self):
        self.values, self.writes, self.cb, self.subs = {}, [], None, []

    def getReport(self, key):
        dtype = self.TYPES.get(key, "float")
        tol = 0 if key in ("ILCMD",) else 1000
        return [key, "desc", dtype, "0", "1", "", str(tol), ""]

    def read(self, key):
        return (key, self.values.get(key, "0"), "")

    def setDataCallback(self, func):
        self.cb = func

    def subscribe(self, key):
        self.subs.append(key)

    def write(self, key, value, flags=""):
        self.writes.append((key, value))

    def push(self, key, value, flags=""):
        """``flags`` as the client hands them on: the letters set."""
        self.cb([key, str(value), flags])


def parent_on(client, clock=time.time):
    keys = ("ILCMD",) + inner_loop.ATT_KEYS + inner_loop.STATE_KEYS
    p = NetfixParent(client, keys, watch=inner_loop.STATE_KEYS, log=logging.getLogger("t"),
                     clock=clock)
    p.open()
    return p


def test_the_parent_subscribes_and_writes_through_to_the_gateway():
    c = FakeClient()
    p = parent_on(c)
    assert set(c.subs) == set(p.keys)
    p.db_write("ILENG", True)
    p.db_write("ILPITCH", 2.5)
    assert c.writes == [("ILENG", "1"), ("ILPITCH", 2.5)]
    assert p.db_read("ILENG")[0] is True
    assert p.db_get_item("ILENG").writers == []     # its own write is nobody else's
    assert p.db_get_item("ILENG").tol == 1000


def test_a_sentence_bringing_back_its_own_value_is_not_another_writer():
    c = FakeClient()
    p = parent_on(c)
    p.db_write("ILPITCH", 2.5)
    c.push("ILPITCH", "2.5", "o")              # the old flag, set as the tol ran out
    assert p.db_read("ILPITCH")[2] is True
    assert p.foreign is None
    assert p.db_get_item("ILPITCH").writers == []


def test_a_key_going_old_is_no_write_and_a_fresh_one_after_it_is():
    """A restarted box hears its own last values go old: that is no other
    inner loop (the bench rehearsal). A write clears the old flag, so a
    fresh sentence after an old one is a write, even of the same value."""
    c = FakeClient()
    c.values["ILCAPS"] = "HDG,TRK,ALT,VS,IAS,PATT,RATT"
    p = parent_on(c)
    c.push("ILCAPS", "HDG,TRK,ALT,VS,IAS,PATT,RATT", "o")
    assert p.foreign is None and p.db_get_item("ILCAPS").writers == []
    c.push("ILCAPS", "HDG,TRK,ALT,VS,IAS,PATT,RATT", "")
    assert p.foreign == "ILCAPS"


def test_the_same_value_written_again_is_heard_each_time():
    """ILRCMD 0.0, every cycle in level flight: each one is a write (the
    bench rehearsal's "Commands stopped" when they were taken for flag
    changes). A flag changed on the same value is not."""
    c = FakeClient()
    p = parent_on(c)
    stamps = []
    p.db_callback_add("ILRCMD", lambda k, v, u: stamps.append(p.db_get_item("ILRCMD").timestamp))
    for _ in range(3):
        c.push("ILRCMD", "0.0")
        time.sleep(0.002)
    assert len(set(stamps)) == 3
    c.push("ILRCMD", "0.0", "b")                # bad set by a plugin: a flag change
    assert stamps[-1] == stamps[-2]


def test_another_writers_value_marks_it_and_fires_the_callbacks():
    c = FakeClient()
    p = parent_on(c)
    heard = []
    p.db_callback_add("ILCMD", lambda k, v, u: heard.append(v[0]))
    c.push("ILCMD", "7 ENG")
    assert heard == ["7 ENG"]
    assert p.foreign is None                    # ILCMD is the guidance computer's
    p.db_write("ILPITCH", 2.5)
    c.push("ILPITCH", "-1.0")
    assert p.foreign == "ILPITCH"
    assert BUS in p.db_get_item("ILPITCH").writers


def test_the_box_does_not_open_beside_a_live_inner_loop():
    """The box's half of the claim: a state key heard within its tol."""
    c = FakeClient()
    p = parent_on(c)
    c.push("ILENG", "1")                        # heard during the listen
    log = logging.getLogger("t")
    p.log = log
    from fixgw.ilbox.host import IlBox
    from tests.core_flown import ModelLink
    box = IlBox(p, ModelLink(None), core=None)
    assert box.enabled is False


def test_a_second_inner_loop_heard_while_running_stops_the_box_for_good(flight):
    f = flight()
    f.engage()
    f.step(1.0)
    f.il.box.parent.foreign = "ILPITCH"         # what the netfix parent sets
    f.step(0.5)
    assert f.il.box.quiet is True
    assert f.il.box.engaged is False
    assert f.il.link.override == 0.0
    f.il.box.parent.foreign = None
    f.press("AP")
    f.step(1.0)
    assert f.il.box.engaged is False            # until it is started again


def test_the_box_writes_its_keys_by_literal_name():
    """The writer register's scan credits a writer only by the literal key
    (tools/check_key_writers.py)."""
    import inspect
    from fixgw.ilbox import host
    src = inspect.getsource(host)
    for key in inner_loop.STATE_KEYS:
        assert 'w("%s"' % key in src, key


def test_engaged_while_the_yoke_holds_the_trim_the_core_takes_it_over(flight):
    """The core's trim integrators start from the surface flown, servo plus
    yoke, where X-Plane adds them. X-Plane's servos read 0 while the pilot's
    yoke holds the trim aileron; seeded from the servo alone, the core flew
    the bank 0.87 deg off its command after the hand let go, decaying over
    the roll trim's 50 s (ILOOP4's session l4, as AERO traced it)."""
    from tests.sr22_surface import L_DA
    f = flight()
    trim = -0.03
    f.il.air.l_0 = -L_DA * trim             # the airframe needs -0.03 of aileron, wings level
    f.il.link.yoke = (0.0, trim)            # the pilot's hand holds it
    f.step(3.0)
    assert abs(f.il.air.bank) < 0.5 and abs(f.il.air.p) < 0.2
    f.engage()
    for i in range(15):                     # the hand ramps out over 1.5 s
        f.il.link.yoke = (0.0, trim * (1.0 - (i + 1) / 15.0))
        f.step(0.1)
    f.step(20.0)
    off = abs(f.il.air.bank - f.r("ILRCMD"))
    assert off < 0.2, off


def test_engaged_while_the_yoke_holds_pitch_trim_nothing_jumps(flight):
    """The same hand-over in pitch, as session l4's (0.12 of nose-up yoke):
    the core's surface includes the yoke held at the engage, and X-Plane adds
    the yoke to the servo, so the box takes what the hand still holds off its
    servo until the hand lets go. Without that the trim is flown twice while
    the hand ramps out: 0.13 g and 0.6 deg on the model at 0.10 of trim."""
    from tests.sr22_surface import M_DE
    f = flight()
    air = f.il.air
    trim = 0.12
    air.m_0 -= M_DE * trim                  # the airframe now needs +0.12 more elevator
    f.il.link.yoke = (trim, 0.0)            # the pilot's hand holds it
    f.step(3.0)
    p0 = air.pitch
    assert abs(air.q) < 0.3
    f.engage()
    worst = load = 0.0
    for i in range(50):                     # the hand ramps out over 2 s
        f.il.link.yoke = (trim * max(0.0, 1.0 - (i + 1) / 20.0), 0.0)
        f.step(0.1)
        worst = max(worst, abs(f.il.air.pitch - p0))
        load = max(load, abs(f.il.air.load - 1.0))
    assert worst <= 0.5, worst
    assert load <= 0.05, load


def test_engaged_pulling_past_the_cores_authority_the_excess_stays_the_pilots(flight):
    """Held past the core's 0.5 of elevator at the engage: the core's surface
    is clamped to 0.5, so only what it absorbed comes off the servo, and the
    pilot's excess stays on the surface while the hand holds."""
    from tests.sr22_surface import M_DE
    f = flight()
    air = f.il.air
    trim = 0.60
    air.m_0 -= M_DE * trim
    f.il.link.yoke = (trim, 0.0)
    f.step(3.0)
    p0 = air.pitch
    f.engage()
    worst = load = 0.0
    for _ in range(30):                     # the hand holds 3 s
        f.step(0.1)
        worst = max(worst, abs(f.il.air.pitch - p0))
        load = max(load, abs(f.il.air.load - 1.0))
    assert worst <= 0.5, worst
    assert load <= 0.05, load
