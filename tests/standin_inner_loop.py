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

**Both levels** (ATTKEYS1; doc/flight_guidance.md 3.6.3). ``level`` is
``"target"``, the default, or ``"attitude"``: then it offers ``PATT`` and
``RATT`` as well, flies ``ILPCMD`` and ``ILRCMD`` through
``InnerLoop._attitude`` (the pair taken on the ``ILRCMD`` write, the age
and the release shared with every gateway-hosted provider), and holds the
targets without flying them, as its bounds: the command goes through
``InnerLoop._bounded`` (section 9.11) on the model's own state. The attitude follows the command with a
first-order lag, ``TAU``, and the flight path is the pitch: no angle of
attack. Every mode test runs at both levels.
"""

import math

from fixgw.inner_loop import (ATTITUDE, BANK_MAX, BOUNDS, COMMAND_LOSS_S, DISENGAGE, ENGAGE,
                              INERTIAL_V, LIMITS, OLD, OWN_ATT, PITCH_ATT, PITCH_MAX, ROLL_ATT, SIM,
                              TARGET, BadRequest, InnerLoop, Own, levels)

G_MPS2 = 9.80665
KT_TO_MPS = 0.514444
FT_TO_M = 0.3048


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


class StandIn(InnerLoop):
    """The stand-in inner loop. ``caps`` is what it says it can fly
    (``ILCAPS``); by default what the ArduPlane implementation flies, so a
    mode test sees the same offer from both, and at ``level`` "attitude"
    ``IAS``, ``PATT`` and ``RATT`` besides, as X-Plane's inner loop offers
    them."""

    NAME = "standin"
    CAPS = ("HDG", "TRK", "ALT", "VS")
    LEVEL = TARGET
    hand = False            # the sensors read its pitch only while engaged
    TAU = 1.2               # s, the attitude's lag behind the command

    ROLL_RATE = 5.0         # deg/s toward the bank wanted
    BANK_GAIN = 1.0         # deg of bank per deg of heading error
    BANK_FLOWN = 1.0        # at attitude level, deg of bank flown per deg
                            # commanded: 1 is a sound servo (a fault model's)
    ALT_GAIN = 4.0          # fpm per ft of altitude error, in ALT
    VS_ACCEL = 300.0        # fpm/s toward the rate wanted
    VS_HOLD_MAX = 1000.0    # fpm, the most ALT asks for
    SPEED_GAIN = 0.02       # 1/s toward the power's level speed (FGCSPD)
    LEVEL_KT = 150.0        # the level speed at full power

    def __init__(self, parent, heading=0.0, alt_ft=0.0, tas_kt=110.0,
                 caps=None, clock_t=0.0, level=None, mon=None):
        self.parent = parent
        self.log = parent.log
        if level is not None:
            self.LEVEL = level
        if caps is not None:
            self.CAPS = tuple(caps)
        elif self.LEVEL == ATTITUDE:
            # IAS too, as the attitude-level providers offer it (ILOOP5).
            self.CAPS = tuple(c for c in self.CAPS if c not in ("IAS", PITCH_ATT, ROLL_ATT)) \
                + ("IAS", PITCH_ATT, ROLL_ATT)
        self.levels = levels(",".join(self.CAPS))
        if self.levels.pitch == ATTITUDE:
            self.hand = True    # its pitch is the airplane's, engaged or not
        self.mon = mon          # ILMON as a test plants it; None, as built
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
        self.since = None               # model time of the last ENG
        self.att = None                 # the attitude command flown: (pitch, bank)
        self.att_cmd = (0.0, 0.0)       # what it flies at attitude level, as flown
        self.att_old = False            # the command is old: flown as the last
        self.load = 1.0                 # the normal load factor its rate of climb and bank make (ANORM)
        self._open()

    def _now(self):
        return self.t

    def own(self):
        """Its own state for the bounds (section 9.11): the model's. No
        wind, so the track is the heading; the air-data check's reference
        is the model's own vertical speed (``geo_fpm``)."""
        return Own(self.alt_ft, self.vs_fpm, self.heading, self.heading,
                   self.pitch_cmd, self.bank, self.tas_kt, self.geo_fpm)

    @property
    def geo_fpm(self):
        """The vertical speed no air pressure moves: here the model's, the
        same as its VS. A test freezes the VS alone to block the static."""
        return self.vs_fpm

    @property
    def MON_WORDS(self):
        """ILMON1 (section 9.13): a model, so a simulator's; flying attitude,
        9.11's bounds and limits through the shared ``_bounded``, its own
        attitude (``ILAROLL`` and ``ILAPITCH`` are its own state plus a
        planted ``att_error``, apart from the sensors a test writes, so the
        two can disagree), and the air-data check against the model's own
        rate (``geo_fpm``). A test plants another declaration with ``mon``:
        ``()`` declares nothing."""
        if self.mon is not None:
            return tuple(self.mon)
        if levels(",".join(self.CAPS)).attitude:
            return (BOUNDS, LIMITS, OWN_ATT, INERTIAL_V, SIM)
        return (SIM,)

    def offer(self, caps):
        """What it offers from now on (``ILCAPS``): a test's change of
        level. It flies the new level from its next ENG."""
        self.CAPS = tuple(caps)
        if levels(",".join(self.CAPS)).attitude:
            self._listen_attitude()

    # ------------------------------------------------------------------
    # The requests
    # ------------------------------------------------------------------
    def _act(self, request):
        if isinstance(request, BadRequest):
            self._say(request.text, self.t)
            return
        if request.verb == ENGAGE:
            self.engaged, self.foreign, self.since = True, "", self.t
            self.levels = levels(",".join(self.CAPS))
            self.att, self.att_old = None, False
            self.att_cmd = (self.pitch_cmd, self.bank)      # held until the first command
            self._bounds_start(self.own(), self.t, self.levels)
            return
        if request.verb == DISENGAGE:
            self.engaged, self.lat, self.vert = False, None, None
            self.att, self.att_old = None, False
            return
        if request.verb not in self.CAPS:
            self._say("%s is not available on this inner loop" % request.verb, self.t)
            return
        if request.target.lateral:
            self.lat = request.target
        else:
            self.vert = request.target

    def takeover(self, text):
        """A mode the guidance computer did not set. Its text is the newest
        on ILMSG: a message still held from before is dropped."""
        self.engaged, self.lat, self.vert, self.foreign = False, None, None, text
        self.msg = ""
        self.att, self.att_old = None, False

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
        if self.engaged and self.levels.attitude:
            a = self._attitude(self.since, self.t)
            if a.release:
                self.takeover(a.why)
            elif a.pitch is not None:
                pitch, bank, why = self._bounded(a, self.lat, self.vert, self.own(), self.t)
                if why:
                    self.takeover(why)
                else:
                    self.att, self.att_old = (pitch, bank), a.why == OLD
        vs0 = self.vs_fpm
        if self.engaged:
            self._fly(dt)
        self._load_from(vs0, dt)
        self.publish()

    def _load_from(self, vs0, dt):
        """The normal load factor a body-axis accelerometer reads: cos(pitch)
        in unaccelerated flight, and n cos(bank) = cos(pitch) + a / (g
        cos(pitch)) with a the vertical acceleration. Its path is not its
        pitch (VS is V tan(pitch)), so the pitch, which the sensors read,
        sets it."""
        if dt > 0:
            a = (self.vs_fpm - vs0) * FT_TO_M / 60.0 / dt
            c = math.cos(math.radians(self.pitch))
            self.load = (c + a / (G_MPS2 * c)) / max(math.cos(math.radians(self.bank)), 0.1)

    def _fly(self, dt):
        if self.levels.roll == ATTITUDE:
            self._roll_attitude(dt)
        else:
            self._roll_target(dt)
        if self.levels.pitch == ATTITUDE:
            self._pitch_attitude(dt)
        else:
            self._pitch_target(dt)

    def _turn(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0

    def _roll_attitude(self, dt):
        """The bank follows ILRCMD with a lag; before the first command, it
        holds the bank it had."""
        bank = self.att[1] if self.att is not None else self.att_cmd[1]
        bank = max(-BANK_MAX, min(BANK_MAX, bank))
        self.att_cmd = (self.att_cmd[0], bank)
        self.roll_cmd = bank
        self.bank += (self.BANK_FLOWN * bank - self.bank) * min(1.0, dt / self.TAU)
        self._turn(dt)

    def _pitch_attitude(self, dt):
        """The pitch follows ILPCMD with a lag, and the flight path is the
        pitch; before the first command, it holds the pitch it had."""
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        pitch = self.att[0] if self.att is not None else self.att_cmd[0]
        pitch = max(-PITCH_MAX, min(PITCH_MAX, pitch))
        self.att_cmd = (pitch, self.att_cmd[1])
        self.pitch_cmd += (pitch - self.pitch_cmd) * min(1.0, dt / self.TAU)  # the model's pitch
        self.vs_fpm = v * math.tan(math.radians(self.pitch_cmd)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt
        if self.power is not None:
            self._speed(dt)

    def _roll_target(self, dt):
        if self.lat is not None:
            deg, limit = self.lat.values
            want = max(-limit, min(limit, self.BANK_GAIN * wrap180(deg - self.heading)))
        else:
            want = 0.0
        self.roll_cmd = want
        roll = self.ROLL_RATE * dt
        self.bank += max(-roll, min(roll, want - self.bank))
        self._turn(dt)

    def _pitch_target(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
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
        """The model's pitch: what it asks for, while it flies; at attitude
        level, the airplane's, engaged or not."""
        return self.pitch_cmd if self.engaged or self.hand else 0.0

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
        # At attitude level, the command as flown, every cycle (3.6.1).
        roll = self.att_cmd[1] if self.levels.roll == ATTITUDE else self.roll_cmd
        pitch = self.att_cmd[0] if self.levels.pitch == ATTITUDE else self.pitch_cmd
        w("ILROLL", round(roll if self.engaged else 0.0, 2))
        w("ILPITCH", round(pitch if self.engaged else 0.0, 2))
        w("ILCAPS", ",".join(self.CAPS))
        w("ILMSG", msg or (OLD if self.engaged and self.att_old else ""))
        w("ILAROLL", round(self.bank + self.att_error[0], 2))
        w("ILAPITCH", round(self.pitch + self.att_error[1], 2))
        w("ILDATUM", round(self.datum_drift, 1))
        w("ILPEFF", round(self.effort if self.engaged else 0.0, 1))
        w("ILMON", ",".join(self.MON_WORDS))

    @property
    def effort(self):
        """The pitch effort held: the planted out-of-trim, and a turn's."""
        g = 1.0 / max(math.cos(math.radians(self.bank)), 0.1)
        return max(-100.0, min(100.0, self.out_of_trim + self.turn_effort * (g - 1.0)))


class AttitudeFlown(StandIn):
    """The stand-in at attitude level, ``StandIn(level="attitude")``: it
    flies ``ILPCMD`` and ``ILRCMD``. Its flight path is its pitch: no angle
    of attack."""

    LEVEL = ATTITUDE
