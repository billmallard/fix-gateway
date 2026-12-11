#  SPDX-License-Identifier: GPL-2.0-or-later
#
# The gateway's last N log records, in memory, for the aircraft page's
# "Recent log" view (WEB2, AER-7815, fix-gateway#443).  The gateway logs to
# stderr, which journald keeps on a Pi; without this the only way to read it
# is a shell.
#
# One handler on the root logger, added by server.py as soon as logging is
# configured, so it holds the start-up records too.  It holds what the other
# handlers are given: the configured levels decide what is logged, this only
# keeps a copy.
#
# A logging call never waits on it.  handle() takes no lock (the base class
# takes the handler's), and a record goes in with one deque.append, which is
# atomic and drops the oldest record once the deque is full.  A reader copies
# the deque, which is atomic too.  The module is outside fixgw.plugins on
# purpose, like lanserver: nothing here writes a key.
"""fixgw.logring: a bounded in-memory copy of the gateway's recent log records."""

import collections
import logging
import time

#: Records held when the config does not say.
DEFAULT_RECORDS = 2000
#: The longest message kept, traceback included; the rest is cut.
MESSAGE_MAX = 8192

Record = collections.namedtuple("Record", "created level levelname logger message")

_handler = None


class RingHandler(logging.Handler):
    """Keeps the last *capacity* records as :class:`Record` tuples."""

    def __init__(self, capacity=DEFAULT_RECORDS):
        super().__init__(logging.NOTSET)
        self.capacity = int(capacity)
        self.ring = collections.deque(maxlen=self.capacity)

    def handle(self, record):
        # No lock: emit is a single atomic append.
        if self.filter(record):
            self.emit(record)
            return True
        return False

    def emit(self, record):
        try:
            message = record.getMessage()
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                message = message + "\n" + record.exc_text
            if record.stack_info:
                message = message + "\n" + record.stack_info
        except Exception:
            # A record whose arguments do not format is kept as its template.
            message = "%s (arguments did not format)" % (record.msg,)
        if len(message) > MESSAGE_MAX:
            message = message[:MESSAGE_MAX] + " [cut]"
        self.ring.append(Record(record.created, record.levelno, record.levelname, record.name, message))

    def records(self, level=logging.NOTSET, logger=""):
        """The held records, oldest first, at *level* or above and from
        *logger* or a logger below it ("" is every logger)."""
        held = self.ring.copy()
        prefix = logger + "."
        return [r for r in held if r.level >= level
                and (not logger or r.logger == logger or r.logger.startswith(prefix))]


def install(capacity=DEFAULT_RECORDS, root=None):
    """Add the ring to the root logger, replacing one added before, and
    return it.  A capacity of 0 or less removes it and returns None."""
    global _handler
    root = root or logging.getLogger()
    if _handler is not None:
        root.removeHandler(_handler)
        _handler = None
    if int(capacity) > 0:
        _handler = RingHandler(capacity)
        root.addHandler(_handler)
    return _handler


def get():
    """The installed ring, or None when there is none."""
    return _handler


def format_record(r):
    """One record as text, in the shipped stderr format."""
    return "%s:%s:%s - %s" % (r.levelname, time.strftime("%Y%m%d-%H:%M:%S", time.localtime(r.created)),
                              r.logger, r.message)
