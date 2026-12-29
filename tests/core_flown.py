#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Our own inner loop's box, flown on ATTSIM1's SR22 from its surfaces
#  (ILOOP2, fix-gateway#721).
#
"""The box (``fixgw.ilbox.host.IlBox``) and its C core, on a model.

``CoreFlown`` stands where the guidance tests' stand-in stands
(``tests.plugins.guidance.test_guidance.Flight``), so the guidance
computer's own modes and laws fly the core. Between them is the real box:
its ``InnerLoop`` plumbing, its X-Plane servo entry and its core, through
ctypes. Only X-Plane is replaced, by ``ModelLink``: X-Plane's datarefs read
from ``SurfaceAirframe`` (ATTSIM1's SR22 with the short period and roll mode
fitted to the servo entry), and its servo entry written to it.

The model steps at the core's 50 Hz; the guidance computer at its own 10 Hz,
on the same clock. ``yoke`` is the pilot's hand (pitch, roll ratios), added
to the servo as X-Plane adds it (XPB-036); ``servos_on`` is X-Plane's own
servos, which take the servo entry away; ``frozen_static`` holds the
altimeter and the VSI where they are, as a blocked static port does.
"""

import functools

from fixgw.ilbox.core import Core, load
from fixgw.ilbox.host import IlBox, OVERRIDE, SERVO_P, SERVO_R, SERVOS_OFF
from fixgw.ilbox.tune import TuneSequence
from tests.sr22_surface import SurfaceAirframe
from tests.standin_inner_loop import KT_TO_MPS

STEP_S = 0.02
_DLL = []


def dll():
    """The core, built once per test run."""
    if not _DLL:
        _DLL.append(load())
    return _DLL[0]


class ModelLink:
    """X-Plane, as the box's ``XplaneServos`` sees it, over a model."""

    def __init__(self, owner):
        self.owner = owner
        self.v, self.at = {}, None
        self.override = 0.0
        self.servo = [0.0, 0.0]
        self.yoke = (0.0, 0.0)
        self.servos_on = False
        self.frozen = None          # (alt, vs) held, or None
        self.silent = False         # X-Plane stops answering
        self.simt = 0.0
        self._simt_read = None

    def poll(self):
        if self.silent:
            return
        air = self.owner.air
        alt, vs = (air.alt_ind, air.vsi_fpm) if self.frozen is None else self.frozen
        self.v = {"pitch": air.pitch, "roll": air.bank, "q": air.q, "p": air.p,
                  "ias": air.ias_kt, "tas_ms": air.tas_kt * KT_TO_MPS, "alt": alt, "vs": vs,
                  "servo_p": self.servo[0] if self.override > 0.5 else 0.0,
                  "servo_r": self.servo[1] if self.override > 0.5 else 0.0,
                  "yoke_p": self.yoke[0], "yoke_r": self.yoke[1],
                  "servos": 1.0 if self.servos_on else 0.0, "override": self.override,
                  "simt": self.simt}
        self.at = self.owner.t

    def sim_dt(self):
        """As ``XplaneServos.sim_dt``: from the newest frame's clock."""
        self.sim_jump = 0.0
        t = self.v.get("simt")
        last, self._simt_read = self._simt_read, t
        if t is None or last is None or t <= last:
            return 0.0
        self.sim_jump = t - last
        return t - last

    def dref(self, name, value):
        if name == OVERRIDE:
            self.override = float(value)
        elif name == SERVO_P and not self.servos_on:
            self.servo[0] = float(value)
        elif name == SERVO_R and not self.servos_on:
            self.servo[1] = float(value)

    def cmnd(self, name):
        if name == SERVOS_OFF:
            self.servos_on = False

    def surfaces(self):
        on = self.override > 0.5 and not self.servos_on
        return (self.yoke[0] + (self.servo[0] if on else 0.0),
                self.yoke[1] + (self.servo[1] if on else 0.0))

    def close(self):
        pass


class CoreFlown:
    """The box on the model, with the stand-in's attributes the guidance
    harness reads. ``level`` is accepted and ignored: the box offers the
    attitude level only."""

    hand = True             # its pitch is the airplane's, engaged or not
    paused = False          # X-Plane paused: its clock and the model stand still

    # ILMON1 (doc/flight_guidance.md 9.13): the box as built declares only
    # SIM, and the guidance computer refuses it at attitude level (Bill,
    # 2026-12-28: no bounds, no attitude of its own). These tests fly the
    # core's mechanics through the guidance computer, so the declaration a
    # conforming box would make is PLANTED on it here, never in the box.
    # A subclass with ``PLANTED = None`` keeps the box's own
    # (test_the_shipped_box_is_refused).
    PLANTED = ("BOUNDS", "LIMITS", "OWNATT", "SIM")

    def __init__(self, parent, heading=0.0, alt_ft=0.0, tas_kt=150.0, level=None, power=1.0,
                 **params):
        self.t = 0.0
        self.air = SurfaceAirframe(tas_kt=tas_kt, heading=heading, alt_ft=alt_ft, power=power)
        self.link = ModelLink(self)
        self.core = Core(dll(), **params)
        self.box = IlBox(parent, self.link, self.core, clock=lambda: self.t)
        if self.PLANTED is not None:
            self.box.MON_WORDS = tuple(self.PLANTED)
        self.link.poll()

    # The stand-in's attributes, read by the harness
    @property
    def enabled(self):
        return self.box.enabled

    @property
    def engaged(self):
        return self.box.engaged

    @property
    def bank(self):
        return self.air.bank

    @property
    def pitch_cmd(self):
        return self.air.pitch

    @property
    def heading(self):
        return self.air.heading

    @property
    def alt_ft(self):
        return self.air.alt_ind

    @property
    def tas_kt(self):
        return self.air.tas_kt

    @property
    def vs_fpm(self):
        return self.air.vsi_fpm

    @vs_fpm.setter
    def vs_fpm(self, fpm):
        """A test that sets the rate starts trimmed on it."""
        self.trim_to(vs_fpm=fpm)

    def trim_to(self, tas_kt=None, vs_fpm=None, alt_ft=None, pitch=None, bank=0.0, power=None):
        """A test's initial condition: trimmed on a path, or at ``pitch`` and
        ``bank`` on it, with the pilot's trim where it was (a hand-over)."""
        air = self.air
        new = SurfaceAirframe(tas_kt=air.tas_kt if tas_kt is None else tas_kt,
                              vs_fpm=air.vs_fpm if vs_fpm is None else vs_fpm,
                              heading=air.heading, pitch=pitch, bank=bank,
                              alt_ft=air.alt_ft if alt_ft is None else alt_ft,
                              power=air.power if power is None else power)
        if pitch is not None:
            new.m_0 = air.m_0       # out of trim: the pilot's trim stays
        self.air = new

    def step(self, dt):
        for _ in range(max(1, int(round(dt / STEP_S)))):
            self.box.tick()
            self.t += STEP_S
            if self.paused:
                continue
            self.air.surfaces(*self.link.surfaces())
            self.air.step(STEP_S)
            self.link.simt += STEP_S

    def publish(self):
        self.link.poll()
        self.box.publish(self.link.v, True, self.t)

    def close(self):
        self.box.close()


def fly_tune(air, core, vy_kias, v_low_kias, v_fast_kias, limit_s=600.0):
    """The tune sequence (``fixgw.ilbox.tune``) flown on ``air`` (a
    ``SurfaceAirframe``, or anything with its attributes) by ``core``, at the
    box's step, hands off: the sequence, finished or stopped."""
    seq = TuneSequence(core, vy_kias, v_low_kias, v_fast_kias)
    t = 0.0
    while not seq.done and t < limit_s:
        x = {"pitch": air.pitch, "roll": air.bank, "q": air.q, "p": air.p, "ias": air.ias_kt,
             "tas_ms": air.tas_kt * KT_TO_MPS, "alt": air.alt_ind, "vs": air.vsi_fpm}
        out = seq.step(x, STEP_S)
        if out is None:
            break
        air.surfaces(*out)
        air.step(STEP_S)
        t += STEP_S
    return seq


# The SR22's speeds for the sequence (KIAS): Vy, the lowest the core flies
# (1.3 Vs1), and Vno, from the SR22 POH. In the model's IAS
# (``tests/sr22_model.py``, TAS over 1.123).
SR22_VY, SR22_V_LOW, SR22_V_FAST = 101.0, 90.0, 177.0


@functools.lru_cache(maxsize=None)
def sr22_tuned():
    """The tune sequence's result on ATTSIM1's SR22 from its surfaces,
    trimmed at the flight tests' 160 KTAS, from scratch: once per run."""
    seq = fly_tune(SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0), Core(dll()),
                   SR22_VY, SR22_V_LOW, SR22_V_FAST)
    return seq.result
