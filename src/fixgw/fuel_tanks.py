"""Tank contents to usable fuel, for a source that reports what is in a tank.

``FUELQn`` reads usable fuel: ``FUELQn.Max`` is capacity minus unusable
(``doc/fuel_computer.md``, "Tank quantity"; FUEL1 D2), so zero on the key is
the calibrated zero of 14 CFR 25.1337(b)(1), "the quantity of fuel remaining
in the tank is equal to the unusable fuel supply".  A simulator reports the
tank's whole contents instead: X-Plane's ``fuel_quantity[n]`` and
FlightGear's ``level-gal_us`` both run down to 0 with the unusable fuel still
counted in.  Such a source subtracts the tank's unusable fuel before it
writes ``FUELQn`` (FUELT2, fix-gateway#579).

The unusable figure for each tank comes from the aircraft profile that
config-pull delivers (makerplane-data ``docs/fuel_provider_model.md``
section 2, ``meta.fuel`` schema 2: ``slot``, ``capacity``, ``unusable``), the
same file the aircraft page reads.  A tank the profile does not list, or
lists with no unusable fuel, is written unchanged.

The result is floored at 0: the key's range starts at 0 (``FUELQt``,
``database/misc.yaml``), so below the calibrated zero the gauge reads 0.
"""

import json
import logging
import os
import time

#: Where config-pull writes the aircraft profile, beside pyEfis's config
#: (the aircraft page's default too).
PROFILE = "~/makerplane/pyefis/config/aircraft_profile.json"
#: The largest profile read.
PROFILE_MAX = 1048576
#: Seconds between checks of the profile's mtime, so an edited profile
#: takes effect without a gateway restart.
RECHECK_S = 5.0

log = logging.getLogger(__name__)
_UNREAD = object()


def profile_tanks(profile):
    """{slot: (capacity, unusable)} from a whole profile document.  A tank
    with no capacity or no unusable fuel reads unusable 0; a schema-1 profile
    (positional, before tanks carried unusable fuel) gives no tanks."""
    meta = profile.get("meta") if isinstance(profile, dict) else None
    fuel = meta.get("fuel") if isinstance(meta, dict) else None
    if not isinstance(fuel, dict) or fuel.get("schema") != 2:
        return {}
    out = {}
    for t in fuel.get("tanks") or []:
        if not isinstance(t, dict):
            continue
        slot, cap, unu = t.get("slot"), t.get("capacity"), t.get("unusable")
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 1:
            continue
        cap = float(cap) if _number(cap) and cap > 0 else None
        unu = float(unu) if _number(unu) and unu > 0 else 0.0
        if cap is None or unu >= cap:
            unu = 0.0
        out[slot] = (cap, unu)
    return out


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def usable(contents, unusable):
    """Usable fuel in a tank holding *contents*: contents less the unusable
    supply, never below 0."""
    return max(0.0, float(contents) - unusable)


class UsableFuel:
    """Converts ``FUELQn`` writes from tank contents to usable fuel.

    *path* is the aircraft profile, or None for no conversion (every value
    passes unchanged)."""

    def __init__(self, path=PROFILE, logger=None, clock=time.monotonic):
        self.path = os.path.expanduser(path) if path else None
        self.log = logger or log
        self.clock = clock
        self.unusable = {}
        self._stamp = _UNREAD
        self._checked = None
        if self.path:
            self._load()

    @classmethod
    def from_config(cls, value, logger=None):
        """A plugin's ``tank_unusable`` option: a profile path, ``true`` for
        the default path, or absent / ``false`` for no conversion."""
        if value is True:
            return cls(PROFILE, logger)
        if not value:
            return cls(None, logger)
        return cls(str(value), logger)

    def _mtime(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _load(self):
        self._checked = self.clock()
        stamp = self._mtime()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        tanks = {}
        if stamp is None:
            self.log.info("FUELQn reads tank contents: no aircraft profile at %s", self.path)
        elif stamp[1] > PROFILE_MAX:
            self.log.warning("FUELQn reads tank contents: %s is over %d bytes", self.path, PROFILE_MAX)
        else:
            try:
                with open(self.path, encoding="utf-8") as f:
                    tanks = profile_tanks(json.load(f))
            except (OSError, ValueError) as e:
                self.log.warning("FUELQn reads tank contents: %s: %s", self.path, e)
        self.unusable = {"FUELQ%d" % slot: unu for slot, (_cap, unu) in tanks.items() if unu > 0}
        for key in sorted(self.unusable):
            self.log.info("%s reads usable fuel: contents less %g gal unusable (%s)",
                          key, self.unusable[key], self.path)

    def convert(self, key, value):
        """*value* as written to *key*: usable fuel for a tank with unusable
        fuel in the profile, else unchanged."""
        if self.path is None or not key.startswith("FUELQ"):
            return value
        if self.clock() - self._checked >= RECHECK_S:
            self._load()
        unu = self.unusable.get(key)
        return value if unu is None else usable(value, unu)
