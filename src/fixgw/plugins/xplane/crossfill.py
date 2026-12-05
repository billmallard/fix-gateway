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

"""X-Plane flight plan crossfill, send only (FPLX4, AER-7315).

The design is AeroCommons brief FPLX1 (``makerplane/briefs/xplane_fpl_sync.md``),
sections 3.3, 4.4, 4.7, 5 and 8.  The plan our engine has loaded goes to
X-Plane's navigator through the in-sim plugin ``xplane-fpl-bridge``
(``docs/PROTOCOL.md`` there, TCP port 49820, newline-framed JSON).  The plugin
loads the text, waits for X-Plane to settle and reads the plan back; this
adapter checks the read-back and keeps the whole plan or rolls the whole plan
back.  Nothing is half-sent.

- **What is sent:** each new ``FPLLDSEQ``, the commit the engine accepted.  A
  refused commit leaves ``FPLLDSEQ`` where it was, so it never travels.  Also
  sent on connect, and when ``XFILL`` goes from 0 to 1, if X-Plane's plan is
  not already ours.
- **What crosses:** the departure and destination airports (``ADEP``/``ADES``,
  always both: without ``ADES`` X-Plane writes the origin as the destination
  and drops the route, brief 4.7 item 5), waypoints and user waypoints, and
  airways fix by fix with the airway in the via column.  Procedures do not
  cross until FPLX7: they are left out, and the state reads PARTIAL with the
  first part left out named (``XP NO APPROACH``).  Altitude and speed
  constraints are left out entirely (brief 5.2).
- **The read-back check** (brief 5.5, as corrected by 4.7 item 8): the idents
  in order, each type kept (X-Plane turns a fix its cycle lacks into a lat/lon
  entry, type 2048, with our ident and position, so that is ``XP NO FIX``), and
  each position within 0.5 nm (1 nm for an airport).  Read from the plugin's
  entry list, never from the saved text, which X-Plane rewrites.
- **Echoes** (brief 3.3): a plan is compared by content, as (ident, type,
  airway) in order, never by text.  A new ``FPLLDSEQ`` whose content X-Plane
  already holds is not sent again.
- **The active leg** is kept: loading a plan puts X-Plane on entry 0, the
  departure airport, which turned an autopilot in NAV back toward it on the
  bench, so after a good send X-Plane is sent direct to the fix it was
  flying to (``direct_to``).  ``set_dest`` is not used: on the G1000 it
  activates the leg *from* the entry it names, one leg on (bench session
  dd9800da9e40, 2026-12-05).  A fix the new plan lacks is named,
  ``XP LEG RESET``.
  Choosing the leg from our engine's is FPLX5's.
- **X-Plane's own edits** are logged, and the state reads DIFFER, but nothing is
  done about them: this slice only sends (FPLX6 brings the way back).

The adapter is the one writer of ``XFSTAT`` and ``XFMSG``.  ``XFILL`` is the
pilot's switch (0 off, 1 send).  The adapter only reads it.
"""

import collections
import json
import logging
import select
import socket
import threading
import time

from fixgw import geo
from fixgw.plugins.fpl_exchange import fpl

PORT = 49820
PROTO = 1

# XFSTAT (database/flightplan.yaml).
NO_LINK, IN_STEP, SYNCING, PARTIAL, DIFFER = 0, 1, 2, 3, 4

# A point's type in the .fms text, and the XPLMNavType X-Plane reads it back
# as (XPLMNavigation.h).  Unknown and map points go as lat/lon user
# waypoints, as they go out in a .fpl.
FMS_TYPE = {"AIRPORT": 1, "NDB": 2, "VOR": 3, "INT": 11, "USER WAYPOINT": 28}
NAV_TYPE = {"AIRPORT": 1, "NDB": 2, "VOR": 4, "INT": 512, "USER WAYPOINT": 2048}
NAV_LATLON = 2048

FIX_TOL_NM = 0.5        # a fix, navaid or user waypoint (brief 5.5)
AIRPORT_TOL_NM = 1.0    # an airport reference point
# The longest user waypoint ident the saved text keeps (brief 4.7 item 6).
USER_IDENT_MAX = 5
# X-Plane's flight plan holds 100 entries (XPLMGetFMSFlightPlanEntryInfo's
# legacy limit); a longer plan is refused here rather than cut there.
MAX_ENTRIES = 100

# The first procedure part left out, by segment kind (FPLSfKIND).
LEFT_OUT = {2: "SID", 3: "STAR", 4: "APPROACH", 5: "APPROACH"}

LINK_LOST_S = 3.0       # the plugin sends a heartbeat a second
RECONNECT_S = 2.0
CONNECT_TIMEOUT_S = 2.0
READBACK_GRACE_S = 5.0  # past the plugin's settle time
BUSY_RETRY_S = 1.0
SETTLE_MS = 4000        # until hello says otherwise

# The keys the adapter needs, all in database/flightplan.yaml.
KEYS = ("XFILL", "XFSTAT", "XFMSG", "FPLLDSEQ", "FPLSEQ", "FPLCOUNT")


class Refused(Exception):
    """A plan that cannot be sent; the message is XFMSG's."""


def _ident(point):
    if point.type == "USER WAYPOINT":
        return point.ident[:USER_IDENT_MAX]
    return point.ident


def expected_entries(plan):
    """What X-Plane should read back for ``plan``: ``(entries, left_out)``.

    ``entries`` are dicts in the plugin's entry shape (``id``, ``type`` as
    XPLMNavType, ``lat``, ``lon``) plus ``fms`` (the .fms type) and ``via``.
    ``left_out`` is the message for the first procedure part not sent, or "".
    Raises Refused for a plan X-Plane cannot be given whole."""
    left_out = ""
    route = []
    for p in plan.points:
        if p.kind in LEFT_OUT:
            if not left_out:
                left_out = "XP NO " + LEFT_OUT[p.kind]
            continue
        route.append(p)
    if not route or route[0].type != "AIRPORT":
        raise Refused("XP NO DEPARTURE AIRPORT")
    if len(route) < 2 or route[-1].type != "AIRPORT":
        raise Refused("XP NO DESTINATION AIRPORT")
    if len(route) > MAX_ENTRIES:
        raise Refused("XP TOO LONG %d" % len(route))
    entries = []
    for i, p in enumerate(route):
        if i == 0:
            via = "ADEP"
        elif i == len(route) - 1:
            via = "ADES"
        else:
            via = p.via or "DRCT"
        entries.append({"id": _ident(p), "type": NAV_TYPE[p.type],
                        "fms": FMS_TYPE[p.type], "via": via,
                        "lat": p.lat, "lon": p.lon})
    return entries, left_out


def fms_text(entries, cycle=""):
    """The X-Plane 1100 .fms text that loads ``entries``."""
    lines = ["I", "1100 Version"]
    if cycle:
        lines.append("CYCLE %s" % cycle)
    lines += ["ADEP %s" % entries[0]["id"], "ADES %s" % entries[-1]["id"],
              "NUMENR %d" % len(entries)]
    for e in entries:
        lines.append("%d %s %s 0.000000 %.6f %.6f" % (
            e["fms"], e["id"], e["via"], e["lat"], e["lon"]))
    return "\n".join(lines) + "\n"


def text_cycle(text):
    """The CYCLE line of a saved .fms text, or ""."""
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "CYCLE":
            return parts[1]
    return ""


def _text_vias(text):
    """The via column of each entry line of a saved .fms text, in order."""
    vias = []
    seen_numenr = False
    for line in (text or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "NUMENR":
            seen_numenr = True
            continue
        if seen_numenr and len(parts) >= 6 and parts[0].isdigit():
            vias.append(parts[2])
    return vias


def canonical(entries, approach=(), vias=None):
    """A plan's content for the echo test (brief 3.3): (ident, type, via) in
    order, and the approach plan's idents.  ``vias`` overrides each entry's
    ``via``; None where the text did not carry them (the 737 FMS saves no
    en-route lines, brief 4.7 item 1), which compares on (ident, type)."""
    if vias is None:
        rows = tuple((e["id"], int(e["type"])) for e in entries)
    else:
        rows = tuple((e["id"], int(e["type"]), v) for e, v in zip(entries, vias))
    return rows, tuple(e["id"] for e in approach)


def canonical_xp(message):
    """The canonical form of a plugin plan message (plan, pushed or
    rolled_back), as comparable with ``canonical_ours``."""
    entries = message.get("entries") or {}
    primary = entries.get("primary") or []
    vias = _text_vias(message.get("plan"))
    return canonical(primary, entries.get("approach") or [],
                     vias if len(vias) == len(primary) else None)


def canonical_ours(entries, xp_message=None):
    """Our expected entries in canonical form.  Compared on (ident, type) only
    when X-Plane's text did not carry the via column."""
    with_via = True
    if xp_message is not None:
        primary = (xp_message.get("entries") or {}).get("primary") or []
        with_via = len(_text_vias(xp_message.get("plan"))) == len(primary)
    return canonical(entries, (), [e["via"] for e in entries] if with_via else None)


def check(expected, message):
    """The first failure of a read-back against ``expected``, or "" when X-Plane
    holds the plan we sent (brief 5.5)."""
    entries = message.get("entries") or {}
    got = entries.get("primary") or []
    for i, want in enumerate(expected):
        if i >= len(got):
            return "XP NO FIX %s" % want["id"]
        have = got[i]
        if have.get("id") != want["id"]:
            later = [e.get("id") for e in got[i + 1:]]
            if want["id"] in later:
                return "XP EXTRA %s" % have.get("id")
            return "XP NO FIX %s" % want["id"]
        if int(have.get("type", 0)) != want["type"]:
            if int(have.get("type", 0)) == NAV_LATLON:
                return "XP NO FIX %s" % want["id"]
            return "XP TYPE %s" % want["id"]
        nm = geo.distance_nm(want["lat"], want["lon"],
                             float(have.get("lat", 0.0)), float(have.get("lon", 0.0)))
        tol = AIRPORT_TOL_NM if want["type"] == NAV_TYPE["AIRPORT"] else FIX_TOL_NM
        if nm > tol:
            return "XP MOVED %s %.1fNM" % (want["id"], nm)
    if len(got) > len(expected):
        return "XP EXTRA %s" % got[len(expected)].get("id")
    if entries.get("approach"):
        return "XP APPROACH DIFFERS"
    return ""


def leg_to_keep(before, dest, after):
    """The index in ``after`` (a pushed plan's primary entries) of the fix
    X-Plane was flying to in ``before`` (entry ``dest``), or None.

    Loading a plan sets X-Plane's active entry to 0, the departure airport, so
    a send in flight would turn an autopilot in NAV back toward it (FPLX4
    bench, 2026-12-05). The same FROM -> TO pair picks the right one of two
    entries with the TO fix's ident; failing that, the first such entry."""
    if dest is None or dest <= 0 or dest >= len(before):
        return None
    to_id = before[dest].get("id")
    from_id = before[dest - 1].get("id")
    for j in range(1, len(after)):
        if after[j].get("id") == to_id and after[j - 1].get("id") == from_id:
            return j
    for j in range(1, len(after)):
        if after[j].get("id") == to_id:
            return j
    return None


def align(plan, message):
    """Brief 5.4's table, logged only in this slice: each of our points to the
    X-Plane (plan, index) holding it, by ident in order, or None."""
    entries = message.get("entries") or {}
    out = []
    cursor = {"primary": 0, "approach": 0}
    for p in plan.points:
        where = None
        for name in ("primary", "approach"):
            got = entries.get(name) or []
            for j in range(cursor[name], len(got)):
                if got[j].get("id") == _ident(p):
                    where = (name, j)
                    cursor[name] = j + 1
                    break
            if where:
                break
        out.append((p.ident, where))
    return out


class Crossfill:
    """The bridge to the in-sim plugin.

    ``parent`` is the xplane plugin (db_read, db_get_item, db_callback_add,
    log).  ``config`` is the ``crossfill:`` block: ``host`` (default the
    plugin's ``ipaddress``), ``port``, ``device``, and ``raw_log``, a path to
    append every line to and from the plugin to, as the plugin's own bench
    logs do (``{"t", "dir", "line"}``).  ``clock`` is monotonic
    seconds and ``connect(address, timeout)`` returns a socket; both are
    replaceable for tests.

    The link runs on its own thread, so a sim that is down never stalls the
    UDP loop.  Every message from the plugin goes through ``handle`` and every
    timer through ``tick``, on that thread; the database callbacks only flag
    work for it."""

    def __init__(self, parent, config, host="127.0.0.1",
                 clock=time.monotonic, connect=socket.create_connection):
        config = config or {}
        self.parent = parent
        self.log = getattr(parent, "log", logging.getLogger(__name__))
        self.clock = clock
        self.connect = connect
        self.host = str(config.get("host") or host)
        self.port = int(config.get("port", PORT))
        self.device = int(config.get("device", 0))
        self.enabled = self._keys_present()
        self.sock = None
        self.rx = b""
        self.lock = threading.Lock()
        self.flags = collections.deque()
        self.getout = False
        self.thread = None
        self.callbacks = []
        self._reset_link()
        self.status = None
        self.message = None
        self.raw_log = None
        path = config.get("raw_log")
        if self.enabled and path:
            self.raw_log = open(path, "a", encoding="utf-8")
        if self.enabled:
            for key in ("FPLLDSEQ", "XFILL"):
                cb = self._flag_callback(key)
                parent.db_callback_add(key, cb)
                self.callbacks.append((key, cb))

    # --- setup ------------------------------------------------------------
    def _keys_present(self):
        missing = []
        for key in KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "xplane: crossfill off: the database has no %s "
                "(database/flightplan.yaml predates FPLX4)", ", ".join(missing))
            return False
        return True

    def _flag_callback(self, key):
        def callback(_key, _value, _udata):
            self.flags.append(key)
        return callback

    def _reset_link(self):
        self.link = False
        self.hello = None
        self.xp_plan = None      # the last plan, pushed or rolled_back message
        self.gen_seen = 0
        self.pending = None      # the push or rollback in flight
        self.want_sync = False
        self.first_sync = True   # the next send is annunciated (brief 3.2)
        self.retry_at = 0.0
        self.last_rx = 0.0
        self.sent = None         # what the last good push expected back
        self.xp_dest = None      # X-Plane's active entry in its primary plan

    # --- the bus ------------------------------------------------------------
    def _read(self, key):
        return self.parent.db_read(key)

    def xfill(self):
        try:
            return int(self._read("XFILL")[0])
        except (KeyError, TypeError, ValueError):
            return 0

    def _publish(self, status=None, message=None, lost=False):
        """Write XFSTAT (refreshed every call, so it goes old when the link
        stops) and XFMSG (on change)."""
        if status is not None:
            self.status = status
        if self.status is not None:
            state = self.parent.db_get_item("XFSTAT")
            state.set(self.status, old=lost, bad=False, fail=False, secfail=False)
        if message is not None and message != self.message:
            self.message = message
            text = self.parent.db_get_item("XFMSG")
            text.set(message, old=False, bad=False, fail=False, secfail=False)
            if message:
                self.log.info("xplane: crossfill: %s", message)

    # --- the link -------------------------------------------------------------
    def _raw(self, direction, line):
        if self.raw_log is not None:
            self.raw_log.write(json.dumps({"t": round(time.time(), 3), "dir": direction,
                                           "line": line}) + "\n")
            self.raw_log.flush()

    def send(self, obj):
        """One request to the plugin.  Replaced in tests."""
        text = json.dumps(obj)
        self._raw("out", text)
        line = (text + "\n").encode("utf-8")
        try:
            self.sock.sendall(line)
        except (OSError, AttributeError) as e:
            self.log.warning("xplane: crossfill: send failed (%s)", e)
            self.drop("send failed")

    def open(self):
        """Connect to the plugin.  True on success."""
        try:
            sock = self.connect((self.host, self.port), CONNECT_TIMEOUT_S)
        except OSError as e:
            self.log.debug("xplane: crossfill: no plugin at %s:%d (%s)",
                           self.host, self.port, e)
            return False
        sock.setblocking(False)
        self.sock = sock
        self.rx = b""
        self._reset_link()
        self.link = True
        self.last_rx = self.clock()
        self.log.info("xplane: crossfill: connected to %s:%d", self.host, self.port)
        return True

    def drop(self, why):
        """Close the link; XFSTAT reads no link, flagged old."""
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.link:
            self.log.warning("xplane: crossfill: link to %s:%d lost (%s)",
                             self.host, self.port, why)
        self._reset_link()
        self._publish(NO_LINK, lost=True)

    def feed(self, data):
        """Bytes from the socket; each complete line goes to ``handle``."""
        self.rx += data
        while b"\n" in self.rx:
            line, self.rx = self.rx.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                text = line.decode("utf-8")
                self._raw("in", text)
                msg = json.loads(text)
            except (UnicodeDecodeError, ValueError):
                self.log.warning("xplane: crossfill: bad line from the plugin: %r", line[:200])
                continue
            if isinstance(msg, dict):
                self.handle(msg)

    # --- messages from the plugin ---------------------------------------------
    def handle(self, msg):
        self.last_rx = self.clock()
        kind = msg.get("type")
        if isinstance(msg.get("gen"), int):
            self.gen_seen = max(self.gen_seen, msg["gen"])
        if kind == "hb":
            self._publish()
        elif kind == "hello":
            self._hello(msg)
        elif kind == "plan":
            self._plan(msg)
        elif kind == "pushed":
            self._pushed(msg)
        elif kind == "rolled_back":
            self._rolled_back(msg)
        elif kind == "error":
            self._error(msg)
        elif kind == "active":
            dest = msg.get("dest")
            if isinstance(dest, list) and len(dest) > self.device:
                self.xp_dest = int(dest[self.device])
            self.log.debug("xplane: crossfill: %s", msg)
        elif kind == "ack":
            self.log.debug("xplane: crossfill: %s", msg)
        else:
            self.log.debug("xplane: crossfill: unknown message %r", kind)

    def _hello(self, msg):
        self.hello = msg
        self.log.info(
            "xplane: crossfill: plugin %s, protocol %s, X-Plane %s, %s",
            msg.get("plugin"), msg.get("proto"), msg.get("xplane"), msg.get("aircraft"))
        if msg.get("proto") != PROTO:
            self._publish(DIFFER, "XP PROTOCOL %s" % msg.get("proto"))
        elif not msg.get("api"):
            # X-Plane before 12.1 has no flight plan API (brief 4.5).
            self._publish(DIFFER, "XP NO FMS")
        else:
            self._publish(SYNCING if self.status in (None, NO_LINK) else None)

    def _note_dest(self, msg):
        dest = (msg.get("dest") or {}).get("primary")
        if isinstance(dest, int):
            self.xp_dest = dest

    def _plan(self, msg):
        self.xp_plan = msg
        self._note_dest(msg)
        if msg.get("reason") == "connect":
            self.want_sync = True
            return
        if msg.get("reason") != "edit":
            return
        ids = " ".join(e.get("id", "?") for e in (msg.get("entries") or {}).get("primary") or [])
        self.log.info("xplane: crossfill: X-Plane plan edited in the sim, gen %s: %s",
                      msg.get("gen"), ids)
        if self.pending is None and self.sent is not None:
            entries, left_out = self.sent
            if canonical_ours(entries, msg) != canonical_xp(msg):
                # Send only: the edit stays in X-Plane until the next send.
                self._publish(DIFFER, "XP EDITED IN SIM")

    def _pushed(self, msg):
        p = self.pending
        if p is None or p["op"] != "push" or msg.get("gen") != p["gen"]:
            self.log.warning("xplane: crossfill: unexpected pushed gen %s", msg.get("gen"))
            self.xp_plan = msg
            return
        before = self.xp_plan
        self.xp_plan = msg
        self._note_dest(msg)
        failure = check(p["entries"], msg)
        if not failure:
            self.pending = None
            self.sent = (p["entries"], p["left_out"])
            self.log.info("xplane: crossfill: gen %d in X-Plane, %d entries; align %s",
                          p["gen"], len(p["entries"]),
                          " ".join("%s=%s" % (i, "%s%d" % w if w else "-")
                                   for i, w in align(p["plan"], msg)))
            leg_reset = self._keep_leg(p, msg)
            self._publish(PARTIAL if p["left_out"] else IN_STEP,
                          self._sent_message(len(p["entries"]), p["left_out"], leg_reset))
            self.first_sync = False
            return
        self.log.warning("xplane: crossfill: gen %d read back wrong (%s); rolling back",
                         p["gen"], failure)
        self.pending = {"op": "rollback", "gen": p["gen"], "failure": failure,
                        "before": canonical_xp(before) if before else None,
                        "deadline": self.clock() + self._settle_s() + READBACK_GRACE_S}
        self.send({"op": "rollback", "gen": p["gen"]})
        self._publish(DIFFER, failure)

    def _rolled_back(self, msg):
        p = self.pending
        self.xp_plan = msg
        if p is None or p["op"] != "rollback":
            self.log.warning("xplane: crossfill: unexpected rolled_back gen %s", msg.get("gen"))
            return
        self.pending = None
        if p["before"] is not None and canonical_xp(msg) != p["before"]:
            self.log.error("xplane: crossfill: the rollback did not restore X-Plane's plan")
        else:
            self.log.info("xplane: crossfill: X-Plane's plan restored")
        self._publish(DIFFER, p["failure"])

    def _error(self, msg):
        self.log.warning("xplane: crossfill: plugin error %s on %s: %s",
                         msg.get("code"), msg.get("op"), msg.get("msg"))
        p = self.pending
        if p is None or msg.get("op") != p["op"]:
            return
        self.pending = None
        if msg.get("code") == "busy":
            self.want_sync = True
            self.retry_at = self.clock() + BUSY_RETRY_S
            return
        self._publish(DIFFER, "XP REFUSED %s" % str(msg.get("code", "")).upper())

    def _keep_leg(self, p, msg):
        """Send X-Plane direct to the fix it was flying to before the send. True
        when that fix is not in the new plan, so X-Plane flies from entry 0.

        Direct-to, not set_dest: on the G1000, set_dest(j) reports entry j
        active but flies the leg j -> j+1 (bench, 2026-12-05). Direct-to the
        TO fix is the path the sim bench's driver already relies on."""
        before, dest = p.get("keep") or ([], None)
        if dest is None or dest <= 0:
            return False
        after = (msg.get("entries") or {}).get("primary") or []
        j = leg_to_keep(before, dest, after)
        if j is None:
            self.log.warning("xplane: crossfill: X-Plane's leg to %s is not in the new plan; "
                             "it flies from entry 0", before[dest].get("id") if dest < len(before) else "?")
            return True
        req = {"op": "direct_to", "plan": "primary", "index": j}
        if self.device:
            req["device"] = self.device
        self.send(req)
        self.xp_dest = j
        self.log.info("xplane: crossfill: X-Plane sent direct to %s again (entry %d)",
                      after[j].get("id"), j)
        return False

    def _sent_message(self, count, left_out, leg_reset=False):
        """XFMSG after a good send: the first after connect or switch-on is
        never quiet (brief 3.2); the first part left out is always named, and
        so is an active leg the new plan does not have."""
        parts = []
        if self.first_sync:
            parts.append("XP SENT %d" % count)
        if left_out:
            parts.append(left_out[3:] if parts else left_out)
        if leg_reset:
            parts.append("LEG RESET" if parts else "XP LEG RESET")
        return ", ".join(parts)

    def _settle_s(self):
        hello = self.hello or {}
        return float(hello.get("settle_ms", SETTLE_MS)) / 1000.0

    # --- sending ----------------------------------------------------------------
    def sync(self):
        """Send the loaded plan if X-Plane does not hold it already."""
        self.want_sync = False
        hello = self.hello or {}
        if hello.get("proto") != PROTO or not hello.get("api"):
            return
        plan, why = fpl.loaded_plan(self._read)
        if plan is None:
            xp_empty = not ((self.xp_plan or {}).get("entries") or {}).get("primary")
            self.log.info("xplane: crossfill: nothing to send: %s", why)
            if why.startswith("No flight plan"):
                self._publish(IN_STEP if xp_empty else DIFFER, "" if xp_empty else "XP OWN PLAN")
            elif self.status in (None, NO_LINK, SYNCING):
                self._publish(DIFFER, "")
            return
        try:
            entries, left_out = expected_entries(plan)
        except Refused as e:
            self._publish(DIFFER, str(e))
            return
        if self.xp_plan is not None and \
                canonical_ours(entries, self.xp_plan) == canonical_xp(self.xp_plan):
            # Already there: an echo, a recommit of the same route, or a
            # reconnect to a sim that kept it.
            self.sent = (entries, left_out)
            self._publish(PARTIAL if left_out else IN_STEP, left_out)
            self.first_sync = False
            return
        cycle = str(self._read("FPLDBCYC")[0] or "") if "FPLDBCYC" in self.parent.db_list() else ""
        if not (cycle.isdigit() and len(cycle) == 4):
            cycle = text_cycle((self.xp_plan or {}).get("plan"))
        gen = self.gen_seen + 1
        self.gen_seen = gen
        primary = ((self.xp_plan or {}).get("entries") or {}).get("primary") or []
        self.pending = {"op": "push", "gen": gen, "entries": entries, "left_out": left_out,
                        "plan": plan, "keep": (primary, self.xp_dest),
                        "deadline": self.clock() + self._settle_s() + READBACK_GRACE_S}
        self.log.info("xplane: crossfill: sending gen %d: %s", gen,
                      " ".join("%s(%s)" % (e["id"], e["via"]) for e in entries))
        self._publish(SYNCING)
        req = {"op": "push", "gen": gen, "plan": fms_text(entries, cycle)}
        if self.device:
            req["device"] = self.device
        self.send(req)

    def tick(self):
        """Timers and flagged work.  Run often from the link thread."""
        now = self.clock()
        while self.flags:
            key = self.flags.popleft()
            if key == "FPLLDSEQ":
                self.want_sync = True
            elif key == "XFILL" and self.xfill() == 1:
                self.first_sync = True
                self.want_sync = True
        if not self.link:
            return
        if now - self.last_rx > LINK_LOST_S:
            self.drop("no message for %.0f s" % (now - self.last_rx))
            return
        p = self.pending
        if p is not None and now > p["deadline"]:
            self.pending = None
            if p["op"] == "push":
                self.log.warning("xplane: crossfill: no read-back for gen %d; rolling back", p["gen"])
                self.pending = {"op": "rollback", "gen": p["gen"], "failure": "XP NO READBACK",
                                "before": canonical_xp(self.xp_plan) if self.xp_plan else None,
                                "deadline": now + self._settle_s() + READBACK_GRACE_S}
                self.send({"op": "rollback", "gen": p["gen"]})
                self._publish(DIFFER, "XP NO READBACK")
            else:
                self.log.error("xplane: crossfill: no answer to the rollback of gen %d", p["gen"])
                self._publish(DIFFER, p["failure"])
            return
        if self.want_sync and self.pending is None and self.hello is not None \
                and self.xp_plan is not None and now >= self.retry_at:
            self.sync()

    # --- the thread ---------------------------------------------------------------
    def start(self):
        if not self.enabled:
            return
        self.thread = threading.Thread(target=self.run, name="xplane-crossfill", daemon=True)
        self.thread.start()

    def run(self):
        off_published = False
        next_try = 0.0
        while not self.getout:
            if self.xfill() == 0:
                if self.sock is not None:
                    self.drop("crossfill switched off")
                if not off_published:
                    self._publish(NO_LINK, "", lost=False)
                    off_published = True
                self.flags.clear()
                time.sleep(0.2)
                continue
            off_published = False
            if self.sock is None:
                if self.clock() < next_try:
                    time.sleep(0.2)
                    continue
                if not self.open():
                    if self.status != NO_LINK:
                        self._publish(NO_LINK, lost=True)
                    next_try = self.clock() + RECONNECT_S
                    continue
            try:
                ready, _, _ = select.select([self.sock], [], [], 0.2)
            except (OSError, ValueError):
                self.drop("select failed")
                continue
            if ready:
                try:
                    data = self.sock.recv(65536)
                except BlockingIOError:
                    data = None
                except OSError as e:
                    self.drop(str(e))
                    continue
                if data == b"":
                    self.drop("closed by the plugin")
                    next_try = self.clock() + RECONNECT_S
                    continue
                if data:
                    self.feed(data)
            self.tick()
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def stop(self):
        self.getout = True
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(2.0)

    def close(self):
        for key, cb in self.callbacks:
            try:
                self.parent.db_callback_del(key, cb)
            except Exception:
                pass
        self.callbacks = []
        if self.raw_log is not None:
            self.raw_log.close()
            self.raw_log = None
