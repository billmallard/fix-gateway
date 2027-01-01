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

"""The audio panel's state, its requests and its invariants (AUD1, AER-7360).

No database and no clock here: the plugin feeds requests in and writes the
state out.  The model is the AUD0 brief's, ``doc/audio_panel_keys.md``; the
section numbers below are its.

- ``h`` stations, 1 to 8.  Station 1 is the pilot, 2 the copilot, the rest
  passengers (2.1).
- A request is one ``AUDCMD`` line, ``"<seq> VERB args"`` (section 3).  Every
  switch verb names an absolute target, so two heads pressing at once agree.
  The seq is checked to be a number and not otherwise used: every write is a
  request, and two heads may take the same seq.
- ``MODE`` is a preset (2.4, D2): it sets every station's isolation off and
  its six receiver listens to the mode's pattern, and nothing else.  What a
  station hears from a receiver is that receiver's key alone (2.5; AUD0d,
  AER-8024, retired the ``AUDhRX`` layer over them).
- A request that breaks I1 to I3 (2.7), or a level outside its key's range
  (I5), is refused and changes nothing.
- A restore (6.1) applies I1 to I5 and raises a crew volume below -20 dB to
  -20 dB (I4), the one place a restore differs from the saved state.
- The AUX (music) input (AUD0e, AER-8182) is a source per station, as
  ``ALRT`` is: ``AUDhAUX`` whether the seat hears it, ``AUDhAUXV`` its level.
  A mode press leaves both alone.  ``aux_level`` is the duck rule the mixer
  applies (2.8).
"""
import copy

from fixgw.command_line import Refused, parse

MAX_STATIONS = 8
CREW = (1, 2)
PILOT = 1

# The receivers a station listens to (2.2), and ALRT, which LISTEN also takes.
RECEIVERS = ("COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR")
LISTEN_SOURCES = RECEIVERS + ("ALRT",)

# AUDMODE (4.2) and AUDhGRP (4.1).
ISO, CREW_MODE, ALL = 1, 2, 3
MODES = {"ISO": ISO, "CREW": CREW_MODE, "ALL": ALL}
GROUP_NONE, GROUP_A, GROUP_B = 0, 1, 2

# The AUDCMD verbs (section 3), one Panel._v_<VERB> each.
VERBS = ("MODE", "MIC", "LISTEN", "ISO", "VOL", "VOLSTEP", "ALRTV",
         "ALRTSTEP", "SQL", "SQLSTEP", "AUX", "AUXV", "AUXSTEP")

# The level keys' ranges, as the database ships them (4.1, 4.2).  The plugin
# passes the database's own min and max in, so a custom.ini change holds.
RANGES = {"VOL": (-40, 0), "ALRTV": (0, 20), "SQL": (0, 10), "AUXV": (-40, 0)}
CREW_VOL_FLOOR = -20    # I4: a crew station's volume at restore, at least

# A station's state, by key suffix (AUDhMIC ... AUDhAUXV), in key order.
STATION_FIELDS = ("MIC", "COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR",
                  "ALRT", "ISO", "VOL", "ALRTV", "AUX", "AUXV")
BOOL_FIELDS = ("COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR", "ALRT", "ISO", "AUX")
LEVEL_FIELDS = ("VOL", "ALRTV", "AUXV")

# The COMs whose traffic ducks the AUX input at a seat that listens to them
# (2.8), and AUDAUXDUCK as the database ships it.
DUCK_COMS = ("COM1", "COM2")
AUX_DUCK_DEFAULT = 12
AUX_DUCK_RANGE = (10, 15)


def default_station(s):
    """A station's first-boot state (6.1)."""
    crew = s in CREW
    return {
        "MIC": 1 if crew else 0,
        "COM1": True,
        "COM2": False,
        "NAV1": False,
        "NAV2": False,
        "ADF1": False,
        "MKR": crew,
        "ALRT": crew,
        "ISO": False,
        "VOL": -12,
        "ALRTV": 10,
        "AUX": False,
        "AUXV": -12,
    }


def aux_level(aux, auxv, listens, traffic, duck):
    """The AUX input's level at a station, in dB, or None when the station
    does not hear it (2.8).  ``aux`` and ``auxv`` are its ``AUDhAUX`` and
    ``AUDhAUXV``; ``listens`` the receivers it hears (``"COM1"`` ...);
    ``traffic`` the COMs carrying audio now; ``duck`` is ``AUDAUXDUCK``.

    AUX ducks only under traffic on a COM the station listens to, by
    ``duck`` dB: never a mute.  Intercom speech does not duck it (Bill,
    2026-12-13), and nor does a receiver that is not a COM.  How fast the
    duck comes and goes is the mixer's (ICOM1)."""
    if not aux:
        return None
    if any(c in listens and c in traffic for c in DUCK_COMS):
        return auxv - duck
    return auxv


def preset(mode, s):
    """(intercom group, radios on) of station ``s`` under ``mode`` (2.4)."""
    if mode == ALL:
        return GROUP_A, True
    if mode == CREW_MODE:
        return (GROUP_A, True) if s in CREW else (GROUP_B, False)
    return (GROUP_A, True) if s == PILOT else (GROUP_B, False)


def preset_receivers(mode, s):
    """The six receiver listens a ``mode`` press gives station ``s`` (2.4).
    Radios on is the default set: COM1 and COM2 on, the rest as at first
    boot (6.1).  Radios off is every receiver off."""
    if not preset(mode, s)[1]:
        return {r: False for r in RECEIVERS}
    first = default_station(s)
    out = {r: first[r] for r in RECEIVERS}
    out["COM1"] = out["COM2"] = True
    return out


def _mic_com(st):
    """The receiver a station's mic select keys, "COM1" or "COM2", or None."""
    return "COM%d" % st["MIC"] if st["MIC"] in (1, 2) else None


def _int(arg, what, cause):
    try:
        return int(arg)
    except (TypeError, ValueError):
        raise Refused(cause, "%s %r is not a whole number" % (what, arg))


def _switch(arg, verb):
    a = arg.upper()
    if a not in ("ON", "OFF"):
        raise Refused((verb, "switch"), "%s takes ON or OFF, not %r" % (verb, arg))
    return a == "ON"


class Panel:
    """The panel for ``stations`` headset stations.  ``ranges`` overrides
    ``RANGES`` per level ("VOL", "ALRTV", "SQL", "AUXV")."""

    def __init__(self, stations, ranges=None):
        if not 1 <= stations <= MAX_STATIONS:
            raise ValueError("%d headset stations: 1 to %d" % (stations, MAX_STATIONS))
        self.h = stations
        self.ranges = dict(RANGES)
        self.ranges.update(ranges or {})
        self.mode = ALL
        self.sql = 3
        self.seq = 0
        self.stations = {s: default_station(s) for s in range(1, stations + 1)}

    # ---- what the bus shows ---------------------------------------------
    def group(self, s):
        """AUDhGRP: no group while isolated, else the mode's group."""
        if self.stations[s]["ISO"]:
            return GROUP_NONE
        return preset(self.mode, s)[0]

    def state(self):
        """(station or None, suffix, value) for every state key but AUDSEQ
        and AUDPATH, stations first, in key order."""
        out = []
        for s in range(1, self.h + 1):
            st = self.stations[s]
            for name in STATION_FIELDS:
                out.append((s, name, st[name]))
            out.append((s, "GRP", self.group(s)))
        out.append((None, "MODE", self.mode))
        out.append((None, "SQL", self.sql))
        return out

    def effective(self, s, source):
        """What station ``s`` hears from receiver ``source`` (2.5): the
        receiver's key alone."""
        return bool(self.stations[s][source])

    # ---- requests ---------------------------------------------------------
    def apply(self, line):
        """Apply one ``AUDCMD`` line.  Returns True when the state changed,
        False for a request that changes nothing; raises Refused for a
        request refused, and the state is then as it was."""
        _seq, verb, args = parse(line)
        if verb not in VERBS:
            raise Refused(("verb", verb), "unknown verb %r" % str(line).split()[1])
        handler = getattr(self, "_v_" + verb)
        before = (self.mode, self.sql, copy.deepcopy(self.stations))
        try:
            handler(verb, args)
            self._check_invariants()
        except Refused:
            self.mode, self.sql, self.stations = before
            raise
        return before != (self.mode, self.sql, self.stations)

    def _args(self, verb, args, n):
        if len(args) != n:
            raise Refused((verb, "args"), "%s takes %d argument%s, not %d" % (
                verb, n, "" if n == 1 else "s", len(args)))

    def _station(self, verb, arg):
        s = _int(arg, "station", (verb, "station"))
        if not 1 <= s <= self.h:
            raise Refused((verb, "station"), "station %d is not 1 to %d" % (s, self.h))
        return s

    def _level(self, verb, field, value):
        lo, hi = self.ranges[field]
        if not lo <= value <= hi:
            raise Refused((verb, "range"), "%s %d is outside %d to %d (I5)" % (
                verb, value, lo, hi))
        return value

    def _step(self, field, value, step):
        lo, hi = self.ranges[field]
        return max(lo, min(hi, value + step))

    def _v_MODE(self, verb, args):
        self._args(verb, args, 1)
        mode = MODES.get(args[0].upper())
        if mode is None:
            raise Refused((verb, "mode"), "MODE takes ALL, CREW or ISO, not %r" % args[0])
        self.mode = mode
        for s, st in self.stations.items():
            st["ISO"] = False
            st.update(preset_receivers(mode, s))

    def _v_MIC(self, verb, args):
        self._args(verb, args, 2)
        s = self._station(verb, args[0])
        com = _int(args[1], "mic select", (verb, "select"))
        if com not in (0, 1, 2):
            raise Refused((verb, "select"), "MIC takes 0, 1 or 2, not %d" % com)
        if s not in CREW and com != 0:
            raise Refused((verb, "I3"), "station %d is a passenger: it has no mic select (I3)" % s)
        st = self.stations[s]
        st["MIC"] = com
        if com:
            # The COM the mic now keys is heard at the station (2.3).
            st["COM%d" % com] = True

    def _v_LISTEN(self, verb, args):
        self._args(verb, args, 3)
        s = self._station(verb, args[0])
        source = args[1].upper()
        if source not in LISTEN_SOURCES:
            raise Refused((verb, "source"), "LISTEN source %r is not one of %s" % (
                args[1], ", ".join(LISTEN_SOURCES)))
        on = _switch(args[2], verb)
        if source == "ALRT" and s in CREW and not on:
            raise Refused((verb, "I2"), "the crew always hear the alerts (I2)")
        if s == PILOT and not on and source == _mic_com(self.stations[s]):
            raise Refused((verb, "I1"), "the pilot always hears the COM their mic selects (I1)")
        self.stations[s][source] = on

    def _v_ISO(self, verb, args):
        self._args(verb, args, 2)
        s = self._station(verb, args[0])
        self.stations[s]["ISO"] = _switch(args[1], verb)

    def _set_level(self, verb, args, field, step):
        self._args(verb, args, 2)
        s = self._station(verb, args[0])
        n = _int(args[1], "level", (verb, "level"))
        st = self.stations[s]
        st[field] = self._step(field, st[field], n) if step else self._level(verb, field, n)

    def _v_VOL(self, verb, args):
        self._set_level(verb, args, "VOL", False)

    def _v_VOLSTEP(self, verb, args):
        self._set_level(verb, args, "VOL", True)

    def _v_ALRTV(self, verb, args):
        self._set_level(verb, args, "ALRTV", False)

    def _v_ALRTSTEP(self, verb, args):
        self._set_level(verb, args, "ALRTV", True)

    def _v_AUX(self, verb, args):
        self._args(verb, args, 2)
        s = self._station(verb, args[0])
        self.stations[s]["AUX"] = _switch(args[1], verb)

    def _v_AUXV(self, verb, args):
        self._set_level(verb, args, "AUXV", False)

    def _v_AUXSTEP(self, verb, args):
        self._set_level(verb, args, "AUXV", True)

    def _v_SQL(self, verb, args):
        self._args(verb, args, 1)
        self.sql = self._level(verb, "SQL", _int(args[0], "squelch", (verb, "level")))

    def _v_SQLSTEP(self, verb, args):
        self._args(verb, args, 1)
        self.sql = self._step("SQL", self.sql, _int(args[0], "squelch step", (verb, "level")))

    def _check_invariants(self):
        """I1 to I3 and I5 on the state a request leaves.  The verbs refuse
        each case first; this is the net under them."""
        broken = self.broken()
        if broken:
            raise Refused(("invariant", broken[0]), "the request would break %s" % broken[0])

    def broken(self):
        """The invariants the state breaks now, by name."""
        out = []
        pilot = self.stations[PILOT]
        if _mic_com(pilot) and not pilot[_mic_com(pilot)]:
            out.append("I1")
        if any(not self.stations[s]["ALRT"] for s in CREW if s <= self.h):
            out.append("I2")
        if any(st["MIC"] != 0 for s, st in self.stations.items() if s not in CREW):
            out.append("I3")
        for field in LEVEL_FIELDS:
            lo, hi = self.ranges[field]
            if any(not lo <= st[field] <= hi for st in self.stations.values()):
                out.append("I5")
                break
        lo, hi = self.ranges["SQL"]
        if not lo <= self.sql <= hi and "I5" not in out:
            out.append("I5")
        return out

    # ---- persistence ------------------------------------------------------
    def saved(self):
        """The state file's content (6.1)."""
        return {
            "version": 1,
            "seq": self.seq,
            "mode": self.mode,
            "sql": self.sql,
            "stations": {str(s): dict(st) for s, st in self.stations.items()},
        }

    def restore(self, saved):
        """Take ``saved`` (``saved()``'s shape, or None for no file), then
        apply I1 to I5 and the defaults of 6.1.  Returns the notes the
        plugin logs: each place the restored state differs from the file.
        The caller moves ``seq`` on."""
        notes = []
        saved = saved if isinstance(saved, dict) else {}
        mode = saved.get("mode", ALL)
        if mode in (ISO, CREW_MODE, ALL) and not isinstance(mode, bool):
            self.mode = mode
        elif "mode" in saved:
            notes.append("mode %r is not 1 to 3: ALL" % (mode,))
        if "sql" in saved:
            self.sql = self._restored_level("SQL", saved["sql"], 3, "squelch", notes)
        seq = saved.get("seq", 0)
        self.seq = seq if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0 else 0
        stations = saved.get("stations")
        stations = stations if isinstance(stations, dict) else {}
        for key in sorted(stations):
            try:
                n = int(key)
            except ValueError:
                n = 0
            if not 1 <= n <= self.h:
                notes.append("station %s is above the %d stations configured: dropped" % (key, self.h))
        for s in range(1, self.h + 1):
            st = default_station(s)
            got = stations.get(str(s))
            if not isinstance(got, dict):
                if saved:
                    notes.append("station %d has no saved state: defaults" % s)
                self.stations[s] = st
                continue
            if got.get("RX") is False:
                # AUD0d retired the radio listen over the receivers: the
                # receivers now say what the seat hears, alone.
                notes.append("station %d radio listen off is retired: its receivers now apply" % s)
            if "AUX" not in got and "AUXV" not in got:
                # A file from before AUD0e: the seat starts with AUX off.
                notes.append("station %d has no AUX setting: AUX off" % s)
                got = dict(got, AUX=st["AUX"], AUXV=st["AUXV"])
            for name in BOOL_FIELDS:
                v = got.get(name)
                if isinstance(v, bool):
                    st[name] = v
                else:
                    notes.append("station %d %s %r is not true or false: default" % (s, name, v))
            mic = got.get("MIC")
            if mic in (0, 1, 2) and not isinstance(mic, bool):
                st["MIC"] = mic
            else:
                notes.append("station %d MIC %r is not 0 to 2: default" % (s, mic))
            st["VOL"] = self._restored_level("VOL", got.get("VOL"), st["VOL"],
                                             "station %d volume" % s, notes)
            st["ALRTV"] = self._restored_level("ALRTV", got.get("ALRTV"), st["ALRTV"],
                                               "station %d alert level" % s, notes)
            st["AUXV"] = self._restored_level("AUXV", got.get("AUXV"), st["AUXV"],
                                              "station %d AUX level" % s, notes)
            self.stations[s] = st
        # The invariants, every restore.
        pilot = self.stations[PILOT]
        if _mic_com(pilot) and not pilot[_mic_com(pilot)]:
            pilot[_mic_com(pilot)] = True
            notes.append("station 1 listen %s on: the pilot's mic selects it (I1)" % _mic_com(pilot))
        for s in CREW:
            if s <= self.h:
                st = self.stations[s]
                if not st["ALRT"]:
                    st["ALRT"] = True
                    notes.append("station %d alerts on (I2)" % s)
                if st["VOL"] < CREW_VOL_FLOOR:
                    notes.append("station %d volume %d dB raised to %d dB (I4)" % (
                        s, st["VOL"], CREW_VOL_FLOOR))
                    st["VOL"] = CREW_VOL_FLOOR
        for s, st in self.stations.items():
            if s not in CREW and st["MIC"] != 0:
                st["MIC"] = 0
                notes.append("station %d mic select none: a passenger (I3)" % s)
        return notes

    def _restored_level(self, field, value, default, what, notes):
        if isinstance(value, bool) or not isinstance(value, int):
            notes.append("%s %r is not a whole number of dB: default" % (what, value))
            return default
        lo, hi = self.ranges[field]
        if not lo <= value <= hi:
            held = max(lo, min(hi, value))
            notes.append("%s %d is outside %d to %d: %d (I5)" % (what, value, lo, hi, held))
            return held
        return value
