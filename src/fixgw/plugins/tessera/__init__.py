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

"""Host for a Tessera touch panel (TESS1 spike, AER-5754).

The panel is a GUITION JC1060P470C running the open Tessera "Stream Deck"
firmware.  It holds no actions: this plugin pushes a page of text keys
built from FIX values and turns each press into the FIX writes the page file
names.  The rail down the panel's left edge holds one button per page (TESS3,
AER-6960).  A page file with `kind: flightplan` is the fixed flight plan page
(TESS7, AER-7035), which commands the plan through FPLCMD.  The protocol is in
protocol.py; a page in page.py, the flight plan page in fplpage.py; the
behaviour in doc/plugins/tessera.md.

One thread owns the serial port.  It handshakes, sends the rail, pings every
second, pushes the shown page when a value on it changes (waiting for each
push's answer, with one resend), sets the panel's clock to UTC, answers presses
and rail taps, and reconnects after an unplug, a refused or silent handshake,
or a panel that stops answering.  FPLCMDACK answers and knob steps arrive on
the database's callbacks, on the writer's thread, and wait in a queue for this
thread.
"""

import datetime
import os
import threading
import time
from collections import OrderedDict, deque

import yaml

import serial

import fixgw.plugin as plugin
from . import fplpage, protocol
from .fplpage import FplPage
from .page import Page, PageError

# CONFIGPATH is added to every plugin's config by the server.
_KNOWN_CONFIG = {
    "port",
    "page",
    "pages",
    "min_refresh",
    "identify_interval",
    "reconnect_interval",
    "CONFIGPATH",
}
READ_TIMEOUT = 0.05  # s; the loop's tick
RX_MAX = 32768  # bytes buffered without a newline before the link is reset


def load_page(path):
    """A page file: `kind: flightplan` is the fixed flight plan page, and
    anything else a page of keys."""
    with open(path) as f:
        data = yaml.safe_load(f)
    if isinstance(data, dict) and "kind" in data:
        if data["kind"] != "flightplan":
            raise PageError("kind {!r}: the only kind is flightplan".format(data["kind"]))
        return FplPage(data)
    return Page(data)


def _page_entries(config):
    """(path, rail icon) per page, in rail order.  `pages` lists them; the
    older single `page` is a list of one.  The first page is the panel's own
    keys button, so it takes no icon; every later one needs one."""
    if "pages" in config and "page" in config:
        raise PageError("give pages or page, not both")
    if "pages" not in config:
        return [(config.get("page", "tessera/page.yaml"), None)]
    entries = config["pages"]
    if not isinstance(entries, list) or not entries:
        raise PageError("pages is a list of {file: ..., icon: ...}")
    if len(entries) > protocol.RAIL_MAX:
        raise PageError("more than {} pages".format(protocol.RAIL_MAX))
    result = []
    for n, entry in enumerate(entries):
        if (
            not isinstance(entry, dict)
            or not set(entry) <= {"file", "icon"}
            or not isinstance(entry.get("file"), str)
        ):
            raise PageError("page {}: {{file: PATH, icon: lc:XXXX}}".format(n + 1))
        icon = entry.get("icon")
        if n == 0 and icon is not None:
            raise PageError(
                "page 1 is the panel's keys button, which draws its own icon"
            )
        if n > 0 and not protocol.is_lucide(icon):
            raise PageError(
                "page {}: icon {!r} is not a glyph in the firmware's pack".format(
                    n + 1, icon
                )
            )
        result.append((entry["file"], icon))
    return result


class LinkError(Exception):
    """The panel went away or stopped answering; the session must reconnect."""


class SerialLink:
    """Line framing over one open serial port."""

    def __init__(self, port):
        self.port = port
        self.rx = bytearray()

    @classmethod
    def open(cls, path):
        try:
            port = serial.Serial(path, baudrate=protocol.BAUD, timeout=READ_TIMEOUT)
        except (serial.SerialException, OSError) as exc:
            raise LinkError("cannot open {}: {}".format(path, exc)) from exc
        return cls(port)

    def send(self, line):
        raw = (line + "\n").encode("utf-8")
        try:
            if self.port.write(raw) != len(raw):
                raise LinkError("incomplete write")
        except (serial.SerialException, OSError) as exc:
            raise LinkError("write failed: {}".format(exc)) from exc

    def lines(self):
        try:
            self.rx.extend(self.port.read(self.port.in_waiting or 1))
        except (serial.SerialException, OSError) as exc:
            raise LinkError("read failed: {}".format(exc)) from exc
        if len(self.rx) > RX_MAX:
            self.rx.clear()
            raise LinkError("no newline in {} bytes".format(RX_MAX))
        result = []
        while (end := self.rx.find(b"\n")) >= 0:
            result.append(bytes(self.rx[:end]).decode("utf-8", "replace").strip())
            del self.rx[: end + 1]
        return result

    def discard_input(self):
        try:
            self.port.reset_input_buffer()
        except (serial.SerialException, OSError) as exc:
            raise LinkError("reset failed: {}".format(exc)) from exc
        self.rx.clear()

    def close(self):
        try:
            self.port.close()
        except Exception:
            pass


class MainThread(threading.Thread):
    # The protocol's timings, as attributes so tests can shorten them.
    ping_interval = protocol.PING_INTERVAL
    ack_seconds = protocol.CFG_ACK_SECONDS
    handshake_seconds = protocol.HANDSHAKE_SECONDS
    time_interval = protocol.TIME_INTERVAL
    # The engine answers FPLCMD inside the write (its FPLCMD callback), so
    # this is for an engine that does not: the press flashes red after it.
    command_seconds = 2.0

    def __init__(
        self,
        parent,
        pages,
        icons,
        opener=SerialLink.open,
        clock=time.monotonic,
        utcnow=lambda: datetime.datetime.now(datetime.timezone.utc),
    ):
        super().__init__(daemon=True)
        self.parent = parent
        self.log = parent.log
        self.pages = pages
        # icons[n] is the rail icon of page n; the first page is the keys
        # button, which draws its own.
        self.icons = icons
        # The page the pilot chose.  It outlives a reconnect, so a replugged
        # panel comes back on the same page.
        self.current = 0
        self.opener = opener
        self.clock = clock
        self.utcnow = utcnow
        cfg = parent.config
        self.port_path = cfg.get("port")
        self.min_refresh = float(cfg.get("min_refresh", 0.1))
        self.identify_interval = float(cfg.get("identify_interval", 10.0))
        self.reconnect_interval = float(cfg.get("reconnect_interval", 2.0))
        self.stopping = threading.Event()
        self.dirty = threading.Event()
        self.connected = False
        self.info = {}
        self.boot_id = None
        self.last_error = ""
        self.counters = OrderedDict(
            (name, 0)
            for name in (
                "connects",
                "refused",
                "pushes",
                "acks",
                "resends",
                "invalid",
                "too_big",
                "presses",
                "alerts",
                "rails",
                "rail_taps",
                "pings",
                "clock_sets",
                "restarts",
                "commands",
                "refusals",
                "knob_steps",
            )
        )
        # ("ack", value, FPLMSG) and ("knob", steps), from db callbacks.
        self.events = deque()
        self.last_seq = 0
        self._warned = set()
        self.reset_session()

    # -- loop ----------------------------------------------------------

    def run(self):
        while not self.stopping.is_set():
            link = None
            try:
                link = self.opener(self.port_path)
                self.session(link)
            except (LinkError, protocol.Rejected) as exc:
                if isinstance(exc, protocol.Rejected):
                    self.counters["refused"] += 1
                self.last_error = str(exc)
                self._once(str(exc), "Tessera: {}".format(exc))
            finally:
                self.connected = False
                if link is not None:
                    link.close()
            self.stopping.wait(self.reconnect_interval)

    def stop(self):
        self.stopping.set()

    def handshake(self, link):
        """Ask the device who it is.  Press events that arrive before the
        answer belong to an earlier session and are dropped unanswered."""
        link.discard_input()
        link.send(protocol.GET_INFO)
        deadline = self.clock() + self.handshake_seconds
        while self.clock() < deadline and not self.stopping.is_set():
            for line in link.lines():
                message = protocol.parse_line(line)
                if message and message.get("type") == "info":
                    protocol.check_info(message)
                    return message
        raise LinkError(
            "{} did not identify itself as a Tessera panel".format(self.port_path)
        )

    def session(self, link):
        info = self.handshake(link)
        self.info = info
        self._note_boot(info)
        self.connected = True
        self.counters["connects"] += 1
        self._warned.clear()
        self.log.info(
            "Tessera panel on {}: firmware {}, boot {}".format(
                self.port_path, info.get("firmwareVersion"), info.get("bootId")
            )
        )
        self.reset_session()
        self.send_rail(link)
        self.dirty.set()
        while not self.stopping.is_set():
            for line in link.lines():
                self.handle(link, line)
            now = self.clock()
            if now - self.last_ping >= self.ping_interval:
                link.send(protocol.PING)
                self.counters["pings"] += 1
                self.last_ping = now
            if now >= self.time_due:
                link.send(protocol.time_line(self.utcnow()))
                self.counters["clock_sets"] += 1
                self.time_due = now + self.time_interval
            if self.ack_due is not None and now >= self.ack_due:
                if self.attempts >= 2:
                    raise LinkError("the panel did not answer the page twice")
                self.log.warning(
                    "Tessera: no answer to the page in {} s; sending it once more".format(
                        self.ack_seconds
                    )
                )
                self.counters["resends"] += 1
                self.send_page(link, self.sent)
            self.identify(link, now)
            self.drain(link, now)
            if (
                self.dirty.is_set()
                and self.ack_due is None
                and not self.rejected
                and now - self.last_push >= self.min_refresh
            ):
                self.dirty.clear()
                shown = self.current
                payload = protocol.layout_payload(
                    self.pages[shown].buttons(self.parent.db_read)
                )
                if (shown, payload) != (self.acked_page, self.acked):
                    if len(payload) > protocol.LAYOUT_MAX:
                        self.rejected = True
                        self.log.error(
                            "Tessera: the page is {} bytes; the panel takes {}".format(
                                len(payload), protocol.LAYOUT_MAX
                            )
                        )
                    else:
                        if shown != self.context_page:
                            link.send(protocol.context_line(self.pages[shown].name))
                            self.context_page = shown
                        self.attempts = 0
                        self.sent_page = shown
                        self.send_page(link, payload)

    def reset_session(self):
        self.acked = None  # the payload the panel accepted this session
        self.acked_page = None  # the page index of that payload
        self.sent = None  # the payload awaiting an answer
        self.sent_page = None
        self.context_page = None  # the page the panel's header names
        self.rail_ok = False  # the panel accepted this session's rail
        self.ack_due = None
        self.attempts = 0
        self.rejected = False
        self.last_push = float("-inf")
        self.last_ping = float("-inf")
        self.time_due = float("-inf")  # the clock is set on connect
        self.identify_due = self.clock() + self.identify_interval
        self.identify_deadline = None
        self.identify_misses = 0
        # (button, seq, deadline, page) of a command press whose feedback
        # waits for FPLCMDACK.
        self.awaiting = None

    def send_rail(self, link):
        """The rail, and the keys screen to the front: a panel that a PC host
        or its own default rail left on another screen would hide our page.
        The panel keeps neither through a restart (deck_model.c s_rail)."""
        shortcuts = [(page.name, icon) for page, icon in zip(self.pages, self.icons)]
        self.rail_ok = False
        self.context_page = None
        self.counters["rails"] += 1
        link.send(protocol.rail_line(shortcuts[1:]))
        link.send(protocol.VIEW_KEYS)

    def send_page(self, link, payload):
        for line in protocol.layout_lines(payload):
            link.send(line)
        self.sent = payload
        self.attempts += 1
        self.counters["pushes"] += 1
        self.last_push = self.clock()
        self.ack_due = self.last_push + self.ack_seconds

    def identify(self, link, now):
        """Ask get_info every identify_interval: a new bootId means the panel
        restarted behind an open port, and two unanswered asks mean it hung."""
        if self.identify_deadline is not None and now >= self.identify_deadline:
            self.identify_deadline = None
            self.identify_misses += 1
            if self.identify_misses >= 2:
                raise LinkError("the panel stopped answering get_info")
        if self.identify_deadline is None and now >= self.identify_due:
            link.send(protocol.GET_INFO)
            self.identify_due = now + self.identify_interval
            self.identify_deadline = now + self.handshake_seconds

    # -- lines from the panel -------------------------------------------

    def handle(self, link, line):
        if line.startswith(protocol.CFG_END + " "):
            self.cfg_answer(line)
            return
        if line == protocol.RAIL + " OK":
            self.rail_ok = True
            return
        for answer in (protocol.RAIL, protocol.VIEW, protocol.CONTEXT):
            if line == answer + " INVALID":
                self.log.error("Tessera: the panel refused {}".format(answer))
                return
        if line == protocol.TIME + " INVALID":
            # time_service.c refuses a year before 2024: the host clock is unset.
            self._once("time", "Tessera: the panel refused the host's clock")
            return
        message = protocol.parse_line(line)
        if not message:
            return
        kind = message.get("type")
        if kind == "deck_event" and type(message.get("button")) is int:
            self.press(link, message["button"], message.get("hold") is True)
        elif kind == "rail" and type(message.get("i")) is int:
            self.rail_tap(message["i"])
        elif kind == "info":
            self.identify_deadline = None
            self.identify_misses = 0
            if message.get("bootId") != self.boot_id:
                self._note_boot(message)
                # The restarted panel shows the layout it saved, not ours:
                # presses wait until it accepts the page again.  Its rail is
                # its own default again too, and a power-on restart also
                # clears its clock, so the time goes again.
                self.acked = self.acked_page = None
                self.send_rail(link)
                self.time_due = float("-inf")
                self.dirty.set()

    def cfg_answer(self, line):
        if self.ack_due is None:
            return  # a late answer to a push already resent and answered
        self.ack_due = None
        answer = line[len(protocol.CFG_END) + 1 :]
        if answer.startswith("OK"):
            self.acked, self.acked_page = self.sent, self.sent_page
            self.counters["acks"] += 1
            return
        # INVALID and TOO_BIG are answers about the page, so sending it again
        # would get the same answer.  Stop pushing until the next connection.
        self.rejected = True
        if answer.startswith("TOO_BIG"):
            self.counters["too_big"] += 1
        else:
            self.counters["invalid"] += 1
        self.log.error("Tessera: the panel refused the page: {}".format(answer))

    def press(self, link, button, hold):
        self.counters["presses"] += 1
        ok = False
        if self.acked is None:
            # The panel is showing a layout we did not give it this session.
            self._once(
                "unacked",
                "Tessera: press on key {} before the panel accepted the page; ignored".format(
                    button
                ),
            )
        elif hold:
            self._once(
                "hold",
                "Tessera: long press on key {}; the page has no long-press actions".format(
                    button
                ),
            )
        else:
            # The page the panel shows is the one it last accepted, which is
            # not yet the one a rail tap just chose.
            page = self.pages[self.acked_page]
            if getattr(page, "is_command", lambda _b: False)(button):
                if self.command(link, page, button):
                    return  # the feedback waits for FPLCMDACK
                self.counters["alerts"] += 1
                link.send(protocol.feedback(button, False))
                return
            writes = page.writes(button)
            try:
                for key, value in writes:
                    self.parent.db_write(key, value)
                ok = bool(writes)
            except Exception as exc:
                self.log.error(
                    "Tessera: press on key {} failed: {!r}".format(button, exc)
                )
        if not ok:
            self.counters["alerts"] += 1
        link.send(protocol.feedback(button, ok))

    def command(self, link, page, button):
        """Send the press's FPLCMD.  True when it went, and the feedback
        then waits for the engine's answer (drain)."""
        if self.awaiting is not None:
            # One command at a time: an answer must name its own press.
            self._once("busy", "Tessera: press on key {} while a command waits".format(button))
            return False
        cmd = page.command(button, self.parent.db_read)
        self.dirty.set()  # the status key says what was sent, or why not
        if cmd is None:
            self.counters["refusals"] += 1
            return False
        verb, arg = cmd
        seq = self.next_seq()
        text = "{} {}".format(seq, verb) if arg is None else "{} {} {}".format(seq, verb, arg)
        page.sent(seq, verb, arg)
        self.awaiting = (button, seq, self.clock() + self.command_seconds, page)
        self.counters["commands"] += 1
        try:
            self.parent.db_write("FPLCMD", text)
        except Exception as exc:
            self.awaiting = None
            page.answer(seq, False, "NOT SENT")
            self.log.error("Tessera: {} failed: {!r}".format(text, exc))
            return False
        return True

    def next_seq(self):
        """One past the highest seq sent or answered on the bus: the pyEfis
        FPL page, the map and this panel all write FPLCMD, and each takes
        the next seq after the last one seen, so no two send the same one
        (pyEfis fixbridge _next_seq)."""
        seen = max(
            fplpage.command_seq(self.parent.db_read(fplpage.CMD_KEY)[0]),
            abs(int(self.parent.db_read(fplpage.ACK_KEY)[0] or 0)),
        )
        self.last_seq = max(self.last_seq, seen) + 1
        return self.last_seq

    def on_ack(self, _key, value, _udata):
        """FPLCMDACK, on the writer's thread.  FPLMSG is written first
        (flightplan plugin), so it is the reason for this ack."""
        self.events.append(("ack", int(value[0]), self.parent.db_read(fplpage.MSG_KEY)[0]))
        self.dirty.set()

    def on_knob(self, _key, value, _udata):
        steps = int(value[0])
        if steps:
            self.events.append(("knob", steps))

    def drain(self, link, now):
        """Answers to command presses, and knob steps for the page shown."""
        while self.events:
            event = self.events.popleft()
            if event[0] == "knob":
                self.counters["knob_steps"] += abs(event[1])
                page = self.pages[self.current]
                knob = getattr(page, "knob", None)
                if knob is not None and knob(event[1], self.parent.db_read):
                    self.dirty.set()
                continue
            _kind, ack, msg = event
            if self.awaiting is not None and abs(ack) == self.awaiting[1]:
                button, seq, _deadline, page = self.awaiting
                self.awaiting = None
                page.answer(seq, ack > 0, msg)
                self.dirty.set()
                if ack < 0:
                    self.counters["alerts"] += 1
                link.send(protocol.feedback(button, ack > 0))
        if self.awaiting is not None and now >= self.awaiting[2]:
            button, seq, _deadline, page = self.awaiting
            self.awaiting = None
            page.answer(seq, None, "")
            self.dirty.set()
            self.counters["alerts"] += 1
            self.log.warning("Tessera: no FPLCMDACK for command {}".format(seq))
            link.send(protocol.feedback(button, False))

    def rail_tap(self, index):
        """{"type":"rail","i":N}: show page N and give the knob to what it
        names.  The firmware has already brought the keys screen forward."""
        self.counters["rail_taps"] += 1
        if not self.rail_ok:
            # Our rail is not up yet: N indexes the panel's default rail.
            self._once(
                "rail-unacked",
                "Tessera: rail tap {} before the panel accepted the rail; ignored".format(
                    index
                ),
            )
            return
        if not 0 <= index < len(self.pages):
            self._once(
                "rail-unknown", "Tessera: rail tap {} names no page".format(index)
            )
            return
        self.current = index
        self.dirty.set()
        try:
            for key, value in self.pages[index].focus_writes():
                self.parent.db_write(key, value)
        except Exception as exc:
            self.log.error(
                "Tessera: focus for page {} failed: {!r}".format(index + 1, exc)
            )

    # -- helpers -------------------------------------------------------

    def _note_boot(self, info):
        boot = info.get("bootId")
        if self.boot_id is not None and boot != self.boot_id:
            self.counters["restarts"] += 1
            reason = info.get("reset")
            message = "Tessera panel restarted (reset: {})".format(reason)
            if reason in protocol.CRASH_RESETS:
                self.log.warning(message)
            else:
                self.log.info(message)
        self.boot_id = boot

    def _once(self, reason, message):
        if reason in self._warned:
            self.log.debug(message)
        else:
            self._warned.add(reason)
            self.log.warning(message)

    def mark_dirty(self, *_args):
        self.dirty.set()


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        for key in sorted(set(config) - _KNOWN_CONFIG):
            self.log.warning("Unknown configuration option '{}' ignored".format(key))
        try:
            entries = _page_entries(config)
        except PageError as exc:
            self.log.error("Tessera pages: {}".format(exc))
            raise plugin.PluginFail from exc
        self.pages, self.icons = [], []
        for path, icon in entries:
            if not os.path.isabs(path) and config.get("CONFIGPATH"):
                path = os.path.join(config["CONFIGPATH"], path)
            try:
                page = load_page(path)
                for key in page.named_keys():
                    self.db_get_item(
                        key
                    )  # KeyError: the page names a key the database lacks
                for key in page.pulsed_keys():
                    if self.db_get_item(key).typestring != "bool":
                        raise PageError("pulse key {} is not a bool".format(key))
            except (OSError, PageError, KeyError) as exc:
                self.log.error("Tessera page {}: {!r}".format(path, exc))
                raise plugin.PluginFail from exc
            self.pages.append(page)
            self.icons.append(icon)
        names = [page.name for page in self.pages]
        if len(set(names)) != len(names):
            # The rail lights the button whose page name the header shows.
            self.log.error("Tessera pages: two pages share a name: {}".format(names))
            raise plugin.PluginFail
        self.thread = MainThread(self, self.pages, self.icons)

    def shown_keys(self):
        return sorted({key for page in self.pages for key in page.shown_keys()})

    def _callbacks(self):
        result = [(key, self.thread.mark_dirty) for key in self.shown_keys()]
        fpl = [page for page in self.pages if isinstance(page, FplPage)]
        if fpl:
            result.append((fplpage.ACK_KEY, self.thread.on_ack))
        for key in sorted({page.knob_key for page in fpl if page.knob_key}):
            result.append((key, self.thread.on_knob))
        return result

    def run(self):
        for key, function in self._callbacks():
            self.db_callback_add(key, function)
        self.thread.start()

    def stop(self):
        for key, function in self._callbacks():
            self.db_callback_del(key, function)
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(1.0)
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        t = self.thread
        status = OrderedDict()
        status["Port"] = t.port_path
        status["Connected"] = t.connected
        status["Firmware"] = t.info.get("firmwareVersion")
        status["Boot Id"] = t.boot_id
        status["Page"] = t.pages[t.current].name
        for name, value in t.counters.items():
            status[name.replace("_", " ").title()] = value
        status["Last Error"] = t.last_error
        return status
