#  SPDX-License-Identifier: GPL-2.0-or-later
"""Generated flight paths for the TAWS2 false-alarm runs.

A point-mass aircraft at 4 Hz follows waypoints: bank-limited turns with a
1 s roll lag, and per leg either a step to an altitude (a constant vertical
speed, levelled off with a 10 % lead at a constant deceleration, as
TSO-C151c App. 3 para. 4.2 flies it) or a straight-line path between the
leg's end heights (a glidepath).  No wind: ground speed is airspeed and
track is heading.

Builders here turn runway ends, procedure legs and terrain into waypoint
lists; ``nuisance.py`` flies them.
"""

import math
import sqlite3

import numpy as np

G_FTS2 = 32.174
KT_FTS = 6076.115 / 3600.0
DT = 0.25


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


def bearing(lat1, lon1, lat2, lon2):
    c = math.cos(math.radians(lat1))
    return math.degrees(math.atan2((lon2 - lon1) * c, lat2 - lat1)) % 360.0


def dist_nm(lat1, lon1, lat2, lon2):
    c = math.cos(math.radians(0.5 * (lat1 + lat2)))
    return math.hypot((lat2 - lat1) * 60.0, (lon2 - lon1) * 60.0 * c)


def offset(lat, lon, brg_deg, d_nm):
    b = math.radians(brg_deg)
    return (lat + d_nm * math.cos(b) / 60.0,
            lon + d_nm * math.sin(b) / (60.0 * math.cos(math.radians(lat))))


class Wp(dict):
    """A waypoint: lat, lon, alt (ft MSL), mode ("step" or "path"), vs
    (fpm for a step), gs (kt, optional)."""


def wp(lat, lon, alt, mode="step", vs=700.0, gs=None, fly_over=False):
    return Wp(lat=lat, lon=lon, alt=alt, mode=mode, vs=vs, gs=gs, fly_over=fly_over)


def fly(wps, gs, h0, trk0=None, bank_deg=25.0, t_max=3600.0, lat0=None, lon0=None):
    """Fly the waypoints from the first one (or ``lat0``/``lon0``).
    Returns a list of (t, lat, lon, trk, gs, vs, h)."""
    if lat0 is None:
        lat0, lon0 = wps[0]["lat"], wps[0]["lon"]
        wps = wps[1:]
    lat, lon, h = lat0, lon0, h0
    trk = trk0 if trk0 is not None else bearing(lat, lon, wps[0]["lat"], wps[0]["lon"])
    omega = 0.0
    vs = 0.0
    t = 0.0
    out = []
    i = 0
    leg_start = (lat, lon, h)
    leg_len = dist_nm(lat, lon, wps[0]["lat"], wps[0]["lon"])
    while i < len(wps) and t < t_max:
        w = wps[i]
        v = (w.get("gs") or gs)
        vfts = v * KT_FTS
        wmax = math.degrees(G_FTS2 * math.tan(math.radians(bank_deg)) / vfts)
        d = dist_nm(lat, lon, w["lat"], w["lon"])
        brg = bearing(lat, lon, w["lat"], w["lon"])
        # turn anticipation onto the next leg
        nxt = wps[i + 1] if i + 1 < len(wps) else None
        switch = d < 0.03
        if nxt is not None and not w.get("fly_over"):
            out_brg = bearing(w["lat"], w["lon"], nxt["lat"], nxt["lon"])
            dpsi = abs(wrap180(out_brg - brg))
            r_turn = (v / 3600.0) / math.radians(wmax)
            lead = r_turn * math.tan(math.radians(min(dpsi, 150.0)) / 2.0)
            switch = switch or d < lead
        if d > 0.2 and abs(wrap180(brg - trk)) > 100.0 and d < 0.5:
            switch = True                                     # overflown
        if switch:
            leg_start = (w["lat"], w["lon"], w["alt"] if w["alt"] is not None else h)
            i += 1
            if i >= len(wps):
                break
            leg_len = dist_nm(leg_start[0], leg_start[1], wps[i]["lat"], wps[i]["lon"])
            continue
        # lateral
        err = wrap180(brg - trk)
        cmd = max(-wmax, min(wmax, 0.8 * err))
        omega += (cmd - omega) * min(1.0, DT / 1.0)
        # vertical
        if w["alt"] is None:
            vs_cmd = 0.0
        elif w["mode"] == "path":
            frac = 1.0 - min(1.0, d / leg_len) if leg_len > 1e-6 else 1.0
            h_tgt = leg_start[2] + (w["alt"] - leg_start[2]) * frac
            slope = (w["alt"] - leg_start[2]) / max(leg_len, 1e-6)        # ft per nm
            vs_cmd = slope * v / 60.0 + 0.5 * 60.0 * (h_tgt - h) / 10.0
        else:
            dh = w["alt"] - h
            rate = w["vs"]
            lead = 0.1 * rate
            if abs(dh) > lead:
                vs_cmd = math.copysign(rate, dh)
            else:
                v0 = rate / 60.0
                decel = v0 * v0 / (2.0 * lead)
                vs_cmd = math.copysign(60.0 * math.sqrt(2.0 * decel * abs(dh)), dh)
        vs += max(-400.0 * DT, min(400.0 * DT, vs_cmd - vs))      # 400 fpm/s
        # integrate
        trk = (trk + omega * DT) % 360.0
        step = v / 3600.0 * DT
        lat, lon = offset(lat, lon, trk, step)
        h += vs / 60.0 * DT
        t += DT
        out.append((t, lat, lon, trk, v, vs, h))
    return out


# ---------------------------------------------------------------------------
# Runway ends and procedures from the packs


def runway_end(airports_db, ident, end_id):
    """(lat, lon, elev_ft, true_alignment, length_ft, (opp_lat, opp_lon))
    for an airport's runway end."""
    con = sqlite3.connect("file:%s?mode=ro" % airports_db, uri=True)
    row = con.execute(
        "SELECT e.lat, e.lon, e.elev_ft, e.true_alignment_deg, r.length_ft, e.rwy_id, a.site_no "
        "FROM runway_ends e JOIN airports a ON a.site_no = e.site_no "
        "JOIN runways r ON r.site_no = e.site_no AND r.rwy_id = e.rwy_id "
        "WHERE (a.icao_id = ? OR a.icao = ?) AND e.end_id = ?", (ident, ident, end_id)).fetchone()
    if row is None:
        con.close()
        raise KeyError("%s %s" % (ident, end_id))
    lat, lon, elev, align, length, rwy_id, site = row
    opp = con.execute("SELECT lat, lon, elev_ft FROM runway_ends WHERE site_no = ? AND rwy_id = ? "
                      "AND end_id != ?", (site, rwy_id, end_id)).fetchone()
    con.close()
    if align is None and opp is not None:
        align = bearing(lat, lon, opp[0], opp[1])
    return dict(lat=lat, lon=lon, elev=elev, align=align, length_ft=length,
                opp=(opp[0], opp[1]) if opp else None,
                opp_elev=opp[2] if opp and opp[2] is not None else elev)


def rframe(rw, x_nm, y_nm):
    """A point in the runway frame: x along the landing direction from the
    threshold, y to the right of the centre line."""
    lat, lon = offset(rw["lat"], rw["lon"], rw["align"], x_nm)
    return offset(lat, lon, rw["align"] + 90.0, y_nm)


def pattern(rw, side="left", tpa_agl=1000.0, width_nm=0.75, ext_nm=0.6, final_nm=1.0,
            climb_fpm=700.0, gs=90.0, low_ft=50.0):
    """One circuit from lift-off: upwind, crosswind, downwind, base, a
    glidepath final to ``low_ft`` over the threshold, and a low approach
    climbing out to the far end.  Returns (waypoints, start height)."""
    e = rw["elev"]
    top = max(e, rw.get("opp_elev", e))
    tpa = top + tpa_agl
    lr = (rw["length_ft"] or 3000.0) / 6076.115
    s = -1.0 if side == "left" else 1.0
    pts = [
        (rframe(rw, 0.3 * lr, 0.0), e + 30.0, "step", climb_fpm),
        (rframe(rw, lr + 0.6, 0.0), tpa, "step", climb_fpm),
        (rframe(rw, lr + 0.6, s * width_nm), tpa, "step", climb_fpm),
        (rframe(rw, 0.0, s * width_nm), tpa, "step", 500.0),
        (rframe(rw, -ext_nm, s * width_nm), e + 0.75 * tpa_agl, "path", None),
        (rframe(rw, -final_nm, s * 0.15), e + final_nm * 318.0 + low_ft, "path", None),
        (rframe(rw, 0.0, 0.0), e + low_ft, "path", None),
        (rframe(rw, lr, 0.0), top + low_ft, "path", None),
        (rframe(rw, lr + 1.0, 0.0), top + 500.0, "step", climb_fpm),
    ]
    wps = [wp(la, lo, alt, mode, vs or 700.0) for (la, lo), alt, mode, vs in pts]
    return wps, e + 30.0


def straight_in(rw, start_nm=5.0, angle_deg=3.0, low_ft=50.0, go_around=True, gs=90.0):
    """A straight-in glidepath from ``start_nm`` to ``low_ft`` over the
    threshold, then (``go_around``) a climb out over the runway."""
    e = rw["elev"]
    grad = math.tan(math.radians(angle_deg)) * 6076.115
    lr = (rw["length_ft"] or 3000.0) / 6076.115
    h0 = e + low_ft + grad * start_nm
    pts = [wp(*rframe(rw, -start_nm - 0.5, 0.0), h0, "step"),
           wp(*rframe(rw, -start_nm, 0.0), h0, "step"),
           wp(*rframe(rw, 0.0, 0.0), e + low_ft, "path")]
    if go_around:
        top = max(e, rw.get("opp_elev", e))
        pts += [wp(*rframe(rw, lr, 0.0), top + low_ft + 100.0, "path"),
                wp(*rframe(rw, lr + 1.5, 0.0), top + 1000.0, "step", 700.0)]
    return pts, h0


def procedure(proc_db, airport, ident, mda_ft, map_ident=None, fte_nm=0.0, fte_ft=(0.0, 0.0),
              mda_offset=0.0, descend_fpm=1000.0):
    """An approach's legs, IF/IAF to the missed approach point, as waypoints:
    each fix at its altitude constraint (the lower of a window), after the
    FAF a 1,000 fpm descent to ``mda_ft + mda_offset`` and level to the MAP
    (TSO-C151c App. 2 para. 5.1).  ``fte_nm`` shifts the whole path to the
    right (negative: left); ``fte_ft`` = (before FAF, FAF to MAP) heights
    added to every constraint."""
    con = sqlite3.connect("file:%s?mode=ro" % proc_db, uri=True)
    pid = con.execute("SELECT id FROM procedures WHERE airport = ? AND kind = 'approach' AND ident = ?",
                      (airport, ident)).fetchone()[0]
    trans = con.execute("SELECT id, role, ident FROM transitions WHERE proc_id = ? ORDER BY id",
                        (pid,)).fetchall()
    legs = []
    # one approach transition (the first) then the common (final) part
    tr_app = [t for t in trans if t[1] != "common"]
    tr_com = [t for t in trans if t[1] == "common"]
    for tid, role, tident in (tr_app[:1] + tr_com):
        for row in con.execute(
                "SELECT seq, path_term, fix_id, fix_lat, fix_lon, alt_desc, alt1_ft, alt2_ft, flags "
                "FROM legs WHERE transition_id = ? ORDER BY seq", (tid,)):
            legs.append(row)
    con.close()
    pts = []
    seen_faf = False
    faf_flag = None
    for seq, pt, fix, la, lo, desc, a1, a2, flags in legs:
        if la is None or fix is None:
            continue
        if pts and pts[-1]["fix"] == fix:
            continue
        alt = a1
        if desc in ("B",) and a2 is not None:
            alt = min(a1, a2)
        pts.append(dict(fix=fix, lat=la, lon=lo, alt=alt, pt=pt, flags=flags, desc=desc))
        if map_ident and fix == map_ident:
            break
        if fix.startswith("RW"):
            break
    return pts


def procedure_waypoints(pts, faf_fix, mda_ft, gs=120.0, fte_nm=0.0, fte_ft=(0.0, 0.0),
                        mda_offset=0.0, descend_fpm=1000.0):
    out = []
    after = False
    n = len(pts)
    for k, p in enumerate(pts):
        la, lo = p["lat"], p["lon"]
        if fte_nm:
            # shift right of the local course
            if k + 1 < n:
                c = bearing(la, lo, pts[k + 1]["lat"], pts[k + 1]["lon"])
            else:
                c = bearing(pts[k - 1]["lat"], pts[k - 1]["lon"], la, lo)
            la, lo = offset(la, lo, c + 90.0, fte_nm)
        if not after:
            alt = (p["alt"] or None)
            if alt is not None:
                alt += fte_ft[0]
            out.append(wp(la, lo, alt, "step", 1000.0, gs))
            if p["fix"] == faf_fix:
                after = True
        else:
            alt = mda_ft + mda_offset + fte_ft[1]
            out.append(wp(la, lo, alt, "step", descend_fpm, gs))
    return out


def valley(terrain, a, b, agl_ft, cell_nm=0.05, pad_nm=1.0, step_nm=0.25):
    """A path along a valley floor from point ``a`` to point ``b`` (each
    (lat, lon), both on the floor): the least-cost route over a terrain grid
    of ``cell_nm`` posts, cost growing steeply with height above the lowest
    post, so it keeps to the bottom.  Height ``agl_ft`` above the highest
    floor within the next 1 nm.  Returns waypoints every ``step_nm``."""
    import heapq

    lat0 = min(a[0], b[0]) - pad_nm / 60.0
    lat1 = max(a[0], b[0]) + pad_nm / 60.0
    c = math.cos(math.radians(0.5 * (a[0] + b[0])))
    lon0 = min(a[1], b[1]) - pad_nm / (60.0 * c)
    lon1 = max(a[1], b[1]) + pad_nm / (60.0 * c)
    ny = int((lat1 - lat0) * 60.0 / cell_nm) + 1
    nx = int((lon1 - lon0) * 60.0 * c / cell_nm) + 1
    gy = np.linspace(lat0, lat1, ny)
    gx = np.linspace(lon0, lon1, nx)
    GX, GY = np.meshgrid(gx, gy)
    z = terrain(GY.ravel(), GX.ravel()).reshape(GY.shape)
    z = np.where(np.isnan(z), np.nanmax(z), z)
    w = 1.0 + ((z - z.min()) / 100.0) ** 2           # per post
    def idx(p):
        return (int(round((p[0] - lat0) / (lat1 - lat0) * (ny - 1))),
                int(round((p[1] - lon0) / (lon1 - lon0) * (nx - 1))))
    s0, s1 = idx(a), idx(b)
    dist = np.full(z.shape, np.inf)
    prev = -np.ones(z.shape + (2,), dtype=int)
    dist[s0] = 0.0
    heap = [(0.0, s0)]
    nb = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    while heap:
        d, (i, j) = heapq.heappop(heap)
        if (i, j) == s1:
            break
        if d > dist[i, j]:
            continue
        for di, dj in nb:
            k, m = i + di, j + dj
            if 0 <= k < ny and 0 <= m < nx:
                nd = d + 0.5 * (w[i, j] + w[k, m]) * math.hypot(di, dj)
                if nd < dist[k, m]:
                    dist[k, m] = nd
                    prev[k, m] = (i, j)
                    heapq.heappush(heap, (nd, (k, m)))
    route = [s1]
    while route[-1] != s0:
        pi, pj = prev[route[-1]]
        if pi < 0:
            break
        route.append((pi, pj))
    route.reverse()
    pts = np.array([(gy[i], gx[j]) for i, j in route])
    # smooth (a 9-post running mean) and resample every step_nm
    k = 9
    if len(pts) > k:
        ker = np.ones(k) / k
        sm = np.column_stack([np.convolve(np.pad(pts[:, q], (k // 2, k // 2), mode="edge"), ker, "valid")
                              for q in (0, 1)])
    else:
        sm = pts
    seg = np.hypot(np.diff(sm[:, 0]) * 60.0, np.diff(sm[:, 1]) * 60.0 * c)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    marks = np.arange(0.0, cum[-1], step_nm)
    la = np.interp(marks, cum, sm[:, 0])
    lo = np.interp(marks, cum, sm[:, 1])
    floor = terrain(la, lo)
    out = []
    for q in range(len(marks)):
        f = float(np.nanmax(floor[q:q + 5]))
        out.append(wp(float(la[q]), float(lo[q]), f + agl_ft, "step", 1000.0))
    return out
