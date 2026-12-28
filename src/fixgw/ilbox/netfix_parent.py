#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The parent our own inner loop's box runs on (ILOOP2): the gateway's
#  database across netfix, as fixgw.inner_loop.InnerLoop expects a plugin's.

"""A plugin's database calls, backed by a netfix connection.

``InnerLoop`` takes a ``parent`` with ``db_read``, ``db_write``,
``db_get_item``, ``db_callback_add`` and ``db_callback_del``. In the gateway
that is the plugin. In the box it is this: a mirror of the keys the box
reads and writes, kept from the gateway by netfix subscriptions.

- **What the box writes** goes to the gateway and into the mirror at once.
  The netfix server never echoes a client's own write back to it.
- **What the box hears** is the gateway's copy changing: a write, or a flag
  change. The gateway sends both alike, so ``_is_write`` tells them apart.
  A sentence with the old flag set is never a write (a write clears it), so
  a restarted box that hears its own last values go old hears no other
  inner loop. A fresh sentence after an old one is a write. Otherwise a new
  value is a write; the same value with other flags is a flag change (a
  gateway plugin changing a flag inside the box's own write); and the same
  value with the same flags is the same write again: the guidance computer
  writes ``ILRCMD`` 0.0 every cycle in level flight, and each one counts.
  A write updates the mirror, stamps it on this machine's clock, records
  ``"bus"`` among the key's writers, and fires the key's callbacks. A flag
  change updates the flags and fires the callbacks, and ``RequestChannel``
  drops it by its unchanged stamp.
- **A key's tol and type** come from its netfix report, once, at connect.

So ``InnerLoop._unheld`` reads the same "who wrote it, and when" here as in
the gateway: after ``listen()``, any state key with ``"bus"`` among its
writers and heard within its tol is another inner loop, live.
"""

import logging
import threading
import time

from fixgw import netfix

LISTEN_S = 1.5          # longer than any inner loop's write period: they
                        # write every state key at 10 Hz or faster, and each
                        # key's tol is 1 s or more
BUS = "bus"


def _parse(dtype, text):
    if dtype == "bool":
        return str(text).strip().lower() in ("1", "true", "yes")
    if dtype == "float":
        return float(text)
    if dtype == "int":
        return int(float(text))
    return str(text)


def _wire(value):
    if isinstance(value, bool):
        return "1" if value else "0"
    return value


def _is_write(was, now):
    """Whether a sentence that turned the mirror's ``was`` into ``now``
    (value, annunciate, old, bad, fail, secfail) is a write, not a flag
    change (the module's docstring)."""
    if now[2]:
        return False            # old: a write clears it
    if was[2]:
        return True             # old, now fresh: only a write does that
    if now[0] != was[0]:
        return True
    return now[1:] == was[1:]   # the same write again, or a flag changed


class Item:
    """One key's mirror: what a database item gives ``InnerLoop`` and
    ``RequestChannel``."""

    def __init__(self, key, dtype="str", tol=0):
        self.key = key
        self.dtype = dtype
        self.tol = tol                  # ms, as the database's
        self.value = (None, False, False, False, False, False)
        self.timestamp = 0.0            # when last heard or written, time.time()
        self.writers = []
        self.mine = None                # the value the box last wrote


class NetfixParent:
    """``keys``: every key the box reads or writes. ``client``: a
    ``fixgw.netfix.Client``, or a test's stand-in with the same calls.
    ``watch``: the keys only the box may write; ``foreign`` is the first of
    them someone else was heard writing, or None."""

    def __init__(self, client, keys, watch=(), log=None, clock=time.time):
        self.client = client
        self.keys = tuple(keys)
        self.watch = frozenset(watch)
        self.foreign = None
        self.log = log or logging.getLogger("ilbox")
        self.clock = clock
        self.items = {}
        self.callbacks = {}             # key -> [(func, udata)]
        self.lock = threading.Lock()
        self.connected = False

    # ------------------------------------------------------------------
    # The connection
    # ------------------------------------------------------------------
    def open(self):
        """Read each key's report and value, and subscribe. Raises
        ``netfix.ResponseError`` (or ``NotConnectedError``) when the gateway
        does not answer, or ``KeyError`` for a key it does not have."""
        for key in self.keys:
            try:
                rep = self.client.getReport(key)
            except netfix.ResponseError as exc:
                if "Not Found" in str(exc):
                    raise KeyError(key)
                raise
            dtype, tol = rep[2], int(float(rep[6] or 0))
            item = Item(key, dtype, tol)
            got = self.client.read(key)
            if isinstance(got, tuple) and len(got) >= 2:
                item.value = self._value(item, got[1], got[2] if len(got) > 2 else "")
            self.items[key] = item
        self.client.setDataCallback(self._heard)
        for key in self.keys:
            self.client.subscribe(key)
        self.connected = True

    def listen(self, seconds=LISTEN_S, sleep=time.sleep):
        """Hear the bus for ``seconds`` before an inner loop opens on it."""
        sleep(seconds)

    def _value(self, item, text, flags):
        letters = flags if isinstance(flags, str) else "".join(flags or "")
        try:
            v = _parse(item.dtype, text)
        except (TypeError, ValueError):
            v = item.value[0]
        return (v, "a" in letters, "o" in letters, "b" in letters, "f" in letters, "s" in letters)

    def _heard(self, x):
        """One data sentence from the gateway, on the client's thread."""
        key = x[0]
        item = self.items.get(key)
        if item is None or len(x) < 2:
            return
        with self.lock:
            value = self._value(item, x[1], x[2] if len(x) > 2 else "")
            write = _is_write(item.value, value)
            item.value = value
            if write:
                item.timestamp = self.clock()
                if BUS not in item.writers:
                    item.writers.append(BUS)
                if key in self.watch and self.foreign is None:
                    self.foreign = key
            calls = list(self.callbacks.get(key, ()))
        for func, udata in calls:
            func(key, value, udata)

    # ------------------------------------------------------------------
    # A plugin's database calls
    # ------------------------------------------------------------------
    def db_get_item(self, key):
        return self.items[key]

    def db_read(self, key):
        return self.items[key].value

    def db_write(self, key, value):
        item = self.items[key]
        with self.lock:
            item.mine = value
            item.value = (value, False, False, False, False, False)
        self.client.write(key, _wire(value))

    def db_callback_add(self, key, func, udata=None):
        if key not in self.items:
            raise KeyError(key)
        self.callbacks.setdefault(key, []).append((func, udata))

    def db_callback_del(self, key, func, udata=None):
        self.callbacks[key] = [(f, u) for f, u in self.callbacks.get(key, []) if f is not func]
