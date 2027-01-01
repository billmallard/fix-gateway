#  SPDX-License-Identifier: GPL-2.0-or-later
"""The gateway's shared pack readers (GLIDE3, AER-8478; shared since TERR3,
AER-9633): airports and terrain, both read-only, both found through
``fixgw.data_root``.  ``fixgw.plugins.glide.packs`` is this module under its
old name.

pyEfis ``docs/glide_guidance.md`` section 1.2.  Neither reader raises on
construction or on a query: a reader that cannot answer says so (``ready``
False, or ``nan`` terrain), and the plugin turns that into a ``GLDSTAT``
bit.

**Airports** are the ones pyEfis's ``WaypointIndex.nearest()`` lists, read
by the same rules, so a ``GLDAPT<j>`` ident resolves as a Direct-To target
on the panel: the NASR pack (``navdata/current/airports.sqlite``), its
canonical ident (``icao_id``, else the FAA ident; on a pack built before
``icao_id``, the K form of an all-letter three-character ident), its
``elev_ft`` and its longest runway of any surface.  ``WaypointIndex`` on
pyEfis ``dev`` reads no provider airport pack, so neither does this.  A
golden file holds the two readers to one answer
(``tests/plugins/glide/fixtures``, and its twin in pyEfis).

**Terrain** is the installed GLO-30 tile tree (``terrain/tiles``), each
tile a square of big-endian int16 metres with no header, row 0 at the north
edge, both edges included (3601 posts a degree), named for its south-west
corner (``N44/N44W122.hgt``).  Each is mapped read-only as a ``>i2``
memmap, never decoded, so it shares the page cache pyEfis's SVS fills.  A
sample is bilinear between the four posts round it, as the SVS samples.
A tile the tree lacks is open ocean, height 0, only when GLIDE-OCEAN's
record (``.region_ocean.json``) lists it for an installed region; any other
missing tile is unknown.
"""

import json
import math
import os
import sqlite3
from collections import OrderedDict

import numpy as np

from fixgw import geo
from fixgw.data_root import pack_path, pack_stamp
from fixgw.plugins.flightplan.engine import Point

AIRPORTS_PACK = "navdata/current/airports.sqlite"
AIRPORTS_KIND = "navdata"            # makerplane-data packtools/packmeta.py
AIRPORTS_TABLES = ("airports", "runways")
TERRAIN_DIR = "terrain/tiles"
OCEAN_RECORD = ".region_ocean.json"
FT_PER_M = 1.0 / 0.3048
VOID = -32768
#: Tiles kept mapped at once.  A 25 nm ring touches up to 4.
TILE_CACHE = 16


def _norm(ident):
    return (ident or "").strip().upper()


def airport_ident(raw, icao_id, legacy):
    """The canonical ident pyEfis's ``airport_idents`` gives an airport row
    (``flightplan/waypoints.py``): ``icao_id`` when the pack has it, else
    the FAA ident; on a legacy pack the K form of an all-letter
    three-character FAA ident."""
    norm = _norm(raw)
    if not legacy:
        return _norm(icao_id) or norm
    k = "K" + norm if len(norm) == 3 and norm.isalnum() else ""
    if k.isalpha():
        return k
    return norm


class AirportReader:
    """The airport table, loaded whole when the pack changes.  ``ready`` is
    True only when the pack opened, carries every table read, its
    ``pack_meta`` kind (when it has one) is the navdata kind, and the load
    query ran.  ``why`` says what failed.  Each row is a dict: ``point``,
    the flightplan engine's ``Point`` (ident and position, the one waypoint
    shape a Direct-To target already has; CONCEPTINIT1), and ``elev_ft``,
    ``runway_ft`` and ``site_type``."""

    def __init__(self, override=None, exclude_site_types=("H",)):
        self.override = override
        self.exclude = frozenset(_norm(s) for s in (exclude_site_types or ()))
        self.path = None
        self.stamp = False                # never looked
        self.ready = False
        self.why = "not loaded"
        self.rows = []
        self._lat = np.empty(0)
        self._lon = np.empty(0)

    def refresh(self):
        """Reload when the updater installed a new pack (or removed it).
        True when the table changed."""
        path = pack_path(AIRPORTS_PACK, self.override)
        stamp = pack_stamp(path)
        if stamp == self.stamp and path == self.path:
            return False
        self.path, self.stamp = path, stamp
        self.ready, self.rows = False, []
        self._lat, self._lon = np.empty(0), np.empty(0)
        if stamp is None:
            self.why = "no airport pack at %s" % path
            return True
        try:
            self.rows = self._load(path)
        except Exception as e:            # never out of the plugin loop
            self.why = "%s: %s" % (path, e)
            return True
        self._lat = np.array([r["point"].lat for r in self.rows], dtype=float)
        self._lon = np.array([r["point"].lon for r in self.rows], dtype=float)
        self.ready, self.why = True, None
        return True

    def _load(self, path):
        uri = "file:%s?mode=ro" % os.path.abspath(path)
        con = sqlite3.connect(uri, uri=True)
        try:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = [t for t in AIRPORTS_TABLES if t not in tables]
            if missing:
                raise ValueError("no %s table" % ", ".join(missing))
            if "pack_meta" in tables:
                kind = con.execute("SELECT value FROM pack_meta WHERE key = 'kind'").fetchone()
                if kind is not None and kind[0] != AIRPORTS_KIND:
                    raise ValueError("pack_meta kind %r, not %r" % (kind[0], AIRPORTS_KIND))
            cols = {r[1] for r in con.execute("PRAGMA table_info(airports)")}
            legacy = not ("icao_id" in cols and con.execute(
                "SELECT 1 FROM airports WHERE icao_id IS NOT NULL AND icao_id != '' "
                "LIMIT 1").fetchone())
            runway = dict(con.execute(
                "SELECT site_no, MAX(length_ft) FROM runways GROUP BY site_no"))
            icao_id = "NULL" if legacy else "icao_id"
            site_type = "site_type" if "site_type" in cols else "NULL"
            rows = []
            for site_no, icao, icao_idv, lat, lon, elev, stype in con.execute(
                    "SELECT site_no, icao, %s, lat, lon, elev_ft, %s FROM airports"
                    % (icao_id, site_type)):
                if not icao or lat is None or lon is None:
                    continue
                if stype and _norm(stype) in self.exclude:
                    continue
                rows.append({"point": Point(float(lat), float(lon),
                                             airport_ident(icao, icao_idv, legacy)),
                             "elev_ft": None if elev is None else float(elev),
                             "runway_ft": runway.get(site_no),
                             "site_type": stype or None})
            return rows
        finally:
            con.close()

    def within(self, lat, lon, radius_nm):
        """The rows within ``radius_nm`` of a point, by great-circle distance
        (the antimeridian handled), with a known elevation: an airport with
        none cannot be tested for its arrival height."""
        if not self.ready or not len(self.rows):
            return []
        dist = geo.distances_nm(lat, lon, self._lat, self._lon)
        return [self.rows[i] for i in np.flatnonzero(dist <= radius_nm)
                if self.rows[i]["elev_ft"] is not None]


def tile_name(lat_floor, lon_floor):
    """``N44W122``: the tile whose south-west corner is the point."""
    return "%s%02d%s%03d" % ("N" if lat_floor >= 0 else "S", abs(lat_floor),
                             "E" if lon_floor >= 0 else "W", abs(lon_floor))


class TerrainSampler:
    """MSL terrain height in feet at many points, ``nan`` where unknown."""

    def __init__(self, override=None):
        self.override = override
        self.root = None
        self.real = None
        self.ocean = frozenset()
        self.ocean_stamp = False
        self.tiles = OrderedDict()        # name -> memmap, or None for no file

    def refresh(self):
        """Follow the updater: a new tree (the ``tiles`` link flipped) drops
        every mapped tile, and a changed ocean record is read again."""
        root = pack_path(TERRAIN_DIR, self.override)
        real = os.path.realpath(root)
        if root != self.root or real != self.real:
            self.root, self.real = root, real
            self.tiles.clear()
            self.ocean_stamp = False
        record = os.path.join(root, OCEAN_RECORD)
        stamp = pack_stamp(record)
        if stamp != self.ocean_stamp:
            self.ocean_stamp = stamp
            self.ocean = self._read_ocean(record)

    @staticmethod
    def _read_ocean(record):
        """Every tile any installed region lists as ocean, by name.  A
        missing or unreadable record claims no ocean (makerplane-data
        docs/terrain.md)."""
        try:
            with open(record, encoding="utf-8") as f:
                data = json.load(f)
            names = set()
            for paths in data.values():
                for p in paths:
                    names.add(os.path.splitext(os.path.basename(p))[0].upper())
            return frozenset(names)
        except Exception:
            return frozenset()

    def _tile(self, name):
        """The tile's memmap, None when there is no usable file."""
        if name in self.tiles:
            self.tiles.move_to_end(name)
            return self.tiles[name]
        tile = None
        if self.root is not None:
            for path in (os.path.join(self.root, name[:3], name + ".hgt"),
                         os.path.join(self.root, name + ".hgt"),
                         os.path.join(self.root, name[:3], name + ".HGT"),
                         os.path.join(self.root, name + ".HGT")):
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                n = int(round(math.sqrt(size / 2)))
                if n < 2 or n * n * 2 != size:
                    break                 # not a square tile: unknown
                try:
                    tile = np.memmap(path, dtype=">i2", mode="r", shape=(n, n))
                except (OSError, ValueError):
                    tile = None
                break
        self.tiles[name] = tile
        while len(self.tiles) > TILE_CACHE:
            self.tiles.popitem(last=False)
        return tile

    def __call__(self, lats, lons):
        lats = np.asarray(lats, dtype=float)
        lons = np.asarray(lons, dtype=float)
        out = np.full(lats.shape, np.nan)
        lat_f = np.floor(lats).astype(int)
        lon_f = np.floor(lons).astype(int)
        keys = lat_f * 1000 + lon_f
        for key in np.unique(keys):
            sel = keys == key
            tlat, tlon = int(lat_f[sel].flat[0]), int(lon_f[sel].flat[0])
            name = tile_name(tlat, tlon)
            tile = self._tile(name)
            if tile is None:
                if name in self.ocean:
                    out[sel] = 0.0
                continue
            n = tile.shape[0]
            row_f = (tlat + 1.0 - lats[sel]) * (n - 1)
            col_f = (lons[sel] - tlon) * (n - 1)
            row = np.clip(row_f.astype(int), 0, n - 2)
            col = np.clip(col_f.astype(int), 0, n - 2)
            dr = row_f - row
            dc = col_f - col
            p00 = tile[row, col].astype(float)
            p01 = tile[row, col + 1].astype(float)
            p10 = tile[row + 1, col].astype(float)
            p11 = tile[row + 1, col + 1].astype(float)
            void = (p00 == VOID) | (p01 == VOID) | (p10 == VOID) | (p11 == VOID)
            m = (p00 * (1 - dr) * (1 - dc) + p01 * (1 - dr) * dc
                 + p10 * dr * (1 - dc) + p11 * dr * dc)
            out[sel] = np.where(void, np.nan, m * FT_PER_M)
        return out
