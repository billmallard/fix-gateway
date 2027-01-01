#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  JSBSim's Cessna 172 (c172x), flown from its surfaces: ILOOP3's second
#  airframe (fix-gateway#754, doc/own_inner_loop.md section 7).
#
"""JSBSim's ``c172x``, headless, behind the box as X-Plane's SR22 stands.

JSBSim (LGPL-2.1-or-later, on PyPI with its aircraft) is a full six-degree
flight model: its own aerodynamics, a piston engine and propeller, and the
atmosphere. Nothing in it was fitted to anything of ours, which is the
point: the tune sequence (``fixgw.ilbox.tune``) must find its gains from
its response alone.

- **The surfaces** are the box's: travel -1 to 1, nose up and right wing
  down positive, about the pilot's trim. JSBSim's ``fcs/elevator-cmd-norm``
  is nose down positive, so the elevator goes in negated; its pitch trim
  stays where JSBSim's trim put it, as X-Plane's does under the servo entry.
  JSBSim's trim also sets the aileron and the rudder against the engine's
  torque: that is the pilot's hand, so the aileron goes in on top of it and
  the rudder stays.
- **The instruments**: the attitude, the body rates, the calibrated
  airspeed and the true airspeed are JSBSim's. The altimeter lags the
  height by ``ALT_LAG_S``, and the VSI reads the altimeter's rate, as
  ATTSIM1's SR22 does (``tests/sr22_model.py``).
- **The power** is the throttle JSBSim's trim set, times ``power``.

``C172Flown`` is ``tests.core_flown.CoreFlown`` with this airframe: the
guidance computer's own modes fly the real box and core on it.
"""

import functools
import math
import os

import jsbsim

from fixgw.ilbox.core import Core
from tests.core_flown import CoreFlown, dll, fly_tune

ROOT = os.path.dirname(jsbsim.__file__)
MODEL = "c172p"
DT = 0.01                   # JSBSim's own step: two to the box's 50 Hz
ALT_LAG_S = 1.0
FT_PER_M = 1 / 0.3048
MIXTURE = 0.9

# The profile's speeds (KIAS), from the C172 POH as JSBSim's model is
# written to it: Vy, the lowest the core flies (1.3 Vs1), and Vno.
VY_KIAS = 74.0
V_LOW_KIAS = 62.0
V_FAST_KIAS = 129.0


class C172:
    """The airframe, with ``SurfaceAirframe``'s attributes. Built trimmed
    hands off at the state given (``vs_fpm`` a trimmed climb or descent,
    on the throttle JSBSim's trim sets), or, with ``pitch``, at that pitch
    on that path, out of trim, with ``trim`` (the elevator trim, the
    throttle, the aileron and the rudder) where the pilot left them."""

    def __init__(self, tas_kt=113.0, alt_ft=5000.0, heading=0.0, vs_fpm=0.0, pitch=None,
                 bank=0.0, trim=None, power=1.0):
        f = jsbsim.FGFDMExec(ROOT)
        f.set_debug_level(0)
        f.load_model(MODEL)
        f.set_dt(DT)
        f["ic/h-sl-ft"] = alt_ft
        f["ic/vt-kts"] = tas_kt
        f["ic/psi-true-deg"] = heading
        gamma = math.degrees(math.asin(max(-1.0, min(1.0, vs_fpm / (tas_kt * 101.27)))))
        f["ic/gamma-deg"] = gamma
        f["ic/phi-deg"] = bank
        if pitch is not None:
            f["ic/theta-deg"] = pitch
        f.run_ic()
        f["propulsion/set-running"] = -1
        f["fcs/mixture-cmd-norm"] = MIXTURE
        if trim is None:
            f["fcs/throttle-cmd-norm"] = 0.75
            f["simulation/do_simple_trim"] = 1
            trim = (f["fcs/pitch-trim-cmd-norm"], f["fcs/throttle-cmd-norm"],
                    f["fcs/aileron-cmd-norm"], f["fcs/rudder-cmd-norm"])
        else:
            (f["fcs/pitch-trim-cmd-norm"], f["fcs/throttle-cmd-norm"],
             f["fcs/aileron-cmd-norm"], f["fcs/rudder-cmd-norm"]) = trim
        self.fdm = f
        self.trim = trim
        self._power = power
        self.de = self.da = 0.0
        self.alt_ind = self.alt_ft - self.vs_fpm / 60.0 * ALT_LAG_S    # in step
        self.power = power

    @property
    def power(self):
        return self._power

    @power.setter
    def power(self, k):
        self._power = float(k)
        self.fdm["fcs/throttle-cmd-norm"] = max(0.0, min(1.0, self.trim[1] * self._power))

    def surfaces(self, de, da):
        self.de = max(-1.0, min(1.0, float(de)))
        self.da = max(-1.0, min(1.0, float(da)))

    def step(self, dt):
        f = self.fdm
        f["fcs/elevator-cmd-norm"] = -self.de
        f["fcs/aileron-cmd-norm"] = self.trim[2] + self.da
        for _ in range(max(1, int(round(dt / DT)))):
            f.run()
            self.alt_ind += (self.alt_ft - self.alt_ind) * (1.0 - math.exp(-DT / ALT_LAG_S))

    def __getitem__(self, prop):
        return self.fdm[prop]

    pitch = property(lambda self: self.fdm["attitude/theta-deg"])
    bank = property(lambda self: self.fdm["attitude/phi-deg"])
    heading = property(lambda self: self.fdm["attitude/psi-deg"] % 360.0)
    q = property(lambda self: math.degrees(self.fdm["velocities/q-rad_sec"]))
    p = property(lambda self: math.degrees(self.fdm["velocities/p-rad_sec"]))
    ias_kt = property(lambda self: self.fdm["velocities/vc-kts"])
    tas_kt = property(lambda self: self.fdm["velocities/vtrue-kts"])
    alt_ft = property(lambda self: self.fdm["position/h-sl-ft"])
    vs_fpm = property(lambda self: self.fdm["velocities/h-dot-fps"] * 60.0)
    load = property(lambda self: self.fdm["accelerations/Nz"])
    alpha_deg = property(lambda self: self.fdm["aero/alpha-deg"])

    @property
    def vsi_fpm(self):
        """What the VSI reads: the rate of the altimeter, which lags."""
        return (self.alt_ft - self.alt_ind) / ALT_LAG_S * 60.0


class C172Flown(CoreFlown):
    """The box on JSBSim's c172. ``tas_kt`` is true airspeed; ``alt_ft``
    defaults to the c172's cruise height."""

    def __init__(self, parent, heading=0.0, alt_ft=5000.0, tas_kt=113.0, level=None, power=1.0,
                 **params):
        self._air = C172(tas_kt=tas_kt, alt_ft=alt_ft, heading=heading, power=power)
        super().__init__(parent, heading=heading, alt_ft=alt_ft, tas_kt=tas_kt, power=power,
                         **params)

    @property
    def air(self):
        return self._air

    @air.setter
    def air(self, value):
        """``CoreFlown`` builds an SR22 here; the c172 stays."""

    def trim_to(self, tas_kt=None, vs_fpm=None, alt_ft=None, pitch=None, bank=0.0, power=None):
        air = self._air
        kw = dict(tas_kt=air.tas_kt if tas_kt is None else tas_kt,
                  alt_ft=air.alt_ft if alt_ft is None else alt_ft, heading=air.heading,
                  vs_fpm=air.vs_fpm if vs_fpm is None else vs_fpm, bank=bank,
                  power=air.power if power is None else power)
        if pitch is not None:
            kw.update(pitch=pitch, trim=air.trim)     # out of trim: the pilot's trim stays
        self._air = C172(**kw)


@functools.lru_cache(maxsize=None)
def tuned():
    """The tune sequence's result on a fresh c172 at its cruise, flown once
    per test run: the sequence's own gains, no hand edits."""
    seq = fly_tune(C172(), Core(dll()), VY_KIAS, V_LOW_KIAS, V_FAST_KIAS)
    return seq.result
