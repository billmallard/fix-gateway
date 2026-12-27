#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The loaded approach's coded vertical path, from the procedures pack
#  (VNAV2b, fix-gateway#663).
#
"""Find the loaded approach in makerplane-data's procedures pack and read
its coded vertical path: the vertical angle on the leg into the MAP, the
altitude coded at the MAP, and the levels of service it authorizes.

CAP-213 section 6: the engine reads the pack itself, beside the legs the
editor commits, and pyEfis derives nothing. The route on the bus has no
airport, so the approach is found by what the bus does carry: the approach
segment's coded ident (``FPLSfPID``), the plan's AIRAC cycle
(``FPLDBCYC``), and the MAP slot's ident and position. The legs from the
FAF to the MAP must then match the slots one for one. Anything that does
not match exactly gives no path, and the approach is flown laterally, as
it was before VNAV2b. A path is never guessed.

The pack columns (makerplane-data, AER-9154): ``legs.vertical_angle_deg``
(ARINC 424 5.70, as coded, negative descending) and the
``service_levels(proc_id, level, authorized)`` table from the approach's
SBAS level-of-service continuation. A pack without them is an older pack:
no path. ``legs.threshold_elev_ft`` (ARINC 424 5.68, AER-9164) on the runway
leg gives the threshold crossing height, the MAP's coded altitude less the
elevation, which places the GPIP. A pack without it, a NULL, or a TCH that
is not plausible gives the path with no TCH: the full scale is then
measured to the threshold, as before AER-9165.
"""

import os
import sqlite3

from fixgw import geo
from fixgw.plugins.flightplan.engine import FLAG_FAF, FLAG_MAP, SEGKIND_APPROACH
from fixgw.plugins.flightplan.vertical import CodedPath

#: Where the device's updater installs the procedures pack, under its data
#: root (makerplane-data docs/wiki/Navigation-Data-Currency.md).
PROCEDURES_PACK = os.path.join("procedures", "current", "procedures.sqlite")
#: How far the pack's MAP may sit from the MAP slot: the editor copies the
#: pack's coordinates, so anything more is a different fix.
MAP_MATCH_NM = 0.05
#: A coded vertical angle outside this is not a final approach path.
ANGLE_MIN_DEG = 1.0
ANGLE_MAX_DEG = 8.0
#: The TCHs a procedure designer may publish, ft: at least a 10 ft wheel
#: crossing height (the least, over a displaced threshold), at most a 50 ft
#: one over height group 4's 25 ft glidepath-to-wheel height (Order
#: 8260.58D para 1-3-1.f(2)(b) and table 1-3-1). Outside them the coded
#: altitude or elevation is in error (CIFP 2613 has 0 ft at PFTO RNV-A and
#: 473 to 611 ft at three others, makerplane-data docs/threshold_elevation.md).
TCH_MIN_FT = 10.0
TCH_MAX_FT = 75.0

NO_APPROACH = "no coded approach"
NO_PACK = "no procedures pack"
OLD_PACK = "pack has no vertical angles"
NOT_RUNWAY_MAP = "MAP is not a runway"
NOT_FOUND = "approach not in pack"
AMBIGUOUS = "approach found twice"
LEGS_DIFFER = "legs differ from the pack"
NO_ANGLE = "no coded vertical angle"
NO_MAP_ALT = "no altitude at the MAP"


def final_slots(route, segments):
    """(approach segment, faf slot, map slot), 1-based, or None: the first
    approach segment with a coded ident, and its FAF and MAP slots."""
    for seg in segments:
        if seg.kind != SEGKIND_APPROACH or not getattr(seg, "pid", ""):
            continue
        faf = map_ = None
        for k in range(seg.first, seg.last + 1):
            flags = route[k - 1].flags
            if flags & FLAG_FAF and faf is None:
                faf = k
            if flags & FLAG_MAP and map_ is None:
                map_ = k
        if faf is not None and map_ is not None and faf < map_:
            return seg, faf, map_
        return None
    return None


def _columns(con, table):
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def coded_path(pack_file, route, segments, dbcyc):
    """(CodedPath, None) for the loaded approach, or (None, reason)."""
    found = final_slots(route, segments)
    if found is None:
        return None, NO_APPROACH
    seg, faf, map_ = found
    map_wp = route[map_ - 1]
    if not map_wp.id.upper().startswith("RW"):
        # The coded altitude at a runway MAP is the threshold crossing
        # height, which the path passes through. Anywhere else it is not.
        return None, NOT_RUNWAY_MAP
    if not pack_file or not os.path.exists(pack_file):
        return None, NO_PACK
    try:
        con = sqlite3.connect(f"file:{pack_file}?mode=ro", uri=True)
    except sqlite3.Error:
        return None, NO_PACK
    try:
        return _lookup(con, route, seg, faf, map_, dbcyc)
    except sqlite3.Error:
        return None, NO_PACK
    finally:
        con.close()


def _lookup(con, route, seg, faf, map_, dbcyc):
    if "vertical_angle_deg" not in _columns(con, "legs") or not _columns(con, "service_levels"):
        return None, OLD_PACK
    map_wp = route[map_ - 1]
    want = [route[k - 1].id for k in range(faf, map_ + 1)]
    elev_col = "threshold_elev_ft" if "threshold_elev_ft" in _columns(con, "legs") else "NULL"
    matches = []
    rows = con.execute(
        "SELECT p.id, t.id FROM procedures p JOIN transitions t ON t.proc_id = p.id "
        "WHERE p.kind = 'approach' AND p.ident = ? AND p.cycle = ?", (seg.pid, dbcyc))
    for proc_id, trans_id in rows.fetchall():
        legs = con.execute(
            f"SELECT fix_id, fix_lat, fix_lon, alt_desc, alt1_ft, vertical_angle_deg, {elev_col} FROM legs "
            "WHERE transition_id = ? ORDER BY seq", (trans_id,)).fetchall()
        for i, leg in enumerate(legs):
            if (leg[0] or "") != map_wp.id or leg[1] is None or leg[2] is None:
                continue
            if geo.distance_nm(leg[1], leg[2], map_wp.lat, map_wp.lon) <= MAP_MATCH_NM:
                matches.append((proc_id, legs, i))
    if not matches:
        return None, NOT_FOUND
    if len(matches) > 1:
        return None, AMBIGUOUS
    proc_id, legs, i = matches[0]
    first = i - (len(want) - 1)
    if first < 0 or [(leg[0] or "") for leg in legs[first:i + 1]] != want:
        return None, LEGS_DIFFER
    alt_desc, alt_ft, angle, elev_ft = legs[i][3:]
    # makerplane-data stores a coded " 000" (866 legs in 2613, nearly all
    # MAP legs) as 0.0: no descent path, as a blank is.
    if angle is None or not ANGLE_MIN_DEG <= -angle <= ANGLE_MAX_DEG:
        return None, NO_ANGLE
    if alt_ft is None or (alt_desc or "@").strip() not in ("", "@"):
        return None, NO_MAP_ALT
    tch_ft = None
    if elev_ft is not None and TCH_MIN_FT <= alt_ft - elev_ft <= TCH_MAX_FT:
        tch_ft = float(alt_ft - elev_ft)
    authorized = {level for level, ok in con.execute(
        "SELECT level, authorized FROM service_levels WHERE proc_id = ?", (proc_id,)) if ok}
    return CodedPath(
        angle_deg=-float(angle), map_id=map_wp.id, map_alt_ft=float(alt_ft),
        lnav_vnav="LNAV/VNAV" in authorized, lnav="LNAV" in authorized, tch_ft=tch_ft,
    ), None
