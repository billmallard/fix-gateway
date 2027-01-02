#  SPDX-License-Identifier: GPL-2.0-or-later
"""Terrain alerting: fixgw.plugins.terrain_alert (TERR4, AER-9664, fix-gateway#885).

The forward-looking terrain alert (FLTA) at the TAWS2 spike's numbers
(``doc/terrain_alert_spike.md``), published as TERR2's keys
(``database/terrain_alert.yaml``, ``doc/terrain_alert_keys.md``).  The
design is pyEfis ``docs/terrain_alerting.md`` (TAWS1, "the brief"),
section 2; Bill approved D1 to D13 as TAWS2 recommended (AER-9545,
2026-12-31).  The search is :mod:`fixgw.plugins.terrain_alert.engine`; the
readers are :mod:`fixgw.pack_readers`, shared with ``glide`` (TERR3); how to
run it is ``doc/plugins/terrain_alert.md``.  It is terrain alerting, never
TAWS, and claims no TSO (D3).

It reads LAT, LONG, TRACK, GS, TALT, GPS_ACCURACY_HORIZ and TERRINH, and
writes TERRSTAT, TERRFLTA, TERRVOICE, TERRPHASE, TERRBRG and TERRDIS, four
times a second, and only on the quorum leader.  TERRSINK (Mode 1) waits for
D5's source; TERRPDA, TERRCALL and TERRCALLSEQ are TERR5's.

**Height is TALT, never ALT** (frozen decision (b)), and **the vertical
speed is TALT's rate**: the slope of TALT's samples over the last 2 s, by
their own time stamps.  VS is the EFIS's barometric rate, the one Mode 1
reads (brief sections 2.1 and 2.3); FLTA projects geometric height, so it
takes the rate of the same height.  Until two TALT samples 0.9 s apart are
in, NO HEIGHT stands.

No alert is computed from a stale input (frozen decision (c), brief section
2.3): each missing input sets its TERRSTAT bit, TERRFLTA reads 0 and
TERRBRG and TERRDIS fail.  A silent function (inhibited, on the ground,
near the runway) reads 0 with its bit set too, so TERRFLTA 0 with no bit
set always means "computed, and clear".  No last good alert is held over.

Config (``connections/terrain_alert.yaml``)::

    terrain_alert:
      load: TERRAIN_ALERT
      module: fixgw.plugins.terrain_alert
      accuracy_limit_ft: 304       # POOR ACCURACY above this (horizontal)
      vertical_limit_ft: 200       # POOR ACCURACY at or above this (vertical)
      airports_pack: <path>        # optional; default from the data root
      terrain_dir: <path>          # optional; default from the data root

and the search's numbers (``caution_s``, ``warning_s``, ...), each the
engine's :class:`~fixgw.plugins.terrain_alert.engine.Params` field of that
name; the shipped file carries them with where each came from.
"""

import dataclasses
import math
import time

import fixgw.plugin as plugin
import fixgw.quorum as quorum
from fixgw.pack_readers import RunwayEndReader, TerrainSampler
from fixgw.plugins.terrain_alert import engine as eng

TICK_S = 0.25                        # 4 Hz (brief section 2.1)
ACCURACY_LIMIT_FT = 304.0            # 0.05 nm, the sweep's narrowest half-width
#: 200 ft: the height error Table G's -200 ft rows verified.  The key clamps
#: at 200, so a reading at it means 200 or worse, and trips the gate.
VERTICAL_LIMIT_FT = 200.0

NO_POSITION = 0x01
NO_HEIGHT = 0x02
POOR_ACCURACY = 0x04
NO_TERRAIN = 0x10
NO_AIRPORTS = 0x20
INHIBITED = 0x80
ON_GROUND = 0x100
NEAR_RUNWAY = 0x400
#: The bits that stop FLTA before the search (brief section 2.3).
INPUT_BITS = NO_POSITION | NO_HEIGHT | POOR_ACCURACY

#: Each input and the bit its absence sets.
INPUTS = (("LAT", NO_POSITION), ("LONG", NO_POSITION), ("TRACK", NO_POSITION),
          ("GS", NO_POSITION), ("TALT", NO_HEIGHT))

#: Phrase ids (doc/terrain_alert_keys.md, "Phrase ids").
VOICE_NONE = 0
VOICE_CAUTION_TERRAIN = 1            # "Caution, Terrain; Caution, Terrain"
VOICE_TERRAIN = 2                    # "Terrain; Terrain"
VOICE = {eng.NONE: VOICE_NONE, eng.CAUTION: VOICE_CAUTION_TERRAIN, eng.WARNING: VOICE_TERRAIN}

PHASE = {"takeoff": 1, "cruise": 2, "landing": 3}
#: Why the engine computed nothing, and the bit that says so.
WHY_BIT = {eng.ON_GROUND: ON_GROUND, eng.NEAR_RUNWAY: NEAR_RUNWAY,
           eng.UNKNOWN_TERRAIN: NO_TERRAIN}


def params_from(config):
    """The engine's numbers: the connection's own where it sets one, else
    the TAWS2 record's.  A value that is not a positive number is refused
    (the plugin does not start), never replaced."""
    fields = {f.name: f for f in dataclasses.fields(eng.Params)}
    kw = {}
    for name, value in config.items():
        if name not in fields or name in ("rtc", "turn_paths", "inhibit_phases"):
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError("terrain_alert: %s is not a number: %r" % (name, value))
        if not math.isfinite(value) and name != "climb_credit_s":
            raise ValueError("terrain_alert: %s is not finite" % name)
        if value < 0.0:
            raise ValueError("terrain_alert: %s is negative" % name)
        kw[name] = value
    p = eng.Params(**kw)
    if "turn_paths" in config:
        if config["turn_paths"] not in ("arc", "arc+straight"):
            raise ValueError("terrain_alert: turn_paths is arc or arc+straight")
        p.turn_paths = config["turn_paths"]
    if p.warning_s > p.caution_s:
        raise ValueError("terrain_alert: warning_s is longer than caution_s")
    return p


class Plugin(plugin.PluginBase):
    join_timeout = 3.0

    def __init__(self, name, config, config_meta, runways=None, terrain=None):
        super().__init__(name, config, config_meta)
        self.tick_s = float(config.get("tick_s", TICK_S))
        self.accuracy_limit_ft = float(config.get("accuracy_limit_ft", ACCURACY_LIMIT_FT))
        self.vertical_limit_ft = float(config.get("vertical_limit_ft", VERTICAL_LIMIT_FT))
        self.params = params_from(config)
        self.runways = runways or RunwayEndReader(config.get("airports_pack"))
        self.terrain = terrain or TerrainSampler(config.get("terrain_dir"))
        self.engine = eng.Engine(self.terrain, self.runways, self.params)
        self.climb = eng.Slope()
        self.talt_stamp = None
        self.status = None
        self.level = 0
        self.role = None
        self.last_why = None
        self.overruns = 0
        self.accuracy_reported = None
        self.clock = time.time            # the search's clock; TALT's stamps are on it

    # ---- start and stop -------------------------------------------------
    def get_status(self):
        return {"Status": "-" if self.status is None else "0x%03X" % self.status,
                "Alert": {0: "none", 1: "caution", 2: "warning"}[self.level],
                "Airport pack": "ready" if self.runways.ready else (self.runways.why or "-"),
                "Accuracy": {None: "-", True: "reported", False: "not reported"}[self.accuracy_reported],
                "Overruns": self.overruns,
                "Role": {None: "-", True: "leader", False: "follower"}[self.role]}

    # ---- the clock ------------------------------------------------------
    def loop_body(self):
        if self.stopping.wait(self.tick_s):
            return
        t0 = time.monotonic()
        try:
            self.tick()
        except Exception as e:
            # Nothing is written this tick, so every key goes old at its
            # tol: no alert, never a stale one.
            self.log.error("terrain_alert: tick failed: %s" % e)
        took = time.monotonic() - t0
        if took > self.tick_s:
            self.overruns += 1
            self.log.warning("terrain_alert: a tick took %.0f ms, over the %.0f ms tick"
                             % (1000.0 * took, 1000.0 * self.tick_s))

    def tick(self):
        """Four times a second, on the leader: compute and publish."""
        self.role = self._is_leader()
        if not self.role:
            return
        self.publish(*self.compute(self.clock()))

    # ---- quorum ---------------------------------------------------------
    def _is_leader(self):
        """glide's rule (and compute's require_leader): not before the
        quorum plugin has voted once."""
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

    def _climb_fpm(self, talt):
        """TALT's rate, fpm, from its samples by their own stamps; None
        until known.  A stale TALT starts it over."""
        if talt is None:
            self.climb.clear()
            self.talt_stamp = None
            return None
        stamp = self.db_get_item("TALT").timestamp
        if stamp != self.talt_stamp:
            self.talt_stamp = stamp
            self.climb.add(stamp, float(talt))
        rate = self.climb.rate(self.clock())
        return None if rate is None else 60.0 * rate

    def _poor_accuracy(self):
        """True when GPS_ACCURACY_HORIZ is fresh and above its limit, or
        GPS_ACCURACY_VERTICAL fresh and at or above its limit (Safety and
        Compliance C3: the height error binds, and TALT comes from the same
        fix), or either written bad.  A source that does not report them
        (xplane, the GNX 375) gates nothing; get_status says so."""
        # Each key read by name, so the register's scan sees both reads.
        horiz = (self.db_read("GPS_ACCURACY_HORIZ"), self.db_get_item("GPS_ACCURACY_HORIZ").written)
        vert = (self.db_read("GPS_ACCURACY_VERTICAL"), self.db_get_item("GPS_ACCURACY_VERTICAL").written)
        poor = False
        reported = False
        for (v, written), limit, at in ((horiz, self.accuracy_limit_ft, False),
                                        (vert, self.vertical_limit_ft, True)):
            if not written or v[2] or v[4]:
                continue
            reported = True
            poor = poor or bool(v[3] or v[0] > limit or (at and v[0] >= limit))
        self.accuracy_reported = reported
        return poor

    def _inhibited(self):
        v = self.db_read("TERRINH")
        return bool(v[0]) and not (v[3] or v[4])

    def compute(self, now):
        """(TERRSTAT, level, phase code, (lat, lon, cell lat, cell lon) or None)."""
        status = 0
        values = {}
        for key, bit in INPUTS:
            values[key] = self._fresh(key)
            if values[key] is None:
                status |= bit
        vs = self._climb_fpm(values["TALT"])
        if vs is None:
            status |= NO_HEIGHT
        if self._poor_accuracy():
            status |= POOR_ACCURACY
        self.runways.refresh()
        if not self.runways.ready:
            status |= NO_AIRPORTS
            if self.runways.why != self.last_why:
                self.log.warning("terrain_alert: no runways, cruise clearance everywhere: %s"
                                 % self.runways.why)
        self.last_why = self.runways.why
        inhibited = self._inhibited()
        if inhibited:
            status |= INHIBITED
        if status & INPUT_BITS:
            # The search's history (turn rate, runway trend) starts over
            # when the inputs come back; "airborne" does not.
            self.engine.tracks.clear()
            self.engine.rwy_hist.clear()
            return status, 0, 0, None
        self.terrain.refresh()
        r = self.engine.update(now, values["LAT"], values["LONG"], values["TRACK"],
                               values["GS"], vs, values["TALT"])
        status |= WHY_BIT.get(r.why, 0)
        phase = 0 if status & NO_AIRPORTS else PHASE[r.phase]
        if r.why == eng.UNKNOWN_TERRAIN or inhibited or not r.level:
            return status, 0, phase, None
        return status, r.level, phase, (values["LAT"], values["LONG"], r.conflict_lat, r.conflict_lon)

    # ---- outputs --------------------------------------------------------
    def publish(self, status, level, phase, cell):
        """Every key this row writes, every tick: TERRBRG and TERRDIS fail
        while no alert stands."""
        self.status, self.level = status, level
        self.db_get_item("TERRSTAT").set(status, old=False, bad=False, fail=False)
        self.db_get_item("TERRFLTA").set(level, old=False, bad=False, fail=False)
        self.db_get_item("TERRVOICE").set(VOICE[level], old=False, bad=False, fail=False)
        self.db_get_item("TERRPHASE").set(phase, old=False, bad=False, fail=False)
        brg = dis = 0.0
        if cell is not None:
            brg, dis = eng.bearing_distance(*cell)
            brg = round(brg, 1) % 360.0
        self.db_get_item("TERRBRG").set(min(brg, 359.9), old=False, bad=False, fail=cell is None)
        self.db_get_item("TERRDIS").set(round(dis, 2), old=False, bad=False, fail=cell is None)
