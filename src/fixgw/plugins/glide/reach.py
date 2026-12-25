#  SPDX-License-Identifier: GPL-2.0-or-later
"""Engine-out glide reach, the arithmetic (GLIDE3, AER-8478).

pyEfis ``docs/glide_guidance.md`` section 1.1, step by step.  This module
holds no database and opens no file: the plugin hands it the inputs and a
terrain sampler, and writes what it returns.

1. Height is ``TALT``, MSL, never ``ALT``.
2. True airspeed at best glide is ``Vg / sqrt(sigma)``, sigma from the
   density altitude at each height: ``DALT`` moved with the height along the
   descent, which is the standard lapse.
3. Ground speed along bearing ``theta`` is the along-track wind plus
   ``sqrt(TAS^2 - crosswind^2)``.  A crosswind of ``TAS`` or more, or a
   ground speed of zero or less, is no reach on that radial.
4. Over the ground the aircraft covers ``L/D * GS / TAS`` feet for each foot
   of height (FAA-H-8083-3C p. 3-21, p. 3-23).
5. The turn from the present track to ``theta`` costs height: its duration
   at the configured bank, at the turn's sink rate.  At L/D max induced and
   parasite drag are equal, so at load factor ``n`` drag, and with it the
   sink rate, rises by ``(1 + n^2) / 2``.  The turn's displacement and the
   wind's drift during it are left out; the march starts from the present
   position, the turn's height already lost.
6. The march samples terrain at fixed steps along the great circle, and the
   radial ends where the path's height above the terrain falls to the
   arrival height, interpolated between the two steps either side.  Terrain
   the sampler cannot give (``nan``) before that point is no ring at all
   (section 5: NO TERRAIN).
7. An airport is in reach when the path to it, after the turn, never falls
   below the arrival height above the terrain on the way, and reaches the
   field at least the arrival height above its elevation.

What the model leaves out (wind changing with height, weight, sideslip,
configuration) is section 1.1's list, carried by the FHA row GLD-2.
"""

import math
from dataclasses import dataclass

import numpy as np

from fixgw import airdata, geo

FT_PER_NM = 1852.0 / 0.3048
FT_PER_M = 1.0 / 0.3048
MS_PER_KT = 1852.0 / 3600.0
G_MS2 = 9.80665
#: The march goes on until the path is this far below the arrival height
#: over sea level: the lowest land surface (the Dead Sea shore, about
#: -1,410 ft) cannot end a radial further out.
LOWEST_TERRAIN_FT = -1500.0


def tas_kt(vg_kt, density_alt_ft):
    """True airspeed at best glide: Vg taken as calibrated airspeed, at the
    density of that density altitude.  Density altitude is the ISA altitude
    of the density, so the shared ISA formula is exact here (fixgw.airdata,
    one copy among the plugins)."""
    return airdata.true_airspeed(vg_kt, np.asarray(density_alt_ft, dtype=float))


@dataclass(frozen=True)
class Perf:
    """The aircraft's numbers: the plugin's configuration and ``IAS.Vg``."""
    glide_ratio: float
    arrival_ft: float
    bank_deg: float
    vg_kt: float


@dataclass(frozen=True)
class State:
    """The bus, as the march uses it: everything true, everything fresh."""
    lat: float
    lon: float
    track_true: float
    talt_ft: float
    dalt_ft: float
    wind_from_true: float
    wind_kt: float


def angle_off(a_deg, b_deg):
    """The unsigned angle between two bearings, 0 to 180 deg."""
    return np.abs((np.asarray(a_deg, dtype=float) - b_deg + 180.0) % 360.0 - 180.0)


def turn_loss_ft(perf, state, bearings_true):
    """Height lost turning from the present track onto each bearing (step 5)."""
    bank = math.radians(perf.bank_deg)
    tas_ms = float(tas_kt(perf.vg_kt, state.dalt_ft)) * MS_PER_KT
    rate = G_MS2 * math.tan(bank) / tas_ms                 # rad/s
    duration = np.radians(angle_off(bearings_true, state.track_true)) / rate
    n = 1.0 / math.cos(bank)
    sink_fts = tas_ms / perf.glide_ratio * (1.0 + n * n) / 2.0 * FT_PER_M
    return sink_fts * duration


def profile(perf, state, bearings_true, distances_nm):
    """The glide path's MSL height at each distance along each bearing.

    ``bearings_true``: shape (R,).  ``distances_nm``: shape (R, K), each row
    starting at 0 and never decreasing (a row may repeat its last distance).
    Returns (R, K) heights in ft; a bearing with no reach (step 3) is
    ``-inf`` past its start.  Heun's method on dh/ds, since TAS changes with
    height along the descent."""
    bearings_true = np.asarray(bearings_true, dtype=float)
    d = np.asarray(distances_nm, dtype=float)
    wind_to = state.wind_from_true + 180.0
    rel = np.radians(wind_to - bearings_true)
    along = state.wind_kt * np.cos(rel)
    cross = np.abs(state.wind_kt * np.sin(rel))
    ld = perf.glide_ratio

    def slope(h):
        # dh/ds, ft per nm (negative), and where the radial has no reach.
        tas = tas_kt(perf.vg_kt, state.dalt_ft - (state.talt_ft - h))
        under = tas * tas - cross * cross
        gs = along + np.sqrt(np.maximum(under, 0.0))
        dead = (under <= 0.0) | (gs <= 0.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            s = -FT_PER_NM * tas / (ld * gs)
        return np.where(dead, -np.inf, s)

    h = np.empty(d.shape)
    h[:, 0] = state.talt_ft - turn_loss_ft(perf, state, bearings_true)
    for k in range(1, d.shape[1]):
        ds = d[:, k] - d[:, k - 1]
        h0 = h[:, k - 1]
        s0 = slope(h0)
        with np.errstate(invalid="ignore"):
            s1 = slope(h0 + s0 * ds)
            step = np.where(ds > 0.0, 0.5 * (s0 + s1) * ds, 0.0)
        h[:, k] = np.where(np.isfinite(h0), h0 + step, h0)
    return h


class NoTerrain(Exception):
    """The sampler could not give the terrain on a needed path (NO TERRAIN)."""


def _end(margin, arrival_ft):
    """Per row: the first column whose margin is at or under the arrival
    height (K when none), and whether unknown terrain comes at or before it."""
    under = margin <= arrival_ft
    unknown = np.isnan(margin)
    k = margin.shape[1]
    first_under = np.where(under.any(axis=1), under.argmax(axis=1), k)
    first_unknown = np.where(unknown.any(axis=1), unknown.argmax(axis=1), k)
    return first_under, first_unknown <= np.minimum(first_under, k - 1)


def max_steps(perf, state, step_nm, cap_nm):
    """Steps enough for any radial to fall below the arrival height over the
    lowest land: the still-air reach at the slowest air, stretched by the
    strongest tailwind, never past ``cap_nm``."""
    drop = state.talt_ft - (perf.arrival_ft + LOWEST_TERRAIN_FT)
    if drop <= 0.0:
        return 1
    tas_low = float(tas_kt(perf.vg_kt, state.dalt_ft - drop))
    stretch = (tas_low + state.wind_kt) / tas_low
    nm = perf.glide_ratio * drop / FT_PER_NM * stretch
    return int(math.ceil(min(nm, cap_nm) / step_nm)) + 2


def ring(perf, state, sampler, bearings_true, step_nm, cap_nm):
    """Reach along each bearing, nm (step 6).  ``sampler(lats, lons)`` gives
    terrain MSL in ft, ``nan`` where it is unknown.  Raises NoTerrain when
    unknown terrain comes before any radial's end."""
    bearings_true = np.asarray(bearings_true, dtype=float)
    k = max_steps(perf, state, step_nm, cap_nm)
    dist = np.broadcast_to(np.arange(k) * step_nm, (len(bearings_true), k))
    h = profile(perf, state, bearings_true, dist)
    lats, lons = geo.destination_points(state.lat, state.lon, bearings_true[:, None], dist)
    terrain = sampler(lats, lons)
    with np.errstate(invalid="ignore"):
        margin = h - terrain
    end, blind = _end(margin, perf.arrival_ft)
    if blind.any():
        raise NoTerrain
    reach = np.empty(len(bearings_true))
    for r, e in enumerate(end):
        if e >= k:
            reach[r] = dist[r, -1]            # past the cap: the cap
        elif e == 0 or not np.isfinite(margin[r, e - 1]) or not np.isfinite(margin[r, e]):
            reach[r] = float(dist[r, e - 1]) if e > 0 else 0.0
        else:
            m0, m1 = margin[r, e - 1], margin[r, e]
            frac = (m0 - perf.arrival_ft) / (m0 - m1)
            reach[r] = dist[r, e - 1] + frac * (dist[r, e] - dist[r, e - 1])
    return reach


def airports(perf, state, sampler, candidates, step_nm):
    """The candidates in reach (step 7), nearest first, each with its true
    bearing, distance in nm and arrival height above its field in ft.

    ``candidates``: rows with ``point`` (the flightplan engine's ``Point``:
    ident and position), ``elev_ft`` and ``runway_ft``.  Raises NoTerrain when unknown terrain lies on the path to
    a candidate before the path is under the arrival height, the ring's rule
    for a radial."""
    if not candidates:
        return []
    brg = np.array([geo.bearing_deg(state.lat, state.lon, c["point"].lat, c["point"].lon) for c in candidates])
    far = np.array([geo.distance_nm(state.lat, state.lon, c["point"].lat, c["point"].lon) for c in candidates])
    k = int(math.ceil(far.max() / step_nm)) + 1
    dist = np.minimum(np.arange(k + 1)[None, :] * step_nm, far[:, None])
    h = profile(perf, state, brg, dist)
    lats, lons = geo.destination_points(state.lat, state.lon, brg[:, None], dist)
    terrain = sampler(lats, lons)
    out = []
    for r, c in enumerate(candidates):
        on_way = dist[r] < far[r]
        with np.errstate(invalid="ignore"):
            margin = h[r, on_way] - terrain[r, on_way]
            under = margin < perf.arrival_ft
        unknown = np.isnan(margin)
        # The ring's rule (_end): unknown terrain counts only before the
        # path is already under the arrival height.  A candidate the path
        # has ruled out by then is out of reach, not blind.
        if under.any() and (not unknown.any() or under.argmax() < unknown.argmax()):
            continue
        if unknown.any():
            raise NoTerrain
        arrive = h[r, -1] - c["elev_ft"]
        if not np.isfinite(arrive) or arrive < perf.arrival_ft:
            continue                          # no reach on its bearing, or short
        out.append(dict(c, brg_true=float(brg[r]), dist_nm=float(far[r]),
                        arrive_ft=float(arrive)))
    out.sort(key=lambda a: (a["dist_nm"], a["point"].id))
    return out
