#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  A fast aircraft model for the guidance laws (ATTSIM1, fix-gateway#774).
#
"""X-Plane's SR22 on its own servos, as a point mass with a speed, fitted to
two recordings: ATTPROBE1's flight 1 and ATTX1's flight
(``doc/evidence/attsim1/``, where ``fit.py`` derives every number below and
``README.md`` sets the model against both recordings).

It is the second stand-in for an inner loop at attitude level: what
``AttitudeFlown`` lacks is an angle of attack and a speed, so a law that
flies a rate while the speed changes, or that trades the two, can be wrong
here as it is in X-Plane. It is a test fixture, not a flight model, and not
the synthetic navigation tier (``fixgw.sim``).

What it is:

- **The attitude** is X-Plane's servo, from the next 10 Hz cycle: the
  commanded pitch on a first-order lag (``PITCH_TAU_S``), the bank on a
  second-order one (``ROLL_WN``, ``ROLL_ZETA``) that settles ``BANK_PAST``
  beyond the command. X-Plane went 1.7 deg past a 25 deg bank at the end of
  a shaped roll-in (XPB-034); a lag that does not overshoot cannot show it.
- **The trim** is X-Plane's electric trim, which ran by itself through both
  recordings. It is perfect here: a pitch error that grew with the speed off
  the trimmed speed was tried in the fit, and its best size was none.
- **The lift** is linear in the angle of attack, the pitch less the flight
  path angle: ``n = LIFT_K * V**2 * (alpha - ALPHA0)``, V in m/s.
- **The speed**, on the throttle left where it was (0.58), is the thrust
  less the drag less the climb: ``dV/dt = THRUST_A / V - DRAG_B * V**2 -
  DRAG_C * n**2 / V**2 - g sin(gamma)``.

What it is not: the altitude band (one density, the recordings' 7,200 to
8,100 ft), wind, sideslip, a stall, a second airframe. A test may plant a
vertical gust, ``gust`` (m/s, up; APMON1's turbulence): it adds its angle to
the angle of attack, and the lift does the rest. It never moves the height
by itself. **The throttle** is
the recordings' 0.58 unless a test sets the stand-in's ``power`` (0 idle to
1 full, ATTBOUND1): then the thrust runs linearly from ``IDLE_THRUST_A`` at
idle to ``THRUST_A`` at ``THROTTLE_FIT``, and on past it. Idle is negative:
a constant-speed prop windmilling, fitted so the model's best glide is the
SR22 POH's 8.8:1 (AERO on AER-9204; with no thrust at all the polar glides
at 14.4:1). The recordings never moved the throttle, so the line between
the two is an assumption, not a fit. At idle the model sinks about 1,120
fpm at 78 kt. The altitude is the altimeter's: the recordings' altimeter
and their geometric height parted by up to 60 fpm in X-Plane's weather, and
the model has only one. IAS is TAS over ``TAS_PER_IAS``.
"""

import math
from fixgw.plugins.xplane.inner import XplaneInner
from tests.standin_inner_loop import FT_TO_M, G_MPS2, KT_TO_MPS, AttitudeFlown

# Fitted (doc/evidence/attsim1/fit.py).
PITCH_TAU_S = 2.1               # ATTPROBE1's +/-3 deg pitch steps
ROLL_WN = 1.25                  # rad/s; ATTPROBE1's +/-15 deg bank steps,
ROLL_ZETA = 0.6                 # and ATTX1's turns
BANK_PAST = 0.03                # the bank settles this fraction past the command
LIFT_K = 0.002374               # n per (m/s)^2 per radian of alpha
ALPHA0_DEG = -3.95              # pitch less flight path at zero lift
THRUST_A = 94.95                # m^2/s^3: power over mass, throttle 0.58
THROTTLE_FIT = 0.58             # the throttle THRUST_A was fitted at
IDLE_THRUST_A = -24.43          # m^2/s^3 at idle: the best glide 8.8:1 (POH)
                                # on this polar, the speed swept for the best
DRAG_B = 1.238e-4               # 1/m: parasite
DRAG_C = 942.6                  # m^3/s^4: induced, at n = 1
TAS_PER_IAS = 1.123             # the recordings' 7,200 to 8,100 ft
ALT_LAG_S = 1.0                 # the altimeter, and so the VSI, behind the height

SUBSTEP_S = 0.02
N_MAX = 3.8                     # the normal category's limit: the lift saturates


class Airframe:
    """The model's state and its equations, with no inner-loop plumbing, so
    the fit and the replay drive the same code the tests do."""

    def __init__(self, tas_kt=150.0, pitch=None, bank=0.0, vs_fpm=0.0,
                 heading=0.0, alt_ft=7800.0):
        self.v = tas_kt * KT_TO_MPS
        self.gamma = math.asin(max(-1.0, min(1.0, vs_fpm * FT_TO_M / 60.0 / self.v)))
        if pitch is None:       # trimmed: the pitch that holds this path
            pitch = math.degrees(self.gamma + self.level_alpha(self.v, math.cos(self.gamma)))
        self.pitch, self.bank, self.roll_rate = float(pitch), float(bank), 0.0
        self.heading, self.alt_ft = heading % 360.0, float(alt_ft)
        self.alt_ind = self.alt_ft - self.vs_fpm / 60.0 * ALT_LAG_S    # in step
        self.cmd = (self.pitch, self.bank / (1.0 + BANK_PAST))
        self.power = None               # the throttle, 0 to 1; None: THROTTLE_FIT
        self.gust = 0.0                 # a planted vertical gust, m/s up

    @staticmethod
    def level_alpha(v, n=1.0):
        return n / (LIFT_K * v * v) + math.radians(ALPHA0_DEG)

    @property
    def tas_kt(self):
        return self.v / KT_TO_MPS

    @property
    def ias_kt(self):
        return self.tas_kt / TAS_PER_IAS

    @property
    def vs_fpm(self):
        return self.v * math.sin(self.gamma) / FT_TO_M * 60.0

    @property
    def vsi_fpm(self):
        """What the VSI reads: the rate of the altimeter, which lags."""
        return (self.alt_ft - self.alt_ind) / ALT_LAG_S * 60.0

    @property
    def alpha_deg(self):
        return self.pitch - math.degrees(self.gamma) + math.degrees(math.atan2(self.gust, self.v))

    @property
    def load(self):
        alpha = math.radians(self.alpha_deg) - math.radians(ALPHA0_DEG)
        return max(-N_MAX, min(N_MAX, LIFT_K * self.v * self.v * alpha))

    def command(self, pitch, bank):
        """Held until the next: X-Plane flies the last command written."""
        self.cmd = (float(pitch), float(bank))

    def step(self, dt):
        n = max(1, int(math.ceil(dt / SUBSTEP_S - 1e-9)))
        for _ in range(n):
            self._integrate(dt / n)

    def _integrate(self, h):
        pitch_cmd, bank_cmd = self.cmd
        self.pitch += (pitch_cmd - self.pitch) * (1.0 - math.exp(-h / PITCH_TAU_S))
        self.roll_rate += (ROLL_WN * ROLL_WN * (bank_cmd * (1.0 + BANK_PAST) - self.bank)
                           - 2.0 * ROLL_ZETA * ROLL_WN * self.roll_rate) * h
        self.bank += self.roll_rate * h

        v, gamma, n = self.v, self.gamma, self.load
        phi = math.radians(self.bank)
        self.gamma += G_MPS2 / v * (n * math.cos(phi) - math.cos(gamma)) * h
        thrust = THRUST_A if self.power is None else (
            IDLE_THRUST_A + (THRUST_A - IDLE_THRUST_A) * self.power / THROTTLE_FIT)
        self.v = max(20.0, v + (thrust / v - DRAG_B * v * v - DRAG_C * n * n / (v * v)
                                - G_MPS2 * math.sin(gamma)) * h)
        self.heading = (self.heading + math.degrees(
            G_MPS2 * n * math.sin(phi) / (v * math.cos(gamma))) * h) % 360.0
        self.alt_ft += v * math.sin(gamma) / FT_TO_M * h
        self.alt_ind += (self.alt_ft - self.alt_ind) * (1.0 - math.exp(-h / ALT_LAG_S))


class SR22Fitted(AttitudeFlown):
    """``AttitudeFlown``'s requests and keys over ``Airframe``: the inner
    loop flies ``ILPCMD`` and ``ILRCMD`` with X-Plane's servos, and the airplane's pitch,
    speed and rate come from its lift and drag. Like X-Plane, it holds the
    last command until it hears another or lets go. It states what
    X-Plane's inner loop states to the guidance computer (ATTLAW1): its
    capture lag and the bank it flies past a command."""

    CAPTURE_LAG_S = XplaneInner.CAPTURE_LAG_S
    BANK_OVERSHOOT = XplaneInner.BANK_OVERSHOOT

    def __init__(self, *a, **kw):
        self.air = None
        super().__init__(*a, **kw)
        self.air = Airframe(tas_kt=self.tas_kt, heading=self.heading, alt_ft=self.alt_ft)
        self._sync()

    @property
    def vs_fpm(self):
        """The VSI, as the sensors read it; ``air.vs_fpm`` is the height's rate."""
        return self.air.vsi_fpm if self.air is not None else 0.0

    @property
    def geo_fpm(self):
        """The height's own rate, which the VSI lags: the inertial reference."""
        return self.air.vs_fpm if self.air is not None else 0.0

    @vs_fpm.setter
    def vs_fpm(self, fpm):
        """A test that sets the rate (``Flight(vs=...)``) starts trimmed on it."""
        if self.air is not None:
            self.trim_to(vs_fpm=fpm)

    @property
    def load(self):
        """The aerodynamic normal load factor, as an accelerometer reads it."""
        return self.air.load if self.air is not None else 1.0

    @load.setter
    def load(self, n):
        pass                # the airframe's own

    def _load_from(self, vs0, dt):
        pass

    def _sync(self):
        air = self.air
        self.pitch_cmd, self.bank = air.pitch, air.bank       # the harness reads these
        self.heading, self.alt_ft, self.tas_kt = air.heading, air.alt_ind, air.tas_kt

    def trim_to(self, tas_kt=None, vs_fpm=None, alt_ft=None, pitch=None, bank=0.0):
        """A test's initial condition: trimmed on a path, or at ``pitch`` and
        ``bank`` with that path (a hand-over, out of trim)."""
        air = self.air
        self.air = Airframe(tas_kt=air.tas_kt if tas_kt is None else tas_kt,
                            vs_fpm=air.vs_fpm if vs_fpm is None else vs_fpm,
                            heading=air.heading, pitch=pitch, bank=bank,
                            alt_ft=air.alt_ft if alt_ft is None else alt_ft)
        self._sync()

    def step(self, dt):
        self.air.power = self.power
        super().step(dt)
        if not self.engaged:            # the pilot's hands: the last attitude
            self.air.step(dt)
            self._sync()

    def _fly(self, dt):
        if self.att is not None:
            self.att_cmd = self.att
        else:       # engaged on targets only: hold the attitude it has
            self.att_cmd = (self.air.pitch, self.air.bank / (1.0 + BANK_PAST))
        self.air.command(*self.att_cmd)
        self.air.step(dt)
        self._sync()
