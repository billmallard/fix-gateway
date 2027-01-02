#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Route block encoder for the synthetic flight tier (SYN1).
#
"""Turns a scenario's route into the FIX route block (``FPLf*``, the RS1
segment table, ``FPLCOUNT``/``FPLSEGCNT``/``FPLNAME``/``FPLAPRTYPE``/
``FPLDBCYC``, then ``FPLSEQ`` last) exactly as an editor would publish it
(``doc/flightplan_keys.md``). It stands in for the pilot loading the
procedure on the display; nothing here reads or imports the engine.

Assembling a coded procedure into slots is pyEfis's job (PA7/PA9,
``pyefis/flightplan/proc_load.py``); this encoder has to make the same
choices, and pyEfis's ``tests/flightplan/test_fplroute_conformance.py``
checks that it does, profile by profile, against a fixture regenerated
from this file (``tests/flightplan/fplroute_fixture.py``). Change one here
and regenerate that fixture. The choices, so a reviewer can see them:

- the transition's last fix and the final's ``IF`` (the same fix, coded
  twice) are one slot;
- a ``CA`` leg has no fix, so its slot has an empty ident and a position on
  its coded course from the previous fix, ``ca_point_nm`` along (the
  engine flies a ``CA`` along its course through that point, so any point
  on the course line gives the same leg);
- ``FPLfALT`` and ``FPLfSPD`` as pyEfis's ``proc_load`` writes them: the
  altitude description mapped by :func:`_alt_field`, the record's speed
  limit in knots (0 when none);
- ``FPLfFLAGS``: fly-over from the description code's second character,
  IAF/FAF/MAP from its fourth, MAHP on the slots at the missed approach's
  hold fix, and ``0x20`` (from a coded procedure) on every slot;
- segment rows: the transition plus final as one approach row (kind 4,
  ``RNAV<rwy>.<transition>``), the missed approach as one row (kind 5).

En-route items (:func:`route_slots`) follow RS1 as written: a waypoint is
one kind-0 row; an airway is one kind-1 row from its entry fix (the
waypoint before it) to its exit; the ``departure`` airport, when named, is
the first row and the ``destination`` the last when there is no procedure.
A procedure's rows follow the en-route ones. Every en-route slot is a
``TF`` with no altitude, course or flags: the engine flies a ``TF`` from its
two fixes alone, and an airway's minimum altitudes are not encoded yet.

A ``climb_out`` (DEMO9) is one departure row (kind 2, ``ID`` the runway)
after the departure airport's: the runway threshold slot, then a ``CA``
slot on the runway's magnetic bearing, ``+<alt_ft>``, placed on that course
``ca_point_nm`` from the threshold as a procedure's ``CA`` is. It is not a
published procedure, so no slot carries ``0x20``. The en-route slot after
it is a ``DF``: ARINC 424 does not follow a ``CA`` with a ``TF``, and the
engine flies a ``DF`` from wherever the climb ended.
"""

from fixgw.sim import refnav

FLAG_FLYOVER = 0x01
FLAG_IAF = 0x02
FLAG_FAF = 0x04
FLAG_MAP = 0x08
FLAG_MAHP = 0x10
FLAG_FROM_PROCEDURE = 0x20

TYPE_BY_KIND = {"airport": 1, "vor": 2, "waypoint": 4, "runway": 4}

SEGKIND_WAYPOINT = 0
SEGKIND_AIRWAY = 1
SEGKIND_DEPARTURE = 2
SEGKIND_APPROACH = 4
SEGKIND_MISSED = 5


def _alt_field(desc, alt1, alt2):
    """The packed ``FPLfALT`` for an ARINC 424 altitude description (col 83)
    and its two altitudes, mapped as pyEfis's ``proc_load._alt_text`` maps
    them (PA7): the step-down and glide-slope codes keep the constraint on
    the fix, so ``V`` (a step-down fix) is ``+``, at or above. A code not
    listed is refused rather than guessed."""
    a1 = str(int(alt1)) if alt1 else ""
    a2 = str(int(alt2)) if alt2 else ""
    if desc in ("+", "H", "J", "V"):
        return "+" + a1 if a1 else ""
    if desc in ("-", "Y"):
        return "-" + a1 if a1 else ""
    if desc in ("", "@", "G", "I", "X"):
        return "@" + a1 if a1 else ""
    if desc == "B":
        if not (a1 and a2):
            return ""
        lo, hi = sorted((int(a1), int(a2)))
        return f"B{lo},{hi}"
    if desc == "C":
        return "+" + a2 if a2 else ""
    raise ValueError(f"altitude description {desc!r}: not encoded")


def procedure_slots(cifp, airport, approach, transition, magvar_deg, ca_point_nm=2.0, hold_speed_kt=None):
    """(slots, segments) for ``approach`` via ``transition``. Each slot is a
    dict of the 14 ``FPLf*`` fields; each segment a dict of the six
    ``FPLS<k>*`` fields. A time-coded hold is refused unless
    ``hold_speed_kt`` is given, and then converted at it, as pyEfis's
    ``proc_load`` converts it (90 kt there)."""
    raw = cifp.approach_legs(airport, approach)
    trans = [r for r in raw if r.route_type == "A" and r.transition == transition]
    final = [r for r in raw if r.route_type != "A"]
    slots = []
    kinds = []
    in_missed = False
    hold_fix = None
    for r in final:
        if r.path_term == "HM":
            hold_fix = r.fix
    for part, records in (("A", trans), ("F", final)):
        for r in records:
            if r.path_term == "IF" and slots and slots[-1]["ID"] == r.fix:
                continue
            if r.first_missed:
                in_missed = True
            slot = {"ID": r.fix, "LAT": 0.0, "LON": 0.0, "TYPE": 4, "PT": r.path_term,
                    "CRS": 0.0, "DST": 0.0, "ALT": _alt_field(r.alt_desc, r.alt1, r.alt2),
                    "SPD": int(r.speed or 0), "SGI": 0, "FLAGS": FLAG_FROM_PROCEDURE,
                    "CTRLAT": 0.0, "CTRLON": 0.0, "TURN": r.turn, "CRSVAR": ""}
            if r.fix:
                f = cifp.fix(r.fix, airport=airport if r.fix_section[0] == "P" else None,
                             section=r.fix_section if r.fix_section.strip() else None)
                slot["LAT"], slot["LON"], slot["TYPE"] = f.lat, f.lon, TYPE_BY_KIND[f.kind]
            if r.course_mag is not None:
                slot["CRS"] = r.course_mag
            if r.path_term == "CA":
                prev = next(s for s in reversed(slots) if s["ID"])
                true_course = refnav.wrap360(r.course_mag - magvar_deg)
                slot["LAT"], slot["LON"] = refnav.direct(prev["LAT"], prev["LON"], true_course, ca_point_nm)
            elif not r.fix and r.course_mag is not None and slots:
                # A heading leg (VA, VI, VM), placed as pyEfis places it:
                # on its course from the slot before it (MISSHDG1).
                prev = slots[-1]
                true_course = refnav.wrap360(r.course_mag - magvar_deg)
                slot["LAT"], slot["LON"] = refnav.direct(prev["LAT"], prev["LON"], true_course, ca_point_nm)
            if r.path_term == "HM":
                if r.dist_or_time.startswith("T"):
                    if hold_speed_kt is None:
                        raise ValueError("time-coded hold: leg length needs a speed, not encoded yet")
                    # pyEfis's hold.minutes_to_nm: the minutes at hold_speed_kt.
                    slot["DST"] = round(int(r.dist_or_time[1:]) / 10.0 * hold_speed_kt / 60.0, 2)
                else:
                    slot["DST"] = int(r.dist_or_time) / 10.0
            if r.flyover:
                slot["FLAGS"] |= FLAG_FLYOVER
            if r.is_iaf and part == "A":
                slot["FLAGS"] |= FLAG_IAF
            if r.is_faf:
                slot["FLAGS"] |= FLAG_FAF
            if r.is_map:
                slot["FLAGS"] |= FLAG_MAP
            if in_missed and r.fix and r.fix == hold_fix:
                slot["FLAGS"] |= FLAG_MAHP
            slots.append(slot)
            kinds.append(SEGKIND_MISSED if in_missed else SEGKIND_APPROACH)
    segments = []
    for kind in (SEGKIND_APPROACH, SEGKIND_MISSED):
        idx = [i for i, k in enumerate(kinds, start=1) if k == kind]
        if not idx:
            continue
        first, last = idx[0], idx[-1]
        rwy = approach[1:] if approach[0] == "R" else approach
        ident = f"RNAV{rwy}.{transition}" if kind == SEGKIND_APPROACH else f"RNAV{rwy}"
        # FPLX7: the coded ident, transition and runway, on the approach row
        # and its missed, as the pyEfis editor writes them ("R30", "GVO",
        # "RW30"; a suffixed "R28-Z" flies to "RW28").
        segments.append({"KIND": kind, "ID": ident, "ENT": slots[first - 1]["ID"],
                         "EXT": slots[last - 1]["ID"], "FIRST": first, "LAST": last,
                         "PID": approach, "TRN": transition or "", "RWY": "RW" + rwy.split("-")[0]})
        for i in idx:
            slots[i - 1]["SGI"] = len(segments)
    return slots, segments


def _fix_slot(f):
    return {"ID": f.ident, "LAT": f.lat, "LON": f.lon, "TYPE": TYPE_BY_KIND[f.kind], "PT": "TF",
            "CRS": 0.0, "DST": 0.0, "ALT": "", "SPD": 0, "SGI": 0, "FLAGS": 0,
            "CTRLAT": 0.0, "CTRLON": 0.0, "TURN": "", "CRSVAR": ""}


def climb_out_slots(cifp, profile, ca_point_nm=2.0):
    """The runway threshold and ``CA`` slots of a ``climb_out``."""
    climb = profile.climb_out
    rwy, bearing_mag, _ = cifp.runway(profile.departure, climb["runway"])
    threshold = _fix_slot(rwy)
    ca = _fix_slot(rwy)
    ca.update(ID="", PT="CA", CRS=bearing_mag, ALT=_alt_field("+", climb["alt_ft"], ""))
    ca["LAT"], ca["LON"] = refnav.direct(rwy.lat, rwy.lon, refnav.wrap360(bearing_mag - profile.magvar_deg),
                                         ca_point_nm)
    return [threshold, ca]


def route_slots(cifp, profile):
    """(slots, segments, route name, approach type) for a profile's whole
    route: the departure, the en-route items, then the procedure or the
    destination."""
    rows = []                     # (fix, airway or None)
    if profile.departure:
        rows.append((cifp.fix(profile.departure, section="PA"), None))
    climb_at = len(rows)
    rows += cifp.expand_route(profile.enroute)
    proc = profile.procedure
    if proc is None:
        rows.append((cifp.fix(profile.destination, section="PA"), None))
    slots, segments = [], []
    for r, (f, airway) in enumerate(rows):
        if r == climb_at and profile.climb_out:
            slots += climb_out_slots(cifp, profile)
            segments.append({"KIND": SEGKIND_DEPARTURE, "ID": profile.climb_out["runway"],
                             "ENT": slots[-2]["ID"], "EXT": slots[-1]["ID"],
                             "FIRST": len(slots) - 1, "LAST": len(slots)})
            slots[-2]["SGI"] = slots[-1]["SGI"] = len(segments)
        slots.append(_fix_slot(f))
        if r == climb_at and profile.climb_out:
            slots[-1]["PT"] = "DF"
        n = len(slots)
        if airway is not None and segments and segments[-1]["KIND"] == SEGKIND_AIRWAY \
                and segments[-1]["ID"] == airway and segments[-1]["LAST"] == n - 1:
            segments[-1].update(EXT=f.ident, LAST=n)
        else:
            segments.append({"KIND": SEGKIND_AIRWAY if airway else SEGKIND_WAYPOINT, "ID": airway or "",
                             "ENT": f.ident, "EXT": f.ident, "FIRST": n, "LAST": n})
        slots[-1]["SGI"] = len(segments)
    names = [profile.departure] if profile.departure else []
    names += [it["fix"] if it["kind"] == "waypoint" else it["id"] for it in profile.enroute]
    if proc is None:
        names.append(profile.destination)
        return slots, segments, " ".join(names)[:32], ""
    p_slots, p_segs = procedure_slots(cifp, proc["airport"], proc["approach"], proc["transition"],
                                      profile.magvar_deg)
    if slots and slots[-1]["ID"] == p_slots[0]["ID"]:
        raise ValueError(f"the en-route items end at {p_slots[0]['ID']}, where the procedure starts: "
                         "end them at the fix before it")
    off, k0 = len(slots), len(segments)
    for s in p_slots:
        s["SGI"] += k0
    for g in p_segs:
        g["FIRST"] += off
        g["LAST"] += off
    names.append(f"{proc['airport']} {proc['approach']} {proc['transition']}")
    return slots + p_slots, segments + p_segs, " ".join(names)[:32], "RNAV"


def route_block_writes(slots, segments, name, aprtype, cycle, seq):
    """The ordered (key, value) writes an editor makes: every slot and
    segment row, then the counts, the name and provenance, ``FPLSEQ``
    last (the commit)."""
    writes = []
    for i, slot in enumerate(slots, start=1):
        for field in ("ID", "LAT", "LON", "TYPE", "PT", "CRS", "DST", "ALT", "SPD", "SGI",
                      "FLAGS", "CTRLAT", "CTRLON", "TURN"):
            writes.append((f"FPL{i}{field}", slot[field]))
        # "" on every slot (CRSVAR2): a reused slot never keeps the variation
        # an earlier commit left on the bus. These courses are made true with
        # the profile's one variation, as the sim's MAGVAR is.
        writes.append((f"FPL{i}CRSVAR", slot.get("CRSVAR", "")))
    for k, seg in enumerate(segments, start=1):
        # PID/TRN/RWY on every row, "" where the row has none, so a row never
        # keeps the codes an earlier commit left on the bus (FPLX7).
        for field in ("KIND", "ID", "ENT", "EXT", "FIRST", "LAST", "PID", "TRN", "RWY"):
            writes.append((f"FPLS{k}{field}", seg.get(field, "")))
    writes += [("FPLSEGCNT", len(segments)), ("FPLCOUNT", len(slots)), ("FPLNAME", name),
               ("FPLAPRTYPE", aprtype), ("FPLDBCYC", cycle), ("FPLSEQ", seq)]
    return writes
