#  SPDX-License-Identifier: GPL-2.0-or-later
"""Engine-out glide reach: fixgw.plugins.glide (GLIDE3, AER-8478).

The reach of an unpowered glide at best-glide speed from the present
position, height, wind and terrain: a ring of 36 radials and the airports in
reach, nearest first.  The spec is pyEfis ``docs/glide_guidance.md``
(GLIDE1, ratified by Bill on AER-7991), sections 1, 2, 5 and 10; the keys
are GLIDE2's (``database/glide.yaml``, ``doc/glide_keys.md``); how to run it
is ``doc/plugins/glide.md``.  The arithmetic is
:mod:`fixgw.plugins.glide.reach` and the pack readers
:mod:`fixgw.pack_readers`, shared with the terrain alert engine; this
module feeds them what the bus says and writes what they return.

It reads LAT, LONG, TRACK, TALT, DALT, MAGVAR, WINDSPD, WINDDIR, WINDHELD
and IAS's ``Vg`` aux, and writes only the GLD* keys, once a second, and only on the
quorum leader.  It holds no state between ticks: a new leader needs nothing
handed over.

No ring and no list unless every input is fresh (section 5, frozen decision
(d)): a stale or flagged input, an unset number or a missing terrain tile
sets its GLDSTAT bit and fails every ring and list key.  Never a partial
ring, never a still-air ring, never the last good ring held over.  A
missing or unusable airport pack sets NO AIRPORTS and fails the list only.

One exception, Bill's ruling of 2026-12-20 (GLIDE-WIND, fix-gateway#638),
which supersedes the no-ring-in-a-turn rule: a wind that is bad only
because compute's WIND2 gate holds it through a turn is used.  WINDSPD and
WINDDIR bad (not old, not failed) with WINDHELD fresh and true mean the
held wind from before the turn; the ring and the list are computed with it
and GLDSTAT 0x80 WIND HELD says so, without invalidating the ring.  Any
other bad wind, including the phantom one WIND2 sends with nothing held
(WINDHELD false), is NO WIND.  WIND2 publishes which wind is out; this
plugin does not track the turn itself.  There is no age cap on the held
wind (Bill, 2026-12-22).

Config (``connections/glide.yaml``)::

    glide:
      load: GLIDE
      module: fixgw.plugins.glide
      glide_ratio: 10.0          # no default: unset is NO PERF
      arrival_height_ft: 1000    # no default (D3): unset is NO PERF
      turn_bank_deg: 30          # no default: unset is NO PERF
      step_nm: 0.25              # optional; default shown
      max_range_nm: 400          # optional; default shown
      exclude_site_types: [H]    # optional; default shown
      airports_pack: <path>      # optional; default from the data root
      terrain_dir: <path>        # optional; default from the data root

``glide_ratio``, ``arrival_height_ft`` and ``turn_bank_deg`` may come
instead from the top-level preferences as ``glide_ratio``,
``glide_arrival_height_ft`` and ``glide_turn_bank_deg``, where
makerplane-data's config-pull puts the aircraft profile (GLIDE4); the
connection's own value wins.
"""

import math

import numpy as np

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.quorum as quorum
from fixgw.plugins.flightplan.engine import Point
from fixgw.plugins.glide import reach
from fixgw.pack_readers import AirportReader, TerrainSampler

TICK_S = 1.0
STEP_NM = 0.25
MAX_RANGE_NM = 400.0
RADIALS = 36                         # a literal range, GLDRNG1..GLDRNG36

NO_PERF = 0x01
NO_POSITION = 0x02
NO_HEIGHT = 0x04
NO_WIND = 0x08
NO_AIR_DATA = 0x10
NO_TERRAIN = 0x20
NO_AIRPORTS = 0x40
WIND_HELD = 0x80                     # not a ring bit: the ring stands
RING_BITS = 0x3F

#: Each input and the bit its absence sets (section 5's table).
INPUTS = (
    ("LAT", NO_POSITION), ("LONG", NO_POSITION), ("TRACK", NO_POSITION),
    ("TALT", NO_HEIGHT),
    ("WINDSPD", NO_WIND), ("WINDDIR", NO_WIND),
    ("DALT", NO_AIR_DATA), ("MAGVAR", NO_AIR_DATA),
)
RING_KEYS = ["GLDRNG%d" % i for i in range(1, RADIALS + 1)]
#: GLDRNG<i> is on true bearing (i - 1) * 10 deg (frozen decision (b)).
BEARINGS = np.arange(RADIALS) * 10.0

#: The settings that come from the aircraft profile, and their names among
#: the top-level preferences.
PERF_SETTINGS = (
    ("glide_ratio", "glide_ratio"),
    ("arrival_height_ft", "glide_arrival_height_ft"),
    ("turn_bank_deg", "glide_turn_bank_deg"),
)


def resolve(config, preferences, name, pref_name):
    """A profile number: the connection's own, else the top-level
    preference, else None.  Not a number, or out of its range, is None."""
    value = config.get(name)
    if value is None or str(value).strip() == "":
        value = (preferences or {}).get(pref_name)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    if name == "glide_ratio" and value <= 0.0:
        return None
    if name == "arrival_height_ft" and value < 0.0:
        return None
    if name == "turn_bank_deg" and not 0.0 < value < 90.0:
        return None
    return value


class Plugin(plugin.PluginBase):
    join_timeout = 3.0

    def __init__(self, name, config, config_meta, airports=None, terrain=None):
        super().__init__(name, config, config_meta)
        self.tick_s = float(config.get("tick_s", TICK_S))
        self.step_nm = float(config.get("step_nm", STEP_NM))
        self.max_range_nm = float(config.get("max_range_nm", MAX_RANGE_NM))
        self.settings = {name: resolve(config, plugin.preferences, name, pref)
                         for name, pref in PERF_SETTINGS}
        self.airports = airports or AirportReader(
            config.get("airports_pack"), config.get("exclude_site_types", ("H",)))
        self.terrain = terrain or TerrainSampler(config.get("terrain_dir"))
        self.status = None
        self.listed = 0
        self.role = None
        self.last_why = None

    # ---- start and stop -------------------------------------------------
    def run(self):
        self.j = database.variables.get("j") or 0
        unset = [n for n, v in self.settings.items() if v is None]
        if unset:
            self.log.warning("glide: %s unset or out of range: no ring (NO PERF)"
                             % ", ".join(unset))
        super().run()    # the worker: loop_body(), once a tick

    def get_status(self):
        return {"Status": "-" if self.status is None else "0x%02X" % self.status,
                "Airports listed": self.listed,
                "Airport pack": "ready" if self.airports.ready else (self.airports.why or "-"),
                "Role": {None: "-", True: "leader", False: "follower"}[self.role]}

    # ---- the clock ------------------------------------------------------
    def loop_body(self):
        if self.stopping.wait(self.tick_s):
            return
        try:
            self.tick()
        except Exception as e:
            # Nothing is written this tick, so every GLD* key goes old at
            # its tol: no ring, never a stale one.
            self.log.error("glide: tick failed: %s" % e)

    def tick(self):
        """Once a second, on the leader: compute and publish everything."""
        self.role = self._is_leader()
        if not self.role:
            return
        self.publish(*self.compute())

    # ---- quorum ---------------------------------------------------------
    def _is_leader(self):
        """The same rule as compute's require_leader and fuel's, and not
        before the quorum plugin has voted once: until then quorum.leader
        is True on every node (plugins/quorum)."""
        if not quorum.enabled:
            return True
        try:
            settled = self.db_get_item("LEADER").written
        except KeyError:
            settled = True
        return bool(quorum.leader and settled)

    # ---- inputs ---------------------------------------------------------
    def _fresh(self, key):
        """The value, or None when it is old, bad, failed or never written."""
        v = self.db_read(key)
        if v[2] or v[3] or v[4] or not self.db_get_item(key).written:
            return None
        return v[0]

    def _held_wind(self):
        """(WINDSPD, WINDDIR) when both are bad only because WIND2 holds the
        wind from before a turn (WINDHELD fresh and true), else None."""
        try:
            held = self.db_read("WINDHELD")
            held_written = self.db_get_item("WINDHELD").written
        except KeyError:
            return None             # a database from before GLIDE-WIND
        if not held_written or held[2] or held[3] or held[4] or not held[0]:
            return None
        values = []
        for key in ("WINDSPD", "WINDDIR"):
            v = self.db_read(key)
            if not v[3] or v[2] or v[4] or not self.db_get_item(key).written:
                return None
            values.append(v[0])
        return tuple(values)

    def _vg(self):
        try:
            vg = self.db_get_item("IAS").get_aux_value("Vg")
        except KeyError:
            return None             # a database from before GLIDE2
        return float(vg) if vg is not None and vg > 0 else None

    def compute(self):
        """(GLDSTAT, ring or None, airports or None)."""
        status = 0
        vg = self._vg()
        if vg is None or any(v is None for v in self.settings.values()):
            status |= NO_PERF
        values = {}
        for key, bit in INPUTS:
            values[key] = self._fresh(key)
            if values[key] is None:
                status |= bit
        if status & NO_WIND:
            held = self._held_wind()
            if held is not None:
                values["WINDSPD"], values["WINDDIR"] = held
                status = (status & ~NO_WIND) | WIND_HELD

        self.airports.refresh()
        if not self.airports.ready:
            status |= NO_AIRPORTS
            if self.airports.why != self.last_why:
                self.log.warning("glide: no airport list: %s" % self.airports.why)
        self.last_why = self.airports.why

        if status & RING_BITS:
            return status, None, None
        perf = reach.Perf(glide_ratio=self.settings["glide_ratio"],
                          arrival_ft=self.settings["arrival_height_ft"],
                          bank_deg=self.settings["turn_bank_deg"], vg_kt=vg)
        magvar = values["MAGVAR"]           # MAG = TRUE + VAR
        state = reach.State(lat=values["LAT"], lon=values["LONG"],
                            track_true=values["TRACK"], talt_ft=values["TALT"],
                            dalt_ft=values["DALT"],
                            wind_from_true=(values["WINDDIR"] - magvar) % 360.0,
                            wind_kt=values["WINDSPD"])
        self.terrain.refresh()
        try:
            ring = reach.ring(perf, state, self.terrain, BEARINGS, self.step_nm,
                              self.max_range_nm)
        except reach.NoTerrain:
            return status | NO_TERRAIN, None, None
        if status & NO_AIRPORTS:
            return status, ring, None
        try:
            near = self.airports.within(state.lat, state.lon, float(ring.max()) + self.step_nm)
            listed = reach.airports(perf, state, self.terrain, near, self.step_nm)
        except reach.NoTerrain:
            return status | NO_TERRAIN, None, None
        except Exception as e:              # a failed query: NO AIRPORTS
            self.log.warning("glide: airport query failed: %s" % e)
            return status | NO_AIRPORTS, ring, None
        for a in listed:
            a["brg_mag"] = round((a["brg_true"] + magvar) % 360.0, 1) % 360.0
        return status, ring, listed[:self.j]

    # ---- outputs --------------------------------------------------------
    def publish(self, status, ring, listed):
        """Every GLD* key, every tick: what failed carries the fail flag."""
        self.status = status
        self.db_get_item("GLDSTAT").set(status, old=False, bad=False, fail=False)
        for i in range(1, RADIALS + 1):
            value = 0.0 if ring is None else float(ring[i - 1])
            self.db_get_item(f"GLDRNG{i}").set(value, old=False, bad=False, fail=ring is None)
        self.listed = 0 if listed is None else len(listed)
        self.db_get_item("GLDAPTCNT").set(self.listed, old=False, bad=False,
                                          fail=listed is None)
        for n in range(1, self.j + 1):
            row = listed[n - 1] if listed is not None and n <= len(listed) else None
            fail = row is None
            if fail:
                row = {"point": Point(0.0, 0.0), "brg_mag": 0.0, "dist_nm": 0.0, "arrive_ft": 0.0,
                       "runway_ft": 0}
            self.db_get_item(f"GLDAPT{n}").set(row["point"].id, old=False, bad=False, fail=fail)
            self.db_get_item(f"GLDAPTBRG{n}").set(row["brg_mag"], old=False, bad=False, fail=fail)
            self.db_get_item(f"GLDAPTDIS{n}").set(round(row["dist_nm"], 2), old=False,
                                                  bad=False, fail=fail)
            self.db_get_item(f"GLDAPTARR{n}").set(float(round(row["arrive_ft"])), old=False,
                                                  bad=False, fail=fail)
            self.db_get_item(f"GLDAPTRWY{n}").set(int(row["runway_ft"] or 0), old=False,
                                                  bad=False, fail=fail)
