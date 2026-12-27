#  Copyright (c) 2026 MakerPlane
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

"""One Tessera page from a YAML file: what each key shows, what a press writes,
and what the knob turns while the page shows.

Every key is drawn as a gauge tile with an empty ring: its centre text is the
FIX value (or fixed text) and its label sits underneath.  A key with an `icon`
is drawn as that icon instead, and never changes.  The firmware updates
a tile's label, colour and gauge text in place, but rebuilds the whole grid
when anything else changes, which drops a press that is waiting for feedback
(deck_model.c same_structure, ui.cpp build_keys).  So a refresh only ever
changes those fields: a bad value changes the text and colour, never the
tile's shape.

A key with a `mode` is an autopilot mode key (TESS5): its press is a request
and its look is the state the autopilot reports (autopilot.py).

A `press: {command: KEY, verb: VERB}` writes one command to a command
channel encoded as FPLCMD is, "<seq> VERB" (TESS6: a COM radio's COMCMDd).

A key with `blank_if_empty` shows an empty, bad value blank, never as dashes:
the source reporting nothing, as NAVnID while no station is received (NAVR2).

A key with `grey` draws one value of its `show` grey while another key holds
a value: the map page's ND key shows ARC grey under N UP, where the map draws
an ARC setting as the centred rose (NDNUP1).

A press with `from` is a lamp key (AUD2, the audio page): it lights from
the bus, and `{command: KEY, turn_on: VERB, turn_off: VERB, from: STATE}`
sends the verb that sets the state the key does not show, an absolute target, never
a toggle, so two heads pressing at once agree.  `{command: KEY, step:
{VALUE: VERB, ...}, from: STATE}` is a step key: it shows STATE's value by
its `enum` name and sends the verb for the value it shows, the next in a
cycle, never the next after the last press.  A page with `stations`
shows one station at a time, and `{s}` in a key name or verb is that
station; a page with `views` shows the keys of one view at a time.  Both
are the head's own choice, kept by the plugin, and never written.
"""

import re

import yaml

from . import autopilot, protocol

_KEY_FIELDS = {
    "id",
    "label",
    "show",
    "format",
    "enum",
    "text",
    "press",
    "color",
    "confirm",
    "icon",
    "mode",
    "view",
    "station",
    "only",
    "fixed",
    "caution",
    "blank_if_empty",
    "grey",
    "entry",
    "annunciate",
    "ring",
    "words",
}
# A lamp key's look comes from its state, so it takes no label, value or icon.
_LAMP_FIELDS = {"id", "text", "press", "confirm", "view", "only", "fixed", "words"}
# A step key's look is its label and the value it shows, named by enum.
_STEP_FIELDS = {"id", "label", "enum", "press", "view", "fixed", "color"}
# A station key's look is the station's number and name.
_STATION_FIELDS = {"id", "text", "station", "view"}

# A mode key's look, per autopilot.lamp state: (label, centre colour, ring
# percent).  The firmware draws the ring's fill in the centre colour, and
# changes the label, the colour and the ring in place (ui.cpp refresh_keys),
# so a lamp never rebuilds the grid.  The label says the state in words, so
# the key reads without its colour.  ACTIVE and ARMED are pyEfis's
# autopilot_panel colours, a solid green and a white indicator.
MODE_LOOKS = {
    autopilot.ACTIVE: ("ACTIVE", "#00FF00", 100),
    autopilot.ARMED: ("ARMED", "#FFFFFF", 100),
    autopilot.OFF: ("OFF", "#FFFFFF", 0),
    autopilot.UNAVAILABLE: ("UNAVAILABLE", "#6E7681", 0),
    autopilot.NO_DATA: ("NO DATA", "#6E7681", 0),
}
# LVL keeps a colour of its own while it is off, so a pilot finds it without
# reading (brief 5.4); pyEfis paints its face #1F5FBF, too dark for text.
LVL_OFF_COLOR = "#4D8DFF"
# The fields a mode key takes: the rest come from the mode.
_MODE_FIELDS = {"id", "mode"}

# The names the firmware draws as a symbol (ui.cpp fallback_icon, the same in
# 0.9.0 and 1.2.12).  It draws any other name as a tick, so a typo is refused
# here rather than shown.
ICONS = frozenset(
    {
        "ok",
        "close",
        "settings",
        "home",
        "folder",
        "download",
        "refresh",
        "play",
        "pause",
        "stop",
        "plus",
        "minus",
        "loop",
        "list",
        "upload",
        "bolt",
        "bell",
        "wifi",
        "trash",
        "edit",
    }
)

# A command channel's seq is an int (FPLCMD's ack is int32); past the top
# it starts again at 1.
COMMAND_SEQ_MAX = 2147483647

VALUE_COLOR = "#FFFFFF"
OLD_COLOR = "#FFB000"  # a stale value: still shown, in amber
BAD_COLOR = "#FF3030"  # bad or failed: dashes, in red
BAD_TEXT = "----"

# A lamp key's look, per state: (label, centre colour, ring percent), as
# MODE_LOOKS: the centre names the function, the label says its state in
# words.  ON is the autopilot page's active green.
LAMP_ON, LAMP_OFF, LAMP_NO_DATA = "ON", "OFF", "NO DATA"
LAMP_LOOKS = {
    LAMP_ON: ("ON", "#00FF00", 100),
    LAMP_OFF: ("OFF", "#FFFFFF", 0),
    LAMP_NO_DATA: ("NO DATA", "#6E7681", 0),
}
GREY = "#6E7681"
# A lit ring draws over a centre wider than its inside, about 88 px.  The
# firmware sizes the centre by its length (ui.cpp gauge_font: up to 4
# characters 28 px, 5 at 24, more at 20).  7 characters overrun the ring
# ("TX COM1" drew as "X COM1"), 6 fit ("RADIOS"), and 4 or 5 wide capitals
# at 28 or 24 px overrun it too ("CREW", "COM 1"), so a lamp centre of 4 or
# 5 characters is sent with a space each side, which the firmware draws at
# 20 px, still centred.
LAMP_TEXT_MAX = 6
# A `caution` value is drawn amber.  Its ring stays empty: a lit ring draws
# over a centre of 6 or more characters (ANALOG, UNKNOWN), see LAMP_TEXT_MAX.
# A caution key never shows a stale value in amber, because one with no good
# value is a caution too: its centre says NO DATA.
CAUTION_COLOR = OLD_COLOR
CAUTION_NO_DATA = "NO DATA"

# A code entry (XPDR2, doc/transponder_control_spec.md 5.2).  The digits
# entered and the code sent show in the edit colour, pyEfis com_radio's
# standby colour, the knob's target while it tunes (instruments/radio
# standby_color).  A code is four octal digits.
EDIT_COLOR = "#00FFFF"
ENTRY_DIGITS = 4
# s without an edit that drop the digits entered: a head setting, not an FAA
# figure (no source gives one).
ENTRY_DROP_S = 10.0
# s the code sent shows before the report: the transponder adapter's settle
# time (doc/transponder_keys.md), so a refused code shows the old one again.
SETTLE_S = 2.0
# `format: heading` shows a heading, course or bearing as pyEfis does
# (pyefis.common.heading, BRF6): the nearest degree, three digits, and north
# reads 360 (Bill, 2026-12-25), so the head and the glass show one number.
HEADING_FORMAT = "heading"


def heading_digits(deg):
    """``deg`` as three digits, 001 to 360: 0.2 and 359.6 read "360"."""
    return "%03d" % (int(round(float(deg))) % 360 or 360)


# The labels of the entry key while digits are entered, and while the code
# sent waits for the report.
ENTRY_LABEL, SENT_LABEL = "ENTER CODE", "CODE SENT"

# A verb is words of capitals, digits and signs, one space apart; `{s}`
# stands for the station a station page shows.
_VERB = re.compile(r"^(?:[A-Z0-9+-]+|\{s\})(?: (?:[A-Z0-9+-]+|\{s\}))*$")
STATION = "{s}"


class PageError(ValueError):
    """The page file is not a page this plugin can show."""


class State:
    """What one head shows of a page: its view and its station, and a code
    entry's digits and the code it sent.  The head's own, kept by the plugin
    and never written to the bus."""

    __slots__ = ("view", "station", "entry", "entry_at", "sent", "sent_at")

    def __init__(self, view=None, station=1):
        self.view = view
        self.station = station
        self.drop_entry()

    def drop_entry(self):
        """Forget the digits entered and the code sent: the report shows."""
        self.entry, self.entry_at = "", None
        self.sent, self.sent_at = None, None

    def copy(self):
        state = State(self.view, self.station)
        state.entry, state.entry_at = self.entry, self.entry_at
        state.sent, state.sent_at = self.sent, self.sent_at
        return state

    def __eq__(self, other):
        return isinstance(other, State) and (self.view, self.station) == (
            other.view,
            other.station,
        )

    def __repr__(self):
        return "State(view={!r}, station={!r})".format(self.view, self.station)


class Shown:
    """What a pushed page showed: the state it was drawn for, each lamp
    key's state as drawn (None where a press cannot act), and whether the
    page's health key was good.  A press acts on what the panel shows, not
    on what the bus says now."""

    __slots__ = ("state", "lamps", "healthy")

    def __init__(self, state, lamps, healthy):
        self.state = state
        self.lamps = lamps
        self.healthy = healthy


def _lamp_centre(text):
    """A lamp key's centre as sent: 4 or 5 characters padded with a space
    each side, so the firmware draws them at 20 px (LAMP_TEXT_MAX)."""
    return " {} ".format(text) if len(text) in (4, 5) else text


def substitute(name, station):
    """`name` with the station a station page shows in place of `{s}`."""
    return name.replace(STATION, str(station)) if isinstance(name, str) else name


class Key:
    def __init__(self, entry):
        unknown = set(entry) - _KEY_FIELDS
        if unknown:
            raise PageError(
                "key {}: unknown field(s) {}".format(entry.get("id"), sorted(unknown))
            )
        self.id = entry.get("id")
        if type(self.id) is not int or not 1 <= self.id <= protocol.MAX_KEYS:
            raise PageError(
                "key id {!r}: must be 1 to {}".format(self.id, protocol.MAX_KEYS)
            )
        self.view = entry.get("view")
        if self.view is not None and (not isinstance(self.view, str) or not self.view):
            raise PageError("key {}: view names one view".format(self.id))
        self.lamp = self.station_names = self.only = self.fixed = None
        self.words = None
        self.step = None
        self.caution = None
        self.blank_if_empty = False
        self.grey = None
        self.entry = False
        self.annunciate = None
        self.ring = None
        self.mode = _mode(self.id, entry)
        if self.mode:
            self.label, self.show, self.press, self.icon = self.mode, None, None, None
            self.enum, self.confirm = None, False
            return
        self.confirm = bool(entry.get("confirm", False))
        self.show = entry.get("show")
        self.format = entry.get("format", "{}")
        self.enum = None
        self.icon = None
        self.color = entry.get("color", VALUE_COLOR)
        if "station" in entry:
            self._station_key(entry)
            return
        self.press = _press(self.id, entry.get("press"))
        if self.press and self.press[0] == "step":
            self._step_key(entry)
            return
        if isinstance(entry.get("press"), dict) and "from" in entry["press"]:
            self._lamp_key(entry)
            return
        for field in ("only", "fixed"):
            if field in entry:
                raise PageError(
                    "key {}: {} is for a lamp key (a press with from)".format(
                        self.id, field
                    )
                )
        self.label = entry.get("label")
        if not isinstance(self.label, str) or not self.label:
            raise PageError("key {}: needs a label".format(self.id))
        if len(self.label) > protocol.LABEL_MAX:
            raise PageError(
                "key {}: label over {} characters".format(self.id, protocol.LABEL_MAX)
            )
        self.text = str(entry.get("text", ""))
        if self.show is not None and "text" in entry:
            raise PageError("key {}: show and text are exclusive".format(self.id))
        self.enum = _enum(self.id, entry)
        self.icon = _icon(self.id, entry)
        self.caution = _caution(self.id, entry)
        self.blank_if_empty = _blank_if_empty(self.id, entry)
        self.grey = _grey(self.id, entry, self.enum)
        self.entry = _entry_key(self.id, entry)
        self.annunciate = _annunciate(self.id, entry)
        self.ring = _ring(self.id, entry)
        # Passed to the panel as given: the panel, not this plugin, is the
        # judge of a colour (an INVALID answer is handled like any other).

    def _lamp_key(self, entry):
        """A press with `from`: the key lights from the bus.  Its centre is
        `text`, what it switches; its label is the state, in words."""
        extra = set(entry) - _LAMP_FIELDS
        if extra:
            raise PageError(
                "key {}: a lamp key takes no {}: its look is its state".format(
                    self.id, sorted(extra)
                )
            )
        self.text = entry.get("text")
        if (
            not isinstance(self.text, str)
            or not self.text
            or len(substitute(self.text, 8)) > LAMP_TEXT_MAX
        ):
            raise PageError(
                "key {}: a lamp key needs a text of 1 to {} characters".format(
                    self.id, LAMP_TEXT_MAX
                )
            )
        press = entry["press"]
        self.lamp = (press["from"], press.get("value"))
        self.label = self.text
        self.only = _stations(self.id, entry, "only")
        self.fixed = _stations(self.id, entry, "fixed")
        # `words: [ACTIVE, MODE]`: the labels lit and unlit in place of ON
        # and OFF, for a lamp whose centre is itself a state (the
        # transponder's OFF key reads "OFF ACTIVE", not "OFF ON").
        self.words = entry.get("words")
        if self.words is not None and (
            not isinstance(self.words, list)
            or len(self.words) != 2
            or not all(
                isinstance(w, str) and 0 < len(w) <= protocol.LABEL_MAX
                for w in self.words
            )
        ):
            raise PageError("key {}: words is [LIT, UNLIT]".format(self.id))

    def _step_key(self, entry):
        """A press with `step`: the key shows the value of `from` by its
        `enum` name, under its label, and a press sends that value's verb."""
        extra = set(entry) - _STEP_FIELDS
        if extra:
            raise PageError(
                "key {}: a step key takes no {}".format(self.id, sorted(extra))
            )
        self.label = entry.get("label")
        if not isinstance(self.label, str) or not 0 < len(self.label) <= LAMP_TEXT_MAX:
            raise PageError(
                "key {}: a step key needs a label of 1 to {} characters".format(
                    self.id, LAMP_TEXT_MAX
                )
            )
        self.show = entry["press"]["from"]
        self.enum = _enum(self.id, dict(entry, show=self.show))
        self.step = self.press[2]
        if self.enum is None or set(self.enum) != set(self.step) or not all(
            0 < len(t) <= LAMP_TEXT_MAX for t in self.enum.values()
        ):
            raise PageError(
                "key {}: a step key's enum names each value it steps from, in 1 "
                "to {} characters".format(self.id, LAMP_TEXT_MAX)
            )
        self.text = ""
        # `fixed`: the stations where the key shows the value under the
        # fixed label and takes no press (the audio page's MODE away from
        # the crew's seats).
        self.fixed = _stations(self.id, entry, "fixed")

    def _station_key(self, entry):
        """`station: {1: PILOT, 2: COPILOT, other: PASSENGER}`: the key shows
        the station the page shows, and a press moves to the next one."""
        extra = set(entry) - _STATION_FIELDS
        if extra:
            raise PageError(
                "key {}: a station key takes no {}".format(self.id, sorted(extra))
            )
        names = entry["station"]
        if (
            not isinstance(names, dict)
            or not isinstance(names.get("other"), str)
            or not all(
                (type(n) is int or n == "other")
                and isinstance(t, str)
                and 0 < len(t) <= protocol.LABEL_MAX
                for n, t in names.items()
            )
        ):
            raise PageError(
                "key {}: station maps station numbers, and other, to names".format(
                    self.id
                )
            )
        self.station_names = dict(names)
        self.text = str(entry.get("text", STATION))
        self.label = names["other"]
        self.press = None

    def uses_station(self):
        """Whether the key shows or writes something per station."""
        if self.station_names or self.only or self.fixed:
            return True
        names = [self.show, getattr(self, "text", None)]
        if self.grey:
            names.append(self.grey[1])
        if self.lamp:
            names.append(self.lamp[0])
        if self.press:
            names.append(self.press[1])
            value = self.press[2]
            if isinstance(value, dict):
                value = tuple(value.values())
            names.extend(value if isinstance(value, tuple) else [value])
        return any(isinstance(n, str) and STATION in n for n in names)

    def keys(self, stations=(1,)):
        """Every FIX key this page key names, at each of `stations`."""
        if self.mode:
            return list(autopilot.STATE_KEYS) + [autopilot.CMD_KEY]
        return sorted(set(self.shown_keys(stations)) | set(self.written_keys(stations)))

    def shown_keys(self, stations=(1,)):
        """The FIX keys whose change redraws this key."""
        if self.mode:
            return list(autopilot.STATE_KEYS)
        named = [
            k
            for k in (
                self.show,
                self.lamp and self.lamp[0],
                self.annunciate and self.annunciate[0],
                self.ring,
            )
            if k
        ]
        if self.grey:
            named.append(self.grey[1])
        return sorted({substitute(k, s) for k in named for s in stations})

    def written_keys(self, stations=(1,)):
        if self.mode:
            return [autopilot.CMD_KEY]
        if not self.press or self.press[1] is None:
            return []
        return sorted({substitute(self.press[1], s) for s in stations})

    def lamp_state(self, read, station, healthy=True):
        """ON, OFF or NO DATA: the lamp key's state on the bus at `station`."""
        if not healthy:
            return LAMP_NO_DATA
        key, lit = self.lamp
        value, _annunciate, old, bad, fail = read(substitute(key, station))[:5]
        if old or bad or fail:
            return LAMP_NO_DATA
        if lit is None:
            return LAMP_ON if value else LAMP_OFF
        try:
            return LAMP_ON if int(round(float(value))) == lit else LAMP_OFF
        except (ValueError, TypeError, OverflowError):
            return LAMP_NO_DATA

    def stepped(self, read, station, healthy=True):
        """The value a step key shows, or None when it is not known or has
        no step."""
        if not healthy:
            return None
        value, _annunciate, old, bad, fail = read(substitute(self.show, station))[:5]
        if old or bad or fail:
            return None
        try:
            value = int(round(float(value)))
        except (ValueError, TypeError, OverflowError):
            return None
        return value if value in self.step else None

    def pressable(self, read, station, healthy=True):
        """The lamp state a press acts on, or None where a press cannot act:
        the station is outside `only`, inside `fixed`, or the state is not
        known.  A step key's is the value it shows."""
        if self.fixed and station in self.fixed[0]:
            return None
        if self.step:
            return self.stepped(read, station, healthy)
        if self.only and station not in self.only[0]:
            return None
        state = self.lamp_state(read, station, healthy)
        return None if state == LAMP_NO_DATA else state

    def tile(self, read, reading=None, state=None, healthy=True):
        """The key's layout entry, the shown value read through `read`.  A
        mode key reads `reading`, the page's one autopilot.Reading.  `state`
        is the head's view and station; `healthy` is False when the page's
        health key is not good."""
        station = state.station if state else 1
        if self.mode:
            return self._mode_tile(reading or autopilot.Reading(read))
        if self.station_names:
            return {
                "id": self.id,
                "label": self.station_names.get(station, self.station_names["other"]),
                "color": VALUE_COLOR,
                "gauge": {
                    "p": 0,
                    "t": substitute(self.text, station)[: protocol.GAUGE_TEXT_MAX],
                },
            }
        if self.lamp:
            return self._lamp_tile(read, station, healthy)
        if self.step:
            return self._step_tile(read, station, healthy)
        if self.icon:
            return {
                "id": self.id,
                "label": self.label,
                "color": self.color,
                "icon": self.icon,
            }
        text, color, ring = substitute(self.text, station), self.color, 0
        label = self.label
        entered = self._entered(read, state) if self.entry and state else None
        if entered:
            text, color, label = entered
        elif self.show:
            value, _annunciate, old, bad, fail = read(substitute(self.show, station))[:5]
            if self.caution is not None:
                text, color, ring = self._caution_look(value, old or bad or fail)
            elif self.blank_if_empty and value == "" and not fail:
                # The source reports nothing (NAVnID while no station is
                # received), which is not a failure: a blank centre.
                text = ""
                if old or not healthy:
                    color = OLD_COLOR
            elif bad or fail:
                text, color = BAD_TEXT, BAD_COLOR
            else:
                text = self._text(value)
                if old or not healthy:
                    color = OLD_COLOR
                elif self._greyed(read, value, station):
                    color = GREY
                elif self.annunciate:
                    color, label = self._annunciated(read, color, label)
            if self.ring:
                ring = self._ring_lit(read)
                text = _lamp_centre(text)
        tile = {
            "id": self.id,
            "label": label,
            "color": color,
            "gauge": {"p": ring, "t": text[: protocol.GAUGE_TEXT_MAX]},
        }
        if self.confirm:
            tile["cf"] = 1
        if self.press and self.press[0] == "entry":
            # The firmware reports a long press only on a key marked `hold`,
            # and draws a small ring in its corner to say so (ui.cpp
            # build_keys); unmarked, a long press is a plain press.
            tile["hold"] = True
        return tile

    def _greyed(self, read, value, station):
        """Whether `grey` greys the value shown: it is the greyed value and
        the other key holds its value, good.  An unknown other key greys
        nothing, so the key looks as it did before the field."""
        if not self.grey:
            return False
        greyed, key, held = self.grey
        other, _annunciate, old, bad, fail = read(substitute(key, station))[:5]
        if old or bad or fail:
            return False
        try:
            return int(round(float(value))) == greyed and int(
                round(float(other))
            ) == held
        except (ValueError, TypeError, OverflowError):
            return False

    def _entered(self, read, state):
        """(text, colour, label) of an entry key while the head holds a code
        of its own: the digits entered, or the code sent until the report
        matches it.  None when the report shows."""
        if state.entry:
            return (
                state.entry.ljust(ENTRY_DIGITS, "-"),
                EDIT_COLOR,
                ENTRY_LABEL,
            )
        if state.sent is not None and not reported(read, self.show, state.sent):
            return state.sent, EDIT_COLOR, SENT_LABEL
        return None

    def _annunciated(self, read, color, label):
        """(colour, label) of a good value under `annunciate`: the warning
        or caution colour with the word for the value the key `from` holds.
        An old, bad or failed `from` is the stale look, never no annunciation
        (doc/transponder_keys.md, Flags)."""
        key, warning, caution = self.annunciate
        value, _annunciate, old, bad, fail = read(key)[:5]
        if old or bad or fail:
            return OLD_COLOR, label
        try:
            value = int(round(float(value)))
        except (ValueError, TypeError, OverflowError):
            return OLD_COLOR, label
        if value in warning:
            return BAD_COLOR, warning[value]
        if value in caution:
            return CAUTION_COLOR, caution[value]
        return color, label

    def _ring_lit(self, read):
        """100 while the bool key `ring` names is true and good, else 0."""
        value, _annunciate, old, bad, fail = read(self.ring)[:5]
        return 100 if value and not (old or bad or fail) else 0

    def _caution_look(self, value, unknown):
        if unknown:
            return CAUTION_NO_DATA, CAUTION_COLOR, 0
        try:
            caution = int(round(float(value))) in self.caution
        except (ValueError, TypeError, OverflowError):
            return CAUTION_NO_DATA, CAUTION_COLOR, 0
        if caution:
            return self._text(value), CAUTION_COLOR, 0
        return self._text(value), self.color, 0

    def _lamp_tile(self, read, station, healthy):
        if self.only and station not in self.only[0]:
            label, color, ring = self.only[1], GREY, 0
        else:
            state = self.lamp_state(read, station, healthy)
            label, color, ring = LAMP_LOOKS[state]
            if self.words and state != LAMP_NO_DATA:
                label = self.words[0 if state == LAMP_ON else 1]
            if state == LAMP_ON and self.fixed and station in self.fixed[0]:
                label = self.fixed[1]
        tile = {
            "id": self.id,
            "label": label,
            "color": color,
            "gauge": {"p": ring, "t": _lamp_centre(substitute(self.text, station))},
        }
        if self.confirm:
            tile["cf"] = 1
        return tile

    def _step_tile(self, read, station, healthy):
        # Known: the value by name, its label the key's.  Not known: the
        # label in the centre and NO DATA under it, as a lamp key.
        value = self.stepped(read, station, healthy)
        if value is None:
            label, color, text = LAMP_LOOKS[LAMP_NO_DATA][0], GREY, self.label
        else:
            label, color, text = self.label, self.color, self.enum[value]
            if self.fixed and station in self.fixed[0]:
                label = self.fixed[1]
        return {
            "id": self.id,
            "label": label,
            "color": color,
            "gauge": {"p": 0, "t": _lamp_centre(text)},
        }

    def _mode_tile(self, reading):
        state = autopilot.lamp(self.mode, reading)
        label, color, ring = MODE_LOOKS[state]
        if self.mode == "LVL" and state == autopilot.OFF:
            color = LVL_OFF_COLOR
        return {
            "id": self.id,
            "label": label,
            "color": color,
            "gauge": {"p": ring, "t": self.mode},
        }

    def _text(self, value):
        if self.enum is not None:
            # A value is named by its nearest whole number, so a float key
            # such as NAVSRC (1.0) finds its name; one with no name falls
            # through to `format`.
            try:
                return self.enum[int(round(float(value)))]
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
        try:
            if self.format == HEADING_FORMAT:
                return heading_digits(value)
            return self.format.format(value)
        except (ValueError, TypeError, OverflowError):
            return str(value)

    def writes(self, read, station=1, shown=None):
        """The (key, value) writes one press makes, in order.  `read` reads
        the database, for the seq of the command on the bus.  `shown` is
        a lamp key's state as the panel shows it (Key.pressable), which picks
        the verb; None is no press."""
        if self.mode:
            return [(autopilot.CMD_KEY, command_line(read, autopilot.CMD_KEY, self.mode))]
        if not self.press or self.press[0] in ("view", "digit", "entry"):
            return []
        kind, key, value = self.press
        key = substitute(key, station)
        if (self.lamp or self.step) and shown is None:
            return []
        if kind == "pulse":
            # A button press as pyEfis and the Knobster write it: True then
            # False, so a pyEfis button bound to the key acts once.
            return [(key, True), (key, False)]
        if kind == "switch":
            # The state the key does not show: a lit key asks off.
            value = value[1] if shown == LAMP_ON else value[0]
            kind = "command"
        if kind == "step":
            # The verb for the value the key shows.
            value = value[shown]
            kind = "command"
        if kind == "command":
            return [(key, command_line(read, key, substitute(value, station)))]
        return [(key, value)]


def _mode(key_id, entry):
    """`mode: HDG`: an autopilot mode key.  Its label, centre text, colour
    and press all come from the mode, so it takes no other field."""
    mode = entry.get("mode")
    if mode is None:
        return None
    if mode == "DISC":
        raise PageError(
            "key {}: the direct disconnect is not a panel key (brief 5.7)".format(
                key_id
            )
        )
    if mode not in autopilot.MODES:
        raise PageError(
            "key {}: mode {!r} is not one of {}".format(
                key_id, mode, list(autopilot.MODES)
            )
        )
    extra = set(entry) - _MODE_FIELDS
    if extra:
        raise PageError(
            "key {}: a mode key takes no {}".format(key_id, sorted(extra))
        )
    return mode


def _enum(key_id, entry):
    """`enum: {0: VLOC1, ...}`: the text for each whole-number value of
    `show`, as pyEfis's annunciator lamps name NAVSRC."""
    enum = entry.get("enum")
    if enum is None:
        return None
    if entry.get("show") is None:
        raise PageError("key {}: enum needs show".format(key_id))
    if not isinstance(enum, dict) or not enum or not all(
        type(v) is int and isinstance(t, str) for v, t in enum.items()
    ):
        raise PageError("key {}: enum maps whole numbers to text".format(key_id))
    return dict(enum)


def _icon(key_id, entry):
    """`icon: settings`: the key shows a symbol instead of a value.  The
    firmware draws a key's icon only when it has no gauge (ui.cpp
    build_keys), so an icon key has no `show` or `text`."""
    icon = entry.get("icon")
    if icon is None:
        return None
    if icon not in ICONS:
        raise PageError(
            "key {}: icon {!r} is not one of {}".format(key_id, icon, sorted(ICONS))
        )
    if "show" in entry or "text" in entry:
        raise PageError("key {}: icon excludes show and text".format(key_id))
    return icon


def command_line(read, key, verb):
    """The command a press writes to channel `key`: "<seq> VERB", seq one
    past the seq of the command on the bus now (none or unreadable: 1)."""
    value = read(key)[0]
    try:
        seq = abs(int(str(value or "").split()[0]))
    except (ValueError, IndexError):
        seq = 0
    return "{} {}".format(seq + 1 if seq < COMMAND_SEQ_MAX else 1, verb)


def _caution(key_id, entry):
    """`caution: [2, 4, 5]`: the whole-number values of `show` that are a
    caution, drawn amber (the audio page's AUDPATH)."""
    caution = entry.get("caution")
    if caution is None:
        return None
    if entry.get("show") is None:
        raise PageError("key {}: caution needs show".format(key_id))
    if not isinstance(caution, list) or not all(type(v) is int for v in caution):
        raise PageError("key {}: caution lists whole numbers".format(key_id))
    return frozenset(caution)


def _blank_if_empty(key_id, entry):
    """`blank_if_empty: true`: the shown key's empty value is the source
    reporting nothing, written bad (NAVnID while no station is received), so
    the key is blank, never dashes.  A failed value is still dashes."""
    blank = entry.get("blank_if_empty", False)
    if type(blank) is not bool:
        raise PageError("key {}: blank_if_empty is true or false".format(key_id))
    if blank and entry.get("show") is None:
        raise PageError("key {}: blank_if_empty needs show".format(key_id))
    return blank


def _grey(key_id, entry, enum):
    """`grey: {value: 1, while: MAPORIENT, is: 1}`: the value of `show`
    (one `enum` names) drawn grey while the key `while` holds `is`.  The
    key still shows the value set, and a press does what it always does."""
    grey = entry.get("grey")
    if grey is None:
        return None
    if enum is None:
        raise PageError("key {}: grey needs show and enum".format(key_id))
    if "caution" in entry:
        raise PageError("key {}: grey and caution are exclusive".format(key_id))
    if (
        not isinstance(grey, dict)
        or set(grey) != {"value", "while", "is"}
        or type(grey["value"]) is not int
        or grey["value"] not in enum
        or not isinstance(grey["while"], str)
        or not grey["while"]
        or type(grey["is"]) is not int
    ):
        raise PageError(
            "key {}: grey is {{value: V, while: KEY, is: N}}, V a value enum "
            "names".format(key_id)
        )
    return (grey["value"], grey["while"], grey["is"])


def _entry_key(key_id, entry):
    """`entry: true`: the key shows the page's code entry while the head
    holds one, and its `show`, the report, otherwise."""
    flag = entry.get("entry", False)
    if type(flag) is not bool:
        raise PageError("key {}: entry is true or false".format(key_id))
    if flag and (entry.get("show") is None or "press" in entry):
        raise PageError("key {}: an entry key shows the report and takes no press".format(key_id))
    return flag


def _annunciate(key_id, entry):
    """`annunciate: {from: XPDRSPECIAL, warning: {1: HIJACK}, caution: {4:
    RESERVED}}`: while `from` holds a value named under warning or caution,
    a good `show` is drawn in that colour with the word as its label."""
    annunciate = entry.get("annunciate")
    if annunciate is None:
        return None
    if entry.get("show") is None or "caution" in entry or "grey" in entry:
        raise PageError(
            "key {}: annunciate needs show, and not caution or grey".format(key_id)
        )

    def words(field):
        named = annunciate.get(field, {})
        if not isinstance(named, dict) or not all(
            type(v) is int and isinstance(w, str) and 0 < len(w) <= protocol.LABEL_MAX
            for v, w in named.items()
        ):
            raise PageError(
                "key {}: annunciate {} maps whole numbers to words".format(key_id, field)
            )
        return dict(named)

    if (
        not isinstance(annunciate, dict)
        or not set(annunciate) <= {"from", "warning", "caution"}
        or not isinstance(annunciate.get("from"), str)
        or not annunciate["from"]
    ):
        raise PageError(
            "key {}: annunciate is {{from: KEY, warning: {{V: WORD}}, caution: "
            "{{V: WORD}}}}".format(key_id)
        )
    warning, caution = words("warning"), words("caution")
    if set(warning) & set(caution):
        raise PageError("key {}: a value is a warning or a caution".format(key_id))
    return (annunciate["from"], warning, caution)


def _ring(key_id, entry):
    """`ring: XPDRREPLY`: the key's ring is lit while that bool key is true
    (the transponder's reply light)."""
    ring = entry.get("ring")
    if ring is None:
        return None
    if not isinstance(ring, str) or not ring or entry.get("show") is None:
        raise PageError("key {}: ring names one bool key, with show".format(key_id))
    return ring


def reported(read, key, code):
    """Whether `key` reports the code `code` (digits), good."""
    value, _annunciate, old, bad, fail = read(key)[:5]
    if old or bad or fail:
        return False
    try:
        return int(round(float(value))) == int(code)
    except (ValueError, TypeError, OverflowError):
        return False


def _stations(key_id, entry, field):
    """`only: {stations: [1, 2], label: CREW ONLY}`: the stations where a
    lamp key applies (elsewhere it is greyed, with the label, and a press does
    nothing).  `fixed: {stations: [1], label: ALWAYS ON}`: the stations where
    its state cannot change (it shows the state, with the label when on, and
    a press does nothing)."""
    value = entry.get(field)
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or set(value) != {"stations", "label"}
        or not isinstance(value["stations"], list)
        or not value["stations"]
        or not all(type(s) is int and s >= 1 for s in value["stations"])
        or not isinstance(value["label"], str)
        or not 0 < len(value["label"]) <= protocol.LABEL_MAX
    ):
        raise PageError(
            "key {}: {} is {{stations: [N, ...], label: TEXT}}".format(key_id, field)
        )
    return (frozenset(value["stations"]), value["label"])


def _verb(value):
    return isinstance(value, str) and bool(_VERB.match(value))


def _press(key_id, press):
    if press is None:
        return None
    if not isinstance(press, dict):
        raise PageError("key {}: press must be a mapping".format(key_id))
    if True in press or False in press:
        # YAML 1.1 reads a bare on: or off: key as true or false.
        raise PageError(
            "key {}: a switch's verbs are turn_on: and turn_off: (YAML reads "
            "a bare on: or off: as true or false)".format(key_id)
        )
    if set(press) == {"set", "value"} and isinstance(press["set"], str):
        return ("set", press["set"], press["value"])
    if set(press) == {"view"} and isinstance(press["view"], str) and press["view"]:
        return ("view", None, press["view"])
    # A code entry's keys (XPDR2): a digit 0 to 7 (a code is octal), and
    # backspace.
    if set(press) == {"digit"} and type(press["digit"]) is int and 0 <= press["digit"] <= 7:
        return ("digit", None, press["digit"])
    if press == {"entry": "back"}:
        return ("entry", None, "back")
    # `from` (and `value`) make the key a lamp: it lights while the key
    # `from` names is true, or equals `value`.
    lamp = set(press) & {"from", "value"}
    lamp_ok = not lamp or (
        isinstance(press.get("from"), str)
        and bool(press["from"])
        and (press.get("value") is None or type(press["value"]) is int)
    )
    rest = set(press) - lamp
    # `{pulse: TSBTN153, from: MAPAIRPORTS}` (TESS9): a lamp whose press
    # pulses the pyEfis button that toggles the key it lights from.
    if lamp_ok and rest == {"pulse"} and isinstance(press["pulse"], str):
        return ("pulse", press["pulse"], None)
    if lamp_ok and isinstance(press.get("command"), str):
        if rest == {"command", "verb"} and _verb(press["verb"]):
            return ("command", press["command"], press["verb"])
        if (
            rest == {"command", "turn_on", "turn_off"}
            and "from" in press
            and _verb(press["turn_on"])
            and _verb(press["turn_off"])
        ):
            return (
                "switch",
                press["command"],
                (press["turn_on"], press["turn_off"]),
            )
        if (
            rest == {"command", "step"}
            and "from" in press
            and "value" not in press
            and isinstance(press["step"], dict)
            and press["step"]
            and all(
                type(v) is int and _verb(verb) for v, verb in press["step"].items()
            )
        ):
            return ("step", press["command"], dict(press["step"]))
    raise PageError(
        "key {}: press is {{set: KEY, value: V}}, "
        "{{pulse: KEY}} or {{command: KEY, verb: VERB}} with an optional from, "
        "{{command: KEY, turn_on: VERB, turn_off: VERB, from: KEY}}, "
        "{{command: KEY, step: {{VALUE: VERB, ...}}, from: KEY}}, "
        "{{view: VIEW}}, {{digit: 0-7}} or {{entry: back}}".format(key_id)
    )


class Page:
    def __init__(self, data):
        if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
            raise PageError("a page is a mapping with a 'keys' list")
        self.name = str(data.get("name", "TESSERA"))
        # The panel's header shows the name, and a rail button lights when
        # its page name matches the header, so a name the firmware would
        # shorten would leave the button dark.
        if not self.name or len(self.name.encode("utf-8")) > protocol.CONTEXT_TEXT_MAX:
            raise PageError(
                "page name {!r}: 1 to {} bytes".format(
                    self.name, protocol.CONTEXT_TEXT_MAX
                )
            )
        # `focus: TSBTN139`: the bool key pulsed when the rail opens the
        # page, the pyEfis focus button that gives the knob to what the
        # page shows.
        self.focus = data.get("focus")
        if self.focus is not None and (
            not isinstance(self.focus, str) or not self.focus
        ):
            raise PageError("focus names one bool key")
        # `views: [LISTEN, LEVELS]`: a key with `view` shows only in its
        # view, a key without one in every view.  The first is shown first.
        self.views = data.get("views")
        if self.views is not None and (
            not isinstance(self.views, list)
            or not self.views
            or not all(isinstance(v, str) and v for v in self.views)
            or len(set(self.views)) != len(self.views)
        ):
            raise PageError("views is a list of distinct names")
        # `stations: AUD{s}MIC`: the page shows one station at a time, and the
        # stations are 1 to the last s for which that key exists
        # (set_station_count).  `{s}` in a key's names is that station.
        self.stations = data.get("stations")
        if self.stations is not None and (
            not isinstance(self.stations, str) or STATION not in self.stations
        ):
            raise PageError("stations names a key with {s} in it")
        self.station_count = 1
        # `health: AUDPATH`: a key whose old, bad or failed value means the
        # page's state is not being kept.  Then every lamp reads NO DATA,
        # every value is shown as old, and a command press writes nothing.
        self.health = data.get("health")
        if self.health is not None and (
            not isinstance(self.health, str) or not self.health
        ):
            raise PageError("health names one key")
        # `entry: {command: XPDRCMD, verb: CODE, report: XPDRCODE, drop_on:
        # [VFR]}`: the page's code entry.  The fourth digit writes "<seq>
        # CODE dddd" to `command`; `report` is the key the code sent waits
        # for; a press of a `drop_on` verb on `command` drops the entry.
        self.entry = _page_entry(data.get("entry"))
        self.keys = [
            Key(entry if isinstance(entry, dict) else {}) for entry in data["keys"]
        ]
        if len(self.keys) > protocol.MAX_KEYS * len(self.views or [None]):
            raise PageError("more than {} keys".format(protocol.MAX_KEYS))
        self._by_view = {}
        for view in self.views or [None]:
            shown = [k for k in self.keys if k.view in (None, view)]
            ids = [k.id for k in shown]
            if len(set(ids)) != len(ids):
                raise PageError(
                    "duplicate key ids{}".format(
                        " in view {}".format(view) if view else ""
                    )
                )
            self._by_view[view] = {k.id: k for k in shown}
        for k in self.keys:
            if k.view is not None and k.view not in (self.views or []):
                raise PageError("key {}: view {!r} is not in views".format(k.id, k.view))
            if k.press and k.press[0] == "view" and k.press[2] not in (self.views or []):
                raise PageError(
                    "key {}: press shows view {!r}, not in views".format(
                        k.id, k.press[2]
                    )
                )
            if (k.entry or (k.press and k.press[0] in ("digit", "entry"))) and (
                self.entry is None or (k.entry and k.show != self.entry[2])
            ):
                raise PageError(
                    "key {}: an entry key or press needs the page's entry, and an "
                    "entry key shows its report".format(k.id)
                )
            if k.uses_station() and self.stations is None:
                raise PageError(
                    "key {}: {{s}}, station, only and fixed need the page's "
                    "stations".format(k.id)
                )
        self.by_id = self._by_view[(self.views or [None])[0]]
        # A page with mode keys also shows the autopilot's message (APMSG)
        # in the panel's banner: the plugin's MainThread.notice.
        self.modes = any(k.mode for k in self.keys)

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(yaml.safe_load(f))

    def set_station_count(self, count):
        """The stations the page can show are 1 to `count`."""
        self.station_count = max(1, int(count))

    def _stations(self):
        return range(1, self.station_count + 1)

    def initial_state(self):
        return State((self.views or [None])[0], 1)

    def named_keys(self):
        """Every FIX key the page file names, shown or written."""
        stations = self._stations()
        named = {key for k in self.keys for key in k.keys(stations)}
        if self.health:
            named.add(self.health)
        return sorted(named | self._focus() | self._entry_keys())

    def shown_keys(self):
        stations = self._stations()
        shown = {key for k in self.keys for key in k.shown_keys(stations)}
        if self.health:
            shown.add(self.health)
        return sorted(shown)

    def written_keys(self):
        stations = self._stations()
        return sorted(
            {key for k in self.keys for key in k.written_keys(stations)}
            | self._focus()
            | self._entry_keys()
        )

    def command_keys(self):
        """The command channels a press writes "<seq> VERB" to."""
        return sorted(
            {
                substitute(k.press[1], s)
                for k in self.keys
                if k.press and k.press[0] in ("command", "switch", "step")
                for s in self._stations()
            }
            | self._entry_keys()
        )

    def pulsed_keys(self):
        return sorted(
            {k.press[1] for k in self.keys if k.press and k.press[0] == "pulse"}
            | self._focus()
        )

    def healthy(self, read):
        if not self.health:
            return True
        return not any(read(self.health)[2:5])

    def render(self, read, state=None):
        """(tiles, Shown): the page as `state` shows it, and what it shows."""
        state = (state or self.initial_state()).copy()
        state.station = min(max(1, state.station), self.station_count)
        # One reading of the autopilot keys for every mode key, so two keys
        # never show two different moments of the source.
        reading = (
            autopilot.Reading(read) if any(k.mode for k in self.keys) else None
        )
        healthy = self.healthy(read)
        keys = self._by_view[state.view].values()
        tiles = [k.tile(read, reading, state, healthy) for k in keys]
        lamps = {
            k.id: k.pressable(read, state.station, healthy)
            for k in keys
            if k.lamp or k.step
        }
        return tiles, Shown(state, lamps, healthy)

    def buttons(self, read, state=None):
        return self.render(read, state)[0]

    def press(self, key_id, read, shown, state, now=0.0, hold=False):
        """(writes, changed) for a press on key `key_id` of the page as
        `shown` (a Shown from render) drew it, at `now` (s, monotonic).  A
        station or view key changes `state`, the head's own, and writes
        nothing; so does a code entry's key until the fourth digit.  `hold`
        is a long press, which only the entry's backspace takes: it clears
        the digits."""
        key = self._by_view[shown.state.view].get(key_id)
        if key is None:
            return [], False
        kind = key.press[0] if key.press else None
        if hold:
            if kind == "entry" and state.entry:
                state.entry, state.entry_at = "", None
                return [], True
            return [], False
        if kind == "digit":
            return self._digit(key.press[2], read, state, now)
        if kind == "entry":
            if not state.entry:
                return [], False
            state.entry = state.entry[:-1]
            state.entry_at = now if state.entry else None
            return [], True
        if key.station_names:
            state.station = state.station % self.station_count + 1
            return [], True
        if key.press and key.press[0] == "view":
            state.view = key.press[2]
            return [], True
        if (
            not shown.healthy
            and key.press
            and key.press[0] in ("command", "switch", "step")
        ):
            return [], False
        writes = key.writes(read, shown.state.station, shown.lamps.get(key_id))
        if (
            writes
            and self.entry
            and kind == "command"
            and key.press[1:] in [(self.entry[0], v) for v in self.entry[3]]
            and (state.entry or state.sent is not None)
        ):
            # VFR sets a code of the transponder's own: the report shows.
            state.drop_entry()
            return writes, True
        return writes, False

    def _digit(self, digit, read, state, now):
        """A digit onto the entry; the fourth sends the whole code, once."""
        state.sent = state.sent_at = None
        state.entry += str(digit)
        state.entry_at = now
        if len(state.entry) < ENTRY_DIGITS:
            return [], True
        command, verb = self.entry[:2]
        code = state.entry
        state.entry, state.entry_at = "", None
        state.sent, state.sent_at = code, now
        return [(command, command_line(read, command, "{} {}".format(verb, code)))], True

    def expire(self, state, now, read):
        """Drop what the head holds of a code entry once it is done: digits
        with no edit for ENTRY_DROP_S, and a code sent once the report
        matches or SETTLE_S pass.  True when that changes the page."""
        if self.entry is None:
            return False
        changed = False
        if state.entry and now - state.entry_at >= ENTRY_DROP_S:
            state.entry, state.entry_at = "", None
            changed = True
        if state.sent is not None and (
            now - state.sent_at >= SETTLE_S or reported(read, self.entry[2], state.sent)
        ):
            state.sent = state.sent_at = None
            changed = True
        return changed

    def writes(self, key_id, read):
        """The writes a press on key `key_id` makes, on the page as first
        shown with the bus as `read` reads it now."""
        state = self.initial_state()
        return self.press(key_id, read, self.render(read, state)[1], state)[0]

    def focus_writes(self):
        """The writes a rail tap onto this page makes: a pulse, as a key's
        `press: {pulse: KEY}` writes it."""
        return [(self.focus, True), (self.focus, False)] if self.focus else []

    def _focus(self):
        return {self.focus} if self.focus else set()

    def _entry_keys(self):
        return {self.entry[0]} if self.entry else set()


def _page_entry(entry):
    if entry is None:
        return None
    if (
        not isinstance(entry, dict)
        or not {"command", "verb", "report"} <= set(entry) <= {
            "command",
            "verb",
            "report",
            "drop_on",
        }
        or not all(isinstance(entry[f], str) and entry[f] for f in ("command", "report"))
        or not _verb(entry["verb"])
        or not isinstance(entry.get("drop_on", []), list)
        or not all(_verb(v) for v in entry.get("drop_on", []))
    ):
        raise PageError(
            "entry is {command: KEY, verb: VERB, report: KEY, drop_on: [VERB, ...]}"
        )
    return (
        entry["command"],
        entry["verb"],
        entry["report"],
        tuple(entry.get("drop_on", [])),
    )
