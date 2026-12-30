#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): the stand-in inner loop as a sequence bus.
#  FGCCI2 (fix-gateway#629): with the guidance computer on it.
#
"""The stand-in inner loop (``tests/standin_inner_loop.py``) on the real
database, on a clock of its own.

``sleep(s)`` flies the stand-in for ``s`` seconds in steps of ``DT``, and after
each step writes the EFIS's keys from its model (``ROLL``, ``PITCH``,
``TRACK``, ``HEAD``, ``MAGVAR``, ``ALT``, ``VS``, ``TAS``), as the EFIS's own
sensors would, plus any planted ``bias`` (FGCMON's sequence). A sequence of
several minutes runs in a second or two. The database must be initialised
(the tests' ``database`` fixture, or ``run.py``).

With ``guidance=True`` the guidance computer runs on the same clock, ticked
after each step as its plugin ticks at 10 Hz, with ``guidance_config`` as
its ``connections/guidance.yaml``. The pilot's hands are the model's bank:
``pilot_bank`` sets it while the inner loop is off, and the stand-in holds a
bank it does not fly.

``speed_model()`` (FGCSPD's sequence) gives the stand-in its speed: the
lever's power, ``pilot_throttle``, and the EFIS's ``IAS``, ``GS`` and the wind
triangle's ``WINDSPD``/``WINDDIR`` (still air) written with the rest. The
harness's lever is the power that holds the starting speed level.
"""
import logging

import fixgw.database as fixdb
import fixgw.plugin as plugin_base
from fixgw.plugins.guidance.computer import Guidance
from tests.standin_inner_loop import StandIn

DT = 0.1


class Parent(plugin_base.PluginBase):
    """The plugin API the stand-in needs, on the real database."""

    def __init__(self, log, name="standin"):
        super().__init__(name, {}, {})
        self.log = log


class StandInBus:
    name = "standin"
    simulated = True        # the conformance suite's SIM section: a model
    latency_s = 0.0

    def __init__(self, heading=40.0, alt_ft=3000.0, tas_kt=110.0, log=None, standin=StandIn,
                 guidance=False, guidance_config=None):
        self.log = log or logging.getLogger("sitl.standin")
        self.t = 0.0
        self.lines = []
        self.bias = {}          # EFIS key -> offset added before it is written
        self.lever = None       # the stand-in's power at the harness's lever (speed_model)
        self.loop = standin(Parent(self.log), heading=heading, alt_ft=alt_ft, tas_kt=tas_kt)
        fixdb.write("BARO", 29.92)
        self._sensors()
        self.loop.publish()
        self.guidance = None
        if guidance:
            self.guidance = Guidance(Parent(self.log, "guidance"), guidance_config or {},
                                     clock=lambda: self.t)
            if not self.guidance.enabled:
                raise RuntimeError("the guidance computer is off: see the log")

    def _sensors(self):
        m, b = self.loop, self.bias
        fixdb.write("ROLL", round(m.bank + b.get("ROLL", 0.0), 2))
        fixdb.write("PITCH", round(m.pitch + b.get("PITCH", 0.0), 2))
        fixdb.write("TRACK", round(m.heading, 2) % 360.0)      # no wind
        fixdb.write("HEAD", round(m.heading, 2))
        fixdb.write("MAGVAR", 0.0)
        fixdb.write("ALT", round(m.alt_ft + b.get("ALT", 0.0), 1))
        fixdb.write("VS", round(m.vs_fpm + b.get("VS", 0.0), 0))
        fixdb.write("TAS", m.tas_kt)
        if self.lever is not None:
            fixdb.write("IAS", round(m.tas_kt, 2))
            fixdb.write("GS", round(m.tas_kt, 2))
            fixdb.write("WINDSPD", 0.0)
            fixdb.write("WINDDIR", 0.0)

    # The sequence's bus ------------------------------------------------
    def read(self, key):
        return fixdb.read(key)[0]

    def valid(self, key):
        _v, _ann, old, bad, fail, _sec = fixdb.get_raw_item(key).value
        return not (old or bad or fail)

    def write_cmd(self, line):
        fixdb.write("ILCMD", line)

    def write(self, key, value):
        fixdb.write(key, value)

    def pilot_bank(self, deg):
        """The pilot's stick, once the inner loop is off: the bank, at once."""
        end = self.t + 3.0
        while self.loop.engaged and self.t < end:
            self.sleep(DT)
        if self.loop.engaged:
            return None
        self.loop.bank = deg + 1.0
        self.sleep(DT)
        return self.loop.bank

    def pilot_release(self):
        pass

    def speed_model(self):
        self.lever = self.loop.tas_kt / self.loop.LEVEL_KT
        self.loop.power = self.lever
        self._sensors()

    def pilot_throttle(self, pct=None):
        """With no speed model the stand-in has no throttle: its climb rate
        is its own. With one, the lever sets its power."""
        if self.lever is not None:
            self.loop.power = self.lever if pct is None else pct / 100.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        end = self.t + seconds - 1e-9
        while self.t < end:
            self.loop.step(DT)
            self.t = self.loop.t
            self._sensors()
            if self.guidance is not None:
                self.guidance.tick()

    def say(self, text):
        line = "%7.1f %s" % (self.t, text)
        self.lines.append(line)
        self.log.info(line)

    def close(self):
        if self.guidance is not None:
            self.guidance.close()
        self.loop.close()
