#  Copyright (c) 2014 Phil Birkelbach
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

import logging
import sys
import threading
import time
import copy
import math
import os
import re
from fixgw import cfg

__database = {}
variables = {}
# The per-cylinder key names (CHTec, EGTec) and the cylinder slots a plugin
# wrote that this database does not have, each said once (CYL3).
_cylinder_templates = []
_dropped_slots = set()
_update_thread = globals().get("_update_thread")
_update_thread_stop = globals().get("_update_thread_stop")


# One key, one writer (AER-4476).  A writer-held flag like old only means
# something if a single plugin owns the key; a second writer silently
# overwrites the first one's value and flags.  Plugins do not declare the keys
# they write (canfix, netfix and mgl_serial build them at runtime) and several
# reach items through get_raw_item rather than the plugin base, so the writer
# is found at write time instead: the innermost fixgw.plugins module on the
# stack.  Innermost matters -- a compute function runs inside the callbacks of
# whatever wrote its input, and the write is compute's, not that plugin's.
# Writes from outside any plugin (database init, the server's ini files) are
# not attributed, and nor is state_persist: it restores a saved setting once at
# start, an initial value like the ini files, and the pilot's later change
# through netfix is the real write.  The name is the plugin module, so two
# instances of one module count as one writer.
#
# One plugin can carry several senders: canfix every node on the bus, netfix
# every client.  Such a plugin wraps its writes in writing_as(sender) and they
# count as "<plugin>:<sender>", so two senders on one key are two writers
# (PROV6, AER-6933).  The sender applies only while that same plugin is the
# innermost on the stack: a compute write made inside the callbacks stays
# compute's.
#
# A module that several plugins drive -- the stratux plugin's TrafficWriter,
# which the demo and tfcnet plugins run as well -- sets SHARED_WRITER = True
# at module level, and its frames are passed over: the write is the plugin's
# that called it (TFCNET2, AER-8760).
_PLUGIN_PREFIX = "fixgw.plugins."
_NOT_WRITERS = {"state_persist"}
_senders = threading.local()


def _plugin_at(f):
    while f is not None:
        name = f.f_globals.get("__name__", "")
        if name.startswith(_PLUGIN_PREFIX) and not f.f_globals.get("SHARED_WRITER"):
            return name[len(_PLUGIN_PREFIX) :].split(".")[0]
        f = f.f_back
    return None


def _writer():
    plugin = _plugin_at(sys._getframe(1))
    if plugin is None or plugin in _NOT_WRITERS:
        return None
    sender = getattr(_senders, "by_plugin", {}).get(plugin)
    return plugin if sender is None else "{}:{}".format(plugin, sender)


class writing_as(object):
    """Attribute the calling plugin's writes in this block to sender."""

    def __init__(self, sender):
        self.sender = sender

    def __enter__(self):
        self.plugin = _plugin_at(sys._getframe(1))
        if not hasattr(_senders, "by_plugin"):
            _senders.by_plugin = {}
        self.outer = _senders.by_plugin.get(self.plugin)
        _senders.by_plugin[self.plugin] = self.sender
        return self

    def __exit__(self, *exc):
        if self.outer is None:
            _senders.by_plugin.pop(self.plugin, None)
        else:
            _senders.by_plugin[self.plugin] = self.outer
        return False


class UpdateThread(threading.Thread):
    def __init__(self, func, delay, stop_event=None):
        super(UpdateThread, self).__init__()
        self.delay = delay
        self.func = func
        self.stop_event = stop_event or threading.Event()

    def run(self):
        while not self.stop_event.wait(self.delay):
            self.func()


def _stop_update_thread():
    global _update_thread
    global _update_thread_stop
    if _update_thread and _update_thread.is_alive():
        _update_thread_stop.set()
        _update_thread.join(timeout=_update_thread.delay + 1.0)
    _update_thread = None
    _update_thread_stop = None


def _start_update_thread():
    global _update_thread
    global _update_thread_stop
    _update_thread_stop = threading.Event()
    _update_thread = UpdateThread(update, 1.0, _update_thread_stop)
    _update_thread.daemon = True
    _update_thread.start()


# Stands in for "the item's value" in db_item._call_each; an aux value may
# itself be None.
_ITEM_VALUE = object()


class db_item(object):
    def __init__(self, key, dtype="float"):
        types = {"float": float, "int": int, "bool": bool, "str": str}
        try:
            self.dtype = types[dtype]
            self.typestring = dtype
        except:
            log.error("Unknown datatype - " + str(dtype))
            raise
        self.key = key
        self._value = 0.0
        self.description = ""
        self.units = ""
        self.values = None  # an index key's value names, {index: name}
        self._annunciate = False
        self._old = False  # set by the writer, like bad and fail
        self._expired = False  # set by update() when tol runs out
        self._bad = False
        # Bad has a second source, the database's own, like old: the last
        # value write was a NaN or an infinity, or the aux names here were
        # last written one (NANKEY1).  Only a finite write of that value or
        # aux ends it.
        self._nonfinite = False
        self._nonfinite_aux = set()
        self._fail = False
        self._secfail = False
        self._max = None
        self._min = None
        self._tol = 100  # Time to live in milliseconds.  Any older and quality is bad
        self.timestamp = time.time()
        self.aux = {}
        # aux name -> the value a shipped init file set it to, while it still
        # holds that value (STALLPROF1): see owner_aux.
        self.shipped_aux = {}
        self.callbacks = []
        self.writers = []  # plugins that have written this key, in order
        self._value_writers = set()  # those that have written its value
        self._flag_by = {}  # "old", "bad", ... -> the writer that set it
        self.written = False  # a value or quality-flag write has happened
        # A measured key names the plugins that measure it (AER-9166):
        # ``sources`` in its database entry, None for any other
        # key.  Such a key reads old until a source has written its value,
        # and a write from anyone else (a panel button through netfix, an
        # init file) neither ends that nor clears a flag a source set.
        self.sources = None
        self._unsourced = False  # a measured key no source has written yet
        self.lock = threading.Lock()

    # initialize the auxiliary data dictionary.  aux should be a comma delimited
    # string of the items to include.
    def init_aux(self, aux):
        for each in aux:
            self.aux[each.strip()] = None

    # Record the plugin making this write and warn, once per new writer, when
    # it is not the first.  Caller holds the lock.  Value and quality-flag
    # writes count; aux and annunciate do not -- aux is configuration any
    # client may set, and the annunciate plugin flags keys it does not own by
    # design.  Any such write also marks the item written; its expiry does
    # not, so a key no source ever writes stays unwritten (AER-5391).  Returns
    # the writer, None for an unattributed write.
    def _note_writer(self):
        self.written = True
        w = _writer()
        if w is None or w in self.writers:
            return w
        self.writers.append(w)
        if len(self.writers) > 1:
            log.warning(
                "FIX key {} has a second writer: {} now writes it, {} "
                "already did".format(
                    self.key, w, ", ".join(self.writers[:-1])
                )
            )
        return w

    # A value write from writer w takes the key over (WOLD1, fix-gateway#592):
    # each flag another value writer of the key set is cleared, and the write
    # then applies its own.  A bare write keeps the writer's own flags, so a
    # compute output from a stale input stays old (AER-4450).  A flag set by
    # a writer that has never written the value -- fixgwc flag, Net-FIX @f --
    # is an injected one and holds.  An unattributed write (init, ini files,
    # state_persist) neither clears a flag nor takes the key.  The expiry and
    # the database's own non-finite bad are not a writer's and are untouched.
    # Caller holds the lock.
    def _hand_over(self, w):
        if w is None:
            return
        for flag, by in list(self._flag_by.items()):
            if by != w and by in self._value_writers:
                setattr(self, "_" + flag, False)
                del self._flag_by[flag]
        self._value_writers.add(w)

    # A writer that is not one of a measured key's sources, an unattributed
    # write included.  False for a key with no sources.
    def _outsider(self, w):
        return self.sources is not None and (
            w is None or w.split(":")[0] not in self.sources
        )

    # A value write: an outsider's stores the value and takes nothing over;
    # a source's takes the key over (_hand_over) and ends _unsourced.  Caller
    # holds the lock.
    def _take(self, w):
        if self._outsider(w):
            return
        self._hand_over(w)
        self._unsourced = False

    # Store a writer flag and who set it.  A set flag belongs to its writer;
    # an unattributed write leaves the owner as it was.  An outsider to a
    # measured key may set a flag (an injected one) and clear its own, but
    # not clear another's.  Caller holds the lock.
    def _set_flag(self, flag, x, w):
        if not x and self._outsider(w) and self._flag_by.get(flag) not in (None, w):
            return
        setattr(self, "_" + flag, x)
        if not x:
            self._flag_by.pop(flag, None)
        elif w is not None:
            self._flag_by[flag] = w

    def get_aux_list(self):
        return list(self.aux.keys())

    def set_aux_value(self, name, value):
        if name not in self.aux:
            log.error("No aux {0} for {1}".format(name, self.description))
            log.error("{0} contains aux keys {1}".format(self.key, self.get_aux_list()))
            raise KeyError("Aux name {} not found for item {}".format(name, self.key))
        try:
            x = self.dtype(value)
            if self.dtype is float and not math.isfinite(x):
                self._refuse_aux(name, value)
                return
            self.aux[name] = x
            if self.aux[name] < self._min:
                self.aux[name] = self._min
            if self.aux[name] > self._max:
                self.aux[name] = self._max
        except ValueError:
            if value == "None":
                self.aux[name] = None
            else:
                log.error("Bad Value for aux {0} {1}".format(name, value))
                raise
        with self.lock:
            ended = name in self._nonfinite_aux
            self._nonfinite_aux.discard(name)
        self._call_each("{0}.{1}".format(self.key, name), self.aux[name])
        if ended:
            log.warning(
                "FIX key {}.{} is written {} again; its non-finite "
                "episode is over".format(self.key, name, self.aux[name])
            )
            self.send_callbacks()

    # A NaN or infinite aux, a limit most often, is not stored: a NaN limit
    # never compares true, so the alarm on it would never sound.  The aux
    # keeps what it had and the item reads bad until that aux is written a
    # finite value (or None).  Logged once per episode.
    def _refuse_aux(self, name, value):
        with self.lock:
            last = self._bad_now()
            first = name not in self._nonfinite_aux
            self._nonfinite_aux.add(name)
            if first:
                log.warning(
                    "FIX key {}.{}: {!r} from {} is not a finite number; not "
                    "stored, it stays {} and {} reads bad".format(
                        self.key, name, value, _plugin_at(sys._getframe(1)) or "no plugin",
                        self.aux[name], self.key,
                    )
                )
        if not last:
            self.send_callbacks()

    def get_aux_value(self, name):
        try:
            return self.aux[name]
        except KeyError:
            log.error("No aux {0} for {1}".format(name, self.description))
            raise

    # The aux value when the owner set it, else None: None too while it holds
    # the value the package's own copy of an init file gives it (default.ini's
    # IAS.Vs = 45, an example airplane's), which may not set a limit
    # (STALLPROF1, AER-8909).  Any other value counts, from the owner's edit
    # of a shipped file, a file the package does not ship (the configurator's
    # aircraft.ini) or a write.
    def owner_aux(self, name):
        value = self.aux.get(name)
        if name in self.shipped_aux and self.shipped_aux[name] == value:
            return None
        return value

    def send_callbacks(self):
        self._call_each(self.key, _ITEM_VALUE)

    # Call every callback with (fixid, value, udata); _ITEM_VALUE means the
    # item's value, read per call.  The list is copied under the lock, so a
    # callback_add or callback_del on another thread -- a Net-FIX client
    # disconnecting -- cannot shift it under the loop and skip a callback.
    # A raising callback is logged and the next one still runs; nothing
    # raises into the writer (BRF34).  Never called with the lock held.
    def _call_each(self, fixid, value):
        with self.lock:
            callbacks = list(self.callbacks)
        for name, function, udata in callbacks:
            log.debug("Calling Callback for {0}".format(fixid))
            try:
                function(fixid, self.value if value is _ITEM_VALUE else value, udata)
            except Exception as e:
                log.error(
                    f"Callback name: {name}, fixid: {fixid}, udata: {udata} function: {function} exception: {e}"
                )

    # return the age of the item in milliseconds
    @property
    def age(self):
        return (time.time() - self.timestamp) * 1000

    @property
    def value(self):
        with self.lock:
            # Old is the writer's flag OR the item's own expiry.  A reader
            # may report the expiry but must not record it: only update()
            # sets _expired, so the transition always fires the callbacks
            # (AER-4246).  Nor may a reader clear the writer's flag: a
            # compute output written fresh from a stale input must read old,
            # or the flag is lost to the first callback that reads it
            # (AER-4450).
            old = (
                self._old
                or self._expired
                or self._unsourced
                or (self.tol != 0 and self.age > self.tol)
            )
            return (
                self._value,
                self._annunciate,
                old,
                self._bad_now(),
                self._fail,
                self._secfail,
            )

    # We can set the value in the item with either a value of a tuple that
    # contains the property flags as well.  (value, annunc, bad, fail)
    @value.setter
    def value(self, x):
        with self.lock:
            w = self._note_writer()
            if isinstance(x, tuple) and len(x) < 4:
                raise ValueError("Tuple too small for {}".format(self.key))
            self._take(w)
            if isinstance(x, tuple):
                self._annunciate = x[1]
                self._set_flag("bad", x[2], w)
                self._set_flag("fail", x[3], w)
                if len(x) >= 5:
                    self._set_flag("secfail", x[4], w)
                x = x[0]
            self._store(x)
        self.send_callbacks()

    # Write the value and any of its quality flags as one update: everything
    # changes under the lock and the callbacks fire once, after.  Setting the
    # value and then each flag through its own setter fires the callbacks
    # between steps, so a consumer sees the new value with the previous
    # flags -- a value computed from a failed input, flagged good (AER-4470).
    # A flag left as None keeps its current state, after the handover.
    def set(self, value, old=None, bad=None, fail=None, secfail=None):
        with self.lock:
            w = self._note_writer()
            self._store(value)
            self._take(w)
            for flag, x in (("old", old), ("bad", bad), ("fail", fail), ("secfail", secfail)):
                if x is not None:
                    self._set_flag(flag, bool(x), w)
        self.send_callbacks()

    # Coerce, bound and store a bare value and stamp it.  Caller holds the lock.
    def _store(self, x):
        if self.dtype is bool:
            self._value = (
                x == True
                or (isinstance(x, str) and x.lower() in ["yes", "true", "1"])
                or (isinstance(x, int) and x != 0)
            )
        else:
            try:
                if self.dtype is str and x is None:
                    v = ""
                else:
                    v = self.dtype(x)
            except ValueError:
                log.error("Bad value '" + str(x) + "' given for " + self.description)
                raise
            if self.dtype is float and not math.isfinite(v):
                self._refuse(x)
                return
            self._value = v
            if self.dtype is not str:
                # bounds check and cap
                try:
                    if self._value < self._min:
                        self._value = self._min
                except:  # Probably only fails if min has not been set
                    pass  # ignore at this point
                try:
                    if self._value > self._max:
                        self._value = self._max
                except:  # Probably only fails if max has not been set
                    pass  # ignore at this point
        if self._nonfinite:
            self._nonfinite = False
            log.warning(
                "FIX key {} is written {} again; its non-finite episode "
                "is over".format(self.key, self._value)
            )
        # set the timestamp to right now
        self.timestamp = time.time()
        # A write ends the expiry, not the writer's own old flag (_hand_over).
        self._expired = False

    # A NaN or infinite value on a float key is not stored (NANKEY1): every
    # comparison with a NaN is false, so a limit test, an alarm or a clamp
    # passes it as in range, and clamping an infinity to max would show a
    # wrong value as good.  The item keeps its last finite value and its
    # stamp, and reads bad until a finite value is written.  Not a raise: a
    # raise in a plugin's thread can stop it, and every key it writes then
    # stays as it was with clean flags.  Logged once per episode.  Caller
    # holds the lock.
    def _refuse(self, x):
        if not self._nonfinite:
            self._nonfinite = True
            log.warning(
                "FIX key {}: {!r} from {} is not a finite number; not stored, "
                "it stays {} and reads bad".format(
                    self.key, x, _plugin_at(sys._getframe(1)) or "no plugin", self._value
                )
            )

    # The bad flag readers see: the writer's own, or the database's after a
    # non-finite write.  Caller holds the lock.
    def _bad_now(self):
        return self._bad or self._nonfinite or bool(self._nonfinite_aux)

    @property
    def min(self):
        return self._min

    @min.setter
    def min(self, x):
        try:
            self._min = self.dtype(x)
        except ValueError:
            log.error(
                "Bad minimum value '" + str(x) + "' given for " + self.description
            )

    @property
    def max(self):
        return self._max

    @max.setter
    def max(self, x):
        try:
            self._max = self.dtype(x)
        except ValueError:
            log.error(
                "Bad maximum value '" + str(x) + "' given for " + self.description
            )

    @property
    def tol(self):
        return self._tol

    @tol.setter
    def tol(self, x):
        if x == "":
            x = 0
        try:
            self._tol = int(x)
        except ValueError:
            log.error("Time to live should be an integer for " + self.description)

    @property
    def annunciate(self):
        with self.lock:
            return self._annunciate

    @annunciate.setter
    def annunciate(self, x):
        with self.lock:
            last = self._annunciate
            self._annunciate = bool(x)
        if self._annunciate != last:
            self.send_callbacks()

    @property
    def old(self):
        with self.lock:
            return self._old or self._expired or self._unsourced

    @old.setter
    def old(self, x):
        with self.lock:
            w = self._note_writer()
            last = self._old or self._expired or self._unsourced
            self._set_flag("old", bool(x), w)
            now = self._old or self._expired or self._unsourced
        if now != last:
            self.send_callbacks()

    # Called by update() when the item has outlived its tol.  Fires the
    # callbacks once, on the transition; the next write clears it.
    def expire(self):
        with self.lock:
            last = self._old or self._expired or self._unsourced
            self._expired = True
        if not last:
            self.send_callbacks()

    # The key's owner takes back a value it did not write (FIXLATCH1): a
    # compute select whose slot in use never wrote the key, where only some
    # other client did.  The item reads as a key no source has written, once
    # its tol has run out: unwritten, old, and no writer's flag set.  Its
    # value and its writer history stay.  Fires the callbacks.
    def withdraw(self):
        with self.lock:
            self.written = False
            self._expired = True
            self._unsourced = self.sources is not None
            for flag in ("old", "bad", "fail", "secfail"):
                setattr(self, "_" + flag, False)
            self._flag_by.clear()
        self.send_callbacks()

    # Clearing bad clears the writer's flag only: after a non-finite write
    # it reads True until a finite value is written.
    @property
    def bad(self):
        with self.lock:
            return self._bad_now()

    @bad.setter
    def bad(self, x):
        with self.lock:
            w = self._note_writer()
            last = self._bad_now()
            self._set_flag("bad", bool(x), w)
            now = self._bad_now()
        if now != last:
            self.send_callbacks()

    @property
    def fail(self):
        with self.lock:
            return self._fail

    @fail.setter
    def fail(self, x):
        with self.lock:
            w = self._note_writer()
            last = self._fail
            self._set_flag("fail", bool(x), w)
        if self._fail != last:
            self.send_callbacks()

    @property
    def secfail(self):
        with self.lock:
            return self._secfail

    @secfail.setter
    def secfail(self, x):
        with self.lock:
            w = self._note_writer()
            last = self._secfail
            self._set_flag("secfail", bool(x), w)
        if self._secfail != last:
            self.send_callbacks()

    def __str__(self):
        return "{} = {}".format(self.key, self.value)


# These are support functions for loading the initial database
def check_for_variables(entry):
    for ch in entry["key"]:
        if ch.islower():
            return ch
    return None


# expand the line into a list of lines based on the variables.
def expand_entry(entry, var, count):
    line = []
    for i in range(count):
        newentry = copy.deepcopy(entry)
        newentry["key"] = newentry["key"].replace(var, str(i + 1))
        newentry["description"] = newentry["description"].replace("%" + var, str(i + 1))
        ch = check_for_variables(newentry)
        if ch:
            line.extend(expand_entry(newentry, ch, variables[ch]))
        else:
            line.append(newentry)
    return line


# The keys a name stands for, expanded as the database expands its own keys:
# with c: 6 in variables.yaml, CHTec is CHT11 .. CHT16 and CHTec.highAlarm is
# CHT11.highAlarm .. CHT16.highAlarm.  A name with no variable, or one this
# database does not set, is returned as it is.
def expand_key(key):
    name, dot, aux = key.partition(".")
    ch = check_for_variables({"key": name})
    if ch not in variables:
        return [key]
    entries = expand_entry({"key": name, "description": ""}, ch, variables[ch])
    return [e["key"] + dot + aux for e in entries]


def _init_lines(filename):
    """(key, value) for each setting in an init file, keys expanded."""
    with open(filename, "r") as f:
        for line in f.readlines():
            l = line.strip()
            if l and l[0] != "#":
                x = l.split("=")
                if len(x) >= 2:
                    for key in expand_key(x[0].strip()):
                        yield key, x[1].strip()


def shipped_init_file(name, config_dir=None):
    """The package's own copy of an init file, or None when it ships none.
    ``name`` is as the gateway config gives it: "{CONFIG}/init_data/
    default.ini", or a path, which is matched by where it resolves to under
    ``config_dir`` or the package's own config directory, however
    default.yaml spells it (review on AER-8937, R2)."""
    package = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")
    prefix = "{CONFIG}/"
    rel = None
    if name.startswith(prefix):
        rel = name[len(prefix):]
    else:
        path = os.path.realpath(os.path.expanduser(name))
        for d in (config_dir, package):
            if not d:
                continue
            d = os.path.realpath(os.path.expanduser(d))
            if path.startswith(d + os.sep):
                rel = os.path.relpath(path, d)
                break
    if rel is None:
        return None
    f = os.path.normpath(os.path.join(package, rel))
    return f if f.startswith(package + os.sep) and os.path.isfile(f) else None


def _same(a, b):
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)


# Set initial values from an initialization file: KEY = value, or
# KEY.aux = value, one per line, # for a comment.  A key may be named with a
# database variable, so one line sets a limit on every cylinder there is.
# `shipped` is the package's copy of the same file (shipped_init_file): an
# aux line that still says what it says is marked a shipped default
# (db_item.owner_aux), which may not set a limit.
def load_init_file(filename, shipped=None):
    defaults = dict(_init_lines(shipped)) if shipped else {}
    for key, value in _init_lines(filename):
        write(key, value)
        if "." not in key:
            continue
        name, aux = key.split(".", 1)
        item = __database.get(name)     # write() raised already if it is missing
        if item is None:
            continue
        if key in defaults and _same(defaults[key], value):
            item.shipped_aux[aux] = item.aux.get(aux)
        else:
            item.shipped_aux.pop(aux, None)


def add_item(entry):

    log.debug("Adding - {}".format(entry.get("description", "")))
    try:
        newitem = db_item(entry["key"], entry["type"])
    except:
        log.error("Failure to add entry - " + entry["key"])
        return None

    x = entry.get("description", "")
    newitem.description = x if x is not None else ""
    newitem.min = entry.get("min", None)
    newitem.max = entry.get("max", None)
    x = entry.get("units", "")
    newitem.units = x if x is not None else ""
    newitem.tol = entry.get("tol", 0)
    # An index key names its values in the catalog (BRF38): max is the
    # highest of them, inclusive.  Kept for readers; never enforced here.
    newitem.values = entry.get("values", None)
    sources = entry.get("sources", None)
    if sources is not None:
        if isinstance(sources, list) and sources and all(
            isinstance(x, str) for x in sources
        ):
            newitem.sources = frozenset(sources)
        else:
            log.error(
                "{}: sources should be a list of plugin names, not {!r}; "
                "ignored".format(entry["key"], sources)
            )
    if entry["key"] == "LEADER":
        # Always set the fixid LEADER to True on startup
        # The quorum plugin will ensure the correct value gets set
        # and clients who are reconnecting will get the proper value
        newitem.value = True
    else:
        newitem.value = entry.get("initial", None)
    newitem.init_aux(entry.get("aux", []))
    newitem.written = False  # the initial value is not a write
    newitem._unsourced = newitem.sources is not None
    __database[entry["key"]] = newitem
    return newitem


# A variable override: a whole number, 0 or more, or None when it is not one.
def _variable_value(value):
    if isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 and str(n) == str(value).strip() else None


# Main database initialization function.  `overrides` replaces
# variables.yaml's counts by name, so an installation can set a count (headset
# stations, cylinders) from preferences.yaml.custom without editing a shipped
# file: an edited shipped file is never updated again (server
# create_config_dir keeps only unedited copies current).
def init(f, overrides=None):
    global log
    global __database
    global variables
    _stop_update_thread()
    __database = {}
    variables = {}
    _cylinder_templates.clear()
    _dropped_slots.clear()
    log = logging.getLogger("database")
    log.info("Initializing Database")

    # Did not seem to be used: state = "var"
    # Load database
    db = cfg.from_yaml(f)
    if "variables" in db:
        for key, value in db["variables"].items():
            variables[key] = int(value)
    if overrides is not None and not isinstance(overrides, dict):
        log.error("variables in preferences are not a mapping of name: count; ignored")
        overrides = None
    for key, value in (overrides or {}).items():
        n = _variable_value(value)
        if n is None:
            log.error("variables: {} = {!r} in preferences is not a whole number of 0 "
                      "or more; variables.yaml's {} stands".format(key, value, variables.get(key)))
            continue
        if key not in variables:
            log.warning("variables: {} = {} from preferences, which variables.yaml "
                        "does not set".format(key, n))
        elif variables[key] != n:
            log.info("variables: {} = {} from preferences (variables.yaml: {})".format(
                key, n, variables[key]))
        variables[key] = n
    for entry in db["entries"]:
        ch = check_for_variables(entry)
        if "c" in entry["key"]:
            _cylinder_templates.append(entry["key"])
        if ch:
            try:
                entries = expand_entry(entry, ch, variables[ch])
                for each in entries:
                    add_item(each)
            except KeyError:
                log.error("Variable {0} not set for {1}".format(ch, entry["key"]))
        else:
            add_item(entry)

    _start_update_thread()


# These are the public functions for interacting with the database
def write(key, value):
    if "." in key:
        x = key.split(".")
        entry = __database[x[0]]
        entry.set_aux_value(x[1], value)
    else:
        entry = __database[key]
        entry.value = value


# A cylinder slot past the configured count: CHT15 with c: 4.  Every other
# variable in the name must be inside its own count, so CHT25 with e: 1 is
# not one: that is a wrong key, not a smaller engine.
def _beyond_cylinders(name):
    if "c" not in variables:
        return False
    for template in _cylinder_templates:
        pattern, order = "", []
        for ch in template:
            if ch.islower():
                pattern += "([1-9][0-9]*?)" if ch != "c" else "([1-9][0-9]*)"
                order.append(ch)
            else:
                pattern += re.escape(ch)
        m = re.fullmatch(pattern, name)
        if m is None or any(v not in variables for v in order):
            continue
        n = dict(zip(order, (int(g) for g in m.groups())))
        if n["c"] > variables["c"] and all(
            n[v] <= variables[v] for v in order if v != "c"
        ):
            return True
    return False


# A plugin's write.  An engine monitor reports the cylinders it has wires
# for, six on a GRT EIS, and a 4-cylinder aircraft sets c: 4, so a write to a
# cylinder slot past c is dropped and logged once per key (CYL3).  Anything
# else missing still raises, and so does write() itself: load_init_file
# refuses an init file that names a key the database lacks, and config-pull's
# dry run relies on that.
def plugin_write(key, value):
    try:
        write(key, value)
    except KeyError:
        name = key.partition(".")[0]
        if name in __database or not _beyond_cylinders(name):
            raise
        if name not in _dropped_slots:
            _dropped_slots.add(name)
            log.warning(
                "{} is past the configured cylinder count (c: {}); writes to "
                "it are dropped".format(name, variables["c"])
            )


def read(key):
    if "." in key:
        x = key.split(".")
        entry = __database[x[0]]
        return entry.get_aux_value(x[1])
    else:
        return __database[key].value


def get_raw_item(key):
    return __database[key]


# The plugins that have written each key, for keys written by any plugin.
def writers():
    return {k: list(i.writers) for k, i in __database.items() if i.writers}


def listkeys():
    return list(__database.keys())


# Adds or redefines the callback function that will be called when
# the items value is set.
def callback_add(name, key, function, udata):
    item = __database[key]
    with item.lock:
        item.callbacks.append((name, function, udata))
    log.debug("Adding callback function for %s on key %s" % (name, key))


def callback_del(name, key, function, udata):
    if key == "*":
        for each in __database:
            item = __database[each]
            try:
                with item.lock:
                    item.callbacks.remove((name, function, udata))
                log.debug("Deleting callback function for %s on key %s" % (name, each))
            except ValueError:
                pass
    else:
        log.debug("Deleting callback function for %s on key %s" % (name, key))
        item = __database[key]
        try:
            with item.lock:
                item.callbacks.remove((name, function, udata))
        except ValueError:
            log.debug("Callback not deleted because it was not found in the list")


# Maintenance Functions
def update():
    for key, item in list(__database.items()):
        if item.age > item.tol and item.tol != 0:
            log.debug(f"item expired for fixid {key}")
            item.expire()
