#  Copyright (c) 2026 Bill Mallard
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

"""The audio panel's state (AUD1, AER-7360).

The keys are ``database/audio_panel.yaml``'s and the model is the AUD0 brief,
``doc/audio_panel_keys.md``.  The pilot asks; this plugin decides.  It is the
one writer of every audio state key: ``AUDhMIC`` ... ``AUDhAUXV``,
``AUDhGRP``, ``AUDMODE``, ``AUDSQL``, ``AUDAUXDUCK``, ``AUDSEQ`` and
``AUDPATH``.  The mixer
(ICOM1, or X-Plane on the sim bench) reads the state and writes only
``AUDMIXER`` and ``AUDACK``.

- **Requests.**  Every ``AUDCMD`` write is a request, ``"<seq> VERB args"``,
  taken from the write itself (a database callback), so two writes with the
  same text are two requests.  The callback only queues the line; the worker
  applies the queue in arrival order (``panel.Panel``).  Two heads writing at
  once are two writes, applied one after the other.  A refused request
  changes no key, and is logged once per cause.
- **After a change** the changed state keys are written, then ``AUDSEQ``, one
  up, and the state file is saved.  A request that changes nothing moves
  nothing.
- **At start** (power-up and gateway restart are one path, brief 6.1) the
  state file is read and restored through the invariants, every state key is
  written, then ``AUDSEQ``, one more than the saved value.
- ``AUDPATH`` combines the configured mixer with its report, written at
  1 Hz: 0 NONE (``mixer: none``), 1 DIGITAL, 2 ANALOG, 3 SIM, 4 UNKNOWN (a
  mixer is configured and ``AUDMIXER`` is old, flagged or never written), 5
  NOT APPLIED (``AUDACK`` behind ``AUDSEQ`` for more than 2 s, timed from
  when it was first seen behind).

Configuration (``connections/audio.yaml``)::

    audio:
      load: AUDIO
      module: fixgw.plugins.audio
      mixer: ""                   # none, icom1 or xplane; blank: audio_mixer
      # aux_duck: 12              # dB; blank or absent: audio_aux_duck, else 12
      # state_file: "{CONFIG}/audio_state.json"   # optional; default shown

A blank or absent ``mixer`` is read from a top-level ``audio_mixer:`` in
``preferences.yaml.custom`` (the ``ownship_address`` pattern), so the
configurator's config-pull sets it without editing this file; with neither,
it is ``none``.  ``aux_duck``, the AUX input's duck under COM traffic
(``AUDAUXDUCK``, AUD0e), is an installation setting read the same way, from
``audio_aux_duck``; with neither it is 12 dB.  It is held to the key's range
(10 to 15 dB as shipped), and that is logged.

The station count is the database variable ``h`` (``variables.yaml``), 1 to
8; the plugin refuses to start outside that, or when the database lacks the
keys.
"""
import json
import os
import queue
import time

import fixgw.database as database
import fixgw.plugin as plugin
from fixgw.plugins.audio.panel import (
    AUX_DUCK_DEFAULT, AUX_DUCK_RANGE, MAX_STATIONS, RANGES, Panel, Refused,
)

MIXERS = ("none", "icom1", "xplane")

# AUDPATH (brief 4.2).
PATH_NONE, PATH_DIGITAL, PATH_ANALOG, PATH_SIM, PATH_UNKNOWN, PATH_NOT_APPLIED = range(6)
# AUDMIXER's values onto AUDPATH's.
MIXER_PATHS = {1: PATH_DIGITAL, 2: PATH_ANALOG, 3: PATH_SIM}
ACK_WINDOW_S = 2.0      # AUDACK may trail AUDSEQ this long after a change
PATH_PERIOD_S = 1.0     # AUDPATH is written at least this often
POLL_S = 0.1            # the worker's longest wait for a request

# A station's keys, AUD<s><name>, in key order.  Spelled out here, not taken
# from panel.py, so the writer register's scan sees the plugin write them.
STATION_KEYS = ("MIC", "COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR", "ALRT",
                "ISO", "VOL", "ALRTV", "AUX", "AUXV", "GRP")
# The level keys whose database range bounds a request (I5).
LEVEL_KEYS = (("VOL", "AUD1VOL"), ("ALRTV", "AUD1ALRTV"), ("SQL", "AUDSQL"),
              ("AUXV", "AUD1AUXV"))


def resolve_mixer(config, preferences):
    """(mixer, where it came from): the connection's own ``mixer``, else a
    top-level ``audio_mixer`` in the preferences, else ``none``."""
    value, source = config.get("mixer"), "connection"
    if value is None or str(value).strip() == "":
        value, source = (preferences or {}).get("audio_mixer"), "preferences"
    if value is None or str(value).strip() == "":
        value, source = "none", "default"
    return str(value).strip().lower(), source


def resolve_aux_duck(config, preferences):
    """(value, where it came from) for ``AUDAUXDUCK``: the connection's own
    ``aux_duck``, else a top-level ``audio_aux_duck`` in the preferences,
    else the default.  Not yet held to the key's range."""
    value, source = config.get("aux_duck"), "connection"
    if value is None or str(value).strip() == "":
        value, source = (preferences or {}).get("audio_aux_duck"), "preferences"
    if value is None or str(value).strip() == "":
        return AUX_DUCK_DEFAULT, "default"
    return value, source


def audio_path(mixer, report, ack, seq, lag_s):
    """AUDPATH from the configured ``mixer``, the mixer's ``report``
    (value, flagged, written), ``AUDACK``, ``AUDSEQ`` and how long ``AUDACK``
    has been behind ``AUDSEQ``."""
    if mixer == "none":
        return PATH_NONE
    value, flagged, written = report
    path = MIXER_PATHS.get(value)
    if not written or flagged or path is None:
        return PATH_UNKNOWN
    if path == PATH_ANALOG:
        return PATH_ANALOG
    if ack != seq and lag_s > ACK_WINDOW_S:
        return PATH_NOT_APPLIED
    return path


class Plugin(plugin.PluginBase):
    join_timeout = 2.0

    def __init__(self, name, config, config_meta, clock=time.monotonic):
        super().__init__(name, config, config_meta)
        self.clock = clock
        self.mixer, self.mixer_source = resolve_mixer(config, plugin.preferences)
        self.aux_duck_setting = resolve_aux_duck(config, plugin.preferences)
        self.aux_duck = AUX_DUCK_DEFAULT
        config_dir = config.get("CONFIGPATH", ".")
        default_path = os.path.join(config_dir, "audio_state.json")
        # "{CONFIG}" expands to the config directory, as for state_persist.
        self.state_file = (config["state_file"].format(CONFIG=config_dir)
                           if "state_file" in config else default_path)
        self.requests = queue.Queue()
        self.panel = None
        self.written = {}           # key -> the value this plugin last wrote
        self.refused = set()        # causes already logged
        self.last_request = None    # (timestamp, value) of the last AUDCMD taken
        self.behind_since = None    # clock time AUDACK was first seen off AUDSEQ
        self.path = None
        self.path_written = None

    # ---- start and stop -------------------------------------------------
    def run(self):
        if self.mixer not in MIXERS:
            raise self._fail("mixer %r is not one of %s" % (self.mixer, ", ".join(MIXERS)))
        h = database.variables.get("h")
        if h is None:
            raise self._fail("the database sets no h (headset stations, variables.yaml)")
        if not 1 <= h <= MAX_STATIONS:
            raise self._fail("h is %d: an audio panel has 1 to %d headset stations" % (h, MAX_STATIONS))
        missing = [k for k in self._keys(h) if not self._has(k)]
        if missing:
            raise self._fail("the database has no %s (database/audio_panel.yaml)" % ", ".join(missing[:4]))
        ranges = {}
        for field, key in LEVEL_KEYS:
            item = self.db_get_item(key)
            lo, hi = RANGES[field]
            ranges[field] = (int(item.min if item.min is not None else lo),
                             int(item.max if item.max is not None else hi))
        self.panel = Panel(h, ranges)
        self.aux_duck = self._aux_duck()
        self._restore()
        self.db_callback_add("AUDCMD", self._on_request)
        super().run()

    def stop(self):
        try:
            self.db_callback_del("AUDCMD", self._on_request)
        except Exception:
            pass
        super().stop()

    def _fail(self, why):
        msg = "audio: not starting: " + why
        self.log.critical(msg)
        return plugin.PluginFail(msg)

    def _aux_duck(self):
        """AUDAUXDUCK from the installation setting, held to the key's range."""
        value, source = self.aux_duck_setting
        item = self.db_get_item("AUDAUXDUCK")
        lo = int(item.min if item.min is not None else AUX_DUCK_RANGE[0])
        hi = int(item.max if item.max is not None else AUX_DUCK_RANGE[1])
        try:
            duck = int(value)
            if isinstance(value, bool) or duck != float(value):
                raise ValueError
        except (TypeError, ValueError):
            self.log.warning("audio: aux_duck %r (%s) is not a whole number of dB: %d dB",
                             value, source, AUX_DUCK_DEFAULT)
            return AUX_DUCK_DEFAULT
        if not lo <= duck <= hi:
            held = max(lo, min(hi, duck))
            self.log.warning("audio: aux_duck %d dB (%s) is outside %d to %d: %d dB",
                             duck, source, lo, hi, held)
            return held
        return duck

    def _has(self, key):
        try:
            self.db_get_item(key)
            return True
        except KeyError:
            return False

    @staticmethod
    def _keys(h):
        keys = ["AUD%d%s" % (s, name) for s in range(1, h + 1) for name in STATION_KEYS]
        return keys + ["AUDCMD", "AUDMODE", "AUDSQL", "AUDAUXDUCK", "AUDSEQ", "AUDMIXER",
                       "AUDACK", "AUDPATH"]

    # ---- restore and persist ----------------------------------------------
    def _restore(self):
        saved = None
        try:
            with open(self.state_file) as f:
                saved = json.load(f)
        except FileNotFoundError:
            self.log.info("audio: no %s: first-boot defaults", self.state_file)
        except Exception as e:
            self.log.warning("audio: could not read %s (%s): defaults", self.state_file, e)
        for note in self.panel.restore(saved):
            self.log.warning("audio: restore: %s", note)
        # AUDSEQ never counts down: past the file, and past the bus when only
        # this plugin restarted.
        self.panel.seq = max(self.panel.seq, self._read("AUDSEQ") or 0) + 1
        self._publish(full=True)
        self._save()
        self.log.info("audio: %d stations, mixer %s (%s), AUX duck %d dB, AUDSEQ %d",
                      self.panel.h, self.mixer, self.mixer_source, self.aux_duck,
                      self.panel.seq)

    def _save(self):
        tmp = self.state_file + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(self.panel.saved(), f)
            os.replace(tmp, self.state_file)     # never a half-written file
        except Exception as e:
            self.log.error("audio: could not write %s: %s", self.state_file, e)

    # ---- the bus -----------------------------------------------------------
    def _read(self, key):
        v = self.db_read(key)
        return v[0] if isinstance(v, tuple) else v

    def _put(self, key, value, full):
        if full or self.written.get(key) != value:
            self.db_write(key, value)
            self.written[key] = value

    def _publish(self, full=False):
        """Write the state keys that changed (all of them when ``full``),
        then AUDSEQ, last."""
        p = self.panel
        for s in range(1, p.h + 1):
            st = p.stations[s]
            for name in STATION_KEYS:
                value = p.group(s) if name == "GRP" else st[name]
                self._put(f"AUD{s}{name}", value, full)
        self._put("AUDMODE", p.mode, full)
        self._put("AUDSQL", p.sql, full)
        self._put("AUDAUXDUCK", self.aux_duck, full)
        self.db_write("AUDSEQ", p.seq)

    def _on_request(self, _key, value, _udata):
        """AUDCMD's callback, on the writer's thread: queue the line.  A
        callback for the same write again (a flag change on the key) is not
        a second request."""
        if not isinstance(value, tuple):
            return
        line = value[0]
        stamp = (self.db_get_item("AUDCMD").timestamp, line)
        if stamp == self.last_request:
            return
        self.last_request = stamp
        if line:
            self.requests.put(line)

    def handle(self, line):
        """Apply one request; True when the state changed."""
        try:
            changed = self.panel.apply(line)
        except Refused as r:
            if r.cause not in self.refused:
                self.refused.add(r.cause)
                self.log.warning("audio: refused %r: %s", line, r.text)
            else:
                self.log.debug("audio: refused %r: %s", line, r.text)
            return False
        if changed:
            self.panel.seq += 1
            self._publish()
            self._save()
        return changed

    def update_path(self):
        """Write AUDPATH when it changes, and at least every PATH_PERIOD_S."""
        now = self.clock()
        item = self.db_get_item("AUDMIXER")
        report = item.value
        flagged = report[2] or report[3] or report[4]
        ack = self._read("AUDACK")
        # Behind since it was first seen behind: a change the mixer takes
        # within ACK_WINDOW_S, or a departure it undoes as fast, is not
        # annunciated.
        if ack == self.panel.seq:
            self.behind_since = None
        elif self.behind_since is None:
            self.behind_since = now
        lag = 0.0 if self.behind_since is None else now - self.behind_since
        path = audio_path(self.mixer, (report[0], flagged, item.written), ack,
                          self.panel.seq, lag)
        if (path != self.path or self.path_written is None
                or now - self.path_written >= PATH_PERIOD_S):
            if path != self.path and self.path is not None:
                self.log.info("audio: AUDPATH %d -> %d", self.path, path)
            self.db_write("AUDPATH", path)
            self.path = path
            self.path_written = now

    def loop_body(self):
        try:
            line = self.requests.get(timeout=POLL_S)
        except queue.Empty:
            line = None
        while line is not None:
            self.handle(line)
            try:
                line = self.requests.get_nowait()
            except queue.Empty:
                line = None
        self.update_path()

    def get_status(self):
        if self.panel is None:
            return {"Stations": 0}
        return {"Stations": self.panel.h, "Mixer": self.mixer, "AUX duck": self.aux_duck,
                "AUDSEQ": self.panel.seq, "AUDPATH": self.path}
