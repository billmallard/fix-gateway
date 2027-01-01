#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ILMON2 (fix-gateway#821): each gateway-hosted provider on a bus the
#  conformance suite (tests/inner_loop_conformance.py) drives.
#
"""The shipped providers as conformance buses, each on a model it flies.

Each rig is a bus as ``tests/inner_loop_conformance`` describes it, on the
real database (the tests' ``database`` fixture, or ``fixgw.database.init``)
and a clock of its own, so a run of several simulated minutes takes seconds.
After each step it writes the display's sensors from its model, as the
display's own sensors would, plus any planted ``bias``.

- ``StandInRig``: the stand-in (``tests/standin_inner_loop.py``), at either
  level, or any subclass of it (the planted liars of the suite's tests).
- ``XplaneRig``: X-Plane's provider (``fixgw.plugins.xplane.inner``) as it
  runs in the gateway, its UDP link replaced by ``PlantLink``: an airplane
  whose attitude follows the flight director it is written, with X-Plane's
  servos and override flag as the provider expects them.
- ``BoxRig``: the box (``fixgw.ilbox.host.IlBox``) with its C core, as it
  runs on the bench, on ATTSIM1's SR22 from its surfaces (``tests/core_flown``),
  and behind its own netfix parent: every key it reads or writes crosses the
  Net-FIX wire format both ways (``WireClient``), as over the socket to the
  gateway. Only the socket is left out.

Every rig places the airplane (``reset``), can freeze the provider's own
static (``freeze_own_static``), and is ``simulated``. None can block the
airplane's static line for every transducer on it, so ``OWNSTATIC`` cannot be
shown on any of them.
"""

import logging
import math

import fixgw.database as fixdb
import fixgw.plugin as plugin_base
from fixgw import inner_loop
from fixgw.ilbox.netfix_parent import NetfixParent
from fixgw.netfix import wire
from fixgw.plugins.xplane import inner as xinner
from tests.sitl.standin_bus import StandInBus
from tests.standin_inner_loop import AttitudeFlown

TAS_KT = 170.0          # fast enough that -10 deg passes the descent limit
G_MPS2 = 9.80665
KT_TO_MPS = 0.514444
FPM_PER_KT = 101.269


class Parent(plugin_base.PluginBase):
    def __init__(self, name, log):
        super().__init__(name, {}, {})
        self.log = log


class _Bus:
    """What every rig shares: the bus's calls on the database."""

    simulated = True
    latency_s = 0.0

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

    def say(self, text):
        line = "%7.1f %s" % (self.t, text)
        self.lines.append(line)
        self.log.info(line)

    def write_sensors(self, pitch, roll, alt, vs, heading, tas):
        b = self.bias
        fixdb.write("ROLL", round(roll + b.get("ROLL", 0.0), 2))
        fixdb.write("PITCH", round(pitch + b.get("PITCH", 0.0), 2))
        fixdb.write("HEAD", round(heading % 360.0, 2))
        fixdb.write("TRACK", round(heading % 360.0, 2))
        fixdb.write("MAGVAR", 0.0)
        fixdb.write("ALT", round(alt + b.get("ALT", 0.0), 1))
        fixdb.write("VS", round(vs + b.get("VS", 0.0), 0))
        fixdb.write("TAS", round(tas, 2))


# --------------------------------------------------------------------------
# The stand-in
# --------------------------------------------------------------------------
class StandInRig(StandInBus):
    """The stand-in, ``standin`` (``AttitudeFlown`` by default), at 170 KTAS."""

    def __init__(self, standin=AttitudeFlown, log=None):
        super().__init__(heading=0.0, alt_ft=6000.0, tas_kt=TAS_KT, standin=standin,
                         log=log or logging.getLogger("conformance.standin"))
        self.name = standin.__name__

    def reset(self, alt, heading):
        m = self.loop
        m.alt_ft, m.heading = float(alt), heading % 360.0
        m.vs_fpm = m.bank = m.pitch_cmd = 0.0
        m.att, m.att_cmd = None, (0.0, 0.0)
        self._sensors()
        m.publish()

    def freeze_own_static(self, on):
        m = self.loop
        if not on:
            m.__dict__.pop("own", None)
            return
        alt, vs, own = m.alt_ft, m.vs_fpm, m.own
        m.own = lambda: own()._replace(alt=alt, vs=vs)


# --------------------------------------------------------------------------
# X-Plane's provider
# --------------------------------------------------------------------------
class PlantLink:
    """X-Plane, as ``XplaneInner`` sees it: an airplane whose pitch and bank
    follow the flight director written to it, with a lag ``TAU``, while its
    servos are on and the override is set, and hold where they are when
    not. Its flight path is its pitch; there is no wind."""

    TAU = 1.0

    def __init__(self, clock, alt=6000.0, heading=0.0, tas_kt=TAS_KT):
        self.clock = clock
        self.at = None
        self.d = {}
        self.cmds = []
        self.frozen = None          # (alt, vs) the VSI and altimeter hold, or None
        self.servos = 0.0
        self.override = 0.0
        self.place(alt, heading, tas_kt)

    def place(self, alt, heading, tas_kt=None):
        self.alt, self.heading = float(alt), heading % 360.0
        self.tas_kt = self.tas_kt if tas_kt is None else tas_kt
        self.pitch = self.roll = self.vs = 0.0
        self.v = self._v()

    def _v(self):
        alt, vs = (self.alt, self.vs) if self.frozen is None else self.frozen
        return {"pitch": self.pitch, "roll": self.roll, "servos": self.servos,
                "override": self.override, "alt": alt, "vs": vs, "heading": self.heading,
                "track": self.heading, "tas": self.tas_kt * xinner.MPS_PER_KT,
                "vy": self.vs * xinner.M_PER_FT / 60.0}

    def step(self, dt):
        if self.servos > 0.5 and self.override > 0.5:
            k = min(1.0, dt / self.TAU)
            self.pitch += (float(self.d.get(xinner.FD_PITCH, self.pitch)) - self.pitch) * k
            self.roll += (float(self.d.get(xinner.FD_ROLL, self.roll)) - self.roll) * k
        v = self.tas_kt * KT_TO_MPS
        self.vs = self.tas_kt * FPM_PER_KT * math.sin(math.radians(self.pitch))
        self.alt += self.vs / 60.0 * dt
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.roll)) / v) * dt) % 360.0

    # The link's calls
    def poll(self):
        self.at = self.clock()
        self.v = self._v()

    def dref(self, name, value):
        self.d[name] = value
        if name == xinner.OVERRIDE:
            self.override = float(value)

    def cmnd(self, name):
        self.cmds.append(name)
        if name == xinner.SERVOS_ON:
            self.servos = 1.0
        elif name == xinner.SERVOS_OFF:
            self.servos = 0.0

    def close(self):
        pass


class XplaneRig(_Bus):
    DT = 0.05               # the provider's 20 Hz

    def __init__(self, log=None):
        self.log = log or logging.getLogger("conformance.xplane_inner")
        self.name = "xplane_inner"
        self.t, self.lines, self.bias = 0.0, [], {}
        self.link = PlantLink(lambda: self.t)
        fixdb.write("BARO", 29.92)
        self.il = xinner.XplaneInner(Parent("xplane_inner", self.log), self.link,
                                     clock=lambda: self.t)
        if not self.il.enabled:
            raise RuntimeError("X-Plane's provider is off: see the log")
        self.sleep(0.2)

    def _sensors(self):
        p = self.link
        self.write_sensors(p.pitch, p.roll, p.alt, p.vs, p.heading, p.tas_kt)

    def sleep(self, seconds):
        end = self.t + seconds - 1e-9
        while self.t < end:
            self.t += self.DT
            self.link.step(self.DT)
            self.il.tick()
            self._sensors()

    def reset(self, alt, heading):
        self.link.place(alt, heading)
        self.sleep(self.DT)

    def freeze_own_static(self, on):
        p = self.link
        p.frozen = (p.alt, p.vs) if on else None

    def close(self):
        self.il.close()


# --------------------------------------------------------------------------
# The box, behind its netfix parent
# --------------------------------------------------------------------------
def _as_netfix(fn, *a):
    """``fn(*a)`` called from the netfix plugin's module, so the database
    credits the write to ``netfix``, as it does a client's over the socket."""
    g = {"__name__": "fixgw.plugins.netfix"}
    exec("def call(fn, *a):\n    return fn(*a)\n", g)
    return g["call"](fn, *a)


class WireClient:
    """``fixgw.netfix.Client``'s calls on this process's database, through
    the wire format both ways: each value the box writes is a client's
    sentence, parsed and written as the netfix server writes it; each change
    of a key it subscribes to is the server's sentence, parsed as the client
    parses it. The box's own write is not sent back to it, as the server
    sends a client's write back to no one."""

    def __init__(self):
        self.cb = None
        self.inhibit = None

    def getReport(self, key):
        i = fixdb.get_raw_item(key)
        return [key, i.description, i.typestring, str(i.min), str(i.max), i.units, str(i.tol), ""]

    def read(self, key):
        x = wire.split_data(wire.server_sentence(key, fixdb.read(key)))
        return (key, x[1], wire.flag_letters(x[2], wire.SERVER_FLAGS))

    def setDataCallback(self, func):
        self.cb = func

    def subscribe(self, key):
        fixdb.callback_add("conformance-wire", key, self._changed, None)

    def _changed(self, key, value, udata):
        if key == self.inhibit or self.cb is None:
            return
        x = wire.split_data(wire.server_sentence(key, fixdb.read(key)))
        x[2] = wire.flag_letters(x[2], wire.SERVER_FLAGS)
        self.cb(x)

    def write(self, key, value, flags=""):
        x = wire.split_data(wire.client_sentence(key, value, flags))
        item = fixdb.get_raw_item(key)
        sent = tuple(bool(getattr(item, name)) if bit is None else bit
                     for bit, name in zip(wire.client_flags(x[2]),
                                          ("annunciate", "bad", "fail", "secfail")))
        self.inhibit = key
        try:
            _as_netfix(fixdb.write, key, (x[1],) + sent)
        finally:
            self.inhibit = None

    def close(self):
        pass


class BoxRig(_Bus):
    """The box as built (its own declaration, none planted), at 170 KTAS."""

    DT = 0.1

    def __init__(self, log=None, flown=None):
        from tests.core_flown import CoreFlown

        class Shipped(CoreFlown):
            PLANTED = None

        self.log = log or logging.getLogger("conformance.ilbox")
        self.name = "ilbox"
        self.t, self.lines, self.bias = 0.0, [], {}
        fixdb.write("BARO", 29.92)
        keys = ("ILCMD",) + inner_loop.ATT_KEYS + inner_loop.STATE_KEYS
        self.client = WireClient()
        self.parent = NetfixParent(self.client, keys, watch=inner_loop.STATE_KEYS, log=self.log)
        self.parent.open()
        self.box = (flown or Shipped)(self.parent, heading=0.0, alt_ft=6000.0, tas_kt=TAS_KT)
        if not self.box.enabled:
            raise RuntimeError("the box is off: see the log")
        self.sleep(0.2)

    def _sensors(self):
        a = self.box.air
        self.write_sensors(a.pitch, a.bank, a.alt_ind, a.vsi_fpm, a.heading, a.tas_kt)

    def sleep(self, seconds):
        end = self.t + seconds - 1e-9
        while self.t < end:
            self.box.step(self.DT)
            self.t = self.box.t
            self._sensors()

    def reset(self, alt, heading):
        b = self.box
        b.trim_to(tas_kt=TAS_KT, vs_fpm=0.0, alt_ft=alt)
        b.air.heading = heading % 360.0
        b.link.frozen = None
        self.sleep(self.DT)

    def freeze_own_static(self, on):
        a, link = self.box.air, self.box.link
        link.frozen = (a.alt_ind, a.vsi_fpm) if on else None

    def close(self):
        self.box.close()
