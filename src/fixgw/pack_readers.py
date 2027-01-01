#  SPDX-License-Identifier: GPL-2.0-or-later
"""The gateway's shared pack readers: airports, runway ends and terrain, all
read-only, all found through ``fixgw.data_root``.

Written for the glide plugin (GLIDE3, AER-8478; pyEfis
``docs/glide_guidance.md`` section 1.2) and shared with the terrain alert
engine since TERR3 (AER-9633, fix-gateway#884; pyEfis
``docs/terrain_alerting.md`` section 4), so the two read terrain and
runways one way.  ``fixgw.plugins.glide.packs`` is this module under its old
name.  No reader raises on construction or on a query: a reader that cannot
answer says so (``ready`` False, or ``nan`` terrain), and its plugin turns
that into a status bit.

**Airports** are the ones pyEfis's ``WaypointIndex.nearest()`` lists, read
by the same rules, so a ``GLDAPT<j>`` ident resolves as a Direct-To target
on the panel: the NASR pack (``navdata/current/airports.sqlite``), its
canonical ident (``icao_id``, else the FAA ident; on a pack built before
``icao_id``, the K form of an all-letter three-character ident), its
``elev_ft`` and its longest runway of any surface.  ``WaypointIndex`` on
pyEfis ``dev`` reads no provider airport pack, so neither does this.  A
golden file holds the two readers to one answer
(``tests/plugins/glide/fixtures``, and its twin in pyEfis).

**Runway ends** are the same pack's ``runway_ends`` table, as arrays: each
end's threshold, elevation and true alignment (the direction a landing
aircraft flies), and the elevation of the far end of its runway.  Only the
ends an airplane can land on are kept (Safety and Compliance R3, AER-9566):
an airport or gliderport by the pack's ``site_type`` when it carries one,
and on every pack no helipad (a runway id beginning ``H``) and no water or
roof-top surface.

**Terrain** is the installed GLO-30 tile tree (``terrain/tiles``), each
tile a square of big-endian int16 metres with no header, row 0 at the north
edge, both edges included (3601 posts a degree), named for its south-west
corner (``N44/N44W122.hgt``).  Each is mapped read-only as a ``>i2``
memmap, never decoded, so it shares the page cache pyEfis's SVS fills.  A
point is read two ways: bilinear between the four posts round it, as the
SVS samples (``glide``), or the highest of those four posts, the cell's
highest point (TSO-C151c App. 1 para. 2.17; the alert search).  A tile the
tree lacks is open ocean, height 0, only when GLIDE-OCEAN's record
(``.region_ocean.json``) lists it for an installed region; any other missing
tile is unknown.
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
RUNWAY_END_TABLES = ("airports", "runways", "runway_ends")
#: NASR facility types whose runways an airplane can use: airport and
#: gliderport.  Left out: heliport (H), seaplane base (C), balloonport (B),
#: ultralight flightpark (U).
AIRPLANE_SITE_TYPES = ("A", "G")
#: Runway surfaces no landplane lands on (NASR ``SURFACE_TYPE_CODE``).
NON_AIRPLANE_SURFACES = ("WATER", "ROOF-TOP", "ROOFTOP")
TERRAIN_DIR = "terrain/tiles"
OCEAN_RECORD = ".region_ocean.json"
FT_PER_M = 1.0 / 0.3048
VOID = -32768
#: Tiles kept mapped at once.  A 25 nm ring touches up to 4.
TILE_CACHE = 16
#: Cross-path spacing of a swept-area search, nm: about one post, the TAWS2
#: spike's ``dw_nm`` (fix-gateway ``doc/terrain_alert_spike.md``).
SWEEP_SPACING_NM = 0.015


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


def _open_pack(path, tables):
    """The airport pack, read-only, once it carries every table in
    ``tables`` and its ``pack_meta`` kind (when it has one) is the navdata
    kind.  Raises ``ValueError`` saying what is missing; the caller closes
    the connection."""
    uri = "file:%s?mode=ro" % os.path.abspath(path)
    con = sqlite3.connect(uri, uri=True)
    try:
        have = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = [t for t in tables if t not in have]
        if missing:
            raise ValueError("no %s table" % ", ".join(missing))
        if "pack_meta" in have:
            kind = con.execute("SELECT value FROM pack_meta WHERE key = 'kind'").fetchone()
            if kind is not None and kind[0] != AIRPORTS_KIND:
                raise ValueError("pack_meta kind %r, not %r" % (kind[0], AIRPORTS_KIND))
    except Exception:
        con.close()
        raise
    return con


class _PackTable:
    """What the airport and runway-end readers share: the pack path, its
    stamp, and a reload when the updater installs a new pack.  A subclass
    sets ``_clear`` and ``_load``."""

    def __init__(self, override=None):
        self.override = override
        self.path = None
        self.stamp = False                # never looked
        self.ready = False
        self.why = "not loaded"

    def refresh(self):
        """Reload when the updater installed a new pack (or removed it).
        True when the table changed."""
        path = pack_path(AIRPORTS_PACK, self.override)
        stamp = pack_stamp(path)
        if stamp == self.stamp and path == self.path:
            return False
        self.path, self.stamp = path, stamp
        self.ready = False
        self._clear()
        if stamp is None:
            self.why = "no airport pack at %s" % path
            return True
        try:
            self._load(path)
        except Exception as e:            # never out of the plugin loop
            self._clear()
            self.why = "%s: %s" % (path, e)
            return True
        self.ready, self.why = True, None
        return True


class AirportReader(_PackTable):
    """The airport table, loaded whole when the pack changes.  ``ready`` is
    True only when the pack opened, carries every table read, its
    ``pack_meta`` kind (when it has one) is the navdata kind, and the load
    query ran.  ``why`` says what failed.  Each row is a dict: ``point``,
    the flightplan engine's ``Point`` (ident and position, the one waypoint
    shape a Direct-To target already has; CONCEPTINIT1), and ``elev_ft``,
    ``runway_ft`` and ``site_type``."""

    def __init__(self, override=None, exclude_site_types=("H",)):
        super().__init__(override)
        self.exclude = frozenset(_norm(s) for s in (exclude_site_types or ()))
        self._clear()

    def _clear(self):
        self.rows = []
        self._lat = np.empty(0)
        self._lon = np.empty(0)

    def _load(self, path):
        con = _open_pack(path, AIRPORTS_TABLES)
        try:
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
        finally:
            con.close()
        self.rows = rows
        self._lat = np.array([r["point"].lat for r in rows], dtype=float)
        self._lon = np.array([r["point"].lon for r in rows], dtype=float)

    def within(self, lat, lon, radius_nm):
        """The rows within ``radius_nm`` of a point, by great-circle distance
        (the antimeridian handled), with a known elevation: an airport with
        none cannot be tested for its arrival height."""
        if not self.ready or not len(self.rows):
            return []
        dist = geo.distances_nm(lat, lon, self._lat, self._lon)
        return [self.rows[i] for i in np.flatnonzero(dist <= radius_nm)
                if self.rows[i]["elev_ft"] is not None]


class RunwayEndReader(_PackTable):
    """Every runway end an airplane can land on, with a position and an
    elevation, as arrays indexed alike: ``lats``, ``lons``, ``elev_ft``,
    ``align_deg`` (true, the landing direction; ``nan`` when the pack has
    none), ``far_elev_ft`` (the other end of the same runway; ``nan`` when
    it has no elevation or no row) and ``labels`` (``"KSBA 25"``).  Loaded
    whole when the pack changes; ``ready`` and ``why`` as for
    ``AirportReader``.

    An end is left out when its runway id begins ``H`` (a helipad: ``H1``,
    ``HA``, ``H-B``; 6,220 such ends carry a position at NASR cycle 2613),
    its surface is one of ``NON_AIRPLANE_SURFACES``, or, on a pack whose
    ``airports`` table has ``site_type``, its site's type is set and not one
    of ``AIRPLANE_SITE_TYPES``."""

    def __init__(self, override=None, site_types=AIRPLANE_SITE_TYPES):
        super().__init__(override)
        self.site_types = tuple(_norm(s) for s in site_types)
        self._clear()

    def _clear(self):
        self.lats = np.empty(0)
        self.lons = np.empty(0)
        self.elev_ft = np.empty(0)
        self.align_deg = np.empty(0)
        self.far_elev_ft = np.empty(0)
        self.labels = []

    def _load(self, path):
        con = _open_pack(path, RUNWAY_END_TABLES)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(airports)")}
            where = ["e.lat IS NOT NULL", "e.lon IS NOT NULL", "e.elev_ft IS NOT NULL",
                     "UPPER(r.rwy_id) NOT GLOB 'H*'",
                     "UPPER(COALESCE(r.surface, '')) NOT IN (%s)"
                     % ", ".join("?" * len(NON_AIRPLANE_SURFACES))]
            args = list(NON_AIRPLANE_SURFACES)
            if "site_type" in cols:
                where.append("(a.site_type IS NULL OR a.site_type = '' "
                             "OR UPPER(a.site_type) IN (%s))" % ", ".join("?" * len(self.site_types)))
                args += self.site_types
            rows = con.execute(
                "SELECT e.lat, e.lon, e.elev_ft, e.true_alignment_deg, "
                "(SELECT f.elev_ft FROM runway_ends f WHERE f.site_no = e.site_no "
                " AND f.rwy_id = e.rwy_id AND f.end_id != e.end_id LIMIT 1), "
                "a.icao, e.end_id "
                "FROM runway_ends e JOIN airports a ON a.site_no = e.site_no "
                "JOIN runways r ON r.site_no = e.site_no AND r.rwy_id = e.rwy_id "
                "WHERE " + " AND ".join(where), args).fetchall()
        finally:
            con.close()

        def num(col):
            return np.array([np.nan if r[col] is None else float(r[col]) for r in rows],
                            dtype=float)

        self.lats, self.lons, self.elev_ft = num(0), num(1), num(2)
        self.align_deg, self.far_elev_ft = num(3), num(4)
        self.labels = ["%s %s" % (_norm(r[5]), _norm(r[6])) for r in rows]

    def within(self, lat, lon, radius_nm):
        """``(indices, distances_nm)`` of the ends within ``radius_nm`` of a
        point by great-circle distance, nearest first."""
        if not self.ready or not len(self.lats):
            return np.empty(0, dtype=int), np.empty(0)
        dist = geo.distances_nm(lat, lon, self.lats, self.lons)
        idx = np.flatnonzero(dist <= radius_nm)
        idx = idx[np.argsort(dist[idx], kind="stable")]
        return idx, dist[idx]

    def nearest(self, lat, lon):
        """``(index, distance_nm)`` of the nearest end, or ``(None, inf)``."""
        if not self.ready or not len(self.lats):
            return None, math.inf
        dist = geo.distances_nm(lat, lon, self.lats, self.lons)
        i = int(np.argmin(dist))
        return i, float(dist[i])


def tile_name(lat_floor, lon_floor):
    """``N44W122``: the tile whose south-west corner is the point."""
    return "%s%02d%s%03d" % ("N" if lat_floor >= 0 else "S", abs(lat_floor),
                             "E" if lon_floor >= 0 else "W", abs(lon_floor))


class TerrainSampler:
    """MSL terrain height in feet at many points, ``nan`` where unknown.
    Calling it samples bilinearly; ``cell_max`` and ``swept_max`` take the
    highest post."""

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

    def _cells(self, lats, lons, out):
        """Each tile's points, with the four posts round each: yields
        ``(sel, p00, p01, p10, p11, dr, dc)``, the posts as floats (metres)
        and ``dr``/``dc`` the point's place in its cell.  A missing tile is
        written into ``out`` here (0 for ocean, else left ``nan``) and not
        yielded."""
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
            yield (sel,
                   tile[row, col].astype(float), tile[row, col + 1].astype(float),
                   tile[row + 1, col].astype(float), tile[row + 1, col + 1].astype(float),
                   row_f - row, col_f - col)

    def __call__(self, lats, lons):
        lats = np.asarray(lats, dtype=float)
        lons = np.asarray(lons, dtype=float)
        out = np.full(lats.shape, np.nan)
        for sel, p00, p01, p10, p11, dr, dc in self._cells(lats, lons, out):
            void = (p00 == VOID) | (p01 == VOID) | (p10 == VOID) | (p11 == VOID)
            m = (p00 * (1 - dr) * (1 - dc) + p01 * (1 - dr) * dc
                 + p10 * dr * (1 - dc) + p11 * dr * dc)
            out[sel] = np.where(void, np.nan, m * FT_PER_M)
        return out

    def cell_max(self, lats, lons):
        """The highest of the four posts round each point (the cell's highest
        point, TSO-C151c App. 1 para. 2.17), ft MSL, ``nan`` where any of
        them is void or the tile is unknown.  The TAWS2 spike's
        ``PostMaxSampler``."""
        lats = np.asarray(lats, dtype=float)
        lons = np.asarray(lons, dtype=float)
        out = np.full(lats.shape, np.nan)
        for sel, p00, p01, p10, p11, _dr, _dc in self._cells(lats, lons, out):
            p = np.stack([p00, p01, p10, p11])
            void = (p == VOID).any(axis=0)
            out[sel] = np.where(void, np.nan, p.max(axis=0) * FT_PER_M)
        return out

    def swept_max(self, lats, lons, track_deg, half_width_nm, spacing_nm=SWEEP_SPACING_NM):
        """For each point of a path, the highest cell (``cell_max``) on the
        line across the path through it, out to ``half_width_nm`` either side
        of it, ft MSL.  ``track_deg`` (true) is the path's direction at each
        point; it and ``half_width_nm`` are per point or one for all.  The
        line is sampled every ``spacing_nm``, the point itself included.  A
        point whose line holds any unknown sample is ``nan``: a swept area is
        clear only when all of it is known.

        The TAWS2 spike's search (``flta.py``), which sampled the same lines,
        with the flat-earth step from each point at that point's latitude."""
        lats = np.atleast_1d(np.asarray(lats, dtype=float))
        lons = np.atleast_1d(np.asarray(lons, dtype=float))
        psi = np.radians(np.broadcast_to(np.asarray(track_deg, dtype=float), lats.shape))
        half = np.maximum(np.broadcast_to(np.asarray(half_width_nm, dtype=float), lats.shape), 0.0)
        if not lats.size:
            return np.empty(0)
        k = int(math.ceil(float(np.max(half)) / spacing_nm))
        offs = np.arange(-k, k + 1) * spacing_nm
        inside = np.abs(offs)[None, :] <= half[:, None] + 1e-9
        # Right of track is (east, north) = (cos psi, -sin psi).
        east = np.cos(psi)[:, None] * offs[None, :]
        north = -np.sin(psi)[:, None] * offs[None, :]
        slat = lats[:, None] + north / 60.0
        slon = lons[:, None] + east / (60.0 * np.cos(np.radians(lats))[:, None])
        slon = (slon + 180.0) % 360.0 - 180.0
        elev = np.full(slat.shape, -np.inf)
        elev[inside] = self.cell_max(slat[inside], slon[inside])
        out = elev.max(axis=1)
        out[np.isnan(elev).any(axis=1)] = np.nan
        return out
