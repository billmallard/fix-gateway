#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  What a simulator source reports of its fix (VNAV4, fix-gateway#277).
#
"""The fix quality a simulator source reports: perfect, unless a scenario
degrades it.

The flight plan engine offers a vertical level only on what the position
source reports: a 3-D fix (``GPS_FIX_TYPE``), a horizontal and a vertical
protection level inside the approach's alert limits (``GPS_PROTECTION_HORIZ``
and ``GPS_PROTECTION_VERT``, HPL1) and, for LPV, a height above the
ellipsoid (``GPS_ELLIPSOID_ALT``; doc/vertical_guidance_keys.md). A sim
source that reported none of these would get LNAV only, as a real receiver
without them does. So each sim source reports them, as a WAAS receiver
would, and there is no sim case in the engine.

A simulator's position has no error, so its protection levels could be
anything small. The defaults are 15 m horizontal and 20 m vertical: a
receiver's figures, not zero, and inside the tightest alert limits an
approach can publish (LPV: 40 m lateral, and 35 m vertical with minima below
250 ft; AIM 2026-07-09, 1-1-18.d.1). The fix type is 3, a 3-D fix.

A scenario degrades them: the sim's own config block (``fix_quality:``) for
a flight that starts degraded, and the synthetic profiles' ``gps_degraded_s``
event (PROFILE_FORMAT.md) or X-Plane's GPS failure for one that degrades in
flight.
"""

#: The default report. ft, as the keys are.
FIX_TYPE = 3
HPL_FT = 15.0 / 0.3048
VPL_FT = 20.0 / 0.3048

FIELDS = ("fix_type", "hpl_ft", "vpl_ft")
#: A receiver with no fix (gpsd's mode 1): what a failed GPS reports.
NO_FIX = 1


def parse(block):
    """{fix_type, hpl_ft, vpl_ft} from a config block, the defaults filling
    what it leaves out. Raises ValueError naming a bad field."""
    block = block or {}
    if not isinstance(block, dict):
        raise ValueError(f"fix_quality: {block!r} is not a mapping")
    unknown = sorted(set(block) - set(FIELDS))
    if unknown:
        raise ValueError(f"fix_quality: unknown {', '.join(unknown)}; fields are {', '.join(FIELDS)}")
    out = {"fix_type": FIX_TYPE, "hpl_ft": HPL_FT, "vpl_ft": VPL_FT}
    for name in FIELDS:
        if name not in block:
            continue
        value = block[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"fix_quality: {name} {value!r} is not a number >= 0")
        if name == "fix_type":
            if value != int(value) or not 0 <= value <= 5:
                raise ValueError(f"fix_quality: fix_type {value!r} is not 0 to 5")
            value = int(value)
        out[name] = float(value) if name != "fix_type" else value
    return out
