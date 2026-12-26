#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The one roll rate (ROLLIN2, fix-gateway#755).

"""The roll rate the guidance computer rolls at and the flightplan engine
leads a fly-by turn by.

The engine starts a fly-by turn early by half the roll-in, so the lead is
right only for the rate the airplane actually rolls at. Both plugins
therefore read one setting, the top-level preference ``roll_rate_dps``, as
the glide plugin reads its profile numbers. A connection's own
``roll_rate_dps`` still wins, so an edited connection file keeps working,
but one that differs from the preference is logged at startup: the other
plugin may not follow it.
"""

import math

DEFAULT_DPS = 5.0
PREFERENCE = "roll_rate_dps"


def _rate(value):
    """A rate in deg/s, or None: not a number, not finite, or below 0."""
    if value is None or str(value).strip() == "":
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


def resolve(config, preferences, log, who):
    """``who``'s roll rate, deg/s: its connection's ``roll_rate_dps``, else
    the shared preference, else 5. 0 is a rate (no shaping, no lead)."""
    raw = (preferences or {}).get(PREFERENCE)
    shared = _rate(raw)
    if shared is None:
        if raw is not None and str(raw).strip() != "":
            log.warning("{0}: preference roll_rate_dps {1!r} is not a rate of "
                        "0 deg/s or more; using {2:g}".format(who, raw, DEFAULT_DPS))
        shared = DEFAULT_DPS
    raw = (config or {}).get(PREFERENCE)
    own = _rate(raw)
    if own is None:
        if raw is not None and str(raw).strip() != "":
            log.warning("{0}: roll_rate_dps {1!r} is not a rate of 0 deg/s or "
                        "more; using the shared {2:g}".format(who, raw, shared))
        return shared
    if own != shared:
        log.warning(
            "{0}: roll_rate_dps {1:g} in its connection differs from the shared "
            "roll_rate_dps {2:g} (preferences). The guidance computer's roll and "
            "the flightplan engine's fly-by turn lead must use one rate, or the "
            "turn starts early or late: remove it here and set the preference "
            "(ROLLIN2)".format(who, own, shared))
    return own
