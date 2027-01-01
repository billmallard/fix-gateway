#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCMON (fix-gateway#621): the guidance computer's monitors as alerts, on
#  any inner loop (doc/flight_guidance.md sections 7.2, 9.5 and 9.6).
#
"""The monitors, each tripped by a planted fault, through the guidance computer.

The guidance computer runs in this process on the bus's database and clock,
ticked at 10 Hz by the sequence, and flies the bus's inner loop through the
``IL*`` keys as it does in the gateway. The pilot asks only on ``APCMD``. The
faults are planted on the EFIS's side, the one side both buses share: a bias
added to a sensor before it is written (``bus.bias``). So the same plant trips
the same monitor on the stand-in and on ArduPlane, and the verdict, the
disengage and the inner loop's release are the real ones.

1. ``AP``: engaged within 3 s.
2. Quiet: 20 s on a healthy airplane with no verdict raised, and the heartbeat
   bumped at 10 Hz.
3. ``AP MISCOMPARE``: the EFIS's bank 8 deg off the inner loop's own. Raised
   within 4 s, the autopilot still on; cleared within 3 s of the plant's end.
4. ``AP MISTRACK``: the EFIS's vertical speed 900 fpm off what is flown.
   Raised within 30 s (15 s to settle, 10 s outside), the autopilot still on;
   cleared within 3 s of the plant's end.
5. ``AP LIMIT``: the EFIS's bank 45 deg over. Raised within 4 s, the
   autopilot off (``AUTO``), the inner loop released within 3 s, the heartbeat
   stopped; after the pilot's ``DISC``, ``AP LIMIT`` cleared and the heartbeat
   running.

A bus gives what ``inner_loop_sequence`` lists, and ``bias``, a dict of EFIS
key to the offset added to it before it is written. ``TRACK`` and ``TAS`` are
among the EFIS's keys here: the guidance computer needs them.

A monitor removed from the guidance computer fails its step: the stand-in's
half is in ``test_monitor_sequence.py``.
"""

import logging

import fixgw.plugin as plugin_base
from fixgw.plugins.guidance.computer import Guidance

PASS, FAIL, VOID, NOTE = "pass", "fail", "void", "note"

TICK_S = 0.1            # the guidance computer's cycle
CAPS_WAIT_S = 90.0      # the inner loop offers what AP needs
ENGAGE_S = 3.0
QUIET_S = 20.0
HBEAT_MIN = 0.8         # of the cycles in the quiet stretch
MISCOMPARE_BIAS = 8.0   # deg on ROLL
MISCOMPARE_S = 4.0      # 2 s to hold, and margin
MISTRACK_BIAS = 900.0   # fpm on VS
MISTRACK_S = 30.0       # 15 s to settle and 10 s outside, and margin
LIMIT_BIAS = 45.0       # deg on ROLL
LIMIT_S = 4.0
CLEAR_S = 3.0
RELEASE_S = 3.0
STOPPED_S = 2.0


class Parent(plugin_base.PluginBase):
    """The plugin API the guidance computer needs, on the bus's database."""

    def __init__(self):
        super().__init__("guidance", {}, {})
        self.log = logging.getLogger("sitl.guidance")


class Sequence:
    def __init__(self, bus):
        self.bus = bus
        self.results = []
        self.gc = None

    def r(self, key):
        return self.bus.read(key)

    def press(self, verb):
        line = str(self.r("APCMD") or "").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.bus.write("APCMD", "%d %s" % (seq + 1, verb))

    def tick(self):
        self.gc.tick()
        self.bus.sleep(TICK_S)

    def until(self, pred, limit, watch=None):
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

    def verdicts(self):
        return dict(APMISTRK=self.r("APMISTRK"), APMISCMP=self.r("APMISCMP"),
                    APLIMIT=self.r("APLIMIT"))

    # ------------------------------------------------------------------
    def run(self):
        self.gc = Guidance(Parent(), {}, clock=self.bus.now)
        try:
            if not self.gc.enabled:
                self.void("setup", "the guidance computer stayed off")
                return self.results
            if self.setup():
                self.engage()
                if self.r("APENG"):
                    self.quiet()
                    self.miscompare()
                    self.mistrack()
                    self.limit()
            self.release()
        finally:
            self.bus.bias.clear()
            self.gc.close()
        return self.results

    def setup(self):
        def ready():
            return "AP" in str(self.r("APCAPS") or "").split(",")

        if self.until(ready, CAPS_WAIT_S) is None:
            self.void("setup", "APCAPS %r never offered AP (APMSG %r, ILCAPS %r, ILMSG %r)" % (
                self.r("APCAPS"), self.r("APMSG"), self.r("ILCAPS"), self.r("ILMSG")))
            return False
        return True

    def engage(self):
        self.press("AP")
        took = self.until(lambda: self.r("APENG") is True, ENGAGE_S)
        self.check("AP: engaged", took is not None, s=took, limit_s=ENGAGE_S,
                   APMSG=self.r("APMSG"))

    def quiet(self):
        raised = []
        beat0 = self.r("APHBEAT")

        def watch():
            v = self.verdicts()
            if any(v.values()) and not raised:
                raised.append((round(self.bus.now(), 1), v, self.r("APMSG")))

        self.hold(QUIET_S, watch)
        beats = self.r("APHBEAT") - beat0
        self.check("quiet: no verdict on a healthy airplane for %g s" % QUIET_S, not raised,
                   first=raised[0] if raised else None)
        self.check("quiet: the heartbeat bumped at 10 Hz", beats >= HBEAT_MIN * QUIET_S / TICK_S,
                   beats=beats, of=int(QUIET_S / TICK_S))

    def miscompare(self):
        self.bus.bias["ROLL"] = MISCOMPARE_BIAS
        got = self.until(lambda: self.r("APMISCMP") is True, MISCOMPARE_S)
        self.check("AP MISCOMPARE: EFIS bank %+g deg raises it" % MISCOMPARE_BIAS,
                   got is not None, s=got, limit_s=MISCOMPARE_S, APMSG=self.r("APMSG"))
        self.check("AP MISCOMPARE: the autopilot stays on", self.r("APENG") is True,
                   APENG=self.r("APENG"))
        self.bus.bias.pop("ROLL")
        gone = self.until(lambda: self.r("APMISCMP") is False, CLEAR_S)
        self.check("AP MISCOMPARE: cleared when the bank agrees", gone is not None, s=gone)

    def mistrack(self):
        self.bus.bias["VS"] = MISTRACK_BIAS
        got = self.until(lambda: self.r("APMISTRK") is True, MISTRACK_S)
        self.check("AP MISTRACK: EFIS VS %+g fpm raises it" % MISTRACK_BIAS,
                   got is not None, s=got, limit_s=MISTRACK_S, APMSG=self.r("APMSG"))
        self.check("AP MISTRACK: the autopilot stays on", self.r("APENG") is True,
                   APENG=self.r("APENG"))
        self.bus.bias.pop("VS")
        gone = self.until(lambda: self.r("APMISTRK") is False, CLEAR_S)
        self.check("AP MISTRACK: cleared when the rate agrees", gone is not None, s=gone)

    def limit(self):
        self.bus.bias["ROLL"] = LIMIT_BIAS
        got = self.until(lambda: self.r("APLIMIT") is True, LIMIT_S)
        self.check("AP LIMIT: EFIS bank %+g deg raises it" % LIMIT_BIAS, got is not None,
                   s=got, limit_s=LIMIT_S, APMSG=self.r("APMSG"))
        self.check("AP LIMIT: an AUTO disengage",
                   self.r("APENG") is False and self.r("APDISCSRC") == "AUTO",
                   APENG=self.r("APENG"), APDISCSRC=self.r("APDISCSRC"))
        off = self.until(lambda: self.r("ILENG") is False, RELEASE_S)
        self.check("AP LIMIT: the inner loop released", off is not None, s=off,
                   limit_s=RELEASE_S, ILMSG=self.r("ILMSG"))
        beat = self.r("APHBEAT")
        self.hold(STOPPED_S)
        self.check("AP LIMIT: the heartbeat stopped", self.r("APHBEAT") == beat,
                   before=beat, after=self.r("APHBEAT"))
        self.bus.bias.pop("ROLL")
        self.press("DISC")
        cleared = self.until(lambda: self.r("APLIMIT") is False, CLEAR_S)
        self.check("AP LIMIT: cleared by the pilot's DISC", cleared is not None, s=cleared)
        beat = self.r("APHBEAT")
        self.hold(1.0)
        self.check("AP LIMIT: the heartbeat runs again", self.r("APHBEAT") > beat,
                   before=beat, after=self.r("APHBEAT"))

    def release(self):
        if self.r("APENG"):
            self.press("DISC")
            self.until(lambda: self.r("APENG") is False, ENGAGE_S)


def run(bus):
    """The results, one dict per check: ``name``, ``result`` (pass, fail or
    void), ``t`` and what was measured."""
    return Sequence(bus).run()


def verdict(results):
    """VOID if any setup failed, else FAIL if any check failed, else PASS."""
    kinds = {r["result"] for r in results}
    if VOID in kinds or not kinds - {NOTE}:
        return VOID
    return FAIL if FAIL in kinds else PASS
