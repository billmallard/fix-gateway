#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): the inner-loop sequence, flown through FGC1's
#  interface on any inner loop (doc/flight_guidance.md sections 3 and 3.5).
#  THR0a (fix-gateway#654): a descent after a level hold.
#
"""One scripted sequence through the inner-loop interface, and its checks.

The sequence writes only ``ILCMD`` and reads only the ``IL*`` state keys and
the EFIS's own sensors (``ROLL``, ``HEAD``, ``MAGVAR``, ``ALT``, ``VS``), so it
runs unchanged on any inner loop: the stand-in (``tests/standin_inner_loop.py``)
in the unit tests, ArduPlane SITL in the CI job. A check that passes on one and
fails on the other has found something ArduPilot-specific that leaked across the
interface (section 3.5). Nothing here names ArduPilot, and
``tools/check_guidance_imports.py`` holds it to that.

1. Engage, holding the heading and altitude it has.
2. Roll to a bank and back: a right turn of 90 deg at a 20 deg bank limit, then
   left back to the first heading.
3. A climb rate change and back: VS +500 to 300 ft up, then VS -500 to the
   first altitude.
4. A descent after a level hold: ALT at the first altitude for 60 s, then
   VS -500 to 300 ft below it. The descent in 3 follows the climb within
   seconds; THR0 (AER-8617) found an inner loop that flies that one and never
   starts a descent after a hold, so the sequence flies both.
5. Release.

While engaged, the held targets are sent again at 2 Hz with a new seq, as the
guidance computer does. Each check has a time limit, and the measured time is
kept with the result.

A ``bus`` gives the sequence its inner loop and its airplane:

- ``read(key)`` the value, ``valid(key)`` not old, bad or failed;
- ``write_cmd(line)`` one ILCMD write;
- ``now()`` seconds on the bus's clock, ``sleep(s)`` (the stand-in's bus flies
  the model for ``s``, SITL's waits);
- ``say(text)`` a log line.

A check whose setup failed is VOID, never a verdict (``run`` returns it as
such): an inner loop that never offered a target tested nothing. Every text
the inner loop puts on ``ILMSG`` is kept as a NOTE with its time: not a
check, but in the record (on a CI runner a late heartbeat made ArduPlane's
implementation refuse a 2 Hz re-send and say so while it flew on).

A second sequence (FGCCI2: the guidance computer's ``APCMD`` modes) is a second
module beside this one with the same ``run(bus)``, on the same buses.
"""

from fixgw.inner_loop import Target, echoes, parse_target, request_line

PASS, FAIL, VOID, NOTE = "pass", "fail", "void", "note"

RESEND_S = 0.5          # the guidance computer's 2 Hz re-send
POLL_S = 0.1

# Limits. The same numbers hold on the stand-in (110 kt, 5 deg/s of roll) and on
# SITL's own plane model (about 45 kt, ArduPlane's own roll and pitch loops).
CAPS_WAIT_S = 60.0      # the inner loop offers what this sequence flies
ENGAGE_S = 3.0          # ENG to ILENG, and DISENG to ILENG false
ECHO_S = 2.0            # a target written to its echo on ILLAT / ILVERT
BANK = 20               # deg, the bank limit sent
TURN = 90               # deg
ROLL_CMD_S = 3.0        # a turn to ILROLL the right way, past ROLL_CMD_DEG
ROLL_CMD_DEG = 5.0
ROLL_S = 10.0           # a turn to the airplane's bank the right way, past ROLL_DEG
ROLL_DEG = 10.0
BANK_MARGIN = 10.0      # deg: the airplane's bank never past the limit plus this
HEADING_S = 60.0        # a turn to on heading, within HEADING_DEG
HEADING_DEG = 5.0
LEVEL_S = 20.0          # on heading to wings level, within LEVEL_DEG
LEVEL_DEG = 5.0
CLIMB = 300             # ft
RATE = 500              # fpm
RATE_S = 15.0           # a rate change to the airplane's VS the right way, past RATE_SEEN
RATE_SEEN = 250.0
LIMIT_S = 120.0         # a rate change to the airplane at its altitude, within LIMIT_FT
LIMIT_FT = 50.0
OVERSHOOT_FT = 100.0    # the airplane never past a VS limit by more than this
SETTLE_S = 10.0         # the airplane holds the limit this long, VS within SETTLED_FPM
SETTLED_FPM = 200.0
HOLD_S = 60.0           # a level hold before the descent after it (THR0)
HOLD_FT = 100.0         # the hold within this of the altitude commanded


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


class Sequence:
    def __init__(self, bus):
        self.bus = bus
        self.results = []
        self.lat = self.vert = None     # the targets held (Target)
        self.engaged = False
        self.sent_at = None
        self.msg = ""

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

    def true_heading(self):
        # MAGVAR: magnetic = true + variation (database/ahrs.yaml); ILCMD is true.
        return (self.num("HEAD") - self.num("MAGVAR")) % 360.0

    def send(self, what):
        line = self.text("ILCMD").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.bus.write_cmd(request_line(seq + 1, what))
        self.sent_at = self.bus.now()

    def target(self, tgt):
        if tgt.lateral:
            self.lat = tgt
        else:
            self.vert = tgt
        self.send(tgt)

    def tick(self):
        """One poll: the 2 Hz re-send of the held targets while engaged, and
        a note of each new text on ILMSG."""
        msg = self.text("ILMSG")
        if msg != self.msg:
            self.msg = msg
            if msg:
                self.results.append(dict(name="ILMSG", result=NOTE, t=round(self.bus.now(), 1),
                                         ILMSG=msg))
                self.bus.say("NOTE ILMSG %r" % msg)
        if self.engaged and self.bus.now() - self.sent_at >= RESEND_S:
            for tgt in (self.lat, self.vert):
                if tgt is not None:
                    self.send(tgt)
        self.bus.sleep(POLL_S)

    def until(self, pred, limit, watch=None):
        """Seconds until ``pred()`` holds, or None after ``limit``. ``watch()``
        runs at every poll (a bound that must hold all along)."""
        t0 = self.bus.now()
        while True:
            if watch is not None:
                watch()
            if pred():
                return round(self.bus.now() - t0, 2)
            if self.bus.now() - t0 > limit:
                return None
            self.tick()

    def hold(self, seconds, watch=None):
        t0 = self.bus.now()
        while self.bus.now() - t0 < seconds:
            if watch is not None:
                watch()
            self.tick()

    def check(self, name, ok, **got):
        result = dict(name=name, result=PASS if ok else FAIL,
                      t=round(self.bus.now(), 1), **got)
        self.results.append(result)
        self.bus.say("%s %s %s" % (result["result"].upper(), name, got))
        return ok

    def void(self, name, why):
        self.results.append(dict(name=name, result=VOID, t=round(self.bus.now(), 1), why=why))
        self.bus.say("VOID %s: %s" % (name, why))

    # ------------------------------------------------------------------
    # The sequence
    # ------------------------------------------------------------------
    def run(self):
        if not self.setup():
            return self.results
        self.engage()
        if self.engaged:
            h0 = round(self.true_heading())
            self.turn((h0 + TURN) % 360, +1, "right %d" % TURN)
            self.turn(h0 % 360, -1, "left back to %03d" % h0)
            a0 = int(round(self.num("ALT")))
            self.rate(+RATE, a0 + CLIMB, "climb %d fpm, %d ft up" % (RATE, CLIMB))
            self.rate(-RATE, a0, "descend %d fpm, back to %d ft" % (RATE, a0))
            self.level(a0, "hold %d ft for %d s" % (a0, HOLD_S))
            self.rate(-RATE, a0 - CLIMB, "descend %d fpm after the %d s hold, to %d ft" % (
                RATE, HOLD_S, a0 - CLIMB))
        self.release()
        return self.results

    def setup(self):
        wanted = {"HDG", "ALT", "VS"}

        def offered():
            return (self.bus.valid("ILCAPS")
                    and wanted <= set(self.text("ILCAPS").split(",")))

        if self.until(offered, CAPS_WAIT_S) is None:
            self.void("setup", "ILCAPS %r never offered %s" % (
                self.text("ILCAPS"), ",".join(sorted(wanted))))
            return False
        for key in ("ROLL", "HEAD", "ALT", "VS"):
            if not self.bus.valid(key):
                self.void("setup", "the EFIS's %s is not valid" % key)
                return False
        if self.bus.read("ILENG"):
            self.void("setup", "ILENG is already true before ENG")
            return False
        if abs(self.num("ROLL")) > 10.0:
            self.void("setup", "not wings level: ROLL %.1f" % self.num("ROLL"))
            return False
        self.bus.say("setup: ILCAPS %s, ILMSG %r, HEAD %.1f, ALT %.0f" % (
            self.text("ILCAPS"), self.text("ILMSG"), self.num("HEAD"), self.num("ALT")))
        return True

    def engage(self):
        lat = Target("HDG", (round(self.true_heading(), 1), BANK))
        vert = Target("ALT", (int(round(self.num("ALT"))),))
        self.send("ENG")
        self.lat, self.vert = lat, vert
        self.send(lat)
        self.send(vert)
        took = self.until(lambda: self.bus.read("ILENG") is True, ENGAGE_S)
        self.engaged = took is not None
        self.check("ENG: ILENG true", self.engaged, s=took, limit_s=ENGAGE_S,
                   msg=self.text("ILMSG"))
        if not self.engaged:
            return
        echo = self.until(lambda: self.echoed(lat, "ILLAT") and self.echoed(vert, "ILVERT"), ECHO_S)
        self.check("ENG: ILLAT and ILVERT echo the targets held", echo is not None, s=echo,
                   limit_s=ECHO_S, ILLAT=self.text("ILLAT"), ILVERT=self.text("ILVERT"))

    def echoed(self, sent, key):
        try:
            return echoes(sent, parse_target(self.text(key)))
        except Exception:
            return False

    def turn(self, heading, sense, name):
        """``sense`` +1 is a right turn (ROLL and ILROLL positive)."""
        tgt = Target("HDG", (float(heading), BANK))
        self.target(tgt)
        worst = [0.0]

        def bound():
            worst[0] = max(worst[0], abs(self.num("ROLL")))

        echo = self.until(lambda: self.echoed(tgt, "ILLAT"), ECHO_S, bound)
        self.check("%s: ILLAT echoes %s" % (name, tgt), echo is not None, s=echo,
                   limit_s=ECHO_S, ILLAT=self.text("ILLAT"))
        cmd = self.until(lambda: sense * self.num("ILROLL") > ROLL_CMD_DEG, ROLL_CMD_S, bound)
        self.check("%s: ILROLL past %+g deg" % (name, sense * ROLL_CMD_DEG), cmd is not None,
                   s=cmd, limit_s=ROLL_CMD_S, ILROLL=self.num("ILROLL"))
        roll = self.until(lambda: sense * self.num("ROLL") > ROLL_DEG, ROLL_S, bound)
        self.check("%s: the airplane banks past %+g deg" % (name, sense * ROLL_DEG),
                   roll is not None, s=roll, limit_s=ROLL_S, ROLL=self.num("ROLL"),
                   ILROLL=self.num("ILROLL"))
        if roll is not None:
            agree = sense * self.num("ILROLL") > 0
            self.check("%s: ILROLL and ROLL agree in sign" % name, agree,
                       ROLL=self.num("ROLL"), ILROLL=self.num("ILROLL"))
        on = self.until(lambda: abs(wrap180(self.true_heading() - heading)) < HEADING_DEG,
                        HEADING_S, bound)
        self.check("%s: on heading %03d within %g deg" % (name, heading, HEADING_DEG),
                   on is not None, s=on, limit_s=HEADING_S, heading=round(self.true_heading(), 1))
        level = self.until(lambda: abs(self.num("ROLL")) < LEVEL_DEG, LEVEL_S, bound)
        self.check("%s: wings level within %g deg" % (name, LEVEL_DEG), level is not None,
                   s=level, limit_s=LEVEL_S, ROLL=self.num("ROLL"))
        self.check("%s: bank never past %g deg" % (name, BANK + BANK_MARGIN),
                   worst[0] <= BANK + BANK_MARGIN, worst_deg=round(worst[0], 1))

    def rate(self, fpm, limit, name):
        tgt = Target("VS", (int(fpm), int(limit)))
        self.target(tgt)
        sense = 1 if fpm > 0 else -1
        worst = [0.0]

        def bound():
            worst[0] = max(worst[0], sense * (self.num("ALT") - limit))

        echo = self.until(lambda: self.echoed(tgt, "ILVERT"), ECHO_S, bound)
        self.check("%s: ILVERT echoes %s" % (name, tgt), echo is not None, s=echo,
                   limit_s=ECHO_S, ILVERT=self.text("ILVERT"))
        seen = self.until(lambda: sense * self.num("VS") > RATE_SEEN, RATE_S, bound)
        self.check("%s: the airplane's VS past %+g fpm" % (name, sense * RATE_SEEN),
                   seen is not None, s=seen, limit_s=RATE_S, VS=self.num("VS"),
                   ILPITCH=self.num("ILPITCH"))
        at = self.until(lambda: abs(self.num("ALT") - limit) < LIMIT_FT, LIMIT_S, bound)
        self.check("%s: at %d ft within %g ft" % (name, limit, LIMIT_FT), at is not None,
                   s=at, limit_s=LIMIT_S, ALT=self.num("ALT"))
        if at is not None:
            far = [0.0, 0.0]

            def held():
                bound()
                far[0] = max(far[0], abs(self.num("ALT") - limit))
                far[1] = max(far[1], abs(self.num("VS")))

            self.hold(SETTLE_S, held)
            self.check("%s: holds %d ft for %g s" % (name, limit, SETTLE_S),
                       far[0] < 2 * LIMIT_FT and abs(self.num("VS")) < SETTLED_FPM,
                       worst_ft=round(far[0], 1), VS=self.num("VS"))
        self.check("%s: never past %d ft by %g ft" % (name, limit, OVERSHOOT_FT),
                   worst[0] <= OVERSHOOT_FT, overshoot_ft=round(max(0.0, worst[0]), 1))

    def level(self, alt, name):
        """ALT at ``alt`` for HOLD_S, judged against the altitude commanded,
        not the one it started at (THR0: a descent that stopped short, then
        held, sat "within 1 ft" of where it stopped)."""
        tgt = Target("ALT", (int(alt),))
        self.target(tgt)
        far = [0.0]

        def held():
            far[0] = max(far[0], abs(self.num("ALT") - alt))

        echo = self.until(lambda: self.echoed(tgt, "ILVERT"), ECHO_S, held)
        self.check("%s: ILVERT echoes %s" % (name, tgt), echo is not None, s=echo,
                   limit_s=ECHO_S, ILVERT=self.text("ILVERT"))
        self.hold(HOLD_S, held)
        self.check("%s: within %g ft of %d ft" % (name, HOLD_FT, alt),
                   far[0] < HOLD_FT and abs(self.num("VS")) < SETTLED_FPM,
                   worst_ft=round(far[0], 1), VS=self.num("VS"))

    def release(self):
        self.engaged = False
        held = self.text("ILMSG")
        self.send("DISENG")
        off = self.until(lambda: self.bus.read("ILENG") is False, ENGAGE_S)
        self.check("DISENG: ILENG false", off is not None, s=off, limit_s=ENGAGE_S)
        clear = self.until(lambda: self.text("ILLAT") == "" and self.text("ILVERT") == "", ECHO_S)
        self.check("DISENG: no target held", clear is not None, s=clear,
                   ILLAT=self.text("ILLAT"), ILVERT=self.text("ILVERT"))
        # The release says nothing of its own: ILMSG is empty, or still a text
        # it held before DISENG (a message stays on for 10 s).
        self.hold(1.0)
        after = self.text("ILMSG")
        self.check("DISENG: no message of its own on ILMSG", after in ("", held),
                   ILMSG=after, before=held)


def run(bus):
    """The results, one dict per check: ``name``, ``result`` (pass, fail or
    void), ``t`` and what was measured."""
    return Sequence(bus).run()


def verdict(results):
    """VOID if any setup failed, else FAIL if any check failed, else PASS.
    Notes are not checks."""
    kinds = {r["result"] for r in results}
    if VOID in kinds or not kinds - {NOTE}:
        return VOID
    return FAIL if FAIL in kinds else PASS
