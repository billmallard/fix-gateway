import fixgw.plugin as plugin


def test_plugin_base_running_state_and_default_status():
    base = plugin.PluginBase("base", {}, {})

    assert base.is_running() is False
    assert base.get_status() is None


# BUS1 (AER-6931): is_running() was a flag set once at start(), so a plugin
# whose worker thread died went on reporting Running: True, and the traceback
# reached stderr with no plugin name and nothing in the log.

import logging
import threading

import pytest


class ThreadedPlugin(plugin.PluginBase):
    """The shape 44 plugins share: a worker named self.thread, own run/stop."""

    def __init__(self, name, target):
        super().__init__(name, {}, {})
        self.thread = threading.Thread(target=target)

    def run(self):
        self.thread.start()

    def stop(self):
        pass


def test_a_plugin_whose_thread_raises_reports_not_running_and_logs_its_name(caplog):
    """FIXGW-PLG-001 | A plugin whose thread raises reports not running and logs its name."""
    def die():
        raise RuntimeError("serial port gone")

    p = ThreadedPlugin("dying", die)
    with caplog.at_level(logging.ERROR, logger="fixgw.dying"):
        p.start()
        p.thread.join(2.0)

    assert p.is_running() is False
    records = [r for r in caplog.records
               if r.name == "fixgw.dying" and r.levelno >= logging.ERROR]
    assert len(records) == 1
    assert "dying" in records[0].getMessage()
    assert "serial port gone" in records[0].getMessage()
    assert records[0].exc_info[0] is RuntimeError


def test_a_plugin_whose_thread_is_alive_reports_running():
    release = threading.Event()
    p = ThreadedPlugin("alive", release.wait)
    p.start()
    try:
        assert p.is_running() is True
    finally:
        release.set()
        p.thread.join(2.0)
    assert p.is_running() is False


def test_a_plugin_without_a_thread_keeps_the_running_flag():
    p = plugin.PluginBase("callbacks", {}, {})
    p.run = lambda: None
    p.start()
    assert p.is_running() is True
    p.stop = lambda: None
    p.shutdown()
    assert p.is_running() is False


def test_a_thread_no_plugin_owns_goes_to_the_default_hook(monkeypatch):
    seen = []
    plugin._install_excepthook()
    monkeypatch.setattr(plugin, "_default_excepthook", seen.append)

    def die():
        raise ValueError("not a plugin")

    t = threading.Thread(target=die)
    t.start()
    t.join(2.0)

    assert [a.exc_type for a in seen] == [ValueError]


def test_the_hook_comes_back_if_something_replaced_it(monkeypatch, caplog):
    def die():
        raise RuntimeError("after a replace")

    plugin._install_excepthook()
    other = []
    monkeypatch.setattr(threading, "excepthook", other.append)
    p = ThreadedPlugin("rehooked", die)
    with caplog.at_level(logging.ERROR, logger="fixgw.rehooked"):
        p.start()
        p.thread.join(2.0)

    assert other == []
    assert [r.name for r in caplog.records if r.levelno >= logging.ERROR] == [
        "fixgw.rehooked"
    ]


class LoopPlugin(plugin.PluginBase):
    """A plugin on the template method: loop body only, no lifecycle."""

    def __init__(self, name="loop", setup=None, body=None):
        super().__init__(name, {}, {})
        self.passes = 0
        self._setup = setup
        self._body = body

    def worker_setup(self):
        if self._setup:
            self._setup(self)

    def loop_body(self):
        self.passes += 1
        if self._body:
            self._body(self)
        self.stopping.wait(0.01)


def test_the_base_starts_and_stops_the_worker():
    p = LoopPlugin()
    p.start()
    try:
        assert p.thread.name == "fixgw.loop"
        assert p.is_running() is True
    finally:
        p.shutdown()
    assert p.thread.is_alive() is False
    assert p.passes >= 1
    assert p.is_running() is False


def test_the_base_raises_pluginfail_when_the_worker_outlives_the_join():
    release = threading.Event()
    p = LoopPlugin(body=lambda self: release.wait(5))
    p.join_timeout = 0.05
    p.start()
    try:
        with pytest.raises(plugin.PluginFail):
            p.shutdown()
    finally:
        release.set()
        p.thread.join(2.0)


def test_a_pluginfail_in_setup_logs_its_message_and_ends_the_worker(caplog):
    """FIXGW-PLG-001 | A pluginfail in setup logs its message and ends the worker."""
    def refuse(self):
        raise plugin.PluginFail("Could not open port: /dev/ttyX")

    p = LoopPlugin("refuse", setup=refuse)
    with caplog.at_level(logging.ERROR, logger="fixgw.refuse"):
        p.start()
        p.thread.join(2.0)

    assert p.passes == 0
    assert p.is_running() is False
    assert [r.getMessage() for r in caplog.records
            if r.name == "fixgw.refuse" and r.levelno >= logging.ERROR] == [
        "Could not open port: /dev/ttyX"
    ]
    p.shutdown()


def test_an_exception_in_the_loop_body_ends_the_worker_through_the_hook(caplog):
    """FIXGW-PLG-001 | An exception in the loop body ends the worker through the hook."""
    def boom(self):
        raise KeyError("PITCH")

    p = LoopPlugin("boom", body=boom)
    with caplog.at_level(logging.ERROR, logger="fixgw.boom"):
        p.start()
        p.thread.join(2.0)

    assert p.is_running() is False
    (record,) = [r for r in caplog.records
                 if r.name == "fixgw.boom" and r.levelno >= logging.ERROR]
    assert "Plugin boom: worker thread died" in record.getMessage()
    p.shutdown()


def test_stop_before_start_is_harmless():
    LoopPlugin().stop()


def test_a_plugin_with_no_loop_body_does_not_get_a_worker():
    # A plugin that overrides run() must not call this one (RPIRUN1).
    p = plugin.PluginBase("rpi", {}, {})
    with pytest.raises(NotImplementedError):
        p.run()
    assert getattr(p, "thread", None) is None


def test_stop_leaves_a_thread_that_never_started_alone():
    p = ThreadedPlugin("unstarted", lambda: None)
    plugin.PluginBase.stop(p)
    assert p.stopping.is_set()
