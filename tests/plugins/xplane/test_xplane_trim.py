"""X-Plane's trim positions on the bus (TRIMSRC1, fix-gateway#722).

The adapter writes TRIMP, TRIMR and TRIMY from the sim's elevator, aileron and
rudder trim ratios, times 100, and holds them old while the sim is silent.
These tests run it on the real database the default configuration loads, so
every key is read back with its real type and range.
"""

import struct
import sys
import types
from unittest.mock import patch

import pytest

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane import trim

INDEX = {key: trim.TRIM_RREF_BASE + i for i, (key, _d) in enumerate(trim.DATAREFS)}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Sim:
    """The adapter, its clock and the sim's trim ratios."""

    def __init__(self, database):
        self.db = database
        self.clock = Clock()
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.trim = trim.Trim(self.parent, None, {}, clock=self.clock)
        self.trim.start()

    def reply(self, dt=0.1, **ratios):
        """Advance the clock and deliver one reply carrying ``ratios``."""
        self.clock.t += dt
        for key, value in ratios.items():
            assert self.trim.feed(INDEX[key], value)
        self.trim.publish()

    def silent(self, dt):
        self.clock.t += dt
        self.trim.poll()

    def bus(self, key):
        """(value, old, bad, fail) as the bus reads them."""
        r = self.db.read(key)
        return (round(r[0], 3), r[2], r[3], r[4])


@pytest.fixture
def sim(database):
    return Sim(database)


def test_each_trim_dataref_is_subscribed_once_on_its_own_index(sim):
    subs = sim.trim.subscriptions()
    assert [d for _i, d in subs] == [d for _k, d in trim.DATAREFS]
    assert len({i for i, _d in subs}) == 3
    assert all(i >= trim.TRIM_RREF_BASE for i, _d in subs)


def test_trim_runs_stop_to_stop_and_the_keys_follow_with_their_sign(sim):
    """Full nose down to full nose up, left to right: -1 to 1 in the sim
    is -100 to 100 on the bus, nose up, right wing down and nose right
    positive. 0.93 is the 2026-12-25 flight's elevator trim."""
    for ratio, percent in ((-1.0, -100.0), (-0.5, -50.0), (0.0, 0.0),
                           (0.93, 93.0), (1.0, 100.0)):
        sim.reply(TRIMP=ratio, TRIMR=ratio, TRIMY=ratio)
        for key in trim.KEYS:
            assert sim.bus(key) == (percent, False, False, False), (key, ratio)


def test_the_axes_are_not_crossed(sim):
    sim.reply(TRIMP=0.25, TRIMR=-0.5, TRIMY=0.75)
    assert [sim.bus(k)[0] for k in ("TRIMP", "TRIMR", "TRIMY")] == [25.0, -50.0, 75.0]


def test_the_keys_are_old_until_the_sim_first_answers(sim):
    for key in trim.KEYS:
        assert sim.bus(key)[1] is True
    sim.silent(5.0)
    sim.reply(TRIMP=0.1, TRIMR=0.0, TRIMY=0.0)
    for key in trim.KEYS:
        assert sim.bus(key)[1] is False


def test_the_keys_go_old_when_the_sim_stops_and_clear_when_it_returns(sim):
    sim.reply(TRIMP=0.3, TRIMR=0.0, TRIMY=0.0)
    sim.silent(trim.FRESH_S * 0.9)
    assert sim.bus("TRIMP") == (30.0, False, False, False)
    sim.silent(trim.FRESH_S * 0.2)
    for key in trim.KEYS:
        assert sim.bus(key)[1] is True
    sim.reply(TRIMP=0.4, TRIMR=0.0, TRIMY=0.0)
    assert sim.bus("TRIMP") == (40.0, False, False, False)


def test_a_value_that_is_not_a_number_is_written_failed_and_clears(sim):
    sim.reply(TRIMP=float("nan"), TRIMR=0.0, TRIMY=0.0)
    assert sim.bus("TRIMP")[3] is True
    assert sim.bus("TRIMR") == (0.0, False, False, False)
    sim.reply(TRIMP=0.2)
    assert sim.bus("TRIMP") == (20.0, False, False, False)


def test_nothing_is_subscribed_or_taken_before_start(database):
    parent = plugin_base.PluginBase("xplane", {}, {})
    t = trim.Trim(parent, None, {})
    assert t.subscriptions() == []
    assert t.feed(INDEX["TRIMP"], 0.5) is False


def test_another_index_is_not_taken(sim):
    assert sim.trim.feed(trim.TRIM_RREF_BASE + 3, 1.0) is False
    assert sim.trim.feed(1000, 1.0) is False


# ---------------------------------------------------------------------------
# One writer: a mavlink plugin outside the inner loop writes these keys
# ---------------------------------------------------------------------------

def _server_with_mavlink(monkeypatch, options):
    cls = type("Plugin", (), {"__module__": "fixgw.plugins.mavlink"})
    mav = cls()
    mav.config = {"type": "udp", "options": options}
    server = types.ModuleType("fixgw.server")
    server.plugins = {"mavlink": mav}
    monkeypatch.setitem(sys.modules, "fixgw.server", server)


def test_it_stays_off_beside_a_mavlink_plugin_that_writes_the_trims(
        database, monkeypatch):
    _server_with_mavlink(monkeypatch, {"ahrs": True})
    s = Sim(database)
    assert s.trim.enabled is False
    assert s.trim.subscriptions() == []
    assert s.trim.feed(INDEX["TRIMP"], 0.5) is False


def test_it_runs_beside_the_mavlink_inner_loop(database, monkeypatch):
    _server_with_mavlink(monkeypatch, {"inner_loop": True})
    s = Sim(database)
    s.reply(TRIMP=0.93, TRIMR=0.0, TRIMY=0.0)
    assert s.bus("TRIMP") == (93.0, False, False, False)


# ---------------------------------------------------------------------------
# Wiring into the plugin
# ---------------------------------------------------------------------------

def _thread(database, **cfg):
    parent = plugin_base.PluginBase("xplane", {}, {})
    parent.config = {"udp_in": 49001, "udp_out": 49000}
    parent.config.update(cfg)
    with patch("socket.socket"):
        return MainThread(parent)


def test_the_plugin_runs_it_with_no_block_and_routes_a_reply_to_it(database):
    th = _thread(database)
    assert th.trim is not None
    th.trim.start()
    th.subscribe_datarefs(10)
    sent = [struct.unpack("<4sxii400s", c.args[0])
            for c in th.sock.sendto.call_args_list]
    by_index = {i: d.rstrip(b"\x00").decode() for _h, _f, i, d in sent}
    for key, dref in trim.DATAREFS:
        assert by_index[INDEX[key]] == dref
    body = b"".join(struct.pack("<If", INDEX[k], v)
                    for k, v in (("TRIMP", 0.93), ("TRIMR", -0.1), ("TRIMY", 0.05)))
    th._ingest_rref(b"RREF," + body)
    assert round(database.read("TRIMP")[0], 3) == 93.0
    assert round(database.read("TRIMR")[0], 3) == -10.0
    assert round(database.read("TRIMY")[0], 3) == 5.0


def test_enabled_false_turns_it_off(database):
    assert _thread(database, trim={"enabled": False}).trim is None


def test_a_plain_dataref_row_for_a_trim_key_is_dropped(database):
    th = _thread(database, datarefs={
        "TRIMP": "sim/flightmodel/controls/elv_trim"})
    assert all(key != "TRIMP" for key, _d, _s in th.dataref_map.values())


def test_no_other_adapter_shares_its_indices(database):
    th = _thread(database, autopilot={"enabled": True}, adf={"enabled": True},
                 com={"enabled": True}, nav={"enabled": True},
                 xpdr={"enabled": True})
    th.trim.start()
    indices = [i for i, _d in th.subscriptions()]
    assert len(indices) == len(set(indices))


# AER-9166 (F2 of the trim indicator's safety review): the panel's trim
# buttons write these keys through netfix.  A press while the adapter holds
# a key old used to take the key over (WOLD1) and clear that old, so a
# silent sim's trim read valid at the pressed value.  The keys name their
# sources (database/trims.yaml), and netfix is not one of them.


class _Sock:
    def sendall(self, data):
        pass

    def shutdown(self, how):
        pass


def _netfix():
    import fixgw.plugins.netfix as netfix

    nf = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                                  "port": 0, "buffer_size": 1024}, None)
    return netfix.Connection(nf, _Sock(), ("127.0.0.1", 1))


@pytest.mark.parametrize("sentence", ["TRIMP;0.0;0000", "@wTRIMP;0.0"])
def test_a_button_press_does_not_make_a_silent_sims_trim_fresh(sim, sentence):
    sim.reply(TRIMP=0.23)
    sim.silent(trim.FRESH_S + 0.1)
    assert sim.bus("TRIMP") == (23.0, True, False, False)
    _netfix().handle_request(sentence)          # the centre third of the gauge
    assert sim.bus("TRIMP") == (0.0, True, False, False)
    sim.reply(TRIMP=0.23)                       # the sim answers again
    assert sim.bus("TRIMP") == (23.0, False, False, False)


def test_a_button_press_does_not_clear_the_adapters_fail(sim):
    sim.reply(TRIMP=float("nan"))
    assert sim.bus("TRIMP") == (0.0, False, False, True)
    _netfix().handle_request("TRIMP;0.1;0000")
    assert sim.bus("TRIMP") == (0.1, False, False, True)


def test_a_button_press_before_the_sim_answers_leaves_the_key_old(sim):
    _netfix().handle_request("TRIMP;0.1;0000")
    assert sim.bus("TRIMP") == (0.1, True, False, False)


def test_the_panels_write_reply_tells_it_the_key_is_old(sim):
    """pyEfis writes with @w and takes its own copy's flags from the reply
    (fixgw.netfix.db), so the reply must carry the old."""
    sim.reply(TRIMP=0.23)
    sim.silent(trim.FRESH_S + 0.1)
    conn = _netfix()
    conn.handle_request("@wTRIMP;0.0")
    replies = []
    while not conn.queue.empty():
        replies.append(conn.queue.get().decode())
    assert replies == ["@wTRIMP;0.0;01000\n"]
