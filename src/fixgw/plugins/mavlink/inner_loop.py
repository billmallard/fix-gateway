#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ArduPlane as the inner loop (FGC1, AER-8479; doc/flight_guidance.md
#  sections 3.4 and 8).

"""ArduPlane behind the inner-loop interface (``fixgw.inner_loop``).

With ``inner_loop: true`` in ``connections/mavlink.yaml`` the MAVLink plugin
flies what the guidance computer asks on ``ILCMD``. It is never an autopilot
source and writes no ``AP*`` key (FGCSRC retired its AFC7 adapter). Everything
ArduPilot-specific stays in this file, per AFC8 and AFC8b's measurements:

- ``ENG`` is GUIDED, ``DISENG`` is MANUAL. The plugin never arms or disarms
  (AFC7b, Bill's ruling): disarmed, ``ENG`` is refused. The release that
  protects the pilot is the clutch driver's (section 9.5), not this mode
  change.
- ``HDG d b`` and ``TRK d b`` are ``GUIDED_CHANGE_HEADING``, HEADING or
  COURSE_OVER_GROUND, param3 = ``g * tan(b)``. Never param3 = 0: that is a
  0.3 deg bank (AFC8, item 1); the interface refuses a zero bank.
- ``ALT a`` is ``GUIDED_CHANGE_ALTITUDE``, param3 = 0, AMSL in ArduPlane's
  own datum, never relative to home (AFC8b: z = 0 after an air start is
  DENIED). The indicated altitude converts through the filtered datum offset
  (``DatumOffset``, section 3.1): EFIS ``ALT`` minus ArduPlane's
  ``GLOBAL_POSITION_INT`` altitude. With ``ALT`` old, bad or failed, the
  last target in ArduPlane's datum is held and never recomputed: a changed
  altitude is refused until ``ALT`` is back.
- ``VS r a`` is the same command, its target moved ahead at r every 0.5 s
  from ArduPlane's altitude when the rate starts, and stopped at a;
  param3 = 0, never ArduPlane's own rate, which creeps (AFC8, item 2).
- ``IAS`` is not offered (``ILCAPS`` is ``HDG,TRK,ALT,VS``): AFC8 never
  probed ``GUIDED_CHANGE_SPEED``, and THR0 decides it (section 4.7).

**The throttle.** In every AFC8b segment ArduPlane held the throttle; in a GA
installation the pilot does. So before it flies anything, the inner loop
reads ``SERVO1_FUNCTION`` to ``SERVO16_FUNCTION`` (and 17 to 32 where the
controller has them), and refuses to run while any output is a throttle, a
motor, the ignition or the starter: ``ILCAPS`` is empty, ``ILMSG`` names the
output, and nothing is sent. An output found later disengages it.

**What it reports.** The state is written only while the last fixed-wing
heartbeat is at most ``HOLD_S`` old; when the link stops, the keys go old by
their tol. ``ILENG`` is true while the heartbeat reports GUIDED entered at
our ``ENG`` and not left since. Any other mode after that (the transmitter's
switch, a failsafe) is not ours: ``ILENG`` false, the targets dropped, and
``ILMSG`` "ArduPlane mode FBWA" until the next ``ENG`` or ``DISENG``. The
plugin never re-commands GUIDED over such a change. ``ILROLL`` and
``ILPITCH`` are ``NAV_CONTROLLER_OUTPUT``'s ``nav_roll`` and ``nav_pitch``,
written while that message is fresh.

**For the monitors** (FGCMON). ``ILAROLL`` and ``ILAPITCH`` are ArduPlane's
own attitude, ``ATTITUDE``'s roll and pitch, written while that message is
fresh and never before the first one: a 0 at connect would read as a level
airplane (section 7.2's first-message rule). The plugin writes them whatever
its ``ahrs`` option says, and never ``ROLL`` or ``PITCH`` for them: the
guidance computer compares the two (``AP MISCOMPARE``). ``ILDATUM`` is the
datum offset's ``distance``, from the first offset on.

**For the out-of-trim sensing** (APTRIM1, section 9.9). ``ILPEFF`` is the
elevator output (``SERVOn_FUNCTION`` 19, the lowest such output) from
``SERVO_OUTPUT_RAW``, as a percent of its travel from ``SERVOn_TRIM``: toward
``SERVOn_MAX`` positive, toward ``SERVOn_MIN`` negative, the sign flipped
when ``SERVOn_REVERSED`` is set. That is ArduPlane's own scaled elevator
output, whose positive is nose up (``SRV_Channel::pwm_from_angle``): on
2026-12-25 the SR22 held 1288 us against a 1500 us trim, -53%, while X-Plane's
trim sat near full nose up. It is written while that message is fresh and
the four parameters are read; an elevon or V-tail controller has no output
19, so writes none, and the guidance computer has no AP TRIM.

**The echo** (section 7.1), as read from ArduPlane 4.7.2 SITL in SITLAP1:

- ``ILVERT`` is read back. ``NAV_CONTROLLER_OUTPUT.alt_error`` is the
  altitude target ArduPlane is flying less its altitude, so that target is
  ``GLOBAL_POSITION_INT.alt`` plus ``alt_error`` (a GUIDED_CHANGE_ALTITUDE
  to 114.93 m read back as 115.05 m, then 114.94 m). When it is within
  20 ft of the target sent (the ramp's point for ``VS``), ``ILVERT`` is the
  request; otherwise it is ``ALT <ft>``, what ArduPlane is flying, made
  indicated, which the guidance computer reads as not taken. With no fresh
  ``alt_error`` it is ``""``.
- ``ILLAT`` is the target sent: nothing echoes it. ``target_bearing`` (and
  ``nav_bearing``) is the bearing to GUIDED's location, not the heading
  asked for, and ``POSITION_TARGET_GLOBAL_INT`` stays at the altitude
  GUIDED was entered at. So a heading taken and not flown (AFC8's
  param3 = 0, acknowledged with result 0 and flown at a ``nav_roll`` of
  0.3 deg) is caught only by the guidance computer's response check
  (section 7.2), as the brief allows.

**Command loss** (SITLAP1). ArduPlane holds its last target in GUIDED with
no timeout (AFC8). The guidance computer rewrites ``ILCMD`` at 2 Hz while
engaged, so engaged, or asked to engage, with no ``ILCMD`` for
``COMMAND_LOSS_S``, the inner loop goes back to MANUAL itself, with
``ILMSG`` "Commands stopped". It is the bench's stand-in for the clutch
driver's release when commands stop (section 9.5), which no software
replaces.

Only the quorum leader sends to the flight controller, as ``Mav.checkMode``
does; a follower still reports the state.
"""
import math
import time

from pymavlink import mavutil

from fixgw import inner_loop
from fixgw.inner_loop import BadRequest, DISENGAGE, ENGAGE
from fixgw.inner_loop import InnerLoop as Interface

A = mavutil.mavlink

MANUAL = 0
GUIDED = 15

G_MPS2 = 9.80665
FT_TO_M = 0.3048

# SERVOn_FUNCTION values that hand ArduPlane the engine
# (libraries/SRV_Channel/SRV_Channel.h, ArduPilot master, 2026-12-19).
ENGINE_FUNCTIONS = {
    67: "the ignition", 69: "the starter",
    70: "the throttle", 73: "the left throttle", 74: "the right throttle",
    81: "the boost throttle",
}
ENGINE_FUNCTIONS.update({n: "a motor" for n in range(33, 41)})
ENGINE_FUNCTIONS.update({n: "a motor" for n in range(82, 86)})
ENGINE_FUNCTIONS.update({n: "a motor" for n in range(160, 180)})
SERVOS_CHECKED = range(1, 17)       # every ArduPlane board has these
SERVOS_ASKED = range(1, 33)         # and up to 32 where the board has them
PARAM_ASK_S = 3.0                   # an unanswered parameter is asked again
ELEVATOR = 19                       # SERVOn_FUNCTION: the elevator
CALIBRATION = ("MIN", "TRIM", "MAX", "REVERSED")

HOLD_S = 1.5        # ArduPlane heartbeats at 1 Hz: one may be missed
REFRESH_S = 0.5     # an unchanged key is rewritten this often (tol 1 s)
NAV_HOLD_S = 1.0    # NAV_CONTROLLER_OUTPUT this old is no command
RAMP_S = 0.5        # the VS ramp moves at 2 Hz (AFC8, AFC8b)
ENGAGE_RETRY_S = 1.0
ENGAGE_GIVE_UP_S = 5.0
NAV_HZ = 5          # NAV_CONTROLLER_OUTPUT is asked for this often


def servo_param(n):
    return "SERVO%d_FUNCTION" % n


def cal_param(n, what):
    return "SERVO%d_%s" % (n, what)


def elevator_effort(pwm, lo, trim, hi, reversed_):
    """ILPEFF from a servo's PWM and its four parameters: percent of the
    travel from trim, the end it moves toward 100, nose up positive."""
    span = (hi - trim) if pwm >= trim else (trim - lo)
    if span <= 0:
        return None
    pct = 100.0 * (pwm - trim) / span
    if reversed_:
        pct = -pct
    return max(-100.0, min(100.0, pct))


def mode_name(custom_mode):
    return mavutil.mode_mapping_apm.get(custom_mode, str(custom_mode))


class MavLink:
    """What the inner loop sends, over a pymavlink connection. The tests put
    a stand-in vehicle in its place."""

    def __init__(self, conn):
        self.conn = conn

    def set_mode(self, custom_mode):
        self.conn.mav.command_long_send(
            self.conn.target_system, self.conn.target_component,
            A.MAV_CMD_DO_SET_MODE, 0,
            A.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, custom_mode, 0, 0, 0, 0, 0)

    def change_heading(self, course, deg, lateral_accel):
        self.conn.mav.command_int_send(
            self.conn.target_system, self.conn.target_component,
            A.MAV_FRAME_GLOBAL, A.MAV_CMD_GUIDED_CHANGE_HEADING, 0, 0,
            A.HEADING_TYPE_COURSE_OVER_GROUND if course else A.HEADING_TYPE_HEADING,
            deg, lateral_accel, 0, 0, 0, 0)

    def change_altitude(self, amsl_m):
        # param3 = 0: no rate of ArduPlane's own; z AMSL (MAV_FRAME_GLOBAL).
        self.conn.mav.command_int_send(
            self.conn.target_system, self.conn.target_component,
            A.MAV_FRAME_GLOBAL, A.MAV_CMD_GUIDED_CHANGE_ALTITUDE, 0, 0,
            0, 0, 0, 0, 0, 0, amsl_m)

    def param_request(self, name):
        self.conn.mav.param_request_read_send(
            self.conn.target_system, self.conn.target_component,
            name.encode(), -1)


class InnerLoop(Interface):
    """ArduPlane, through the MAVLink plugin, as the inner loop.

    ``parent`` is the plugin (db_read / db_write / db_get_item /
    db_callback_add / quorum / log). ``clock`` is a monotonic clock in
    seconds, replaceable for tests. One instance lives for the plugin's
    lifetime; a reconnect asks for the servo functions again."""

    NAME = "mavlink"
    CAPS = ("HDG", "TRK", "ALT", "VS")
    # The guidance computer's capture starts on this (ATTLAW1): ArduPlane's
    # lag behind a moving altitude target, AFC8b's SR22 under SITL.
    CAPTURE_LAG_S = 5.8

    def __init__(self, parent, config=None, clock=time.monotonic):
        self.parent = parent
        self.log = parent.log
        self.clock = clock
        # ILMON1 (section 9.13): ArduPlane's attitude and air data are its
        # own IMU's and barometer's, unless this plugin also writes them to
        # the bus as the display's, each word from the keys its options
        # write (Mav.py): ``ahrs`` writes ROLL and PITCH, so no OWNATT; any
        # of ``ahrs`` (ALT, VS, TAS), ``airspeed`` (IAS) or ``pressure``
        # (AIRPRESS) makes its air data the display's too, so no OWNADC.
        # Not BOUNDS or LIMITS: those are 9.11's attitude-level items, and
        # ArduPlane flies targets. Not INERTIALV: nothing here checks its
        # barometer against its EKF's rate. Not OWNSTATIC: where its
        # barometer's port is open is the installation's, unknown here.
        options = config or {}
        ahrs = bool(options.get("ahrs", False))
        air = ahrs or bool(options.get("airspeed", False)) or bool(options.get("pressure", False))
        self.MON_WORDS = tuple(w for w, shared in ((inner_loop.OWN_ATT, ahrs),
                                                   (inner_loop.OWN_ADC, air)) if not shared)
        self.mode = None            # custom_mode of the last heartbeat
        self.armed = False
        self.heard = None
        self.last_write = None
        self.wanted = False         # ENG asked, and nothing took it since
        self.entered = False        # GUIDED entered at our ENG
        self.engage_sent = None     # (first, last) clock time GUIDED was asked
        self.engage_from = None     # the mode ENG found ArduPlane in
        self.cmd_heard = None       # clock time of the last ILCMD
        self.send_held = False      # GUIDED just entered: send the targets
        self.disengage_pending = False
        self.foreign = ""
        self.lat = self.vert = None     # the targets held (Target)
        self.own_ft = None          # ArduPlane's altitude, AMSL, ft
        self.datum = inner_loop.DatumOffset()
        self.alt_own_ft = None      # the altitude target sent, ArduPlane's datum
        self.ramp_ft = None         # the VS ramp's target now, ArduPlane's datum
        self.ramp_at = None
        self.nav = None             # (nav_roll, nav_pitch)
        self.nav_heard = None
        self.att = None             # ATTITUDE (roll, pitch), deg
        self.att_heard = None
        self.alt_err_m = None       # NAV_CONTROLLER_OUTPUT.alt_error
        self.servos = {}            # SERVOn -> function
        self.asked = {}             # parameter -> clock time last asked
        self.engine = []            # "SERVO3 is the throttle", ...
        self.elevator = None        # the elevator's output number
        self.cal = {}               # its MIN, TRIM, MAX, REVERSED
        self.pwm = None             # its SERVO_OUTPUT_RAW, us
        self.pwm_heard = None
        self.no_elevator_said = False
        self._open()

    def fresh(self, now):
        return self.heard is not None and now - self.heard <= HOLD_S

    @property
    def checked(self):
        return all(n in self.servos for n in SERVOS_CHECKED)

    @property
    def refused(self):
        return bool(self.engine)

    # ------------------------------------------------------------------
    # ArduPlane -> the inner loop
    # ------------------------------------------------------------------
    def connected(self):
        """A new link: the controller may have been reconfigured."""
        self.servos, self.asked, self.engine = {}, {}, []
        self.elevator, self.cal, self.pwm = None, {}, None

    def heartbeat(self, custom_mode, armed):
        if not self.enabled:
            return
        now = self.clock()
        self.mode, self.armed, self.heard = custom_mode, armed, now
        if custom_mode == GUIDED and self.wanted:
            if not self.entered:
                self.entered, self.send_held = True, True
                self.engage_sent = None
                self.log.info("mavlink: inner loop: engaged (GUIDED)")
        elif self.entered or (self.wanted and custom_mode != self.engage_from):
            # Engaged, or waiting for GUIDED, and ArduPlane went somewhere
            # else: not ours, and never commanded back.
            self._lost("ArduPlane mode {}".format(mode_name(custom_mode)))
        self._publish(now)

    def _lost(self, why):
        """A mode we did not set took ArduPlane from us."""
        self.log.info("mavlink: inner loop: disengaged: %s", why)
        self.wanted = self.entered = False
        self.engage_sent = None
        self._drop_targets()
        self.foreign = why

    def _drop_targets(self):
        self.lat = self.vert = None
        self.alt_own_ft = self.ramp_ft = self.ramp_at = None

    def position(self, alt_mm):
        """GLOBAL_POSITION_INT's alt: ArduPlane's AMSL altitude. The datum
        offset follows it only while EFIS ALT is valid."""
        if not self.enabled:
            return
        self.own_ft = alt_mm / 304.8
        alt = self.parent.db_get_item("ALT")
        value, _ann, old, bad, fail, _sec = alt.value
        if not alt.written or old or bad or fail:
            return
        self.datum.update(value, self.own_ft, self._read("BARO"), self.clock())

    def attitude(self, roll_rad, pitch_rad):
        """ATTITUDE: ArduPlane's own estimate, radians."""
        if not self.enabled:
            return
        self.att = (math.degrees(roll_rad), math.degrees(pitch_rad))
        self.att_heard = self.clock()

    def nav_controller(self, nav_roll, nav_pitch, alt_error=None):
        if not self.enabled:
            return
        self.nav, self.nav_heard = (nav_roll, nav_pitch), self.clock()
        self.alt_err_m = alt_error

    def _vertical_echo(self, now):
        """ILVERT: the vertical request when ArduPlane's own altitude target
        is the one sent, else what it is flying, else ""."""
        if self.vert is None:
            return ""
        if (self.alt_err_m is None or self.own_ft is None or self.nav_heard is None
                or now - self.nav_heard > NAV_HOLD_S or self.datum.offset is None):
            return ""
        flying = self.own_ft + self.alt_err_m / FT_TO_M
        sent = self.alt_own_ft if self.vert.verb == "ALT" else self.ramp_ft
        if sent is not None and abs(flying - sent) <= inner_loop.ECHO_FT:
            return str(self.vert)
        lo, hi = inner_loop.ALT_RANGE
        return "ALT %d" % max(lo, min(hi, int(round(self.datum.indicated(flying)))))

    def servo_output(self, pwms):
        """SERVO_OUTPUT_RAW: ``pwms`` from output 1 on, us."""
        if not self.enabled or self.elevator is None or self.elevator > len(pwms):
            return
        self.pwm, self.pwm_heard = pwms[self.elevator - 1], self.clock()

    def _effort(self, now):
        if self.pwm is None or now - self.pwm_heard > NAV_HOLD_S \
                or any(w not in self.cal for w in CALIBRATION):
            return None
        c = self.cal
        return elevator_effort(self.pwm, c["MIN"], c["TRIM"], c["MAX"], c["REVERSED"] >= 0.5)

    def param(self, name, value):
        """One PARAM_VALUE: the servo functions, and the elevator's
        calibration, are what it reads."""
        if not self.enabled:
            return
        name = name.rstrip("\x00") if isinstance(name, str) else name.decode().rstrip("\x00")
        if self.elevator is not None:
            for what in CALIBRATION:
                if name == cal_param(self.elevator, what):
                    self.cal[what] = float(value)
                    return
        for n in SERVOS_ASKED:
            if name == servo_param(n):
                break
        else:
            return
        function = int(round(value))
        was = self.checked
        self.servos[n] = function
        self._find_elevator()
        what = ENGINE_FUNCTIONS.get(function)
        if what is None:
            if self.checked and not was:
                self._news()        # ILCAPS now, not at the next refresh
            return
        text = "SERVO{} is {}".format(n, what)
        if text in self.engine:
            return
        self.engine.append(text)
        self.log.error("mavlink: inner loop refused: %s (%s %d). The pilot "
                       "owns the engine: set it to another function on the "
                       "controller", text, name, function)
        if self.wanted or self.entered:
            self.wanted = self.entered = False
            self._drop_targets()
            self.disengage_pending = True
        self._news()

    def _news(self):
        now = self.clock()
        if self.fresh(now):
            self._publish(now)

    # ------------------------------------------------------------------
    # The inner loop -> ArduPlane
    # ------------------------------------------------------------------
    def poll(self, link):
        """Run from the plugin's loop: ask for the servo functions, act on
        the queued requests, move the VS ramp, and publish a change."""
        if not self.enabled:
            return
        now = self.clock()
        self._ask_servos(link, now)
        leader = self.parent.quorum.leader
        changed = False
        for request in self._take():
            changed = True
            self.cmd_heard = now
            if leader:
                self._act(request, link, now)
        if (self.wanted or self.entered) and self.cmd_heard is not None \
                and now - self.cmd_heard > inner_loop.COMMAND_LOSS_S:
            self.log.warning("mavlink: inner loop: no ILCMD for %.1f s",
                             now - self.cmd_heard)
            self._lost("Commands stopped")
            self.disengage_pending = changed = True
        if self.disengage_pending:
            self.disengage_pending = False
            changed = True
            if leader and self.mode not in (None, MANUAL):
                link.set_mode(MANUAL)
        if leader:
            if self.send_held and self.entered:
                self._send_held(link, now)
            self.send_held = False
            self._engage_retry(link, now)
            self._ramp(link, now)
        if changed and self.fresh(now):
            self._publish(now)

    def _find_elevator(self):
        elevators = sorted(n for n, f in self.servos.items() if f == ELEVATOR)
        n = elevators[0] if elevators else None
        if n != self.elevator:
            self.elevator, self.cal, self.pwm = n, {}, None
        if n is None and self.checked and not self.no_elevator_said:
            self.no_elevator_said = True
            self.log.warning("mavlink: inner loop: no elevator output (SERVOn_FUNCTION "
                             "%d): no pitch effort, so no AP TRIM", ELEVATOR)

    def _ask_servos(self, link, now):
        if self.elevator is not None:
            for what in CALIBRATION:
                name = cal_param(self.elevator, what)
                last = self.asked.get(name)
                if what in self.cal or (last is not None and now - last < PARAM_ASK_S):
                    continue
                self.asked[name] = now
                link.param_request(name)
        for n in SERVOS_ASKED:
            name = servo_param(n)
            if n in self.servos:
                continue
            last = self.asked.get(name)
            if last is not None and now - last < PARAM_ASK_S:
                continue
            if n not in SERVOS_CHECKED and last is not None:
                continue            # asked once: a board without it is silent
            self.asked[name] = now
            link.param_request(name)

    def _act(self, request, link, now):
        if isinstance(request, BadRequest):
            self._say(request.text, now)
            return
        if request.verb == DISENGAGE:
            was = self.wanted or self.entered
            self.wanted = self.entered = False
            self.engage_sent = None
            self.foreign = ""
            self._drop_targets()
            if was or self.mode == GUIDED:
                link.set_mode(MANUAL)
            return
        refusal = self._refusal(request, now)
        if refusal:
            self._say(refusal, now)
            return
        if request.verb == ENGAGE:
            self.foreign = ""
            if not self.wanted:
                self.wanted = True
                self.engage_sent = (now, now)
                self.engage_from = self.mode
                link.set_mode(GUIDED)
            return
        tgt = request.target
        if tgt.lateral:
            self.lat = tgt
            if self.entered:
                self._send_lateral(link)
            return
        if not self._take_vertical(tgt, now):
            return
        if self.entered:
            self._send_vertical(link, now)

    def _refusal(self, request, now):
        if self.refused:
            return "Refused: " + self.engine[0]
        if not self.checked:
            return "{} refused: servo outputs not read yet".format(request.verb)
        if not self.fresh(now):
            return "{} refused: no heartbeat".format(request.verb)
        if request.verb == ENGAGE:
            return "" if self.armed else "ENG refused: not armed"
        if request.verb not in self.CAPS:
            return "{} is not available on this inner loop".format(request.verb)
        return ""

    def _take_vertical(self, tgt, now):
        """Hold a vertical target, converted to ArduPlane's datum. Returns
        False when it is refused."""
        valid = self._alt_valid()
        if self.datum.offset is None:
            self._say("{} refused: no altitude datum yet".format(tgt.verb), now)
            return False
        if tgt == self.vert:
            return True             # the 2 Hz re-send: nothing to recompute
        if not valid:
            # The last target in ArduPlane's datum is held, never recomputed
            # from a frozen offset (section 3.1).
            self._say("{} refused: no altitude".format(tgt.verb), now)
            return False
        if tgt.verb == "ALT":
            self.alt_own_ft = self.datum.own(tgt.values[0])
            self.ramp_ft = self.ramp_at = None
        else:
            rate = tgt.values[0]
            same_way = (self.vert is not None and self.vert.verb == "VS"
                        and self.vert.values[0] * rate > 0 and self.ramp_ft is not None)
            if not same_way:
                self.ramp_ft = self.own_ft if self.own_ft is not None else self.datum.own(
                    self._read("ALT"))
                self.ramp_at = None
            self.alt_own_ft = self.datum.own(tgt.values[1])     # the limit
        self.vert = tgt
        return True

    def _alt_valid(self):
        alt = self.parent.db_get_item("ALT")
        _v, _ann, old, bad, fail, _sec = alt.value
        return alt.written and not (old or bad or fail)

    def _send_lateral(self, link):
        deg, bank = self.lat.values
        link.change_heading(self.lat.verb == "TRK", deg,
                            G_MPS2 * math.tan(math.radians(bank)))

    def _send_vertical(self, link, now):
        if self.vert is None:
            return
        if self.vert.verb == "ALT":
            link.change_altitude(self.alt_own_ft * FT_TO_M)
        else:
            self._ramp(link, now, force=True)

    def _ramp(self, link, now, force=False):
        """Move the VS target ahead at the rate, at 2 Hz, and stop it at the
        limit."""
        if not self.entered or self.vert is None or self.vert.verb != "VS":
            return
        if self.ramp_at is not None and now - self.ramp_at < RAMP_S and not force:
            return
        rate = self.vert.values[0]
        if self.ramp_at is not None:
            self.ramp_ft += rate / 60.0 * (now - self.ramp_at)
        limit = self.alt_own_ft
        if (rate > 0 and self.ramp_ft > limit) or (rate < 0 and self.ramp_ft < limit):
            self.ramp_ft = limit
        self.ramp_at = now
        link.change_altitude(self.ramp_ft * FT_TO_M)

    def _engage_retry(self, link, now):
        if not self.wanted or self.entered or self.engage_sent is None:
            return
        first, last = self.engage_sent
        if now - first > ENGAGE_GIVE_UP_S:
            self.wanted, self.engage_sent = False, None
            self._say("ENG not taken: ArduPlane stayed in {}".format(
                mode_name(self.mode)), now)
            self._publish(now)
            return
        if now - last >= ENGAGE_RETRY_S:
            self.engage_sent = (first, now)
            link.set_mode(GUIDED)

    def _send_held(self, link, now):
        """GUIDED entered: send the targets held while it was asked for."""
        if self.lat is not None:
            self._send_lateral(link)
        if self.vert is not None:
            self._send_vertical(link, now)

    # ------------------------------------------------------------------
    # The keys
    # ------------------------------------------------------------------
    def refresh(self):
        """Rewrite the state before its tol runs out, while it is fresh."""
        if not self.enabled:
            return
        now = self.clock()
        if not self.fresh(now):
            return
        if self.last_write is not None and now - self.last_write < REFRESH_S:
            return
        self._publish(now)

    def _publish(self, now):
        eng = self.entered and self.mode == GUIDED and not self.refused
        if self.refused:
            caps, msg = "", "Refused: " + self.engine[0]
        elif not self.checked:
            caps, msg = "", "Reading the servo outputs"
        elif self.datum.offset is None:
            # No altitude target can be sent until the datum offset is
            # taken (2 s of agreeing readings): offer no vertical target,
            # so the head offers nothing that would be refused.
            caps = ",".join(c for c in self.CAPS if c not in ("ALT", "VS"))
            msg = self._said(now) or self.foreign or "No altitude datum yet"
        else:
            caps, msg = ",".join(self.CAPS), self._said(now) or self.foreign
        w = self.parent.db_write
        w("ILENG", eng)
        w("ILLAT", str(self.lat) if eng and self.lat else "")
        w("ILVERT", self._vertical_echo(now) if eng else "")
        if self.nav is not None and now - self.nav_heard <= NAV_HOLD_S:
            w("ILROLL", round(self.nav[0], 2))
            w("ILPITCH", round(self.nav[1], 2))
        if self.att is not None and now - self.att_heard <= NAV_HOLD_S:
            w("ILAROLL", round(self.att[0], 2))
            w("ILAPITCH", round(self.att[1], 2))
        if self.datum.distance is not None:
            w("ILDATUM", round(self.datum.distance, 1))
        effort = self._effort(now)
        if effort is not None:
            w("ILPEFF", round(effort, 1))
        w("ILCAPS", caps)
        w("ILMON", ",".join(self.MON_WORDS))
        w("ILMSG", msg[:inner_loop.MSG_MAX])
        self.last_write = now
