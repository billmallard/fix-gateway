"""Characterization of the shadin plugin through start() and shutdown().

BUS1 (AER-6931) moved shadin's worker onto the PluginBase template method.
These tests drive the real Plugin and a real thread, so they hold on the old
MainThread shape and the new one alike; they pass on dev and on the change.
"""
import logging
import threading
import time

import pytest

import fixgw.plugin as plugin_base
import fixgw.plugins.shadin as shadin


def wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


class FakeSerial:
    def __init__(self, lines, block=None):
        self.lines = list(lines)
        self.block = block

    def read_until(self):
        if self.block is not None:
            self.block.wait(5)
        if self.lines:
            line = self.lines.pop(0)
            if isinstance(line, Exception):
                raise line
            return line
        time.sleep(0.005)
        return b""


@pytest.fixture
def plugin(monkeypatch):
    made = {}

    def make(lines=(), block=None, fail_open=False):
        fake = FakeSerial(lines, block)

        def factory(port, baud, timeout):
            made["args"] = (port, baud, timeout)
            if fail_open:
                raise shadin.serial.serialutil.SerialException()
            return fake

        monkeypatch.setattr(shadin.serial, "Serial", factory)
        p = shadin.Plugin("shadin", {"port": "/dev/ttySHA", "baud": 9600}, {})
        writes = []
        p.db_write = lambda key, value: writes.append((key, value))
        p.db_list = lambda: ["FUELF1", "FUELF2", "FUELQT"]
        made["writes"] = writes
        made["plugin"] = p
        return p

    yield make, made
    p = made.get("plugin")
    if p is not None and p.thread is not None and p.thread.is_alive():
        p.stopping.set()
        if hasattr(p.thread, "stop"):
            p.thread.stop()


def test_fuel_messages_reach_the_database_and_shutdown_is_clean(plugin):
    make, made = plugin
    p = make([b"ZO012\n", b"ZM034\n", b"ZR12.5\n"])

    p.start()
    assert wait_for(lambda: ("FUELQT", 12.5) in made["writes"])
    p.shutdown()

    assert made["args"] == ("/dev/ttySHA", 9600, 0.5)
    assert made["writes"] == [("FUELF1", 120.0), ("FUELF2", 340.0), ("FUELQT", 12.5)]
    assert p.thread.is_alive() is False
    assert p.get_status() == shadin.OrderedDict()


def test_a_serial_error_is_logged_and_the_plugin_reads_on(plugin, caplog):
    make, made = plugin
    p = make([b"ZO001\n", shadin.serial.SerialException(), b"ZO002\n"])

    with caplog.at_level(logging.ERROR, logger="fixgw.shadin"):
        p.start()
        assert wait_for(lambda: ("FUELF1", 20.0) in made["writes"])
        p.shutdown()

    assert "Serial port error" in [r.getMessage() for r in caplog.records]
    assert made["writes"] == [("FUELF1", 10.0), ("FUELF1", 20.0)]


def test_a_port_that_will_not_open_is_logged_and_ends_the_worker(plugin, caplog):
    make, made = plugin
    p = make(fail_open=True)

    with caplog.at_level(logging.ERROR, logger="fixgw.shadin"):
        p.start()
        p.thread.join(3.0)

    assert p.thread.is_alive() is False
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == [
        "Could not open port: /dev/ttySHA"
    ]
    assert made["writes"] == []
    p.shutdown()


def test_a_worker_stuck_in_a_read_fails_the_shutdown(plugin):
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
