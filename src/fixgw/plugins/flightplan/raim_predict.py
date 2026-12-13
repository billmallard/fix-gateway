#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  RAIM prediction for the flight plan (RAIM3, AER-8027).
#
"""Fault-detection availability predicted along the flight plan.

makerplane/briefs/flight_plan_plan.md section 3.3.2. The library
(:mod:`fixgw.raim`, RAIM2) predicts for one place over a time window; this
module says which places and times a plan needs, and what the answer means
for the pilot. Pure functions, no bus: the plugin runs them on a worker
thread, because a long route is a few hundred predictions.

Two kinds of prediction:

- **Requested** (``FPLCMD RAIM <ident> <utc>``): one waypoint, the window
  ``window_s`` either side of the time. The waypoint is checked at the LNAV
  HAL (0.3 nm) when it is the plan's FAF or MAP, else at the terminal HAL
  (1.0 nm), as AC 90-105A 9.3.2(4) asks of each airport checked.
- **Automatic** (on activation, route commit and approach arm): the
  destination's window at the terminal HAL; when an approach is loaded,
  the FAF's window at the LNAV HAL; and the route itself, sampled every
  ``step_s`` along the plan's ETAs at the HAL of the phase the engine will
  fly there (2.0 nm en route, 1.0 nm within ``terminal_nm`` of the
  departure or destination, 0.3 nm from the FAF to the MAP). On the route,
  only a continuous loss longer than 5 minutes counts (AC 90-100A
  10.a(5), AC 90-105A 9.3.5). The worst of the three is the result.

The ETAs are the engine's straight lines between the remaining fixes, at
the groundspeed when it is at least ``min_gs_kt`` and at ``plan_speed_kt``
otherwise (on the ground, before departure), from now.

Without a pack, or with an almanac more than ``max_age_days`` old at the
latest time checked, the answer is NO DATA. It never falls back to an
assumed constellation. A prediction advises: nothing here reaches FPLAPR or
FPLINTEG.
"""

import math
import time
from dataclasses import dataclass

from fixgw import geo
from fixgw.raim import predict
from fixgw.raim.availability import DEFAULT_MASK_DEG

from fixgw.plugins.flightplan.engine import FLAG_FAF, FLAG_MAP, TYPE_AIRPORT

# RAIMPRED / RAIMAUTO
RAIM_NONE = 0
RAIM_COMPUTING = 1
RAIM_AVAILABLE = 2
RAIM_UNAVAILABLE = 3
RAIM_NO_DATA = 4

M_PER_NM = 1852.0

# Why a result is NO DATA (logged and on the plugin's status; RAIMDATAAGE
# carries it on the bus: failed with no pack, past the limit when stale).
NO_PACK = "NO PACK"
STALE_PACK = "ALMANAC TOO OLD"

# The advisories (FPLMSG, <= 64 characters).
MSG_FAF = "RAIM NOT AVAILABLE AT FAF ETA"
MSG_DEST = "RAIM NOT AVAILABLE AT DEST ETA"
MSG_ENROUTE = "RAIM NOT AVAILABLE EN ROUTE >5 MIN"

# AC 90-100A 10.a(5), AC 90-105A 9.3.5: "a predicted, continuous loss of
# RAIM of more than 5 minutes".
ENROUTE_LIMIT_S = 300.0


@dataclass(frozen=True)
class Settings:
    window_s: float = 15 * 60.0
    step_s: float = 60.0
    max_age_days: float = 90.0
    plan_speed_kt: float = 120.0
    min_gs_kt: float = 30.0
    mask_deg: float = DEFAULT_MASK_DEG
    baro: bool = False
    terminal_nm: float = 30.0
    hal_nm: tuple = (("enr", 2.0), ("term", 1.0), ("lnav", 0.3))

    def hal_m(self, phase):
        return dict(self.hal_nm)[phase] * M_PER_NM


@dataclass(frozen=True)
class PathFix:
    id: str
    lat: float
    lon: float
    slot: int = 0  # 1-based route slot, 0 for the aircraft or an off-plan point


@dataclass(frozen=True)
class PredictionPath:
    """The rest of the flight, as the prediction needs it.

    ``points`` runs from where the flight is now (the aircraft, or the first
    fix to fly when there is no position) to the destination, the last
    point. ``faf``/``map`` index ``points`` when an approach is loaded.
    ``dep_ref``/``dest_ref`` are the (lat, lon) the terminal area is
    measured from, as the engine measures it (an airport slot, or the MAP).
    """

    points: tuple
    faf: object = None
    map: object = None
    dep_ref: object = None
    dest_ref: object = None

    @property
    def destination(self):
        return self.points[-1]


@dataclass(frozen=True)
class Result:
    status: int
    reason: str = ""  # NO_PACK / STALE_PACK for NO DATA
    outages: tuple = ()  # (start_unix, end_unix), end exclusive
    msg: str = ""  # the advisory, automatic predictions only

    @property
    def first_outage(self):
        return format_window(self.outages[0]) if self.outages else ""


def format_window(window):
    """``hh:mmZ-hh:mmZ`` for (start, end) Unix times."""
    start, end = window
    return "%s-%s" % (time.strftime("%H:%MZ", time.gmtime(start)), time.strftime("%H:%MZ", time.gmtime(end)))


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def build_plan(engine, position=None):
    """The PredictionPath for what the engine holds, or None with nothing to fly.

    ``position`` is the aircraft's (lat, lon) or None. The path is the
    remaining fixes from the active leg's TO (or the first slot), through
    the MAP when an approach is loaded (the missed approach is not part of
    the trip) or the last slot, and on to a destination airport coded after
    the MAP. An off-route direct-to is the aircraft and its fix."""
    if engine.mode == "DIRECT" and not engine.act_leg and engine.to_point is not None:
        to = engine.to_point
        start = position or _point_xy(engine.from_point)
        pts = ([PathFix("", *start)] if start else []) + [PathFix(to.id, to.lat, to.lon)]
        return PredictionPath(tuple(pts), dest_ref=(to.lat, to.lon))
    route = engine.route
    if not route:
        return None
    faf_idx, map_idx = engine._faf_map_idx()
    last = map_idx or len(route)
    first = engine.act_leg if engine.mode != "NONE" and engine.act_leg else 1
    if first > last:  # past the MAP, in the missed approach: fly what is left
        last = len(route)
    slots = list(range(first, last + 1))
    airport_after = None
    if map_idx:
        later = [k for k in range(map_idx + 1, len(route) + 1) if route[k - 1].type == TYPE_AIRPORT]
        airport_after = later[-1] if later else None
        if airport_after and first <= map_idx:
            slots.append(airport_after)

    start = position
    if start is None and engine.mode != "NONE" and engine.from_point is not None:
        start = _point_xy(engine.from_point)
    pts = [PathFix("", *start)] if start else []
    index = {}
    for k in slots:
        w = route[k - 1]
        index[k] = len(pts)
        pts.append(PathFix(w.id, w.lat, w.lon, k))

    dep = route[0]
    dep_ref = (dep.lat, dep.lon) if dep.type == TYPE_AIRPORT and len(route) > 1 else None
    dest_wp = route[(airport_after or last) - 1]
    if dest_wp.type == TYPE_AIRPORT:
        dest_ref = (dest_wp.lat, dest_wp.lon)
    elif map_idx:
        dest_ref = (route[map_idx - 1].lat, route[map_idx - 1].lon)
    else:
        dest_ref = None
    return PredictionPath(tuple(pts), faf=index.get(faf_idx), map=index.get(map_idx), dep_ref=dep_ref, dest_ref=dest_ref)


def _point_xy(p):
    return None if p is None else (p.lat, p.lon)


def speed_kt(gs_kt, settings):
    if gs_kt is not None and gs_kt >= settings.min_gs_kt:
        return float(gs_kt)
    return settings.plan_speed_kt


def distances_nm(plan):
    """Cumulative distance along the plan to each point."""
    out = [0.0]
    for a, b in zip(plan.points, plan.points[1:]):
        out.append(out[-1] + geo.distance_nm(a.lat, a.lon, b.lat, b.lon))
    return out


def etas(plan, now, gs_kt, settings):
    """Unix ETA at each point."""
    v = speed_kt(gs_kt, settings)
    return [now + d / v * 3600.0 for d in distances_nm(plan)]


def requested_hal_phase(engine, slot):
    """LNAV at the plan's FAF or MAP; terminal anywhere else."""
    if slot and engine.route[slot - 1].flags & (FLAG_FAF | FLAG_MAP):
        return "lnav"
    return "term"


# ---------------------------------------------------------------------------
# Predictions
# ---------------------------------------------------------------------------

def data_check(pack, latest_unix, settings):
    """A NO DATA Result when the pack cannot answer for times up to
    ``latest_unix``, else None."""
    if pack is None:
        return Result(RAIM_NO_DATA, NO_PACK)
    if pack.age_days(latest_unix) > settings.max_age_days:
        return Result(RAIM_NO_DATA, STALE_PACK)
    return None


def _predict(pack, lat, lon, start, end, hal_m, settings):
    return predict(
        pack.entries, lat, lon, 0.0, start, end, hal_m,
        step_s=settings.step_s, mask_deg=settings.mask_deg,
        exclusions=pack.exclusions, baro=settings.baro,
    )


def _windows(prediction):
    return tuple((o.start_unix, o.start_unix + o.duration_s) for o in prediction.outages)


def predict_point(pack, lat, lon, when, hal_phase, settings):
    """A requested prediction: ``when`` +- window_s at the phase's HAL."""
    lo, hi = when - settings.window_s, when + settings.window_s
    nodata = data_check(pack, hi, settings)
    if nodata:
        return nodata
    p = _predict(pack, lat, lon, lo, hi, settings.hal_m(hal_phase), settings)
    return Result(RAIM_AVAILABLE if p.available else RAIM_UNAVAILABLE, outages=_windows(p))


def route_samples(plan, now, gs_kt, settings):
    """(unix, lat, lon, phase) every step_s from now to the destination
    ETA, the aircraft moved along the plan at the planning speed."""
    v = speed_kt(gs_kt, settings)
    dist = distances_nm(plan)
    total = dist[-1]
    s_faf = dist[plan.faf] if plan.faf is not None else None
    s_map = dist[plan.map] if plan.map is not None else None
    out = []
    k = 0
    i = 0
    while True:
        s = min(total, k * settings.step_s * v / 3600.0)
        while i + 1 < len(dist) - 1 and dist[i + 1] <= s:
            i += 1
        a = plan.points[i]
        if len(plan.points) > 1 and s > dist[i]:
            b = plan.points[i + 1]
            lat, lon = geo.destination_point(a.lat, a.lon, geo.bearing_deg(a.lat, a.lon, b.lat, b.lon), s - dist[i])
        else:
            lat, lon = a.lat, a.lon
        if s_faf is not None and s_map is not None and s_faf <= s <= s_map:
            phase = "lnav"
        elif any(ref and geo.distance_nm(lat, lon, *ref) <= settings.terminal_nm
                 for ref in (plan.dep_ref, plan.dest_ref)):
            phase = "term"
        else:
            phase = "enr"
        out.append((now + k * settings.step_s, lat, lon, phase))
        if s >= total:
            return out
        k += 1


def predict_route(pack, plan, now, gs_kt, settings):
    """The en-route check: (start, end) of every continuous loss longer
    than ENROUTE_LIMIT_S along the plan."""
    runs = []
    run = None
    for t, lat, lon, phase in route_samples(plan, now, gs_kt, settings):
        ok = _predict(pack, lat, lon, t, t, settings.hal_m(phase), settings).available
        if not ok:
            run = [t, t] if run is None else [run[0], t]
        elif run is not None:
            runs.append(run)
            run = None
    if run is not None:
        runs.append(run)
    windows = [(a, b + settings.step_s) for a, b in runs]
    return tuple(w for w in windows if w[1] - w[0] > ENROUTE_LIMIT_S)


def predict_auto(pack, plan, now, gs_kt, settings):
    """The automatic prediction for a plan: the worst of the destination
    window, the FAF window and the route.

    ``msg`` names one place, the first the pilot reaches: an en-route loss
    that is over before the FAF and destination windows open, else the FAF,
    else the destination, else the route. A loss at the FAF also shows on
    the route samples there and often in the destination window; it is the
    FAF's."""
    if plan is None:
        return Result(RAIM_NONE)
    eta = etas(plan, now, gs_kt, settings)
    nodata = data_check(pack, eta[-1] + settings.window_s, settings)
    if nodata:
        return nodata
    dest = plan.destination
    windows_open = eta[-1] - settings.window_s
    p = _predict(pack, dest.lat, dest.lon, windows_open, eta[-1] + settings.window_s,
                 settings.hal_m("term"), settings)
    at_dest = _windows(p)
    at_faf = ()
    if plan.faf is not None:
        faf = plan.points[plan.faf]
        t = eta[plan.faf]
        windows_open = min(windows_open, t - settings.window_s)
        p = _predict(pack, faf.lat, faf.lon, t - settings.window_s, t + settings.window_s,
                     settings.hal_m("lnav"), settings)
        at_faf = _windows(p)
    en_route = predict_route(pack, plan, now, gs_kt, settings)
    every = tuple(sorted(at_faf + at_dest + en_route))
    if not every:
        return Result(RAIM_AVAILABLE)
    if any(w[1] <= windows_open for w in en_route):
        msg = MSG_ENROUTE
    elif at_faf:
        msg = MSG_FAF
    elif at_dest:
        msg = MSG_DEST
    else:
        msg = MSG_ENROUTE
    return Result(RAIM_UNAVAILABLE, outages=every, msg=msg)


def age_days_now(pack, now):
    """RAIMDATAAGE: whole days since the almanac's time of applicability,
    never negative (NAVCEN's TOA is usually a day or two ahead)."""
    return max(0, int(math.floor(pack.age_days(now))))
