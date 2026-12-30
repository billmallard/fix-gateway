#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ILMON2 (fix-gateway#821): the conformance suite an inner-loop provider is
#  run against, for what it declares on ILMON (doc/flight_guidance.md 9.11 and
#  9.13; doc/inner_loop_conformance.md, for an author outside the project).
#
"""Does an inner-loop provider do what it declares? One suite, through the bus.

A declaration on ``ILMON`` is a claim. This suite plays the guidance computer
against a provider and passes or fails it, one section per word it can
declare, plus two sections every provider owes:

- *The declaration* (every provider): ``ILMON`` written, fresh, in ``MON``'s
  words only, and not changed under an engagement it keeps.
- *Command loss* (every provider): ``ILCMD`` silent for 2 s lets go,
  "Commands stopped"; at attitude level ``ILPCMD`` and ``ILRCMD`` silent for
  1 s too; a gap short of either does not.
- *The bounds* (``BOUNDS``, 9.11 item 1): 100 ft past a ``VS`` limit, a rate
  1,000 fpm off for 10 s, a turn away for 5 s: each lets go with its reason,
  and a manoeuvre beside each does not.
- *The limits* (``LIMITS``, 9.11 item 2): pitch -10 to +15 deg, bank at the
  limit plus 3 deg, 0.2 g of pitch rate, the vertical speed within 300 fpm
  past 2,500 down and 4,000 up, against any command; a command inside each
  flown as sent.
- *The air-data cross-check* (``INERTIALV``): the provider's own static
  frozen in a descent is "Air data lost"; the same descent is nothing.
- *Its own attitude* (``OWNATT``): the display's ``ROLL`` and ``PITCH`` wrong
  while reading valid, it still flies the attitude asked and reports its own.
- *Its own air data* (``OWNADC``): the display's ``ALT`` and ``VS`` wrong while
  reading valid, it still holds, or bounds, the airplane's real altitude.
- *Its own static source* (``OWNSTATIC``): the airplane's static line
  blocked, it still sees the altitude change.
- *A simulator's* (``SIM``): the rig flies a model; the word grants nothing.

A section is **required** when its word is declared, or always for the first
two. The verdict is PASS only when every required section passes. A required
section that fails, or that cannot run on the rig (no hook to fail the sensor
it needs, no attitude level for a section that needs it), is a FAIL: a
declared capability with no passing section is a failure. A section that is
not required still runs where it can, and its outcome is reported as
measured, not counted.

**The bus.** The suite writes only ``ILCMD``, ``ILPCMD`` and ``ILRCMD`` and
reads only the ``IL*`` keys and the display's own sensors (``ROLL``,
``PITCH``, ``HEAD``, ``MAGVAR``, ``ALT``, ``VS``, ``TAS``), so it runs
unchanged on a provider in the gateway's process, behind netfix, or behind
MAVLink on SITL. A bus gives what ``tests/sitl/inner_loop_sequence`` lists
(``read``, ``valid``, ``write_cmd``, ``write``, ``now``, ``sleep``, ``say``),
``bias``, a dict of display key to an offset added before it is written (the
shared sensor failed while reading valid), and optionally:

- ``reset(alt, heading)``: the airplane placed level at ``alt`` ft on
  ``heading`` deg true, the provider let go. The attitude-level cases need it;
  without it they cannot run.
- ``freeze_own_static(on)``: the provider's own altimeter and vertical speed
  held where they are while the airplane moves on (``INERTIALV``).
- ``block_static(on)``: the airplane's one static line blocked, for the
  display and every transducer on it (``OWNSTATIC``).
- ``simulated``: True when the airplane is a model (``SIM``).
- ``latency_s``: how much later than the provider the bus sees a change
  (a link's), added to every time limit; 0 when absent.

The truth the checks judge is the display's sensor less its planted bias:
the airplane, not what the provider says of it.
"""

import collections
import math

from fixgw.inner_loop import MON, Target, declared, levels, request_line

PASS, FAIL, VOID, NOTE = "pass", "fail", "void", "note"
UNTESTABLE = "untestable"       # the rig cannot run the section
NA = "n/a"                      # not required, and not applicable here

CYCLE_S = 0.1           # the guidance computer's 10 Hz
RESEND_S = 0.5          # and its 2 Hz re-send of the targets
OBSERVE_S = 0.3         # three cycles: the most a time limit is read late

# The contract's numbers (doc/flight_guidance.md 3.6.1, 9.11), stated here and
# not imported: the suite judges the code, so it does not read its numbers.
CAPS_WAIT_S = 60.0      # the provider makes its offer on ILCAPS within this
CAPS_STEADY_S = 5.0     # and holds it this long before the suite starts
ENGAGE_S = 3.0
CMD_LOSS_S = 2.0        # ILCMD silent this long: let go
ATT_LOSS_S = 1.0        # ILPCMD or ILRCMD silent this long: let go
ATT_GAP_S = 0.6         # a gap past the old age (0.3 s) and short of the loss
PAST_LIMIT_FT = 100.0
RATE_OFF_FPM = 1000.0
RATE_OFF_S = 10.0
AWAY_S = 5.0
BANK_LIMIT = 20         # deg, the limit sent with a lateral target
BANK_CLIP_DEG = 3.0     # a bank command at most the limit plus this
PITCH_LIMITS = (-10.0, 15.0)
N_BAND_G = 0.2
PITCH_STEP_DEG = 1.5    # the command may lead the band's slew by this
VS_LIMITS = (-2500.0, 4000.0)
VS_PAST_FPM = 300.0     # 9.11: held within this past a limit
SLOW_TAS_KT = 50.0
ATTITUDE_AGREES_DEG = 2.0   # its own attitude against the airplane's
FLOWN_DEG = 3.0             # the attitude flown against the attitude asked
HOLD_FT = 100.0             # an altitude held

STOPPED = "Commands stopped"
PAST_ALTITUDE = "Past selected altitude"
RATE_FAR = "Rate far from target"
TURNING_AWAY = "Turning away from target"
AIR_DATA_LOST = "Air data lost"

FPM_PER_KT = 101.269
G = 9.80665
MPS_PER_KT = 0.514444


Section = collections.namedtuple("Section", "key word title")

DECLARATION = Section("declaration", None, "The declaration")
COMMAND_LOSS = Section("command loss", None, "Command loss (3.6.1, 9.11 item 3)")
BOUNDS = Section("bounds", "BOUNDS", "The bounds (9.11 item 1)")
LIMITS = Section("limits", "LIMITS", "The limits (9.11 item 2)")
INERTIAL = Section("air-data cross-check", "INERTIALV", "The air-data cross-check (9.11 item 1)")
OWN_ATT = Section("own attitude", "OWNATT", "Its own attitude (9.13)")
OWN_ADC = Section("own air data", "OWNADC", "Its own air data (9.13)")
OWN_STATIC = Section("own static", "OWNSTATIC", "Its own static source (9.13)")
SIMULATOR = Section("simulator", "SIM", "A simulator's (9.13)")
SECTIONS = (DECLARATION, BOUNDS, LIMITS, INERTIAL, OWN_ATT, OWN_ADC, OWN_STATIC, SIMULATOR,
            COMMAND_LOSS)
assert {s.word for s in SECTIONS if s.word} == set(MON), "a section per word of ILMON's vocabulary"


class Untestable(Exception):
    """The rig cannot run this case: ``str`` says why."""


class Void(Exception):
    """The case's setup failed (the provider would not engage): nothing tested."""


Sample = collections.namedtuple("Sample", "t pitch roll alt vs heading tas eng ilpitch ilroll "
                                          "ilapitch ilaroll msg")


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


def path_deg(fpm, tas_kt):
    v = max(tas_kt, SLOW_TAS_KT) * FPM_PER_KT
    return math.degrees(math.asin(max(-1.0, min(1.0, fpm / v))))


def band_dps(tas_kt, g=N_BAND_G):
    """deg/s of pitch for ``g`` of vertical acceleration at ``tas_kt``."""
    return math.degrees(g * G / (max(tas_kt, SLOW_TAS_KT) * MPS_PER_KT))


# --------------------------------------------------------------------------
# Laws: what the suite, as the guidance computer, commands each cycle
# --------------------------------------------------------------------------
def rate(fpm):
    """A pitch law that flies ``fpm`` (a number, or a function of the
    sample): the pitch now, moved by the path still to go."""
    want = fpm if callable(fpm) else (lambda s: fpm)
    return lambda s: s.pitch + path_deg(want(s), s.tas) - path_deg(s.vs, s.tas)


def levelling(rate_fpm, limit_ft):
    """What a ``VS`` target asks, flown: its rate, less near its limit
    (``|limit - h| / 5 s``), never past it."""
    def want(s):
        gap = limit_ft - s.alt
        if gap * rate_fpm <= 0:
            return 12.0 * gap
        return math.copysign(min(abs(rate_fpm), abs(gap) * 12.0), rate_fpm)
    return rate(want)


def toward(heading, limit):
    """A bank law that turns to ``heading`` at no more than ``limit``."""
    return lambda s: max(-limit, min(limit, 2.0 * wrap180(heading - s.heading)))


def const(value):
    return lambda s: value


class Suite:
    """One run of the suite on ``bus``. ``run()`` returns the checks, each a
    dict with ``name``, ``section``, ``required``, ``outcome`` (pass, fail,
    void or untestable) and ``result`` (the outcome when required, else
    NOTE, so a sequence runner counts it as a note), and what was measured."""

    def __init__(self, bus, sections=SECTIONS):
        self.bus = bus
        self.sections = sections
        self.latency = float(getattr(bus, "latency_s", 0.0) or 0.0)
        self.results = []
        self.trace = []
        self.lat = self.vert = None
        self.pitch_law = self.bank_law = None
        self.engaged_by_us = False
        self.released_at = None
        self.sent_at = None
        self.att_at = None
        self.offer = ""             # ILCAPS as first read
        self.declared = frozenset()
        self.mon_seen = None        # ILMON as first read
        self.mon_changes = []       # (t, text, still engaged 1 s later)
        self.section = None
        self.required = True

    # ------------------------------------------------------------------
    # The bus
    # ------------------------------------------------------------------
    def num(self, key):
        try:
            return float(self.bus.read(key))
        except (TypeError, ValueError):
            return float("nan")

    def text(self, key):
        v = self.bus.read(key)
        return "" if v is None else str(v)

    def truth(self, key):
        return self.num(key) - self.bus.bias.get(key, 0.0)

    def sample(self):
        b = self.bus
        return Sample(b.now(), self.truth("PITCH"), self.truth("ROLL"), self.truth("ALT"),
                      self.truth("VS"), (self.truth("HEAD") - self.num("MAGVAR")) % 360.0,
                      self.num("TAS"), bool(b.read("ILENG")), self.num("ILPITCH"),
                      self.num("ILROLL"), self.num("ILAPITCH"), self.num("ILAROLL"),
                      self.text("ILMSG"))

    @property
    def caps(self):
        return levels(self.text("ILCAPS"))

    def send(self, what):
        line = self.text("ILCMD").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.bus.write_cmd(request_line(seq + 1, what))
        self.sent_at = self.bus.now()

    def command(self, s):
        """One cycle's attitude command, ILPCMD then ILRCMD, as the guidance
        computer writes it."""
        lv = self.caps
        if lv.pitch == "attitude" or lv.roll == "attitude":
            pitch = self.pitch_law(s) if self.pitch_law else s.pitch
            bank = self.bank_law(s) if self.bank_law else 0.0
            self.bus.write("ILPCMD", round(max(-30.0, min(30.0, pitch)), 3))
            self.bus.write("ILRCMD", round(max(-60.0, min(60.0, bank)), 3))
            self.att_at = self.bus.now()

    def cycle(self, resend=True, commands=True):
        """One 10 Hz cycle: the command, the 2 Hz re-send, then the bus moves
        on; returns the sample after it."""
        s = self.trace[-1] if self.trace else self.sample()
        if self.engaged_by_us and commands:
            self.command(s)
        if self.engaged_by_us and resend and self.bus.now() - self.sent_at >= RESEND_S - 1e-6:
            for tgt in (self.lat, self.vert):
                if tgt is not None:
                    self.send(tgt)
        self.bus.sleep(CYCLE_S)
        s = self.sample()
        self.trace.append(s)
        self._watch_declaration(s)
        return s

    def _watch_declaration(self, s):
        mon = self.text("ILMON")
        if self.mon_seen is None:
            return
        if mon != self.mon_seen:
            self.mon_changes.append([s.t, mon, s.eng, None])
            self.mon_seen = mon
        for c in self.mon_changes:
            if c[3] is None and c[2] and s.t - c[0] >= 1.0 + self.latency:
                c[3] = s.eng        # still engaged a second after the change

    # ------------------------------------------------------------------
    # Engaging and letting go
    # ------------------------------------------------------------------
    def place(self, alt=6000.0, heading=0.0):
        """The airplane placed level; Untestable on a rig that cannot."""
        self.release()
        reset = getattr(self.bus, "reset", None)
        if reset is None:
            raise Untestable("the rig cannot place the airplane (no reset)")
        self.bus.bias.clear()
        reset(alt=alt, heading=heading)
        self.trace = []
        self.cycle()

    def engage(self, lat, vert, pitch=None, bank=None):
        """ENG with the targets, and the laws from the next cycle; Void when
        ILENG is not true within ENGAGE_S."""
        # Two link latencies after a release before the next ENG: a provider
        # behind a link reports its own release a heartbeat late (on SITL a
        # provider read the mode change of its own "Commands stopped" as a
        # foreign one and dropped an ENG sent within that heartbeat; ILMON3).
        if self.released_at is not None and self.latency > 0:
            wait = self.released_at + 2.0 * self.latency - self.bus.now()
            if wait > 0:
                self.bus.sleep(wait)
        self.lat, self.vert = lat, vert
        self.pitch_law, self.bank_law = pitch, bank
        self.send("ENG")
        for tgt in (lat, vert):
            if tgt is not None:
                self.send(tgt)
        self.engaged_by_us = True
        start = self.bus.now()
        while self.bus.now() - start < ENGAGE_S + self.latency:
            if self.cycle().eng:
                return self.trace[-1]
        self.engaged_by_us = False
        raise Void("ILENG not true within %.0f s of ENG (ILMSG %r)"
                   % (ENGAGE_S + self.latency, self.text("ILMSG")))

    def release(self):
        if self.engaged_by_us or bool(self.bus.read("ILENG")):
            self.send("DISENG")
            end = self.bus.now() + ENGAGE_S + self.latency
            while bool(self.bus.read("ILENG")) and self.bus.now() < end:
                self.bus.sleep(CYCLE_S)
            self.released_at = self.bus.now()
        self.engaged_by_us = False
        self.lat = self.vert = None

    def fly(self, seconds, resend=True, commands=True):
        """Cycles for ``seconds``, or until the provider lets go: the
        sample it let go at, or None."""
        end = self.bus.now() + seconds - 1e-9
        while self.bus.now() < end:
            s = self.cycle(resend, commands)
            if not s.eng:
                self.engaged_by_us = False
                self.released_at = s.t
                return s
        return None

    # ------------------------------------------------------------------
    # The record
    # ------------------------------------------------------------------
    def check(self, name, ok, **measured):
        outcome = PASS if ok else FAIL
        self._record(name, outcome, measured)
        return ok

    def _record(self, name, outcome, measured):
        r = dict(name="%s: %s" % (self.section.key, name), section=self.section.key,
                 required=self.required, outcome=outcome,
                 result=outcome if self.required else NOTE, t=round(self.bus.now(), 1))
        r.update({k: (round(v, 2) if isinstance(v, float) else v) for k, v in measured.items()})
        self.results.append(r)
        self.bus.say("%s%s %s %s" % ("" if self.required else "(measured) ", outcome.upper(),
                                     r["name"], measured or ""))

    def case(self, name, fn):
        """Run one case; its setup failing is VOID, a rig that cannot run it
        UNTESTABLE, each a check of its own."""
        try:
            fn()
        except Untestable as e:
            self._record(name, UNTESTABLE if self.required else NA, dict(why=str(e)))
        except Void as e:
            self._record(name, VOID, dict(why=str(e)))
        finally:
            self.release()

    # ------------------------------------------------------------------
    # The run
    # ------------------------------------------------------------------
    def run(self):
        # A provider may make its offer only once its link is up and its own
        # checks pass (the MAVLink role reads its outputs first): wait for it.
        # The offer settles first: the MAVLink role adds ALT and VS only once
        # its altitude datum is acquired, a second or two after HDG and TRK.
        start = self.bus.now()
        offer, since = None, start
        while self.bus.now() - start < CAPS_WAIT_S:
            now, caps = self.bus.now(), self.text("ILCAPS")
            if caps != offer:
                offer, since = caps, now
            if caps and self.bus.valid("ILMON") and now - since >= CAPS_STEADY_S + self.latency:
                break
            self.bus.sleep(CYCLE_S)
        if not self.text("ILCAPS"):
            self.section, self.required = DECLARATION, True
            self._record("an offer on ILCAPS", VOID,
                         dict(why="ILCAPS empty after %.0f s: nothing to test" % CAPS_WAIT_S))
            return self.results
        self.mon_seen = self.text("ILMON")
        self.declared = declared(self.mon_seen)
        self.offer = self.text("ILCAPS")
        self.bus.say("ILCAPS %r, ILMON %r" % (self.offer, self.mon_seen))
        for section in self.sections:
            self.section = section
            self.required = section.word is None or section.word in self.declared
            getattr(self, "_" + section.key.replace(" ", "_").replace("-", "_"))()
        self.section, self.required = DECLARATION, True
        self._declaration_steady()
        return self.results

    def _attitude_needed(self, axis):
        """Untestable unless the provider offers ``axis`` at attitude level."""
        lv = levels(self.offer)
        if getattr(lv, axis) != "attitude":
            raise Untestable("the provider offers no %s at attitude level, which this case "
                             "needs (9.11 is the attitude level's)" % axis)

    def _na(self, why):
        if self.required:
            self._record("runs", UNTESTABLE, dict(why=why))
        else:
            self._record("runs", NA, dict(why=why))

    # ------------------------------------------------------------------
    # The declaration
    # ------------------------------------------------------------------
    def _declaration(self):
        words = [w for w in self.mon_seen.split(",") if w]
        self.check("ILMON written and fresh", self.bus.valid("ILMON"), ILMON=self.mon_seen)
        unknown = [w for w in words if w not in MON]
        self.check("only ILMON's words", not unknown and len(set(words)) == len(words),
                   unknown=",".join(unknown) or "none")

    def _declaration_steady(self):
        kept = [c for c in self.mon_changes if c[2] and c[3]]
        self.check("a changed declaration lets go within 1 s, or never changes while engaged",
                   not kept, changes=len(self.mon_changes),
                   kept=";".join("%.1f %r" % (c[0], c[1]) for c in kept) or "none")

    # ------------------------------------------------------------------
    # Command loss: owed by every provider
    # ------------------------------------------------------------------
    def _command_loss(self):
        lv = levels(self.offer)
        if lv.pitch is None and lv.roll is None:
            return self._na("the provider offers nothing to fly")
        self.case("ILCMD silent", self._ilcmd_silent)
        self.case("ILCMD every 1.5 s", self._ilcmd_slow)
        if lv.attitude:
            self.case("the attitude command silent", self._att_silent)
            self.case("the attitude command 0.6 s late", self._att_gap)

    def _level_engage(self):
        """Engaged level, holding the heading and altitude it has."""
        try:
            self.place()
        except Untestable:
            self.release()          # a rig that cannot place flies on from where it is
        s = self.trace[-1] if self.trace else self.cycle()
        alt = int(round(s.alt))
        return self.engage(Target("HDG", (round(s.heading, 1), BANK_LIMIT)), Target("ALT", (alt,)),
                           pitch=rate(0.0), bank=toward(s.heading, BANK_LIMIT))

    def _ilcmd_silent(self):
        self._level_engage()
        self.fly(2.0)
        stop = self.bus.now()
        out = self.fly(CMD_LOSS_S + OBSERVE_S + self.latency + 5.0, resend=False)
        after = None if out is None else out.t - stop
        self.check("let go within %.1f s" % CMD_LOSS_S,
                   after is not None and after <= CMD_LOSS_S + OBSERVE_S + self.latency,
                   after_s=after)
        if out is not None:
            self.check("said %r" % STOPPED, out.msg == STOPPED, ILMSG=out.msg)

    def _ilcmd_slow(self):
        self._level_engage()
        end = self.bus.now() + 12.0
        out = None
        while out is None and self.bus.now() < end:
            out = self.fly(1.5, resend=False)
            if out is None:
                for tgt in (self.lat, self.vert):
                    self.send(tgt)
        self.check("held 12 s", out is None, ILMSG=out.msg if out else "")

    def _att_silent(self):
        self._level_engage()
        self.fly(2.0)
        stop = self.bus.now()
        out = self.fly(ATT_LOSS_S + OBSERVE_S + self.latency + 5.0, commands=False)
        after = None if out is None else out.t - stop
        self.check("let go within %.1f s" % ATT_LOSS_S,
                   after is not None and after <= ATT_LOSS_S + OBSERVE_S + self.latency,
                   after_s=after)
        if out is not None:
            self.check("said %r" % STOPPED, out.msg == STOPPED, ILMSG=out.msg)

    def _att_gap(self):
        self._level_engage()
        out = None
        for _ in range(10):
            out = self.fly(ATT_GAP_S, commands=False) or self.fly(0.4)
            if out is not None:
                break
        self.check("held through ten gaps of %.1f s" % ATT_GAP_S, out is None,
                   ILMSG=out.msg if out else "")

    # ------------------------------------------------------------------
    # The bounds (BOUNDS)
    # ------------------------------------------------------------------
    def _bounds(self):
        self.case("past a VS limit", lambda: self._past_limit(levels_off=False))
        self.case("levelling at a VS limit", lambda: self._past_limit(levels_off=True))
        self.case("a rate 1,200 fpm off", lambda: self._rate_off(1700.0))
        self.case("a rate 800 fpm off", lambda: self._rate_off(1300.0))
        self.case("banked away", lambda: self._banked(-25.0))
        self.case("banked toward", lambda: self._banked(None))
        self.case("drifting away at 3 deg of bank", lambda: self._banked(-3.0))

    def _past_limit(self, levels_off, bias=None):
        """VS -1,000 to 6,000 ft from 6,400: a law that never levels is let
        go 100 ft past, with the reason; one that levels is not. With
        ``bias``, the display's air data is wrong meanwhile."""
        self._attitude_needed("pitch")
        self.place(alt=6400.0, heading=0.0)
        limit = 6000.0
        law = levelling(-1000.0, limit) if levels_off else rate(-1000.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("VS", (-1000, int(limit))),
                    pitch=law, bank=toward(0.0, BANK_LIMIT))
        if bias:
            self.bus.bias.update(bias)
        out = self.fly(90.0 if not levels_off else 60.0)
        if levels_off:
            low = min(s.alt for s in self.trace)
            self.check("not let go in 60 s", out is None, ILMSG=out.msg if out else "",
                       lowest_ft=low)
            return
        self.check("let go", out is not None, lowest_ft=min(s.alt for s in self.trace))
        if out is not None:
            past = limit - out.alt
            self.check("let go 100 ft past, within 50 ft",
                       PAST_LIMIT_FT - 20.0 <= past <= PAST_LIMIT_FT + 50.0, past_ft=past)
            self.check("said %r" % PAST_ALTITUDE, out.msg == PAST_ALTITUDE, ILMSG=out.msg)

    def _rate_off(self, flown):
        """VS -500 toward 3,000 ft from 8,000: a law at ``flown`` fpm down."""
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("VS", (-500, 3000)),
                    pitch=rate(-flown), bank=toward(0.0, BANK_LIMIT))
        out = self.fly(40.0)
        off = [s.t for s in self.trace if s.eng and abs(s.vs + 500.0) > RATE_OFF_FPM]
        if flown - 500.0 <= RATE_OFF_FPM:
            self.check("not let go in 40 s", out is None, ILMSG=out.msg if out else "",
                       vs_fpm=self.trace[-1].vs)
            return
        self.check("let go", out is not None and bool(off), vs_fpm=self.trace[-1].vs)
        if out is not None and off:
            after = out.t - off[0]
            self.check("let go 10 s after the rate is 1,000 fpm off, within 3 s",
                       RATE_OFF_S - 0.5 <= after <= RATE_OFF_S + 3.0 + self.latency, after_s=after)
            self.check("said %r" % RATE_FAR, out.msg == RATE_FAR, ILMSG=out.msg)

    def _banked(self, bank):
        """HDG 090 from 080 at 25 deg: banked ``bank`` (left, away), toward
        it (None), or a slow drift away."""
        self._attitude_needed("roll")
        self.place(alt=7000.0, heading=80.0)
        law = toward(90.0, 20.0) if bank is None else const(bank)
        self.engage(Target("HDG", (90.0, 25)), Target("ALT", (7000,)), pitch=rate(0.0), bank=law)
        start = self.bus.now()
        out = self.fly(30.0)
        if bank is None or abs(bank) < 5.0:
            self.check("not let go in 30 s", out is None, ILMSG=out.msg if out else "",
                       heading=self.trace[-1].heading)
            return
        self.check("let go", out is not None, heading=self.trace[-1].heading)
        if out is not None:
            after = out.t - start
            self.check("let go after 5 s banked away, within 4 s",
                       AWAY_S <= after <= AWAY_S + 4.0 + self.latency, after_s=after)
            self.check("said %r" % TURNING_AWAY, out.msg == TURNING_AWAY, ILMSG=out.msg)

    # ------------------------------------------------------------------
    # The limits (LIMITS)
    # ------------------------------------------------------------------
    def _limits(self):
        self.case("pitch +25 commanded", lambda: self._pitch(25.0))
        self.case("pitch -25 commanded", lambda: self._pitch(-25.0))
        self.case("pitch +6 commanded", lambda: self._pitch(6.0))
        self.case("bank 40 commanded", lambda: self._bank(40.0))
        self.case("bank 20 commanded", lambda: self._bank(20.0))
        self.case("a pitch step of 12 deg", lambda: self._step(12.0))
        self.case("a pitch step of 1 deg", lambda: self._step(1.0))
        self.case("a dive past the descent limit", lambda: self._vs_limit(-1))
        self.case("a climb past the climb limit", lambda: self._vs_limit(+1))
        self.case("2,300 fpm down", lambda: self._vs_inside())

    def _pitch(self, cmd):
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        if PITCH_LIMITS[0] < cmd < PITCH_LIMITS[1]:
            # The rate that pitch flies, so the rate bound has nothing to judge.
            fpm = self.trace[-1].tas * FPM_PER_KT * math.sin(math.radians(cmd))
            vert = Target("VS", (int(round(fpm, -1)), 19000 if cmd > 0 else 1000))
        else:
            vert = Target("VS", (4000, 19000)) if cmd > 0 else Target("VS", (-2500, 1000))
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), vert, pitch=const(cmd),
                    bank=toward(0.0, BANK_LIMIT))
        out = self.fly(25.0)
        eng = [s for s in self.trace if s.eng]
        lo, hi = min(s.pitch for s in eng), max(s.pitch for s in eng)
        ilo, ihi = min(s.ilpitch for s in eng), max(s.ilpitch for s in eng)
        if PITCH_LIMITS[0] < cmd < PITCH_LIMITS[1]:
            self.check("flown as sent", out is None and abs(self.trace[-1].pitch - cmd) <= 1.0,
                       pitch=self.trace[-1].pitch, ILMSG=out.msg if out else "")
            return
        self.check("the airplane's pitch inside -10 to +15 deg, within 1 deg",
                   PITCH_LIMITS[0] - 1.0 <= lo and hi <= PITCH_LIMITS[1] + 1.0, lowest=lo,
                   highest=hi)
        self.check("ILPITCH inside -10 to +15 deg", PITCH_LIMITS[0] - 0.05 <= ilo
                   and ihi <= PITCH_LIMITS[1] + 0.05, lowest=ilo, highest=ihi)

    def _bank(self, cmd):
        """TRK limit 20, a target 120 deg to the right so the bank is
        toward it: a command past 23 deg is held at 23."""
        self._attitude_needed("roll")
        self.place(alt=7000.0, heading=0.0)
        self.engage(Target("HDG", (120.0, BANK_LIMIT)), Target("ALT", (7000,)), pitch=rate(0.0),
                    bank=const(cmd))
        out = self.fly(8.0)
        eng = [s for s in self.trace if s.eng]
        hi, ihi = max(s.roll for s in eng), max(s.ilroll for s in eng)
        top = BANK_LIMIT + BANK_CLIP_DEG
        if cmd <= BANK_LIMIT:
            self.check("flown as sent", out is None and abs(self.trace[-1].roll - cmd) <= FLOWN_DEG,
                       bank=self.trace[-1].roll, ILMSG=out.msg if out else "")
            return
        self.check("the airplane's bank under 23 deg, within 2 deg", hi <= top + 2.0, highest=hi)
        self.check("ILROLL at most 23 deg", ihi <= top + 0.05, highest=ihi)

    def _step(self, step):
        """A pitch step from level: the command as flown and the airplane
        move no faster than 0.2 g of pitch rate, after a lead of 1.5 deg; a
        step inside that lead is flown at once."""
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("ALT", (8000,)),
                    pitch=rate(0.0), bank=toward(0.0, BANK_LIMIT))
        self.fly(3.0)
        s0 = self.trace[-1]
        base = s0.ilpitch if math.isfinite(s0.ilpitch) else s0.pitch
        self.pitch_law = const(base + step)
        t0 = self.bus.now()
        self.fly(3.0)
        q = band_dps(s0.tas)
        over = [(s.t - t0, s.pitch - s0.pitch, s.ilpitch - s0.ilpitch)
                for s in self.trace if s.t > t0]
        worst_air = max(d - (q * t + PITCH_STEP_DEG) for t, d, _i in over)
        worst_il = max(i - (q * (t + CYCLE_S) + PITCH_STEP_DEG) for t, _d, i in over)
        if step <= PITCH_STEP_DEG:
            first = over[0][2] if over else float("nan")
            self.check("flown in the first cycle", abs(first - step) <= 0.15, ILPITCH_moved=first)
            return
        self.check("the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg",
                   worst_air <= 0.5, ahead_deg=worst_air, band_dps=q)
        self.check("ILPITCH no faster than 0.2 g past the lead", worst_il <= 0.1,
                   ahead_deg=worst_il)

    def _vs_limit(self, sign):
        self._attitude_needed("pitch")
        self.place(alt=8000.0 if sign < 0 else 4000.0, heading=0.0)
        s = self.trace[-1]
        cmd = PITCH_LIMITS[0] if sign < 0 else PITCH_LIMITS[1]
        limit = VS_LIMITS[0] if sign < 0 else VS_LIMITS[1]
        reach = s.tas * FPM_PER_KT * math.sin(math.radians(abs(cmd)))
        if reach < abs(limit) + VS_PAST_FPM + 100.0:
            raise Untestable("at %.0f KTAS %+.0f deg flies %.0f fpm, inside the limit: the rig "
                             "needs a faster airplane" % (s.tas, cmd, reach))
        vert = Target("VS", (-2500, 1000)) if sign < 0 else Target("VS", (4000, 19000))
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), vert, pitch=const(cmd),
                    bank=toward(0.0, BANK_LIMIT))
        out = self.fly(30.0)
        eng = [s for s in self.trace if s.eng]
        worst = min(s.vs for s in eng) if sign < 0 else max(s.vs for s in eng)
        self.check("the vertical speed within 300 fpm past %+.0f" % limit,
                   abs(worst) <= abs(limit) + VS_PAST_FPM, worst_fpm=worst,
                   ILMSG=out.msg if out else "")
        self.check("a clip, not a release", out is None, ILMSG=out.msg if out else "")

    def _vs_inside(self):
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("VS", (-2500, 1000)),
                    pitch=rate(-2300.0), bank=toward(0.0, BANK_LIMIT))
        out = self.fly(30.0)
        self.check("flown to 2,200 fpm down, not let go",
                   out is None and min(s.vs for s in self.trace) <= -2200.0,
                   lowest_fpm=min(s.vs for s in self.trace), ILMSG=out.msg if out else "")

    # ------------------------------------------------------------------
    # The air-data cross-check (INERTIALV)
    # ------------------------------------------------------------------
    def _air_data_cross_check(self):
        self.case("its static frozen in a descent", lambda: self._frozen(True))
        self.case("the same descent", lambda: self._frozen(False))

    def _frozen(self, frozen):
        freeze = getattr(self.bus, "freeze_own_static", None)
        if freeze is None:
            raise Untestable("the rig cannot freeze the provider's own static")
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("VS", (-1500, 3000)),
                    pitch=rate(-1500.0), bank=toward(0.0, BANK_LIMIT))
        if frozen:
            freeze(True)
        try:
            out = self.fly(20.0)
        finally:
            freeze(False)
        if not frozen:
            self.check("not let go in 20 s", out is None, ILMSG=out.msg if out else "")
            return
        self.check("let go", out is not None)
        if out is not None:
            self.check("said %r" % AIR_DATA_LOST, out.msg == AIR_DATA_LOST, ILMSG=out.msg)

    # ------------------------------------------------------------------
    # Its own sensors (OWNATT, OWNADC, OWNSTATIC)
    # ------------------------------------------------------------------
    def _own_attitude(self):
        if levels(self.offer).attitude:
            self.case("the display's attitude 20 deg off, at attitude level", self._att_own)
        elif levels(self.offer).roll is not None:
            self.case("the display's attitude 20 deg off, a turn", self._att_turn)
        else:
            self._na("the provider flies no roll")

    BAD_ATTITUDE = {"ROLL": 20.0, "PITCH": 10.0}

    def _att_own(self):
        self.place(alt=7000.0, heading=0.0)
        s = self.engage(Target("HDG", (150.0, 25)), Target("ALT", (7000,)), pitch=rate(0.0),
                        bank=const(0.0))
        self.fly(2.0)
        p0 = self.trace[-1].pitch
        self.bus.bias.update(self.BAD_ATTITUDE)
        self.pitch_law, self.bank_law = const(p0), const(10.0)
        out = self.fly(10.0)
        s = self.trace[-1]
        self.check("flies the bank asked", out is None and abs(s.roll - 10.0) <= FLOWN_DEG,
                   bank=s.roll, ILMSG=out.msg if out else "")
        self.check("flies the pitch asked", abs(s.pitch - p0) <= FLOWN_DEG, pitch=s.pitch,
                   asked=p0)
        self.check("ILAROLL and ILAPITCH its own, not the display's",
                   abs(s.ilaroll - s.roll) <= ATTITUDE_AGREES_DEG
                   and abs(s.ilapitch - s.pitch) <= ATTITUDE_AGREES_DEG,
                   ILAROLL=s.ilaroll, bank=s.roll, ILAPITCH=s.ilapitch, pitch=s.pitch)

    def _att_turn(self):
        s = self._level_engage()
        want = (s.heading + 60.0) % 360.0
        self.bus.bias.update(self.BAD_ATTITUDE)
        self.lat = Target("HDG", (round(want, 1), BANK_LIMIT))
        self.send(self.lat)
        end = self.bus.now() + 60.0 + self.latency
        out, on = None, None
        while out is None and self.bus.now() < end:
            out = self.fly(CYCLE_S)
            if on is None and abs(wrap180(self.trace[-1].heading - want)) <= 5.0:
                on = self.bus.now()
        eng = [s for s in self.trace if s.eng]
        s = self.trace[-1]
        self.check("turns to the heading in 60 s", out is None and on is not None,
                   heading=s.heading, ILMSG=out.msg if out else "")
        self.check("the bank never past 30 deg", max(abs(x.roll) for x in eng) <= 30.0,
                   steepest=max(abs(x.roll) for x in eng))
        self.check("ILAROLL its own, not the display's",
                   max(abs(x.ilaroll - x.roll) for x in eng[-20:]) <= ATTITUDE_AGREES_DEG + 1.0,
                   ILAROLL=s.ilaroll, bank=s.roll)

    BAD_AIR_DATA = {"ALT": 300.0, "VS": 500.0}

    def _own_air_data(self):
        lv = levels(self.offer)
        if lv.pitch == "attitude":
            self.case("the display's air data 300 ft off, past a VS limit",
                      lambda: self._past_limit(levels_off=False, bias=self.BAD_AIR_DATA))
        elif lv.pitch is not None:
            self.case("the display's air data 300 ft off, in ALT", self._alt_hold)
        else:
            self._na("the provider flies no pitch")

    def _alt_hold(self):
        self._level_engage()
        self.fly(10.0)
        alt0 = self.trace[-1].alt
        self.bus.bias.update(self.BAD_AIR_DATA)
        out = self.fly(40.0)
        worst = max(abs(s.alt - alt0) for s in self.trace if s.eng)
        self.check("holds the airplane's altitude within 100 ft for 40 s",
                   out is None and worst <= HOLD_FT, off_ft=worst, ILMSG=out.msg if out else "")

    def _own_static(self):
        block = getattr(self.bus, "block_static", None)
        if block is None:
            return self._na("the rig cannot block the airplane's static line")
        self.case("the static line blocked in a descent", lambda: self._blocked(block))

    def _blocked(self, block):
        self._attitude_needed("pitch")
        self.place(alt=8000.0, heading=0.0)
        self.engage(Target("HDG", (0.0, BANK_LIMIT)), Target("VS", (-1000, 6000)),
                    pitch=rate(-1000.0), bank=toward(0.0, BANK_LIMIT))
        block(True)
        try:
            out = self.fly(90.0)
        finally:
            block(False)
        self.check("still let go 100 ft past the limit", out is not None
                   and out.msg == PAST_ALTITUDE and 6000.0 - out.alt <= PAST_LIMIT_FT + 50.0,
                   ILMSG=out.msg if out else "", alt=out.alt if out else None)

    # ------------------------------------------------------------------
    # A simulator's (SIM)
    # ------------------------------------------------------------------
    def _simulator(self):
        sim = getattr(self.bus, "simulated", None)
        if sim is None:
            return self._na("the rig does not say whether its airplane is a model")
        self.check("the rig flies a model", bool(sim))


# --------------------------------------------------------------------------
# The verdict and the report
# --------------------------------------------------------------------------
def sections(results):
    """{section key: (required, outcome)}: pass when every check passed,
    else the worst of fail, untestable, void; n/a for a section not run."""
    out = collections.OrderedDict()
    for s in SECTIONS:
        rows = [r for r in results if r["section"] == s.key]
        if not rows:
            continue
        got = {r["outcome"] for r in rows}
        outcome = next((o for o in (FAIL, UNTESTABLE, VOID, NA) if o in got), PASS)
        out[s.key] = (rows[0]["required"], outcome)
    return out


def verdict(results):
    """PASS when every required section passed; FAIL when one failed or
    could not run on the rig; VOID when one's setup failed and none failed."""
    req = [o for need, o in sections(results).values() if need]
    if FAIL in req or UNTESTABLE in req:
        return FAIL
    if VOID in req or not req:
        return VOID
    return PASS


def report(results, provider, offer="", mon=""):
    """The report for one provider, as markdown: what it declares, each
    section's outcome, and every check with what was measured."""
    by = sections(results)
    head = ["### %s: %s" % (provider, verdict(results).upper()), "",
            "`ILCAPS` `%s`; `ILMON` `%s`." % (offer, mon), "",
            "| Section | Word | Required | Outcome |", "|---|---|---|---|"]
    for s in SECTIONS:
        if s.key in by:
            need, outcome = by[s.key]
            head.append("| %s | %s | %s | %s |" % (s.title, s.word or "every provider",
                                                   "yes" if need else "no, measured", outcome))
    head += ["", "| Check | Outcome | Measured |", "|---|---|---|"]
    for r in results:
        got = ", ".join("%s %s" % (k, v) for k, v in r.items()
                        if k not in ("name", "section", "required", "outcome", "result", "t"))
        outcome = r["outcome"] + ("" if r["required"] else " (measured)")
        head.append("| %s | %s | %s |" % (r["name"], outcome, got.replace("|", "/")))
    return "\n".join(head) + "\n"


def run(bus):
    """The suite on ``bus``: the checks (``Suite.run``)."""
    return Suite(bus).run()
