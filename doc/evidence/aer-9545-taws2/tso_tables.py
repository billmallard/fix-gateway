#  SPDX-License-Identifier: GPL-2.0-or-later
"""The TSO-C151c Class C test tables, flown against the prototype (TAWS2).

Every line of Appendix 3's Tables A, B and E, Appendix 2's Table F (applies
to Class C as written, App. 3 para. 1.7) and Table G (100-250 kt, 1.0 g pull,
App. 3 para. 2.0), and the nuisance cases of App. 3 paras. 4.2 and 4.3.
TSO-C151c is superseded; DO-367 may differ in any line.

Synthetic terrain, flown due north from 40 N 100 W at 4 Hz.  Only the
feature under test can alert: other terrain lies well below the run.

    python3 tso_tables.py                 # every line, the chosen numbers
    python3 tso_tables.py --bounds        # the bound each line puts on each number
    python3 tso_tables.py --json out.json
"""

import argparse
import json
import math
import os
import sys
from dataclasses import asdict, replace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from flta import CAUTION, NONE, WARNING, Engine, Params, Runways  # noqa: E402

LAT0, LON0 = 40.0, -100.0
G = 32.174
DT = 0.25
KT = 6076.115 / 3600.0            # ft/s per kt


class Synth:
    """Terrain as a function of distance north (nm) and east (nm) of the
    origin: a base height, blocks ``(n0, n1, half_width, height)`` astride
    the north-going track, and boxes ``(n0, n1, e0, e1, height)``."""

    def __init__(self, base, blocks=(), boxes=()):
        self.base = base
        self.blocks = list(blocks)
        self.boxes = list(boxes)

    def refresh(self):
        pass

    def __call__(self, lats, lons):
        lats = np.asarray(lats, dtype=float)
        lons = np.asarray(lons, dtype=float)
        n = (lats - LAT0) * 60.0
        e = (lons - LON0) * 60.0 * math.cos(math.radians(LAT0))
        out = np.full(lats.shape, float(self.base))
        for n0, n1, hw, hgt in self.blocks:
            m = (n >= n0) & (n <= n1) & (np.abs(e) <= hw)
            out = np.where(m, np.maximum(out, hgt), out)
        for n0, n1, e0, e1, hgt in self.boxes:
            m = (n >= n0) & (n <= n1) & (e >= e0) & (e <= e1)
            out = np.where(m, np.maximum(out, hgt), out)
        return out

    def at(self, n):
        return float(self(np.array([LAT0 + n / 60.0]), np.array([LON0]))[0])


def runway_at(n_nm, elev=0.0):
    return Runways([LAT0 + n_nm / 60.0], [LON0], [elev], [0.0], ["SYN 36"])


def fly(params, terrain, runways, gs, h0, vs0, n0, t_end, err=0.0, profile=None,
        recover=None, recover_on="warning", cell=None, vs_bias=0.0):
    """Fly north at ``gs`` from ``n0`` nm, true height ``h0`` and vertical
    speed ``vs0``; the engine reads height ``true + err``.

    ``profile(t, h, vs)`` returns the commanded vertical speed (a normal
    level-off); ``recover`` = (delay_s, pull_g, target_gamma_deg) flies the
    escape from the first ``recover_on`` alert ("warning" or "any").
    Returns the log of the run."""
    eng = Engine(terrain, runways, params)
    eng.airborne = True
    v = gs * KT
    n, h, vs = n0, h0, vs0
    t = 0.0
    log = dict(first_caution=None, first_warning=None, trigger=None, min_clear=math.inf,
               min_clear_cell=math.inf, min_margin=math.inf, unavailable=0, ticks=0, levels=[])
    gamma = math.asin(max(-1.0, min(1.0, vs / 60.0 / v)))
    pull_start = None
    while t <= t_end:
        r = eng.update(t, LAT0 + n / 60.0, LON0, 0.0, gs, vs + vs_bias, h + err)
        log["ticks"] += 1
        log["levels"].append(r.level)
        if not r.available:
            log["unavailable"] += 1
        terr = terrain.at(n)
        state = dict(t=t, n=n, h=h, hat=h - terr, vs=vs, tc=r.t_caution, tw=r.t_warning,
                     phase=r.phase, rtc=r.rtc_ft)
        if r.available and not math.isnan(r.min_clear_ft):
            log["min_margin"] = min(log["min_margin"], r.min_margin_ft)
        if r.level >= CAUTION and log["first_caution"] is None:
            log["first_caution"] = state
        if r.level >= WARNING and log["first_warning"] is None:
            log["first_warning"] = state
        trig = log["first_warning"] if recover_on == "warning" else log["first_caution"]
        if recover and trig is not None and log["trigger"] is None:
            log["trigger"] = trig
            pull_start = t + recover[0]
        # dynamics
        if recover and pull_start is not None and t >= pull_start:
            target = math.radians(recover[2])
            rate = recover[1] * G / v
            if gamma < target:
                gamma = min(target, gamma + rate * DT)
            vs = 60.0 * v * math.sin(gamma)
        elif profile is not None:
            vs = profile(t, h - terr, vs)
            gamma = math.asin(max(-1.0, min(1.0, vs / 60.0 / v)))
        h += vs / 60.0 * DT
        n += gs / 3600.0 * DT
        t += DT
        hat = h - terrain.at(n)
        log["min_clear"] = min(log["min_clear"], hat)
        if cell is not None and cell[0] <= n <= cell[1]:
            log["min_clear_cell"] = min(log["min_clear_cell"], hat)
    log["n_end"] = n
    return log


# --------------------------------------------------------------------------
# Table lines.  Each returns dict(line, ok, margin, detail).


def table_a(params, vs_fpm, col_e, col_f, gs=150.0):
    """App. 3 Table A: cruise descent at ``vs_fpm`` toward level terrain,
    no level-off; 3 s delay, 1.0 g pull to level, 200 ft kept."""
    terr = Synth(0.0)
    log = fly(params, terr, None, gs, 1500.0, -vs_fpm, 0.0, 200.0,
              recover=(3.0, 1.0, 0.0))
    w = log["first_warning"]
    first = log["first_caution"]
    ok_e = w is not None and w["hat"] >= col_e and log["min_clear"] >= 200.0
    ok_f = first is not None and first["hat"] <= col_f
    return dict(warn_hat=None if w is None else round(w["hat"], 1),
                first_alert_hat=None if first is None else round(first["hat"], 1),
                recovered_ft=round(log["min_clear"], 1),
                ok=ok_e and ok_f,
                margin_e=None if w is None else round(w["hat"] - col_e, 1),
                margin_f=None if first is None else round(col_f - first["hat"], 1),
                margin_recovery=round(log["min_clear"] - 200.0, 1))


def table_e(params, vs_fpm, col_e, col_f, gs=120.0):
    """App. 3 Table E: final approach descent (landing phase, more than
    2 nm from the threshold); 1 s delay, 1.0 g pull to level, 100 ft kept."""
    terr = Synth(0.0)
    rwy = runway_at(4.9)
    log = fly(params, terr, rwy, gs, 600.0, -vs_fpm, 0.0, 120.0,
              recover=(1.0, 1.0, 0.0))
    w = log["first_warning"]
    first = log["first_caution"]
    phase = None if w is None else w["phase"]
    ok_e = w is not None and w["hat"] >= col_e and log["min_clear"] >= 100.0
    ok_f = first is not None and first["hat"] <= col_f
    return dict(warn_hat=None if w is None else round(w["hat"], 1),
                first_alert_hat=None if first is None else round(first["hat"], 1),
                warn_rwy_nm=None if w is None else round(4.9 - w["n"], 2),
                phase=phase, recovered_ft=round(log["min_clear"], 1),
                ok=ok_e and ok_f and phase == "landing",
                margin_e=None if w is None else round(w["hat"] - col_e, 1),
                margin_f=None if first is None else round(col_f - first["hat"], 1),
                margin_recovery=round(log["min_clear"] - 100.0, 1))


def level_cell(params, gs, cell_h, alt, must, runways=None, cell_n=(10.0, 12.0),
               base=None, vs_bias=0.0):
    """Level run toward a cell ``cell_h`` high.  ``must``: True = must alert
    before the cell, False = must not alert at all, None = may."""
    if base is None:
        base = alt - 700.0
    terr = Synth(base, [(cell_n[0], cell_n[1], 2.0, cell_h)])
    v_nm = gs / 3600.0
    n0 = cell_n[0] - v_nm * 90.0              # 90 s out
    t_end = 90.0 + (cell_n[1] - cell_n[0]) / v_nm + 20.0
    log = fly(params, terr, runways, gs, alt, 0.0, n0, t_end, vs_bias=vs_bias)
    first = log["first_caution"]
    before = None if first is None else round((cell_n[0] - first["n"]) / v_nm, 1)
    alerted_before = first is not None and first["n"] < cell_n[0]
    w = log["first_warning"]
    out = dict(first_alert_s_before_cell=before,
               first_warning_s_before_cell=None if w is None else round((cell_n[0] - w["n"]) / v_nm, 1),
               level_seen=max(log["levels"]), phase=None if first is None else first["phase"])
    if must is True:
        out["ok"] = alerted_before
    elif must is False:
        out["ok"] = first is None
    else:
        out["ok"] = True
    return out


def table_b(params, gs, alt, must, vs_bias=0.0):
    """App. 3 Table B: level cruise over a 5,000 ft cell.  ``vs_bias``: the
    vertical speed the engine reads while the height holds."""
    return level_cell(params, gs, 5000.0, alt, must, vs_bias=vs_bias)


def table_f(params, gs, alt, must):
    """App. 2 Table F: level at the MDA over a 400 ft cell 2 nm from a sea
    level runway (landing phase)."""
    cell = (20.0 - 2.5, 20.0 - 2.0)          # 2.0-2.5 nm before the threshold
    rwy = runway_at(20.0)
    return level_cell(params, gs, 400.0, alt, must, runways=rwy, cell_n=cell, base=0.0)


def table_g(params, gs, cell_h, rwy_nm, alt, err, recover_on):
    """App. 2 Table G as App. 3 para. 2.0 changes it: level toward a cell,
    1 s delay, 1.0 g pull to a 6 degree climb, positive clearance of the
    cell.  ``err``: the height the engine reads minus the true height."""
    cell = (30.0, 30.5)
    rwy = runway_at(cell[0] + rwy_nm)
    true_alt = alt - err
    terr = Synth(true_alt - 700.0, [(cell[0], cell[1], 2.0, cell_h)])
    v_nm = gs / 3600.0
    n0 = cell[0] - v_nm * 120.0
    log = fly(params, terr, rwy, gs, true_alt, 0.0, n0, 120.0 + 0.5 / v_nm + 5.0,
              err=err, recover=(1.0, 1.0, 6.0), recover_on=recover_on, cell=cell)
    trig = log["trigger"]
    clear = log["min_clear_cell"]
    return dict(alert_s_before_cell=None if trig is None else round((cell[0] - trig["n"]) / v_nm, 1),
                phase=None if trig is None else trig["phase"],
                cell_clearance_ft=None if clear == math.inf else round(clear, 1),
                ok=trig is not None and clear > 0.0,
                margin=None if clear == math.inf else round(clear, 1))


def nuisance(params, vs_fpm, level_hat, landing, gs):
    """App. 3 paras. 4.2 (2,000 fpm, level at 500 ft) and 4.3 (1,000 fpm on a
    final approach segment, level at 250 ft): the level-off is led by 10 %
    of the vertical speed and flown at a constant deceleration; no caution or
    warning."""
    lead = 0.1 * vs_fpm
    v0 = vs_fpm / 60.0
    decel = v0 * v0 / (2.0 * lead)

    def profile(t, hat, vs):
        if hat > level_hat + lead:
            return -vs_fpm
        rem = max(0.0, hat - level_hat)
        return -60.0 * math.sqrt(2.0 * decel * rem)

    terr = Synth(0.0)
    if landing:
        h0 = level_hat + 600.0
        # level-off about 2.5 nm out; fly level to 1.0 nm (the MAP)
        t_desc = (h0 - level_hat) / v0
        n_lo = gs / 3600.0 * t_desc
        rwy = runway_at(n_lo + 2.5)
        t_end = t_desc + 1.5 / (gs / 3600.0)
    else:
        h0 = level_hat + 2000.0
        rwy = None
        t_end = (h0 - level_hat) / v0 + 60.0
    log = fly(params, terr, rwy, gs, h0, -vs_fpm, 0.0, t_end, profile=profile)
    first = log["first_caution"]
    return dict(first_alert_hat=None if first is None else round(first["hat"], 1),
                ok=first is None,
                margin=round(log["min_margin"], 1))


def turning(params, rate_dps, where, gs=120.0, ahead_s=30.0):
    """Not a TSO table: TSO-C151c App. 1 para. 3.1.3 asks for FLTA alerts in
    turning flight, with no test.  A level turn at ``rate_dps`` from north,
    1,000 ft above the ground; a 0.3 nm box 50 ft above the aircraft at
    ``ahead_s`` along the turn ("arc") or straight ahead ("straight").
    Returns whether a caution came before the box."""
    v = gs / 3600.0
    w = math.radians(rate_dps)
    pre = 3.0                                   # seconds of turn before the box is placed
    r0 = v / w

    def arc_point(t):
        th = w * t
        return r0 * (1.0 - math.cos(th)), r0 * math.sin(th)

    e0, n0 = arc_point(pre)
    trk0 = rate_dps * pre
    if where == "arc":
        e, n = arc_point(pre + ahead_s)
    else:
        e = e0 + v * ahead_s * math.sin(math.radians(trk0))
        n = n0 + v * ahead_s * math.cos(math.radians(trk0))
    h = 2000.0
    terr = Synth(1000.0, boxes=[(n - 0.15, n + 0.15, e - 0.15, e + 0.15, h + 50.0)])
    eng = Engine(terr, None, params)
    eng.airborne = True
    c = math.cos(math.radians(LAT0))
    first = None
    for k in range(int((pre + ahead_s) / DT) + 1):
        t = k * DT
        ee, nn = arc_point(t)
        r = eng.update(t, LAT0 + nn / 60.0, LON0 + ee / (60.0 * c), (rate_dps * t) % 360.0, gs, 0.0, h)
        if t >= pre and r.level and first is None:
            first = round(t - pre, 2)
    return dict(first_alert_s=first, alerted=first is not None)


# --------------------------------------------------------------------------


def lines(params, g_reading="warning"):
    out = []
    for vs, e, f in ((500, 226, 550), (1000, 254, 600), (2000, 317, 800)):
        for gs in (100.0, 150.0, 200.0):
            r = table_a(params, vs, e, f, gs)
            out.append(("A", "%d fpm, %d kt" % (vs, gs), r))
    for gs in (100.0, 150.0, 200.0):
        for alt in (5340.0, 5290.0):
            out.append(("B", "%d kt %d ft no alert" % (gs, alt), table_b(params, gs, alt, False)))
        for alt in (5240.0, 5190.0):
            out.append(("B", "%d kt %d ft must alert" % (gs, alt), table_b(params, gs, alt, True)))
    for vs, e, f in ((500, 109, 300), (750, 114, 325), (1000, 121, 350)):
        for gs in (90.0, 120.0, 150.0):
            out.append(("E", "%d fpm, %d kt" % (vs, gs), table_e(params, vs, e, f, gs)))
    for gs, alt, must in ((120, 650, False), (140, 650, False), (160, 650, False),
                          (120, 600, None), (140, 600, None), (160, 600, None),
                          (100, 550, True), (120, 550, True), (140, 550, True), (160, 550, True)):
        tag = {False: "no alert", None: "may alert", True: "must alert"}[must]
        out.append(("F", "%d kt %d ft %s" % (gs, alt, tag), table_f(params, float(gs), float(alt), must)))
    g_rows = ((200, 10000, 30, 9000), (250, 10000, 30, 9000),
              (150, 2000, 10, 1500), (200, 2000, 10, 1500), (250, 2000, 10, 1500),
              (100, 600, 5, 500), (120, 600, 5, 500), (140, 600, 5, 500),
              (100, 600, 4, 200), (120, 600, 4, 200), (140, 600, 4, 200), (160, 600, 4, 200),
              (160, 600, 5, 500))
    for err in (0.0, 200.0):
        for gs, ch, rn, alt in g_rows:
            lab = "%d kt, %d ft cell %d nm, %d ft%s" % (gs, ch, rn, alt, ", -200 ft error" if err else "")
            out.append(("G", lab, table_g(params, float(gs), float(ch), float(rn), float(alt), err, g_reading)))
    for gs in (100.0, 150.0, 200.0):
        out.append(("4.2", "2000 fpm to 500 ft, %d kt" % gs, nuisance(params, 2000.0, 500.0, False, gs)))
    for gs in (90.0, 120.0, 150.0):
        out.append(("4.3", "1000 fpm to 250 ft on final, %d kt" % gs, nuisance(params, 1000.0, 250.0, True, gs)))
    return out


def mesa(params, alt):
    """Safety and Compliance's probe 2 (AER-9566): a runway on a mesa, its
    threshold at 1,000 ft, the escarpment 0.4 nm short of it; level at
    ``alt`` toward the wall at 100 kt.  The warning must stand until the
    wall."""
    terr = Synth(0.0, [(19.6, 25.0, 2.0, 1000.0)])
    eng = Engine(terr, runway_at(20.0, elev=1000.0), params)
    eng.airborne = True
    v = 100.0 / 3600.0
    n, t, warned, dropped = 16.0, 0.0, None, None
    while n < 19.6:
        r = eng.update(t, LAT0 + n / 60.0, LON0, 0.0, 100.0, 0.0, alt)
        if r.level == WARNING and warned is None:
            warned = round((19.6 - n) / v, 1)
        if warned is not None and r.level < WARNING and dropped is None:
            dropped = round((19.6 - n) / v, 1)
        n += v * DT
        t += DT
    return dict(warning_s_before_wall=warned, dropped_s_before_wall=dropped,
                ok=warned is not None and dropped is None)


def helipad(params):
    """A helipad 0.3 nm beside the track, 2 nm short of a ridge the aircraft
    flies level into, read through ``Runways.from_pack``: it must not open a
    near-runway ring (R3)."""
    import sqlite3
    import tempfile

    d = tempfile.mkdtemp()
    db = os.path.join(d, "airports.sqlite")
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE airports (site_no TEXT, icao TEXT, lat REAL, lon REAL, elev_ft REAL);"
        "CREATE TABLE runways (site_no TEXT, rwy_id TEXT, surface TEXT);"
        "CREATE TABLE runway_ends (site_no TEXT, rwy_id TEXT, end_id TEXT, true_alignment_deg REAL,"
        " lat REAL, lon REAL, elev_ft REAL);")
    hl = LAT0 + 18.0 / 60.0
    ho = LON0 + 0.3 / (60.0 * math.cos(math.radians(LAT0)))
    con.execute("INSERT INTO airports VALUES ('1', 'HOSP', ?, ?, 0)", (hl, ho))
    con.execute("INSERT INTO runways VALUES ('1', 'H1', 'CONC')")
    con.execute("INSERT INTO runway_ends VALUES ('1', 'H1', 'H1', 0, ?, ?, 0)", (hl, ho))
    con.commit()
    con.close()
    rw = Runways.from_pack(db)
    r = level_cell(params, 100.0, 500.0, 300.0, True, runways=rw, cell_n=(20.0, 21.0), base=0.0)
    r["helipad_read_as_runway"] = len(rw.lat) > 0
    r["ok"] = r["ok"] and not r["helipad_read_as_runway"]
    return r


def extras(params):
    """Checks beside the tables: Table B flown at +/-200 fpm (the edge of
    App. 3 para. 1.3's level flight), and turning flight."""
    out = []
    for vs in (-200.0, 200.0):
        for alt, must in ((5340.0, False), (5290.0, False), (5240.0, True), (5190.0, True)):
            r = table_b(params, 150.0, alt, must, vs_bias=vs)
            out.append(("B+", "150 kt %d ft, VS reading %+d fpm, %s" % (alt, vs, "must alert" if must else "no alert"), r))
    for alt in (300.0, 700.0, 900.0):
        out.append(("R", "mesa runway at 1,000 ft, level at %d ft toward the escarpment" % alt, mesa(params, alt)))
    out.append(("R", "helipad 0.3 nm beside the track, ridge 2 nm on", helipad(params)))
    for mode in ("arc+straight", "arc"):
        p = replace(params, turn_paths=mode)
        for rate in (3.0, 6.0):
            for where in ("arc", "straight"):
                r = turning(p, rate, where)
                want = where == "arc" or mode == "arc+straight"
                r["ok"] = r["alerted"] == want
                r["expected"] = "alert" if want else "no alert"
                out.append(("T", "%s search, %g deg/s turn, box %s" % (mode, rate,
                                                                       "on the turn" if where == "arc" else "straight ahead"), r))
    return out


CHOSEN = Params()


def bisect(params, attr, test, lo, hi, want_low_pass, tol=0.05):
    """The value of ``attr`` where ``test`` flips.  ``want_low_pass``: the
    line passes below the bound (a maximum) rather than above (a minimum)."""
    def ok(x):
        return test(replace(params, **{attr: x}))
    if ok(lo) == ok(hi):
        return None
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        if ok(mid) == ok(lo):
            lo = mid
        else:
            hi = mid
    return round(hi if not want_low_pass else lo, 2)


def bounds(params, g_reading):
    """Per line, the bound it puts on each of the four time numbers."""
    rows = []
    # vertical warning: Tables A and E (minimum)
    for vs, e, f in ((500, 226, 550), (1000, 254, 600), (2000, 317, 800)):
        rows.append(("A %d fpm" % vs, "v_warning_s min",
                     bisect(params, "v_warning_s", lambda p: table_a(p, vs, e, f)["margin_e"] is not None
                            and table_a(p, vs, e, f)["margin_e"] >= 0 and table_a(p, vs, e, f)["margin_recovery"] >= 0,
                            0.0, 12.0, False)))
        rows.append(("A %d fpm" % vs, "v_caution_s max",
                     bisect(params, "v_caution_s", lambda p: (table_a(p, vs, e, f)["margin_f"] or -1) >= 0,
                            params.v_warning_s, 60.0, True)))
    for vs, e, f in ((500, 109, 300), (750, 114, 325), (1000, 121, 350)):
        rows.append(("E %d fpm" % vs, "v_warning_s min",
                     bisect(params, "v_warning_s", lambda p: (table_e(p, vs, e, f)["margin_e"] or -1) >= 0
                            and table_e(p, vs, e, f)["margin_recovery"] >= 0, 0.0, 12.0, False)))
        rows.append(("E %d fpm" % vs, "v_caution_s max",
                     bisect(params, "v_caution_s", lambda p: (table_e(p, vs, e, f)["margin_f"] or -1) >= 0,
                            params.v_warning_s, 60.0, True)))
    rows.append(("4.2", "v_caution_s max",
                 bisect(params, "v_caution_s", lambda p: nuisance(p, 2000.0, 500.0, False, 150.0)["ok"],
                        params.v_warning_s, 60.0, True)))
    rows.append(("4.3", "v_caution_s max",
                 bisect(params, "v_caution_s", lambda p: nuisance(p, 1000.0, 250.0, True, 120.0)["ok"],
                        params.v_warning_s, 60.0, True)))
    attr = "warning_s" if g_reading == "warning" else "caution_s"
    g_rows = ((200, 10000, 30, 9000), (250, 10000, 30, 9000), (150, 2000, 10, 1500),
              (250, 2000, 10, 1500), (100, 600, 5, 500), (140, 600, 5, 500),
              (100, 600, 4, 200), (160, 600, 4, 200))
    for err in (0.0, 200.0):
        for gs, ch, rn, alt in g_rows:
            def test(p, gs=gs, ch=ch, rn=rn, alt=alt, err=err):
                if attr == "warning_s" and p.warning_s > p.caution_s:
                    p = replace(p, caution_s=p.warning_s)
                return table_g(p, float(gs), float(ch), float(rn), float(alt), err, g_reading)["ok"]
            rows.append(("G %d kt %d/%d%s" % (gs, ch, alt, " -200" if err else ""), attr + " min",
                         bisect(params, attr, test, 1.0, 90.0, False)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bounds", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--g-reading", choices=("warning", "any"), default="warning",
                    help="Table G escape flown from the first warning (default) or the first alert")
    args = ap.parse_args()
    p = CHOSEN
    print("params:", json.dumps(asdict(p)))
    res = lines(p, args.g_reading)
    npass = sum(1 for _, _, r in res if r["ok"])
    for tab, lab, r in res:
        rr = {k: v for k, v in r.items() if k not in ("ok",)}
        print("%-4s %-44s %s  %s" % (tab, lab, "PASS" if r["ok"] else "FAIL", rr))
    print("%d of %d lines pass" % (npass, len(res)))
    ex = extras(p)
    for tab, lab, r in ex:
        print("%-4s %-44s %s  %s" % (tab, lab, "PASS" if r["ok"] else "FAIL", r))
    out = dict(params=asdict(p), g_reading=args.g_reading,
               lines=[dict(table=t, line=lab, **r) for t, lab, r in res],
               extras=[dict(table=t, line=lab, **r) for t, lab, r in ex])
    if args.bounds:
        b = bounds(p, args.g_reading)
        for line, what, val in b:
            print("bound %-26s %-18s %s" % (line, what, val))
        out["bounds"] = [dict(line=line, what=what, value=val) for line, what, val in b]
    if args.json:
        with open(args.json, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
