#!/usr/bin/env python3
"""ILMON1's bench kit: the gateway with a planted declaration (gateway.sh).

X-Plane's provider (``xplane_inner``) meets Soft IFR as built: it declares
BOUNDS, LIMITS, INERTIALV and SIM, and is a simulator's (``SIMULATOR``), so
nothing is said and nothing refused. To show the refusals on the glass with a
live provider, this kit plants, while the file named by ``ILMON1_PLANT``
holds one of these words, what a box that is not a simulator's would declare:

- ``none``: nothing declared, ``SIMULATOR`` False (the refusal for no limits);
- ``noatt``: BOUNDS, LIMITS and INERTIALV, ``SIMULATOR`` False (the refusal
  for no attitude sensor of its own).

While the file named by ``ILMON1_TIER`` holds a tier name, the guidance
computer holds the declaration against that tier at the engage in place of
its config's (``soft_ifr``, the default). Otherwise everything is the tree's
own, except that 7.2's writer check is taken as passed while a plant is on
(below). Used only by this kit, in a private gateway beside the bench's.
"""
import logging
import os

import fixgw.server as server
from fixgw.inner_loop import BOUNDS, INERTIAL_V, LIMITS
from fixgw.plugins.guidance import computer, tiers
from fixgw.plugins.xplane import inner

PLANT = os.environ["ILMON1_PLANT"]
TIER = os.environ["ILMON1_TIER"]
BUILT_WORDS, BUILT_SIM = inner.XplaneInner.MON_WORDS, inner.XplaneInner.SIMULATOR
PLANTS = {"none": ((), False), "noatt": ((BOUNDS, LIMITS, INERTIAL_V), False)}
log = logging.getLogger("fixgw")
said = {}


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _plant():
    word = _read(PLANT)
    if said.get("plant") != word:
        said["plant"] = word
        log.warning("ilmon1: plant %s", word or "off (as built)")
    return PLANTS.get(word)


inner.XplaneInner.MON_WORDS = property(
    lambda self: (_plant() or (BUILT_WORDS, BUILT_SIM))[0])
inner.XplaneInner.SIMULATOR = property(
    lambda self: (_plant() or (BUILT_WORDS, BUILT_SIM))[1])

# X-Plane's provider writes under the same plugin as the display's ROLL and
# PITCH (the xplane plugin), so with SIMULATOR off 7.2's writer check refuses
# it first ("Monitor not independent: ROLL from the inner loop"; run b2). A
# box that is not a simulator's reads the display's attitude over the bus,
# written by another plugin, and passes that check. While a plant is on, the
# writer check is taken as passed, so the ILMON1 refusal is the one judged.
independence = computer.Guidance._independence


def independent(self):
    if _plant() is not None:
        return None
    return independence(self)


computer.Guidance._independence = independent
hold = computer.Guidance._hold_to_tier


def _tier(self):
    t = _read(TIER)
    built = getattr(self, "_built_tier", None)
    if built is None:
        built = self._built_tier = self.tier
    self.tier = tiers.tier(t) if t else built
    if said.get("tier") != self.tier:
        said["tier"] = self.tier
        log.warning("ilmon1: tier %s", self.tier)


def held(self, il, now):
    _tier(self)
    return hold(self, il, now)


computer.Guidance._hold_to_tier = held
server.main()
