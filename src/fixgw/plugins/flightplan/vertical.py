#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The flight plan engine's vertical half (VNAV2b, fix-gateway#663; VNAV2c,
#  fix-gateway#664).
#
"""The approach service level and the vertical deviation: VNAV2b and VNAV2c.

The keys are VNAV2a's, ratified by Bill on 2026-12-23
(``doc/vertical_guidance_keys.md``, roadmap 9.1 "Vertical guidance
outputs"): ``FPLAPRLVL``, ``FPLVMODE``, ``FPLVDEV``, ``FPLVDEVFS``,
``FPLVDEVV``, ``FPLVFLGC``, ``FPLGSI`` and ``FPLGSV``. VNAV2b built the two
levels that need only the approach's coded vertical angle, LNAV/VNAV and the
advisory LNAV+V. VNAV2c adds LP and LPV, flown from the approach's FAS data
block (:class:`FasPath`): offered only while the horizontal protection level
is inside the block's HAL and, for LPV, the vertical one inside its VAL.
LPV's deviation is measured from the block's glidepath in 3-D, against the
height above the WGS-84 ellipsoid, because the block's LTP height is
ellipsoidal (VNAV2a section 8).

Hold and flag (Bill, 2026-12-15, AER-7987; AIM 1-1-18.d.2 and its NOTE):
while the approach is armed the engine offers the best level available now.
At activation that level is latched, and it is held until the approach ends.
Integrity lost after that raises a flag cause and clears the deviation's
validity. The level never drops to LNAV and never steps up on its own.

Pure Python, like the engine: the plugin reads the procedures pack
(:mod:`fixgw.plugins.flightplan.procedures_pack`) and the input keys.
"""

import math
from dataclasses import dataclass

LEVEL_NONE = ""
LEVEL_LNAV = "LNAV"
LEVEL_LNAV_PLUS_V = "LNAV+V"
LEVEL_LNAV_VNAV = "LNAV/VNAV"
LEVEL_LP = "LP"
LEVEL_LPV = "LPV"
#: The levels above LNAV this build can offer, best first: what the
#: installation's cap (vertical_levels) chooses from. LP+V is not built.
LEVELS = (LEVEL_LPV, LEVEL_LP, LEVEL_LNAV_VNAV, LEVEL_LNAV_PLUS_V)
#: The levels with a glidepath (FPLVMODE GP).
GP_LEVELS = (LEVEL_LPV, LEVEL_LNAV_VNAV, LEVEL_LNAV_PLUS_V)
#: The levels flown from the FAS data block.
FAS_LEVELS = (LEVEL_LPV, LEVEL_LP)

VMODE_NONE = ""
VMODE_GP = "GP"

# FPLVFLGC (VNAV2a section 5): the first that holds wins.
FLAG_NONE = 0
FLAG_NO_3D_FIX = 1
FLAG_LATERAL_INTEGRITY = 2
FLAG_NO_VPL = 3
FLAG_VPL_OVER_VAL = 4
FLAG_ALTITUDE_LOST = 5
FLAG_OTHER = 6

FT_PER_NM = 6076.12
FT_PER_M = 1.0 / 0.3048
M_PER_NM = 1852.0
#: The vertical alert limit of LNAV/VNAV on GPS/SBAS: 50 m (AIM 2026-07-09
#: 1-1-18.d.1; AC 20-138D Change 2, PDF p. 98).
VAL_LNAV_VNAV_FT = 50.0 * FT_PER_M
#: Full scale on the glidepath (VNAV2a section 4): +-0.25 x GPA about the
#: GPIP (RTCA DO-229D 2.2.4.4.4, as EASA CM-AS-002 Issue 02 para 6.3 quotes
#: it), clamped 150 m outer and 45 m inner for the levels VNAV2b builds
#: (Garmin's pilot's guide, accepted by Bill as an assumption, 2026-12-23).
FS_ANGLE_FRACTION = 0.25
FS_OUTER_FT = 150.0 * FT_PER_M
FS_INNER_FT = 45.0 * FT_PER_M
#: LPV's inner clamp, 15 m (VNAV2a section 4, the same assumption).
FS_INNER_LPV_FT = 15.0 * FT_PER_M

# WGS-84, for the FAS block's 3-D glidepath.
_WGS84_A = 6378137.0
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = _WGS84_F * (2.0 - _WGS84_F)

#: VPL states, as the plugin reads GPS_PROTECTION_VERT.
VPL_NEVER = "never"       # never written this process: no vertical integrity data
VPL_INVALID = "invalid"   # bad, failed or old
VPL_OK = "ok"


@dataclass(frozen=True)
class CodedPath:
    """The loaded approach's final vertical path, from the procedures pack.

    angle_deg: the coded vertical angle, positive (3.00 for a coded -3.00).
    map_id: the MAP, a runway threshold. map_alt_ft: the MSL
    altitude coded at it, the threshold plus the threshold crossing height,
    which the path passes through. lnav_vnav/lnav: whether the approach
    authorizes those levels (its SBAS level-of-service record). tch_ft:
    the threshold crossing height, which places the GPIP, or None when the
    pack gives none (a pack from before AER-9164, or a TCH it codes that is
    not plausible)."""

    angle_deg: float
    map_id: str
    map_alt_ft: float
    lnav_vnav: bool
    lnav: bool
    tch_ft: float = None


@dataclass(frozen=True)
class FasPath:
    """The loaded approach's FAS data block, from the procedures pack, once
    its CRC has re-computed (fas.crc_ok).

    level: LPV or LP, the block's approach type. ltp_*/fpap_*: the Landing
    Threshold Point and the Flight Path Alignment Point, WGS-84 degrees;
    ltp_height_m above the ellipsoid. angle_deg: the glidepath angle.
    tch_ft: the threshold crossing height. hal_m/val_m: the alert limits
    (val_m 0 on an LP block). ref_path_ident: the block's name ("W28A"),
    which the pilot checks against the chart."""

    level: str
    runway: str
    ref_path_ident: str
    ltp_lat: float
    ltp_lon: float
    ltp_height_m: float
    fpap_lat: float
    fpap_lon: float
    angle_deg: float
    tch_ft: float
    hal_m: float
    val_m: float

    @property
    def hal_ft(self):
        return self.hal_m * FT_PER_M

    @property
    def val_ft(self):
        return self.val_m * FT_PER_M


def _ecef(lat_deg, lon_deg, h_m):
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    s = math.sin(lat)
    n = _WGS84_A / math.sqrt(1.0 - _WGS84_E2 * s * s)
    return ((n + h_m) * math.cos(lat) * math.cos(lon), (n + h_m) * math.cos(lat) * math.sin(lon),
            (n * (1.0 - _WGS84_E2) + h_m) * s)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def fas_geometry(fas, lat_deg, lon_deg, h_ft):
    """(dist_ft, vdev_ft) of an aircraft against the FAS block's glidepath.

    The glidepath is DO-229's straight line in space: from the GPIP, in the
    LTP's local level plane TCH / tan(GPA) beyond the LTP toward the FPAP,
    rising at the GPA in the vertical plane of the final approach course
    (LTP to FPAP, the FPAP taken at the LTP's height). dist_ft is the
    aircraft's horizontal distance to the GPIP along that course, positive
    before it; vdev_ft its height above the glidepath at that distance,
    positive above, in the LTP's vertical. h_ft: height above the WGS-84
    ellipsoid. Being a line in space, the path lies above the flat
    "threshold + d tan(GPA)" by x^2 / 2R, x the distance from the LTP:
    13 ft at 4 nm before the GPIP."""
    ltp = _ecef(fas.ltp_lat, fas.ltp_lon, fas.ltp_height_m)
    lat, lon = math.radians(fas.ltp_lat), math.radians(fas.ltp_lon)
    up = (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))
    to_fpap = _sub(_ecef(fas.fpap_lat, fas.fpap_lon, fas.ltp_height_m), ltp)
    k = _dot(to_fpap, up)
    course = (to_fpap[0] - k * up[0], to_fpap[1] - k * up[1], to_fpap[2] - k * up[2])
    norm = math.sqrt(_dot(course, course))
    course = (course[0] / norm, course[1] / norm, course[2] / norm)
    tan_gpa = math.tan(math.radians(fas.angle_deg))
    beyond_m = fas.tch_ft / FT_PER_M / tan_gpa
    gpip = (ltp[0] + beyond_m * course[0], ltp[1] + beyond_m * course[1], ltp[2] + beyond_m * course[2])
    r = _sub(_ecef(lat_deg, lon_deg, h_ft / FT_PER_M), gpip)
    dist_m = -_dot(r, course)
    vdev_m = _dot(r, up) - max(0.0, dist_m) * tan_gpa
    return dist_m * FT_PER_M, vdev_m * FT_PER_M


def gpip_beyond_map_ft(path):
    """How far the GPIP lies beyond the MAP, the threshold: TCH / tan(GPA).
    0.0 without a TCH, which measures the full scale to the threshold."""
    if path.tch_ft is None:
        return 0.0
    return path.tch_ft / math.tan(math.radians(path.angle_deg))


@dataclass(frozen=True)
class Inputs:
    """One cycle's vertical inputs, read by the plugin.

    vpl_ft: GPS_PROTECTION_VERT in ft while vpl is VPL_OK, else None.
    alt_ft: the geometric MSL altitude the coded path is measured against
    (TALT), or None while it is old, bad or failed. hpl_ft: the horizontal
    protection level (GPS_PROTECTION_HORIZ) in ft while it is live and
    valid, else None; an accuracy stand-in is never one. ell_alt_ft: the
    height above the ellipsoid the FAS glidepath is measured against
    (GPS_ELLIPSOID_ALT), or None while it is old, bad, failed or never
    written."""

    vpl: str = VPL_NEVER
    vpl_ft: float = None
    alt_ft: float = None
    hpl_ft: float = None
    ell_alt_ft: float = None


def full_scale_ft(dist_ft, angle_deg, inner_ft=FS_INNER_FT):
    """FPLVDEVFS on the glidepath: angular about the GPIP, clamped. dist_ft:
    the horizontal distance to the GPIP. inner_ft: the level's inner clamp."""
    angular = max(0.0, dist_ft) * math.tan(math.radians(FS_ANGLE_FRACTION * angle_deg))
    return min(FS_OUTER_FT, max(inner_ft, angular))


def path_alt_ft(path, dist_ft):
    """The path's MSL altitude dist_ft before the MAP, along the final
    course. Past the MAP it is the MAP's crossing altitude."""
    return path.map_alt_ft + max(0.0, dist_ft) * math.tan(math.radians(path.angle_deg))


class Vertical:
    """The level, its latch, and the deviation the engine publishes.

    levels: the levels above LNAV the installation allows (its cap,
    CAP-213 section 4 item 5). An empty tuple is lateral only."""

    def __init__(self, levels=LEVELS):
        self.levels = tuple(lv for lv in levels if lv in LEVELS)
        self.path = None
        self.fas = None
        self.held = None      # the level latched at activation, or None

    # -- the approach -----------------------------------------------------
    def set_path(self, path, keep_held=False, fas=None):
        """A newly loaded or restored approach's coded path and FAS block,
        each or both None. A different approach releases the held level,
        unless restoring (keep_held): a restart mid-approach keeps the level
        it was flying."""
        if (path != self.path or fas != self.fas) and not keep_held:
            self.held = None
        self.path = path
        self.fas = fas

    def lateral_hal_nm(self):
        """The HAL of a held LP or LPV level, in nm: the FAS block's, which
        then replaces the LNAV HAL in the engine's integrity gate (VNAV2a
        section 3). None for every other level."""
        if self.held in FAS_LEVELS and self.fas is not None:
            return self.fas.hal_m / M_PER_NM
        return None

    def offer(self, aprtype, integ, fix_ok, inputs):
        """The best level available now: what is offered while armed, and
        latched at activation. A source with no vertical integrity data
        gets the lateral level only (VNAV2b scope). LP and LPV need a
        protection level inside the FAS block's alert limits; LP is the
        level of an LP block, never a step down from LPV (AIM 5-4-5.m)."""
        lateral = LEVEL_NONE
        if (aprtype or "").strip().upper() in ("RNAV", "GPS") or (self.path is not None and self.path.lnav):
            lateral = LEVEL_LNAV
        fas = self.fas
        if (fas is not None and fas.level in self.levels and fix_ok is not False and integ
                and inputs.hpl_ft is not None and inputs.hpl_ft <= fas.hal_ft):
            if fas.level == LEVEL_LP:
                return LEVEL_LP
            if inputs.vpl == VPL_OK and inputs.vpl_ft <= fas.val_ft and inputs.ell_alt_ft is not None:
                return LEVEL_LPV
        path = self.path
        if path is None or not path.lnav or fix_ok is False or not integ or inputs.alt_ft is None:
            return lateral
        if inputs.vpl != VPL_OK:
            return lateral
        if LEVEL_LNAV_VNAV in self.levels and path.lnav_vnav and inputs.vpl_ft <= VAL_LNAV_VNAV_FT:
            return LEVEL_LNAV_VNAV
        # Advisory vertical guidance on the LNAV line (AC 20-138D Change 2,
        # para 4-3c): the coded path, without an approved level's alert limit.
        if LEVEL_LNAV_PLUS_V in self.levels:
            return LEVEL_LNAV_PLUS_V
        return lateral

    # -- one cycle --------------------------------------------------------
    def update(self, armed, active, on_final, aprtype, integ, fix_ok, dist_to_map_nm, inputs, failed=False,
               position=None):
        """The eight outputs for this cycle, as a dict.

        armed/active: FPLAPR as the engine set it this cycle is 1 or 2
        (neither: no approach, or the missed approach). on_final: the active leg is between the FAF and
        the MAP. A level is latched on the first active cycle. It is held
        while the approach stays active, and through a lateral integrity
        loss on the final segment, which drops FPLAPR back to armed (FP2).
        It is released at the missed approach, when no approach is armed,
        and when the approach is armed for any other reason (the pilot
        re-arms it). failed: guidance failed this cycle (no position or no
        3-D fix), which neither latches nor releases a level.
        dist_to_map_nm: along the plan to the MAP, or None when there is
        none to measure. position: the aircraft's (lat, lon), or None, for
        LPV's FAS glidepath."""
        if not failed:
            if not (active or (armed and not integ and on_final)):
                self.held = None
            elif active and self.held is None:
                self.held = self.offer(aprtype, integ, fix_ok, inputs)

        if not (armed or active):
            level = LEVEL_NONE
        elif self.held is not None:
            level = self.held
        else:
            level = self.offer(aprtype, integ, fix_ok, inputs)

        out = {"level": level, "vmode": VMODE_NONE, "vdev": 0.0, "vdevfs": 0.0, "vdevv": 0.0,
               "vflgc": FLAG_NONE, "gsi": 0.0, "gsv": 0.0}
        if level not in GP_LEVELS:
            return out
        out["vmode"] = VMODE_GP

        if level == LEVEL_LPV:
            # Measured in 3-D from the aircraft's own position, so it needs
            # no plan distance. With no height there is no deviation (cause 5).
            fas = self.fas
            geometry = fas is not None and position is not None
            if geometry and inputs.ell_alt_ft is not None:
                dist_ft, out["vdev"] = fas_geometry(fas, position[0], position[1], inputs.ell_alt_ft)
                out["vdevfs"] = full_scale_ft(dist_ft, fas.angle_deg, FS_INNER_LPV_FT)
        else:
            path = self.path
            geometry = path is not None and dist_to_map_nm is not None
            if geometry:
                dist_ft = dist_to_map_nm * FT_PER_NM
                out["vdevfs"] = full_scale_ft(max(0.0, dist_ft) + gpip_beyond_map_ft(path), path.angle_deg)
                if inputs.alt_ft is not None:
                    out["vdev"] = inputs.alt_ft - path_alt_ft(path, dist_ft)

        cause = self._flag_cause(level, integ, fix_ok, inputs, geometry, self.fas)
        # Before activation nothing is flagged: a level that falls short is
        # simply not offered (VNAV2a section 5). An offered level can still
        # have no deviation to show, on a cycle without geometry.
        out["vflgc"] = cause if self.held is not None else FLAG_NONE
        out["vdevv"] = 1.0 if cause == FLAG_NONE else 0.0
        if out["vdevfs"] > 0.0:
            out["gsi"] = max(-1.0, min(1.0, -out["vdev"] / out["vdevfs"]))
        out["gsv"] = out["vdevv"]
        return out

    @staticmethod
    def _flag_cause(level, integ, fix_ok, inputs, geometry, fas):
        if fix_ok is False:
            return FLAG_NO_3D_FIX
        if not integ:
            return FLAG_LATERAL_INTEGRITY
        if level == LEVEL_LPV and fas is None:
            return FLAG_OTHER     # held through a restart onto a pack without its block
        if level in (LEVEL_LNAV_VNAV, LEVEL_LPV):
            if inputs.vpl != VPL_OK:
                return FLAG_NO_VPL
            val_ft = fas.val_ft if level == LEVEL_LPV and fas is not None else VAL_LNAV_VNAV_FT
            if inputs.vpl_ft > val_ft:
                return FLAG_VPL_OVER_VAL
        if (inputs.ell_alt_ft if level == LEVEL_LPV else inputs.alt_ft) is None:
            return FLAG_ALTITUDE_LOST
        if not geometry:
            return FLAG_OTHER
        return FLAG_NONE
