#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCSPD (fix-gateway#623): the speed protection while coupled, on any
#  inner loop (doc/flight_guidance.md section 9.7).
#
"""Two under-speed recoveries, through the guidance computer, at the pilot's power.

The guidance computer runs in this process on the bus's database and clock,
ticked at 10 Hz, as in ``monitor_sequence``. The pilot asks only on
``APCMD`` and ``VSSEL``, and sets the lever (``bus.pilot_throttle``). The
limits come from the airplane: the sequence measures the cruise IAS level
at the harness's lever, and states a stall speed that puts the minimum
speed ``MARGIN_KT`` below it (``Vs = (cruise - MARGIN_KT) / k``), so the same
sequence fits ArduPlane SITL's small plane and the stand-in.

1. ``AP``, level at the harness's lever: engaged within 3 s, ``APSPD`` 0.
2. **VS at too little power.** The lever to ``CLIMB_LOW_PCT``, ``VSSEL``
   +``CLIMB_FPM`` toward an ``ALTSEL`` far above. ``AP MIN SPEED`` (``APSPD``
   1) within ``SLOW_S``, and the protection holding (``APMSG`` "Min speed")
   by then; for ``HOLD_S`` after, IAS never more than ``DIP_KT`` under the
   minimum, and within ``SETTLE_KT`` of it at the end; the FMA still ``VS``;
   no ``AP MISTRACK``; the autopilot engaged throughout. Then cruise power
   and ``ALT``.
3. **ALT hold at idle (engine out).** ``ALT``, then the lever to 0. The same
   checks over ``GLIDE_HOLD_S``, in ``ALT``, and the altitude given up: at least ``GLIDE_FT`` below
   the altitude held, with ``APALTREF`` unchanged.
4. Cruise power, ``DISC``.

Each segment writes a strip, ``<out>/speed_<segment>.csv``: time, IAS, the
minimum speed, VS, ALT, APSPD and the target the inner loop held. A bus
gives what ``monitor_sequence`` lists, plus ``pilot_throttle`` and, for the
stand-in, ``speed_model`` (its speed and the EFIS's GS and wind).
"""

import csv
import logging
import os

import fixgw.database as fixdb
import fixgw.plugin as plugin_base
from fixgw.plugins.guidance import laws
from fixgw.plugins.guidance.computer import Guidance

PASS, FAIL, VOID, NOTE = "pass", "fail", "void", "note"
STRIPS = True           # run.py passes the output directory
TAKEOFF_M = 1500        # SITL: height for both descents; its plane sinks
                        # about 1,850 fpm at idle at the minimum speed

TICK_S = 0.1
CAPS_WAIT_S = 90.0
ENGAGE_S = 3.0
CRUISE_S = 20.0         # level at the harness's lever, to measure the cruise IAS
MARGIN_KT = 6.5         # the minimum speed this far under the cruise IAS.
                        # SITL's plane stalls at about 25 kt and glides at idle
                        # at 28 kt with its nose at ArduPlane's -20 deg limit;
                        # 36 kt takes about -37 deg, past the guidance
                        # computer's 20 deg envelope (AER-9089). At 8 kt under
                        # its 42 kt cruise the 8 kt dip of an idle cut reached
                        # the stall in one CI run in four
CLIMB_LOW_PCT = 25.0    # the lever for a climb it cannot hold (at 15% the cut
                        # alone dipped SITL's plane 11 kt in 4 s)
CLIMB_FPM = 800
SLOW_S = 120.0          # to slow into the caution and be held
HOLD_S = 90.0           # the protection holding, in VS
GLIDE_HOLD_S = 45.0     # and in ALT at idle, where SITL's plane loses 700 ft
                        # coupled (1,400 ft once AP LIMIT hands it to ArduPlane)
DIP_KT = 5.0            # IAS never more than this under the minimum while held:
                        # the caution band's width. SITL's plane loses 12 kt in
                        # 3 s on a lever cut, and ArduPlane's pitch response
                        # set the dip at 4.1 and 4.2 kt in two runs
SETTLE_KT = 3.0         # and within this of it at the end
GLIDE_FT = 100.0        # ALT at idle gives up at least this much
RECOVER_S = 60.0


class Parent(plugin_base.PluginBase):
    def __init__(self):
        super().__init__("guidance", {}, {})
        self.log = logging.getLogger("sitl.guidance")


class Sequence:
    def __init__(self, bus, out=None):
        self.bus = bus
        self.out = out
        self.results = []
        self.gc = None
        self.strip = None

    def r(self, key):
        return self.bus.read(key)

    def press(self, verb):
        line = str(self.r("APCMD") or "").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.bus.write("APCMD", "%d %s" % (seq + 1, verb))

    def tick(self):
        self.gc.tick()
        self.bus.sleep(TICK_S)
        if self.strip is not None:
            v = self.gc.spd
            self.strip.writerow([round(self.bus.now(), 1), self.r("IAS"),
                                 None if v.vmin is None else round(v.vmin, 1),
                                 self.r("VS"), self.r("ALT"), self.r("APSPD"),
                                 self.r("APVERT"), self.r("ILVERT"), self.gc.spd_hold or ""])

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

    def note(self, name, **got):
        self.results.append(dict(name=name, result=NOTE, t=round(self.bus.now(), 1), **got))
        self.bus.say("NOTE %s %s" % (name, got))

    def open_strip(self, name):
        if self.out is None:
            return
        f = open(os.path.join(self.out, "speed_%s.csv" % name), "w", newline="")
        self.strip = csv.writer(f)
        self.strip.writerow(["t", "IAS", "vmin", "VS", "ALT", "APSPD", "APVERT", "ILVERT", "hold"])
        self._strip_file = f

    def close_strip(self):
        if self.strip is not None:
            self._strip_file.close()
            self.strip = None

    # ------------------------------------------------------------------
    def run(self):
        model = getattr(self.bus, "speed_model", None)
        if model is not None:
            model()
        try:
            cruise = self.cruise()
            if cruise is None:
                return self.results
            vs = (cruise - MARGIN_KT) / laws.STALL_K
            fixdb.get_raw_item("IAS").set_aux_value("Vs", round(vs, 1))
            fixdb.get_raw_item("IAS").set_aux_value("Vne", round(cruise * 3.0, 1))
            self.vmin = laws.STALL_K * vs
            self.note("limits", cruise_ias=round(cruise, 1), stall_vs_kias=round(vs, 1),
                      vmin=round(self.vmin, 1))
            self.gc = Guidance(Parent(), {"stall_vs_kias": round(vs, 1)}, clock=self.bus.now)
            if not self.gc.enabled:
                self.void("setup", "the guidance computer stayed off")
                return self.results
            if self.setup():
                self.engage()
                if self.r("APENG"):
                    self.vs_low_power()
                if self.r("APENG"):
                    self.alt_engine_out()
            self.release()
        finally:
            self.close_strip()
            self.bus.pilot_throttle()
            if self.gc is not None:
                self.gc.close()
        return self.results

    def cruise(self):
        """The IAS, level at the harness's lever, averaged over CRUISE_S."""
        got = []
        t0 = self.bus.now()
        while self.bus.now() - t0 < CRUISE_S:
            self.bus.sleep(TICK_S)
            if self.bus.valid("IAS"):
                got.append(self.r("IAS"))
        if len(got) < 10 or min(got) <= 0:
            self.void("setup", "no IAS to measure the cruise from (%d readings)" % len(got))
            return None
        return sum(got) / len(got)

    def setup(self):
        def ready():
            return "AP" in str(self.r("APCAPS") or "").split(",")

        if self.until(ready, CAPS_WAIT_S) is None:
            self.void("setup", "APCAPS %r never offered AP (APMSG %r, ILMSG %r)" % (
                self.r("APCAPS"), self.r("APMSG"), self.r("ILMSG")))
            return False
        return True

    def engage(self):
        self.press("AP")
        took = self.until(lambda: self.r("APENG") is True, ENGAGE_S)
        self.check("AP: engaged", took is not None, s=took, APMSG=self.r("APMSG"))
        self.hold(5.0)
        self.check("AP: APSPD 0 at cruise", self.r("APSPD") == 0, APSPD=self.r("APSPD"),
                   IAS=self.r("IAS"), why=self.gc.spd.why)

    def held(self, name, mode, hold_s=HOLD_S):
        """The checks while the protection holds, for ``hold_s``."""
        got = self.until(lambda: self.r("APSPD") == 1 and self.gc.spd_hold == "min", SLOW_S)
        self.check("%s: AP MIN SPEED, and the protection holding" % name, got is not None,
                   s=got, IAS=self.r("IAS"), vmin=round(self.vmin, 1), APSPD=self.r("APSPD"),
                   APMSG=self.r("APMSG"))
        if got is None:
            return None
        worst = [self.r("IAS")]
        mistrack = []
        off = []

        def watch():
            worst[0] = min(worst[0], self.r("IAS"))
            if self.r("APMISTRK") and not mistrack:
                mistrack.append(self.r("APMSG"))
            # A disconnect leaves the FMA as it was and hands the airplane to
            # the inner loop's own mode: the checks after it judge that mode
            if self.r("APENG") is not True and not off:
                off.append(self.r("APMSG"))

        alt0 = self.r("ALT")
        self.hold(hold_s, watch)
        ias = self.r("IAS")
        self.check("%s: IAS never more than %g kt under the minimum for %g s" % (
            name, DIP_KT, hold_s), worst[0] > self.vmin - DIP_KT,
            worst=round(worst[0], 1), vmin=round(self.vmin, 1))
        self.check("%s: IAS within %g kt of the minimum at the end" % (name, SETTLE_KT),
                   abs(ias - self.vmin) < SETTLE_KT, IAS=round(ias, 1), vmin=round(self.vmin, 1))
        self.check("%s: the FMA still %s" % (name, mode), self.r("APVERT") == mode,
                   APVERT=self.r("APVERT"))
        self.check("%s: no AP MISTRACK" % name, not mistrack, APMSG=mistrack[:1])
        self.check("%s: the autopilot engaged throughout" % name, not off, APMSG=off[:1])
        return alt0

    def vs_low_power(self):
        self.open_strip("vs")
        self.bus.write("ALTSEL", int(self.r("ALT") + 5000))
        self.bus.write("VSSEL", CLIMB_FPM)
        self.bus.pilot_throttle(CLIMB_LOW_PCT)
        self.held("VS +%d at %g%%" % (CLIMB_FPM, CLIMB_LOW_PCT), "VS")
        self.close_strip()
        self.bus.pilot_throttle()
        self.press("ALT")
        self.until(lambda: self.r("APVERT") == "ALT", ENGAGE_S)
        self.until(lambda: self.r("APSPD") == 0, RECOVER_S)

    def alt_engine_out(self):
        self.open_strip("alt")
        held = self.r("APALTREF")
        self.hold(5.0)
        self.bus.pilot_throttle(0.0)
        alt0 = self.held("ALT at idle", "ALT", GLIDE_HOLD_S)
        if alt0 is not None:
            self.check("ALT at idle: altitude given up, the held altitude kept",
                       self.r("ALT") < held - GLIDE_FT and self.r("APALTREF") == held,
                       ALT=self.r("ALT"), APALTREF=self.r("APALTREF"), held=held)
        self.close_strip()

    def release(self):
        self.bus.pilot_throttle()
        if self.r("APENG"):
            self.press("DISC")
            self.until(lambda: self.r("APENG") is False, ENGAGE_S)


def run(bus, out=None):
    return Sequence(bus, out).run()


def verdict(results):
    kinds = {r["result"] for r in results}
    if VOID in kinds or not kinds - {NOTE}:
        return VOID
    return FAIL if FAIL in kinds else PASS
