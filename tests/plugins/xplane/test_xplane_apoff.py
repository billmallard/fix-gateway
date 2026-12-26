"""X-Plane's own autopilot and flight director stay off while ours flies
(XPAPOFF1, fix-gateway#715).

With X-Plane not the autopilot source, the adapter presses X-Plane's
servos_fdir_off while APENG reads engaged and X-Plane's servos or flight
director read on: silently at the engage, and with a message on APMSG,
through the source holding the autopilot keys, when either comes back on
later. With X-Plane as the source (the bench's ``xplane`` position) it is not
built.

The adapter runs alone on the real database with a fake clock; the holder of
the autopilot keys is a stand-in that only queues what it is told.
"""

import queue
from unittest.mock import MagicMock, patch

import pytest

import fixgw.plugin as plugin_base
from fixgw import autopilot
from fixgw.plugins.xplane import MainThread, apoff

OFF = b"CMND\x00sim/autopilot/servos_fdir_off"
SERVOS = apoff.APOFF_RREF_BASE
FD = apoff.APOFF_RREF_BASE + 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Source:
    """Holds the autopilot keys, as the guidance computer does."""

    def __init__(self):
        self.requests = queue.Queue()

    def said(self):
        out = []
        while not self.requests.empty():
            out.append(self.requests.get_nowait().text)
        return out


class Bench:
    def __init__(self, database):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.apoff = apoff.ApOff(self.parent, self.sent.append,
                                 clock=self.clock)
        self.source = Source()
        autopilot.release_all()
        assert autopilot.claim(autopilot.AUTOPILOT_KEYS, "guidance",
                               self.source) is None
        self.ours(False)
        self.sim(servos=0, fd=0)

    def ours(self, engaged, **flags):
        flags = {"old": False, "bad": False, "fail": False, **flags}
        self.db.get_raw_item("APENG").set(engaged, **flags)

    def sim(self, servos, fd):
        """One reply of each dataref, as X-Plane streams them."""
        assert self.apoff.feed(SERVOS, servos)
        assert self.apoff.feed(FD, fd)

    def step(self, dt=0.1, **sim):
        self.clock.t += dt
        if sim:
            self.sim(**sim)
        else:
            self.sim(servos=self.apoff.raw["servos_on"],
                     fd=self.apoff.raw["fd_mode"])
        self.apoff.poll()

    def presses(self):
        out, self.sent[:] = list(self.sent), []
        return out


@pytest.fixture
def bench(database):
    b = Bench(database)
    yield b
    autopilot.release_all()


def test_subscribes_servos_and_flight_director(bench):
    assert sorted(d for _i, d in bench.apoff.subscriptions()) == [
        "sim/cockpit2/autopilot/flight_director_mode",
        "sim/cockpit2/autopilot/servos_on",
    ]
    assert not bench.apoff.feed(2000, 1.0), "another adapter's reply"


def test_engaging_ours_turns_xplanes_servos_and_fd_off(bench):
    bench.step(servos=1, fd=2)
    assert bench.presses() == [], "ours not engaged: X-Plane's is the pilot's"
    bench.ours(True)
    bench.step()
    assert bench.presses() == [OFF]
    assert bench.source.said() == [], "the engage itself is not news"
    # Not shown off yet: sent again once a second, not every pass.
    for _ in range(9):
        bench.step()
    assert bench.presses() == []
    bench.step()
    assert bench.presses() == [OFF]
    bench.step(servos=0, fd=0)
    for _ in range(30):
        bench.step()
    assert bench.presses() == []
    assert bench.source.said() == []


def test_the_fd_alone_is_turned_off_too(bench):
    """Bill's flight: X-Plane's servos off, its FD on in HDG."""
    bench.ours(True)
    bench.step(servos=0, fd=1)
    assert bench.presses() == [OFF]


def test_a_sim_side_engage_while_ours_flies_is_turned_off_and_said(bench):
    bench.ours(True)
    bench.step()
    assert bench.presses() == []
    bench.step(servos=1, fd=2)
    assert bench.presses() == [OFF]
    assert bench.source.said() == ["X-Plane's own AP and FD came on: turned off"]
    bench.step(dt=1.0)
    assert bench.presses() == [OFF], "pressed again while it reads on"
    assert bench.source.said() == [], "said once"
    bench.step(servos=0, fd=0)
    bench.step(servos=0, fd=2)
    assert bench.presses() == [OFF]
    assert bench.source.said() == ["X-Plane's own FD came on: turned off"]


def test_nothing_is_pressed_unless_ours_reads_engaged(bench):
    for flag in ("old", "bad", "fail"):
        bench.ours(True, **{flag: True})
        bench.step(dt=2.0, servos=1, fd=2)
        assert bench.presses() == [], flag
    bench.ours(False)
    bench.step(dt=2.0)
    assert bench.presses() == []


def test_nothing_is_pressed_on_stale_sim_data(bench):
    bench.ours(True)
    bench.sim(servos=1, fd=2)
    bench.clock.t += apoff.FRESH_S + 0.1
    bench.apoff.poll()
    assert bench.presses() == []


def test_a_new_engagement_starts_silent_again(bench):
    bench.ours(True)
    bench.step()
    bench.ours(False)
    bench.step(servos=1, fd=2)
    bench.ours(True)
    bench.step()
    assert bench.presses() == [OFF]
    assert bench.source.said() == []


def test_with_no_source_holding_the_keys_it_still_turns_them_off(bench):
    autopilot.release_all()
    bench.ours(True)
    bench.step()
    bench.step(servos=1, fd=0)
    assert bench.presses() == [OFF]
    assert autopilot.say("anything") is None


# --------------------------------------------------------------------------
# The xplane position: X-Plane is the autopilot source
# --------------------------------------------------------------------------
def _thread(autopilot_block):
    parent = MagicMock()
    parent.config = {"ipaddress": "10.0.0.99", "udp_in": 49001,
                     "udp_out": 49002}
    if autopilot_block is not None:
        parent.config["autopilot"] = autopilot_block
    with patch("socket.socket"):
        return MainThread(parent)


def test_not_built_with_xplane_as_the_autopilot_source():
    autopilot.release_all()
    try:
        t = _thread({"enabled": True})
        assert t.autopilot is not None
        assert "ap_off" not in t.adapters and t.ap_off is None
        assert not apoff.ApOff(MagicMock(), None, source=True).enabled
    finally:
        autopilot.release_all()


def test_built_in_the_ours_position():
    """The bench with the guidance computer as its autopilot: the autopilot
    block off (doc/sitl_bench.md)."""
    for block in ({"enabled": False}, None):
        t = _thread(block)
        assert t.autopilot is None
        assert "ap_off" in t.adapters


def test_built_when_another_source_holds_the_keys():
    """Asked for, but the guidance computer opened first: X-Plane's
    adapter stays off, so X-Plane's own is kept off instead."""
    autopilot.release_all()
    try:
        autopilot.claim(autopilot.AUTOPILOT_KEYS, "guidance", object())
        t = _thread({"enabled": True})
        assert t.autopilot is None
        assert "ap_off" in t.adapters
    finally:
        autopilot.release_all()


def test_off_without_apeng_in_the_database():
    parent = MagicMock()
    parent.db_get_item.side_effect = KeyError("APENG")
    assert not apoff.ApOff(parent, None).enabled


def test_nothing_is_pressed_while_xplanes_servos_are_our_inner_loop(bench):
    """ATTX1: the guidance computer flies through X-Plane's servos
    (fixgw.plugins.xplane.inner), so they must stay on."""
    from fixgw.inner_loop import INNER_LOOP_KEYS

    class Inner:
        XPLANE_SERVOS = True
    holder = Inner()
    assert autopilot.claim(INNER_LOOP_KEYS, "xplane_inner", holder) is None
    bench.ours(True)
    bench.step(servos=1, fd=2)
    bench.step(1.5)
    assert bench.presses() == []
    autopilot.release(INNER_LOOP_KEYS, holder)
    bench.step(1.5)
    assert bench.presses() == [OFF], "another inner loop: X-Plane's own is turned off"
