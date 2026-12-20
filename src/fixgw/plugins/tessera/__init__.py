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
AER-6960).  The protocol is in protocol.py; a page in page.py; the behaviour
in doc/plugins/tessera.md.

One thread owns the serial port.  It handshakes, sends the rail, pings every
second, pushes the shown page when a value on it changes (waiting for each
push's answer, with one resend), sets the panel's clock to UTC, answers presses
and rail taps, and reconnects after an unplug, a refused or silent handshake,
or a panel that stops answering.
"""

import datetime
import os
import threading
import time
from collections import OrderedDict

import serial

import fixgw.plugin as plugin
from fixgw.autopilot import MSG_HOLD_S
from . import autopilot, protocol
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
# Page files no longer shipped, each with what took its place.  One COM page
# took over from the page per radio (TESS6f, AER-7528), which had been renamed
# off Windows-reserved device names (TESS6e, AER-7392); two rail slots for one
# COM page is also what left no room for AUDIO and NAV.  The transponder page
# took the TESS1 spike page's first slot (XPDR2, Bill 2026-12-20, AER-8519).
# An installed connections/tessera.yaml the user edited keeps the old names,
# and the seeding never deletes the old files, so they still load, with a
# warning that they are no longer kept current.
_COM_INSTEAD = (
    "tessera/com.yaml",
    "shows both radios on one rail slot: list it in connections/tessera.yaml "
    "in place of the old COM pages",
)
_RETIRED_PAGES = {
    "tessera/com1.yaml": _COM_INSTEAD,
    "tessera/com2.yaml": _COM_INSTEAD,
    "tessera/com_1.yaml": _COM_INSTEAD,
    "tessera/com_2.yaml": _COM_INSTEAD,
    "tessera/page.yaml": (
        "tessera/xpdr.yaml",
        "is the transponder, in the first slot: list it in "
        "connections/tessera.yaml in place of page.yaml.  Baro, the heading "
        "bug, course and CDI source stay on pyEfis's glass; map range is on "
        "the MAP page",
    ),
}
READ_TIMEOUT = 0.05  # s; the loop's tick
RX_MAX = 32768  # bytes buffered without a newline before the link is reset


def _page_entries(config):
    """(path, rail icon) per page, in rail order.  `pages` lists them; the
    older single `page` is a list of one.  The first page is the panel's own
    keys button, so it takes no icon; every later one needs one."""
    if "pages" in config and "page" in config:
        raise PageError("give pages or page, not both")
    if "pages" not in config:
        return [(config.get("page", "tessera/xpdr.yaml"), None)]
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
            # A write the panel never takes times out (SerialTimeoutException
            # is a SerialException) rather than holding the thread for good.
            port = serial.Serial(
                path,
                baudrate=protocol.BAUD,
                timeout=READ_TIMEOUT,
                write_timeout=protocol.WRITE_TIMEOUT,
            )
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
    ask_again_seconds = protocol.ASK_AGAIN_SECONDS
    down_log_interval = 60.0  # s between warnings while the panel is away
    time_interval = protocol.TIME_INTERVAL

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
        # Each page's view and station as the pilot chose them (page.State),
        # kept the same way.  The head's own: never written to the bus.
        self.states = [page.initial_state() for page in pages]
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
                "failed_handshakes",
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
                "notices",
                "restarts",
            )
        )
        self._warned = set()
        # When the panel was last lost (or the thread started), and when that
        # was last logged.
        self.down_since = self.down_logged = clock()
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
                if link is not None and not self.connected:
                    self.counters["failed_handshakes"] += 1
                self.last_error = str(exc)
                # What a booting panel printed changes every attempt; the
                # error itself is what is logged once.
                self._once(
                    str(exc).split("; it printed:")[0], "Tessera: {}".format(exc)
                )
            finally:
                if self.connected:
                    self.down_since = self.down_logged = self.clock()
                self.connected = False
                if link is not None:
                    link.close()
            self.still_down()
            self.stopping.wait(self.reconnect_interval)

    def still_down(self):
        """A warning every down_log_interval while the panel is away: each
        error is logged once, so without this a panel that never comes back
        goes quiet after its first failed attempt (TESSRC1, AER-8134)."""
        now = self.clock()
        if now - self.down_logged < self.down_log_interval:
            return
        self.down_logged = now
        self.log.warning(
            "Tessera: not connected for {:.0f} s ({} failed handshakes); "
            "last error: {}".format(
                now - self.down_since,
                self.counters["failed_handshakes"],
                self.last_error,
            )
        )

    def stop(self):
        self.stopping.set()

    def handshake(self, link):
        """Ask the device who it is, again every ask_again_seconds: a panel
        that has just booted or re-enumerated can lose a request.  Press
        events that arrive before the answer belong to an earlier session and
        are dropped unanswered."""
        link.discard_input()
        deadline = self.clock() + self.handshake_seconds
        asked = float("-inf")
        heard = []  # the last lines that were not protocol messages
        while self.clock() < deadline and not self.stopping.is_set():
            if self.clock() - asked >= self.ask_again_seconds:
                asked = self.clock()
                link.send(protocol.GET_INFO)
            for line in link.lines():
                message = protocol.parse_line(line)
                if message and message.get("type") == "info":
                    protocol.check_info(message)
                    return message
                if message is None and line:
                    heard = (heard + [line])[-4:]
        printed = ""
        if heard:
            printed = "; it printed: {}".format(" | ".join(heard)[-200:])
        raise LinkError(
            "{} did not identify itself as a Tessera panel in {} s{}".format(
                self.port_path, self.handshake_seconds, printed
            )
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
            self.notice(link)
            if self.pages[self.current].expire(
                self.states[self.current], now, self.parent.db_read
            ):
                self.dirty.set()
            if (
                self.dirty.is_set()
                and self.ack_due is None
                and not self.rejected
                and now - self.last_push >= self.min_refresh
            ):
                self.dirty.clear()
                shown = self.current
                tiles, drawn = self.pages[shown].render(
                    self.parent.db_read, self.states[shown]
                )
                payload = protocol.layout_payload(tiles)
                acked_state = self.acked_shown.state if self.acked_shown else None
                if (shown, drawn.state, payload) != (
                    self.acked_page,
                    acked_state,
                    self.acked,
                ):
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
                        self.sent_shown = drawn
                        self.send_page(link, payload)

    def reset_session(self):
        self.acked = None  # the payload the panel accepted this session
        self.acked_page = None  # the page index of that payload
        self.sent = None  # the payload awaiting an answer
        self.sent_page = None
        # What the sent and the accepted payloads showed (page.Shown): the
        # view, the station and each lamp as drawn, which a press acts on.
        self.sent_shown = None
        self.acked_shown = None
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
        # The APMSG text the banner last showed this session; "" for none.
        self.noticed = ""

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

    def notice(self, link):
        """The autopilot's message for the pilot (APMSG), such as why it
        refused a request, in the panel's warning banner (AER-7033).  A
        refused press changes no lamp, so without it the key looks dead.

        Shown while a page with mode keys is the one chosen, once per new
        message, for as long as the source holds a message on APMSG.  A
        message that arrives on another page shows when the pilot comes
        back to the autopilot page while it is still there.  An old, bad or
        failed APMSG is no message: stale state is removed, not shown."""
        if not self.info.get("notify") or not self.pages[self.current].modes:
            return
        value, _annunciate, old, bad, fail = self.parent.db_read(autopilot.MSG_KEY)[:5]
        text = value.strip() if isinstance(value, str) else ""
        if old or bad or fail:
            text = ""
        if text == self.noticed:
            return
        self.noticed = text
        if text:
            link.send(protocol.notify_line("warn", MSG_HOLD_S, text))
            self.counters["notices"] += 1

    # -- lines from the panel -------------------------------------------

    def handle(self, link, line):
        if line.startswith(protocol.CFG_END + " "):
            self.cfg_answer(line)
            return
        if line == protocol.RAIL + " OK":
            self.rail_ok = True
            return
        if line == protocol.NOTIFY + " INVALID":
            self._once("notify", "Tessera: the panel refused a message banner")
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
                self.acked = self.acked_page = self.acked_shown = None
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
            self.acked_shown = self.sent_shown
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
        else:
            # The page the panel shows is the one it last accepted, which is
            # not yet the one a rail tap just chose; and a press acts on that
            # page's view, station and lamps as the panel shows them.
            try:
                writes, changed = self.pages[self.acked_page].press(
                    button,
                    self.parent.db_read,
                    self.acked_shown,
                    self.states[self.acked_page],
                    now=self.clock(),
                    hold=hold,
                )
                for key, value in writes:
                    # A page file names the keys a press pulses or sets, so
                    # the scan cannot; a mode key's request is the first,
                    # the COM and NAV pages' FLIP-FLOP commands the next
                    # four, the audio page's requests the next, and the
                    # transponder's commands (XPDR2) the last.
                    # writes: APCMD, COMCMD1, COMCMD2, NAVCMD1, NAVCMD2, AUDCMD, XPDRCMD
                    self.parent.db_write(key, value)
                if changed:
                    self.dirty.set()
                ok = bool(writes) or changed
                if hold and not ok:
                    # Only a code entry's backspace takes a long press.
                    self._once(
                        "hold",
                        "Tessera: long press on key {}; only a code entry's "
                        "backspace takes one".format(button),
                    )
            except Exception as exc:
                self.log.error(
                    "Tessera: press on key {} failed: {!r}".format(button, exc)
                )
        if not ok:
            self.counters["alerts"] += 1
        link.send(protocol.feedback(button, ok))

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
        # A tap opens the page on its first view; the station stays.  It
        # leaves the view shown, so a code entry is dropped (XPDR2).
        self.states[index].view = self.pages[index].initial_state().view
        for state in self.states:
            state.drop_entry()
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
        self.pages, self.icons, loaded = [], [], []
        for path, icon in entries:
            if path in _RETIRED_PAGES:
                self.log.warning(
                    "Tessera page {} is no longer shipped or kept current; "
                    "loading the installed copy.  {} {}".format(
                        path, *_RETIRED_PAGES[path]
                    )
                )
            if not os.path.isabs(path) and config.get("CONFIGPATH"):
                path = os.path.join(config["CONFIGPATH"], path)
            try:
                page = Page.load(path)
                if page.stations:
                    page.set_station_count(self._station_count(page))
                for key in page.named_keys():
                    self.db_get_item(
                        key
                    )  # KeyError: the page names a key the database lacks
                for key in page.pulsed_keys():
                    if self.db_get_item(key).typestring != "bool":
                        raise PageError("pulse key {} is not a bool".format(key))
                for key in page.command_keys():
                    if self.db_get_item(key).typestring != "str":
                        raise PageError("command key {} is not a str".format(key))
            except (OSError, PageError, KeyError) as exc:
                self.log.error("Tessera page {}: {!r}".format(path, exc))
                raise plugin.PluginFail from exc
            self.pages.append(page)
            self.icons.append(icon)
            loaded.append("{} ({})".format(page.name, path))
        self.log.info("Tessera pages: {}".format(", ".join(loaded)))
        names = [page.name for page in self.pages]
        if len(set(names)) != len(names):
            # The rail lights the button whose page name the header shows.
            self.log.error("Tessera pages: two pages share a name: {}".format(names))
            raise plugin.PluginFail
        self.thread = MainThread(self, self.pages, self.icons)

    def _station_count(self, page):
        """How many stations the page can show: its `stations` key exists
        for 1 to that many (the audio panel's h, variables.yaml)."""
        count = 0
        while True:
            try:
                self.db_get_item(page.stations.replace("{s}", str(count + 1)))
            except KeyError:
                break
            count += 1
        if not count:
            raise PageError(
                "stations: the database has no {}".format(
                    page.stations.replace("{s}", "1")
                )
            )
        return count

    def shown_keys(self):
        return sorted({key for page in self.pages for key in page.shown_keys()})

    def run(self):
        for key in self.shown_keys():
            self.db_callback_add(key, self.thread.mark_dirty)
        self.thread.start()

    def stop(self):
        for key in self.shown_keys():
            self.db_callback_del(key, self.thread.mark_dirty)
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
