#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The guidance computer's laws (SITLAP1, AER-8434; SITLNAV1, AER-8624;
#  doc/flight_guidance.md sections 4.3, 4.4, 4.5 and 4.6), and the flight
#  director's (FGCFD, AER-8622; section 5).

"""The arithmetic of the GA modes, with no bus and no clock.

Each function turns what the airplane is doing and what the pilot set into
an inner-loop target, or a target into a flight director command, in the
interface's units: headings true, altitudes
indicated on ``BARO``, rates in fpm (``fixgw.inner_loop``). Nothing here knows
which inner loop flies them.
"""

import math

from fixgw.inner_loop import BANK_MAX as ILBANK_MAX

G_MPS2 = 9.80665
KT_TO_MPS = 0.514444

BANK_MAX_DEG = 25.0     # section 4.3: the lesser of this and standard rate
STD_RATE_DPS = 3.0
BANK_FLOOR_DEG = 5.0    # a slow TAS never asks for a turn it cannot see
NO_AIRSPEED_BANK_DEG = 15.0  # with no valid TAS (Bill, 2026-12-22, AER-8624)

STALL_K = 1.3               # the stall margin NAV's floor and FGCSPD share
NAV_FLOOR_K = STALL_K       # the NAV floor's stall gate: IAS >= k * Vs * sqrt(n)
NAV_FLOOR_K_MIN = 1.3       # a configured k below this turns the floor off
NAV_FLOOR_OPEN_KT = 2.0     # the floor opens this far above its gate
IAS_RISE_S = 2.0            # the gate's IAS: falls at once, rises over this

TURN_AHEAD_DEG = 150.0  # section 4.3: a bug turned past 180 deg

CAPTURE_TAU_PER_LAG = 2.0   # section 4.4: tau at least twice the lag
CAPTURE_FLOOR_FPM = 100     # a capture never asks for less than this
VS_ROUND_FPM = 100          # D2: engage at the current rate, to 100 fpm
ALT_ROUND_FT = 10           # section 4.4: ALT holds the altitude to 10 ft

INTERCEPT_MAX_DEG = 45.0    # section 4.5: TRK = DTK + clamp(k * XTK, -45, +45)
NAV_LOOKAHEAD_S = 20.0      # k: the intercept reaches 45 deg this far ahead
NAV_GS_FLOOR_KT = 60.0      # a slow or missing GS never makes k steep
NAV_ON_PATH_FRAC = 0.1      # NAV engages at once within this much of the reach

FD_BANK_GAIN = 1.0          # section 5: deg of bank per deg of heading error
FD_PITCH_MAX_DEG = 15.0     # section 5: the pitch command's clamp

# ROLLIN1 (fix-gateway#719): the roll command's rate in ROL, HDG and NAV.
# The S-76 autopilot the FAA's Technical Center flight-tested rolls at
# 5 deg/s in heading select (FAA-H-8083-16B p. 7-5, Figure 7-3, a sample);
# TERPS's SOIA design assumes roll-in at 3 deg/s nominal, up to 5, with a
# 15 deg bank (Order 8260.3G p. E-17, Appendix E para 6a). Neither is a
# requirement; both support 5 as a normal rate (AERO, AER-9017). LVL is not
# limited.
ROLL_RATE_DPS = 5.0
ROLL_FLOOR_DEG = 0.5        # the least bank limit sent while the roll is shaped (never 0)
ROLL_LEAD_S = 0.1           # the limit sent leads the command by a 10 Hz cycle of roll
AIM_PER_DEG = 2.0           # an aim this many deg per deg of bank holds the bank at the limit
HOLD_VS_MAX_FPM = 1000      # an altitude held never asks for more than this
FPM_TO_MPS = 0.00508


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


def mag_to_true(mag_deg, magvar):
    """``MAGVAR`` is positive west: MAG = TRUE + VAR."""
    return (mag_deg - magvar) % 360.0


def true_to_mag(true_deg, magvar):
    return (true_deg + magvar) % 360.0


def bank_limit(tas_kt, bank_max=BANK_MAX_DEG, rate_dps=STD_RATE_DPS,
               no_airspeed=NO_AIRSPEED_BANK_DEG):
    """The lesser of ``bank_max`` and a standard-rate turn at ``tas_kt``
    (bank = atan(V * omega / g); about 17 deg at 110 KTAS). With no true
    airspeed, the lesser of ``bank_max`` and ``no_airspeed``: an unknown
    speed never gets the largest bank."""
    if tas_kt is None or tas_kt <= 0:
        return min(bank_max, no_airspeed)
    v = tas_kt * KT_TO_MPS
    std = math.degrees(math.atan(v * math.radians(rate_dps) / G_MPS2))
    return round(max(BANK_FLOOR_DEG, min(bank_max, std)), 1)


def stall_bank(ias_kt, vs_kt, k=NAV_FLOOR_K):
    """The largest bank at which ``ias_kt`` >= k * Vs * sqrt(n), n = 1/cos(bank)
    in a level coordinated turn: acos((k * Vs / IAS)^2), 0 at or below k * Vs."""
    r = (k * vs_kt / ias_kt) ** 2 if ias_kt > 0 else 1.0
    if r >= 1.0:
        return 0.0
    return math.degrees(math.acos(r))


def floor_gate_kt(floor_deg, vs_kt, k=NAV_FLOOR_K):
    """The IAS at which the stall gate first allows ``floor_deg``."""
    return k * vs_kt / math.sqrt(math.cos(math.radians(floor_deg)))


def ias_for_gate(prev_kt, ias_kt, dt_s, rise_s=IAS_RISE_S):
    """The IAS the stall gate reads: a fall is taken at once, a rise over
    ``rise_s``, so a gust never opens the gate early."""
    if prev_kt is None or ias_kt <= prev_kt:
        return ias_kt
    return prev_kt + (ias_kt - prev_kt) * min(1.0, max(0.0, dt_s) / rise_s)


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


def nav_reach_nm(gs_kt, lookahead_s=NAV_LOOKAHEAD_S):
    """The cross-track at which NAV's intercept reaches 45 deg: the ground
    the airplane covers in ``lookahead_s``, never under ``NAV_GS_FLOOR_KT``'s."""
    gs = max(NAV_GS_FLOOR_KT, gs_kt or 0.0)
    return gs * lookahead_s / 3600.0


def nav_intercept(xtk_nm, gs_kt, lookahead_s=NAV_LOOKAHEAD_S):
    """Section 4.5: the angle added to the desired track, deg, toward the
    path. ``xtk_nm`` is positive right of the path (``XTRACK``'s sense), so
    the airplane right of it turns left. atan(XTK / reach), clamped to
    45 deg: linear near the path, where the cross-track decays with a time
    constant of ``lookahead_s``, and a 45 deg intercept from
    ``nav_reach_nm`` out."""
    angle = math.degrees(math.atan2(xtk_nm, nav_reach_nm(gs_kt, lookahead_s)))
    return -max(-INTERCEPT_MAX_DEG, min(INTERCEPT_MAX_DEG, angle))


def nav_track(dtk_true, xtk_nm, gs_kt, lookahead_s=NAV_LOOKAHEAD_S):
    """The course over ground NAV sends: ``TRK = DTK + intercept``, true."""
    return (dtk_true + nav_intercept(xtk_nm, gs_kt, lookahead_s)) % 360.0


def nav_captures(xtk_nm, track_true, dtk_true, gs_kt, lookahead_s=NAV_LOOKAHEAD_S):
    """NAV armed: capture once the airplane is within ``nav_reach_nm`` of the
    path and closing on it, so the law's first turn is at most the turn
    from the intercept the pilot set up to 45 deg. Always within a tenth of
    that reach: on the path, whatever the track."""
    reach = nav_reach_nm(gs_kt, lookahead_s)
    if abs(xtk_nm) <= NAV_ON_PATH_FRAC * reach:
        return True
    closing = wrap180(track_true - dtk_true) * xtk_nm < 0
    return closing and abs(xtk_nm) <= reach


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
    rate = min(abs(rate_fpm), max(CAPTURE_FLOOR_FPM, want))
    return sign * int(round(rate))


# --------------------------------------------------------------------------
# The flight director's commands (section 5, row FGCFD)
# --------------------------------------------------------------------------
def fd_roll(target_deg, now_deg, bank_deg, gain=FD_BANK_GAIN):
    """The bank to fly toward a heading or track: the error times ``gain``,
    clamped to the bank limit. Right wing down positive, as ``ROLL``."""
    return max(-bank_deg, min(bank_deg, gain * wrap180(target_deg - now_deg)))


def slew(prev, want, step):
    """``prev`` moved toward ``want`` by at most ``step``."""
    return prev + max(-step, min(step, want - prev))


def shape_turn(target_deg, bank_deg, now_deg, roll, wish, rate_dps=ROLL_RATE_DPS):
    """ROLLIN1: the heading or track and the bank limit to send, so that the
    inner loop banks no faster than the roll command ``roll`` moves.

    ``wish`` is ``fd_roll``'s bank toward ``target_deg``; ``roll`` is that
    bank slewed at ``rate_dps``. Caught up, the target goes as the mode set
    it, at ``bank_deg``. Rolling in toward ``wish``, it goes at a limit of
    ``roll`` plus ``ROLL_LEAD_S`` of roll, so the inner loop's own law is cut
    off by the ramp. Rolling out or back faster than the target alone would
    let it (``wish`` short of ``roll``, or the other way), it is an aim on
    ``roll``'s side, ``AIM_PER_DEG`` per degree of bank ahead of
    ``now_deg``, at the same limit: the inner loop flies the limit. That
    limit may be past ``bank_deg`` (an engage in a steeper bank rolls out
    from it), never past the interface's. Returns ``(deg, bank)``."""
    lead = rate_dps * ROLL_LEAD_S
    if abs(wish - roll) <= lead:
        return target_deg % 360.0, bank_deg
    bank = max(ROLL_FLOOR_DEG, abs(roll) + lead)
    if roll * wish >= 0 and abs(wish) > abs(roll):
        return target_deg % 360.0, round(min(bank_deg, bank), 1)
    return (now_deg + AIM_PER_DEG * roll) % 360.0, round(min(ILBANK_MAX, bank), 1)


def hold_rate(height_to_go_ft, tau_s, most=HOLD_VS_MAX_FPM):
    """The vertical speed that holds an altitude: the height to go over tau,
    as the capture's last phase, to at most ``most``."""
    rate = height_to_go_ft / tau_s * 60.0
    return max(-most, min(most, rate))


def rate_to_fly(verb, values, alt_ft, tau_s):
    """The vertical speed an inner-loop vertical target asks for now. ``ALT``
    holds its altitude. ``VS`` flies its rate toward its limit and never past
    it: once holding the limit asks for less than the rate, it holds the
    limit, as the inner loop does (``fixgw.inner_loop``)."""
    if verb == "ALT":
        return hold_rate(values[0] - alt_ft, tau_s)
    rate, limit = values
    gap = limit - alt_ft
    hold = hold_rate(gap, tau_s)
    if rate == 0 or gap * rate <= 0 or abs(hold) < abs(rate):
        return hold
    return float(rate)


def fd_pitch(pitch_deg, vs_fpm, want_fpm, tas_kt, most=FD_PITCH_MAX_DEG):
    """The pitch to fly for ``want_fpm``: the current pitch plus the vertical
    speed error over the true airspeed, as a flight path angle, clamped to
    +/-``most``. Nose up positive, as ``PITCH``."""
    v = max(float(tas_kt), 1.0) * KT_TO_MPS
    step = math.degrees(math.atan((want_fpm - vs_fpm) * FPM_TO_MPS / v))
    return max(-most, min(most, pitch_deg + step))


# --------------------------------------------------------------------------
# Speed protection (section 9.7, row FGCSPD)
# --------------------------------------------------------------------------
SPEED_MARGIN_KT = 5.0       # the caution shows this far inside a limit
VNE_MARGIN_KT = 10.0        # the over-speed limit: Vne less this
SPEED_TAU_S = 10.0          # the protection takes a speed error out over this
SPEED_VS_MAX_FPM = 2000     # the most the protection asks for either way
SPEED_BANK_MAX_DEG = 60.0   # n is taken at no more bank than this


def load_factor(bank_deg):
    """n in a level coordinated turn, 1/cos(bank)."""
    bank = min(abs(bank_deg), SPEED_BANK_MAX_DEG)
    return 1.0 / math.cos(math.radians(bank))


def min_speed(vs_kt, k, n):
    """The under-speed limit, k * Vs * sqrt(n): the same margin NAV's floor
    gates its bank on, so the two agree on how near the stall the airplane
    is."""
    return k * vs_kt * math.sqrt(max(1.0, n))


def max_speed(vne_kt, margin_kt=VNE_MARGIN_KT):
    return vne_kt - margin_kt


def speed_rate(vs_fpm, ias_kt, ias_rate_kts, limit_kt, tas_kt, tau_s=SPEED_TAU_S):
    """The vertical speed that takes the speed to ``limit_kt`` in about
    ``tau_s``, on pitch alone, at the power the pilot has set.

    Total energy at a fixed power changes slowly beside what pitch trades:
    V dV/dt + g dh/dt holds over a few seconds. The speed is wanted to move
    at -(IAS - limit) / tau, so the rate is today's plus V / g times the
    difference between the speed's rate now and that. TAS scales the
    indicated terms, since the energy is the true speed's. Clamped to
    +/-``SPEED_VS_MAX_FPM``."""
    scale = tas_kt / ias_kt if ias_kt > 0 else 1.0
    v = max(tas_kt, 1.0) * KT_TO_MPS
    dv_now = ias_rate_kts * scale * KT_TO_MPS
    dv_want = -(ias_kt - limit_kt) * scale * KT_TO_MPS / tau_s
    rate = vs_fpm + v / G_MPS2 * (dv_now - dv_want) / FPM_TO_MPS
    return max(-SPEED_VS_MAX_FPM, min(SPEED_VS_MAX_FPM, rate))


def air_from_ground(gs_kt, track_deg, wind_kt, wind_from_deg):
    """The true airspeed the ground vector implies with a wind: |ground -
    wind|. ``track_deg`` and ``wind_from_deg`` in the same reference."""
    t, w = math.radians(track_deg), math.radians(wind_from_deg)
    gn, ge = gs_kt * math.cos(t), gs_kt * math.sin(t)
    # The wind blows from wind_from_deg: its vector points the other way.
    wn, we = -wind_kt * math.cos(w), -wind_kt * math.sin(w)
    return math.hypot(gn - wn, ge - we)


def wind_toward(ref, wind_kt, wind_from_deg, dt_s, slew_kts):
    """``ref``, a (north, east) wind-from vector in kt, moved toward a new
    wind at no more than ``slew_kts`` per component; the wind itself when
    ``ref`` is None."""
    w = math.radians(wind_from_deg)
    n, e = wind_kt * math.cos(w), wind_kt * math.sin(w)
    if ref is None:
        return (n, e)
    step = slew_kts * max(0.0, dt_s)
    return (ref[0] + max(-step, min(step, n - ref[0])),
            ref[1] + max(-step, min(step, e - ref[1])))


def wind_of(ref):
    """(kt, from deg) of a (north, east) wind-from vector."""
    return math.hypot(ref[0], ref[1]), math.degrees(math.atan2(ref[1], ref[0])) % 360.0


def aoa_speed(aoa, aoa_0g, aoa_stall, vs_kt, n, r_min=0.1):
    """The indicated airspeed an angle of attack implies: lift at a load
    factor n is n W, and the lift coefficient runs with the AOA's fraction r
    of the way from zero lift (``aoa_0g``) to the stall, so V = Vs sqrt(n / r).
    None below ``r_min``, where a fast airplane's AOA says too little."""
    span = aoa_stall - aoa_0g
    if span <= 0:
        return None
    r = (aoa - aoa_0g) / span
    if r < r_min:
        return None
    return vs_kt * math.sqrt(max(n, 0.1) / r)

