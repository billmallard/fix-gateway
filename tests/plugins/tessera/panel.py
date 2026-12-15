"""A scripted Tessera panel: a serial peer on a pty that follows the firmware.

Behaviour is taken from tessera-deck 5ab2486e: docs/PROTOCOL.md for the
messages, main/main.cpp usb_console_task for the line handling, and
main/deck_model.c for layout validation (deck_model_buttons_from_json), the
in-place versus rebuild rule (same_structure) and press events
(record_event).  Each rule cites what it mirrors, so a reader can check it.
The rail (TESS3) follows v1.2.12, where it is unchanged from 5ab2486e:
deck_model.c deck_model_rail_from_json for AD_RAIL, and ui.cpp build_rail,
rail_pressed and refresh_rail for what the panel draws and sends.

The plugin opens a stable symlink, so `unplug()` and `plug()` can swap the
pty underneath it the way a USB re-enumeration swaps the device node.
"""

import datetime
import json
import os
import re
import select
import threading
import time
import tty

BOARD_ID = "tessera-p4"
LINE_MAX = 1099  # main.cpp: line[1100]
LAYOUT_MAX = 8192  # main.cpp: LAYOUT_MAX
MAX_KEYS = 18  # deck_model.h: DECK_MAX_BUTTONS
LABEL_MAX = 24  # deck_model.h: DECK_BUTTON_LABEL_MAX
GAUGE_TEXT_MAX = 7  # deck_model.h: DECK_GAUGE_TEXT_MAX
_HEX = re.compile(r"^#?[0-9A-Fa-f]{6}$")  # parse_color_hex accepts an optional '#'
_TIME = re.compile(r"^(\d{1,4})-(\d{1,2})-(\d{1,2})T(\d{1,2}):(\d{1,2}):(\d{1,2})")
# Fields deck_model.c same_structure ignores: they change in place.
LIVE_FIELDS = {"label", "color", "sub", "progress"}
RAIL_MAX = 7  # deck_model.h: DECK_RAIL_MAX
RAIL_KINDS = ("keys", "agents", "mixer", "status", "page", "act")
VIEWS = ("keys", "agents", "mixer", "status")


def _valid_color(value):
    return isinstance(value, str) and bool(_HEX.match(value))


def parse_layout(text):
    """deck_model_buttons_from_json: the key list, or None for INVALID."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    buttons = data.get("buttons") if isinstance(data, dict) else None
    if not isinstance(buttons, list) or len(buttons) > MAX_KEYS:
        return None
    seen = set()
    keys = []
    for item in buttons:
        if not isinstance(item, dict):
            return None
        key_id, label = item.get("id"), item.get("label")
        if (
            isinstance(key_id, bool)
            or not isinstance(key_id, (int, float))
            or not 1 <= key_id <= MAX_KEYS
            or key_id != int(key_id)
            or not isinstance(label, str)
            or not label
            or int(key_id) in seen
        ):
            return None
        seen.add(int(key_id))
        if "color" in item and not _valid_color(item["color"]):
            return None
        gauge = item.get("gauge")
        if isinstance(gauge, dict):
            if not isinstance(gauge.get("p"), (int, float)) or not isinstance(
                gauge.get("t"), str
            ):
                return None
        for style in ("bg", "text_color", "border"):
            if style in item and not _valid_color(item[style]):
                return None
        key = dict(item)
        key["id"] = int(key_id)
        key["label"] = label[:LABEL_MAX]  # copy_text truncates
        if isinstance(gauge, dict):
            key["gauge"] = dict(gauge, t=gauge["t"][:GAUGE_TEXT_MAX])
        keys.append(key)
    return keys


def parse_rail(text):
    """deck_model_rail_from_json: the rail entries, or None for INVALID."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    rail = data.get("rail") if isinstance(data, dict) else None
    if not isinstance(rail, list) or len(rail) > RAIL_MAX:
        return None
    entries = []
    for item in rail:
        kind = item.get("k") if isinstance(item, dict) else None
        if kind not in RAIL_KINDS:
            return None
        if kind == "page" and not (item.get("p") and item.get("g")):
            return None
        entries.append(dict(item))
    return entries


def drawn_rail(entries):
    """ui.cpp build_rail: no entries is an older host's four screens, and a
    rail with no keys button gets one inserted first while there is room."""
    if not entries:
        entries = [{"k": k} for k in VIEWS]
    if not any(e["k"] == "keys" for e in entries) and len(entries) < RAIL_MAX:
        entries = [{"k": "keys"}] + entries
    return entries
def parse_time(text):
    """main.cpp AD_TIME and time_service_set_from_host: the time, or None."""
    match = _TIME.match(text)  # sscanf "%4d-%2d-%2dT%2d:%2d:%2d"
    if not match:
        return None
    year, month, day, hour, minute, second = (int(g) for g in match.groups())
    if year < 2024:
        return None
    try:
        return datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def parse_notice(text):
    """deck_model.c deck_model_notice_from_line (v1.2.12): "<level> <seconds>
    <text>", a level of info, ok, warn or error, 1 to 30 seconds and some
    text.  (level, seconds, text), or None for INVALID."""
    parts = text.split(" ", 2)
    if len(parts) != 3 or parts[0] not in ("info", "ok", "warn", "error"):
        return None
    if not parts[1].isdigit() or not 1 <= int(parts[1]) <= 30 or not parts[2]:
        return None
    return parts[0], int(parts[1]), parts[2]


def structure(keys):
    """What same_structure compares: everything but the live fields."""
    shaped = []
    for key in keys:
        shape = {k: v for k, v in key.items() if k not in LIVE_FIELDS}
        if "gauge" in shape:
            shape["gauge"] = {
                k: v for k, v in shape["gauge"].items() if k not in ("p", "t")
            }
        shaped.append(shape)
    return shaped


class ScriptedPanel:
    def __init__(
        self,
        link_path,
        boot_id=1234,
        board=BOARD_ID,
        firmware="0.9.0",
        protocol=4,
        reset="poweron",
        layout_max=LAYOUT_MAX,
        ignore_rail=False,
        clock_12h=False,
        notify=False,
        ignore_cfg_end=0,
        ignore_get_info=0,
    ):
        self.link_path = link_path
        self.boot_id = boot_id
        self.board = board
        self.firmware = firmware
        self.protocol = protocol
        self.reset = reset
        self.layout_max = layout_max
        # get_info's "notify":1, firmware 1.2.12's AD_NOTIFY banner; 0.9.0
        # sends no such field.
        self.notify = notify
        # Script knobs
        self.silent = False  # answer nothing at all (a hung panel, or another device)
        # Swallow this many AD_CFG_END lines unanswered.  Set it here, not on
        # the panel after rig(): the plugin is already running by then, and a
        # loaded host can answer the first page before the attribute lands.
        self.ignore_cfg_end = ignore_cfg_end
        # Swallow this many get_info lines unanswered: a panel still booting,
        # or a request lost as the port re-enumerates (TESSRC1).  Set it here
        # for the first connect, for the same reason as ignore_cfg_end.
        self.ignore_get_info = ignore_get_info
        self.ignore_rail = ignore_rail  # swallow AD_RAIL lines unanswered
        self.press_before_info = (
            None  # a key id pressed just before the next info answer
        )
        # Records
        self.received = []  # (monotonic time, line)
        self.layout = None  # the keys the panel shows
        self.layouts_accepted = 0
        self.rebuilds = 0  # accepted layouts that changed structure (a full redraw)
        self.feedback = []  # (kind, id)
        self.notices = []  # (level, seconds, text) of every banner shown
        self.clock = None  # the time last set by AD_TIME (the panel has no zone)
        # time_service.c starts 24-hour; True is a panel an earlier host set to 12h.
        self.clock_12h = clock_12h
        self.answers = []  # every line the panel sent
        self.rail = []  # the host's AD_RAIL entries; empty until one is accepted
        self.view = "keys"
        self.context = {
            "profile": "LOCAL",
            "page": "MAIN",
        }  # deck_model_set_context defaults
        self._event_id = 0
        self._cfg = None
        self._cfg_too_big = False
        self._master = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.plug()

    # -- the cable -------------------------------------------------------

    def plug(self):
        master, slave = os.openpty()
        tty.setraw(slave)
        path = os.ttyname(slave)
        # Held open: with no slave fd open, a read on the master fails (EIO)
        # before the plugin has opened the port.
        self._slave = slave
        if os.path.lexists(self.link_path):
            os.unlink(self.link_path)
        os.symlink(path, self.link_path)
        self._master = master
        self._rx = bytearray()
        self._overflow = False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def unplug(self):
        self._stop.set()
        self._thread.join(2)
        os.close(self._master)
        os.close(self._slave)
        self._master = None
        os.unlink(self.link_path)

    def reboot(self, boot_id, reset="sw", replug=True):
        """A restart: new bootId, the layout reverts to the saved one."""
        if replug:
            self.unplug()
        self.boot_id, self.reset = boot_id, reset
        self._event_id = 0  # deck_events_emitted is per boot
        # Rail, view and header live in RAM only (deck_model.c s_rail).
        self.rail, self.view = [], "keys"
        self.context = {"profile": "LOCAL", "page": "MAIN"}
        self.clock = None  # a power-on restart starts the chip in 1970
        if replug:
            self.plug()

    def close(self):
        if self._master is not None:
            self.unplug()

    # -- the panel -------------------------------------------------------

    def send(self, line):
        self.answers.append(line)
        os.write(self._master, (line + "\n").encode())

    def press(self, button, hold=False):
        """record_event: a press on a key not in the layout makes no event."""
        with self._lock:
            key = next((k for k in self.layout or [] if k["id"] == button), None)
            if key is None:
                return False
            self._event_id += 1
            event = {
                "type": "deck_event",
                "id": self._event_id,
                "button": button,
                "label": key["label"],
            }
            if hold:
                event["hold"] = True
            self.send(json.dumps(event, separators=(",", ":")))
            return True

    def drawn_rail(self):
        with self._lock:
            return drawn_rail(self.rail)

    def tap_rail(self, index):
        """ui.cpp rail_pressed: what a touch on rail button `index` sends."""
        with self._lock:
            rail = drawn_rail(self.rail)
            if not 0 <= index < len(rail):
                return False
            kind = rail[index]["k"]
            line = json.dumps({"type": "rail", "i": index}, separators=(",", ":"))
            if kind in VIEWS:
                self.send(
                    json.dumps(
                        {"type": "view", "v": VIEWS.index(kind)}, separators=(",", ":")
                    )
                )
                # Keys while the keys show: back to the first page.
                if kind == "keys" and self.view == "keys":
                    self.send(line)
                self.view = kind
                return True
            self.send(line)
            if kind == "page":
                self.view = "keys"
            return True

    def swipe_right(self):
        """ui.cpp swipe: Back, the line the keys button sends while the keys show."""
        with self._lock:
            rail = drawn_rail(self.rail)
            for i, entry in enumerate(rail):
                if entry["k"] == "keys":
                    self.send(
                        json.dumps({"type": "rail", "i": i}, separators=(",", ":"))
                    )
                    return True
            return False

    def lit_rail(self):
        """ui.cpp refresh_rail: the index of the lit rail button, or None."""
        with self._lock:
            rail = drawn_rail(self.rail)
            for i, entry in enumerate(rail):
                if (
                    entry["k"] == "page"
                    and self.view == "keys"
                    and entry["p"] == self.context["profile"]
                    and entry["g"] == self.context["page"]
                ):
                    return i
            for i, entry in enumerate(rail):
                if entry["k"] == self.view:
                    return i
            return None

    def _run(self):
        while not self._stop.is_set():
            ready, _, _ = select.select([self._master], [], [], 0.02)
            if not ready:
                continue
            try:
                data = os.read(self._master, 4096)
            except OSError:
                return
            for ch in data:
                if ch == 0x0D:
                    continue
                if ch != 0x0A:
                    if len(self._rx) < LINE_MAX:
                        self._rx.append(ch)
                    else:
                        self._overflow = True
                    continue
                line, overflow = self._rx.decode("utf-8", "replace"), self._overflow
                self._rx, self._overflow = bytearray(), False
                if not overflow:  # main.cpp drops an overlong line unanswered
                    with self._lock:
                        self.received.append((time.monotonic(), line))
                        if not self.silent:
                            self._line(line)

    def _line(self, line):
        if line == '{"cmd":"get_info"}':
            if self.ignore_get_info > 0:
                self.ignore_get_info -= 1
                return
            if self.press_before_info is not None:
                # A press left over from before this get_info, sent ahead of the answer.
                self._event_id += 1
                self.send(
                    json.dumps(
                        {
                            "type": "deck_event",
                            "id": self._event_id,
                            "button": self.press_before_info,
                            "label": "OLD",
                        }
                    )
                )
                self.press_before_info = None
            self.send(
                json.dumps(
                    {
                        "type": "info",
                        "boardId": self.board,
                        "firmwareVersion": self.firmware,
                        "protocol": self.protocol,
                        "bootId": self.boot_id,
                        "uptime": 5,
                        "heap": 100000,
                        "psramFree": 1000000,
                        "reset": self.reset,
                        "ota": 1,
                        "layoutSaved": 0,
                        **({"notify": 1} if self.notify else {}),
                    },
                    separators=(",", ":"),
                )
            )
        elif line == "AD_CFG_BEGIN":
            self._cfg, self._cfg_too_big = "", False
            self.send("AD_CFG_BEGIN OK")
        elif line.startswith("AD_CFG_DATA ") and self._cfg is not None:
            chunk = line[12:]
            if len(self._cfg) + len(chunk) > self.layout_max:
                self._cfg, self._cfg_too_big = None, True
            else:
                self._cfg += chunk
        elif line == "AD_CFG_END":
            if self.ignore_cfg_end > 0:
                self.ignore_cfg_end -= 1
                self._cfg = None
                return
            keys = parse_layout(self._cfg) if self._cfg is not None else None
            if keys is not None:
                if self.layout is None or structure(keys) != structure(self.layout):
                    self.rebuilds += 1
                self.layout = keys
                self.layouts_accepted += 1
                self.send("AD_CFG_END OK {}".format(len(keys)))
            elif self._cfg_too_big:
                self.send("AD_CFG_END TOO_BIG {}".format(self.layout_max))
            else:
                self.send("AD_CFG_END INVALID")
            self._cfg, self._cfg_too_big = None, False
        elif line.startswith("AD_FEEDBACK "):
            parts = line[12:].split()
            if len(parts) == 2 and parts[1].isdigit() and int(parts[1]) > 0:
                self.feedback.append((parts[0], int(parts[1])))
                self.send("AD_FEEDBACK OK")
            else:
                self.send("AD_FEEDBACK INVALID")
        elif line.startswith("AD_RAIL ") and self.ignore_rail:
            return
        elif line.startswith("AD_RAIL "):
            rail = parse_rail(line[8:])
            if rail is not None:
                self.rail = rail
            self.send("AD_RAIL {}".format("OK" if rail is not None else "INVALID"))
        elif line.startswith("AD_VIEW "):
            ok = line[8:] in VIEWS
            if ok:
                self.view = line[8:]
            self.send("AD_VIEW {}".format("OK" if ok else "INVALID"))
        elif line.startswith("AD_CONTEXT "):
            try:
                context = json.loads(line[11:])
            except ValueError:
                context = None
            ok = (
                isinstance(context, dict)
                and isinstance(context.get("profile"), str)
                and isinstance(context.get("page"), str)
            )
            if ok:
                self.context = {"profile": context["profile"], "page": context["page"]}
            self.send("AD_CONTEXT {}".format("OK" if ok else "INVALID"))
        elif line.startswith("AD_TIME "):
            when = parse_time(line[8:])
            if when is not None:
                self.clock = when
                # The format is whatever follows the first space after the time.
                rest = line[8:]
                fmt = rest[rest.index(" ") :] if " " in rest else None
                if fmt in (" 12h", " 24h"):
                    self.clock_12h = fmt == " 12h"
            self.send("AD_TIME {}".format("OK" if when is not None else "INVALID"))
        elif line.startswith("AD_NOTIFY "):
            notice = parse_notice(line[10:])
            if notice is not None and self.notify:
                self.notices.append(notice)
            self.send("AD_NOTIFY {}".format("OK" if notice is not None else "INVALID"))
        # AD_PING has no answer; any other line is ignored here.

    # -- what the tests read ---------------------------------------------

    def lines(self, prefix=""):
        with self._lock:
            return [(t, line) for t, line in self.received if line.startswith(prefix)]
