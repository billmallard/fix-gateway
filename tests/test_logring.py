"""The gateway's recent log ring (WEB2, AER-7815, fix-gateway#443).

Bounded: N + 100 records keep the last N.  A logging call never waits on it,
even while another thread holds the handler's lock, and a reader copying it
while records arrive never fails.  Filters by level and by logger, the
logger's children included.
"""

import logging
import threading

import pytest

from fixgw import logring


@pytest.fixture
def ring():
    log = logging.getLogger("test.logring")
    log.setLevel(logging.DEBUG)
    log.propagate = False
    h = logring.RingHandler(50)
    log.addHandler(h)
    yield log, h
    log.removeHandler(h)


def test_n_plus_100_records_keep_the_last_n(ring):
    log, h = ring
    for i in range(150):
        log.warning("record %d", i)
    held = h.records()
    assert len(held) == 50
    assert [r.message for r in held] == ["record %d" % i for i in range(100, 150)]


def test_a_logging_call_does_not_wait_for_the_handler_lock(ring):
    log, h = ring
    held, release = threading.Event(), threading.Event()

    def hold():
        with h.lock:
            held.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(5)
    caller = threading.Thread(target=log.error, args=("while locked",))
    caller.start()
    caller.join(2)
    try:
        assert not caller.is_alive(), "the logging call waited for the handler's lock"
        assert h.records()[-1].message == "while locked"
    finally:
        release.set()
        holder.join(5)


def test_the_lock_test_would_see_a_handler_that_waits():
    # The control for the test above: logging.Handler.handle takes the lock.
    class Plain(logging.Handler):
        def emit(self, record):
            pass

    h = Plain()
    record = logging.LogRecord("x", logging.ERROR, __file__, 1, "m", None, None)
    h.acquire()
    try:
        caller = threading.Thread(target=h.handle, args=(record,), daemon=True)
        caller.start()
        caller.join(0.5)
        assert caller.is_alive()
    finally:
        h.release()
    caller.join(5)


def test_reading_while_records_arrive_never_fails(ring):
    log, h = ring
    done = threading.Event()

    def write():
        for i in range(20000):
            log.info("busy %d", i)
        done.set()

    t = threading.Thread(target=write)
    t.start()
    reads = 0
    while not done.is_set():
        assert len(h.records()) <= 50
        reads += 1
    t.join()
    assert reads > 0 and h.records()[-1].message == "busy 19999"


def test_filters_by_level_and_logger(ring):
    log, h = ring
    logging.getLogger("test.logring.netfix").info("child info")
    logging.getLogger("test.logring.netfix").error("child error")
    logging.getLogger("test.logring.netfixer").error("sibling error")
    log.debug("parent debug")
    assert [r.message for r in h.records(logging.ERROR)] == ["child error", "sibling error"]
    assert [r.message for r in h.records(logger="test.logring.netfix")] == ["child info", "child error"]
    assert [r.message for r in h.records(logging.ERROR, "test.logring.netfix")] == ["child error"]
    assert len(h.records(logger="test")) == 4


def test_a_traceback_and_a_bad_format_are_kept(ring):
    log, h = ring
    try:
        raise ValueError("boom")
    except ValueError:
        log.exception("it failed")
    # Straight to the ring: pytest's own capture handler raises on it.
    h.handle(log.makeRecord(log.name, logging.ERROR, __file__, 1, "two %s %s", ("args",), None))
    tb, bad = h.records()
    assert tb.message.startswith("it failed\nTraceback") and "ValueError: boom" in tb.message
    assert bad.message == "two %s %s (arguments did not format)"


def test_a_long_message_is_cut(ring):
    log, h = ring
    log.error("x" * (logring.MESSAGE_MAX + 10))
    assert h.records()[0].message == "x" * logring.MESSAGE_MAX + " [cut]"


def test_install_replaces_and_zero_removes():
    root = logging.getLogger("test.logring.root")
    try:
        first = logring.install(10, root)
        second = logring.install(20, root)
        assert first not in root.handlers and second in root.handlers and second.capacity == 20
        assert logring.get() is second
        assert logring.install(0, root) is None and second not in root.handlers and logring.get() is None
    finally:
        logring.install(0, root)


def test_format_record_is_the_shipped_stderr_format():
    r = logring.Record(0.0, logging.ERROR, "ERROR", "fixgw.netfix", "lost")
    line = logring.format_record(r)
    assert line.startswith("ERROR:") and line.endswith(":fixgw.netfix - lost")
