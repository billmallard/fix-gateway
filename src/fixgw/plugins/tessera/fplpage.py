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

"""The flight plan page (TESS7, AER-7035): a fixed page of 18 keys that reads
the active plan and commands it through FPLCMD, the command path the pyEfis
FPL page uses (database/flightplan.yaml, Appendix C).

Top row: a window of six plan slots.  The knob moves a highlight through the
plan, and the window follows it.  Middle row: FROM, TO (with the phase under
it), NEXT, distance and time to TO, and the answer to the last command.  Bottom row: DIRECT (to the
highlighted waypoint), ACT (its leg), APR (activate the approach), the
suspend key, HOLD, and the gear.

The page keeps no plan of its own.  It reads the route block (FPLfID,
FPLfFLAGS, FPLfPT, the FPLS segment table) and the engine's outputs, and
commands only by verb: the engine decides, and FPLCMDACK says what it
decided.  A slot means a slot of the route the engine loaded, so slot
commands wait while FPLLDSEQ differs from FPLSEQ (a commit in flight or a
refused one).

Every key is a gauge tile in every state, so a refresh changes only the
label, colour and gauge text, which the firmware updates in place (page.py).
"""

import time

from fixgw import geo

from . import protocol
from .page import BAD_COLOR, BAD_TEXT, OLD_COLOR, VALUE_COLOR, PageError

WINDOW = 6  # keys 1-6: the plan slots in view
FROM_ID, TO_ID, NEXT_ID, DIS_ID, ETE_ID, STATUS_ID = 7, 8, 9, 10, 11, 12
DIRECT_ID, ACT_ID, APR_ID, SUSP_ID, HOLD_ID, MENU_ID = 13, 14, 15, 16, 17, 18
COMMAND_IDS = (DIRECT_ID, ACT_ID, APR_ID, SUSP_ID, HOLD_ID)

# Placeholder colours, as page.py's: not a reviewed design.
HIGHLIGHT_COLOR = "#00FFFF"  # the knob's waypoint
ACTIVE_COLOR = "#FF00FF"  # the TO waypoint, magenta as on the glass
PASSED_COLOR = "#808080"
DISABLED_COLOR = "#606060"
DONE_COLOR = "#30FF30"

# FPLfFLAGS role bits (flightplan.yaml), named as the FPL page names them.
ROLES = ((0x02, "IAF"), (0x04, "FAF"), (0x08, "MAP"), (0x10, "MAHP"))
STATE_NONE, STATE_DIRECT, STATE_SUSP = 0, 2, 3
SEG_APPROACH = 4  # FPLSfKIND
MAX_SLOTS = 100
# The pyEfis FPL page asks before ACT when the leg's from-fix is farther
# than this from the aircraft (FPACT1, AER-5801): the engine flies the leg it
# is given, from wherever that fix is.  Here a second press within
# CONFIRM_SECONDS is the answer.
ACT_CONFIRM_NM = 500.0
CONFIRM_SECONDS = 5.0

# The keys the page reads, besides the route block's per-slot keys.
SHOWN = (
    "FPLSEQ",
    "FPLLDSEQ",
    "FPLCOUNT",
    "FPLSEGCNT",
    "FPLSTATE",
    "FPLACTLEG",
    "FPLPHASE",
    "FPLSUSPMAP",
    "FPLHOLDSLOT",
    "FPLHOLDENT",
    "WPFROM",
    "WPNEXT",
    "DTOID",
    "WPDIS",
    "WPETE",
)
CMD_KEY, ACK_KEY, MSG_KEY = "FPLCMD", "FPLCMDACK", "FPLMSG"
MENU_KEY = "SYSMENU"
_FIELDS = {"kind", "name", "focus", "knob"}


def _slot(n, field):
    return "FPL{}{}".format(n, field)


def _seg(k, field):
    return "FPLS{}{}".format(k, field)


def command_seq(text):
    """The seq at the head of an FPLCMD string, 0 if there is none."""
    try:
        return int(str(text or "").split()[0])
    except (IndexError, ValueError):
        return 0


class FplPage:
    """`kind: flightplan` in a page file.  `name` and `focus` as any page;
    `knob` names the encoder key whose steps move the highlight (the
    Knobster's inner knob is ENC3).  The keys are fixed."""

    def __init__(self, data, clock=time.monotonic):
        unknown = set(data) - _FIELDS
        if unknown:
            raise PageError(
                "a flightplan page takes only {}: not {}".format(
                    sorted(_FIELDS), sorted(unknown)
                )
            )
        self.name = str(data.get("name", "FPL"))
        if not self.name or len(self.name.encode("utf-8")) > protocol.CONTEXT_TEXT_MAX:
            raise PageError(
                "page name {!r}: 1 to {} bytes".format(
                    self.name, protocol.CONTEXT_TEXT_MAX
                )
            )
        self.focus = data.get("focus")
        if self.focus is not None and (
            not isinstance(self.focus, str) or not self.focus
        ):
            raise PageError("focus names one bool key")
        self.knob_key = data.get("knob")
        if self.knob_key is not None and (
            not isinstance(self.knob_key, str) or not self.knob_key
        ):
            raise PageError("knob names one encoder key")
        self.clock = clock
        self.highlight = None  # a slot of the loaded route
        self.follow = True  # the highlight follows the TO waypoint
        self.route = None  # FPLLDSEQ of the route the highlight belongs to
        self.status = ("", VALUE_COLOR, "LAST COMMAND")
        self.pending = None  # (seq, what) awaiting FPLCMDACK
        self.confirm = None  # (slot, until): an ACT press that asked first

    # -- the page interface page.Page also has --------------------------

    def named_keys(self):
        return sorted(
            set(SHOWN)
            | {CMD_KEY, ACK_KEY, MSG_KEY, MENU_KEY, "LAT", "LONG"}
            | {_slot(1, f) for f in ("ID", "FLAGS", "PT", "LAT", "LON")}
            | {_seg(1, "KIND"), _seg(1, "FIRST")}
            | self._focus()
            | ({self.knob_key} if self.knob_key else set())
        )

    def shown_keys(self):
        # A commit writes every slot and then FPLSEQ, so FPLSEQ and
        # FPLLDSEQ stand for the route block.
        return sorted(set(SHOWN) | {MSG_KEY, ACK_KEY})

    def written_keys(self):
        return sorted({CMD_KEY, MENU_KEY} | self._focus())

    def pulsed_keys(self):
        return sorted({MENU_KEY} | self._focus())

    def focus_writes(self):
        return [(self.focus, True), (self.focus, False)] if self.focus else []

    def writes(self, key_id):
        """The gear: the same press every page's MENU key makes."""
        if key_id == MENU_ID:
            return [(MENU_KEY, True), (MENU_KEY, False)]
        return []

    def _focus(self):
        return {self.focus} if self.focus else set()

    # -- reading the plan -----------------------------------------------

    def _plan(self, read):
        """(loaded, count, active slot, state) of the route on the bus."""
        count = _int(read, "FPLCOUNT")
        loaded = count > 0 and _int(read, "FPLLDSEQ") == _int(read, "FPLSEQ")
        return loaded, min(count, MAX_SLOTS), _int(read, "FPLACTLEG"), _int(
            read, "FPLSTATE"
        )

    def _sync(self, read):
        """Keep the highlight on a slot of the route the engine flies: a new
        route, or a highlight the pilot has not moved, goes to the TO
        waypoint."""
        loaded, count, act, _state = self._plan(read)
        route = _int(read, "FPLLDSEQ")
        if route != self.route:
            self.route = route
            self.follow = True
            self.confirm = None
        if count == 0:
            self.highlight = None
        elif self.follow or self.highlight is None:
            self.highlight = act if 1 <= act <= count else 1
        else:
            self.highlight = max(1, min(self.highlight, count))
        return loaded, count, act

    def knob(self, steps, read):
        """Move the highlight `steps` slots, stopping at either end.  True
        when it moved."""
        _loaded, count, _act = self._sync(read)
        if not count or not steps:
            return False
        before = self.highlight
        self.highlight = max(1, min(before + int(steps), count))
        self.follow = False
        self.confirm = None
        return self.highlight != before

    def approach_slot(self, read):
        """The first slot of the plan's first approach segment, or None.
        Activate Approach flies direct to it: the IAF, or the fix the
        chosen transition starts from (Garmin GTN 750 Pilot's Guide,
        Activate Approach)."""
        segs = min(_int(read, "FPLSEGCNT"), MAX_SLOTS)
        for k in range(1, segs + 1):
            if _int(read, _seg(k, "KIND")) == SEG_APPROACH:
                first = _int(read, _seg(k, "FIRST"))
                return first if first >= 1 else None
        return None

    def _in_hm_hold(self, read, act):
        """Flying a hold the pilot ends: RESUME exits at the next fix
        passage (fix-gateway PA13; the FPL page's HOLDFIX1 test)."""
        return (
            _str(read, "FPLPHASE") == "HOLD"
            and 1 <= act <= MAX_SLOTS
            and _str(read, _slot(act, "PT")) == "HM"
        )

    def _suspend(self, read, act, state):
        """(verb, gauge text, label) of the suspend key, as the FPL page's
        menu names it."""
        if self._in_hm_hold(read, act):
            return "RESUME", "EXIT", "EXIT HOLD"
        if state != STATE_SUSP:
            return "SUSP", "SUSP", "SUSPEND"
        if _int(read, "FPLSUSPMAP"):
            return "RESUME", "MISSED", "FLY THE MISSED"
        return "RESUME", "RESUME", "RESUME"

    # -- presses ----------------------------------------------------------

    def is_command(self, key_id):
        return key_id in COMMAND_IDS

    def command(self, key_id, read):
        """The (verb, arg) a press on a command key sends, or None when it
        sends nothing (the status key says why)."""
        loaded, count, act = self._sync(read)
        state = _int(read, "FPLSTATE")
        if key_id == SUSP_ID:
            verb = self._suspend(read, act, state)[0]
            return (verb, None)
        if not count:
            return self._refuse("NO PLAN")
        if not loaded:
            return self._refuse("PLAN NOT LOADED")
        if key_id == DIRECT_ID:
            return ("DTO", self.highlight)
        if key_id == ACT_ID:
            return self._act(read, self.highlight)
        if key_id == APR_ID:
            slot = self.approach_slot(read)
            if slot is None or slot > count:
                return self._refuse("NO APPROACH")
            return ("DTO", slot)
        if key_id == HOLD_ID:
            slot = _int(read, "FPLHOLDSLOT")
            if not 1 <= slot <= count:
                return self._refuse("NO HOLD")
            if slot == act and state != STATE_NONE:
                return self._refuse("HOLD ACTIVE")
            return ("ACT", slot)
        return None

    def _act(self, read, slot):
        """ACT, but a leg whose from-fix is over ACT_CONFIRM_NM away asks
        first: the press shows the distance, and a second ACT press on the
        same slot within CONFIRM_SECONDS sends it."""
        now = self.clock()
        if self.confirm and self.confirm[0] == slot and now <= self.confirm[1]:
            self.confirm = None
            return ("ACT", slot)
        self.confirm = None
        if slot >= 2:
            lat, lon, ok = _position(read)
            if ok:
                frm = slot - 1
                dist = geo.distance_nm(
                    lat,
                    lon,
                    _float(read, _slot(frm, "LAT")),
                    _float(read, _slot(frm, "LON")),
                )
                if dist > ACT_CONFIRM_NM:
                    self.confirm = (slot, now + CONFIRM_SECONDS)
                    self.status = (
                        "ACT?",
                        OLD_COLOR,
                        "FROM {} {:.0f} NM".format(
                            _str(read, _slot(frm, "ID")), dist
                        )[: protocol.LABEL_MAX],
                    )
                    return None
        return ("ACT", slot)

    def _refuse(self, why):
        self.status = ("NOT SENT", BAD_COLOR, why)
        return None

    def sent(self, seq, verb, arg):
        what = verb if arg is None else "{} {}".format(verb, arg)
        self.pending = (seq, what)
        self.status = ("WAIT", OLD_COLOR, what)

    def answer(self, seq, ok, msg):
        """FPLCMDACK answered `seq` (ok True or False), or nothing did
        (ok None).  Only an ack shows DONE."""
        if not self.pending or self.pending[0] != seq:
            return
        what = self.pending[1]
        self.pending = None
        if ok:
            self.status = ("DONE", DONE_COLOR, (msg or what)[: protocol.LABEL_MAX])
            self.follow = True
        elif ok is None:
            self.status = ("NO ACK", BAD_COLOR, what)
        else:
            self.status = (
                "REFUSED",
                BAD_COLOR,
                (msg or what)[: protocol.LABEL_MAX],
            )

    # -- drawing ------------------------------------------------------------

    def buttons(self, read):
        loaded, count, act = self._sync(read)
        state = _int(read, "FPLSTATE")
        tiles = self._slots(read, loaded, count, act, state)
        tiles += [
            _value(read, FROM_ID, "FROM", "WPFROM", "{}"),
            _tile(
                TO_ID,
                _label("TO", _str(read, "FPLPHASE")),
                self._to(read, count, act, state),
                VALUE_COLOR,
            ),
            _value(read, NEXT_ID, "NEXT", "WPNEXT", "{}"),
            _value(read, DIS_ID, "DIS NM", "WPDIS", "{:.1f}"),
            _value(read, ETE_ID, "ETE", "WPETE", _ete),
            _tile(STATUS_ID, self.status[2] or "LAST COMMAND", *self.status[:2]),
        ]
        slot_ok = loaded and self.highlight is not None
        ident = _str(read, _slot(self.highlight, "ID")) if slot_ok else ""
        # The tile shows about 13 characters of its label (the firmware
        # cuts the rest with an ellipsis), so a command's label is short.
        tiles.append(_tile(DIRECT_ID, _label("TO", ident), "DIRECT", _on(slot_ok)))
        tiles.append(_tile(ACT_ID, _label("LEG", ident), "ACT", _on(slot_ok)))
        apr = self.approach_slot(read) if loaded else None
        tiles.append(_tile(APR_ID, "APPROACH", "APR", _on(apr)))
        _verb, text, label = self._suspend(read, act, state)
        tiles.append(_tile(SUSP_ID, label, text, VALUE_COLOR))
        hold = _int(read, "FPLHOLDSLOT") if loaded else 0
        hold_on = 1 <= hold <= count and not (hold == act and state != STATE_NONE)
        hold_text = _str(read, _slot(hold, "ID")) if 1 <= hold <= count else "HOLD"
        tiles.append(
            _tile(
                HOLD_ID,
                _str(read, "FPLHOLDENT") or "HOLD",
                hold_text,
                _on(hold_on),
            )
        )
        tiles.append(
            {"id": MENU_ID, "label": "MENU", "color": VALUE_COLOR, "icon": "settings"}
        )
        return tiles

    @staticmethod
    def _to(read, count, act, state):
        """The engine's TO waypoint: the slot FPLACTLEG names, or for a
        direct-to off the plan the staged target (DTOID), as the pyEfis map
        draws it.  Not WPNAME, which an external navigator also writes."""
        if 1 <= act <= count:
            return _str(read, _slot(act, "ID"))
        if state == STATE_DIRECT:
            return _str(read, "DTOID")
        return ""

    def _slots(self, read, loaded, count, act, state):
        if not count:
            first = [_tile(1, "FLIGHT PLAN", "NO PLAN", DISABLED_COLOR)]
            return first + [_tile(i, "-", "", VALUE_COLOR) for i in range(2, 7)]
        hl = self.highlight
        start = max(1, min(hl - 1, count - WINDOW + 1))
        tiles = []
        for i in range(WINDOW):
            n = start + i
            if n > count:
                tiles.append(_tile(i + 1, "-", "", VALUE_COLOR))
                continue
            flags = _int(read, _slot(n, "FLAGS"))
            label = " ".join(
                [str(n)]
                + [name for bit, name in ROLES if flags & bit]
                + (["TO"] if n == act and state != STATE_NONE else [])
            )
            if not loaded:
                color = DISABLED_COLOR
            elif n == hl:
                color = HIGHLIGHT_COLOR
            elif n == act and state != STATE_NONE:
                color = ACTIVE_COLOR
            elif 1 <= act and n < act:
                color = PASSED_COLOR
            else:
                color = VALUE_COLOR
            if n == hl:
                label = "> " + label
            tiles.append(_tile(i + 1, label, _str(read, _slot(n, "ID")), color))
        return tiles


def _tile(key_id, label, text, color):
    return {
        "id": key_id,
        "label": label[: protocol.LABEL_MAX] or "-",
        "color": color,
        "gauge": {"p": 0, "t": str(text)[: protocol.GAUGE_TEXT_MAX]},
    }


def _label(head, tail):
    return "{} {}".format(head, tail).strip() if tail else head


def _on(enabled):
    return VALUE_COLOR if enabled else DISABLED_COLOR


def _value(read, key_id, label, key, fmt):
    value, _annunciate, old, bad, fail = read(key)[:5]
    if bad or fail:
        return _tile(key_id, label, BAD_TEXT, BAD_COLOR)
    try:
        text = fmt(value) if callable(fmt) else fmt.format(value)
    except (ValueError, TypeError):
        text = str(value)
    return _tile(key_id, label, text, OLD_COLOR if old else VALUE_COLOR)


def _ete(seconds):
    s = int(seconds)
    if s >= 3600:
        return "{}:{:02d}".format(s // 3600, s % 3600 // 60)
    return "{}:{:02d}".format(s // 60, s % 60)


def _position(read):
    lat, lon = read("LAT"), read("LONG")
    ok = not any(lat[2:5]) and not any(lon[2:5])
    return lat[0], lon[0], ok


def _int(read, key):
    try:
        return int(read(key)[0] or 0)
    except (KeyError, TypeError, ValueError):
        return 0


def _float(read, key):
    try:
        return float(read(key)[0] or 0.0)
    except (KeyError, TypeError, ValueError):
        return 0.0


def _str(read, key):
    try:
        return str(read(key)[0] or "")
    except KeyError:
        return ""
