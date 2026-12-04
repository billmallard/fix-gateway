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
"""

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
}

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


class PageError(ValueError):
    """The page file is not a page this plugin can show."""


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
        self.mode = _mode(self.id, entry)
        if self.mode:
            self.label, self.show, self.press, self.icon = self.mode, None, None, None
            self.enum, self.confirm = None, False
            return
        self.label = entry.get("label")
        if not isinstance(self.label, str) or not self.label:
            raise PageError("key {}: needs a label".format(self.id))
        if len(self.label) > protocol.LABEL_MAX:
            raise PageError(
                "key {}: label over {} characters".format(self.id, protocol.LABEL_MAX)
            )
        self.show = entry.get("show")
        self.format = entry.get("format", "{}")
        self.text = str(entry.get("text", ""))
        if self.show is not None and "text" in entry:
            raise PageError("key {}: show and text are exclusive".format(self.id))
        self.enum = _enum(self.id, entry)
        self.icon = _icon(self.id, entry)
        self.color = entry.get("color", VALUE_COLOR)
        # Passed to the panel as given: the panel, not this plugin, is the
        # judge of a colour (an INVALID answer is handled like any other).
        self.confirm = bool(entry.get("confirm", False))
        self.press = _press(self.id, entry.get("press"))

    def keys(self):
        """Every FIX key this page key names."""
        if self.mode:
            return list(autopilot.STATE_KEYS) + [
                autopilot.CMD_KEY,
                autopilot.SEQ_KEY,
            ]
        named = [self.show] if self.show else []
        if self.press:
            named.append(self.press[1])
        return named

    def shown_keys(self):
        """The FIX keys whose change redraws this key."""
        if self.mode:
            return list(autopilot.STATE_KEYS)
        return [self.show] if self.show else []

    def written_keys(self):
        if self.mode:
            return [autopilot.CMD_KEY, autopilot.SEQ_KEY]
        return [self.press[1]] if self.press else []

    def tile(self, read, reading=None):
        """The key's layout entry, the shown value read through `read`.  A
        mode key reads `reading`, the page's one autopilot.Reading."""
        if self.mode:
            return self._mode_tile(reading or autopilot.Reading(read))
        if self.icon:
            return {
                "id": self.id,
                "label": self.label,
                "color": self.color,
                "icon": self.icon,
            }
        text, color = self.text, self.color
        if self.show:
            value, _annunciate, old, bad, fail = read(self.show)[:5]
            if bad or fail:
                text, color = BAD_TEXT, BAD_COLOR
            else:
                text = self._text(value)
                if old:
                    color = OLD_COLOR
        tile = {
            "id": self.id,
            "label": self.label,
            "color": color,
            "gauge": {"p": 0, "t": text[: protocol.GAUGE_TEXT_MAX]},
        }
        if self.confirm:
            tile["cf"] = 1
        return tile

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
            return self.format.format(value)
        except (ValueError, TypeError):
            return str(value)

    def writes(self, read):
        """The (key, value) writes one press makes, in order.  `read` reads
        the database, for the request counter a mode key bumps."""
        if self.mode:
            return autopilot.request_writes(self.mode, read)
        if not self.press:
            return []
        kind, key, value = self.press
        if kind == "pulse":
            # A button press as pyEfis and the Knobster write it: True then
            # False, so a pyEfis button bound to the key acts once.
            return [(key, True), (key, False)]
        if kind == "command":
            return [(key, command_line(read, key, value))]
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


def _press(key_id, press):
    if press is None:
        return None
    if not isinstance(press, dict):
        raise PageError("key {}: press must be a mapping".format(key_id))
    if set(press) == {"pulse"} and isinstance(press["pulse"], str):
        return ("pulse", press["pulse"], None)
    if set(press) == {"set", "value"} and isinstance(press["set"], str):
        return ("set", press["set"], press["value"])
    if (
        set(press) == {"command", "verb"}
        and isinstance(press["command"], str)
        and isinstance(press["verb"], str)
        and press["verb"].strip()
        and press["verb"] == press["verb"].strip().upper()
        and " " not in press["verb"]
    ):
        return ("command", press["command"], press["verb"])
    raise PageError(
        "key {}: press is {{pulse: KEY}}, {{set: KEY, value: V}} or "
        "{{command: KEY, verb: VERB}}".format(key_id)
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
        self.keys = [
            Key(entry if isinstance(entry, dict) else {}) for entry in data["keys"]
        ]
        if len(self.keys) > protocol.MAX_KEYS:
            raise PageError("more than {} keys".format(protocol.MAX_KEYS))
        ids = [k.id for k in self.keys]
        if len(set(ids)) != len(ids):
            raise PageError("duplicate key ids")
        self.by_id = {k.id: k for k in self.keys}
        # A page with mode keys also shows the autopilot's message (APMSG)
        # in the panel's banner: the plugin's MainThread.notice.
        self.modes = any(k.mode for k in self.keys)

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(yaml.safe_load(f))

    def named_keys(self):
        """Every FIX key the page file names, shown or written."""
        return sorted({key for k in self.keys for key in k.keys()} | self._focus())

    def shown_keys(self):
        return sorted({key for k in self.keys for key in k.shown_keys()})

    def written_keys(self):
        return sorted(
            {key for k in self.keys for key in k.written_keys()} | self._focus()
        )

    def command_keys(self):
        """The command channels a press writes "<seq> VERB" to."""
        return sorted(
            {k.press[1] for k in self.keys if k.press and k.press[0] == "command"}
        )

    def pulsed_keys(self):
        return sorted(
            {k.press[1] for k in self.keys if k.press and k.press[0] == "pulse"}
            | self._focus()
        )

    def buttons(self, read):
        # One reading of the autopilot keys for every mode key, so two keys
        # never show two different moments of the source.
        reading = (
            autopilot.Reading(read) if any(k.mode for k in self.keys) else None
        )
        return [k.tile(read, reading) for k in self.keys]

    def writes(self, key_id, read):
        key = self.by_id.get(key_id)
        return key.writes(read) if key else []

    def focus_writes(self):
        """The writes a rail tap onto this page makes: a pulse, as a key's
        `press: {pulse: KEY}` writes it."""
        return [(self.focus, True), (self.focus, False)] if self.focus else []

    def _focus(self):
        return {self.focus} if self.focus else set()
