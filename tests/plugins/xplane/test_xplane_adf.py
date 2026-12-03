"""X-Plane as the ADF receiver (ADF1, AER-6955).

The adapter writes ADF1RB with the receiver's flags, and ADF1MODE and
ADF1FREQ both ways (a pilot's mode request and tune go to the sim, ADF3). These tests run it on the real
database the default configuration loads, so every key is read back with its
real type, range and tol. The sim is a dict of dataref values fed through the
same RREF indices the plugin subscribes.
"""

import struct
import time
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane import adf

# ADF on, tuned to 362 kHz, a station heard 30 degrees right of the nose.
TUNED = {"rb": 30.0, "freq": 362.0, "power": 2, "ident0": 72.0}
INDEX = {name: adf.ADF_RREF_BASE + i for i, (name, _d) in enumerate(adf.DATAREFS)}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Sim:
    """The adapter, its clock, the packets it sent, and the sim's datarefs."""

    def __init__(self, database, config=None, state=None):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.adf = adf.Adf(self.parent, self.sent.append, config,
                           clock=self.clock)
        self.state = dict(TUNED if state is None else state)

    def reply(self, dt=0.1, **changes):
        """Advance the clock, apply changes to the sim, deliver one reply."""
        self.clock.t += dt
        self.state.update(changes)
        for name, value in self.state.items():
            assert self.adf.feed(INDEX[name], value)
        self.adf.publish()

    def bus(self, key):
        """(value, old, bad, fail) as the bus reads them."""
        r = self.db.read(key)
        return (round(r[0], 3), r[2], r[3], r[4])

    def drefs(self):
        out = []
        for p in self.sent:
            head, value, path = struct.unpack("<4sxf500s", p)
            assert head == b"DREF"
            out.append((path.rstrip(b"\x00").decode(), value))
        return out


@pytest.fixture
def sim(database):
    return Sim(database)


def test_every_dataref_is_subscribed_once_on_its_own_index(sim):
    subs = sim.adf.subscriptions()
    assert [d for _i, d in subs] == [d for _n, d in adf.DATAREFS]
    assert len({i for i, _d in subs}) == len(subs)
    assert all(i >= adf.ADF_RREF_BASE for i, _d in subs)


def test_tuned_and_receiving(sim):
    sim.reply()
    assert sim.bus("ADF1RB") == (30.0, False, False, False)
    assert sim.bus("ADF1MODE") == (2, False, False, False)
    assert sim.bus("ADF1FREQ") == (362.0, False, False, False)
    assert sim.sent == []                   # nothing was tuned


def test_mode_follows_the_power_switch_and_ant_off_fail_the_bearing(sim):
    # X-Plane adf1_power: 0 off, 1 antenna, 2 on, 3 tone (BFO).
    for power, mode, rb_fail in ((0, 0, True), (1, 1, True), (2, 2, False),
                                 (3, 3, False), (1, 1, True), (2, 2, False)):
        sim.reply(power=power)
        assert sim.bus("ADF1MODE") == (mode, False, False, False), power
        rb = sim.bus("ADF1RB")
        assert rb[3] is rb_fail, power
        assert rb[0] == (0.0 if rb_fail else 30.0), power


def test_test_position_fails_the_mode_and_the_bearing(sim):
    sim.reply(power=4)
    assert sim.bus("ADF1MODE")[3] is True
    assert sim.bus("ADF1RB")[3] is True
    sim.reply(power=2)
    assert sim.bus("ADF1MODE") == (2, False, False, False)
    assert sim.bus("ADF1RB") == (30.0, False, False, False)


def test_no_station_heard_makes_the_bearing_bad_not_failed(sim):
    sim.reply(ident0=0.0)
    assert sim.bus("ADF1RB") == (30.0, False, True, False)
    sim.reply(ident0=72.0)
    assert sim.bus("ADF1RB") == (30.0, False, False, False)


def test_bearing_is_wrapped_to_0_360(sim):
    for raw, want in ((360.0, 0.0), (-10.0, 350.0), (370.0, 10.0), (359.5, 359.5)):
        sim.reply(rb=raw)
        assert sim.bus("ADF1RB")[0] == want, raw


def test_nothing_is_written_until_every_dataref_is_heard(database):
    s = Sim(database, state={"rb": 30.0, "freq": 362.0, "power": 2})
    before = database.read("ADF1RB")
    s.reply()
    assert database.read("ADF1RB")[0] == before[0]
    assert s.bus("ADF1FREQ")[0] == 190.0    # the schema initial: never written


def test_a_silent_sim_writes_nothing_and_the_keys_go_old(sim, monkeypatch):
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])
    sim.reply()
    for key in adf.KEYS:
        assert sim.db.read(key)[2] is False, key
    now[0] += 2.1                           # past the keys' 2 s tol
    sim.clock.t += 2.1
    sim.adf.publish()
    sim.adf.poll()
    for key in adf.KEYS:
        assert sim.db.read(key)[2] is True, key


def test_a_pilot_tune_is_sent_to_the_sim_and_held_until_it_shows(sim):
    sim.reply()
    sim.db.write("ADF1FREQ", 415.0)
    sim.adf.poll()
    assert sim.drefs() == [(adf.FREQ_DREF, 415.0)]
    # A reply already in flight still carries the old frequency: the bus
    # keeps the pilot's, and nothing is sent back.
    sim.reply()
    assert sim.bus("ADF1FREQ")[0] == 415.0
    sim.reply(freq=415.0)
    assert sim.bus("ADF1FREQ")[0] == 415.0
    sim.reply()
    assert len(sim.drefs()) == 1


def test_a_tune_the_sim_does_not_take_is_let_go(sim):
    sim.reply()
    sim.db.write("ADF1FREQ", 415.0)
    sim.adf.poll()
    sim.reply(dt=adf.TUNE_SETTLE_S + 0.1)   # the sim still holds 362
    assert sim.bus("ADF1FREQ")[0] == 362.0
    sim.reply()
    assert sim.drefs() == [(adf.FREQ_DREF, 415.0)]   # not sent again


def test_the_sims_own_tune_reaches_the_bus_and_is_not_sent_back(sim):
    sim.reply()
    sim.reply(freq=1750.0)                  # turned on the sim's own panel
    assert sim.bus("ADF1FREQ")[0] == 1750.0
    sim.adf.poll()
    assert sim.sent == []


def test_a_tune_before_the_sim_is_heard_waits(sim):
    sim.db.write("ADF1FREQ", 415.0)
    sim.adf.poll()
    assert sim.sent == []
    sim.reply()                             # the sim's frequency is the active one
    assert sim.bus("ADF1FREQ")[0] == 362.0
    assert sim.sent == []


# ---------------------------------------------------------------------------
# Mode request (ADF3): the pilot asks through the receiver
# ---------------------------------------------------------------------------

def test_a_pilot_mode_request_is_sent_to_the_sim_and_held_until_it_shows(sim):
    sim.reply(power=2)
    sim.db.write("ADF1MODE", 1)             # ANT
    sim.adf.poll()
    assert sim.drefs() == [(adf.POWER_DREF, 1.0)]
    # A reply in flight still says ADF: the bus keeps the request, nothing
    # is sent back, and the bearing follows the mode the sim is really in.
    sim.reply()
    assert sim.bus("ADF1MODE") == (1, False, False, False)
    assert sim.bus("ADF1RB") == (30.0, False, False, False)
    sim.reply(power=1)
    assert sim.bus("ADF1MODE") == (1, False, False, False)
    assert sim.bus("ADF1RB")[3] is True     # ANT measures no bearing
    sim.reply()
    assert len(sim.drefs()) == 1


def test_each_requestable_mode_reaches_the_sim(sim):
    sim.reply(power=1)
    for mode in (2, 3, 1):                  # ADF, BFO, ANT
        sim.db.write("ADF1MODE", mode)
        sim.adf.poll()
        sim.reply(power=mode)
        assert sim.bus("ADF1MODE") == (mode, False, False, False)
    assert sim.drefs() == [(adf.POWER_DREF, 2.0), (adf.POWER_DREF, 3.0),
                           (adf.POWER_DREF, 1.0)]


def test_a_mode_request_the_sim_does_not_take_is_let_go(sim):
    sim.reply(power=2)
    sim.db.write("ADF1MODE", 3)
    sim.adf.poll()
    sim.reply(dt=adf.TUNE_SETTLE_S + 0.1)   # the sim stays in ADF
    assert sim.bus("ADF1MODE")[0] == 2
    sim.reply()
    assert sim.drefs() == [(adf.POWER_DREF, 3.0)]    # not sent again


def test_the_sims_own_mode_change_reaches_the_bus_and_is_not_sent_back(sim):
    sim.reply(power=2)
    sim.reply(power=3)                      # switched on the sim's own panel
    assert sim.bus("ADF1MODE")[0] == 3
    sim.adf.poll()
    assert sim.sent == []


def test_a_mode_request_before_the_sim_is_heard_waits(sim):
    sim.db.write("ADF1MODE", 3)
    sim.adf.poll()
    assert sim.sent == []
    sim.reply(power=2)
    assert sim.bus("ADF1MODE")[0] == 2
    assert sim.sent == []


def test_a_tune_and_a_mode_request_together_are_both_sent(sim):
    sim.reply()
    sim.db.write("ADF1FREQ", 415.0)
    sim.db.write("ADF1MODE", 3)
    sim.adf.poll()
    assert sorted(sim.drefs()) == sorted([(adf.FREQ_DREF, 415.0),
                                          (adf.POWER_DREF, 3.0)])


def test_frequency_scale_converts_both_ways(database):
    s = Sim(database, config={"frequency_scale": 0.01},
            state=dict(TUNED, freq=36200.0))
    s.reply()
    assert s.bus("ADF1FREQ")[0] == 362.0
    s.db.write("ADF1FREQ", 415.5)
    s.adf.poll()
    assert s.drefs() == [(adf.FREQ_DREF, pytest.approx(41550.0))]


def test_adapter_is_off_without_the_adf_keys(database, monkeypatch):
    parent = plugin_base.PluginBase("xplane", {}, {})
    real = parent.db_get_item

    def no_adf(key):
        if key.startswith("ADF1"):
            raise KeyError(key)
        return real(key)

    monkeypatch.setattr(parent, "db_get_item", no_adf)
    a = adf.Adf(parent, lambda p: None)
    assert a.enabled is False
    assert a.subscriptions() == []


# ---------------------------------------------------------------------------
# Wiring into the plugin
# ---------------------------------------------------------------------------

def _thread(database, enabled=True):
    parent = plugin_base.PluginBase("xplane", {}, {})
    parent.config = {"udp_in": 49001, "udp_out": 49000,
                     "datarefs": {"NAV1CDI": "sim/cockpit/radios/nav1_hdef_dot"}}
    if enabled:
        parent.config["adf"] = {"enabled": True}
    with patch("socket.socket"):
        return MainThread(parent)


def test_plugin_subscribes_the_adapters_datarefs(database):
    th = _thread(database)
    th.subscribe_datarefs(10)
    sent = [struct.unpack("<4sxii400s", c.args[0])
            for c in th.sock.sendto.call_args_list]
    by_index = {i: d.rstrip(b"\x00").decode() for _h, _f, i, d in sent}
    assert by_index[1000] == "sim/cockpit/radios/nav1_hdef_dot"
    for name, dref in adf.DATAREFS:
        assert by_index[INDEX[name]] == dref


def test_plugin_routes_an_rref_reply_to_the_adapter(database):
    th = _thread(database)
    body = b"".join(struct.pack("<If", INDEX[n], v) for n, v in TUNED.items())
    th._ingest_rref(b"RREF," + body)
    assert database.read("ADF1RB")[0] == 30.0
    assert database.read("ADF1FREQ")[0] == 362.0


def test_plugin_has_no_adapter_unless_enabled(database):
    assert _thread(database, enabled=False).adf is None


def test_shipped_xplane_yaml_enables_the_adapter_and_has_no_plain_adf_rows():
    cfg = yaml.safe_load(
        Path("src/fixgw/config/connections/xplane.yaml").read_text())["xplane"]
    assert cfg["adf"]["enabled"] is True
    for key in adf.KEYS + ("ADF1BRG",):
        assert key not in cfg["datarefs"]
        assert key not in cfg.get("dataref_writes", {})
