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

"""The autopilot mode keys of a Tessera page (TESS5, AER-7033).

The keys of the AFC1 contract (database/autopilot.yaml, doc/autopilot_keys.md)
and the rules of the AFC umbrella (makerplane/briefs/autopilot_control_head_plan.md
sections 3, 5.4 and 5.7 in maos-workspace), as pyEfis's `autopilot_panel`
(AFC3) keeps them, so the head on the panel and the head on the display light
the same key for the same state:

- **The head asks, the autopilot decides.**  A press writes APCMD, then bumps
  APCMDSEQ (`request_writes`).  A key lights only from the state the
  autopilot source reports (`lamp`), never from the press.
- **APCAPS greys** a key whose request the source does not list.  A press
  still writes the request: greyed is a look, and the source refuses what it
  cannot fly.  So LVL is one press, always.
- **Stale is removed, not frozen.**  When any state or health key is old, bad
  or failed, every key shows NO DATA and none is lit.
- **The direct disconnect stays off the panel** (brief 5.7): no key sends
  DISC.

Which state lights which key is declared once, in fixgw.autopilot_names
(`lamp_state`, BRF45); pyEfis's `instruments/autopilot/__init__.py`
`reported_state` is checked against it from both repos' CI.
"""

# ACTIVE, ARMED and OFF are the page's lamp states too (page.MODE_LOOKS).
from fixgw.autopilot_names import ACTIVE, ARMED, OFF, REQUESTS, lamp_state  # noqa: F401

CMD_KEY = "APCMD"
SEQ_KEY = "APCMDSEQ"
# The source's message for the pilot, shown in the panel's banner.
MSG_KEY = "APMSG"
# APCMDSEQ's max in database/autopilot.yaml: the counter wraps to 0 past it,
# as pyEfis's send_request does.
SEQ_MAX = 2147483647

# The state and health keys a mode key reads, the set `autopilot_panel`
# reads.  Any of them old, bad or failed is NO DATA for every key.
STATE_KEYS = (
    "APENG",
    "FDENG",
    "YDENG",
    "APLAT",
    "APLATARM",
    "APVERT",
    "APVERTARM",
    "APALTCAP",
    "APCAPS",
    "APMSG",
)

# Every request but DISC: the disconnect is not a key on a touch panel.
MODES = tuple(r for r in REQUESTS if r != "DISC")

UNAVAILABLE = "unavailable"
NO_DATA = "no_data"


def _names(value):
    """A comma list ("GS,ALT") as a tuple of names; a non-string is empty."""
    if not isinstance(value, str):
        return ()
    return tuple(n.strip().upper() for n in value.split(",") if n.strip())


def _name(value):
    return value.strip().upper() if isinstance(value, str) else ""


class Reading:
    """The state and health keys, read once for a page build."""

    def __init__(self, read):
        values = {}
        self.fresh = True
        for key in STATE_KEYS:
            value, _annunciate, old, bad, fail = read(key)[:5]
            if old or bad or fail:
                self.fresh = False
            values[key] = value
        # The reported state, in the shape lamp_state takes.
        self.state = {
            "APENG": bool(values["APENG"]),
            "FDENG": bool(values["FDENG"]),
            "YDENG": bool(values["YDENG"]),
            "APLAT": _name(values["APLAT"]),
            "APLATARM": _names(values["APLATARM"]),
            "APVERT": _name(values["APVERT"]),
            "APVERTARM": _names(values["APVERTARM"]),
            "APALTCAP": bool(values["APALTCAP"]),
        }
        self.caps = _names(values["APCAPS"])


def reported(mode, r):
    """OFF, ARMED or ACTIVE for `mode` from the reported state `r` alone, by
    the declared table.  A press has no input here: that is the point."""
    return lamp_state(mode, r.state)


def lamp(mode, r):
    """What the key shows: NO_DATA, ACTIVE, ARMED, UNAVAILABLE or OFF.  A lit
    key stays lit whatever APCAPS says: the source is flying it."""
    if not r.fresh:
        return NO_DATA
    state = reported(mode, r)
    if state != OFF:
        return state
    if mode not in r.caps:
        return UNAVAILABLE
    return OFF


def request_writes(mode, read):
    """The writes one press makes: APCMD, then APCMDSEQ bumped last, so the
    source acts on the counter with the command already in place."""
    try:
        seq = int(read(SEQ_KEY)[0] or 0)
    except (TypeError, ValueError):
        seq = 0
    nxt = seq + 1
    return [(CMD_KEY, mode), (SEQ_KEY, 0 if nxt > SEQ_MAX else nxt)]
