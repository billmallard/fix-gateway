#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Under- and over-speed protection while coupled (FGCSPD, AER-8762;
#  fix-gateway#623; doc/flight_guidance.md section 9.7).

"""The speed protection's verdict, with no bus.

The pilot owns the throttle (section 4.7), so VS, the capture, ALT and LVL
fly a speed the power sets. ``Speed.update`` says, each cycle, whether the
speed is inside its limits, near one, or not to be trusted, and the bounds
on the vertical speed that hold it inside: a ceiling near the minimum speed,
a floor near the maximum. The guidance computer applies the bounds to the
vertical target it sends (``computer.Guidance._protect``).

- **The limits.** The minimum is k x Vs x sqrt(n), with the stall speed and
  k that NAV's bank floor uses, so the two agree on how near the stall the
  airplane is (``laws.min_speed``). The maximum is ``Vne`` less 10 kt. The
  caution shows within 5 kt of either.
- **It never acts on IAS alone** (section 9.7, review F7). A blocked pitot
  with a clear static reads high in a climb and low in a descent. Each cycle
  ``IAS`` is compared with the airspeed the ground vector implies with a
  reference wind, and with the one ``AOA`` implies where it is fitted. More
  than 15 kt (15% for AOA) apart for 2 s is a miscompare: annunciated, and
  the protection does nothing until they agree for 10 s. With no second
  source at all it does nothing either, and says so.
- **Every source must say the speed is at the limit.** The caution and the
  bounds start only when the highest of the estimates is near the minimum,
  or the lowest near the maximum. So a pitot reading low alone never pitches
  the airplane down while the miscompare is still building, at the cost of
  a real under-speed caught late by the second source's error, at most the
  miscompare's 15 kt. A band is entered on the speed 2 s ahead on its
  filtered trend, so a fast deceleration is met before it reaches the band.
- **The reference wind is not the live wind.** ``WINDSPD`` and ``WINDDIR``
  come from the wind triangle, which is computed from ``TAS``: a live wind
  takes up a pitot's error, and the check would always agree. The reference
  follows the triangle's wind at no more than 0.1 kt/s, slow beside a
  blocked pitot (about 30 kt per 300 ft of climb at 100 kt) and fast enough
  for a wind that changes with altitude. It is held while the sources are
  apart or in miscompare (TASGAIN1), or it walks onto a constant pitot error
  and clears the miscompare. It cannot see an error that was there before it
  first learned the wind; AOA can.
- **The flight-path law's gain** (TASGAIN1). At attitude level the law
  turns a rate into a flight path with ``TAS``. While the cross-check reads
  miscompare it takes the TAS the ground vector implies with the reference
  wind instead (``Speed.law_tas``), so a pitot reading 0 does not make
  1,000 fpm a dive. With no ground vector, it takes the last TAS no source
  disagreed with.
- **The bounds** come from ``laws.speed_rate``: the vertical speed that takes
  the speed to the limit over 10 s at today's power. The ceiling may be a
  descent: at idle the airplane gives up altitude to hold the minimum speed
  (Bill, 2026-12-20). The floor is never a climb: the over-speed protection
  slows a descent, at most to level, and never climbs off an altitude.
  Drag grows with speed, which the energy balance leaves out, so on its own
  the law holds a knot or two under the limit (ArduPlane SITL's plane sat
  2 kt low for a minute). An integral of the error while inside the band,
  at most 500 fpm and only toward the limit's side, takes that out; it
  starts again at zero on each entry.

Supplementary to an independent stall warning (FHA A3), never a lockout: it
refuses no mode and disengages nothing.
"""

import collections

from fixgw.plugins.guidance import laws

NORMAL, LOW, HIGH, MISCOMPARE = 0, 1, 2, 3      # APSPD

GROUND_APART_KT = 15.0      # TAS against the ground vector's airspeed
AOA_APART_FRAC = 0.15       # IAS against AOA's
APART_S = 2.0               # this long apart is a miscompare
AGREE_S = 10.0              # and this long together clears it
WIND_SLEW_KTS = 0.1         # the reference wind follows the triangle's this fast
IAS_RATE_TAU_S = 1.0        # the speed's rate, filtered over this
EXIT_KT = 2.0               # the caution clears this far past where it started
LEAD_S = 2.0                # a band is entered on the speed this far ahead
KI_FPM_PER_KTS = 5.0        # the integral: fpm per kt of error per second
KI_MAX_FPM = 500.0          # and the most it adds either way

Verdict = collections.namedtuple("Verdict", "state vmin vmax ceiling floor why")
OFF = Verdict(NORMAL, None, None, None, None, None)


class Speed:
    """One protection, with its reference wind, the speed's rate and the
    miscompare's timers. ``k`` is the stall margin, ``tau_s`` the speed
    law's time constant."""

    def __init__(self, k=laws.STALL_K, margin_kt=laws.SPEED_MARGIN_KT,
                 vne_margin_kt=laws.VNE_MARGIN_KT, tau_s=laws.SPEED_TAU_S):
        self.k, self.margin, self.vne_margin, self.tau = k, margin_kt, vne_margin_kt, tau_s
        self.ref = None             # the reference wind, (north, east) kt, magnetic
        self.ref_t = None
        self.ias_last = self.ias_t = None
        self.ias_rate = 0.0         # kt/s, filtered
        self.apart_since = self.together_since = None
        self.miscompare = False
        self.band = NORMAL          # LOW or HIGH while inside a caution band
        self.integral = 0.0         # kt s of speed error inside the band
        self.int_t = None
        self.estimates = {}         # source -> IAS it implies, last cycle
        self.tas_ground = None      # the TAS the ground vector implies, last cycle
        self.tas_agreed = None      # the last TAS no second source was apart from

    def learn_wind(self, wind_kt, wind_from_mag, now):
        """Follow the triangle's wind, slowly. Call each cycle with a valid
        wind (bad, including the triangle's held wind, is None). Held while
        the sources are apart or in miscompare (TASGAIN1): the triangle's
        wind then carries the pitot's error, and following it walked the
        reference onto a pitot 40 kt low in about 4 min, cleared the
        miscompare and let the protection fly the airplane down."""
        if wind_kt is None or wind_from_mag is None:
            return
        if self.miscompare or self.apart_since is not None:
            if self.ref is not None:
                self.ref_t = now        # no jump when it follows again
                return
        dt = 0.0 if self.ref_t is None else now - self.ref_t
        self.ref = laws.wind_toward(self.ref, wind_kt, wind_from_mag, dt, WIND_SLEW_KTS)
        self.ref_t = now

    def _rate(self, ias, now):
        if ias is None:
            self.ias_last = self.ias_t = None
            self.ias_rate = 0.0
            return
        if self.ias_t is not None and now > self.ias_t:
            dt = now - self.ias_t
            raw = (ias - self.ias_last) / dt
            self.ias_rate += (raw - self.ias_rate) * min(1.0, dt / IAS_RATE_TAU_S)
        self.ias_last, self.ias_t = ias, now

    def _cross_check(self, s):
        """{source: (IAS it implies, apart)} for each second source available."""
        out = {}
        ias, tas = s["IAS"], s["TAS"]
        self.tas_ground = None
        if self.ref is not None and s["GS"] is not None and s["TRACKM"] is not None \
                and tas is not None:
            # A pitot reading 0 is the widest disagreement, not a missing one.
            spd, frm = laws.wind_of(self.ref)
            tas_g = laws.air_from_ground(s["GS"], s["TRACKM"], spd, frm)
            self.tas_ground = tas_g
            scale = ias / tas if tas > 0 else 1.0
            out["ground"] = (tas_g * scale, abs(tas - tas_g) > GROUND_APART_KT)
        if s["AOA"] is not None and s["AOA0G"] is not None and s["AOASTALL"] is not None \
                and s["VSTALL"] is not None:
            got = laws.aoa_speed(s["AOA"], s["AOA0G"], s["AOASTALL"], s["VSTALL"], s["N"])
            if got is not None:
                out["AOA"] = (got, abs(ias - got) > AOA_APART_FRAC * got)
        return out

    def update(self, s, now):
        """The verdict for this cycle. ``s`` holds ``IAS``, ``TAS``, ``VS``,
        ``GS``, ``TRACKM`` (the track, magnetic), ``AOA``, ``AOA0G``,
        ``AOASTALL``, ``N`` (the load factor), ``VSTALL`` (the stall speed)
        and ``VNE``, each None when not valid or not set."""
        ias = s["IAS"]
        self._rate(ias, now)
        vs_kt, vne = s["VSTALL"], s["VNE"]
        vmin = laws.min_speed(vs_kt, self.k, s["N"]) if vs_kt else None
        vmax = laws.max_speed(vne, self.vne_margin) if vne else None
        if vmin is None and vmax is None:
            self.band = NORMAL
            return OFF
        if ias is None or s["TAS"] is None or s["VS"] is None:
            self.band = NORMAL
            self.apart_since = self.together_since = None
            return Verdict(MISCOMPARE, vmin, vmax, None, None, "no airspeed")
        checks = self._cross_check(s)
        self.estimates = {k: round(v[0], 1) for k, v in checks.items()}
        if not checks:
            self.band = NORMAL
            return Verdict(MISCOMPARE, vmin, vmax, None, None, "no cross-check")
        if any(apart for _v, apart in checks.values()):
            self.together_since = None
            if self.apart_since is None:
                self.apart_since = now
            if now - self.apart_since >= APART_S:
                self.miscompare = True
        else:
            self.apart_since = None
            self.tas_agreed = s["TAS"]
            if self.together_since is None:
                self.together_since = now
            if self.miscompare and now - self.together_since >= AGREE_S:
                self.miscompare = False
        if self.miscompare:
            self.band = NORMAL
            return Verdict(MISCOMPARE, vmin, vmax, None, None, "airspeed miscompare")
        speeds = [ias] + [v for v, _apart in checks.values()]
        slowest, fastest = max(speeds), min(speeds)
        # A band is entered on the speed LEAD_S ahead, toward the limit only:
        # SITL's plane at idle slows 4 kt/s, and entering on the speed now
        # lost 0.7 s of an inner loop that takes 3 s to pitch down. Inside
        # the band, the speed now and the exit margin decide.
        lead = self.ias_rate * LEAD_S
        if vmin is not None:
            exit_kt = EXIT_KT if self.band == LOW else 0.0
            ahead = min(0.0, lead) if self.band != LOW else 0.0
            if slowest + ahead < vmin + self.margin + exit_kt:
                ceiling = self._law(LOW, s, ias, vmin, now)
                return Verdict(LOW, vmin, vmax, ceiling, None, None)
        if vmax is not None:
            exit_kt = EXIT_KT if self.band == HIGH else 0.0
            ahead = max(0.0, lead) if self.band != HIGH else 0.0
            if fastest + ahead > vmax - self.margin - exit_kt:
                floor = self._law(HIGH, s, ias, vmax, now)
                return Verdict(HIGH, vmin, vmax, None, min(0.0, floor), None)
        self.band = NORMAL
        return Verdict(NORMAL, vmin, vmax, None, None, None)

    def _law(self, band, s, ias, limit, now):
        """``laws.speed_rate`` toward ``limit``, plus the integral of the
        error, which starts at zero each time the band is entered."""
        if self.band != band or self.int_t is None:
            self.integral, self.int_t = 0.0, now
        self.band = band
        dt = max(0.0, now - self.int_t)
        self.int_t = now
        # Only toward the limit's side: near the minimum it can only lower
        # the ceiling, so a long cruise inside the band never winds it the
        # other way and delays the protection.
        bound = KI_MAX_FPM / KI_FPM_PER_KTS
        lo, hi = (-bound, 0.0) if band == LOW else (0.0, bound)
        self.integral = max(lo, min(hi, self.integral + (ias - limit) * dt))
        rate = laws.speed_rate(s["VS"], ias, self.ias_rate, limit, s["TAS"], self.tau)
        rate += KI_FPM_PER_KTS * self.integral
        return max(-laws.SPEED_VS_MAX_FPM, min(laws.SPEED_VS_MAX_FPM, rate))

    def law_tas(self, tas):
        """The true airspeed the flight-path law may take as its gain
        (TASGAIN1): ``tas`` unless the airspeed cross-check reads
        miscompare, then the TAS the ground vector implies with the
        reference wind, or with no ground vector the last TAS no second
        source was apart from. The ground's follows the airplane: in the
        blocked-pitot descent the airplane went from 85 to 133 KTAS, and
        the held TAS stayed at 81."""
        if not self.miscompare or tas is None:
            return tas
        if self.tas_ground is not None:
            return self.tas_ground
        if self.tas_agreed is not None:
            return self.tas_agreed
        return tas


# --------------------------------------------------------------------------
# IAS on pitch (ILOOP5, fix-gateway#761; doc/own_inner_loop.md section 3)
# --------------------------------------------------------------------------
def cannot_hold(v):
    """Why IAS cannot be flown on the verdict ``v``, or None. The mode flies
    the pitot, so it needs what the protection needs to act: a minimum
    speed, and the airspeed confirmed by a second source. A blocked pitot
    reads high in a climb, and a mode held on it alone would pitch up toward
    a real stall (section 9.7, review F7)."""
    if v.state == MISCOMPARE:
        return v.why
    if v.vmin is None:
        return "no minimum speed"
    return None


def ias_limits(v, margin_kt=laws.SPEED_MARGIN_KT):
    """(lowest, highest) speed IAS may fly on the verdict ``v``, kt, each
    None with no limit on that side: inside the cautions, so IAS never flies
    in a band the protection would act in. The minimum rises with the bank."""
    lo = v.vmin + margin_kt if v.vmin is not None else None
    hi = v.vmax - margin_kt if v.vmax is not None else None
    return lo, hi


class Hold:
    """The vertical speed that holds an indicated airspeed on pitch, at the
    power the pilot set: the protection's energy law (``laws.speed_rate``)
    toward the selected speed, over ``laws.IAS_TAU_S``. The speed's rate is
    in it, so it is damped: a rate taken from the speed error alone swings
    undamped against the airplane's own trade of speed for height.

    Flown as commanded, the law has no standing error: drag is inside the
    excess power it measures (AERO on fix-gateway#856). A standing error
    comes from the inner loop not flying the rate commanded: the path law's
    tracking, servo authority. An integral of the error, only within
    ``laws.IAS_KI_BAND_KT`` of the target and at most ``laws.IAS_KI_MAX_FPM``,
    takes that out. It integrates only while the speed closes on the target
    at less than ``laws.IAS_KI_CLOSING`` of the rate the law asks (the error
    over ``laws.IAS_TAU_S``): a standing error, not one the law is already
    taking out. Wound on the way in, it took a power-up climb 1.9 kt past
    the target. It stops in the direction that drives further into a bound
    (``lo``, ``hi``) or into a clip of the pitch command (``clipped``, +1 at
    the top, -1 at the bottom), or while ``held`` (a speed bound flown), and
    stays free the other way. Wound at the 15 deg clamp it held 500 fpm, and
    a power cut then took the speed 8 kt under the selection (AERO)."""

    def __init__(self):
        self.integral = 0.0         # kt s
        self.at = None
        self.wanted = None          # the last rate asked before the bounds, fpm

    def rate(self, vs_fpm, ias_kt, ias_rate_kts, target_kt, tas_kt, now, lo, hi, held=False,
             clipped=0):
        """The rate wanted now, fpm, inside ``lo`` to ``hi``."""
        dt = 0.0 if self.at is None else max(0.0, now - self.at)
        self.at = now
        err = ias_kt - target_kt
        base = laws.speed_rate(vs_fpm, ias_kt, ias_rate_kts, target_kt, tas_kt, laws.IAS_TAU_S)
        out = base + laws.IAS_KI_FPM_PER_KTS * self.integral
        into = ((out >= hi or clipped > 0) and err > 0) or ((out <= lo or clipped < 0) and err < 0)
        closing = -ias_rate_kts if err > 0 else ias_rate_kts
        standing = closing < laws.IAS_KI_CLOSING * abs(err) / laws.IAS_TAU_S
        if dt > 0 and abs(err) < laws.IAS_KI_BAND_KT and standing and not held and not into:
            most = laws.IAS_KI_MAX_FPM / laws.IAS_KI_FPM_PER_KTS
            self.integral = max(-most, min(most, self.integral + err * dt))
            out = base + laws.IAS_KI_FPM_PER_KTS * self.integral
        self.wanted = out
        return max(lo, min(hi, out))
