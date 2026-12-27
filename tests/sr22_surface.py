#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ATTSIM1's SR22 (tests/sr22_model.py) flown from its surfaces, for our own
#  inner loop's core (ILOOP2, fix-gateway#721).
#
"""ATTSIM1's ``Airframe``, with the attitude from an elevator and an aileron.

ATTSIM1's model flies a commanded attitude, as X-Plane's servos do. Our core
drives the surfaces, so here the pitch and the bank come from a short period
and a roll mode fitted to X-Plane's servo entry: ATTPROBE1's flight 2, the
``servo2`` step (``doc/evidence/iloop2/fit_surface.py`` derives the numbers
and checks them against the recording). The lift, the drag, the speed and
the flight path are ATTSIM1's unchanged.

- **The surfaces** are X-Plane's total ratios, -1 to 1, the servo plus the
  pilot's yoke (XPB-036), nose up and right wing down positive.
- **The trim** is the pilot's, set where the test starts the airplane, and
  it does not move: under the servo entry X-Plane's trim stays put (XPB-036).
  ``M_0`` and ``L_0`` hold it.
- **The fit's reach**: 154 to 168 KTAS, pitch ratios -0.12 to +0.06, roll
  ratios within 0.012. The roll effectiveness is the weakest number (the
  fit's r-squared is 0.43). Outside that band the model extrapolates.

What it is not: everything ATTSIM1's model is not, plus a servo's own lag
(the core's rate limit stands for it) and any coupling of roll into pitch
beyond the turn's lift.
"""

import math

from tests.sr22_model import ALPHA0_DEG, ALT_LAG_S, DRAG_B, DRAG_C, LIFT_K, THRUST_A, Airframe
from tests.standin_inner_loop import FT_TO_M, G_MPS2

# Fitted (doc/evidence/iloop2/fit_surface.py), per V0 = 70 m/s.
V0 = 70.0
M_ALPHA = -17.09            # deg/s^2 per deg of alpha
M_DE = 263.26               # deg/s^2 per unit of pitch ratio
M_Q = -1.752                # 1/s
L_DA = 208.63               # deg/s^2 per unit of roll ratio
L_P = -2.368                # 1/s


class SurfaceAirframe(Airframe):
    """``Airframe`` with ``de`` and ``da`` in, and ``q`` and ``p`` out.
    Built trimmed, hands off (``de = da = 0``), at the state given."""

    def __init__(self, *a, power=1.0, **kw):
        super().__init__(*a, **kw)
        self.q = self.p = 0.0
        self.de = self.da = 0.0
        self.power = power      # thrust over the fitted throttle's (0.58); not fitted
        self.trim_here()

    def trim_here(self):
        """The pilot's trim: the airplane holds its present alpha with the
        elevator at 0, and no roll moment with the aileron at 0."""
        self.m_0 = -M_ALPHA * self.alpha_deg
        self.l_0 = 0.0

    def surfaces(self, de, da):
        self.de = max(-1.0, min(1.0, float(de)))
        self.da = max(-1.0, min(1.0, float(da)))

    def _integrate(self, h):
        v, gamma, n = self.v, self.gamma, self.load
        w, u = (v / V0) ** 2, v / V0
        phi = math.radians(self.bank)
        self.q += (w * (M_ALPHA * self.alpha_deg + M_DE * self.de + self.m_0) + u * M_Q * self.q) * h
        self.p += (w * (L_DA * self.da + self.l_0) + u * L_P * self.p) * h
        # Euler rates from the body rates, in a coordinated turn: the turn's
        # own pitch rate is psi_dot sin(phi), so a level turn needs q.
        psi_dot = G_MPS2 * n * math.sin(phi) / (v * math.cos(gamma))
        cphi = max(0.05, math.cos(phi))
        self.pitch += (self.q - math.degrees(psi_dot) * math.sin(phi)) / cphi * h \
            if abs(self.bank) < 87.0 else self.q * h
        self.bank += self.p * h
        self.gamma += G_MPS2 / v * (n * math.cos(phi) - math.cos(gamma)) * h
        self.v = max(20.0, v + (self.power * THRUST_A / v - DRAG_B * v * v - DRAG_C * n * n / (v * v)
                                - G_MPS2 * math.sin(gamma)) * h)
        self.heading = (self.heading + math.degrees(psi_dot) * h) % 360.0
        self.alt_ft += v * math.sin(gamma) / FT_TO_M * h
        self.alt_ind += (self.alt_ft - self.alt_ind) * (1.0 - math.exp(-h / ALT_LAG_S))


def lift_alpha_deg(v, n=1.0):
    """The alpha that gives load ``n`` at ``v`` m/s, in the model's terms."""
    return math.degrees(n / (LIFT_K * v * v)) + ALPHA0_DEG
