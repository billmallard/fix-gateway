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

"""The Tessera panel's serial line protocol, as far as this plugin uses it.

Source: github.com/catorendal-a11y/tessera-deck at 5ab2486e (firmware 0.9.0,
protocol 4): docs/PROTOCOL.md, main/main.cpp, main/deck_model.c and the
reference host's host/panel_serial.py.  Constants name the firmware symbol
they mirror.  The rail, view and context messages were read again at v1.2.12
(f1697322), the firmware on TESS2's board 1: docs/PROTOCOL.md, main/main.cpp,
main/deck_model.c deck_model_rail_from_json and main/ui/ui.cpp build_rail,
rail_pressed and refresh_rail, all unchanged from 5ab2486e in what this
plugin uses.
"""

import json

# The GUITION JC1060P470C, under the two ids Tessera's builds report for it:
# `tessera-p4` for an ESP32-P4 chip below revision v3, `tessera-p4-v3` for a
# v3.x chip (TESS2's board 1 is a v3.2).  Tessera's own host/panel_serial.py
# (v1.2.12) lists four more ids, for other boards with other screens; the page
# here is laid out for this board's 1024x600 grid, so those stay refused.
BOARD_IDS = frozenset({"tessera-p4", "tessera-p4-v3"})
# BACKLOG TESS: accept protocol 4 only.  Protocol 4 is the firmware this
# plugin was written against; an older one lacks fields we may use later and
# a newer one is unknown.
SUPPORTED_PROTOCOLS = (4,)
BAUD = 115200

HANDSHAKE_SECONDS = 2.5  # panel_serial.py HANDSHAKE_SECONDS
# panel_serial.py ASK_AGAIN_SECONDS (v1.2.12): "a request sent while it boots
# is lost", so the reference host asks again every second of the handshake.
ASK_AGAIN_SECONDS = 1.0
WRITE_TIMEOUT = 2.0  # panel_serial.py: ser.write_timeout = 2
PING_INTERVAL = 1.0  # PROTOCOL.md: AD_PING every second; NO PC after 3.5 s
CFG_ACK_SECONDS = 4.0  # PROTOCOL.md Layout: resend once after 4 s
TIME_INTERVAL = 600.0  # tesserad.py CLOCK_INTERVAL: AD_TIME every 10 minutes
CFG_CHUNK = 380  # characters per AD_CFG_DATA line
LAYOUT_MAX = 8192  # main.cpp LAYOUT_MAX: bytes of one layout
LINE_MAX = 1099  # main.cpp line[1100]: a longer line is dropped unanswered
MAX_KEYS = 18  # deck_model.h DECK_MAX_BUTTONS
LABEL_MAX = 24  # deck_model.h DECK_BUTTON_LABEL_MAX
GAUGE_TEXT_MAX = 7  # deck_model.h DECK_GAUGE_TEXT_MAX
COLUMNS = 6  # ui.cpp build_keys: 6 x 3 tiles of 138 x 160 px

RAIL_MAX = 7  # deck_model.h DECK_RAIL_MAX
CONTEXT_TEXT_MAX = (
    31  # deck_model.h DECK_CONTEXT_TEXT_MAX: bytes of a profile or page name
)

GET_INFO = '{"cmd":"get_info"}'
PING = "AD_PING"
CFG_BEGIN = "AD_CFG_BEGIN"
CFG_END = "AD_CFG_END"
RAIL = "AD_RAIL"
VIEW = "AD_VIEW"
CONTEXT = "AD_CONTEXT"
TIME = "AD_TIME"
NOTIFY = "AD_NOTIFY"
# AD_NOTIFY (protocol 4, v1.2.12): a banner over whatever screen is open, for
# 1 to 30 seconds, its text cut to two lines (deck_model.c
# deck_model_notice_from_line, deck_model.h DECK_NOTICE_SECONDS_MAX; the
# reference host sends at most 100 characters).  Only a panel whose get_info
# says "notify":1 draws it.
NOTICE_SECONDS_MAX = 30
NOTICE_TEXT_MAX = 100
# The keys screen: the only one of the panel's four screens this plugin uses.
VIEW_KEYS = VIEW + " keys"
# The profile every page shortcut names.  The panel shows it in the keys
# screen's header and lights the rail button whose profile and page match
# the header (ui.cpp refresh_rail).
PROFILE = "FIXGW"

# The Lucide glyphs the firmware carries (main/ui/icon_pack_map.h, Lucide
# 1.59.0, the same file at 5ab2486e and v1.2.12): bit n of the mask is code
# FIRST + n.
# ui.cpp build_rail draws a rail icon outside the pack as the keys screen's
# grid, so a page whose icon is not in it would look like the first page.
LUCIDE_FIRST = 0xE038
LUCIDE_LAST = 0xE7B1
LUCIDE_MASK = bytes.fromhex(
    "ffffffffffffffdfffffffcffffffff76ffffffffb3ffffffbdfffffffffffffbfffffff"
    "fffdffffffff7f3ffffffff7ffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "fffffffffffffffffffdffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffbfffffffffffffffffffffffffffffffffffff03"
)

# The panel's reset reasons that mean it crashed or lost power.
CRASH_RESETS = {"panic", "int_wdt", "task_wdt", "wdt", "brownout"}


class Rejected(Exception):
    """The port answered, but not as a panel this plugin supports."""


def check_info(info):
    """Raise Rejected unless `info` is a supported panel's get_info answer."""
    if info.get("boardId") not in BOARD_IDS:
        raise Rejected("a different device (board {!r})".format(info.get("boardId")))
    protocol = info.get("protocol")
    if type(protocol) is not int or protocol not in SUPPORTED_PROTOCOLS:
        raise Rejected(
            "firmware protocol {!r}; this plugin speaks {}".format(
                protocol, ", ".join(str(p) for p in SUPPORTED_PROTOCOLS)
            )
        )


def layout_payload(buttons):
    """The JSON the panel parses at AD_CFG_END, as the reference host builds it."""
    return json.dumps({"buttons": buttons}, ensure_ascii=True, separators=(",", ":"))


def layout_lines(payload):
    """Every line of one layout push, newline not included."""
    lines = [CFG_BEGIN]
    for i in range(0, len(payload), CFG_CHUNK):
        lines.append("AD_CFG_DATA " + payload[i : i + CFG_CHUNK])
    lines.append(CFG_END)
    return lines


def is_lucide(name):
    """icon_pack.h deck_lucide_glyph: `lc:` and four lower-case hex digits
    naming a glyph in the pack."""
    if not isinstance(name, str) or len(name) != 7 or not name.startswith("lc:"):
        return False
    digits = name[3:]
    if any(c not in "0123456789abcdef" for c in digits):
        return False
    code = int(digits, 16)
    if not LUCIDE_FIRST <= code <= LUCIDE_LAST:
        return False
    offset = code - LUCIDE_FIRST
    return bool(LUCIDE_MASK[offset // 8] >> (offset % 8) & 1)


def rail_line(shortcuts):
    """The AD_RAIL line for the keys button and one shortcut per further page.

    `shortcuts` is (page name, icon) for every page after the first.  The
    firmware always draws a keys button: with none in the list it inserts one
    at index 0 (ui.cpp build_rail).  So the list names it first, rail index N
    is page N, and the keys button is the first page.  With the keys screen
    showing, a tap on it or a swipe right sends {"type":"rail","i":0}
    (ui.cpp rail_pressed, swipe).
    """
    rail = [{"k": "keys"}]
    for name, icon in shortcuts:
        rail.append({"k": "page", "p": PROFILE, "g": name, "i": icon})
    return (
        RAIL
        + " "
        + json.dumps({"rail": rail}, ensure_ascii=True, separators=(",", ":"))
    )


def context_line(page_name):
    """AD_CONTEXT: the header's profile and page, which light the page's
    rail button."""
    return (
        CONTEXT
        + " "
        + json.dumps(
            {"profile": PROFILE, "page": page_name, "canBack": False},
            ensure_ascii=True,
            separators=(",", ":"),
        )
    )


def notify_line(level, seconds, text):
    """AD_NOTIFY: `text` in a banner of `level` (info, ok, warn or error) for
    `seconds`, on one line, as the firmware parses it."""
    text = " ".join(str(text).split())[:NOTICE_TEXT_MAX]
    seconds = max(1, min(NOTICE_SECONDS_MAX, int(seconds)))
    return "{} {} {} {}".format(NOTIFY, level, seconds, text)


def feedback(button_id, ok):
    return "AD_FEEDBACK {} {}".format("ok" if ok else "alert", button_id)


def time_line(utc):
    """Set the panel's clock to `utc`, shown as a 24-hour clock.

    main.cpp parses "YYYY-MM-DDTHH:MM:SS" and the optional " 12h" or " 24h"
    after it.  The panel keeps no zone (time_service.c runs in UTC0), so it
    shows whatever time the host sends: here the host's UTC, with no "Z".
    """
    return "{} {:%Y-%m-%dT%H:%M:%S} 24h".format(TIME, utc)


def parse_line(line):
    """A panel line as a dict for JSON events, else None (text answers)."""
    if not line.startswith("{"):
        return None
    try:
        message = json.loads(line)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def wire_seconds(n_bytes, baud=BAUD):
    """Time to clock n_bytes through a real 8N1 UART at baud."""
    return n_bytes * 10.0 / baud
