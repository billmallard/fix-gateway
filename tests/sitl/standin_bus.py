#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): the stand-in inner loop as a sequence bus.
#
"""The stand-in inner loop (``tests/standin_inner_loop.py``) on the real
database, on a clock of its own.

``sleep(s)`` flies the stand-in for ``s`` seconds in steps of ``DT``, and after
each step writes the EFIS's keys from its model (``ROLL``, ``PITCH``,
``HEAD``, ``TRACK``, ``MAGVAR``, ``ALT``, ``VS``, ``TAS``), as the EFIS's own
sensors would, plus any planted ``bias`` (FGCMON's sequence). A sequence of
several minutes runs in a second or two. The database must be initialised
(the tests' ``database`` fixture, or ``run.py``).
"""
import logging

import fixgw.database as fixdb
import fixgw.plugin as plugin_base
from tests.standin_inner_loop import StandIn

DT = 0.1


class Parent(plugin_base.PluginBase):
    """The plugin API the stand-in needs, on the real database."""

    def __init__(self, log):
        super().__init__("standin", {}, {})
        self.log = log


class StandInBus:
    def __init__(self, heading=40.0, alt_ft=3000.0, tas_kt=110.0, log=None, standin=StandIn):
        self.log = log or logging.getLogger("sitl.standin")
        self.t = 0.0
        self.lines = []
        self.bias = {}          # EFIS key -> offset added before it is written
        self.loop = standin(Parent(self.log), heading=heading, alt_ft=alt_ft, tas_kt=tas_kt)
        fixdb.write("BARO", 29.92)
        self._sensors()
        self.loop.publish()

    def _sensors(self):
        m, b = self.loop, self.bias
        fixdb.write("ROLL", round(m.bank + b.get("ROLL", 0.0), 2))
        fixdb.write("PITCH", round(m.pitch + b.get("PITCH", 0.0), 2))
        fixdb.write("HEAD", round(m.heading, 2))
        fixdb.write("TRACK", round(m.heading, 2))     # no wind
        fixdb.write("MAGVAR", 0.0)
        fixdb.write("ALT", round(m.alt_ft + b.get("ALT", 0.0), 1))
        fixdb.write("VS", round(m.vs_fpm + b.get("VS", 0.0), 0))
        fixdb.write("TAS", m.tas_kt)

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

    def now(self):
        return self.t

    def sleep(self, seconds):
        end = self.t + seconds - 1e-9
        while self.t < end:
            self.loop.step(DT)
            self.t = self.loop.t
            self._sensors()

    def say(self, text):
        line = "%7.1f %s" % (self.t, text)
        self.lines.append(line)
        self.log.info(line)

    def close(self):
        self.loop.close()
