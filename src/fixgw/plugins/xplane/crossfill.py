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

"""X-Plane flight plan crossfill, send only (FPLX4, AER-7315; procedures FPLX7, AER-7812).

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
  airways fix by fix with the airway in the via column.  Altitude and speed
  constraints are left out entirely (brief 5.2).
- **Procedures** (FPLX7, brief 5.3) go by coded ident in the .fms header
  (``SID``/``SIDTRANS``/``DEPRWY``, ``STAR``/``STARTRANS``, ``APP``/``APPTRANS``,
  ``DESRWY``), read from the segment table's ``FPLSfPID``/``TRN``/``RWY``, never
  guessed back from the display name ``FPLSfID``.  X-Plane builds their legs
  from its own navdata: a SID's and a STAR's into the primary plan, an
  approach's and its missed into the approach plan (brief 4.7 item 2).  A
  procedure row with no ``PID`` (an editor from before FPLX7) is left out,
  and the state reads PARTIAL with the first part left out named
  (``XP NO APPROACH``).
- **The read-back check** (brief 5.5, as corrected by 4.7 item 8): the idents
  in order, each type kept (X-Plane turns a fix its cycle lacks into a lat/lon
  entry, type 2048, with our ident and position, so that is ``XP NO FIX``), and
  each position within 0.5 nm (1 nm for an airport).  Read from the plugin's
  entry list, never from the saved text, which X-Plane rewrites.  A
  procedure's legs are checked leg for leg against our slots, by ident and
  position (``check``); one X-Plane cannot build is ``XP NO APP R30``, one it
  builds differently ``XP APP R30 DIFFERS``, and either rolls the whole plan
  back.
- **Echoes** (brief 3.3): a plan is compared by content, the same check plus
  the airway column, never by text.  A new ``FPLLDSEQ`` whose content X-Plane
  already holds is not sent again.
- **Only on the ground** (FPLX5a, AER-7875): loading a plan puts X-Plane's
  navigator on entry 0, and no call puts it back reliably.  On the sim bench
  (2026-12-12) every way of re-selecting the leg toward GVO -- ``direct_to``,
  ``set_dest``, a walk up the plan, delays and repeats, the plugin's own
  rollback -- left the G1000 on GVO but flying the course of the leg after
  it, 10 to 17 nm off, and 2 of 5 tries toward RZS did the same
  (``doc/evidence/aer-7875-fplx5a-bench/``).  So a plan goes to X-Plane only
  while ``IAS`` is below ``IAS.Vgnd``, the annunciator's own on-ground test.
  In flight it is held (``XP HELD IN FLIGHT``), and with no usable airspeed
  too (``XP HELD NO IAS``); it goes once the aircraft is on the ground.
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

# XFMSG while crossfill is on and the in-sim plugin cannot be reached. An
# install with crossfill off never writes XFSTAT, which then also reads 0
# and old, so a display tells "lost" from "not in use" by this message.
NO_LINK_MSG = "XP NO LINK"

# XFMSG for a plan held back because loading it in flight would put X-Plane's
# navigator on entry 0 (FPLX5a): in flight, or no airspeed to tell.
HELD_IN_FLIGHT = "XP HELD IN FLIGHT"
HELD_NO_IAS = "XP HELD NO IAS"

# The first procedure part left out, by segment kind (FPLSfKIND).
LEFT_OUT = {2: "SID", 3: "STAR", 4: "APPROACH", 5: "APPROACH"}
# A procedure segment kind's .fms part; the missed goes with its approach.
PART = {2: "SID", 3: "STAR", 4: "APP", 5: "APP"}
# XPLMNavType of an entry X-Plane makes for a leg with no fix ("(413)",
# "(INTC)", "VECTOR"; brief 4.7 item 2).  Never compared.
NAV_UNKNOWN = 0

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


class Procedure:
    """One procedure as sent: its .fms part (SID, STAR, APP), coded ident,
    transition and runway, and the legs we expect X-Plane to build for it
    (our points, in order)."""

    def __init__(self, part, pid, trn, rwy):
        self.part, self.pid, self.trn, self.rwy = part, pid, trn, rwy
        self.points = []

    @property
    def name(self):
        return "%s %s" % (self.part, self.pid)


class Expected:
    """What we send and what X-Plane should read back for one plan.

    ``entries`` are the en-route entries of the .fms text: dicts in the
    plugin's entry shape (``id``, ``type`` as XPLMNavType, ``lat``, ``lon``)
    plus ``fms`` (the .fms type) and ``via``.  ``procedures`` are the
    procedures sent by name.  ``left_out`` is the message for the first
    procedure part not sent, or ""."""

    def __init__(self, entries, procedures, left_out):
        self.entries = entries
        self.procedures = procedures
        self.left_out = left_out

    def proc(self, part):
        return next((p for p in self.procedures if p.part == part), None)

    def header(self):
        """The .fms header lines after ADEP and ADES, in the order X-Plane
        12's parser names them (xplane-bench ``fmsplan.py``)."""
        sid, star, app = self.proc("SID"), self.proc("STAR"), self.proc("APP")
        lines = []
        if sid:
            if sid.rwy:
                lines.append(("DEPRWY", sid.rwy))
            lines.append(("SID", sid.pid))
            if sid.trn:
                lines.append(("SIDTRANS", sid.trn))
        desrwy = (app.rwy if app and app.rwy else "") or (star.rwy if star else "")
        if desrwy:
            lines.append(("DESRWY", desrwy))
        if star:
            lines.append(("STAR", star.pid))
            if star.trn:
                lines.append(("STARTRANS", star.trn))
        if app:
            lines.append(("APP", app.pid))
            if app.trn:
                lines.append(("APPTRANS", app.trn))
        return lines

    def primary(self):
        """X-Plane's primary plan as we expect it read back: the departure
        airport, the SID's legs, the en-route entries, the STAR's legs and
        the destination.  Each is ``(entry, procedure or None)``."""
        sid, star = self.proc("SID"), self.proc("STAR")
        rows = [(self.entries[0], None)]
        rows += [(_leg(p), sid) for p in (sid.points if sid else ())]
        rows += [(e, None) for e in self.entries[1:-1]]
        rows += [(_leg(p), star) for p in (star.points if star else ())]
        rows.append((self.entries[-1], None))
        return _collapse(rows)

    def approach(self):
        app = self.proc("APP")
        return _collapse([(_leg(p), app) for p in (app.points if app else ())])


def _leg(point):
    return {"id": point.ident, "type": None, "lat": point.lat, "lon": point.lon}


def _collapse(rows):
    """Consecutive rows with one ident made one.  X-Plane keeps both where
    a SID ends at the first en-route fix (``RZS RZS``) and at a hold
    (``WINCH WINCH``); our slots hold either once (brief 4.7 item 2)."""
    out = []
    for row in rows:
        if out and out[-1][0]["id"] == row[0]["id"]:
            continue
        out.append(row)
    return out


def expected_plan(plan):
    """What X-Plane should hold for ``plan``, as an ``Expected``.

    Raises Refused for a plan X-Plane cannot be given whole."""
    left_out = ""
    route = []
    procs = {}
    for p in plan.points:
        if p.kind in PART:
            part = PART[p.kind]
            if part not in procs:
                # An approach is named by its approach row; its missed row
                # repeats the same three fields.
                procs[part] = Procedure(part, p.pid, p.trn, p.rwy) if p.pid else None
            proc = procs[part]
            if proc is None:
                if not left_out:
                    left_out = "XP NO " + LEFT_OUT[p.kind]
                continue
            proc.points.append(p)
            continue
        route.append(p)
    if not route or route[0].type != "AIRPORT":
        raise Refused("XP NO DEPARTURE AIRPORT")
    if len(route) < 2 or route[-1].type != "AIRPORT":
        raise Refused("XP NO DESTINATION AIRPORT")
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
    expected = Expected(entries, [p for p in procs.values() if p], left_out)
    if len(expected.primary()) > MAX_ENTRIES:
        raise Refused("XP TOO LONG %d" % len(expected.primary()))
    return expected


def fms_text(expected, cycle=""):
    """The X-Plane 1100 .fms text that loads ``expected``."""
    entries = expected.entries
    lines = ["I", "1100 Version"]
    if cycle:
        lines.append("CYCLE %s" % cycle)
    lines.append("ADEP %s" % entries[0]["id"])
    lines += ["%s %s" % kv for kv in expected.header() if kv[0] in ("DEPRWY", "SID", "SIDTRANS")]
    lines.append("ADES %s" % entries[-1]["id"])
    lines += ["%s %s" % kv for kv in expected.header() if kv[0] not in ("DEPRWY", "SID", "SIDTRANS")]
    lines.append("NUMENR %d" % len(entries))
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


def canonical_xp(message):
    """A plugin plan message's content (plan, pushed or rolled_back): the
    (ident, type) of each entry of both plans, and the saved text's airway
    column.  Compares one X-Plane plan with another (a rollback with the
    plan before it)."""
    entries = message.get("entries") or {}
    return (tuple((e.get("id"), int(e.get("type", 0))) for e in entries.get("primary") or []),
            tuple((e.get("id"), int(e.get("type", 0))) for e in entries.get("approach") or []),
            tuple(_text_vias(message.get("plan"))))


def holds(expected, message):
    """Whether X-Plane holds ``expected`` (brief 3.3's echo test): the
    read-back check passes and the saved text has our airway column.  The
    737 FMS saves no en-route lines (brief 4.7 item 1); there the column is
    not compared."""
    if check(expected, message):
        return False
    vias = _text_vias(message.get("plan"))
    if len(vias) != len(expected.entries):
        return True
    return vias == [e["via"] for e in expected.entries]


def _readback(got, keep=()):
    """X-Plane's entries as comparable with ours: no entry for a leg with no
    fix, a runway X-Plane adds to a procedure (a SID's ``RW25``) only where
    we have it too (idents in ``keep``), and consecutive repeats once."""
    rows = []
    for e in got:
        ident = e.get("id")
        if int(e.get("type", 0)) == NAV_UNKNOWN:
            continue
        if int(e.get("type", 0)) == NAV_LATLON and str(ident).startswith("RW") \
                and ident not in keep:
            continue
        rows.append(e)
    return [e for e, _ in _collapse([(e, None) for e in rows])]


def _moved(want, have, tol):
    nm = geo.distance_nm(want["lat"], want["lon"],
                         float(have.get("lat", 0.0)), float(have.get("lon", 0.0)))
    return "XP MOVED %s %.1fNM" % (want["id"], nm) if nm > tol else ""


def _proc_failure(proc, others, got):
    """``XP NO APP R30`` when X-Plane built none of the procedure's own legs
    (its cycle lacks it), else ``XP APP R30 DIFFERS``.  ``others`` are the
    idents the procedure shares with the rest of the plan (a junction)."""
    mine = {p.ident for p in proc.points} - set(others)
    if not mine & {e.get("id") for e in got}:
        return "XP NO %s" % proc.name
    return "XP %s DIFFERS" % proc.name


def check(expected, message):
    """The first failure of a read-back against ``expected``, or "" when X-Plane
    holds the plan we sent (brief 5.5).

    An en-route entry keeps its ident, type and position.  A procedure leg
    keeps its ident and position; its type is X-Plane's (a runway reads back
    as a lat/lon entry)."""
    entries = message.get("entries") or {}
    want = expected.primary()
    enroute_ids = [e["id"] for e in expected.entries]
    keep = {w["id"] for w, _ in want} | {w["id"] for w, _ in expected.approach()}
    got_primary = entries.get("primary") or []
    got = _readback(got_primary, keep)
    for i, (w, proc) in enumerate(want):
        if i >= len(got):
            if proc is not None:
                return _proc_failure(proc, enroute_ids, got_primary)
            return "XP NO FIX %s" % w["id"]
        have = got[i]
        if have.get("id") != w["id"]:
            if proc is not None:
                return _proc_failure(proc, enroute_ids, got_primary)
            later = [e.get("id") for e in got[i + 1:]]
            if w["id"] in later:
                return "XP EXTRA %s" % have.get("id")
            return "XP NO FIX %s" % w["id"]
        if proc is None and int(have.get("type", 0)) != w["type"]:
            if int(have.get("type", 0)) == NAV_LATLON:
                return "XP NO FIX %s" % w["id"]
            return "XP TYPE %s" % w["id"]
        if (proc is None and w["type"] == NAV_TYPE["AIRPORT"]) or str(w["id"]).startswith("RW"):
            tol = AIRPORT_TOL_NM
        else:
            tol = FIX_TOL_NM
        moved = _moved(w, have, tol)
        if moved:
            return moved
    if len(got) > len(want):
        return "XP EXTRA %s" % got[len(want)].get("id")
    return _check_approach(expected, entries.get("approach") or [], keep,
                           [w["id"] for w, _ in want])


def _check_approach(expected, got_approach, keep, primary_ids):
    app = expected.proc("APP")
    if app is None:
        return "XP APPROACH DIFFERS" if got_approach else ""
    want = expected.approach()
    got = _readback(got_approach, keep)
    # X-Plane's approach plan opens at the fix the approach starts from
    # (brief 4.7 item A).  Where that fix is also the last fix before the
    # destination (an airway or a STAR ending there), our slots hold it
    # once, on the earlier segment.
    if got and want and got[0].get("id") != want[0][0]["id"] \
            and len(primary_ids) > 1 and got[0].get("id") == primary_ids[-2]:
        got = got[1:]
    if not got:
        return "XP NO %s" % app.name
    if [e.get("id") for e in got] != [w["id"] for w, _ in want]:
        return _proc_failure(app, primary_ids, got_approach)
    for w, have in zip((w for w, _ in want), got):
        tol = AIRPORT_TOL_NM if str(w["id"]).startswith("RW") else FIX_TOL_NM
        moved = _moved(w, have, tol)
        if moved:
            return moved
    return ""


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
        self.sent = None         # the Expected of the last good push
        self.held = False        # a send waits for the ground (FPLX5a)

    # --- the bus ------------------------------------------------------------
    def _read(self, key):
        return self.parent.db_read(key)

    def xfill(self):
        try:
            return int(self._read("XFILL")[0])
        except (KeyError, TypeError, ValueError):
            return 0

    def on_ground(self):
        """True on the ground, False in flight, None when the airspeed cannot
        tell: ``IAS`` below ``IAS.Vgnd``, as the annunciator's ``on_ground``
        condition reads it.  An old, bad or failed ``IAS``, or no ``Vgnd``,
        is None."""
        try:
            item = self.parent.db_get_item("IAS")
            vgnd = item.get_aux_value("Vgnd")
        except (KeyError, AttributeError):
            return None
        ias, _annunciate, old, bad, fail, _secfail = item.value
        if vgnd is None or ias is None or old or bad or fail:
            return None
        return float(ias) < float(vgnd)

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
        """Close the link; XFSTAT reads no link, flagged old, and XFMSG says so."""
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
        self._publish(NO_LINK, NO_LINK_MSG, lost=True)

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
        elif kind in ("ack", "active"):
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

    def _plan(self, msg):
        self.xp_plan = msg
        if msg.get("reason") == "connect":
            self.want_sync = True
            return
        if msg.get("reason") != "edit":
            return
        ids = " ".join(e.get("id", "?") for e in (msg.get("entries") or {}).get("primary") or [])
        self.log.info("xplane: crossfill: X-Plane plan edited in the sim, gen %s: %s",
                      msg.get("gen"), ids)
        if self.pending is None and self.sent is not None:
            if not holds(self.sent, msg):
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
        expected = p["expected"]
        failure = check(expected, msg)
        if not failure:
            self.pending = None
            self.sent = expected
            self.log.info("xplane: crossfill: gen %d in X-Plane, %d entries; align %s",
                          p["gen"], len(expected.entries),
                          " ".join("%s=%s" % (i, "%s%d" % w if w else "-")
                                   for i, w in align(p["plan"], msg)))
            self._publish(PARTIAL if expected.left_out else IN_STEP,
                          self._sent_message(len(expected.entries), expected.left_out))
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

    def _sent_message(self, count, left_out):
        """XFMSG after a good send: the first after connect or switch-on is
        never quiet (brief 3.2); the first part left out is always named."""
        parts = []
        if self.first_sync:
            parts.append("XP SENT %d" % count)
        if left_out:
            parts.append(left_out[3:] if parts else left_out)
        return ", ".join(parts)

    def _settle_s(self):
        hello = self.hello or {}
        return float(hello.get("settle_ms", SETTLE_MS)) / 1000.0

    # --- sending ----------------------------------------------------------------
    def sync(self):
        """Send the loaded plan if X-Plane does not hold it already."""
        self.want_sync = False
        self.held = False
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
            expected = expected_plan(plan)
        except Refused as e:
            self._publish(DIFFER, str(e))
            return
        if self.xp_plan is not None and holds(expected, self.xp_plan):
            # Already there: an echo, a recommit of the same route, or a
            # reconnect to a sim that kept it.
            self.sent = expected
            self._publish(PARTIAL if expected.left_out else IN_STEP, expected.left_out)
            self.first_sync = False
            return
        ground = self.on_ground()
        if ground is not True:
            # A load in flight puts X-Plane on entry 0, and nothing puts it
            # back on its leg reliably (FPLX5a): wait for the ground.
            self.held = True
            self.log.info("xplane: crossfill: plan held: %s",
                          "in flight" if ground is False else "no airspeed")
            self._publish(DIFFER, HELD_IN_FLIGHT if ground is False else HELD_NO_IAS)
            return
        cycle = str(self._read("FPLDBCYC")[0] or "") if "FPLDBCYC" in self.parent.db_list() else ""
        if not (cycle.isdigit() and len(cycle) == 4):
            cycle = text_cycle((self.xp_plan or {}).get("plan"))
        gen = self.gen_seen + 1
        self.gen_seen = gen
        self.pending = {"op": "push", "gen": gen, "expected": expected, "plan": plan,
                        "deadline": self.clock() + self._settle_s() + READBACK_GRACE_S}
        self.log.info("xplane: crossfill: sending gen %d: %s%s", gen,
                      " ".join("%s(%s)" % (e["id"], e["via"]) for e in expected.entries),
                      "".join(" %s=%s" % kv for kv in expected.header()))
        self._publish(SYNCING)
        req = {"op": "push", "gen": gen, "plan": fms_text(expected, cycle)}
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
        if self.held and self.pending is None:
            ground = self.on_ground()
            if ground:
                self.want_sync = True
            else:
                # still held; the message follows the airspeed's reason
                self._publish(None, HELD_IN_FLIGHT if ground is False else HELD_NO_IAS)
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
                    if self.status != NO_LINK or self.message != NO_LINK_MSG:
                        self._publish(NO_LINK, NO_LINK_MSG, lost=True)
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
