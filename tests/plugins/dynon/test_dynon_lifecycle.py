"""Characterization of the dynon plugin through start() and shutdown().

BUS1 (AER-6931) moved dynon's worker onto the PluginBase template method.
These tests drive the real Plugin and a real thread, so they hold on the old
MainThread shape and the new one alike; they pass on dev and on the change.
"""
import logging
import threading
import time

import pytest

import fixgw.plugin as plugin_base
import fixgw.plugins.dynon as dynon
from tests.plugins.dynon.test_dynon import _build_msg
from tests.waiting import wait_until


class FakeSerial:
    """A port that hands out queued chunks, then nothing."""

    def __init__(self, chunks, block=None):
        self.chunks = list(chunks)
        self.block = block
        self.in_waiting = 64

    def read(self, count):
        if self.block is not None:
            self.block.wait(5)
        if self.chunks:
            chunk = self.chunks.pop(0)
            if isinstance(chunk, Exception):
                raise chunk
            return chunk
        time.sleep(0.005)  # the fake port's idle read, not a wait
        return b""


@pytest.fixture
def plugin(monkeypatch):
    made = {}

    def make(chunks=(), block=None, fail_open=False):
        fake = FakeSerial(chunks, block)

        def factory(port, baudrate, timeout):
            made["args"] = (port, baudrate, timeout)
            if fail_open:
                raise dynon.serial.SerialException("could not open port")
            return fake

        monkeypatch.setattr(dynon.serial, "Serial", factory)
        p = dynon.Plugin("dynon", {"port": "/dev/ttyDYN"}, {})
        writes = []
        p.db_write = lambda key, value: writes.append((key, value))
        made["writes"] = writes
        made["plugin"] = p
        return p

    yield make, made
    p = made.get("plugin")
    if p is not None and p.thread is not None and p.thread.is_alive():
        p.stopping.set()
        if hasattr(p.thread, "stop"):
            p.thread.stop()


def test_frames_split_across_reads_reach_the_database_and_shutdown_is_clean(plugin):
    make, made = plugin
    frame = bytes(_build_msg(pitch_10=75, roll_10=-150, yaw=90)) + b"\n"
    p = make([frame[:20], frame[20:]])

    p.start()
    wait_until(lambda: ("HEAD", 90) in made["writes"])
    p.shutdown()

    assert made["args"] == ("/dev/ttyDYN", 115200, 0.5)
    assert ("PITCH", 7.5) in made["writes"]
    assert ("ROLL", -15.0) in made["writes"]
    assert p.thread.is_alive() is False
    assert p.get_status() == dynon.OrderedDict()


def test_a_serial_error_is_logged_and_the_plugin_reads_on(plugin, caplog):
    """FIXGW-DYNON-002 | A serial error is logged and the plugin reads on."""
    make, made = plugin
    first = bytes(_build_msg(pitch_10=10)) + b"\n"
    second = bytes(_build_msg(pitch_10=20)) + b"\n"
    p = make([first, dynon.serial.SerialException(), second])

    with caplog.at_level(logging.ERROR, logger="fixgw.dynon"):
        p.start()
        wait_until(lambda: ("PITCH", 2.0) in made["writes"])
        p.shutdown()

    assert "Serial port error" in [r.getMessage() for r in caplog.records]
    assert made["writes"].index(("PITCH", 1.0)) < made["writes"].index(("PITCH", 2.0))


def test_a_port_that_will_not_open_ends_the_worker_without_writes(plugin):
    """FIXGW-DYNON-002 | A port that will not open ends the worker without writes."""
    make, made = plugin
    p = make(fail_open=True)

    p.start()
    p.thread.join(3.0)

    assert p.thread.is_alive() is False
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
