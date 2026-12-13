import logging
import re
import threading

import pytest

from fixgw import logfilter
from fixgw.logfilter import RateLimitFilter


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def logger():
    # A private logger that does not propagate, so pytest's own handlers
    # never see the flood and the test sees only its own handler.
    lg = logging.getLogger("test.logfilter")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    handler = ListHandler()
    lg.addHandler(handler)
    yield lg, handler
    lg.removeHandler(handler)
    lg.propagate = True


def hot_loop_warning(lg, i):
    # One call site, a changing value: the shape of a warning in a hot loop.
    lg.warning(f"bad frame {i}")


def suppressed(records):
    return [r for r in records if getattr(r, logfilter.SUMMARY_ATTR, False)]


def summary_count(record):
    return int(re.match(r"suppressed (\d+) repeats", record.getMessage()).group(1))


def flood(lg, clock, hz, seconds):
    for i in range(int(hz * seconds)):
        hot_loop_warning(lg, i)
        clock.now += 1.0 / hz


def test_a_1khz_flood_of_one_warning_emits_a_bounded_count(logger):
    lg, handler = logger
    # Control: without the filter every one of the 10000 lines is written.
    flood(lg, Clock(), 1000, 10)
    assert len(handler.records) == 10000
    handler.records.clear()

    clock = Clock()
    filt = RateLimitFilter(rate=10, interval=1.0, clock=clock)
    handler.addFilter(filt)
    flood(lg, clock, 1000, 10)
    filt.flush()

    # At most 10 lines and one summary per second, and every dropped line is
    # counted in a summary.
    assert len(handler.records) <= 11 * 10 + 1
    passed = [r for r in handler.records if r not in suppressed(handler.records)]
    dropped = sum(summary_count(r) for r in suppressed(handler.records))
    assert len(passed) + dropped == 10000
    assert len(passed) <= 10 * 11
    summaries = suppressed(handler.records)
    assert len(summaries) >= 9
    assert all(s.levelno == logging.WARNING for s in summaries)
    assert all(s.name == "test.logfilter" for s in summaries)
    # The summary names the first message it stands for.
    assert "of: bad frame 10" in summaries[0].getMessage()


def test_a_call_site_under_the_rate_is_untouched(logger):
    lg, handler = logger
    clock = Clock()
    filt = RateLimitFilter(rate=10, interval=1.0, clock=clock)
    handler.addFilter(filt)
    # 8 Hz, so the clock steps are exact in binary.
    flood(lg, clock, 8, 30)
    filt.tick()
    filt.flush()
    assert len(handler.records) == 240
    assert not suppressed(handler.records)


def test_a_flood_at_one_call_site_does_not_silence_another(logger):
    lg, handler = logger
    clock = Clock()
    handler.addFilter(RateLimitFilter(rate=10, interval=1.0, clock=clock))
    for i in range(500):
        hot_loop_warning(lg, i)
        if i % 100 == 0:
            lg.error("the other one")
        clock.now += 0.001
    others = [r for r in handler.records if r.getMessage() == "the other one"]
    assert len(others) == 5


def test_tick_reports_a_flood_that_stopped(logger):
    lg, handler = logger
    clock = Clock()
    filt = RateLimitFilter(rate=10, interval=1.0, clock=clock)
    handler.addFilter(filt)
    flood(lg, clock, 1000, 0.5)
    assert not suppressed(handler.records)
    filt.tick()  # the interval has not ended
    assert not suppressed(handler.records)
    clock.now += 1.0
    filt.tick()
    (summary,) = suppressed(handler.records)
    assert summary_count(summary) == 490
    filt.tick()
    filt.flush()
    assert len(suppressed(handler.records)) == 1


def test_a_record_reaching_two_handlers_is_counted_once(logger):
    lg, handler = logger
    second = ListHandler()
    lg.addHandler(second)
    try:
        clock = Clock()
        filt = RateLimitFilter(rate=10, interval=1.0, clock=clock)
        handler.addFilter(filt)
        second.addFilter(filt)
        for i in range(10):
            hot_loop_warning(lg, i)
        assert len(handler.records) == 10
        assert len(second.records) == 10
    finally:
        lg.removeHandler(second)


def test_an_argument_that_logs_when_formatted_does_not_deadlock(logger):
    # The filter formats the first dropped record of an interval for the
    # summary.  If that formatting logs through the same filter while the
    # filter holds its lock, the thread waits on itself for ever (AER-7852).
    lg, handler = logger
    clock = Clock()
    filt = RateLimitFilter(rate=10, interval=1.0, clock=clock)
    handler.addFilter(filt)

    class LogsWhenFormatted:
        def __str__(self):
            lg.info("formatting a log argument")
            return "noisy"

    def run():
        for _ in range(11):
            lg.warning("value %s", LogsWhenFormatted())
        clock.now += 1.0
        filt.tick()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive(), "logging deadlocked on the filter's lock"
    # The argument's own log call is a call site too, and may get a summary.
    (summary,) = [s for s in suppressed(handler.records)
                  if s.levelno == logging.WARNING]
    assert summary_count(summary) == 1
    assert summary.getMessage().endswith("of: value noisy")


def test_install_covers_records_from_child_loggers():
    # A filter on the root logger itself never sees a child logger's records,
    # so install() puts it on the handlers.
    root = logging.getLogger()
    handler = ListHandler()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    try:
        filt = logfilter.install(rate=10, interval=60.0)
        assert filt in handler.filters
        child = logging.getLogger("test.logfilter.child")
        for i in range(1000):
            child.warning(f"bad frame {i}")
        mine = [r for r in handler.records if r.name == "test.logfilter.child"]
        assert len(mine) == 10
        # A second install replaces the first.
        filt = logfilter.install(rate=10)
        assert [f for f in handler.filters if isinstance(f, RateLimitFilter)] == [filt]
    finally:
        logfilter.install(rate=0)
        root.removeHandler(handler)
        root.setLevel(old_level)


def test_install_with_rate_zero_installs_nothing():
    root = logging.getLogger()
    handler = ListHandler()
    root.addHandler(handler)
    try:
        handler.addFilter(RateLimitFilter())
        assert logfilter.install(rate=0) is None
        assert handler.filters == []
    finally:
        root.removeHandler(handler)
