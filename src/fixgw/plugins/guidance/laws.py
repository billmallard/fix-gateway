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
from fixgw.inner_loop import N_BAND as ILN_BAND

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

# VORNAV1 (fix-gateway#717): NAV on a VOR, with no distance to the station.
VOR_FULL_SCALE_DEG = 10.0   # CDI 1.0, as the sources write it (sdr_vor, xplane)
VOR_GAIN = 3.0              # deg of intercept per deg of deviation: 30 at full scale
VOR_ALIVE_CDI = 0.95        # a needle at or past this is pegged: no capture
VOR_ON_COURSE_DEG = 1.0     # NAV engages at once within this, whatever the track

FD_BANK_GAIN = 1.0          # section 5: deg of bank per deg of heading error
# ILOOP4 (fix-gateway#760): HDG and TRK on our own laws bank for a turn rate,
# phi = atan(V psi_e / (g tau)), so the heading closes on tau at any speed
# (3.6.4; AERO 12a on #731). tau puts the small-error gain, V / (g tau), at
# FD_BANK_GAIN at 145 KTAS, AERO's basis; it is held within ROLLIN1's 0.5 to
# 1 deg per deg, so a fixed gain right at 145 KTAS no longer tightens the
# loop at 100.
TURN_TAU_S = 7.6
TURN_GAIN_MIN = 0.5
FD_PITCH_MAX_DEG = 15.0     # section 5: the pitch command's clamp

# ATTLAW1 (fix-gateway#772): the pitch command flies a flight path. The
# numbers were tuned on the stand-in airframe of tests/plugins/guidance/
# test_attitude.py, which flies as X-Plane's SR22 flew ATTX1 and ATTLAW1's
# first flight, its vertical speed indicator's lag included, and held across
# it with half and one and a half times its delay, lag, pitch rate and lift
# slope and VSI lags of 0 to 2 s; then flown on X-Plane (doc/evidence/attlaw1/).
PATH_GAIN = 1.0             # deg of pitch per deg of flight path error
PATH_TRIM_PER_S = 0.6       # the trim's rate, deg/s per deg of error
PATH_TRIM_ERR_DEG = 1.0     # the trim integrates at most this much error
PATH_TRIM_MAX_DEG = FD_PITCH_MAX_DEG    # the trim never asks past the clamp
PATH_LAG_S = 2.5            # the error is measured from the path wanted, so lagged
PATH_LEAD_S = 2.0           # pitch added per deg/s the path wanted moves
PATH_TAIL_S = 1.0           # the rate wanted slows over its last this long
PATH_NEAR_FPM = 50.0        # the trim integrates only this close to the mode's rate
# The rate wanted is reached at no more than this normal acceleration, so a
# large error is a ramp the loop follows, not a step it overshoots. AC
# 25.1329-1C CHG 2 sets no number (para 64g(2)(d), p. 48: "an acceptable
# acceleration limit ... with consideration for occupant comfort"); a pilot's
# recovery maneuver is "in the order of 0.5 g" at most (para 100b(5)(b),
# p. 79). LVL and ALT stop a climb or descent, LVL as the recovery (4.6) and
# ALT pressed in one ("immediately initiate a pitch change to arrest the
# climb or descent", para 64h(1)(a)2, p. 49): they get more, but no more
# than an attitude-level provider's normal band (section 9.11 item 2,
# ``inner_loop.N_BAND``, ATTBOUND1): a faster arrest is clipped there, and
# the trim then winds against a pitch the airplane is not flying (LVL from
# ATTX1's hand-over rose past 300 fpm at 0.25 g). A recovery at 0.5 g needs
# the provider told it is one: a D5 question for Bill (9.11).
VERT_ACCEL_G = 0.1
ARREST_ACCEL_G = min(0.25, ILN_BAND[0])
# ALTTAU1 (AER-9254): ALT's hold at attitude level, 3.6.4's ALT row. Its tau
# is twice the flight-path loop's lag, which is ours, not the capture's from
# the provider's: damping 0.71 whatever flies the pitch (AERO on #801, item
# 4). Flown to at most ALT_HOLD_FPM.
ALT_TAU_S = CAPTURE_TAU_PER_LAG * PATH_LAG_S
ALT_HOLD_FPM = 500


def arrest_ft(vs_fpm, lag_s, g=ARREST_ACCEL_G):
    """How far a climb or descent at ``vs_fpm`` goes on before the arrest
    stops it, ft, signed as the rate: the airplane's lag behind the command,
    then ``v^2 / 2a`` at ``g``. LVL's limit at attitude level (9.11)."""
    v = (vs_fpm or 0.0) / 60.0
    return v * lag_s + v * abs(v) / (2.0 * g * G_MPS2 / 0.3048)

# ATTLAW2 (AER-9183): the protections that moved with the law from the
# inner loop (doc/flight_guidance.md 3.6.4; doc/own_inner_loop.md sections 3
# and 4). A speed bound from FGCSPD is reached at 0.2 g (S&C 8 on #731).
SPEED_ACCEL_G = 0.2
# The recovery, keyed on the airplane's state, not the mode: it starts
# outside the engage envelope (4.2) and ends once back inside a smaller one
# for RECOVERY_EXIT_S. In it the rate wanted moves at +0.5 / -0.3 g, "in the
# order of 0.5 g" at most for a recovery (AC 25.1329-1C para 100b(5)(b)); a
# load factor below zero is hazardous (its Appendix A, para 4b(3)).
RECOVERY_PITCH = (-10.0, 15.0)
RECOVERY_BANK_DEG = 45.0
RECOVERY_EXIT_PITCH = (-8.0, 13.0)
RECOVERY_EXIT_BANK_DEG = 40.0
RECOVERY_EXIT_S = 2.0
RECOVERY_UP_G = 0.5
RECOVERY_DOWN_G = 0.3
# No added pull while banked past this in a recovery: unload, roll level,
# then pull, the standard nose-low order (own_inner_loop section 4).
UNLOAD_BANK_DEG = 30.0
# ILPITCH further than this from every command just sent is the inner loop's
# own limit, and the trim is back-calculated to it (3.6.4). ILPITCH is
# written to 0.01 deg.
CLIP_TOL_DEG = 0.1
# A clip is a limit, and the trim is back-calculated to it, only when it has
# held over CLIP_HELD_S with ILPITCH moving toward the commands at less than
# CLIP_CLOSING_DPS: otherwise the inner loop is slewing toward the command.
# The span covers a fresh echo at 5 Hz with one echo lost, or at 2 Hz: ArduPlane
# re-writes its last NAV_CONTROLLER_OUTPUT, so a lost one holds ILPITCH 0.4 s
# (AERO on #801, AER-9216 and AER-9219: at 0.3 s, 1 echo in 3 lost took LVL
# from 26 deg to 27 s and wound the trim 12 deg).
CLIP_HELD_S = 0.5
CLIP_CLOSING_DPS = 0.5
# The ALT entry clamp (own_inner_loop step 1, AERO 8): it ends this close.
ENTRY_DONE_FT = ALT_ROUND_FT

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


def vor_deviation(cdi):
    """The angle off a VOR course, deg, positive right of it (``XTRACK``'s
    sense), from the needle: ``CDI`` is positive with the course to the
    right, so the airplane is left of it."""
    return -float(cdi) * VOR_FULL_SCALE_DEG


def vor_intercept(dev_deg, gain=VOR_GAIN):
    """Section 4.5's angular law, for a VOR with no DME: the angle added to
    the course, deg, toward it, ``gain`` deg per deg off it, clamped to 45.
    The cross-track one degree stands for grows with the distance, so the
    law is gentle far out and steep near the station, where the station
    passage holds the course instead (``Station``)."""
    return -max(-INTERCEPT_MAX_DEG, min(INTERCEPT_MAX_DEG, gain * dev_deg))


def vor_track(crs_true, dev_deg, gain=VOR_GAIN):
    """The course over ground NAV sends on a VOR: ``TRK = CRS + intercept``."""
    return (crs_true + vor_intercept(dev_deg, gain)) % 360.0


def vor_captures(cdi, track_true, crs_true, gain=VOR_GAIN):
    """NAV armed on a VOR: capture once the needle is off its peg and the
    law's intercept is no steeper than the one the pilot set up, closing.
    Always within ``VOR_ON_COURSE_DEG``: on the course, whatever the track."""
    if abs(cdi) >= VOR_ALIVE_CDI:
        return False
    dev = vor_deviation(cdi)
    if abs(dev) <= VOR_ON_COURSE_DEG:
        return True
    cut = wrap180(track_true - crs_true)
    return cut * dev < 0 and abs(vor_intercept(dev, gain)) <= abs(cut)


def vor_gain_after_passage(gain, since_s, tau_s=NAV_LOOKAHEAD_S):
    """The angular law's gain ``since_s`` after station passage. Outbound the
    distance is about GS x since_s, and the law's time constant is distance /
    (GS x gain), so a gain of since_s / tau_s keeps it at ``tau_s``, the GPS
    law's, until the full gain is reached."""
    if since_s is None:
        return gain
    return min(gain, max(0.0, since_s) / tau_s)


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


def turn_gain(tas_kt, tau_s=TURN_TAU_S):
    """The turn-rate law's small-error gain at ``tas_kt``, deg of bank per
    deg of error: V / (g tau), held within TURN_GAIN_MIN and FD_BANK_GAIN.
    With no true airspeed, FD_BANK_GAIN, the fixed gain from before."""
    if tas_kt is None or tas_kt <= 0:
        return FD_BANK_GAIN
    k = tas_kt * KT_TO_MPS / (G_MPS2 * tau_s)
    return max(TURN_GAIN_MIN, min(FD_BANK_GAIN, k))


def turn_roll(target_deg, now_deg, bank_deg, tas_kt, tau_s=TURN_TAU_S):
    """The bank to fly toward a heading or track by the turn-rate law:
    atan(k psi_e), k being ``turn_gain``, clamped to the bank limit. Inside
    the gain's bounds the turn rate, g tan(phi) / V, is psi_e / tau. With no
    true airspeed, ``fd_roll``."""
    if tas_kt is None or tas_kt <= 0:
        return fd_roll(target_deg, now_deg, bank_deg)
    err = math.radians(wrap180(target_deg - now_deg))
    phi = math.degrees(math.atan(turn_gain(tas_kt, tau_s) * err))
    return max(-bank_deg, min(bank_deg, phi))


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


def alt_rate(height_to_go_ft):
    """ALTTAU1: the vertical speed ALT holds its altitude with at attitude
    level, the height to go over ``ALT_TAU_S`` to at most ``ALT_HOLD_FPM``.
    At target level the comparison law keeps ``hold_rate`` on the capture's
    tau, as the provider flies it."""
    return hold_rate(height_to_go_ft, ALT_TAU_S, ALT_HOLD_FPM)


def rate_to_fly(verb, values, alt_ft, tau_s):
    """The vertical speed an inner-loop vertical target asks for now. ``ALT``
    holds its altitude. ``VS`` flies its rate toward its limit and never past
    it: once holding the limit asks for less than the rate, it holds the
    limit, as the inner loop does (``fixgw.inner_loop``). That bound,
    ``|a - h| / tau``, is not ALT's ``HOLD_VS_MAX_FPM``: compared capped, a
    VS over 1,000 fpm flew 1,000 however far its limit (ATTLAW2)."""
    if verb == "ALT":
        return hold_rate(values[0] - alt_ft, tau_s)
    rate, limit = values
    gap = limit - alt_ft
    if rate == 0 or gap * rate <= 0:
        return hold_rate(gap, tau_s)
    bound = gap / tau_s * 60.0
    if abs(bound) < abs(rate):
        return bound
    return float(rate)


def path_angle(vs_fpm, tas_kt):
    """The flight path angle, deg, of ``vs_fpm`` at ``tas_kt``."""
    v = max(float(tas_kt), 1.0) * KT_TO_MPS
    return math.degrees(math.asin(max(-1.0, min(1.0, vs_fpm * FPM_TO_MPS / v))))


def accel_fpm_s(g):
    """A normal acceleration, g, as the vertical speed's rate, fpm/s."""
    return g * G_MPS2 / FPM_TO_MPS


def rate_toward(ref_fpm, want_fpm, dt_s, accel_g, down_g=None):
    """The rate wanted, ``ref_fpm``, moved toward the mode's ``want_fpm``: at
    ``accel_g``, or ``down_g`` when it falls, and over the last
    ``PATH_TAIL_S`` no faster than the gap closes, so it arrives without a
    step in its rate (the lead's)."""
    gap = want_fpm - ref_fpm
    g = accel_g if gap > 0 or down_g is None else down_g
    step = min(accel_fpm_s(g), abs(gap) / PATH_TAIL_S) * max(0.0, dt_s)
    if abs(gap) <= max(step, 1.0):
        return float(want_fpm)
    return ref_fpm + math.copysign(step, gap)


def air_path(path_deg, gs_kt, tas_kt):
    """The flight path against the air, deg, of ``path_deg`` against the
    ground at ``gs_kt`` (``VPATH``, ``atan2(VS, GS)``): its vertical speed,
    ``GS * tan(VPATH)``, at ``tas_kt`` (ATTLAW3). In a 30 kt headwind at 95
    KTAS a ground path of -14 deg is -10 against the air."""
    vs_fpm = float(gs_kt) * KT_TO_MPS * math.tan(math.radians(path_deg)) / FPM_TO_MPS
    return path_angle(vs_fpm, tas_kt)


def rate_of(path_deg, tas_kt):
    """The vertical speed, fpm, of the flight path ``path_deg`` at ``tas_kt``."""
    return max(float(tas_kt), 1.0) * KT_TO_MPS * math.sin(math.radians(path_deg)) / FPM_TO_MPS


def lag(prev, want, dt_s, tau_s):
    """``prev`` moved toward ``want`` as a first-order lag of ``tau_s``."""
    return prev + (want - prev) * min(1.0, max(0.0, dt_s) / tau_s)


def fd_pitch(trim_deg, want_deg, model_deg, path_deg, lead_dps=0.0, dt_s=0.0,
             integrate=False, air_deg=None, gain=PATH_GAIN, per_s=PATH_TRIM_PER_S,
             most=FD_PITCH_MAX_DEG):
    """ATTLAW1: the pitch to fly the flight path ``want_deg``, and the trim
    to keep. Returns ``(pitch, trim)``; nose up positive, as ``PITCH``.

    The pitch is the trim, plus the path wanted, plus ``PATH_LEAD_S`` of the
    rate it moves at (``lead_dps``), plus ``gain`` times the error: the path
    flown ``path_deg`` from ``model_deg``, the path wanted as the airplane
    can follow it (``PATH_LAG_S``, ``lag``). So the error is what the
    airplane does that it was not expected to, not the lag every change
    has. ``path_deg`` is the fastest measure of the path there is (``VPATH``
    from an inertial source); ``air_deg``, the vertical speed's path, is the
    rate the pilot selected, and the trim integrates on it (``path_deg``
    when None). The trim, the angle between the pitch and the path, which
    the speed and the inner loop's own error change, integrates only while
    ``integrate``, at ``per_s`` per degree over ``dt_s`` of the error clamped
    to +/-``PATH_TRIM_ERR_DEG``: it takes out a steady rate error, and a
    large change or a lagging indicator winds it no faster than that. A gate
    in its place froze the trim whenever it started more than about 2 deg
    out, as in a pull, and LVL climbed away (AERO, fix-gateway#780). It does not
    move when the command is clamped and the error would push it further.
    Clamped to +/-``most``."""
    err = model_deg - path_deg
    slow = model_deg - (path_deg if air_deg is None else air_deg)
    trim = trim_deg
    if integrate and dt_s > 0:
        slow = max(-PATH_TRIM_ERR_DEG, min(PATH_TRIM_ERR_DEG, slow))
        trim = max(-PATH_TRIM_MAX_DEG, min(PATH_TRIM_MAX_DEG, trim + per_s * slow * dt_s))
    lead = PATH_LEAD_S * lead_dps
    pitch = trim + want_deg + lead + gain * err
    if abs(pitch) > most and (trim - trim_deg) * pitch > 0:
        trim = trim_deg         # no wind-up against the clamp
        pitch = trim + want_deg + lead + gain * err
    return max(-most, min(most, pitch)), trim


def clipped(flown, sent, tol=CLIP_TOL_DEG):
    """ATTLAW2: how far the inner loop flies the pitch, ``flown``
    (``ILPITCH``), past every command in ``sent``, the last ones written:
    its own limit, which the trim is back-calculated to (3.6.4). ``sent``
    holds more than one so that a command on its way is not a clip. 0 when
    ``flown`` lies among them, or within ``tol``."""
    if flown is None or not sent:
        return 0.0
    lo, hi = min(sent), max(sent)
    if flown > hi + tol:
        return flown - hi
    if flown < lo - tol:
        return flown - lo
    return 0.0


def entry_clamp(clamp, height_to_go_ft, want_fpm, floor=CAPTURE_FLOOR_FPM):
    """ATTLAW2: ALT's rate wanted, ``want_fpm``, under its entry clamp
    (``doc/own_inner_loop.md`` step 1, AERO 8). Entered with a rate toward the
    target, the rate toward it starts at the entry rate, ``clamp``, and only
    falls, so the capture's last feet never speed up at the switch; never
    under ``floor``, the capture's own. Returns ``(rate, clamp)``, the clamp
    None once it has ended: within ``ENTRY_DONE_FT``, or asked away."""
    if clamp is None:
        return want_fpm, None
    if abs(height_to_go_ft) <= ENTRY_DONE_FT or want_fpm * height_to_go_ft <= 0:
        return want_fpm, None
    clamp = min(clamp, max(floor, abs(want_fpm)))
    return math.copysign(min(abs(want_fpm), clamp), want_fpm), clamp


class RecoveryBand:
    """ATTLAW2: the recovery, keyed on the airplane's state as the inner
    loop's was (``doc/own_inner_loop.md`` section 4): in from a pitch outside
    ``RECOVERY_PITCH`` or a bank past ``RECOVERY_BANK_DEG``, out once the
    pitch has been inside ``RECOVERY_EXIT_PITCH`` and the bank under
    ``RECOVERY_EXIT_BANK_DEG`` for ``RECOVERY_EXIT_S``. A VS change that the
    airplane lags never opens it."""

    def __init__(self):
        self.on = False
        self.inside = None          # since when back inside the exit limits

    def update(self, roll, pitch, now):
        lo, hi = RECOVERY_PITCH
        if not lo <= pitch <= hi or abs(roll) > RECOVERY_BANK_DEG:
            self.on, self.inside = True, None
            return self.on
        if not self.on:
            return False
        lo, hi = RECOVERY_EXIT_PITCH
        if not lo <= pitch <= hi or abs(roll) >= RECOVERY_EXIT_BANK_DEG:
            self.inside = None
        elif self.inside is None:
            self.inside = now
        elif now - self.inside >= RECOVERY_EXIT_S:
            self.on, self.inside = False, None
        return self.on


# --------------------------------------------------------------------------
# Speed protection (section 9.7, row FGCSPD)
# --------------------------------------------------------------------------
SPEED_MARGIN_KT = 5.0       # the caution shows this far inside a limit
VNE_MARGIN_KT = 10.0        # the over-speed limit: Vne less this
SPEED_TAU_S = 10.0          # the protection takes a speed error out over this
SPEED_VS_MAX_FPM = 2000     # the most the protection asks for either way
SPEED_BANK_MAX_DEG = 60.0   # n is taken at no more bank than this

# ILOOP5 (fix-gateway#761): IAS on pitch, the GA FLC of
# doc/own_inner_loop.md section 3, on the protection's energy law. AC
# 25.1329-1C CHG 2 para 64e (p. 47): the mode should "acquire and maintain a
# selected airspeed". Proposals for AERO's review.
IAS_TAU_S = SPEED_TAU_S     # the speed error is taken out over this
IAS_KI_FPM_PER_KTS = 5.0    # the integral, for the inner loop's tracking: fpm per kt s
IAS_KI_MAX_FPM = 500.0      # and the most it adds either way
IAS_KI_BAND_KT = 5.0        # it integrates only this close to the target,
IAS_KI_CLOSING = 0.5        # and closing at less than this of the law's rate
# AERO on fix-gateway#856, option (2): with ALT armed, IAS holds the altitude
# and lets the speed go, and says so ("IAS: add power", "IAS: reduce power")
# once the ALT SEL rule holds the rate and the speed is this far short on
# that side, and over a window this long it closed less than this rate times
# the window (Safety and Compliance, C3: judged over the window). AERO's proposal from the
# X-Plane flights; for Safety and Compliance's review.
IAS_SHORT_KT = 3.0
IAS_SHORT_CLOSING_KTS = 0.1
IAS_SHORT_S = 10.0
IAS_SHORT_TAU_S = 2.0       # the shortfall the window reads is smoothed over this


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

