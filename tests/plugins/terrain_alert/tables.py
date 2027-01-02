# TERR4 (fix-gateway#885): the TSO-C151c Class C test tables, flown against
# the terrain alert engine.  The TAWS2 spike's tso_tables.py
# (doc/evidence/aer-9545-taws2), ported onto the engine the plugin runs and
# the shared readers' swept area.  Every line of App. 3's Tables A, B and
# E, App. 2's Table F (App. 3 para. 1.7) and Table G (100-250 kt, 1.0 g,
# App. 3 para. 2.0), and the nuisance cases of App. 3 paras. 4.2 and 4.3.
# TSO-C151c is superseded; DO-367 may differ in any line.
#
# Synthetic terrain, flown due north from 40 N 100 W at 4 Hz.  Only the
# feature under test can alert: other terrain lies well below the run.
# How each table is laid out is the spike record's reading (its section
# 11): C151c gives no cell size or surrounding terrain.
#
# ``vs_source`` says which vertical speed the engine reads: "exact" is the
# aircraft's own (the spike's runs); "talt" is the plugin's, the slope of
# the height samples over the last 2 s (engine.Slope), with the height
# sampled at ``talt_hz`` and ``noise`` added (see noisy()).
import math
from dataclasses import replace

import numpy as np

from fixgw.pack_readers import RunwayEndReader, TerrainSampler
from fixgw.plugins.terrain_alert.engine import CAUTION, NEAR_RUNWAY, WARNING, Engine, Params, Slope

LAT0, LON0 = 40.0, -100.0
G = 32.174
DT = 0.25
KT = 6076.115 / 3600.0            # ft/s per kt


class Synth(TerrainSampler):
    """Terrain as a function of distance north (nm) and east (nm) of the
    origin: a base height, blocks ``(n0, n1, half_width, height)`` astride
    the north-going track, and boxes ``(n0, n1, e0, e1, height)``.  The
    reader's own ``swept_max`` runs over it."""

    def __init__(self, base, blocks=(), boxes=()):
        super().__init__()
        self.base = base
        self.blocks = list(blocks)
        self.boxes = list(boxes)

    def refresh(self):
        pass

    def cell_max(self, lats, lons):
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

    __call__ = cell_max

    def at(self, n):
        return float(self.cell_max(np.array([LAT0 + n / 60.0]), np.array([LON0]))[0])


class Runways(RunwayEndReader):
    """A runway-end reader holding the ends it is given, as the pack reader
    would after a load."""

    def __init__(self, ends):
        super().__init__()
        self.lats = np.array([e[0] for e in ends], dtype=float)
        self.lons = np.array([e[1] for e in ends], dtype=float)
        self.elev_ft = np.array([e[2] for e in ends], dtype=float)
        self.align_deg = np.zeros(len(ends))
        self.far_elev_ft = np.array([e[3] if len(e) > 3 else np.nan for e in ends], dtype=float)
        self.labels = ["SYN %d" % k for k in range(len(ends))]
        self.ready, self.why = True, None

    def refresh(self):
        return False


def runway_at(n_nm, elev=0.0):
    return Runways([(LAT0 + n_nm / 60.0, LON0, elev)])


class Noise:
    """What the engine reads, from the aircraft's true state: the height
    sampled at ``talt_hz`` with white noise ``talt_ft`` (one sigma) and
    rounded to ``talt_step_ft``; the track with white noise ``track_deg``
    and rounded to ``track_step_deg``, sampled at ``track_hz``.  Seeded, so
    a run repeats."""

    def __init__(self, talt_hz=1.0, talt_ft=0.0, talt_step_ft=0.0, track_hz=4.0,
                 track_deg=0.0, track_step_deg=0.0, seed=1):
        self.talt_hz, self.talt_ft, self.talt_step_ft = talt_hz, talt_ft, talt_step_ft
        self.track_hz, self.track_deg, self.track_step_deg = track_hz, track_deg, track_step_deg
        self.rng = np.random.default_rng(seed)
        self.slope = Slope()
        self.next_h = 0.0
        self.next_trk = 0.0
        self.trk = None

    @staticmethod
    def _step(x, step):
        return round(x / step) * step if step else x

    def read(self, t, h, trk, gs=58.3):
        """(vertical speed fpm or None, track) the engine reads at ``t``."""
        if t >= self.next_h - 1e-9:
            self.next_h = t + 1.0 / self.talt_hz
            self.slope.add(t, self._step(h + self.rng.normal(0.0, self.talt_ft) if self.talt_ft else h,
                                         self.talt_step_ft))
        if self.trk is None or t >= self.next_trk - 1e-9:
            self.next_trk = t + 1.0 / self.track_hz
            sd = self.track_deg * 58.3 / max(gs, 30.0)
            noisy = trk + (self.rng.normal(0.0, sd) if sd else 0.0)
            self.trk = self._step(noisy, self.track_step_deg) % 360.0
        rate = self.slope.rate(t)
        return None if rate is None else 60.0 * rate, self.trk


def fly(params, terrain, runways, gs, h0, vs0, n0, t_end, err=0.0, profile=None,
        recover=None, recover_on="warning", cell=None, vs_bias=0.0, noise=None):
    """Fly north at ``gs`` from ``n0`` nm, true height ``h0`` and vertical
    speed ``vs0``; the engine reads height ``true + err``.

    ``profile(t, h, vs)`` returns the commanded vertical speed (a normal
    level-off); ``recover`` = (delay_s, pull_g, target_gamma_deg) flies the
    escape from the first ``recover_on`` alert ("warning" or "any").
    ``noise``: a :class:`Noise`, the engine then reading the plugin's
    vertical speed from the height samples.  Returns the log of the run."""
    eng = Engine(terrain, runways, params)
    eng.airborne = True
    v = gs * KT
    n, h, vs = n0, h0, vs0
    t = 0.0
    log = dict(first_caution=None, first_warning=None, trigger=None, min_clear=math.inf,
               min_clear_cell=math.inf, min_margin=math.inf, ticks=0, levels=[])
    gamma = math.asin(max(-1.0, min(1.0, vs / 60.0 / v)))
    pull_start = None
    while t <= t_end:
        vs_read, trk = vs + vs_bias, 0.0
        if noise is not None:
            vs_read, trk = noise.read(t, h + err, 0.0, gs)
        level = 0
        if vs_read is not None:
            r = eng.update(t, LAT0 + n / 60.0, LON0, trk, gs, vs_read, h + err)
            level = r.level
            if not r.why and not math.isnan(r.min_margin_ft):
                log["min_margin"] = min(log["min_margin"], r.min_margin_ft)
        log["ticks"] += 1
        log["levels"].append(level)
        terr = terrain.at(n)
        state = dict(t=t, n=n, h=h, hat=h - terr, vs=vs, phase=eng.phase)
        if level >= CAUTION and log["first_caution"] is None:
            log["first_caution"] = state
        if level >= WARNING and log["first_warning"] is None:
            log["first_warning"] = state
        trig = log["first_warning"] if recover_on == "warning" else log["first_caution"]
        if recover and trig is not None and log["trigger"] is None:
            log["trigger"] = trig
            pull_start = t + recover[0]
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


def chatter(levels, gap_s=5.0):
    """How many times a level, once it fell, came back within ``gap_s``
    (the spike's event gap): an alert that chatters."""
    n, drops = 0, []
    for k in range(1, len(levels)):
        t = k * DT
        if levels[k] < levels[k - 1]:
            drops.append((t, levels[k - 1]))
        elif levels[k] > levels[k - 1]:
            n += sum(1 for td, lv in drops if t - td <= gap_s and levels[k] >= lv)
            drops = [(td, lv) for td, lv in drops if t - td <= gap_s and levels[k] < lv]
    return n


def edge(params, gs, alt, vs_true, noise=None):
    """Table B's layout with the aircraft really climbing or descending at
    ``vs_true``, at the edge of level flight (R5), flown 90 s up to the
    cell's near edge: the approach, not the flight through terrain a
    descent reaches."""
    terr = Synth(alt - 700.0, [(10.0, 12.0, 2.0, 5000.0)])
    v_nm = gs / 3600.0
    return fly(params, terr, None, gs, alt, vs_true, 10.0 - v_nm * 90.0, 90.0, noise=noise)


# --------------------------------------------------------------------------
# Table lines.  Each returns a dict with ``ok`` and what was measured.


def table_a(params, vs_fpm, col_e, col_f, gs=150.0, noise=None):
    """App. 3 Table A: cruise descent at ``vs_fpm`` toward level terrain,
    no level-off; 3 s delay, 1.0 g pull to level, 200 ft kept."""
    log = fly(params, Synth(0.0), None, gs, 1500.0, -vs_fpm, 0.0, 200.0,
              recover=(3.0, 1.0, 0.0), noise=noise)
    w, first = log["first_warning"], log["first_caution"]
    ok_e = w is not None and w["hat"] >= col_e and log["min_clear"] >= 200.0
    ok_f = first is not None and first["hat"] <= col_f
    return dict(warn_hat=None if w is None else round(w["hat"], 1),
                first_alert_hat=None if first is None else round(first["hat"], 1),
                recovered_ft=round(log["min_clear"], 1), ok=ok_e and ok_f, log=log)


def table_e(params, vs_fpm, col_e, col_f, gs=120.0, noise=None):
    """App. 3 Table E: final approach descent (landing phase, more than
    2 nm from the threshold); 1 s delay, 1.0 g pull to level, 100 ft kept."""
    log = fly(params, Synth(0.0), runway_at(4.9), gs, 600.0, -vs_fpm, 0.0, 120.0,
              recover=(1.0, 1.0, 0.0), noise=noise)
    w, first = log["first_warning"], log["first_caution"]
    phase = None if w is None else w["phase"]
    ok_e = w is not None and w["hat"] >= col_e and log["min_clear"] >= 100.0
    ok_f = first is not None and first["hat"] <= col_f
    return dict(warn_hat=None if w is None else round(w["hat"], 1),
                first_alert_hat=None if first is None else round(first["hat"], 1),
                warn_rwy_nm=None if w is None else round(4.9 - w["n"], 2), phase=phase,
                recovered_ft=round(log["min_clear"], 1),
                ok=ok_e and ok_f and phase == "landing", log=log)


def level_cell(params, gs, cell_h, alt, must, runways=None, cell_n=(10.0, 12.0),
               base=None, vs_bias=0.0, noise=None):
    """Level run toward a cell ``cell_h`` high.  ``must``: True = must alert
    before the cell, False = must not alert at all, None = may."""
    if base is None:
        base = alt - 700.0
    terr = Synth(base, [(cell_n[0], cell_n[1], 2.0, cell_h)])
    v_nm = gs / 3600.0
    n0 = cell_n[0] - v_nm * 90.0              # 90 s out
    t_end = 90.0 + (cell_n[1] - cell_n[0]) / v_nm + 20.0
    log = fly(params, terr, runways, gs, alt, 0.0, n0, t_end, vs_bias=vs_bias, noise=noise)
    first, w = log["first_caution"], log["first_warning"]
    out = dict(first_alert_s_before_cell=None if first is None else round((cell_n[0] - first["n"]) / v_nm, 1),
               first_warning_s_before_cell=None if w is None else round((cell_n[0] - w["n"]) / v_nm, 1),
               phase=None if first is None else first["phase"], log=log)
    if must is True:
        out["ok"] = first is not None and first["n"] < cell_n[0]
    elif must is False:
        out["ok"] = first is None
    else:
        out["ok"] = True
    return out


def table_b(params, gs, alt, must, vs_bias=0.0, noise=None):
    """App. 3 Table B: level cruise over a 5,000 ft cell.  ``vs_bias``: the
    vertical speed the engine reads while the height holds."""
    return level_cell(params, gs, 5000.0, alt, must, vs_bias=vs_bias, noise=noise)


def table_f(params, gs, alt, must, noise=None):
    """App. 2 Table F: level at the MDA over a 400 ft cell 2 nm from a sea
    level runway (landing phase)."""
    return level_cell(params, gs, 400.0, alt, must, runways=runway_at(20.0),
                      cell_n=(20.0 - 2.5, 20.0 - 2.0), base=0.0, noise=noise)


def table_g(params, gs, cell_h, rwy_nm, alt, err, recover_on="warning", noise=None):
    """App. 2 Table G as App. 3 para. 2.0 changes it: level toward a cell,
    1 s delay, 1.0 g pull to a 6 degree climb, positive clearance of the
    cell.  ``err``: the height the engine reads minus the true height (the
    "-200 ft altitude error" read as the aircraft 200 ft lower than the
    engine believes, the hard direction)."""
    cell = (30.0, 30.5)
    true_alt = alt - err
    terr = Synth(true_alt - 700.0, [(cell[0], cell[1], 2.0, cell_h)])
    v_nm = gs / 3600.0
    n0 = cell[0] - v_nm * 120.0
    log = fly(params, terr, runway_at(cell[0] + rwy_nm), gs, true_alt, 0.0, n0,
              120.0 + 0.5 / v_nm + 5.0, err=err, recover=(1.0, 1.0, 6.0), recover_on=recover_on,
              cell=cell, noise=noise)
    trig, clear = log["trigger"], log["min_clear_cell"]
    return dict(alert_s_before_cell=None if trig is None else round((cell[0] - trig["n"]) / v_nm, 1),
                phase=None if trig is None else trig["phase"],
                cell_clearance_ft=None if clear == math.inf else round(clear, 1),
                ok=trig is not None and clear > 0.0, log=log)


def nuisance(params, vs_fpm, level_hat, landing, gs, noise=None):
    """App. 3 paras. 4.2 (2,000 fpm, level at 500 ft) and 4.3 (1,000 fpm on a
    final approach segment, level at 250 ft): the level-off is led by 10 %
    of the vertical speed and flown at a constant deceleration; no caution
    or warning."""
    lead = 0.1 * vs_fpm
    v0 = vs_fpm / 60.0
    decel = v0 * v0 / (2.0 * lead)

    def profile(t, hat, vs):
        if hat > level_hat + lead:
            return -vs_fpm
        return -60.0 * math.sqrt(2.0 * decel * max(0.0, hat - level_hat))

    if landing:
        h0 = level_hat + 600.0
        t_desc = (h0 - level_hat) / v0
        rwy = runway_at(gs / 3600.0 * t_desc + 2.5)   # level-off about 2.5 nm out
        t_end = t_desc + 1.5 / (gs / 3600.0)          # level to 1.0 nm (the MAP)
    else:
        h0 = level_hat + 2000.0
        rwy = None
        t_end = (h0 - level_hat) / v0 + 60.0
    log = fly(params, Synth(0.0), rwy, gs, h0, -vs_fpm, 0.0, t_end, profile=profile, noise=noise)
    first = log["first_caution"]
    return dict(first_alert_hat=None if first is None else round(first["hat"], 1),
                ok=first is None, margin=round(log["min_margin"], 1), log=log)


def turning(params, rate_dps, where, gs=120.0, ahead_s=30.0):
    """Not a TSO table: TSO-C151c App. 1 para. 3.1.3 asks for FLTA alerts in
    turning flight, with no test.  A level turn at ``rate_dps`` from north,
    1,000 ft above the ground; a 0.3 nm box 50 ft above the aircraft at
    ``ahead_s`` along the turn ("arc") or straight ahead ("straight").
    Returns whether a caution came before the box.  The turn is flown 8 s
    before the box counts (the spike's 3 s), so the turn-rate fit has
    filled its window and the 3 s hold has let go of anything the search saw
    while it filled."""
    v = gs / 3600.0
    w = math.radians(rate_dps)
    pre = 8.0                                   # seconds of turn before the box is placed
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


def mesa(params, alt, escape=False):
    """Safety and Compliance's probe 2 (AER-9566): a runway on a mesa, its
    threshold at 1,000 ft, the escarpment 0.4 nm short of it; level at
    ``alt`` toward the wall at 100 kt.  Flown into the wall, or with
    ``escape`` climbing at 1,500 fpm from the first warning.  Returns when
    the warning came, when (if ever) it dropped before the aircraft cleared
    the wall's top or reached it, and how many updates the ring silenced
    while the aircraft was more than the floor below the threshold."""
    terr = Synth(0.0, [(19.6, 25.0, 2.0, 1000.0)])
    eng = Engine(terr, runway_at(20.0, elev=1000.0), params)
    eng.airborne = True
    v = 100.0 / 3600.0
    n, t, h, vs = 16.0, 0.0, alt, 0.0
    warned = dropped = None
    ring_below = 0
    while n < 19.6 and h <= 1000.0:
        r = eng.update(t, LAT0 + n / 60.0, LON0, 0.0, 100.0, vs, h)
        if r.why == NEAR_RUNWAY and h < 1000.0 - 50.0:
            ring_below += 1
        if r.level == WARNING and warned is None:
            warned = round((19.6 - n) / v, 1)
            if escape:
                vs = 1500.0
        if warned is not None and r.level < WARNING and dropped is None:
            dropped = round((19.6 - n) / v, 1)
        n += v * DT
        h += vs / 60.0 * DT
        t += DT
    return dict(warning_s_before_wall=warned, dropped_s_before_wall=dropped,
                cleared=h > 1000.0, ring_below=ring_below,
                ok=warned is not None and dropped is None)


A_LINES = [(vs, e, f, gs) for vs, e, f in ((500, 226, 550), (1000, 254, 600), (2000, 317, 800))
           for gs in (100.0, 150.0, 200.0)]
B_LINES = [(gs, alt, must) for gs in (100.0, 150.0, 200.0)
           for alt, must in ((5340.0, False), (5290.0, False), (5240.0, True), (5190.0, True))]
E_LINES = [(vs, e, f, gs) for vs, e, f in ((500, 109, 300), (750, 114, 325), (1000, 121, 350))
           for gs in (90.0, 120.0, 150.0)]
F_LINES = [(120, 650, False), (140, 650, False), (160, 650, False),
           (120, 600, None), (140, 600, None), (160, 600, None),
           (100, 550, True), (120, 550, True), (140, 550, True), (160, 550, True)]
G_ROWS = [(200, 10000, 30, 9000), (250, 10000, 30, 9000),
          (150, 2000, 10, 1500), (200, 2000, 10, 1500), (250, 2000, 10, 1500),
          (100, 600, 5, 500), (120, 600, 5, 500), (140, 600, 5, 500),
          (100, 600, 4, 200), (120, 600, 4, 200), (140, 600, 4, 200), (160, 600, 4, 200),
          (160, 600, 5, 500)]
G_LINES = [row + (err,) for err in (0.0, 200.0) for row in G_ROWS]
N42_LINES = [100.0, 150.0, 200.0]
N43_LINES = [90.0, 120.0, 150.0]


def every_line(params=None, noise=None):
    """(table, label, result) for all 72 lines; ``noise()`` makes a fresh
    :class:`Noise` per line, or None for the exact vertical speed."""
    p = params or Params()
    mk = noise or (lambda: None)
    out = []
    for vs, e, f, gs in A_LINES:
        out.append(("A", "%d fpm, %d kt" % (vs, gs), table_a(p, vs, e, f, gs, noise=mk())))
    for gs, alt, must in B_LINES:
        out.append(("B", "%d kt %d ft %s" % (gs, alt, "must alert" if must else "no alert"),
                    table_b(p, gs, alt, must, noise=mk())))
    for vs, e, f, gs in E_LINES:
        out.append(("E", "%d fpm, %d kt" % (vs, gs), table_e(p, vs, e, f, gs, noise=mk())))
    for gs, alt, must in F_LINES:
        tag = {False: "no alert", None: "may alert", True: "must alert"}[must]
        out.append(("F", "%d kt %d ft %s" % (gs, alt, tag), table_f(p, float(gs), float(alt), must, noise=mk())))
    for gs, ch, rn, alt, err in G_LINES:
        lab = "%d kt, %d ft cell %d nm, %d ft%s" % (gs, ch, rn, alt, ", -200 ft error" if err else "")
        out.append(("G", lab, table_g(p, float(gs), float(ch), float(rn), float(alt), err, noise=mk())))
    for gs in N42_LINES:
        out.append(("4.2", "2000 fpm to 500 ft, %d kt" % gs, nuisance(p, 2000.0, 500.0, False, gs, noise=mk())))
    for gs in N43_LINES:
        out.append(("4.3", "1000 fpm to 250 ft on final, %d kt" % gs, nuisance(p, 1000.0, 250.0, True, gs, noise=mk())))
    return out


def with_params(**kw):
    return replace(Params(), **kw)


def ridge_beyond_field(params, gs=100.0, alt=500.0, ridge_ft=1000.0, escape_on=None):
    """Safety and Compliance R4's pinned case (AER-9566): level at ``alt``
    over a sea-level field, along its 5,000 ft runway, toward a ridge
    ``ridge_ft`` high 1.5 nm beyond the far threshold.  Inside 1 nm of
    either threshold the function is off (landing phase, D6), so the alert
    can come only once the aircraft leaves the ring.  ``escape_on`` "any" or
    "warning" flies Table G's escape (1 s, 1.0 g to a 6 degree climb) from
    that alert.  Returns when each level came, in seconds before the ridge,
    and the least clearance of the ridge."""
    near, far = 20.0, 20.0 + 5000.0 / 6076.115
    ridge = far + 1.5
    rwy = Runways([(LAT0 + near / 60.0, LON0, 0.0), (LAT0 + far / 60.0, LON0, 0.0)])
    terr = Synth(0.0, [(ridge, ridge + 1.0, 2.0, ridge_ft)])
    v_nm = gs / 3600.0
    n0 = near - 3.0
    log = fly(params, terr, rwy, gs, alt, 0.0, n0, (ridge + 0.2 - n0) / v_nm,
              recover=(1.0, 1.0, 6.0) if escape_on else None, recover_on=escape_on or "warning",
              cell=(ridge, ridge + 1.0))
    c, w = log["first_caution"], log["first_warning"]
    return dict(caution_s_before_ridge=None if c is None else round((ridge - c["n"]) / v_nm, 1),
                warning_s_before_ridge=None if w is None else round((ridge - w["n"]) / v_nm, 1),
                caution_nm_past_far_end=None if c is None else round(c["n"] - far, 2),
                ridge_clearance_ft=None if log["min_clear_cell"] == math.inf else round(log["min_clear_cell"], 1),
                log=log)


def pattern_height_pass(params, noise=None, alt=1000.0, gs=90.0):
    """Safety and Compliance C1's unit case (fix-gateway#926): level at
    ``alt`` above a sea-level field (the TSO's 1,000 ft terminal height,
    pattern height), along its runway toward a 2,000 ft wall 2 nm past the
    far end, the height read with the noise's height noise too.  Returns the phases seen, how many times the phase changed,
    the warning events and the chatter."""
    near, far = 20.0, 20.0 + 5000.0 / 6076.115
    rwy = Runways([(LAT0 + near / 60.0, LON0, 0.0), (LAT0 + far / 60.0, LON0, 0.0)])
    terr = Synth(0.0, [(far + 2.0, far + 4.0, 2.0, 2000.0)])
    eng = Engine(terr, rwy, params)
    eng.airborne = True
    v_nm = gs / 3600.0
    n, t, phases, levels = near - 4.0, 0.0, [], []
    while n < far + 2.0:
        vs, trk = 0.0, 0.0
        if noise is not None:
            vs, trk = noise.read(t, alt, 0.0, gs)
        if vs is not None:
            r = eng.update(t, LAT0 + n / 60.0, LON0, trk, gs, vs,
                           alt + (noise.rng.normal(0.0, noise.talt_ft) if noise else 0.0))
            phases.append(r.phase)
            levels.append(r.level)
        n += v_nm * DT
        t += DT
    flips = sum(1 for a, b in zip(phases, phases[1:]) if a != b)
    events = sum(1 for a, b in zip([0] + levels, levels) if b == WARNING and a < WARNING)
    return dict(phases=sorted(set(phases)), phase_changes=flips, warning_onsets=events,
                chatter=chatter(levels), warned=WARNING in levels)


def sloped_landing(params, slope_ft, gs=70.0):
    """Safety and Compliance C1a's case (fix-gateway#926): a 3 degree glide
    at ``gs`` to the low threshold (0 ft) of a 5,000 ft runway rising
    ``slope_ft`` to its far end, the runway surface as terrain in 20 steps,
    then the rollout, slowing to 15 kt, along the surface.  Returns the
    highest level raised and how many ticks it stood."""
    near, length = 20.0, 5000.0 / 6076.115
    far = near + length
    rwy = Runways([(LAT0 + near / 60.0, LON0, 0.0, slope_ft),
                   (LAT0 + far / 60.0, LON0, slope_ft, 0.0)])
    steps = [(near + k * length / 20.0, near + (k + 1) * length / 20.0, 0.2,
              slope_ft * (k + 1) / 20.0) for k in range(20)]
    terr = Synth(0.0, steps)
    eng = Engine(terr, rwy, params)
    eng.airborne = True
    tan3 = math.tan(math.radians(3.0))
    n, t, v = near - 3.0, 0.0, gs
    top, ticks = 0, 0
    while n < far and v > 15.0:
        if n < near:
            h = (near - n) * 6076.115 * tan3
            vs = -v * KT * 60.0 * tan3
        else:
            h = terr.at(n)
            vs = v * KT * 60.0 * slope_ft / 5000.0
        r = eng.update(t, LAT0 + n / 60.0, LON0, 0.0, v, vs, h)
        top = max(top, r.level)
        ticks += r.level > 0
        n += v / 3600.0 * DT
        if n >= near:
            v -= 2.0 * DT                       # about 2 kt/s on the rollout
        t += DT
    return dict(level=top, ticks=ticks)
