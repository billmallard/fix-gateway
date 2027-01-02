#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Our own inner loop's host (ILOOP2, fix-gateway#721): the C core behind the
#  inner-loop interface, flying X-Plane through its servo entry (XPB-036 of
#  src/fixgw/sim/XPLANE_BEHAVIORS.md). doc/own_inner_loop.md, as rescoped by
#  ATTSEAM1, is the design.

"""The box: our core flies the guidance computer's pitch and bank.

``IlBox`` is an inner-loop implementation (``fixgw.inner_loop.InnerLoop``)
that offers ``PATT`` and ``RATT``, the attitude level on both axes, and holds
the targets on ``ILCMD`` as their echo. Each cycle it reads its own sensors,
steps the C core (``ilcore/``, through ``fixgw.ilbox.core``) on the
simulator's clock, and writes the surfaces the core asks for. Here the
sensors and the surfaces are X-Plane's, on a UDP socket of the box's own
(``XplaneServos``), so it is **a simulator's writer, on the bench only**: in
the register it is ``sim``. On an aircraft (ILOOP6) the same core runs on
its own microcontroller, with its own sensors and a servo.

Every command goes through 9.11's bounds and limits (the shared
``fixgw.inner_loop.Bounds``) before the core: the pitch, bank and rate
limits, and the bank clipped at the lateral target's limit plus 3 deg. The
core's own limits stay behind them, a fixed 60 deg of bank among them.

The servo entry: X-Plane's servos off, ``override_autopilot`` set, and the
core's elevator and aileron written to ``servo_pitch_ratio`` and
``servo_roll_ratio``. The pilot's yoke stays live and adds to them, so the
pilot can always overpower the box; a yoke held off centre freezes the
core's integrators, so nothing winds up against the pilot. X-Plane's trim
does not move under this entry: the box flies against the force the pilot
left, and reports it on ``ILPEFF`` (section 5).

It lets go (the servo ratios to 0 and ``override_autopilot`` cleared, so the
pilot's yoke and trim are all that fly) on ``DISENG``; when ``ILCMD`` stops
for ``COMMAND_LOSS_S``, or either command key for ``ATT_LOSS_S``; when no
command comes within ``ATT_LOSS_S`` of ``ENG``; when the core lets go
("Pitch sensor lost", "Air data lost"); when 9.11's bounds trip on its own
sensors (``InnerLoop._bounded``, ILBOUND1: "Past selected altitude", "Rate
far from target", "Turning away from target", "Air data lost"); when X-Plane stops answering or its
own servos come on; and when it stops. A write to an ``IL*`` state key that
is not its own ("Second inner loop") stops it until it is started again:
two inner loops is AP-6's class (doc/own_inner_loop.md section 1).

**Simulators only**: the register lists ``ilbox`` as a ``sim`` writer
(``tools/check_key_writers.py`` ``SIM``). It does not declare ``SIMULATOR``
and needs no simulator exemption. Across netfix the guidance computer reads
none of this class's attributes (it reads them off the holder of the claim
in its own process), so it uses its defaults for the capture lag (5.8 s) and
the bank overshoot (none). Its independence check passes because the box's
``ILAROLL`` and ``ILAPITCH`` come in under another writer than ``ROLL``'s
and ``PITCH``'s, which on the bench is true only in name: both are X-Plane's,
so ``AP MISCOMPARE`` is tested only by an injected fault (``pitch_bias``;
doc/own_inner_loop.md section 8, S&C 11).
"""

import collections
import math
import socket
import struct
import time

from fixgw.inner_loop import (ATTITUDE, BANK_MAX, BOUNDS, COMMAND_LOSS_S, DISENGAGE, ENGAGE,
                              LIMITS, OLD, OWN_ATT, PITCH_ATT, PITCH_MAX, ROLL_ATT, SIM,
                              BadRequest, InnerLoop, Levels, Own)
from fixgw.ilbox import core as ilcore

OVERRIDE = "sim/operation/override/override_autopilot"
SERVO_P = "sim/joystick/servo_pitch_ratio"
SERVO_R = "sim/joystick/servo_roll_ratio"
SERVOS_OFF = "sim/autopilot/servos_fdir_off"
KT_PER_MPS = 1.0 / 0.514444
FPM_PER_MPS = 196.850394

# What the box reads, on its own subscription.
DREFS = (("pitch", "sim/flightmodel/position/theta"),
         ("roll", "sim/flightmodel/position/phi"),
         ("q", "sim/flightmodel/position/Q"),
         ("p", "sim/flightmodel/position/P"),
         ("ias", "sim/flightmodel/position/indicated_airspeed"),
         ("tas_ms", "sim/flightmodel/position/true_airspeed"),
         ("alt", "sim/flightmodel/misc/h_ind"),
         ("vs", "sim/flightmodel/position/vh_ind_fpm"),
         # For 9.11's bounds (ILBOUND1): true heading and track, and the
         # inertial vertical speed, m/s, the air-data check's reference.
         ("heading", "sim/flightmodel/position/psi"),
         ("track", "sim/flightmodel/position/hpath"),
         ("vy", "sim/flightmodel/position/local_vy"),
         ("servo_p", SERVO_P),
         ("servo_r", SERVO_R),
         ("yoke_p", "sim/joystick/yoke_pitch_ratio"),
         ("yoke_r", "sim/joystick/yoke_roll_ratio"),
         ("servos", "sim/cockpit2/autopilot/servos_on"),
         ("override", OVERRIDE),
         ("simt", "sim/time/total_flight_time_sec"))

RATE_HZ = 50            # the core's step (doc/own_inner_loop.md section 2)
LINK_LOSS_S = 1.0       # no reply from X-Plane for this long: not flying
RESUBSCRIBE_S = 5.0
ENGAGE_S = 1.5          # X-Plane's servos must be off, and the override on, by then
SERVO_ASK_S = 0.5
CLEAR_CYCLES = 10       # the override and the ratios are written back to 0 this many cycles
PUBLISH_EVERY = 3       # the IL* keys go every third 50 Hz cycle, about 17 Hz (3.6.1 asks
                        # 10 Hz or faster), and at once when ILENG or ILMSG changes: each
                        # write crosses netfix
DT_MAX = 0.1            # a longer step of the simulator's clock is taken as this
HANDS = 0.05            # a yoke this far off centre: the pilot is on the controls


def _held(held, yoke):
    """What of the yoke held at the engage the hand still holds: it follows
    the yoke back toward centre, never past it and never out again."""
    if held == 0.0 or yoke * held <= 0.0:
        return 0.0
    return yoke if abs(yoke) < abs(held) else held


class XplaneServos:
    """The box's own UDP socket to X-Plane: RREF in, DREF and CMND out.
    ``sim_dt()`` is how far X-Plane's clock moved since it was last asked:
    0 while paused, so the core neither integrates nor times out.
    ``gaps`` counts the time between packets in 10 ms bins: the frame-gap
    distribution that sets the core's sensor timeout (doc/own_inner_loop.md
    section 2); ``gap_summary()`` says it in a line."""

    def __init__(self, host, port=49000, hz=RATE_HZ, clock=time.monotonic):
        self.addr, self.hz, self.clock = (host, int(port)), int(hz), clock
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.setblocking(False)
        self.v, self.at, self.subscribed = {}, None, None
        self.simt = None
        self.gaps = collections.Counter()

    def _send(self, packet):
        try:
            self.sock.sendto(packet, self.addr)
        except OSError:
            pass

    def subscribe(self, hz=None):
        hz = self.hz if hz is None else hz
        for i, (_name, dref) in enumerate(DREFS):
            self._send(struct.pack("<5sii400s", b"RREF\0", hz, i, dref.encode()))
        self.subscribed = self.clock()

    def poll(self):
        now = self.clock()
        if self.subscribed is None or now - self.subscribed >= RESUBSCRIBE_S:
            self.subscribe()
        while True:
            try:
                data, _addr = self.sock.recvfrom(8192)
            except (BlockingIOError, ConnectionResetError):
                break
            except OSError:
                break
            if data[:4] != b"RREF":
                continue
            body = data[5:]
            for k in range(len(body) // 8):
                i, value = struct.unpack("<if", body[8 * k:8 * k + 8])
                if 0 <= i < len(DREFS):
                    self.v[DREFS[i][0]] = value
            if self.at is not None:
                self.gaps[int((now - self.at) * 100)] += 1
            self.at = now

    def gap_summary(self):
        """The frame gaps so far: count, median, 99th and 99.9th percentile,
        the largest, and how many passed 0.2 s."""
        n = sum(self.gaps.values())
        if not n:
            return "no frames"
        order = sorted(self.gaps.items())

        def pct(q):
            seen = 0
            for b, c in order:
                seen += c
                if seen >= q * n:
                    return b * 10
            return order[-1][0] * 10
        over = sum(c for b, c in order if b >= 20)
        return ("frames %d; gap median %d ms, p99 %d, p99.9 %d, most %d; %d at or over 200 ms"
                % (n, pct(0.5), pct(0.99), pct(0.999), order[-1][0] * 10, over))

    def sim_dt(self):
        """X-Plane's clock since the last call, from the newest frame: the
        core's step, at most ``DT_MAX``. ``sim_jump`` keeps it unclamped:
        how far the simulator moved between the frames the core saw, which
        is the sensors' age on the simulator's clock."""
        self.sim_jump = 0.0
        t = self.v.get("simt")
        if t is None:
            return 0.0
        last, self.simt = self.simt, t
        if last is None or t <= last:
            return 0.0
        self.sim_jump = t - last
        return min(DT_MAX, t - last)

    def dref(self, name, value):
        self._send(struct.pack("<5sf500s", b"DREF\0", float(value), name.encode()))

    def cmnd(self, name):
        self._send(b"CMND\0" + name.encode() + b"\0")

    def close(self):
        self.subscribe(0)
        self.sock.close()


def _clamp(x, most):
    return max(-most, min(most, x))


class IlBox(InnerLoop):
    """The box. ``parent`` gives the database calls (a
    ``NetfixParent`` on the bench, a plugin in the tests), ``link`` an
    ``XplaneServos`` or a test's model with the same calls, ``core`` a
    ``fixgw.ilbox.core.Core``, ``clock`` a monotonic clock in seconds.
    ``tick`` runs one cycle."""

    NAME = "ilbox"
    # IAS (ILOOP5): held and echoed as any target; the guidance computer flies it.
    CAPS = ("HDG", "TRK", "ALT", "VS", "IAS", PITCH_ATT, ROLL_ATT)
    # ILMON1 (section 9.13), as ILBOUND1 makes them true. BOUNDS and LIMITS:
    # every command goes through 9.11's items 1 and 2 (``_bounded``, the
    # shared ``Bounds``) on the box's own sensors, before the core's own
    # limits. OWNATT: its attitude is its own read of X-Plane, on its own
    # socket, never the bus's ROLL and PITCH, so a display attitude that
    # fails reading valid does not reach it (Bill, 2027-01-01, on AER-9634;
    # S&C 11 on #731: on the bench both come from one simulator, so the
    # independence holds only in name until ILOOP6's own IMU). Not OWNADC:
    # its air data is X-Plane's. A simulator's. Across netfix ILMON is the
    # only form of this the guidance computer can read.
    MON_WORDS = (BOUNDS, LIMITS, OWN_ATT, SIM)

    def __init__(self, parent, link, core, clock=time.monotonic):
        self.parent = parent
        self.log = parent.log
        self.link = link
        self.core = core
        self.clock = clock
        self.want = False           # asked to engage, and not yet let go
        self.engaged = False        # the core flying through X-Plane's servo entry
        self.since = None
        self.heard = None
        self.att_old = False
        self.hold = (0.0, 0.0)
        self.out = None             # the core's last outputs while engaged
        self.lat = self.vert = None
        self.asked = None
        self.clear = CLEAR_CYCLES
        self.dropped = ""
        self.quiet = False          # a second inner loop was heard: write nothing
        self.pitch_bias = 0.0       # a planted error on ILAPITCH (the miscompare test)
        self.held = None            # the yoke held at the engage, still inside the core's surface
        self.cycle = 0
        self.said_last = None       # (ILENG, ILMSG) as last published
        self._open()

    def _now(self):
        return self.clock()

    # ------------------------------------------------------------------
    # The requests
    # ------------------------------------------------------------------
    def _act(self, request, x, fresh, now):
        if isinstance(request, BadRequest):
            self._say(request.text, now)
            return
        if request.verb == DISENGAGE:
            self._release("", now)
            return
        if request.verb == ENGAGE:
            if not fresh or "pitch" not in x or "roll" not in x:
                self._say("ENG refused: no X-Plane", now)
                return
            self.want, self.since, self.dropped = True, now, ""
            self.lat = self.vert = None
            self.att_old = False
            self.hold = (_clamp(x["pitch"], PITCH_MAX), _clamp(x["roll"], BANK_MAX))
            self.asked = None
            self.core.reset()
            self.held = None
            self._bounds_start(self.own(x), now, Levels(ATTITUDE, ATTITUDE))
            return
        if request.verb not in self.CAPS:
            self._say("%s is not available on this inner loop" % request.verb, now)
            return
        if not self.want:
            return
        if request.target.lateral:
            self.lat = request.target
        else:
            self.vert = request.target

    def _release(self, why, now):
        """Let go: the core off, the servo ratios to 0 and the override
        cleared, so X-Plane flies the pilot's yoke and trim alone."""
        self.core.step(engage=0)
        self.want = self.engaged = self.att_old = False
        self.out = None
        self.lat = self.vert = None
        self.clear = CLEAR_CYCLES
        if why:
            self.dropped = why
            self._say(why, now)

    # ------------------------------------------------------------------
    # One cycle
    # ------------------------------------------------------------------
    def tick(self):
        if not self.enabled or self.quiet:
            return
        now = self.clock()
        self.link.poll()
        x = self.link.v
        fresh = self.link.at is not None and now - self.link.at <= LINK_LOSS_S
        dt = self.link.sim_dt()
        foreign = getattr(self.parent, "foreign", None)
        if foreign:
            self._release("Second inner loop", now)
            self._clear_servos()
            self.quiet = True
            self.log.error("%s: inner loop: another writer wrote %s: stopped, and writing "
                           "nothing until started again", self.NAME, foreign)
            return
        for request in self._take():
            self.heard = now
            self._act(request, x, fresh, now)
        if self.want:
            self._fly(x, fresh, now, dt)
        if not self.want and self.clear > 0:
            self.clear -= 1
            self._clear_servos()
        self.publish(x, fresh, now)

    def _clear_servos(self):
        self.link.dref(SERVO_P, 0)
        self.link.dref(SERVO_R, 0)
        self.link.dref(OVERRIDE, 0)

    def _fly(self, x, fresh, now, dt):
        if not fresh:
            return self._release("X-Plane link lost", now)
        if now - self.heard > COMMAND_LOSS_S:
            return self._release("Commands stopped", now)
        a = self._attitude(self.since, now)
        if a.release:
            return self._release(a.why, now)
        self.att_old = a.why == OLD
        if a.pitch is not None:
            # 9.11's bounds and limits (ILBOUND1), the same code as every
            # gateway-hosted provider's, before the core's own limits.
            pitch, bank, why = self._bounded(a, self.lat, self.vert, self.own(x), now)
            if why:
                return self._release(why, now)
        else:
            pitch, bank = self.hold
        if x.get("servos", 0.0) > 0.5:
            # The servo entry takes a write only with X-Plane's servos off.
            if now - self.since > ENGAGE_S:
                return self._release("X-Plane servos stayed on", now)
            if self.asked is None or now - self.asked >= SERVO_ASK_S:
                self.link.cmnd(SERVOS_OFF)
                self.asked = now
            self.core.step(engage=0)
            self.engaged = False
            self.held = None        # the next cycle re-seeds, and latches with it
            return
        # The sensors' age on the simulator's clock (doc/own_inner_loop.md
        # section 2): how far X-Plane moved between the frames the core saw.
        # A frozen simulator moves nothing, so its stall is not a loss: in
        # session s1 X-Plane froze for 0.69 s of wall time and 0.06 s of its
        # own, and a wall-clock age let go. A dead X-Plane is the link's
        # loss above, on the wall clock.
        age = max(0.0, getattr(self.link, "sim_jump", 0.0))
        hands = abs(x.get("yoke_p", 0.0)) > HANDS or abs(x.get("yoke_r", 0.0)) > HANDS
        # The surfaces as flown, the core's engage seed: X-Plane adds the
        # servo entry to the pilot's yoke, and its servo ratios read 0 while
        # a hand holds the trim. Seeded from the servo alone, the trim
        # integrators started short of the yoke's trim, and after the hand let
        # go the bank ran 0.87 deg off its command for a minute (ILOOP4 l4;
        # AERO on AER-9678). On an aircraft it is the servo's position sense.
        yoke = (x.get("yoke_p", 0.0), x.get("yoke_r", 0.0))
        surface_p = x.get("servo_p", 0.0) + yoke[0]
        surface_r = x.get("servo_r", 0.0) + yoke[1]
        if self.held is None:
            # What the seed absorbed of the yoke: the core clamps its surface
            # to its authority, so past it the pilot's excess stays on the
            # surface and is not taken off the servo (AERO on AER-9679: 0.60
            # held took the surface back to 0.50, 8 deg of pitch against the hand).
            most = (self.core.params.de_max, self.core.params.da_max)
            servo = (x.get("servo_p", 0.0), x.get("servo_r", 0.0))
            self.held = tuple(_held(y, _clamp(sv + y, m) - sv) for y, sv, m in zip(yoke, servo, most))
        else:
            self.held = tuple(_held(h, y) for h, y in zip(self.held, yoke))
        out = self.core.step(
            dt=dt, engage=1, pitch_cmd=pitch, bank_cmd=bank,
            theta=x.get("pitch", math.nan), phi=x.get("roll", math.nan), att_age=age,
            q=x.get("q", math.nan), p=x.get("p", math.nan), rate_age=age,
            ias_kt=x.get("ias", 0.0), tas_kt=x.get("tas_ms", 0.0) * KT_PER_MPS, airspeed_age=age,
            alt_ft=x.get("alt", math.nan), vs_fpm=x.get("vs", math.nan), air_age=age,
            aoa=0.0, aoa_age=-1.0, aoa_agrees=0,
            de_now=surface_p, da_now=surface_r, override=int(hands))
        if not out.engaged:
            i = self.core.inputs
            self.log.warning("%s: inner loop: the core let go: sensor age %.3f s, dt %.3f, pitch %.2f "
                             "bank %.2f q %.2f p %.2f, IAS %.1f TAS %.1f, alt %.0f vs %.0f",
                             self.NAME, age, dt, i.theta, i.phi, i.q, i.p, i.ias_kt, i.tas_kt,
                             i.alt_ft, i.vs_fpm)
            return self._release(self.core.reason_text(out.reason) or "Core off", now)
        self.out = out
        self.link.dref(OVERRIDE, 1)
        # The core flies the whole surface, the yoke held at the engage
        # included; X-Plane adds the yoke to the servo, so what the hand
        # still holds of it is taken off the servo until the hand lets go.
        # A push beyond it still adds: the pilot overpowers the box.
        self.link.dref(SERVO_P, out.de - self.held[0])
        self.link.dref(SERVO_R, out.da - self.held[1])
        if x.get("override", 0.0) > 0.5:
            self.engaged = True
        elif now - self.since > ENGAGE_S:
            return self._release("X-Plane override did not take", now)

    @staticmethod
    def own(x):
        """The box's own state for the bounds (section 9.11), from its own
        read of X-Plane: the altimeter and VSI, true heading and track, TAS,
        and the inertial vertical speed as ``geo``. On the bench the same
        program's as the bus's, so not independent of it."""
        tas, vy = x.get("tas_ms"), x.get("vy")
        return Own(x.get("alt"), x.get("vs"), x.get("heading"), x.get("track"),
                   x.get("pitch"), x.get("roll"), None if tas is None else tas * KT_PER_MPS,
                   None if vy is None else vy * FPM_PER_MPS)

    # ------------------------------------------------------------------
    # The keys
    # ------------------------------------------------------------------
    def _status(self):
        """What the core says while engaged, for ILMSG, most urgent first."""
        f = self.out.flags if self.out is not None else 0
        for bit, text in ((ilcore.F_ELEV_LIMIT, "Elevator limit"),
                          (ilcore.F_AIRSPEED_LOST, "Airspeed lost"),
                          (ilcore.F_RECOVERY, "Recovery: limits widened"),
                          (ilcore.F_AOA_LIMIT, "AOA limit"),
                          (ilcore.F_PITCH_CLIP, "Pitch command limited"),
                          (ilcore.F_BANK_CLIP, "Bank command limited")):
            if f & bit:
                return text
        return ""

    def publish(self, x, fresh, now):
        msg = self._said(now) or self.dropped
        if not fresh and not msg:
            msg = "No X-Plane"
        on = self.engaged and self.out is not None
        if on and not msg:
            msg = OLD if self.att_old else self._status()
        self.cycle += 1
        if (on, msg) == self.said_last and self.cycle % PUBLISH_EVERY:
            return
        self.said_last = (on, msg)
        w = self.parent.db_write
        w("ILENG", on)
        w("ILLAT", str(self.lat) if on and self.lat else "")
        w("ILVERT", str(self.vert) if on and self.vert else "")
        # The command as flown, after the core's limits, every cycle (3.6.1).
        w("ILROLL", round(self.out.bank_flown if on else 0.0, 2))
        w("ILPITCH", round(self.out.pitch_flown if on else 0.0, 2))
        w("ILCAPS", ",".join(self.CAPS) if fresh else "")
        w("ILMON", ",".join(self.MON_WORDS))
        w("ILMSG", msg)
        if fresh and "roll" in x and "pitch" in x:
            w("ILAROLL", round(x["roll"], 2))
            w("ILAPITCH", round(x["pitch"] + self.pitch_bias, 2))
        w("ILDATUM", 0.0)       # the pilot's own datum: the core holds no altitude
        # The pitch effort, % of the servo's travel from its trim point (APTRIM1).
        w("ILPEFF", round(self.out.peff if on else 0.0, 1))

    def close(self):
        if self.enabled and not self.quiet:
            self._release("", self.clock())
            self._clear_servos()
        super().close()
