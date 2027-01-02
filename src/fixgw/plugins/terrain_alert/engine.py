#  SPDX-License-Identifier: GPL-2.0-or-later
"""The forward-looking terrain alert (FLTA): TERR4 (AER-9664, fix-gateway#885).

The TAWS2 spike's prototype (``doc/evidence/aer-9545-taws2/flta.py``) at
the numbers its record measured (``doc/terrain_alert_spike.md`` section 2),
reading terrain and runway ends through the shared readers of
:mod:`fixgw.pack_readers` (TERR3).  It holds no FIX key: the plugin
(:mod:`fixgw.plugins.terrain_alert`) feeds it one state a tick and writes
what it returns.

The search, per update:

* **Path.**  The track is carried forward as an arc at the turn rate (the
  least-squares slope of the track over the last 3 s, at most 8 deg/s; the
  spike's change over 1 s turned receiver-level track noise into arcs that
  found terrain, R5).  While turning
  faster than 0.5 deg/s the straight path is searched too, so a pilot who
  rolls out is covered (TSO-C151c App. 1 para. 3.1).
* **Height.**  A vertical speed within 200 fpm of zero is level flight
  (App. 3 para. 1.3) and is projected level.  A descent is carried 12 s in
  the caution search and 5 s in the warning search, then the path is
  level.  A climb is carried for the whole search.
* **Width.**  Each path point is widened either side to 0.05 nm plus 5 % of
  its distance ahead, at most 0.5 nm.
* **Terrain.**  The highest post of each cell in the swept area
  (``TerrainSampler.swept_max``, App. 1 para. 2.17).  Unknown terrain
  anywhere in the caution search makes the function unavailable, never
  clear (brief section 2.3).
* **Clearance.**  The Class C required terrain clearance (RTC, App. 3
  Alternate Table 3.1.1) of the phase, taken at each path point: a point
  inside the traffic area of the runway being approached takes the landing
  RTC whatever the aircraft's phase now (spike section 2.3).
* **Alert.**  A caution when the projected clearance is at or below the RTC
  anywhere within 60 s ahead; a warning within 40 s.  Each level stands 3 s
  after its condition last held, so it does not flicker while a pull-up
  levels the projected path onto the clearance (without it the table lines
  lose and regain a level 3 times exact, 8 at sensor noise: Safety and
  Compliance R5); entering the near-runway ring, the ground or unknown
  terrain ends it at once.
* **Near the runway** the function is off within 1 nm of the nearest usable
  threshold in the landing and takeoff phases (App. 1 Table 3.1.1 Note 3),
  but never with the aircraft more than 50 ft below that threshold (Safety
  and Compliance R2, AER-9566).  **On the ground** (below 35 kt and within
  75 ft of the nearest threshold) it is off until airborne (above 50 kt and
  100 ft above it), App. 1 para. 10.4's example.

TSO-C151c is superseded by TSO-C151d and RTCA DO-367, which were not read.
This is terrain alerting, not TAWS equipment (AC 23-18 para. 1).
"""

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from fixgw import geo

#: Class C required terrain clearance, ft: (level, descending).  TSO-C151c
#: App. 3 Alternate Table 3.1.1 (superseded; DO-367 may differ).
RTC_CLASS_C = {"cruise": (250.0, 200.0), "takeoff": (100.0, 100.0), "landing": (150.0, 100.0)}

NONE, CAUTION, WARNING = 0, 1, 2

#: Why an update computed nothing.  Each is one ``TERRSTAT`` bit in the
#: plugin; ``NEAR_RUNWAY`` and ``ON_GROUND`` are silent by design, the
#: others unavailable.
ON_GROUND = "on ground"
NEAR_RUNWAY = "near runway"
UNKNOWN_TERRAIN = "unknown terrain"


@dataclass
class Params:
    """The numbers, as the TAWS2 record set them (its section 2 says how
    each was found and what bounds it)."""
    caution_s: float = 60.0           # horizontal look-ahead, caution
    warning_s: float = 40.0           # horizontal look-ahead, warning (tables: at least 35.6 s)
    v_caution_s: float = 12.0         # descent carried, caution search (at most 14.75 s)
    v_warning_s: float = 5.0          # descent carried, warning search (at least 3.8 s)
    half_width0_nm: float = 0.05
    half_width_slope: float = 0.05    # nm of half-width per nm ahead
    half_width_max_nm: float = 0.5
    turn_paths: str = "arc+straight"  # or "arc"
    straight_above_dps: float = 0.5   # the straight path too, while turning faster
    max_turn_rate_dps: float = 8.0
    turn_window_s: float = 3.0        # the turn rate: the track's slope over this (R5)
    ds_nm: float = 0.015              # along-path spacing, about one post
    level_vs_fpm: float = 200.0       # |VS| at or under this is level flight
    alert_hold_s: float = 3.0         # a level stands this long after its condition last held (R5)
    climb_credit_s: float = math.inf  # a climb is carried this long (the whole search)
    rtc: dict = field(default_factory=lambda: dict(RTC_CLASS_C))
    traffic_area_nm: float = 5.0      # Class C traffic area radius (App. 3 para. 1.1)
    terminal_height_ft: float = 1000.0
    terminal_hyst_ft: float = 100.0   # once inside, out again only this far above it (C1)
    inhibit_nm: float = 1.0           # off inside this of the nearest threshold ...
    inhibit_phases: tuple = ("landing", "takeoff")   # ... in these phases ...
    inhibit_floor_ft: float = 50.0    # ... never with the aircraft this far below it (R2)
    ground_kt: float = 35.0           # on the ground: slower than this ...
    ground_ft: float = 75.0           # ... and within this of the threshold's height
    airborne_kt: float = 50.0         # airborne: faster than this ...
    airborne_ft: float = 100.0        # ... and this far above the threshold


@dataclass
class Result:
    level: int = NONE
    why: str = ""                     # "" computed; else one of the reasons above
    phase: str = "cruise"             # "takeoff", "cruise" or "landing"
    runway: str = ""                  # the nearest usable threshold's label
    turn_dps: float = 0.0
    t_caution: float = math.nan       # time ahead of the first caution conflict, s
    t_warning: float = math.nan
    min_margin_ft: float = math.nan   # least (clearance - RTC) in the caution search
    conflict_lat: float = math.nan    # the cell behind the level shown
    conflict_lon: float = math.nan


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


class Slope:
    """The rate of change of a sampled value, by a least-squares line over
    the samples of the last ``window_s`` seconds.  Fed each sample once, by
    its own time stamp; ``rate()`` is None until the samples span
    ``min_span_s``."""

    def __init__(self, window_s=2.0, min_span_s=0.9):
        self.window_s = window_s
        self.min_span_s = min_span_s
        self.samples = deque()

    def clear(self):
        self.samples.clear()

    def add(self, t, value):
        if self.samples and t <= self.samples[-1][0]:
            return
        self.samples.append((t, value))
        while self.samples and t - self.samples[0][0] > self.window_s:
            self.samples.popleft()

    def rate(self, now=None):
        s = self.samples
        if len(s) < 2 or s[-1][0] - s[0][0] < self.min_span_s:
            return None
        if now is not None and now - s[-1][0] > self.window_s:
            return None
        t = np.array([p[0] for p in s])
        v = np.array([p[1] for p in s])
        t = t - t.mean()
        return float((t * (v - v.mean())).sum() / (t * t).sum())


class Engine:
    """One forward-looking terrain alert function.  ``update`` once a tick.

    ``terrain`` is a :class:`fixgw.pack_readers.TerrainSampler` (its
    ``swept_max``); ``runways`` a :class:`fixgw.pack_readers.RunwayEndReader`
    (``ready``, ``nearest``, ``lats``, ``lons``, ``elev_ft``, ``labels``),
    or None.  A runway reader that is not ready is no runways: every point
    is cruise."""

    def __init__(self, terrain, runways=None, params=None):
        self.terrain = terrain
        self.runways = runways
        self.p = params or Params()
        self.tracks = deque()
        self.rwy_hist = deque()
        self.airborne = False
        self.phase = "cruise"
        self.approaching = False
        self.hr = math.inf
        self.hr_end = math.inf
        self.held = {}                    # "c"/"w" -> (time the condition last held, cell)

    # -- state kept between updates ----------------------------------------
    def _turn_rate(self, t, trk):
        """The track's rate of change, deg/s: the least-squares slope of the
        track (unwrapped) over the last ``turn_window_s``, at most
        ``max_turn_rate_dps``; 0 until the samples span half the window."""
        if self.tracks:
            trk = self.tracks[-1][1] + wrap180(trk - self.tracks[-1][1])
        self.tracks.append((t, trk))
        while t - self.tracks[0][0] > self.p.turn_window_s + 1e-9:
            self.tracks.popleft()
        if len(self.tracks) < 2 or t - self.tracks[0][0] < 0.5 * self.p.turn_window_s:
            return 0.0
        tt = np.array([q[0] for q in self.tracks])
        kk = np.array([q[1] for q in self.tracks])
        tt = tt - tt.mean()
        rate = float((tt * (kk - kk.mean())).sum() / (tt * tt).sum())
        m = self.p.max_turn_rate_dps
        return max(-m, min(m, rate))

    def _nearest(self, lat, lon):
        rw = self.runways
        if rw is None or not rw.ready:
            return None, math.inf
        return rw.nearest(lat, lon)

    def _phase(self, t, lat, lon, gs, vs, h):
        """Class C phase (TSO-C151c App. 3 para. 1.1) from the nearest usable
        threshold, and the on-ground test of App. 1 para. 10.4."""
        p = self.p
        i, d = self._nearest(lat, lon)
        if i is None:
            self.airborne = True
            self.phase = "cruise"
            self.rwy_hist.clear()
            self.hr = math.inf
            self.hr_end = math.inf
            return "cruise", None, math.inf
        # The phase takes the height against the runway's higher end, so the
        # nearest end changing on the same runway does not move it (Safety
        # and Compliance C1).  The on-ground test and the ring's floor take
        # it against the nearest end's own threshold, the one they are
        # about: against the higher end, landing at the low end of a runway
        # sloped more than 50 ft dropped the ring in the flare (C1a).
        end = float(self.runways.elev_ft[i])
        elev = end
        far = getattr(self.runways, "far_elev_ft", None)
        if far is not None and len(far) > i and math.isfinite(float(far[i])):
            elev = max(end, float(far[i]))
        hr = h - elev
        self.hr_end = h - end
        if gs < p.ground_kt and abs(self.hr_end) < p.ground_ft:
            self.airborne = False
        elif gs > p.airborne_kt and self.hr_end > p.airborne_ft:
            self.airborne = True
        self.rwy_hist.append((t, i, d))
        while len(self.rwy_hist) > 2 and t - self.rwy_hist[1][0] >= 2.0:
            self.rwy_hist.popleft()
        t0, i0, d0 = self.rwy_hist[0]
        trend = 0.0 if i0 != i or t - t0 < 1.0 else (d - d0) / (t - t0)
        self.approaching = trend < 0
        self.hr = hr
        # Into the traffic area's phase below the terminal height, as the
        # TSO defines it, and out again only terminal_hyst_ft above it: a
        # circuit flown at 1,000 ft above the field must not flip between
        # cruise and landing each tick (C1: the ring then cut a warning on
        # and off at 4 Hz).
        ceiling = p.terminal_height_ft + (0.0 if self.phase == "cruise" else p.terminal_hyst_ft)
        if d <= p.traffic_area_nm and hr < ceiling:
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
        """(t, east nm, north nm, track deg) along each path searched."""
        p = self.p
        v = gs / 3600.0                                   # nm/s
        n = max(2, int(math.ceil(v * p.caution_s / p.ds_nm)))
        t = np.linspace(0.0, p.caution_s, n + 1)
        omegas = [omega_dps]
        if p.turn_paths == "arc+straight" and abs(omega_dps) > p.straight_above_dps:
            omegas.append(0.0)
        out = []
        psi0 = math.radians(trk)
        for om in omegas:
            w = math.radians(om)
            psi = psi0 + w * t
            if abs(w) < 1e-6:
                east = v * t * math.sin(psi0)
                north = v * t * math.cos(psi0)
            else:
                r = v / w
                east = r * (math.cos(psi0) - np.cos(psi))
                north = r * (np.sin(psi) - math.sin(psi0))
            out.append((t, east, north, np.degrees(psi)))
        return out, v

    def update(self, t, lat, lon, trk, gs, vs, h):
        """One tick: time (s), position (deg), true track (deg), ground speed
        (kt), vertical speed (fpm) and geometric height (ft MSL, what
        ``TALT`` carries).  Returns a :class:`Result`."""
        p = self.p
        res = Result()
        omega = self._turn_rate(t, trk)
        res.turn_dps = omega
        phase, ri, rd = self._phase(t, lat, lon, gs, vs, h)
        res.phase = phase
        if ri is not None:
            res.runway = self.runways.labels[ri]
        if not self.airborne:
            self.held.clear()
            res.why = ON_GROUND
            return res
        col = 1 if vs < -p.level_vs_fpm else 0
        rtc = p.rtc[phase][col]
        if (ri is not None and rd <= p.inhibit_nm and phase in p.inhibit_phases
                and self.hr_end >= -p.inhibit_floor_ft):
            self.held.clear()
            res.why = NEAR_RUNWAY
            return res
        paths, v = self._paths(trk, gs, omega)
        coslat = math.cos(math.radians(lat))
        best = {"c": (math.inf, None), "w": (math.inf, None)}
        min_margin = math.inf
        for (tt, east, north, psi) in paths:
            half = np.minimum(p.half_width_max_nm, p.half_width0_nm + p.half_width_slope * v * tt)
            plat = lat + north / 60.0
            plon = lon + east / (60.0 * coslat)
            row = self.terrain.swept_max(plat, plon, psi, half)
            if np.isnan(row).any():
                self.held.clear()
                res.why = UNKNOWN_TERRAIN
                return res
            rtc_i = self._rtc_along(rtc, phase, col, ri, lat, lon, coslat, east, north)
            rate = vs / 60.0 if abs(vs) > p.level_vs_fpm else 0.0
            for which, carried, horizon in (("c", p.v_caution_s, p.caution_s),
                                            ("w", p.v_warning_s, p.warning_s)):
                if rate > 0:
                    carried = p.climb_credit_s
                clear = h + rate * np.minimum(tt, carried) - row
                if which == "c":
                    min_margin = min(min_margin, float((clear - rtc_i).min()))
                hit = (clear <= rtc_i) & (tt <= horizon + 1e-9)
                if hit.any():
                    j = int(np.argmax(hit))
                    if tt[j] < best[which][0]:
                        best[which] = (float(tt[j]), (float(plat[j]), float(plon[j])))
        res.min_margin_ft = min_margin
        res.t_caution = best["c"][0] if best["c"][1] else math.nan
        res.t_warning = best["w"][0] if best["w"][1] else math.nan
        for which in ("c", "w"):
            if best[which][1]:
                self.held[which] = (t, best[which][1])
            elif which in self.held and t - self.held[which][0] > p.alert_hold_s:
                del self.held[which]
        shown = self.held.get("w") or self.held.get("c")
        if shown:
            res.level = WARNING if "w" in self.held else CAUTION
            res.conflict_lat, res.conflict_lon = shown[1]
        return res

    def _rtc_along(self, rtc, phase, col, ri, lat, lon, coslat, east, north):
        """The RTC at each path point: a point inside the traffic area of the
        runway being approached, below the terminal height, takes the landing
        RTC, whatever the aircraft's phase now (TSO-C151c App. 1 para. 3.1:
        the search "should vary as a function of ... distance from runway")."""
        p = self.p
        out = np.full(east.shape, rtc)
        if ri is None or phase == "takeoff":
            return out
        if not (self.approaching and self.hr < p.terminal_height_ft):
            return out
        rw = self.runways
        de = (float(rw.lons[ri]) - lon) * 60.0 * coslat - east
        dn = (float(rw.lats[ri]) - lat) * 60.0 - north
        land = np.hypot(de, dn) <= p.traffic_area_nm
        return np.where(land, p.rtc["landing"][col], out)


def bearing_distance(lat, lon, to_lat, to_lon):
    """(true bearing deg, distance nm) from the aircraft to a cell."""
    brg = geo.bearing_deg(lat, lon, to_lat, to_lon) % 360.0
    return brg, geo.distance_nm(lat, lon, to_lat, to_lon)
