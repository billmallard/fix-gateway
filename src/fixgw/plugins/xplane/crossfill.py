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
- **X-Plane's own edits** (FPLX6, AER-8025, brief 3.2, 5.5 and 7).  With
  ``XFILL`` 1 they are logged, and the state reads DIFFER, but nothing is done
  about them.  With ``XFILL`` 2 an edit crosses back: the adapter puts
  X-Plane's plan on the ``XFPL`` block (``xfpl_block``: the saved text's
  en-route lines and procedure names, ``XFSEQ`` last), and the one pyEfis
  display configured as the importer rebuilds it from its own navdata and
  commits it as an ordinary edit, or refuses the whole of it by name.  It
  answers on ``XFACK``, after ``XFAMSG``.  The adapter never writes the route
  block, so the editor stays its one writer.
- **The glass wins a collision** (brief 3.2): an edit in X-Plane that arrives
  while a commit on the glass has not reached X-Plane yet, or that the
  importer finds behind a newer commit (``XFBASE``), is lost and said to be
  lost (``XP EDIT LOST``), and X-Plane is sent the glass plan.
- **At start-up** (on connect, or when ``XFILL`` goes on) a plan our engine
  has loaded is sent; with none, and ``XFILL`` 2, X-Plane's plan is taken.
  Either is annunciated (``XP SENT 4``, ``XP TAKEN 4``).
- **The active leg** (FPLX5, AER-8026; ``Follow``): X-Plane's leg is read,
  never set, since on the sim bench 5 of 29 ``set_dest``/``direct_to`` calls
  without a load flew the leg asked for.  With ``GPSSRC`` 1 our engine follows
  X-Plane through ``FPLCMD``; with ``GPSSRC`` 0 a lasting difference reads
  ``XP LEG DIFFERS``.
- **The steering watchdog's heartbeat** (XPSTEER2, AER-8921): to a plugin
  whose hello offers ``watchdog_ms`` (0.2.0 and later), ``{"op": "hb",
  "steer": 0|1}`` once a second and at once on a change, ``steer`` 1 while
  the ``steer`` adapter holds X-Plane's ``override_gps``.  If the link then
  drops or goes silent, the plugin clears the flag, so a dead gateway does
  not leave X-Plane's autopilot flying a frozen needle.  An older plugin is
  sent none: it would answer each one ``unknown_op``.  The heartbeat also
  says ``fd`` 1 while the ``xplane_inner`` plugin holds X-Plane's flight
  director override (ATTWDOG1, AER-9097): a plugin whose hello offers
  ``watchdog_fd`` (0.3.0 and later) then turns X-Plane's servos off and
  clears the override on the same loss.  With an older plugin that is
  logged once per link, since a dead gateway would leave X-Plane flying the
  last pitch and bank (XPB-035).

The adapter is the one writer of ``XFSTAT``, ``XFMSG`` and the ``XFPL``
block.  ``XFILL`` is the pilot's switch (0 off, 1 send, 2 both ways).  The
adapter only reads it, and ``XFACK`` and ``XFAMSG``, the importer's.
"""

import collections
import json
import logging
import select
import socket
import threading
import time

from fixgw import geo
from fixgw.autopilot import holder_of
from fixgw.inner_loop import INNER_LOOP_KEYS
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

# The active leg (FPLX5, AER-8026).  X-Plane's leg is read, never set (Follow).
LEG_DIFFERS = "XP LEG DIFFERS"     # GPSSRC 0: X-Plane flies another leg
LEG_OFF_PLAN = "XP LEG OFF PLAN"   # X-Plane's leg is not one of our slots
LEG_SET = "XP LEG SET"             # GPSSRC 1: our engine moved to X-Plane's leg
LEG_REFUSED = "XP LEG REFUSED"     # ... and the engine refused or did not answer
FOLLOW_WINDOW_S = 20.0             # brief 6.1, follow_window_s
PILOT_SETTLE_S = 2.0               # for X-Plane's course after a pilot action
CMD_ACK_S = 5.0
DTO_TOL_DEG = 5.0
STATE_SUSP, STATE_OBS = 3, 4       # FPLSTATE
PROC_APPROACH = (4, 5)             # FPLSfKIND of an approach and its missed
# X-Plane's GPS ident (the active waypoint's), read over RREF one byte each.
IDENT_RREF_BASE = 7000
IDENT_LEN = 8
IDENT_DREF = "sim/cockpit2/radios/indicators/gps_nav_id[%d]"
# The keys the follower needs besides KEYS; without them it stays off.
FOLLOW_KEYS = ("GPSSRC", "FPLACTLEG", "FPLSTATE", "FPLSUSPMAP", "FPLCMD", "FPLCMDACK",
               "EXTCRS", "LAT", "LONG", "MAGVAR")

# The first procedure part left out, by segment kind (FPLSfKIND).
LEFT_OUT = {2: "SID", 3: "STAR", 4: "APPROACH", 5: "APPROACH"}
# A procedure segment kind's .fms part; the missed goes with its approach.
PART = {2: "SID", 3: "STAR", 4: "APP", 5: "APP"}
# XPLMNavType of an entry X-Plane makes for a leg with no fix ("(413)",
# "(INTC)", "VECTOR"; brief 4.7 item 2).  Never compared.
NAV_UNKNOWN = 0

LINK_LOST_S = 3.0       # the plugin sends a heartbeat a second
HB_S = 1.0              # ours, to a plugin with a steering watchdog (XPSTEER2)
RECONNECT_S = 2.0
CONNECT_TIMEOUT_S = 2.0
READBACK_GRACE_S = 5.0  # past the plugin's settle time
BUSY_RETRY_S = 1.0
SETTLE_MS = 4000        # until hello says otherwise

# The keys the adapter needs, all in database/flightplan.yaml.
KEYS = ("XFILL", "XFSTAT", "XFMSG", "FPLLDSEQ", "FPLSEQ", "FPLCOUNT")

# --- the way back (FPLX6) ---------------------------------------------------
# The .fms header lines that name a procedure's parts, and the XFPL key each
# goes on (brief section 7), in the order X-Plane writes them.
XF_HEADER = (("DEPRWY", "XFDEPRWY"), ("SID", "XFSID"), ("SIDTRANS", "XFSIDTR"),
             ("DESRWY", "XFDESRWY"), ("STAR", "XFSTAR"), ("STARTRANS", "XFSTARTR"),
             ("APP", "XFAPP"), ("APPTRANS", "XFAPPTR"))
# A header line that means nothing without its procedure, which X-Plane
# may still write (a runway picked with no SID), and the line it needs.
XF_NEEDS = {"DEPRWY": ("SID",), "SIDTRANS": ("SID",), "STARTRANS": ("STAR",),
            "APPTRANS": ("APP",), "DESRWY": ("STAR", "APP")}
# Each en-route entry's fields on the XFPL block, and what a blank one holds.
XF_FIELDS = (("ID", ""), ("TYPE", 0), ("VIA", ""), ("LAT", 0.0), ("LON", 0.0))
# A .fms entry type to our slot type (FPLfTYPE: 1 airport, 2 VOR, 3 NDB,
# 4 fix, 5 user waypoint).
FPL_TYPE = {1: 1, 3: 2, 2: 3, 11: 4, 28: 5}
FPL_USER = 5
# The .fms via column's words that do not name an airway.
NOT_AIRWAY = ("ADEP", "ADES", "DRCT")
# How near a lat/lon entry of X-Plane's must be to a saved-text line to be
# the same point: the text rounds to six decimals.
SAME_POINT_DEG = 1e-4
# The XFPL block, XFACK and XFAMSG; a database without them has no way back.
BACK_KEYS = ("XFSEQ", "XFBASE", "XFCOUNT", "XFCYC", "XFACK", "XFAMSG",
             "XF1ID", "XF100LON") + tuple(key for _name, key in XF_HEADER)

# The importer's answer, a display's, should come within a second or two; a
# first import may load its navdata.  Past this, no display is importing.
IMPORT_TIMEOUT_S = 15.0
# After the importer commits, the engine loads or refuses the plan within
# its own cycle.
IMPORT_LOAD_S = 5.0
EDIT_LOST = "XP EDIT LOST"
NOT_TAKEN = "XP NOT TAKEN"
EDIT_REFUSED = "XP EDIT REFUSED"


def _inner_loop_holds_fd():
    """True while the holder of the inner-loop keys says it sets X-Plane's
    flight director override (the xplane_inner plugin, ATTWDOG1)."""
    return bool(getattr(holder_of(INNER_LOOP_KEYS), "fd_override", False))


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


def route_canonical(header, rows):
    """Brief 3.3's content form of a plan, to compare one side's with the
    other's: the procedure names, and each en-route entry's (ident, type,
    airway), a user waypoint's ident cut as X-Plane's saved text cuts it.
    Positions and altitudes belong to the navdata and are left out."""
    head = tuple((name, str(header.get(name) or "")) for name, _key in XF_HEADER)
    body = tuple((ident[:USER_IDENT_MAX] if typ == FPL_USER else ident, typ, via)
                 for ident, typ, via in rows)
    return head, body


def expected_canonical(expected):
    """``route_canonical`` of a plan we send (an ``Expected``)."""
    rows = [(e["id"], FPL_TYPE[e["fms"]], "" if e["via"] in NOT_AIRWAY else e["via"])
            for e in expected.entries]
    return route_canonical(dict(expected.header()), rows)


class XfplBlock:
    """X-Plane's plan as the XFPL block carries it.  ``entries`` are dicts
    (``id``, ``type`` as FPLfTYPE, ``via``, "" for direct, ``lat``, ``lon``)
    from the departure to the destination; ``header`` maps the .fms header
    names (``SID``, ``APP``, ...) to their values; ``cycle`` is X-Plane's;
    ``dropped`` are the idents X-Plane listed after the destination."""

    def __init__(self, entries, header, cycle, dropped):
        self.entries = entries
        self.header = header
        self.cycle = cycle
        self.dropped = dropped

    def canonical(self):
        return route_canonical(self.header,
                               [(e["id"], e["type"], e["via"]) for e in self.entries])


def _whole_ident(ident, lat, lon, primary):
    """A user waypoint's ident as X-Plane's entry list has it: its saved
    text keeps only five characters (brief 4.7 item 6)."""
    for e in primary:
        if int(e.get("type", 0)) == NAV_LATLON and str(e.get("id", "")).startswith(ident) \
                and abs(float(e.get("lat", 0.0)) - lat) < SAME_POINT_DEG \
                and abs(float(e.get("lon", 0.0)) - lon) < SAME_POINT_DEG:
            return str(e["id"])
    return ident


def xfpl_block(message):
    """X-Plane's plan in a plugin plan message, as an ``XfplBlock``.

    Built from the saved text, which is the only place that names the
    procedures and each entry's airway: its en-route lines are the plan's own
    entries, and a SID's, a STAR's and an approach's legs are not among them
    (brief 4.7 items 1 and 2).  A line after the destination is an off-route
    direct-to, which the G1000 appends there (item 4), and is left out.
    Raises Refused when the text has no en-route lines but the plan has
    entries (the 737 FMS saves none, item 1), or a line of a type we have no
    slot for."""
    text = message.get("plan") or ""
    primary = (message.get("entries") or {}).get("primary") or []
    names = {name for name, _key in XF_HEADER}
    header, cycle, lines, numenr = {}, "", [], False
    for raw in text.splitlines():
        parts = raw.split()
        if not parts:
            continue
        if not numenr:
            if parts[0] == "NUMENR":
                numenr = True
            elif len(parts) >= 2 and parts[0] == "CYCLE":
                cycle = parts[1]
            elif len(parts) >= 2 and parts[0] in names:
                header[parts[0]] = parts[1].upper()
            continue
        if len(parts) >= 6 and parts[0].isdigit():
            lines.append(parts)
    header = {k: v for k, v in header.items()
              if any(header.get(n) for n in XF_NEEDS.get(k, (k,)))}
    if not lines and primary:
        raise Refused("XP NO ROUTE IN SAVE")
    entries, dropped = [], []
    for parts in lines:
        if entries and entries[-1]["end"]:
            dropped.append(parts[1].upper())
            continue
        fms, ident, via = int(parts[0]), parts[1].upper(), parts[2].upper()
        if fms not in FPL_TYPE:
            raise Refused("XP %s TYPE %d" % (ident, fms))
        lat, lon = float(parts[4]), float(parts[5])
        if FPL_TYPE[fms] == FPL_USER:
            ident = _whole_ident(ident, lat, lon, primary)
        entries.append({"id": ident, "type": FPL_TYPE[fms],
                        "via": "" if via in NOT_AIRWAY else via,
                        "lat": lat, "lon": lon, "end": via == "ADES"})
    if len(entries) > MAX_ENTRIES:
        raise Refused("XP TOO LONG %d" % len(entries))
    for e in entries:
        del e["end"]
    return XfplBlock(entries, header, cycle, dropped)


def _cmd_seq(text):
    """The seq at the head of an FPLCMD line, 0 if there is none."""
    try:
        return int(str(text or "").split()[0])
    except (IndexError, ValueError):
        return 0


def _adiff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


class Follow:
    """The active leg (FPLX5, brief section 6, as ruled on AER-8026).

    X-Plane's leg is read, never set.  On the sim bench (2026-12-14,
    ``doc/evidence/aer-8026-fplx5-bench/``) 5 of 29 ``set_dest`` and
    ``direct_to`` calls on a plan X-Plane already held flew the leg asked
    for, so nothing here writes X-Plane's leg:

    - ``GPSSRC`` = 1 (X-Plane on the HSI): our engine follows X-Plane.  A
      difference that lasts ``window_s`` is a sequence one navigator made
      first, and the follower sends ``FPLCMD ACT``; X-Plane sequences 7 to
      24 s before it reports its next entry, and our engine about 6 s after
      X-Plane turns (XPB-001), so a difference shorter than the window sorts
      itself out.  A jump that is not to the next entry is a pilot action
      on X-Plane, followed at once (after ``PILOT_SETTLE_S``, for X-Plane's
      course to settle): ``DTO`` when X-Plane's course is the bearing from
      present position, else ``ACT``.  X-Plane past the MAP while our engine
      is suspended there is ``RESUME``.  A pilot SUSP or OBS on our engine
      is never overridden.
    - ``GPSSRC`` = 0 (our engine on the HSI): X-Plane cannot be made to
      follow.  A difference that lasts ``window_s`` reads ``XP LEG DIFFERS``.

    X-Plane's leg is the entry its plugin reports active (``active.dest``),
    taken to one of our slots through the alignment table (brief 5.4).  The
    API does not say which of X-Plane's plans it flies; on the bench the
    primary plan stayed on the destination airport through the approach,
    and only the GPS ident showed the approach active.  So X-Plane flies its
    approach plan when its GPS ident is the approach plan's active entry and
    not the primary's.  ``note`` is the XFMSG the follower has to say, or ""."""

    def __init__(self, xf, window_s=FOLLOW_WINDOW_S):
        self.xf = xf
        self.window_s = float(window_s)
        self.dest = None          # X-Plane's active entry by plan id
        self.slots = {}           # (plan name, index) -> our slot
        self.points = []          # our points, by slot - 1
        self.ident = [0] * IDENT_LEN
        self.ident_seen = False
        self.reset()

    def reset(self):
        self.last_xp = None       # X-Plane's leg as our slot, last seen
        self.last_plan = None     # and the plan it was on ("primary", "approach")
        self.plan_now = None
        self.differs_since = None
        self.jump_at = None       # a pilot action on X-Plane, awaiting its course
        self.pending = None       # our FPLCMD awaiting its ack
        self.done_for = None      # X-Plane's leg last sent for (or refused)
        self.note = ""

    # --- what X-Plane reports -------------------------------------------
    def on_active(self, dest):
        if isinstance(dest, list):
            self.dest = list(dest)
        elif isinstance(dest, dict):
            self.dest = [dest.get("primary", -1), -1, dest.get("approach", -1), -1]

    def aligned(self, plan, message):
        """The alignment table for a plan X-Plane holds."""
        self.points = list(plan.points)
        self.slots = {where: k for k, (_ident, where) in enumerate(align(plan, message), start=1)
                      if where is not None}
        self.reset()

    def xp_ident(self):
        if not self.ident_seen:
            return None
        return "".join(chr(c) for c in self.ident if 32 < c < 127)

    def xp_slot(self):
        """X-Plane's leg as one of our slots, or None (not ours to name)."""
        entries = (self.xf.xp_plan or {}).get("entries") or {}
        if not self.dest:
            return None
        primary, approach = entries.get("primary") or [], entries.get("approach") or []
        which, j = "primary", self.dest[0]
        ident = self.xp_ident()
        app = self.dest[2] if len(self.dest) > 2 else -1
        if ident and 0 <= app < len(approach) and approach[app].get("id") == ident \
                and not (0 <= j < len(primary) and primary[j].get("id") == ident):
            which, j = "approach", app
        self.plan_now = which
        if which == "primary" and approach and j == len(primary) - 1:
            # X-Plane flies to its destination airport with an approach
            # loaded and not yet active: it keeps the approach in a plan of
            # its own, where our engine holds it before the airport.  Not
            # followed, or our engine would skip the approach.
            return None
        if j is None or j < 1 and which == "primary":
            return None
        if (which, j) in self.slots:
            return self.slots[(which, j)]
        # An entry our table holds once on another plan: the transition fix
        # that ends the en route part and opens X-Plane's approach plan.
        got = (approach if which == "approach" else primary)
        if not 0 <= j < len(got):
            return None
        same = [k for k, p in enumerate(self.points, start=1) if _ident(p) == got[j].get("id")]
        return same[0] if len(same) == 1 else None

    # --- the rule ---------------------------------------------------------
    def tick(self, now, read):
        """One look at both navigators; ``read(key)`` is the bus value."""
        k = self.xp_slot()
        ours = self._ours(read)
        if self.pending is not None:
            self._ack(now, read)
            return
        if k is None:
            # X-Plane flies a leg we cannot name (a leg with no fix, an
            # off-route direct-to, its departure entry): never followed, and
            # said after the window, as any difference.
            # last_xp and last_plan are kept, so the approach activation that
            # follows a leg we cannot name is still a pilot action.
            self.jump_at = None
            active = bool(self.dest) and (self.dest[0] or 0) > 0 and bool(self.slots)
            if not active or (ours == 0 and int(read("GPSSRC") or 0) != 1):
                self.differs_since = None
                if self.note == LEG_OFF_PLAN:
                    self.note = ""
                return
            if self.differs_since is None:
                self.differs_since = now
            if now - self.differs_since >= self.window_s:
                self.note = LEG_OFF_PLAN
            return
        if k != self.last_xp or self.plan_now != self.last_plan:
            # Not the next entry, or the other plan (approach activation):
            # a pilot action on X-Plane.
            if self.last_xp is not None and (k != self.last_xp + 1 or self.plan_now != self.last_plan):
                self.jump_at = now
            self.last_xp, self.last_plan = k, self.plan_now
            self.done_for = None
            self.differs_since = None   # the window starts at X-Plane's change
            if self.note != LEG_DIFFERS:
                self.note = ""
        if k == ours:
            self.differs_since = self.jump_at = None
            if self.note in (LEG_DIFFERS, LEG_OFF_PLAN):
                self.note = ""
            return
        if self.differs_since is None:
            self.differs_since = now
        if int(read("GPSSRC") or 0) != 1:
            self.jump_at = None
            if ours == 0:
                # Our engine flies no leg: nothing to differ from.
                self.differs_since = None
                if self.note == LEG_DIFFERS:
                    self.note = ""
            elif now - self.differs_since >= self.window_s:
                self.note = LEG_DIFFERS
            return
        if self.done_for == k:
            return
        state = int(read("FPLSTATE") or 0)
        if int(read("FPLSUSPMAP") or 0) == 1:
            if k > ours:
                self._send(now, read, "RESUME", k)
            return
        if state in (STATE_SUSP, STATE_OBS):
            return
        if self.jump_at is not None:
            if now - self.jump_at >= PILOT_SETTLE_S:
                self.jump_at = None
                self._send(now, read, self._verb(k, read), k)
            return
        if now - self.differs_since >= self.window_s:
            self._send(now, read, "ACT", k)

    def _verb(self, k, read):
        """DTO when X-Plane's course is the bearing from present position to
        slot k, not slot k's leg; ACT otherwise.  On the leg they agree, and
        either does."""
        to = self.points[k - 1]
        try:
            crs = float(read("EXTCRS"))
            var = float(read("MAGVAR") or 0.0)
            lat, lon = float(read("LAT")), float(read("LONG"))
        except (TypeError, ValueError):
            return "ACT"
        crs_true = (crs - var) % 360.0
        dto = geo.bearing_deg(lat, lon, to.lat, to.lon)
        if k < 2:
            return "DTO"
        frm = self.points[k - 2]
        leg = geo.bearing_deg(frm.lat, frm.lon, to.lat, to.lon)
        if _adiff(crs_true, dto) <= DTO_TOL_DEG and _adiff(crs_true, dto) < _adiff(crs_true, leg):
            return "DTO"
        return "ACT"

    def _ours(self, read):
        """Our engine's leg as a point of ours (1-based), from FPLACTLEG,
        which counts every slot: 0 for no leg, -1 for a slot with no point
        (a leg with no fix, such as a CA)."""
        slot = int(read("FPLACTLEG") or 0)
        if slot == 0:
            return 0
        for k, p in enumerate(self.points, start=1):
            if any(s == slot for s, _kind in (p.slots or ((k, 0),))):
                return k
        return -1

    def _slot(self, k):
        """The bus slot to command for point k: the approach's own copy of a
        fix when X-Plane flies its approach plan (approach activation arms
        the approach there), the en route one otherwise."""
        pairs = self.points[k - 1].slots or ((k, 0),)
        approach = self.last_plan == "approach"
        for s, kind in pairs:
            if (kind in PROC_APPROACH) == approach:
                return s
        return pairs[0][0]

    def _send(self, now, read, verb, k):
        seq = max(_cmd_seq(read("FPLCMD")), abs(int(read("FPLCMDACK") or 0))) + 1
        line = "%d %s" % (seq, verb) if verb == "RESUME" else "%d %s %d" % (seq, verb, self._slot(k))
        self.pending = {"seq": seq, "for": k, "line": line, "at": now}
        self.done_for = k
        self.xf.log.info("xplane: crossfill: our engine follows X-Plane: FPLCMD %s", line)
        self.xf.write_command(line)

    def _ack(self, now, read):
        p = self.pending
        ack = int(read("FPLCMDACK") or 0)
        name = _ident(self.points[p["for"] - 1]) if 0 < p["for"] <= len(self.points) else ""
        if ack == p["seq"]:
            self.pending = None
            self.differs_since = None
            self.note = (LEG_SET + " " + name).strip()
        elif ack == -p["seq"] or now - p["at"] > CMD_ACK_S:
            self.pending = None
            self.xf.log.warning("xplane: crossfill: FPLCMD %s %s", p["line"],
                                "refused" if ack == -p["seq"] else "not answered")
            self.note = LEG_REFUSED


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
        # The way back (FPLX6) needs the XFPL block, XFACK and XFAMSG.
        self.back = self.enabled and self._back_keys_present()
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
        self.plan_message = None
        self.follow = None
        # True while X-Plane's autopilot flies our needle; the plugin wires
        # in the steer adapter's (XPSTEER2).
        self.steering = lambda: False
        # True while X-Plane's servos fly the guidance computer's attitude
        # through the flight director override (ATTWDOG1).
        self.fd_override = _inner_loop_holds_fd
        if self.enabled and self._follow_keys_present():
            self.follow = Follow(self, config.get("follow_window_s", FOLLOW_WINDOW_S))
        self.raw_log = None
        path = config.get("raw_log")
        if self.enabled and path:
            self.raw_log = open(path, "a", encoding="utf-8")
        if self.enabled:
            for key in ("FPLLDSEQ", "XFILL") + (("XFACK",) if self.back else ()):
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

    def _back_keys_present(self):
        listed = set(self.parent.db_list())
        missing = [key for key in BACK_KEYS if key not in listed]
        if missing:
            self.log.warning(
                "xplane: crossfill: no way back (XFILL 2 sends only): the database "
                "has no %s (database/flightplan.yaml predates FPLX6)", ", ".join(missing))
            return False
        return True

    def _follow_keys_present(self):
        missing = []
        for key in FOLLOW_KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error("xplane: crossfill: the active leg is not followed: the database "
                           "has no %s", ", ".join(missing))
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
        self.hb_due = 0.0        # our next heartbeat (XPSTEER2) ...
        self.hb_steer = None     # ... and the steer it last said
        self.hb_fd = None        # ... and the fd (ATTWDOG1)
        self.fd_unwatched = False  # said once a link: the plugin cannot clear it
        self.sent = None         # the Expected of the last good push
        self.held = False        # a send waits for the ground (FPLX5a)
        self.take = None         # X-Plane's plan on the XFPL block, unanswered
        self.taken = None        # the last one the importer committed
        self.note = ""           # XP EDIT LOST, kept on the message ...
        self.note_for = None     # ... until a plan other than this one is sent
        follow = getattr(self, "follow", None)
        if follow is not None:
            follow.dest = None
            follow.slots = {}
            follow.reset()

    # --- the bus ------------------------------------------------------------
    def _read(self, key):
        return self.parent.db_read(key)

    def xfill(self):
        try:
            return int(self._read("XFILL")[0])
        except (KeyError, TypeError, ValueError):
            return 0

    def both_ways(self):
        """XFILL 2, on a database that has the XFPL block."""
        return self.back and self.xfill() == 2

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
        stops) and XFMSG (on change).  ``status`` and ``message`` are the
        plan's; while the plans are in step, the follower's note takes XFMSG
        (after ``XP EDIT LOST`` while it stands), and a note other than
        ``XP LEG SET`` reads PARTIAL."""
        if status is not None:
            self.status = status
        if message is not None:
            self.plan_message = message
        status, message = self.status, self.plan_message
        leg = self.follow.note if self.follow is not None else ""
        if leg and status in (IN_STEP, PARTIAL):
            message = self._join(leg)
            if not leg.startswith(LEG_SET):
                status = PARTIAL
        if status is not None:
            state = self.parent.db_get_item("XFSTAT")
            state.set(status, old=lost, bad=False, fail=False, secfail=False)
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
            if not isinstance(msg, dict):
                continue
            # A message of the wrong shape (``entries`` a list, say) must not
            # end the crossfill thread: logged, and the next line is read
            # (XPPUBGUARD1, register 7.42 WF14).
            try:
                self.handle(msg)
            except Exception as e:
                self.log.warning("xplane: crossfill: %r message from the plugin "
                                 "failed (%r)", msg.get("type"), e)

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
            if self.follow is not None:
                self.follow.on_active(msg.get("dest"))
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

    def _plan(self, msg):
        self.xp_plan = msg
        if self.follow is not None:
            self.follow.on_active(msg.get("dest"))
        if msg.get("reason") == "connect":
            self.want_sync = True
            return
        if msg.get("reason") != "edit":
            return
        ids = " ".join(e.get("id", "?") for e in (msg.get("entries") or {}).get("primary") or [])
        self.log.info("xplane: crossfill: X-Plane plan edited in the sim, gen %s: %s",
                      msg.get("gen"), ids)
        if self.both_ways():
            self._edited(msg)
            return
        if self.held:
            # A plan held in flight may now be X-Plane's own (loaded in the
            # sim): look again, and an echo reads in step.
            self.want_sync = True
            return
        if self.pending is None and self.sent is not None:
            if not holds(self.sent, msg):
                # Send only: the edit stays in X-Plane until the next send.
                self._publish(DIFFER, "XP EDITED IN SIM")

    # --- the way back (FPLX6) -------------------------------------------------
    def _edited(self, msg):
        """An edit in X-Plane, with XFILL 2: offered to the importer, unless
        it is our own plan back or it collides with a commit on the glass."""
        settled = self.pending is None
        if settled and self.sent is not None and holds(self.sent, msg):
            return
        try:
            route = xfpl_block(msg)
        except Refused as e:
            self._publish(DIFFER, str(e))
            return
        if route.dropped:
            # An off-route direct-to: the G1000 lists the fix after the
            # destination (brief 4.7 item 4).  Not a change of route.
            self.log.info("xplane: crossfill: after the destination, not taken: %s",
                          " ".join(route.dropped))
        canon = route.canonical()
        if settled and self.sent is not None and canon == expected_canonical(self.sent):
            return
        if not settled or self.held or self.want_sync or "FPLLDSEQ" in self.flags:
            # The glass committed a plan X-Plane has not taken yet.
            self._lost()
            return
        self._offer(route)

    def _lost(self):
        """The glass wins a collision (brief 3.2): X-Plane's edit is lost,
        said to be lost, and X-Plane is sent the glass plan."""
        self.log.warning("xplane: crossfill: an edit in X-Plane met a commit on the "
                         "glass; the glass plan wins")
        self.note, self.note_for = EDIT_LOST, None
        self.want_sync = True
        self._publish(DIFFER, EDIT_LOST)

    def _offer(self, route):
        """X-Plane's plan on the XFPL block for the importer: every entry,
        the header, XFCOUNT and XFBASE, then XFSEQ last."""
        read, write = self._read, self.parent.db_write
        seq = max(int(read("XFSEQ")[0] or 0), abs(int(read("XFACK")[0] or 0))) + 1
        old = int(read("XFCOUNT")[0] or 0)
        for n in range(1, max(len(route.entries), old) + 1):
            e = route.entries[n - 1] if n <= len(route.entries) else \
                {name.lower(): blank for name, blank in XF_FIELDS}
            write("XF%dID" % n, e["id"])
            write("XF%dTYPE" % n, e["type"])
            write("XF%dVIA" % n, e["via"])
            write("XF%dLAT" % n, e["lat"])
            write("XF%dLON" % n, e["lon"])
        for name, key in XF_HEADER:
            write(key, route.header.get(name, ""))
        write("XFCYC", route.cycle)
        write("XFCOUNT", len(route.entries))
        write("XFBASE", int(read("FPLSEQ")[0] or 0))
        write("XFSEQ", seq)
        self.take = {"seq": seq, "canon": route.canonical(), "count": len(route.entries),
                     "deadline": self.clock() + IMPORT_TIMEOUT_S}
        self.log.info("xplane: crossfill: X-Plane's plan offered to the importer as XFSEQ %d: "
                      "%s%s", seq, " ".join("%s(%s)" % (e["id"], e["via"] or "DRCT")
                                            for e in route.entries),
                      "".join(" %s=%s" % kv for kv in sorted(route.header.items())))
        self._publish(SYNCING)

    def _answered(self):
        """The importer's XFACK: XFSEQ when it committed X-Plane's plan,
        -XFSEQ when it refused it, XFAMSG saying why."""
        t = self.take
        if t is None:
            return
        try:
            ack = int(self._read("XFACK")[0])
        except (KeyError, TypeError, ValueError):
            return
        if ack == t["seq"]:
            self.take = None
            self.note, self.note_for = "", None
            self.taken = {"canon": t["canon"], "count": t["count"],
                          "fplseq": int(self._read("FPLSEQ")[0] or 0),
                          "check_at": self.clock() + IMPORT_LOAD_S}
            self.log.info("xplane: crossfill: XFSEQ %d committed by the importer as FPLSEQ %d",
                          t["seq"], self.taken["fplseq"])
        elif ack == -t["seq"]:
            self.take = None
            reason = str(self._read("XFAMSG")[0] or "").strip() or EDIT_REFUSED
            self.log.warning("xplane: crossfill: XFSEQ %d refused by the importer: %s",
                             t["seq"], reason)
            if reason == EDIT_LOST:
                self._lost()
            else:
                self._publish(DIFFER, reason)

    def _taken_in_step(self, expected):
        """Whether X-Plane holds, unchanged, the plan the importer took, and
        ``expected`` (what the engine loaded) is that plan: in step with
        nothing to send, though the procedures' legs are each side's own."""
        if self.taken is None or self.xp_plan is None:
            return False
        try:
            xp = xfpl_block(self.xp_plan).canonical()
        except Refused:
            return False
        return xp == self.taken["canon"] == expected_canonical(expected)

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
            if self.note:
                self.note_for = expected_canonical(expected)
            if self.follow is not None:
                self.follow.on_active(msg.get("dest"))
                self.follow.aligned(p["plan"], msg)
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
        return self._join("XP SENT %d" % count if self.first_sync else "", left_out)

    def _join(self, *parts):
        """One XFMSG from several messages, ``XP EDIT LOST`` first while it
        stands: ``XP EDIT LOST, SENT 4, NO APPROACH``."""
        parts = [p for p in (self.note,) + parts if p]
        return ", ".join(p if i == 0 else p[3:] if p.startswith("XP ") else p
                         for i, p in enumerate(parts))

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
            if why.startswith("No flight plan") and not xp_empty and self.both_ways():
                # The start-up rule (brief 3.2): with no plan of ours, X-Plane's.
                self._take_at_start()
            elif why.startswith("No flight plan"):
                self._publish(IN_STEP if xp_empty else DIFFER, "" if xp_empty else "XP OWN PLAN")
            elif self.status in (None, NO_LINK, SYNCING):
                self._publish(DIFFER, "")
            return
        try:
            expected = expected_plan(plan)
        except Refused as e:
            self._publish(DIFFER, str(e))
            return
        if self.note and self.note_for is not None and expected_canonical(expected) != self.note_for:
            self.note, self.note_for = "", None
        if self._taken_in_step(expected):
            # The plan the importer took from X-Plane, now loaded: nothing to
            # send back.
            self.sent = expected
            if self.follow is not None:
                self.follow.aligned(plan, self.xp_plan)
            self._publish(PARTIAL if expected.left_out else IN_STEP, self._join(
                "XP TAKEN %d" % self.taken["count"] if self.first_sync else "", expected.left_out))
            self.taken = None
            self.first_sync = False
            return
        if self.xp_plan is not None and holds(expected, self.xp_plan):
            # Already there: an echo, a recommit of the same route, or a
            # reconnect to a sim that kept it.
            self.sent = expected
            if self.note:
                self.note_for = expected_canonical(expected)
            if self.follow is not None:
                self.follow.aligned(plan, self.xp_plan)
            self._publish(PARTIAL if expected.left_out else IN_STEP, self._join(expected.left_out))
            self.first_sync = False
            return
        ground = self.on_ground()
        if ground is not True:
            # A load in flight puts X-Plane on entry 0, and nothing puts it
            # back on its leg reliably (FPLX5a): wait for the ground.
            self.held = True
            self.log.info("xplane: crossfill: plan held: %s",
                          "in flight" if ground is False else "no airspeed")
            self._publish(DIFFER, self._join(HELD_IN_FLIGHT if ground is False else HELD_NO_IAS))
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

    def _take_at_start(self):
        try:
            route = xfpl_block(self.xp_plan)
        except Refused as e:
            self._publish(DIFFER, str(e))
            return
        if route.entries:
            self._offer(route)
        else:
            self._publish(IN_STEP, "")

    def tick(self):
        """Timers and flagged work.  Run often from the link thread."""
        now = self.clock()
        while self.flags:
            key = self.flags.popleft()
            if key == "FPLLDSEQ":
                self.want_sync = True
            elif key == "XFILL" and self.xfill() in (1, 2):
                self.first_sync = True
                self.want_sync = True
            elif key == "XFACK":
                self._answered()
        if not self.link:
            return
        if now - self.last_rx > LINK_LOST_S:
            self.drop("no message for %.0f s" % (now - self.last_rx))
            return
        self._heartbeat(now)
        if not self.link:
            return               # the send failed and dropped the link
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
                self._publish(None, self._join(HELD_IN_FLIGHT if ground is False else HELD_NO_IAS))
        t = self.take
        if t is not None and now > t["deadline"]:
            # No display answered: none is configured as the importer.
            self.take = None
            self.log.warning("xplane: crossfill: no answer to XFSEQ %d from an importer", t["seq"])
            self._publish(DIFFER, NOT_TAKEN)
        tk = self.taken
        if tk is not None and tk["check_at"] is not None and now >= tk["check_at"]:
            tk["check_at"] = None
            seq, loaded = int(self._read("FPLSEQ")[0] or 0), int(self._read("FPLLDSEQ")[0] or 0)
            if seq == tk["fplseq"] and loaded != seq:
                # The engine refused the commit (FPLMSG says why): our plan
                # is the one before, and X-Plane keeps its edit.
                self.taken = None
                self._publish(DIFFER, EDIT_REFUSED)
        if self.want_sync and self.pending is None and self.take is None \
                and self.hello is not None and self.xp_plan is not None and now >= self.retry_at:
            self.sync()
        self._follow(now)

    def _heartbeat(self, now):
        """Tell a plugin with a steering watchdog whether we steer (XPSTEER2)
        and whether we hold the flight director override (ATTWDOG1)."""
        if self.hello is None or "watchdog_ms" not in self.hello:
            return
        steer = 1 if self.steering() else 0
        fd = 1 if self.fd_override() else 0
        if fd and not self.hello.get("watchdog_fd") and not self.fd_unwatched:
            self.fd_unwatched = True
            self.log.warning(
                "xplane: crossfill: plugin %s does not watch the flight director "
                "override (0.3.0 does): a gateway that dies now leaves X-Plane "
                "flying the last pitch and bank", self.hello.get("plugin", "?"))
        if (steer, fd) == (self.hb_steer, self.hb_fd) and now < self.hb_due:
            return
        self.hb_steer, self.hb_fd = steer, fd
        self.hb_due = now + HB_S
        self.send({"op": "hb", "steer": steer, "fd": fd})

    # --- the active leg (FPLX5) -------------------------------------------------
    def _follow(self, now):
        f = self.follow
        if f is None:
            return
        if self.pending is not None or self.take is not None or self.sent is None \
                or self.status not in (IN_STEP, PARTIAL):
            # Only plans that are equal have legs to compare.
            if f.note:
                f.reset()
                self._publish()
            return
        before = f.note
        f.tick(now, self._value)
        if f.note != before:
            self._publish()

    def _value(self, key):
        try:
            return self._read(key)[0]
        except (KeyError, TypeError, IndexError):
            return None

    def write_command(self, line):
        """One FPLCMD line to our engine (the follower, GPSSRC 1)."""
        self.parent.db_get_item("FPLCMD").set(line, old=False, bad=False, fail=False,
                                              secfail=False)

    def rref_subscriptions(self):
        """X-Plane's GPS ident, for the follower to tell its approach plan
        active (the xplane loop's RREF, through OwnThread)."""
        if self.follow is None:
            return []
        return [(IDENT_RREF_BASE + i, IDENT_DREF % i) for i in range(IDENT_LEN)]

    def rref_feed(self, index, value):
        i = index - IDENT_RREF_BASE
        if self.follow is None or not 0 <= i < IDENT_LEN:
            return False
        self.follow.ident[i] = int(value)
        self.follow.ident_seen = True
        return True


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
