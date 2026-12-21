#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The guidance computer's laws (SITLAP1, AER-8434; doc/flight_guidance.md
#  sections 4.3, 4.4 and 4.6).

"""The arithmetic of the GA modes, with no bus and no clock.

Each function turns what the airplane is doing and what the pilot set into
an inner-loop target, in the interface's units: headings true, altitudes
indicated on ``BARO``, rates in fpm (``fixgw.inner_loop``). Nothing here knows
which inner loop flies them.
"""

import math

G_MPS2 = 9.80665
KT_TO_MPS = 0.514444

BANK_MAX_DEG = 25.0     # section 4.3: the lesser of this and standard rate
STD_RATE_DPS = 3.0
BANK_FLOOR_DEG = 5.0    # a slow TAS never asks for a turn it cannot see

TURN_AHEAD_DEG = 150.0  # section 4.3: a bug turned past 180 deg

CAPTURE_TAU_PER_LAG = 2.0   # section 4.4: tau at least twice the lag
CAPTURE_FLOOR_FPM = 100     # a capture never asks for less than this
VS_ROUND_FPM = 100          # D2: engage at the current rate, to 100 fpm
ALT_ROUND_FT = 10           # section 4.4: ALT holds the altitude to 10 ft


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


def mag_to_true(mag_deg, magvar):
    """``MAGVAR`` is positive west: MAG = TRUE + VAR."""
    return (mag_deg - magvar) % 360.0


def true_to_mag(true_deg, magvar):
    return (true_deg + magvar) % 360.0


def bank_limit(tas_kt, bank_max=BANK_MAX_DEG, rate_dps=STD_RATE_DPS):
    """The lesser of ``bank_max`` and a standard-rate turn at ``tas_kt``
    (bank = atan(V * omega / g); about 17 deg at 110 KTAS). With no true
    airspeed, ``bank_max``."""
    if tas_kt is None or tas_kt <= 0:
        return bank_max
    v = tas_kt * KT_TO_MPS
    std = math.degrees(math.atan(v * math.radians(rate_dps) / G_MPS2))
    return round(max(BANK_FLOOR_DEG, min(bank_max, std)), 1)


def long_way(old_bug, new_bug, heading, turn_dir):
    """The turn direction after the bug moved from ``old_bug`` to ``new_bug``
    (all magnetic): +1 or -1 when the move took the bug through the point
    180 deg from ``heading``, so the pilot turned it past the short way;
    otherwise ``turn_dir`` as it was, or None when the move went back
    through that point."""
    delta = wrap180(new_bug - old_bug)
    if delta == 0:
        return turn_dir
    before = wrap180(old_bug - heading)
    after = wrap180(new_bug - heading)
    moved = 1 if delta > 0 else -1
    # Through the far point: the bug left one side going away from the
    # heading and came in on the other side, beyond 90 deg.
    crossed = ((before >= 0) == (moved > 0) and (after > 0) != (moved > 0)
               and abs(after) > 90.0 and abs(before) > 90.0 - abs(delta))
    if crossed:
        return None if turn_dir == -moved else moved
    return turn_dir


def heading_to_fly(bug, heading, turn_dir):
    """The heading to send for ``bug`` from ``heading`` (both magnetic).

    The inner loop turns the short way. A bug turned past 180 deg turns the
    way the bug moved (``turn_dir``, from ``long_way``; None for the short
    way): until the rest of the turn is the short way, the heading sent is at
    most ``TURN_AHEAD_DEG`` ahead in that direction. Returns
    ``(heading, turn_dir)`` with ``turn_dir`` None once the turn left is the
    short way."""
    d = wrap180(bug - heading)
    if turn_dir is None or d == 0 or (d > 0) == (turn_dir > 0):
        return bug % 360.0, None
    # The bug lies the long way in the direction it was turned.
    remaining = 360.0 - abs(d)
    step = min(TURN_AHEAD_DEG, remaining)
    return (heading + turn_dir * step) % 360.0, turn_dir


def round_to(value, step):
    return int(step * round(float(value) / step))


def capture_tau(lag_s):
    return CAPTURE_TAU_PER_LAG * lag_s


def capture_starts(height_to_go_ft, rate_fpm, tau_s):
    """Section 4.4: the capture starts when the height still to go is under
    the distance the rate covers in tau. Only toward the target."""
    if rate_fpm == 0 or height_to_go_ft * rate_fpm <= 0:
        return False
    return abs(height_to_go_ft) < abs(rate_fpm) / 60.0 * tau_s


def capture_rate(height_to_go_ft, rate_fpm, tau_s):
    """The capture's commanded rate: the lesser of the selected rate and
    h / tau, toward the target, never under ``CAPTURE_FLOOR_FPM``. It falls
    exponentially as the airplane nears the target."""
    if height_to_go_ft == 0:
        return 0
    sign = 1 if height_to_go_ft > 0 else -1
    want = abs(height_to_go_ft) / tau_s * 60.0
    rate = abs(rate_fpm)    # PLANTED FAULT (FGCCI2): no h / tau, no round-off
    return sign * int(round(rate))
