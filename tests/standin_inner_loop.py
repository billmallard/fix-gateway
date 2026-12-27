#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The stand-in inner loop (FGC1, AER-8479; doc/flight_guidance.md
#  section 3.5).
#
"""A second inner loop from day one: a plain model that flies ILCMD.

The guidance computer's tests run against this, and the same tests run
against ArduPlane SITL in CI (row FGCCI). A test that passes on one and
fails on the other has found something ArduPilot-specific that leaked across
the interface, or a law tuned to one airframe.

Nothing here is a flight model. Heading follows a bank that goes straight
toward the heading error, at a roll rate, clamped to the bank limit; the
altitude follows a vertical speed that moves at a fixed rate toward the
target's. There is no wind, so a track is a heading. Engaged with no
target, it holds the heading and altitude it had, as ArduPlane does on
engage.

``StandIn`` takes a plugin-like ``parent`` (db_read / db_write /
db_get_item / db_callback_add / db_callback_del / log), as an inner-loop
implementation does. A test calls ``step(dt)``, which acts on the requests
on ILCMD, flies ``dt`` seconds and writes the IL* keys. ``takeover(text)``
is a mode the guidance computer did not set (a transmitter's switch, a
failsafe): disengaged, with ``text`` on ILMSG. Engaged and hearing no
ILCMD for ``COMMAND_LOSS_S``, it disengages itself: "Commands stopped".

For the speed protection (FGCSPD), ``power`` gives the model a speed: None,
the default, holds ``tas_kt`` as before. Set (0 idle to 1 full), the speed
seeks the level speed that power gives, ``power x LEVEL_KT``, at
``SPEED_GAIN``, less what a climb takes: a climb at too little power slows,
and at idle the speed holds only in a descent, about 650 fpm at 78 kt. The
inner loop flies the vertical speed asked whatever the speed, as a
pitch-only inner loop does.

For the monitors (FGCMON), ``ILAROLL`` and ``ILAPITCH`` are the model's own
attitude plus ``att_error`` (roll, pitch), a wrong estimate a test plants,
and ``ILDATUM`` is ``datum_drift``: the stand-in flies the pilot's datum, so
it is 0 unless a test plants a drift.

For the out-of-trim sensing (APTRIM1), ``ILPEFF`` is ``out_of_trim``, the
pitch effort a test plants (percent, nose up positive), plus
``turn_effort`` percent per g past 1 in a level turn. It is written while
the stand-in is engaged; released, its servo sits at trim, 0.
"""

import math

from fixgw import inner_loop
from fixgw.inner_loop import BadRequest, COMMAND_LOSS_S, DISENGAGE, ENGAGE, InnerLoop

G_MPS2 = 9.80665
KT_TO_MPS = 0.514444
FT_TO_M = 0.3048


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


class StandIn(InnerLoop):
    """The stand-in inner loop. ``caps`` is what it says it can fly
    (``ILCAPS``); by default what the ArduPlane implementation flies, so a
    mode test sees the same offer from both."""

    NAME = "standin"
    CAPS = ("HDG", "TRK", "ALT", "VS")

    ROLL_RATE = 5.0         # deg/s toward the bank wanted
    BANK_GAIN = 1.0         # deg of bank per deg of heading error
    ALT_GAIN = 4.0          # fpm per ft of altitude error, in ALT
    VS_ACCEL = 300.0        # fpm/s toward the rate wanted
    VS_HOLD_MAX = 1000.0    # fpm, the most ALT asks for
    SPEED_GAIN = 0.02       # 1/s toward the power's level speed (FGCSPD)
    LEVEL_KT = 150.0        # the level speed at full power

    def __init__(self, parent, heading=0.0, alt_ft=0.0, tas_kt=110.0,
                 caps=None, clock_t=0.0):
        self.parent = parent
        self.log = parent.log
        if caps is not None:
            self.CAPS = tuple(caps)
        self.t = clock_t
        self.heading, self.alt_ft, self.tas_kt = heading % 360.0, float(alt_ft), tas_kt
        self.bank = self.vs_fpm = 0.0
        self.roll_cmd = self.pitch_cmd = 0.0
        self.engaged = False
        self.lat = self.vert = None     # the targets held (Target)
        self.foreign = ""               # set by takeover, cleared by ENG
        self.heard = None               # model time of the last ILCMD
        self.att_error = (0.0, 0.0)     # planted: the estimate's error, deg
        self.datum_drift = 0.0          # planted: ILDATUM, ft
        self.power = None               # FGCSPD: None, the speed held
        self.out_of_trim = 0.0          # planted: ILPEFF, percent (APTRIM1)
        self.turn_effort = 0.0          # planted: percent per g past 1
        self._open()

    # ------------------------------------------------------------------
    # The requests
    # ------------------------------------------------------------------
    def _act(self, request):
        if isinstance(request, BadRequest):
            self._say(request.text, self.t)
            return
        if request.verb == ENGAGE:
            self.engaged, self.foreign = True, ""
            return
        if request.verb == DISENGAGE:
            self.engaged, self.lat, self.vert = False, None, None
            return
        if request.verb not in self.CAPS:
            self._say("%s is not available on this inner loop" % request.verb, self.t)
            return
        if request.target.lateral:
            self.lat = request.target
        else:
            self.vert = request.target

    def takeover(self, text):
        """A mode the guidance computer did not set."""
        self.engaged, self.lat, self.vert, self.foreign = False, None, None, text

    # ------------------------------------------------------------------
    # The model
    # ------------------------------------------------------------------
    def step(self, dt):
        for request in self._take():
            self.heard = self.t
            self._act(request)
        self.t += dt
        if self.engaged and self.heard is not None \
                and self.t - self.heard > COMMAND_LOSS_S:
            self.takeover("Commands stopped")
        if self.engaged:
            self._fly(dt)
        self.publish()

    def _fly(self, dt):
        if self.lat is not None:
            deg, limit = self.lat.values
            want = max(-limit, min(limit, self.BANK_GAIN * wrap180(deg - self.heading)))
        else:
            want = 0.0
        self.roll_cmd = want
        roll = self.ROLL_RATE * dt
        self.bank += max(-roll, min(roll, want - self.bank))
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0

        rate = self._rate_wanted()
        dv = self.VS_ACCEL * dt
        self.vs_fpm += max(-dv, min(dv, rate - self.vs_fpm))
        self.alt_ft += self.vs_fpm / 60.0 * dt
        if self.power is not None:
            self._speed(dt)
        self.pitch_cmd = math.degrees(math.atan2(rate / 60.0 * FT_TO_M, v))

    def _speed(self, dt):
        """The speed's energy: toward the power's level speed, less g sin(gamma)."""
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        gamma = math.asin(max(-1.0, min(1.0, self.vs_fpm * FT_TO_M / 60.0 / v)))
        accel = (self.SPEED_GAIN * (self.power * self.LEVEL_KT - self.tas_kt) * KT_TO_MPS
                 - G_MPS2 * math.sin(gamma))
        self.tas_kt = max(1.0, self.tas_kt + accel / KT_TO_MPS * dt)

    @property
    def pitch(self):
        """The model's pitch: what it asks for, while it flies."""
        return self.pitch_cmd if self.engaged else 0.0

    def _hold(self, alt):
        return max(-self.VS_HOLD_MAX, min(self.VS_HOLD_MAX, self.ALT_GAIN * (alt - self.alt_ft)))

    def _rate_wanted(self):
        if self.vert is None:
            return 0.0
        if self.vert.verb == "ALT":
            return self._hold(self.vert.values[0])
        if self.vert.verb == "VS":
            rate, limit = self.vert.values
            gap = limit - self.alt_ft
            # The rate, until holding the limit asks for less: never past it.
            if rate == 0 or gap * rate <= 0 or abs(self.ALT_GAIN * gap) < abs(rate):
                return self._hold(limit)
            return float(rate)
        return 0.0      # IAS: the model has no speed; height holds

    # ------------------------------------------------------------------
    # The keys
    # ------------------------------------------------------------------
    def publish(self):
        if not self.enabled:
            return
        msg = self._said(self.t) or self.foreign
        w = self.parent.db_write
        w("ILENG", self.engaged)
        w("ILLAT", str(self.lat) if self.engaged and self.lat else "")
        w("ILVERT", str(self.vert) if self.engaged and self.vert else "")
        w("ILROLL", round(self.roll_cmd if self.engaged else 0.0, 2))
        w("ILPITCH", round(self.pitch_cmd if self.engaged else 0.0, 2))
        w("ILCAPS", ",".join(self.CAPS))
        w("ILMSG", msg)
        w("ILAROLL", round(self.bank + self.att_error[0], 2))
        w("ILAPITCH", round(self.pitch + self.att_error[1], 2))
        w("ILDATUM", round(self.datum_drift, 1))
        w("ILPEFF", round(self.effort if self.engaged else 0.0, 1))

    @property
    def effort(self):
        """The pitch effort held: the planted out-of-trim, and a turn's."""
        g = 1.0 / max(math.cos(math.radians(self.bank)), 0.1)
        return max(-100.0, min(100.0, self.out_of_trim + self.turn_effort * (g - 1.0)))


class AttitudeFlown(StandIn):
    """Flies ``ATT``. Its flight path is its pitch: no angle of attack."""

    CAPS = ("HDG", "TRK", "ALT", "VS", "ATT")
    hand = True             # the sensors read its pitch engaged or not
    TAU = 1.2               # s, the attitude's lag behind the command

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.att = self.att_at = None
        self.att_cmd = (0.0, 0.0)

    def _act(self, request):
        if getattr(request, "verb", None) == "ATT":
            if self.engaged:
                self.att, self.att_at = request.target.values, self.t
            return
        super()._act(request)
        if getattr(request, "verb", None) in ("ENG", "DISENG"):
            self.att = self.att_at = None

    def step(self, dt):
        if self.engaged and self.att_at is not None \
                and self.t - self.att_at > inner_loop.ATT_LOSS_S:
            self.takeover("Commands stopped")
        super().step(dt)

    def _fly(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        pitch, bank = self.att if self.att is not None else (self.pitch_cmd, self.bank)
        self.att_cmd = (pitch, bank)
        k = min(1.0, dt / self.TAU)
        self.bank += (bank - self.bank) * k
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        self.pitch_cmd += (pitch - self.pitch_cmd) * k      # the model's pitch
        self.vs_fpm = v * math.tan(math.radians(self.pitch_cmd)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt

    def publish(self):
        super().publish()
        if self.enabled and self.engaged:
            self.parent.db_write("ILPITCH", round(self.att_cmd[0], 2))
            self.parent.db_write("ILROLL", round(self.att_cmd[1], 2))
