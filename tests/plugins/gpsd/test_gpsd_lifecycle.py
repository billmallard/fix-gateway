"""Characterization of the gpsd plugin through start() and shutdown().

BUS1 (AER-6931) moved gpsd's worker onto the PluginBase template method.
These tests drive the real Plugin and a real thread, so they hold on the old
MainThread shape and the new one alike; they pass on dev and on the change.
"""
import logging
import threading
import time

import pytest

import fixgw.plugin as plugin_base
import fixgw.plugins.gpsd as gpsd_plugin

# gpsd_plugin.time is the time module, so the fixture's patch reaches this
# file's sleeps too; wait_for keeps the real one.
real_sleep = time.sleep


def wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        real_sleep(0.01)
    return False


class Response:
    def __init__(self, mode, sats=7):
        self.mode, self.sats = mode, sats


class FakeItem:
    def __init__(self, writes, key):
        self.writes, self.key = writes, key

    def set(self, value, bad=None):
        self.writes.append((self.key, value, bad))


@pytest.fixture
def plugin(monkeypatch):
    made = {}
    sleeps = []

    def sleep(seconds):
        # The worker's sleeps only; a test thread's are not the plugin's.
        if threading.current_thread() is not threading.main_thread():
            sleeps.append(seconds)
        real_sleep(0.005)

    monkeypatch.setattr(gpsd_plugin.time, "sleep", sleep)
    made["sleeps"] = sleeps

    def make(reports=(), connect_error=None, block=None):
        reports = list(reports)

        def connect():
            if connect_error is not None:
                raise connect_error

        def poll():
            if block is not None:
                block.wait(5)
            if reports:
                report = reports.pop(0)
                if isinstance(report, Exception):
                    raise report
                return report
            return Response(1, 0), {}

        monkeypatch.setattr(gpsd_plugin.gpsd2, "connect", connect)
        monkeypatch.setattr(gpsd_plugin, "poll", poll)
        p = gpsd_plugin.Plugin("gpsd", {}, {})
        writes = []
        p.db_write = lambda key, value: writes.append((key, value))
        p.db_get_item = lambda key: FakeItem(writes, key)
        made["writes"] = writes
        made["plugin"] = p
        return p

    yield make, made
    p = made.get("plugin")
    if p is not None and p.thread is not None and p.thread.is_alive():
        p.stopping.set()
        if hasattr(p.thread, "stop"):
            p.thread.stop()


FIX_3D = {"lat": 45.0, "lon": -93.0, "track": 90.0, "speed": 50.0,
          "eph": 3.0, "altMSL": 300.0, "epv": 4.0, "eps": 0.5}


def test_a_3d_fix_reaches_the_database_and_shutdown_is_clean(plugin):
    make, made = plugin
    p = make([(Response(3), FIX_3D)])

    p.start()
    assert wait_for(lambda: any(w[0] == "GPS_ACCURACY_SPEED" for w in made["writes"]))
    p.shutdown()

    writes = made["writes"]
    assert writes[:2] == [("GPS_SATS_VISIBLE", 7), ("GPS_FIX_TYPE", 3)]
    assert ("LAT", 45.0) in writes and ("LONG", -93.0) in writes
    assert ("TALT", 300.0 * gpsd_plugin.M_TO_FT, False) in writes
    assert gpsd_plugin.POLL_INTERVAL in made["sleeps"]
    assert p.thread.is_alive() is False
    assert p.get_status() == gpsd_plugin.OrderedDict()


def test_a_gpsd_warning_is_logged_backs_off_and_polls_on(plugin, caplog):
    make, made = plugin
    p = make([UserWarning("no data"), (Response(2), {"lat": 1.0})])

    with caplog.at_level(logging.WARNING, logger="fixgw.gpsd"):
        p.start()
        assert wait_for(lambda: ("LAT", 1.0) in made["writes"])
        p.shutdown()

    assert "gpsd warning: no data" in [r.getMessage() for r in caplog.records]
    assert made["sleeps"][0] == 5


def test_no_gpsd_to_connect_to_is_logged_and_ends_the_worker(plugin, caplog):
    make, made = plugin
    p = make(connect_error=ConnectionRefusedError())

    with caplog.at_level(logging.ERROR, logger="fixgw.gpsd"):
        p.start()
        p.thread.join(3.0)

    assert p.thread.is_alive() is False
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == [
        "Can't connect to gpsd"
    ]
    assert made["writes"] == []
    p.shutdown()


def test_a_worker_stuck_in_a_poll_fails_the_shutdown(plugin):
    make, made = plugin
    release = threading.Event()
    p = make(block=release)

    p.start()
    try:
        with pytest.raises(plugin_base.PluginFail):
            p.shutdown()
    finally:
        release.set()
        p.thread.join(3.0)
