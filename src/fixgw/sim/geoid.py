#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The geoid under a simulator's position (VNAV4, fix-gateway#277).
#
"""A simulator's height above the WGS-84 ellipsoid, from its height above MSL.

A simulator flies over scenery built at MSL heights and reports MSL. A GPS
receiver also reports its height above the ellipsoid, and LPV is measured
against that: the FAS data block's threshold height is ellipsoidal (VNAV2c).
A sim source that reports the ellipsoid height as a receiver would needs the
geoid between the two, ``h = H + N``.

``N`` here is NGA's EGM96 geoid (public domain), on 30-minute nodes taken
unchanged from GeographicLib's 5-minute grid (``tools/make_geoid_grid.py``),
interpolated bilinearly. Against the full 5-minute grid, over 20,000 random
points: p99 0.41 m and at most 1.22 m in the contiguous US, p99 0.59 m and at
most 2.12 m worldwide. EGM96 is not the geoid the FAA's orthometric heights
use (NAVD 88's): at the KSSF RWY 28 threshold EGM96 gives -26.46 m and the FAS
block's heights -25.5 m, so a sim's glidepath there is about 3 ft off the
chart's. A
receiver's own geoid model is a similar approximation.

This is for simulator sources only. A real receiver reports its ellipsoid
height itself.
"""

import array
import math
import os
import sys
import zlib

GRID_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "egm96_30min.z")
STEP_DEG = 0.5
ROWS, COLS = 361, 720
FT_PER_M = 1.0 / 0.3048

_grid = None


def _load():
    global _grid
    if _grid is None:
        with open(GRID_FILE, "rb") as f:
            cells = array.array("h")
            cells.frombytes(zlib.decompress(f.read()))
        if sys.byteorder != "little":
            cells.byteswap()
        if len(cells) != ROWS * COLS:
            raise ValueError(f"{GRID_FILE}: {len(cells)} nodes, not {ROWS * COLS}")
        grid = array.array("d", bytes(8 * ROWS * COLS))
        for r in range(ROWS):
            total = 0
            for c in range(COLS):
                total += cells[r * COLS + c]
                grid[r * COLS + c] = total / 100.0
        _grid = grid
    return _grid


def separation_m(lat_deg, lon_deg):
    """EGM96 geoid height N above the WGS-84 ellipsoid at a position, metres
    (negative where the geoid lies below it)."""
    if not (math.isfinite(lat_deg) and math.isfinite(lon_deg)) or abs(lat_deg) > 90.0:
        raise ValueError(f"no geoid at ({lat_deg}, {lon_deg})")
    grid = _load()
    y = (90.0 - lat_deg) / STEP_DEG
    x = (lon_deg % 360.0) / STEP_DEG
    r0 = min(int(y), ROWS - 2)
    c0 = int(x) % COLS
    c1 = (c0 + 1) % COLS
    fy, fx = y - r0, x - int(x)
    a, b = grid[r0 * COLS + c0], grid[r0 * COLS + c1]
    c, d = grid[(r0 + 1) * COLS + c0], grid[(r0 + 1) * COLS + c1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def ellipsoid_ft(lat_deg, lon_deg, msl_ft):
    """Height above the WGS-84 ellipsoid, ft, of a point ``msl_ft`` above MSL."""
    return msl_ft + separation_m(lat_deg, lon_deg) * FT_PER_M
