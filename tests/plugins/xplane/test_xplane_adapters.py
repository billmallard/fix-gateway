"""One adapter list drives every xplane adapter (BRF39, fix-gateway#456).

A new adapter is one entry in ``ADAPTERS`` and no edit to the plugin: the
thread builds it from its config block, subscribes its datarefs, feeds it its
RREF replies, publishes it after each packet that reached it, polls it, and
starts, stops and closes it, all in list order.
"""

import struct
from unittest.mock import MagicMock, patch

import pytest

import fixgw.plugins.xplane as xplane
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane.adapter import Entry, XplaneAdapter, udp

INDEX = 9000
DREF = "sim/test/probe"


class Probe(XplaneAdapter):
    """Records every call the loop makes on it."""

    def __init__(self, parent, send, config):
        self.send = send
        self.config = config
        self.calls = []

    def claimed_keys(self):
        return ("CLAIMED",)

    def written_keys(self):
        return {"PROBE"}

    def subscriptions(self):
        self.calls.append("subscriptions")
        return [(INDEX, DREF)]

    def feed(self, index, value):
        if index != INDEX:
            return False
        self.calls.append(("feed", value))
        return True

    def publish(self):
        self.calls.append("publish")

    def poll(self):
        self.calls.append("poll")
        self.send(b"CMND\x00probe")

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def close(self):
        self.calls.append("close")


@pytest.fixture
def parent():
    parent = MagicMock()
    parent.config = {
        "ipaddress": "10.0.0.99", "udp_in": 49001, "udp_out": 49002,
        "datarefs": {"CLAIMED": "sim/test/claimed", "OTHER": "sim/test/other"},
        "probe": {"enabled": True, "setting": 7},
    }
    return parent


@pytest.fixture
def adapters(monkeypatch):
    """The shipped list plus one entry: the only change a new adapter needs."""
    monkeypatch.setattr(xplane, "ADAPTERS", xplane.ADAPTERS + [Entry("probe", udp(Probe))])


def thread_for(parent):
    with patch("socket.socket"):
        return MainThread(parent)


def test_one_entry_builds_the_adapter_from_its_block(parent, adapters):
    t = thread_for(parent)
    probe = t.adapters["probe"]
    assert isinstance(probe, Probe)
    assert probe.config == {"enabled": True, "setting": 7}
    # The shipped ones are not asked for, but for the four with no setting:
    # X-Plane's own autopilot kept off (XPAPOFF1), the GPS steering
    # (XPSTEER1), the trim positions (TRIMSRC1) and the fix quality (VNAV4),
    # the last two on unless turned off.
    assert list(t.adapters) == ["ap_off", "steer", "trim", "fix_quality", "probe"]
    assert t.probe is probe
    assert t.nav is None


def test_the_gps_steering_needs_no_block(parent):
    """Baseline behaviour, no setting (XPSTEER1): built from no config, as
    are the trim positions (TRIMSRC1) and the fix quality (VNAV4)."""
    t = thread_for(parent)
    assert list(t.adapters) == ["ap_off", "steer", "trim", "fix_quality"]
    assert t.steer is t.adapters["steer"]


def test_an_adapter_not_asked_for_is_not_built(parent, adapters):
    parent.config["probe"] = {"enabled": False}
    t = thread_for(parent)
    assert "probe" not in t.adapters
    assert t.probe is None
    del parent.config["probe"]
    assert "probe" not in thread_for(parent).adapters


def test_an_adapter_that_stays_off_is_dropped(parent, monkeypatch):
    class Off(Probe):
        enabled = False
    monkeypatch.setattr(xplane, "ADAPTERS", [Entry("probe", udp(Off))])
    assert thread_for(parent).adapters == {}


def test_a_name_the_thread_already_uses_is_refused(parent, monkeypatch):
    monkeypatch.setattr(xplane, "ADAPTERS", [Entry("sock", udp(Probe))])
    with pytest.raises(ValueError, match="'sock' is taken"):
        thread_for(parent)


def test_its_claimed_keys_lose_their_plain_dataref_row(parent, adapters):
    t = thread_for(parent)
    assert sorted(k for k, _d, _s in t.dataref_map.values()) == ["OTHER"]


def test_its_written_keys_join_the_threads(parent, adapters):
    assert "PROBE" in thread_for(parent).written_keys()


def test_it_is_subscribed_fed_and_published(parent, adapters):
    t = thread_for(parent)
    t.subscribe_datarefs(10)
    sent = [c.args[0] for c in t.sock.sendto.call_args_list]
    assert any(DREF.encode() in pkt for pkt in sent)

    probe = t.adapters["probe"]
    probe.calls.clear()
    t._ingest_rref(b"RREF," + struct.pack("<If", INDEX, 3.0)
                   + struct.pack("<If", INDEX, 4.0))
    assert probe.calls == [("feed", 3.0), ("feed", 4.0), "publish"]

    probe.calls.clear()
    t._ingest_rref(b"RREF," + struct.pack("<If", 1000, 1.0))   # not its index
    assert probe.calls == []


def test_it_is_started_polled_stopped_and_closed(parent, adapters):
    t = thread_for(parent)
    probe = t.adapters["probe"]
    def one_pass(*_args):
        t.getout = True               # leave the loop after this pass
        return [], [], []

    with patch("select.select", side_effect=one_pass):
        t.run()
    assert probe.calls[0] == "start"
    assert "poll" in probe.calls
    t.sock.sendto.assert_any_call(b"CMND\x00probe", ("10.0.0.99", 49002))

    probe.calls.clear()
    t.stop()
    t.close()
    assert probe.calls[0] == "stop"
    assert probe.calls[-1] == "close"


def test_an_adapter_that_raises_does_not_stop_the_next_or_the_loop(
        parent, monkeypatch):
    """XPPUBGUARD1 (register 7.58 WF33): a NaN on the transponder's failure
    dataref raised out of ``Xpdr.publish()`` and ended the plugin's thread,
    so no adapter after it published again.  It is logged, the adapter after
    it publishes, and the next good frame publishes both."""
    from fixgw.plugins.xplane.xpdr import Xpdr
    monkeypatch.setattr(xplane, "ADAPTERS",
                        [Entry("xpdr", udp(Xpdr)), Entry("probe", udp(Probe))])
    parent.config["xpdr"] = {"enabled": True}
    t = thread_for(parent)
    xpdr, probe = t.adapters["xpdr"], t.adapters["probe"]
    good = {"code": 1200.0, "mode": 3.0, "ident": 0.0, "light": 1.0,
            "fault": 0.0}

    def frame(**changes):
        values = dict(good, **changes)
        body = b"".join(struct.pack("<If", i, values.get(name, 0.0))
                        for i, name in xpdr.refs.items())
        return b"RREF," + body + struct.pack("<If", INDEX, 1.0)

    frames = [frame(fault=float("nan")), frame()]
    t.sock.recvfrom.side_effect = lambda _n: (frames.pop(0), ("10.0.0.99", 49001))

    def one_frame(*_args):
        if not frames:
            t.getout = True
            return [], [], []
        return [t.sock], [], []

    with patch("select.select", side_effect=one_frame):
        t.run()
    assert probe.calls.count("publish") == 2
    warned = [c.args for c in parent.log.warning.call_args_list]
    assert [a for a in warned if "publish failed" in a[0] and a[1] == "xpdr"]
    # The NaN frame raises before any write, so the code is the good frame's.
    writes = parent.db_get_item.return_value.set.call_args_list
    assert [c for c in writes if c.args[0] == 1200]
