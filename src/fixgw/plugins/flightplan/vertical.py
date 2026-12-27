#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The flight plan engine's vertical half (VNAV2b, fix-gateway#663).
#
"""The approach service level and the vertical deviation: VNAV2b.

The keys are VNAV2a's, ratified by Bill on 2026-12-23
(``doc/vertical_guidance_keys.md``, roadmap 9.1 "Vertical guidance
outputs"): ``FPLAPRLVL``, ``FPLVMODE``, ``FPLVDEV``, ``FPLVDEVFS``,
``FPLVDEVV``, ``FPLVFLGC``, ``FPLGSI`` and ``FPLGSV``. This module builds the
two levels that need only the approach's coded vertical angle, LNAV/VNAV and
the advisory LNAV+V. LP and LPV, from the FAS block, are VNAV2c's.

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
#: The levels this build can offer with a vertical path (VNAV2b). VNAV2c
#: adds LP+V and LPV.
VERTICAL_LEVELS = (LEVEL_LNAV_VNAV, LEVEL_LNAV_PLUS_V)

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
    alt_ft: the geometric MSL altitude the path is measured against (TALT),
    or None while it is old, bad or failed."""

    vpl: str = VPL_NEVER
    vpl_ft: float = None
    alt_ft: float = None


def full_scale_ft(dist_ft, angle_deg):
    """FPLVDEVFS on the glidepath: angular about the GPIP, clamped. dist_ft:
    the horizontal distance to the GPIP."""
    angular = max(0.0, dist_ft) * math.tan(math.radians(FS_ANGLE_FRACTION * angle_deg))
    return min(FS_OUTER_FT, max(FS_INNER_FT, angular))


def path_alt_ft(path, dist_ft):
    """The path's MSL altitude dist_ft before the MAP, along the final
    course. Past the MAP it is the MAP's crossing altitude."""
    return path.map_alt_ft + max(0.0, dist_ft) * math.tan(math.radians(path.angle_deg))


class Vertical:
    """The level, its latch, and the deviation the engine publishes.

    levels: the vertical levels the installation allows (its cap, CAP-213
    section 4 item 5). An empty tuple is lateral only."""

    def __init__(self, levels=VERTICAL_LEVELS):
        self.levels = tuple(lv for lv in levels if lv in VERTICAL_LEVELS)
        self.path = None
        self.held = None      # the level latched at activation, or None

    # -- the approach -----------------------------------------------------
    def set_path(self, path, keep_held=False):
        """A newly loaded or restored approach's path, or None. A different
        approach releases the held level, unless restoring (keep_held): a
        restart mid-approach keeps the level it was flying."""
        if path != self.path and not keep_held:
            self.held = None
        self.path = path

    def offer(self, aprtype, integ, fix_ok, inputs):
        """The best level available now: what is offered while armed, and
        latched at activation. A source with no vertical integrity data
        gets the lateral level only (VNAV2b scope)."""
        lateral = LEVEL_NONE
        if (aprtype or "").strip().upper() in ("RNAV", "GPS") or (self.path is not None and self.path.lnav):
            lateral = LEVEL_LNAV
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
    def update(self, armed, active, on_final, aprtype, integ, fix_ok, dist_to_map_nm, inputs, failed=False):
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
        none to measure."""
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
        if level not in VERTICAL_LEVELS:
            return out
        out["vmode"] = VMODE_GP

        path = self.path
        geometry = path is not None and dist_to_map_nm is not None
        if geometry:
            dist_ft = dist_to_map_nm * FT_PER_NM
            out["vdevfs"] = full_scale_ft(max(0.0, dist_ft) + gpip_beyond_map_ft(path), path.angle_deg)
            if inputs.alt_ft is not None:
                out["vdev"] = inputs.alt_ft - path_alt_ft(path, dist_ft)

        cause = self._flag_cause(level, integ, fix_ok, inputs, geometry)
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
    def _flag_cause(level, integ, fix_ok, inputs, geometry):
        if fix_ok is False:
            return FLAG_NO_3D_FIX
        if not integ:
            return FLAG_LATERAL_INTEGRITY
        if level == LEVEL_LNAV_VNAV:
            if inputs.vpl != VPL_OK:
                return FLAG_NO_VPL
            if inputs.vpl_ft > VAL_LNAV_VNAV_FT:
                return FLAG_VPL_OVER_VAL
        if inputs.alt_ft is None:
            return FLAG_ALTITUDE_LOST
        if not geometry:
            return FLAG_OTHER
        return FLAG_NONE
