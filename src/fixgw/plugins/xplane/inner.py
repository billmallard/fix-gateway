#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  X-Plane as the guidance computer's inner loop, at attitude level (ATTX1;
#  Bill, 2026-12-26: "move the seam to pitch and bank"). The entry it uses
#  is XPB-034 of src/fixgw/sim/XPLANE_BEHAVIORS.md; what happens when the
#  writer stops is XPB-035.

"""The simulator's own servos fly the guidance computer's pitch and bank.

A plugin of its own, with its own UDP socket to X-Plane, so the sensors and
the panel sync of the ``xplane`` plugin do not change when the inner loop
does. Load it beside ``xplane`` and ``guidance``::

    xplane_inner:
      load: XPLANE_INNER
      module: fixgw.plugins.xplane.inner
      ipaddress: 127.0.0.1    # the X-Plane machine
      # port: 49000
      # rate_hz: 20           # 10 to 50: ILPITCH and ILROLL go at this rate

It is an inner-loop implementation (``fixgw.inner_loop``): it takes the
``IL*`` keys with the one-writer claim, reads ``ILCMD``, and offers ``PATT``
and ``RATT``, the attitude level on both axes (ATTKEYS1, D10). Engaged, it
turns X-Plane's servos on, sets ``override_flightdir`` and writes
``flight_director_pitch`` and ``flight_director_roll`` from the last pair of
``ILPCMD`` and ``ILRCMD`` at ``rate_hz``, and writes that pair back on
``ILPITCH`` and ``ILROLL``, the command as flown. X-Plane's servos fly that
attitude and its electric trim runs, whatever X-Plane's own mode says
(XPB-034). The targets on ``ILCMD`` are held and echoed on ``ILLAT`` and
``ILVERT``: they are what the command is for, and this inner loop does not
fly them itself. The pair, its age and the release are the shared
``InnerLoop``'s: an old command is flown as the last one, with "Commands
old" on ``ILMSG``.

Every command goes through the bounds and limits of section 9.11, the
shared ``InnerLoop._bounded``, on X-Plane's own altimeter, VSI, heading,
track and TAS: a command is clipped to the pitch, bank and load-factor
limits, and a bound that trips lets go of both axes with its reason on
``ILMSG``.

It lets go, with the override cleared and X-Plane's servos and flight
director off, on ``DISENG``; when a bound trips; when ``ILCMD`` stops for ``COMMAND_LOSS_S``, or
either command key for ``ATT_LOSS_S`` ("Commands stopped"); when no command
comes within ``ATT_LOSS_S`` of ``ENG``; when X-Plane stops answering; when
X-Plane's servos drop by themselves; and when the plugin stops. X-Plane
does not take a written command back by itself (XPB-035), so a gateway
that dies engaged would leave the last pitch and bank flying: only
something inside X-Plane can clear the override then. That is the in-sim
plugin, xplane-fpl-bridge 0.3.0 or later, over the ``xplane`` plugin's
crossfill link (ATTWDOG1): its heartbeat says ``fd`` 1 while
``fd_override`` is true here, and the plugin turns X-Plane's servos off and
clears the override when the link drops or goes quiet for 2 s. With no
crossfill link (no ``crossfill:`` block, or ``XFILL`` 0, which drops the
link), or an older plugin, a dead gateway still leaves X-Plane
flying the last command until someone in the sim disconnects. **Simulators
only.**

What it proves and what it does not: the guidance computer's modes and laws
fly the airplane; the attitude loop and the trim are X-Plane's, not ours.
``ILAROLL`` and ``ILAPITCH`` are X-Plane's own attitude, the same world the
``xplane`` plugin's ``ROLL`` and ``PITCH`` come from, so on this inner loop
``AP MISCOMPARE`` compares the simulator with itself. The guidance
computer's independence check ("Monitor not independent") would refuse
every engage for that, so this inner loop declares itself a simulator
(``SIMULATOR``). The guidance computer then waives the check per key
(section 9.11): for a monitored key that this plugin alone writes, the
simulator's own sensor, and not for one another plugin writes as well. It
says so in its log and status. No inner loop that drives a servo may declare
it, and ``tests/arch/test_simulator_exemption.py`` holds the flag to a
``sim:`` writer with no aircraft output.

The ``xplane`` plugin's ``ap_off`` adapter (XPAPOFF1) turns X-Plane's servos
off while ``APENG`` reads engaged. It must be off with this plugin: this
inner loop needs those servos on.
"""

import socket
import struct
import time

import fixgw.plugin as plugin
from fixgw.inner_loop import (ATTITUDE, BANK_MAX, BOUNDS, COMMAND_LOSS_S, DISENGAGE, ENGAGE,
                              INERTIAL_V, LIMITS, OLD, PITCH_ATT, PITCH_MAX, ROLL_ATT, SIM,
                              BadRequest, InnerLoop, Levels, Own)

OVERRIDE = "sim/operation/override/override_flightdir"
OVERRIDES = (OVERRIDE, "sim/operation/override/override_flightdir_ptch",
             "sim/operation/override/override_flightdir_roll")
FD_PITCH = "sim/cockpit/autopilot/flight_director_pitch"
FD_ROLL = "sim/cockpit/autopilot/flight_director_roll"
SERVOS_ON = "sim/autopilot/servos_on"
SERVOS_OFF = "sim/autopilot/servos_fdir_off"

# What this plugin reads back, on its own subscription: the attitude, the
# servos, and the provider's own state for the bounds of section 9.11 (the
# pilot's altimeter and VSI, true heading and track, TAS in m/s, and the
# inertial vertical velocity, m/s, the air-data check's reference).
DREFS = (("pitch", "sim/flightmodel/position/theta"),
         ("roll", "sim/flightmodel/position/phi"),
         ("servos", "sim/cockpit2/autopilot/servos_on"),
         ("override", OVERRIDE),
         ("alt", "sim/cockpit2/gauges/indicators/altitude_ft_pilot"),
         ("vs", "sim/cockpit2/gauges/indicators/vvi_fpm_pilot"),
         ("heading", "sim/flightmodel/position/psi"),
         ("track", "sim/flightmodel/position/hpath"),
         ("tas", "sim/flightmodel/position/true_airspeed"),
         ("vy", "sim/flightmodel/position/local_vy"))
MPS_PER_KT = 0.514444
M_PER_FT = 0.3048

RATE_HZ = 20
RATE_MIN_HZ = 10        # ILPITCH and ILROLL at 10 Hz or faster (3.6.1)
LINK_LOSS_S = 1.0       # no reply from X-Plane for this long: not flying
RESUBSCRIBE_S = 5.0     # X-Plane drops a subscriber across a restart
ENGAGE_S = 1.5          # X-Plane's servos and the override must read on by then
SERVO_ASK_S = 0.5       # servos_on is pressed again this often until they are
SERVO_DROP_S = 0.5      # servos that were on, off for this long: X-Plane let go
CLEAR_CYCLES = 5        # the override is written back to 0 this many cycles


class Link:
    """This plugin's own UDP socket to X-Plane: RREF in, DREF and CMND out
    (the forms of XPB-009)."""

    def __init__(self, host, port=49000, hz=RATE_HZ, clock=time.monotonic):
        self.addr, self.hz, self.clock = (host, int(port)), int(hz), clock
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.setblocking(False)
        self.v, self.at, self.subscribed = {}, None, None

    def _send(self, packet):
        try:
            self.sock.sendto(packet, self.addr)
        except OSError:
            pass                # no route yet: the next cycle tries again

    def subscribe(self, hz=None):
        hz = self.hz if hz is None else hz
        for i, (_name, dref) in enumerate(DREFS):
            self._send(struct.pack("<5sii400s", b"RREF\0", hz, i, dref.encode()))
        self.subscribed = self.clock()

    def poll(self):
        """Read what has arrived; subscribe again when it is due."""
        now = self.clock()
        if self.subscribed is None or now - self.subscribed >= RESUBSCRIBE_S:
            self.subscribe()
        while True:
            try:
                data, _addr = self.sock.recvfrom(4096)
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
            self.at = now

    def dref(self, name, value):
        self._send(struct.pack("<5sf500s", b"DREF\0", float(value), name.encode()))

    def cmnd(self, name):
        self._send(b"CMND\0" + name.encode() + b"\0")

    def close(self):
        self.subscribe(0)
        self.sock.close()


def _clamp(x, most):
    return max(-most, min(most, x))


class XplaneInner(InnerLoop):
    """The inner loop. ``parent`` is the plugin (db_read / db_write /
    db_get_item / db_callback_add / db_callback_del / log / name); ``link``
    a ``Link``, or a test's stand-in for one; ``clock`` a monotonic clock in
    seconds. ``tick`` runs one cycle."""

    # IAS (ILOOP5): held and echoed as any target; the guidance computer flies it.
    CAPS = ("HDG", "TRK", "ALT", "VS", "IAS", PITCH_ATT, ROLL_ATT)
    # ILMON1 (section 9.13): 9.11's bounds and limits through the shared
    # ``_bounded``, its air-data check against X-Plane's inertial ``local_vy``,
    # and a simulator's. Not OWNATT or OWNADC: its attitude, altimeter and
    # VSI are the same program's as the ``xplane`` plugin's ROLL, ALT and VS.
    MON_WORDS = (BOUNDS, LIMITS, INERTIAL_V, SIM)
    # The xplane plugin's ap_off adapter reads this off the holder of the
    # inner-loop keys, and leaves X-Plane's servos on.
    XPLANE_SERVOS = True
    # The guidance computer reads this off the same holder, and does not ask
    # for a monitor independent of the inner loop: X-Plane is the airplane,
    # the servos and the sensors.
    SIMULATOR = True
    # ATTLAW1, both read off the same holder. The capture's lag: X-Plane's
    # servos are within 1 deg of a commanded pitch in 2.5 to 3.6 s (XPB-034),
    # not ArduPlane's 5.8. The bank: they hold 0.7 to 1.1 deg past 15 deg
    # (XPB-034) and flew 26.8 deg on 25 (ATTX1), about 7% past; the guidance
    # computer commands a tenth less, so the bank flown stays inside the
    # limit.
    CAPTURE_LAG_S = 3.0
    BANK_OVERSHOOT = 0.1

    def __init__(self, parent, link, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.NAME = parent.name
        self.link = link
        self.clock = clock
        self.want = False           # asked to engage, and not yet let go
        self.engaged = False        # X-Plane's servos on and flying our command
        self.since = None           # when ENG was taken
        self.heard = None           # the last ILCMD of any kind
        self.att_old = False        # the command is old: flown as the last
        self.hold = (0.0, 0.0)      # the attitude at ENG, flown until the first command
        self.cmd = (0.0, 0.0)       # what is being written
        self.lat = self.vert = None
        self.was_on = False
        self.off_at = None
        self.asked = None
        self.clear = CLEAR_CYCLES   # a restart clears an override left set
        self.dropped = ""           # why it last let go, until the next ENG
        self._open()

    def _now(self):
        return self.clock()

    @property
    def fd_override(self):
        """True while this inner loop sets X-Plane's flight director override
        (from ENG until it lets go). The ``xplane`` plugin's crossfill link
        reads it off the holder of the inner-loop keys for the in-sim
        plugin's watchdog (ATTWDOG1)."""
        return self.want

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
            self.was_on, self.off_at, self.asked = False, None, None
            self._bounds_start(self.own(x), now, Levels(ATTITUDE, ATTITUDE))
            return
        if request.verb not in self.CAPS:
            self._say("%s is not available on this inner loop" % request.verb, now)
            return
        if not self.want:
            return                  # a target with no ENG: not ours to hold
        if request.target.lateral:
            self.lat = request.target
        else:
            self.vert = request.target

    def _release(self, why, now):
        """Let go: the override cleared, X-Plane's servos and flight director
        off, so X-Plane reads the pilot's yoke."""
        if self.want or self.engaged:
            self.link.cmnd(SERVOS_OFF)
        self.want = self.engaged = self.att_old = False
        self.lat = self.vert = None
        self.clear = CLEAR_CYCLES
        if why:
            self.dropped = why
            self._say(why, now)

    # ------------------------------------------------------------------
    # One cycle
    # ------------------------------------------------------------------
    def tick(self):
        if not self.enabled:
            return
        now = self.clock()
        self.link.poll()
        x = self.link.v
        fresh = self.link.at is not None and now - self.link.at <= LINK_LOSS_S
        for request in self._take():
            self.heard = now
            self._act(request, x, fresh, now)
        if self.want:
            self._fly(x, fresh, now)
        if not self.want and self.clear > 0:
            self.clear -= 1
            for name in OVERRIDES:
                self.link.dref(name, 0)
        self.publish(x, fresh, now)

    def _fly(self, x, fresh, now):
        if not fresh:
            return self._release("X-Plane link lost", now)
        if now - self.heard > COMMAND_LOSS_S:
            return self._release("Commands stopped", now)
        a = self._attitude(self.since, now)
        if a.release:
            return self._release(a.why, now)
        self.att_old = a.why == OLD
        if a.pitch is not None:
            pitch, bank, why = self._bounded(a, self.lat, self.vert, self.own(x), now)
            if why:
                return self._release(why, now)
        else:
            pitch, bank = self.hold
        self.cmd = (pitch, bank)
        self.link.dref(OVERRIDE, 1)
        self.link.dref(FD_PITCH, pitch)
        self.link.dref(FD_ROLL, bank)
        servos = x.get("servos", 0.0) > 0.5
        if servos:
            self.was_on, self.off_at = True, None
        elif self.was_on:
            # On, and now off: the sim's own disconnect, or a failure there.
            self.off_at = now if self.off_at is None else self.off_at
            if now - self.off_at >= SERVO_DROP_S:
                return self._release("X-Plane autopilot disconnected", now)
        else:
            if self.asked is None or now - self.asked >= SERVO_ASK_S:
                self.link.cmnd(SERVOS_ON)
                self.asked = now
            if now - self.since > ENGAGE_S:
                return self._release("X-Plane servos did not engage", now)
        self.engaged = servos and x.get("override", 0.0) > 0.5

    @staticmethod
    def own(x):
        """X-Plane's own state for the bounds (section 9.11): the same
        program's as the bus's, so not independent of it, and on the bench
        only a frozen VSI the response check would see."""
        tas, vy = x.get("tas"), x.get("vy")
        return Own(x.get("alt"), x.get("vs"), x.get("heading"), x.get("track"),
                   x.get("pitch"), x.get("roll"), None if tas is None else tas / MPS_PER_KT,
                   None if vy is None else vy / M_PER_FT * 60.0)

    # ------------------------------------------------------------------
    # The keys
    # ------------------------------------------------------------------
    def publish(self, x, fresh, now):
        msg = self._said(now) or self.dropped
        if not fresh and not msg:
            msg = "No X-Plane"
        if self.engaged and self.att_old and not msg:
            msg = OLD
        on = self.engaged
        w = self.parent.db_write
        w("ILENG", on)
        w("ILLAT", str(self.lat) if on and self.lat else "")
        w("ILVERT", str(self.vert) if on and self.vert else "")
        # The command as flown, every cycle (3.6.1): the guidance
        # computer's anti-windup reads it.
        w("ILROLL", round(self.cmd[1] if on else 0.0, 2))
        w("ILPITCH", round(self.cmd[0] if on else 0.0, 2))
        w("ILCAPS", ",".join(self.CAPS) if fresh else "")
        w("ILMON", ",".join(self.MON_WORDS))
        w("ILMSG", msg)
        if fresh and "roll" in x and "pitch" in x:
            w("ILAROLL", round(x["roll"], 2))
            w("ILAPITCH", round(x["pitch"], 2))
        # The pilot's own datum: this inner loop holds no altitude.
        w("ILDATUM", 0.0)

    def close(self):
        if self.enabled:
            self._release("", self.clock())
            for name in OVERRIDES:
                self.link.dref(name, 0)
        super().close()


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        self.inner = None
        self.link = None
        self.rate_hz = max(RATE_MIN_HZ, min(50, int(config.get("rate_hz", RATE_HZ))))

    def worker_setup(self):
        host = self.config.get("ipaddress")
        if not host:
            raise plugin.PluginFail("%s: off: no ipaddress (the X-Plane machine)" % self.name)
        self.link = Link(host, self.config.get("port", 49000), self.rate_hz)
        self.inner = XplaneInner(self, self.link, self.config)
        if not self.inner.enabled:
            raise plugin.PluginFail("%s: off (see the line above)" % self.name)
        self.log.info("%s: X-Plane at %s is the inner loop, at attitude level; "
                      "simulators only", self.name, host)

    def loop_body(self):
        start = time.monotonic()
        self.inner.tick()
        self.stopping.wait(max(0.0, 1.0 / self.rate_hz - (time.monotonic() - start)))

    def stop(self):
        try:
            super().stop()
        finally:
            if self.inner is not None:
                self.inner.close()
            if self.link is not None:
                self.link.close()

    def get_status(self):
        i = self.inner
        if i is None or not i.enabled:
            return {"State": "off"}
        return {"Engaged": i.engaged,
                "Command": "pitch %.1f bank %.1f" % i.cmd if i.engaged else "none",
                "Last drop": i.dropped or "none"}
