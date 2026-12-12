#  Copyright (c) 2026 MakerPlane
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

# A rate limit on repeated log records, so a warning logged from a hot loop
# cannot fill the disk (BRF54, the logging plan's text-log layer).
#
# A "repeat" is a record from the same call site: the same logger, level, file
# and line.  The message is ignored, because most of this code formats its
# messages before logging them ("...{}".format(x), f-strings), so a loop that
# logs a changing value would otherwise never repeat.  The set of call sites is
# fixed by the code, so the filter's state is bounded.  Each call site may pass `rate`
# records per `interval` seconds; the rest are dropped and counted.  When the
# interval ends, the filter emits one summary line per call site that dropped
# anything:
#
#   WARNING:...:fixgw.plugin - suppressed 990 repeats (over 10 in 1 s) of: bad frame 0x41
#
# so a flood costs at most rate + 1 lines per interval per call site.  The
# filter keeps the first dropped record and formats it only when the summary
# goes out, outside its lock: formatting runs a log argument's __str__, which
# may itself log through this filter (AER-7852).  An argument that changes
# between the drop and the summary is shown as it is at the summary.  The
# summary goes out with the next record through the filter, or at the next
# tick(): fix-gateway's main loop calls it every second, and pyEfis, which has
# no such loop, relies on the next record.  flush() writes what is still
# pending at shutdown.
#
# fix-gateway (src/fixgw/logfilter.py) and pyEfis (src/pyefis/logfilter.py)
# carry the same file; change both together.

import logging
import threading
import time

# A record carrying this attribute is a summary and always passes.
SUMMARY_ATTR = "_ratelimit_summary"
# The decision for a record, so a record that reaches several handlers is
# counted once.
_DECISION_ATTR = "_ratelimit_pass"


class _Site:
    __slots__ = ("start", "count", "suppressed", "level", "record", "name")

    def __init__(self, start, record):
        self.start = start
        self.count = 0
        self.suppressed = 0
        self.level = record.levelno
        self.record = None
        self.name = record.name


class RateLimitFilter(logging.Filter):
    """Pass at most `rate` records per call site per `interval` seconds."""

    def __init__(self, rate=10, interval=1.0, clock=time.monotonic):
        super().__init__()
        self.rate = int(rate)
        self.interval = float(interval)
        self.clock = clock
        self._sites = {}
        self._swept = clock()
        self._lock = threading.Lock()

    def filter(self, record):
        if getattr(record, SUMMARY_ATTR, False):
            return True
        decided = getattr(record, _DECISION_ATTR, None)
        if decided is not None:
            return decided
        now = self.clock()
        key = (record.name, record.levelno, record.pathname, record.lineno)
        due = []
        with self._lock:
            site = self._sites.get(key)
            if site is None:
                site = self._sites[key] = _Site(now, record)
            elif now - site.start >= self.interval:
                self._roll(site, now, due)
            site.count += 1
            ok = site.count <= self.rate
            if not ok:
                if not site.suppressed:
                    # The first dropped message stands for the rest.
                    site.record = record
                site.suppressed += 1
            # Other call sites may have stopped mid-flood: report them too, at
            # most once an interval so a busy log does not scan every record.
            if now - self._swept >= self.interval:
                self._sweep(now, due)
        setattr(record, _DECISION_ATTR, ok)
        self._emit(due)
        return ok

    def tick(self):
        """Report call sites whose interval has ended; call about once a second.

        Without it a summary waits for the next record, which after a flood
        stops may be a long time coming.
        """
        due = []
        with self._lock:
            self._sweep(self.clock(), due)
        self._emit(due)

    def flush(self):
        """Write a summary for every call site with drops not yet reported."""
        due = []
        with self._lock:
            for site in self._sites.values():
                if site.suppressed:
                    self._roll(site, site.start, due)
        self._emit(due)

    def _sweep(self, now, due):
        # Close every interval that has ended; forget sites that owe nothing.
        self._swept = now
        for key, site in list(self._sites.items()):
            if now - site.start >= self.interval:
                if site.suppressed:
                    self._roll(site, now, due)
                else:
                    del self._sites[key]

    def _roll(self, site, now, due):
        # Close the site's interval: queue its summary and start a new one.
        if site.suppressed:
            due.append((site.name, site.level, site.record, site.suppressed))
        site.record = None
        site.start = now
        site.count = 0
        site.suppressed = 0

    def _emit(self, due):
        for name, level, record, suppressed in due:
            try:
                msg = record.getMessage()
            except Exception:
                msg = str(record.msg)
            logger = logging.getLogger(name)
            rec = logger.makeRecord(
                name, level, "(ratelimit)", 0,
                "suppressed %d repeats (over %d in %g s) of: %s",
                (suppressed, self.rate, self.interval, msg), None)
            setattr(rec, SUMMARY_ATTR, True)
            logger.handle(rec)


def _handlers():
    loggers = [logging.getLogger()]
    loggers += [lg for lg in logging.Logger.manager.loggerDict.values()
                if isinstance(lg, logging.Logger)]
    for lg in loggers:
        yield from lg.handlers


def install(rate=10, interval=1.0):
    """Put one RateLimitFilter on every handler the logging config made.

    A filter on the root logger itself would miss every record logged to a
    child logger (filters on a logger see only records logged to it), so the
    filter goes on the handlers.  It replaces a filter installed earlier.
    Returns the filter, or None when rate is 0.
    """
    for handler in _handlers():
        for f in list(handler.filters):
            if isinstance(f, RateLimitFilter):
                handler.removeFilter(f)
    if not rate:
        return None
    filt = RateLimitFilter(rate, interval)
    for handler in _handlers():
        handler.addFilter(filt)
    return filt
