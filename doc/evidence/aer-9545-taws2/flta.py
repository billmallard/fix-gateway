#  SPDX-License-Identifier: GPL-2.0-or-later
"""Forward-looking terrain alert: the TAWS2 spike's prototype (AER-9545).

Offline only.  It writes no FIX key and is no plugin: a caller feeds it one
state at a time (position, true track, ground speed, vertical speed and the
geometric height ``TALT`` would carry) and reads back none, caution or
warning.  It reads terrain through the ``glide`` plugin's ``TerrainSampler``
(``fixgw/plugins/glide/packs.py``) and runway ends from the airport pack's
``runway_ends`` table, the readers pyEfis ``docs/terrain_alerting.md``
section 2 names.

The search, per update:

* **Path.**  The track is carried forward at the current turn rate (from the
  track's change over the last second), as an arc.  With ``turn_paths``
  ``"arc+straight"`` the straight path is searched too, so a pilot who rolls
  out is covered (TSO-C151c App. 1 para. 3.1: "the lateral search volume
  should expand as necessary to accommodate turning flight").
* **Height.**  A vertical speed within ``level_vs_fpm`` of zero is level
  flight (TSO-C151c App. 3 para. 1.3) and is projected level.  A descent is
  carried for ``v_caution_s`` (the caution
  search) or ``v_warning_s`` (the warning search) seconds, then the path is
  level.  A descent is therefore searched for a short time ahead, terrain
  rising ahead for a long one.  A climb is carried for ``climb_credit_s``
  (by default the whole search).
* **Width.**  Each path point is widened either side to
  ``half_width0_nm + half_width_slope * distance``, at most
  ``half_width_max_nm``.
* **Terrain.**  The highest of the four posts round each sample (a cell's
  highest point, TSO-C151c App. 1 para. 2.17), or the bilinear sample
  ``glide`` uses.  Optional obstacle tops are folded in as terrain (D9).
* **Alert.**  A caution when the projected clearance is at or below the
  phase's required terrain clearance (TSO-C151c App. 3 Alternate Table
  3.1.1) anywhere within ``caution_s``; a warning when it is within
  ``warning_s``.  Unknown terrain anywhere in the caution search makes the
  function unavailable, never clear.
"""

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

FT_PER_NM = 6076.115
VOID = -32768
FT_PER_M = 1.0 / 0.3048

#: Class C required terrain clearance, ft: (level, descending).  TSO-C151c
#: App. 3 Alternate Table 3.1.1 (superseded; DO-367 may differ).
RTC_CLASS_C = {"cruise": (250.0, 200.0), "takeoff": (100.0, 100.0), "landing": (150.0, 100.0)}

NONE, CAUTION, WARNING = 0, 1, 2
LEVEL_NAME = {NONE: "none", CAUTION: "caution", WARNING: "warning"}


@dataclass
class Params:
    caution_s: float = 60.0           # horizontal look-ahead, caution
    warning_s: float = 40.0           # horizontal look-ahead, warning
    v_caution_s: float = 12.0         # vertical speed carried, caution search
    v_warning_s: float = 5.0          # vertical speed carried, warning search
    half_width0_nm: float = 0.05
    half_width_slope: float = 0.05    # nm of half-width per nm ahead
    half_width_max_nm: float = 0.5
    turn_paths: str = "arc+straight"  # or "arc"
    max_turn_rate_dps: float = 8.0
    turn_window_s: float = 1.0        # track change over this window = turn rate
    ds_nm: float = 0.015              # along-path sample spacing (~1 post)
    dw_nm: float = 0.015              # cross-path sample spacing
    level_vs_fpm: float = 200.0       # |VS| at or under this is level flight
    climb_credit: bool = True
    climb_credit_s: float = math.inf  # a climb is carried this long (inf: the whole search)
    rtc: dict = field(default_factory=lambda: dict(RTC_CLASS_C))
    traffic_area_nm: float = 5.0      # Class C "traffic area" radius (D6)
    terminal_height_ft: float = 1000.0
    rtc_where: str = "point"          # "point": the RTC of the phase where the conflict lies
    rtc_taper_nm: float = 0.0         # landing: RTC tapers linearly to 0 inside this
    inhibit_nm: float = 1.0           # no FLTA inside this of the nearest threshold ...
    inhibit_phases: tuple = ("landing", "takeoff")   # ... in these phases ...
    inhibit_floor_ft: float = 50.0    # ... and never below the threshold by more than this (R2)
    runway_clip_nm: float = 0.0       # terrain within this of a runway's centre line
    runway_clip_len_nm: float = 0.0   # ... out to this past each threshold, is the threshold
    sampling: str = "postmax"         # or "bilinear"
    min_gs_kt: float = 30.0           # below this the path is not projected


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


class PostMaxSampler:
    """The highest of the four posts round each point, ft MSL, ``nan`` where
    unknown.  Wraps a ``glide`` ``TerrainSampler`` for its tiles and its
    ocean record; ``bilinear=True`` calls the sampler itself."""

    def __init__(self, sampler, bilinear=False):
        self.sampler = sampler
        self.bilinear = bilinear

    def refresh(self):
        self.sampler.refresh()

    def __call__(self, lats, lons):
        if self.bilinear:
            return self.sampler(lats, lons)
        from fixgw.plugins.glide.packs import tile_name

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
            tile = self.sampler._tile(name)
            if tile is None:
                if name in self.sampler.ocean:
                    out[sel] = 0.0
                continue
            n = tile.shape[0]
            row = np.clip(((tlat + 1.0 - lats[sel]) * (n - 1)).astype(int), 0, n - 2)
            col = np.clip(((lons[sel] - tlon) * (n - 1)).astype(int), 0, n - 2)
            p = np.stack([tile[row, col], tile[row, col + 1],
                          tile[row + 1, col], tile[row + 1, col + 1]]).astype(float)
            void = (p == VOID).any(axis=0)
            out[sel] = np.where(void, np.nan, p.max(axis=0) * FT_PER_M)
        return out


class Runways:
    """Runway thresholds: arrays of lat, lon, elevation (ft) and the true
    alignment of each end (the direction a landing aircraft flies)."""

    def __init__(self, lat, lon, elev_ft, align_deg=None, ident=None):
        self.lat = np.asarray(lat, dtype=float)
        self.lon = np.asarray(lon, dtype=float)
        self.elev = np.asarray(elev_ft, dtype=float)
        self.align = (np.full(self.lat.shape, np.nan) if align_deg is None
                      else np.asarray(align_deg, dtype=float))
        self.ident = list(ident) if ident is not None else [""] * len(self.lat)

    @classmethod
    def from_pack(cls, path, bbox=None):
        """Every runway end with a position and an elevation, from the
        navdata airport pack (pyEfis ``tools/build_airport_db.py``)."""
        import sqlite3

        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        # Landing sites an airplane can use only (Safety and Compliance R3,
        # AER-9566): the pack has no site type, so helipads (runway ids
        # H1, H2, ...), water lanes and roof-top pads are left out by id and
        # surface.
        q = ("SELECT e.lat, e.lon, e.elev_ft, e.true_alignment_deg, a.icao || ' ' || e.end_id "
             "FROM runway_ends e JOIN airports a ON a.site_no = e.site_no "
             "JOIN runways r ON r.site_no = e.site_no AND r.rwy_id = e.rwy_id "
             "WHERE e.lat IS NOT NULL AND e.lon IS NOT NULL AND e.elev_ft IS NOT NULL "
             "AND r.rwy_id NOT GLOB 'H[0-9]*' AND COALESCE(r.surface, '') NOT IN ('WATER', 'ROOF-TOP')")
        args = ()
        if bbox:
            q += " AND e.lat BETWEEN ? AND ? AND e.lon BETWEEN ? AND ?"
            args = (bbox[0], bbox[1], bbox[2], bbox[3])
        rows = con.execute(q, args).fetchall()
        con.close()
        if not rows:
            return cls([], [], [], [], [])
        lat, lon, elev, align, ident = zip(*rows)
        align = [np.nan if a is None else a for a in align]
        return cls(lat, lon, elev, align, ident)

    def nearest(self, lat, lon):
        """(index, distance nm) of the nearest threshold, or (None, inf)."""
        if not len(self.lat):
            return None, math.inf
        d = np.hypot((self.lat - lat) * 60.0,
                     (self.lon - lon) * 60.0 * math.cos(math.radians(lat)))
        i = int(np.argmin(d))
        return i, float(d[i])


class Obstacles:
    """Obstacle tops (ft MSL) as points, folded into the search as terrain."""

    def __init__(self, lat, lon, top_ft):
        self.lat = np.asarray(lat, dtype=float)
        self.lon = np.asarray(lon, dtype=float)
        self.top = np.asarray(top_ft, dtype=float)

    @classmethod
    def from_pack(cls, path, bbox):
        import sqlite3

        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        rows = con.execute(
            "SELECT lat, lon, amsl_ft FROM obstacles WHERE lat BETWEEN ? AND ? "
            "AND lon BETWEEN ? AND ?", tuple(bbox)).fetchall()
        con.close()
        if not rows:
            return cls([], [], [])
        lat, lon, top = zip(*rows)
        return cls(lat, lon, top)


@dataclass
class Result:
    level: int = NONE
    available: bool = True
    why: str = ""
    phase: str = "cruise"
    rtc_ft: float = 0.0
    turn_dps: float = 0.0
    t_caution: float = math.nan       # time ahead of the first caution conflict, s
    t_warning: float = math.nan
    min_clear_ft: float = math.nan    # least projected clearance in the caution search
    min_margin_ft: float = math.nan   # least (clearance - RTC) in the caution search
    conflict_lat: float = math.nan
    conflict_lon: float = math.nan
    samples: int = 0


class Engine:
    """One forward-looking terrain alert function.  ``update`` once per tick."""

    def __init__(self, terrain, runways=None, params=None, obstacles=None):
        self.terrain = terrain
        self.runways = runways
        self.p = params or Params()
        self.obstacles = obstacles
        self.tracks = deque()
        self.rwy_hist = deque()
        self.airborne = False
        self.phase = "cruise"
        self.approaching = False
        self.hr = math.inf

    # -- state the plugin would keep ---------------------------------------
    def _turn_rate(self, t, trk):
        self.tracks.append((t, trk))
        while len(self.tracks) > 2 and t - self.tracks[1][0] >= self.p.turn_window_s:
            self.tracks.popleft()
        t0, k0 = self.tracks[0]
        if t - t0 < 0.5 * self.p.turn_window_s:
            return 0.0
        rate = wrap180(trk - k0) / (t - t0)
        m = self.p.max_turn_rate_dps
        return max(-m, min(m, rate))

    def _phase(self, t, lat, lon, gs, vs, h):
        """Class C phase (TSO-C151c App. 3 para. 1.1) from the nearest
        threshold; also the on-ground test of App. 1 para. 10.4."""
        if self.runways is None:
            self.airborne = True
            return "cruise", None, math.inf
        i, d = self.runways.nearest(lat, lon)
        if i is None:
            self.airborne = True
            return "cruise", None, math.inf
        hr = h - self.runways.elev[i]
        if gs < 35.0 and abs(hr) < 75.0:
            self.airborne = False
        elif gs > 50.0 and hr > 100.0:
            self.airborne = True
        self.rwy_hist.append((t, i, d))
        while len(self.rwy_hist) > 2 and t - self.rwy_hist[1][0] >= 2.0:
            self.rwy_hist.popleft()
        t0, i0, d0 = self.rwy_hist[0]
        trend = 0.0 if i0 != i or t - t0 < 1.0 else (d - d0) / (t - t0)
        self.approaching = trend < 0
        self.hr = hr
        if d <= self.p.traffic_area_nm and hr < self.p.terminal_height_ft:
            if trend < 0:
                self.phase = "landing"
            elif trend > 0 and vs > 0:
                self.phase = "takeoff"
            elif self.phase == "cruise":
                self.phase = "landing" if vs <= 0 else "takeoff"
        else:
            self.phase = "cruise"
        return self.phase, i, d

    # -- the search ----------------------------------------------------------
    def _paths(self, trk, gs, omega_dps):
        p = self.p
        v = gs / 3600.0                                   # nm/s
        dist = v * p.caution_s
        n = max(2, int(math.ceil(dist / p.ds_nm)))
        t = np.linspace(0.0, p.caution_s, n + 1)
        omegas = [omega_dps]
        if p.turn_paths == "arc+straight" and abs(omega_dps) > 0.5:
            omegas.append(0.0)
        out = []
        for om in omegas:
            psi0 = math.radians(trk)
            w = math.radians(om)
            psi = psi0 + w * t
            if abs(w) < 1e-6:
                east = v * t * math.sin(psi0)
                north = v * t * math.cos(psi0)
            else:
                r = v / w
                east = r * (math.cos(psi0) - np.cos(psi))
                north = r * (np.sin(psi) - math.sin(psi0))
            out.append((t, east, north, psi))
        return out, v

    def _cross_offsets(self, dmax):
        p = self.p
        wmax = min(p.half_width_max_nm, p.half_width0_nm + p.half_width_slope * dmax)
        k = int(math.ceil(wmax / p.dw_nm))
        return np.arange(-k, k + 1) * p.dw_nm

    def update(self, t, lat, lon, trk, gs, vs, h):
        p = self.p
        res = Result()
        omega = self._turn_rate(t, trk)
        res.turn_dps = omega
        phase, ri, rd = self._phase(t, lat, lon, gs, vs, h)
        res.phase = phase
        if not self.airborne:
            res.available, res.why = False, "on ground"
            return res
        if gs < p.min_gs_kt:
            res.available, res.why = False, "slow"
            return res
        descending = vs < -p.level_vs_fpm
        col = 1 if descending else 0
        rtc = p.rtc[phase][col]
        if (ri is not None and p.inhibit_nm and rd <= p.inhibit_nm and phase in p.inhibit_phases
                and self.hr >= -p.inhibit_floor_ft):
            res.why = "inhibited near runway"
            return res
        if phase == "landing" and ri is not None:
            if p.rtc_taper_nm and p.rtc_where != "point":
                rtc *= min(1.0, rd / p.rtc_taper_nm)
        res.rtc_ft = rtc
        paths, v = self._paths(trk, gs, omega)
        coslat = math.cos(math.radians(lat))
        best_c = math.inf
        best_w = math.inf
        min_clear = math.inf
        min_margin = math.inf
        conflict = None
        nsamp = 0
        for (tt, east, north, psi) in paths:
            d_along = v * tt
            offs = self._cross_offsets(d_along[-1])
            half = np.minimum(p.half_width_max_nm, p.half_width0_nm + p.half_width_slope * d_along)
            # cross-path unit vector (right of track): (cos psi, -sin psi)
            ce = np.cos(psi)[:, None] * offs[None, :]
            cn = -np.sin(psi)[:, None] * offs[None, :]
            e = east[:, None] + ce
            nn = north[:, None] + cn
            inside = np.abs(offs)[None, :] <= half[:, None] + 1e-9
            slat = lat + nn / 60.0
            slon = lon + e / (60.0 * coslat)
            elev = np.full(e.shape, -np.inf)
            vals = self.terrain(slat[inside], slon[inside])
            nsamp += vals.size
            if np.isnan(vals).any():
                res.available, res.why = False, "unknown terrain"
                res.samples = nsamp
                return res
            elev[inside] = vals
            if p.runway_clip_nm and self.runways is not None:
                elev = self._clip_runways(slat, slon, elev, inside)
            row = elev.max(axis=1)
            if self.obstacles is not None and len(self.obstacles.lat):
                row = self._fold_obstacles(row, lat, lon, coslat, east, north, half)
            rtc_i = self._rtc_along(rtc, phase, col, ri, lat, lon, coslat, east, north)
            for which, tv, horizon in (("c", p.v_caution_s, p.caution_s),
                                       ("w", p.v_warning_s, p.warning_s)):
                rate = vs / 60.0 if abs(vs) > p.level_vs_fpm else 0.0
                if rate > 0:
                    if not p.climb_credit:
                        rate = 0.0
                    tv = p.climb_credit_s
                alt = h + rate * np.minimum(tt, tv)
                clear = alt - row
                hit = (clear <= rtc_i) & (tt <= horizon + 1e-9)
                if which == "c":
                    min_clear = min(min_clear, float(clear.min()))
                    min_margin = min(min_margin, float((clear - rtc_i).min()))
                if hit.any():
                    j = int(np.argmax(hit))
                    if which == "c" and tt[j] < best_c:
                        best_c = float(tt[j])
                        conflict = (lat + north[j] / 60.0, lon + east[j] / (60.0 * coslat))
                    if which == "w":
                        best_w = min(best_w, float(tt[j]))
        res.samples = nsamp
        res.min_clear_ft = min_clear
        res.min_margin_ft = min_margin
        if best_w < math.inf:
            res.level, res.t_warning = WARNING, best_w
        if best_c < math.inf:
            res.t_caution = best_c
            res.conflict_lat, res.conflict_lon = conflict
            if res.level == NONE:
                res.level = CAUTION
        return res

    def _rtc_along(self, rtc, phase, col, ri, lat, lon, coslat, east, north):
        """The RTC at each path point.  With ``rtc_where`` "point", a point
        inside the traffic area of the runway being approached, below the
        terminal height, takes the landing RTC (tapered by its own distance
        to the threshold), whatever the aircraft's phase now."""
        p = self.p
        out = np.full(east.shape, rtc)
        if p.rtc_where != "point" or ri is None or phase == "takeoff":
            return out
        if not (self.approaching and self.hr < p.terminal_height_ft):
            return out
        rw = self.runways
        de = (rw.lon[ri] - lon) * 60.0 * coslat - east
        dn = (rw.lat[ri] - lat) * 60.0 - north
        d = np.hypot(de, dn)
        land = d <= p.traffic_area_nm
        r = np.where(land, p.rtc["landing"][col], rtc)
        if p.rtc_taper_nm:
            r = np.where(land, r * np.minimum(1.0, d / p.rtc_taper_nm), r)
        return r

    def _fold_obstacles(self, row, lat, lon, coslat, east, north, half):
        """Each obstacle inside the swept area raises the row of its nearest
        path point to its top."""
        ob = self.obstacles
        reach = east.size and (math.hypot(east[-1], north[-1]) + self.p.half_width_max_nm)
        oe = (ob.lon - lon) * 60.0 * coslat
        on = (ob.lat - lat) * 60.0
        near = np.flatnonzero(np.hypot(oe, on) <= reach + 0.1)
        if not near.size:
            return row
        row = row.copy()
        de = oe[near][:, None] - east[None, :]
        dn = on[near][:, None] - north[None, :]
        dist = np.hypot(de, dn)
        j = dist.argmin(axis=1)
        ok = dist[np.arange(len(near)), j] <= half[j]
        for k, jj in zip(near[ok], j[ok]):
            if ob.top[k] > row[jj]:
                row[jj] = ob.top[k]
        return row

    def _clip_runways(self, slat, slon, elev, inside):
        """Terrain samples on a runway or its extended centre line (within
        ``runway_clip_nm`` of it, out to ``runway_clip_len_nm`` past the
        threshold) read as the threshold's elevation: the surface model's
        trees and roofs there are what a landing aircraft passes over."""
        rw = self.runways
        p = self.p
        lat0, lon0 = float(slat[0, 0]), float(slon[0, 0])
        c = math.cos(math.radians(lat0))
        reach = 6.0
        de = (rw.lon - lon0) * 60.0 * c
        dn = (rw.lat - lat0) * 60.0
        cand = np.flatnonzero((np.hypot(de, dn) < reach) & ~np.isnan(rw.align))
        if not cand.size:
            return elev
        se = (slon - lon0) * 60.0 * c
        sn = (slat - lat0) * 60.0
        for k in cand:
            a = math.radians(rw.align[k])
            ue, un = math.sin(a), math.cos(a)          # landing direction
            re_ = se - de[k]
            rn = sn - dn[k]
            along = re_ * ue + rn * un                 # + past the threshold, onto the runway
            cross = np.abs(re_ * un - rn * ue)
            m = inside & (cross <= p.runway_clip_nm) & (along >= -p.runway_clip_len_nm) & (along <= 0.0)
            if m.any():
                elev = np.where(m, np.minimum(elev, rw.elev[k]), elev)
        return elev
