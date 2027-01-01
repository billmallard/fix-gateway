#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The loaded approach's coded vertical path and FAS data block, from the
#  procedures pack (VNAV2b, fix-gateway#663; VNAV2c, fix-gateway#664).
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

VNAV2c: the same approach's FAS data block, from the pack's ``fas_blocks``
table (makerplane-data AER-5623, ``docs/fas_blocks.md``), for LP and LPV. It
is taken only when exactly one block belongs to the approach, it is for
the MAP slot's runway with its LTP at the MAP, the approach's level of
service authorizes the block's level, and its CRC re-computes from the
columns the engine flies (:mod:`fixgw.plugins.flightplan.fas`). A block
that fails its CRC is refused and named, never flown. The FAS block does
not need the coded path, nor the coded path the block: each fails alone.
"""

import os
import sqlite3
from dataclasses import dataclass

from fixgw import geo
from fixgw.plugins.flightplan import fas as fas_crc
from fixgw.plugins.flightplan.engine import FLAG_FAF, FLAG_MAP, SEGKIND_APPROACH
from fixgw.plugins.flightplan.vertical import FAS_LEVELS, CodedPath, FasPath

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
# VNAV2c: why the approach has no FAS block to fly.
NO_FAS = "no FAS block"
FAS_TWICE = "two FAS blocks"
FAS_NOT_AT_MAP = "FAS block is not at the MAP"
FAS_NOT_AUTHORIZED = "FAS level not authorized"
FAS_UNSUPPORTED = "FAS block not straight-in LP or LPV"
FAS_BAD_CRC = "FAS block fails its CRC"


@dataclass(frozen=True)
class Found:
    """The pack lookup: the coded path or the reason there is none, and the
    FAS block or the reason there is none."""

    path: CodedPath = None
    reason: str = None
    fas: FasPath = None
    fas_reason: str = None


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
    found = look_up(pack_file, route, segments, dbcyc)
    return found.path, found.reason


def look_up(pack_file, route, segments, dbcyc):
    """The loaded approach's coded path and FAS block, a Found."""
    found = final_slots(route, segments)
    if found is None:
        return Found(reason=NO_APPROACH, fas_reason=NO_APPROACH)
    seg, faf, map_ = found
    map_wp = route[map_ - 1]
    if not map_wp.id.upper().startswith("RW"):
        # The coded altitude at a runway MAP is the threshold crossing
        # height, which the path passes through. Anywhere else it is not.
        # A FAS block's LTP is a runway threshold too.
        return Found(reason=NOT_RUNWAY_MAP, fas_reason=NOT_RUNWAY_MAP)
    if not pack_file or not os.path.exists(pack_file):
        return Found(reason=NO_PACK, fas_reason=NO_PACK)
    try:
        con = sqlite3.connect(f"file:{pack_file}?mode=ro", uri=True)
    except sqlite3.Error:
        return Found(reason=NO_PACK, fas_reason=NO_PACK)
    try:
        return _lookup(con, route, seg, faf, map_, dbcyc)
    except sqlite3.Error:
        return Found(reason=NO_PACK, fas_reason=NO_PACK)
    finally:
        con.close()


def _lookup(con, route, seg, faf, map_, dbcyc):
    if "vertical_angle_deg" not in _columns(con, "legs") or not _columns(con, "service_levels"):
        return Found(reason=OLD_PACK, fas_reason=OLD_PACK)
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
        return Found(reason=NOT_FOUND, fas_reason=NOT_FOUND)
    if len(matches) > 1:
        return Found(reason=AMBIGUOUS, fas_reason=AMBIGUOUS)
    proc_id, legs, i = matches[0]
    first = i - (len(want) - 1)
    if first < 0 or [(leg[0] or "") for leg in legs[first:i + 1]] != want:
        return Found(reason=LEGS_DIFFER, fas_reason=LEGS_DIFFER)
    authorized = {level for level, ok in con.execute(
        "SELECT level, authorized FROM service_levels WHERE proc_id = ?", (proc_id,)) if ok}
    path, reason = _coded(legs[i], map_wp, authorized)
    fas, fas_reason = _fas(con, proc_id, map_wp, authorized)
    return Found(path=path, reason=reason, fas=fas, fas_reason=fas_reason)


def _coded(map_leg, map_wp, authorized):
    alt_desc, alt_ft, angle, elev_ft = map_leg[3:]
    # makerplane-data stores a coded " 000" (866 legs in 2613, nearly all
    # MAP legs) as 0.0: no descent path, as a blank is.
    if angle is None or not ANGLE_MIN_DEG <= -angle <= ANGLE_MAX_DEG:
        return None, NO_ANGLE
    if alt_ft is None or (alt_desc or "@").strip() not in ("", "@"):
        return None, NO_MAP_ALT
    tch_ft = None
    if elev_ft is not None and TCH_MIN_FT <= alt_ft - elev_ft <= TCH_MAX_FT:
        tch_ft = float(alt_ft - elev_ft)
    return CodedPath(
        angle_deg=-float(angle), map_id=map_wp.id, map_alt_ft=float(alt_ft),
        lnav_vnav="LNAV/VNAV" in authorized, lnav="LNAV" in authorized, tch_ft=tch_ft,
    ), None


def _fas(con, proc_id, map_wp, authorized):
    """(FasPath, None) for the approach's FAS block, or (None, reason)."""
    if not _columns(con, "fas_blocks"):
        return None, NO_FAS
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute("SELECT * FROM fas_blocks WHERE proc_id = ?", (proc_id,)).fetchall()
    finally:
        con.row_factory = None
    if not rows:
        return None, NO_FAS
    if len(rows) > 1:
        return None, FAS_TWICE
    row = rows[0]
    if (row["runway"] or "") != map_wp.id or row["ltp_lat"] is None or row["ltp_lon"] is None or \
            geo.distance_nm(row["ltp_lat"], row["ltp_lon"], map_wp.lat, map_wp.lon) > MAP_MATCH_NM:
        return None, FAS_NOT_AT_MAP
    level = (row["approach_type"] or "").strip()
    if not fas_supported(row):
        return None, FAS_UNSUPPORTED
    if level not in authorized:
        return None, FAS_NOT_AUTHORIZED
    if not fas_crc.crc_ok(row):
        return None, FAS_BAD_CRC
    return fas_path(row), None


def fas_supported(row):
    """A straight-in LP or LPV block with alert limits the engine can fly:
    a HAL, and on LPV a VAL and a glidepath angle in range. An LP block
    flies no glidepath, and 177 of cycle 2613's 719 code its angle and TCH
    as 0."""
    level = (row["approach_type"] or "").strip()
    if level not in FAS_LEVELS or row["operation_type"] != 0 or row["tch_units"] not in ("F", "M"):
        return False
    if not (row["hal_m"] or 0.0) > 0.0:
        return False
    if level == "LPV":
        return (row["val_m"] or 0.0) > 0.0 and ANGLE_MIN_DEG <= (row["glidepath_angle_deg"] or 0.0) <= ANGLE_MAX_DEG
    return True


def fas_path(row):
    """The FasPath of a fas_blocks row (a mapping of its columns)."""
    tch_ft = row["tch"] if row["tch_units"] == "F" else row["tch"] / 0.3048
    return FasPath(
        level=row["approach_type"].strip(), runway=row["runway"], ref_path_ident=row["ref_path_ident"] or "",
        ltp_lat=row["ltp_lat"], ltp_lon=row["ltp_lon"], ltp_height_m=row["ltp_ellipsoid_height_m"],
        fpap_lat=row["fpap_lat"], fpap_lon=row["fpap_lon"], angle_deg=row["glidepath_angle_deg"],
        tch_ft=float(tch_ft), hal_m=row["hal_m"], val_m=row["val_m"],
    )
