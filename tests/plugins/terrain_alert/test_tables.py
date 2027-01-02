# TERR4 (fix-gateway#885): every TSO-C151c Class C table line of the TAWS2
# record's section 3 (doc/terrain_alert_spike.md), and its extras, flown
# against the engine the plugin runs.  tables.py flies them; the record's
# results/tables.json holds what the spike measured, and the exact runs
# here must measure the same.  TSO-C151c is superseded: "pass" means the
# superseded public line as the record models it.
#
# Safety and Compliance's conditions (AER-9566) tested here: R2 (the mesa),
# R4 (the pinned ridge beyond a field), R5 (the vertical speed is TALT's
# rate; noise on it and on the track; no chatter at the 200 fpm edge).
# R3 (helipads) is test_plugin.py's, through the runway-end reader.
import json
from pathlib import Path

import pytest

from tests.plugins.terrain_alert import tables as T

RECORD = Path("doc/evidence/aer-9545-taws2/results/tables.json")
SPIKE = {(r["table"], r["line"]): r for r in json.loads(RECORD.read_text())["lines"]}
SPIKE_EXTRAS = {r["line"]: r for r in json.loads(RECORD.read_text())["extras"]}

#: The height and track noise of the real sources, one sigma, white, at the
#: slowest rate any TALT source sends (1 Hz: the GNX 375's GGA).  A u-blox
#: receiver (gpsd, and the module inside Stratux) states velocity accuracy
#: 0.05 m/s and heading accuracy 0.3 deg, both 50 %, at 30 m/s (u-blox
#: NEO-M8 data sheet, UBX-15031086).  It states no vertical figure; taken
#: here as 1.5 times the horizontal, one sigma 0.08 m/s (about 16 fpm).
#: The heading's one sigma is 0.45 deg at 30 m/s, less at higher speed
#: (tables.Noise scales it).  No bench had a live receiver to measure
#: instead.  TALT's slope over three
#: samples a second apart has 0.71 times its height noise per second, so
#: 0.47 ft of height noise is 20 fpm of rate noise.  Run at that level and
#: at three times it.
REAL = dict(talt_hz=1.0, talt_ft=0.47, track_hz=1.0, track_deg=0.45)
TRIPLE = dict(talt_hz=1.0, talt_ft=1.41, track_hz=1.0, track_deg=1.35)


def lines():
    out = []
    for vs, e, f, gs in T.A_LINES:
        out.append(("A", "%d fpm, %d kt" % (vs, gs), lambda p, n, a=(vs, e, f, gs): T.table_a(p, *a, noise=n)))
    for gs, alt, must in T.B_LINES:
        out.append(("B", "%d kt %d ft %s" % (gs, alt, "must alert" if must else "no alert"),
                    lambda p, n, a=(gs, alt, must): T.table_b(p, *a, noise=n)))
    for vs, e, f, gs in T.E_LINES:
        out.append(("E", "%d fpm, %d kt" % (vs, gs), lambda p, n, a=(vs, e, f, gs): T.table_e(p, *a, noise=n)))
    for gs, alt, must in T.F_LINES:
        tag = {False: "no alert", None: "may alert", True: "must alert"}[must]
        out.append(("F", "%d kt %d ft %s" % (gs, alt, tag),
                    lambda p, n, a=(float(gs), float(alt), must): T.table_f(p, *a, noise=n)))
    for gs, ch, rn, alt, err in T.G_LINES:
        lab = "%d kt, %d ft cell %d nm, %d ft%s" % (gs, ch, rn, alt, ", -200 ft error" if err else "")
        out.append(("G", lab, lambda p, n, a=(float(gs), float(ch), float(rn), float(alt), err):
                    T.table_g(p, *a, noise=n)))
    for gs in T.N42_LINES:
        out.append(("4.2", "2000 fpm to 500 ft, %d kt" % gs,
                    lambda p, n, gs=gs: T.nuisance(p, 2000.0, 500.0, False, gs, noise=n)))
    for gs in T.N43_LINES:
        out.append(("4.3", "1000 fpm to 250 ft on final, %d kt" % gs,
                    lambda p, n, gs=gs: T.nuisance(p, 1000.0, 250.0, True, gs, noise=n)))
    return out


LINES = lines()
MEASURED = ("warn_hat", "first_alert_hat", "recovered_ft", "warn_rwy_nm", "phase",
            "first_alert_s_before_cell", "first_warning_s_before_cell",
            "alert_s_before_cell", "cell_clearance_ft", "margin")


def test_there_are_72_lines_as_the_record_has():
    assert len(LINES) == 72
    assert [(t, lab) for t, lab, _ in LINES] == list(SPIKE)


@pytest.mark.parametrize("table,label,run", LINES, ids=["%s %s" % (t, lab) for t, lab, _ in LINES])
def test_each_class_c_table_line_passes_as_the_record_measured(table, label, run):
    # The exact vertical speed, as the record flew it: the line passes and
    # every number it measured is the record's.
    r = run(T.Params(), None)
    assert r["ok"], r
    rec = SPIKE[(table, label)]
    assert rec["ok"]
    for key in MEASURED:
        if key in r and key in rec:
            assert r[key] == pytest.approx(rec[key], abs=0.11), key


@pytest.mark.parametrize("hz", [1.0, 5.0])
def test_every_line_passes_on_talts_rate(hz):
    # R5: the plugin's vertical speed is TALT's slope over 2 s, not VS.
    # TALT sampled at 1 Hz (GGA) and 5 Hz (gpsd, mavlink), no noise.
    res = T.every_line(noise=lambda: T.Noise(talt_hz=hz, track_hz=hz))
    failed = [(t, lab) for t, lab, r in res if not r["ok"]]
    assert not failed
    assert sum(T.chatter(r["log"]["levels"]) for _, _, r in res) == 0


def noisy_lines(cfg):
    seeds = iter(range(1, 1000))
    res = T.every_line(noise=lambda: T.Noise(seed=next(seeds), **cfg))
    failed = [(t, lab) for t, lab, r in res if not r["ok"]]
    return res, failed


def test_every_line_passes_with_noise_on_vertical_speed_and_track():
    # R5: height and track noise at the real sources' level.  One seed per
    # line; every line passes and no alert chatters (a level lost and
    # regained within 5 s).
    res, failed = noisy_lines(REAL)
    assert not failed
    assert sum(T.chatter(r["log"]["levels"]) for _, _, r in res) == 0


def test_at_three_times_the_noise_only_the_final_approach_level_off_can_alert():
    # R5, bounded: at three times the real noise, every must-alert line
    # still alerts in time and every escape clears; what fails is the
    # nuisance side, App. 3 para. 4.3 (1,000 fpm levelled at 250 ft on
    # final, 45.8 ft inside the caution), where 60 fpm of rate noise carried
    # 12 s can reach the clearance.  Seeded: one such line here.
    res, failed = noisy_lines(TRIPLE)
    assert failed and all(t == "4.3" for t, _ in failed)
    assert len(failed) == 1
    assert sum(T.chatter(r["log"]["levels"]) for _, _, r in res) == 0


EDGE = [(vs, alt) for vs in (-250.0, -220.0, -200.0, -180.0, -150.0, 150.0, 200.0, 250.0)
        for alt in (5340.0, 5290.0, 5240.0, 5190.0)]


def edge_chatter(params, cfg, seeds=(1, 2, 3)):
    n = 0
    for vs, alt in EDGE:
        for seed in seeds:
            log = T.edge(params, 150.0, alt, vs, T.Noise(seed=seed, **cfg))
            n += T.chatter(log["levels"])
    return n


@pytest.mark.parametrize("level", ["real", "triple"])
def test_no_chatter_at_the_200_fpm_edge(level):
    # R5: Table B's layout with the aircraft really climbing or descending
    # at 150 to 250 fpm up to the cell, 96 runs: no alert is lost and
    # regained within 5 s.
    cfg = REAL if level == "real" else TRIPLE
    assert edge_chatter(T.Params(), cfg) == 0


def test_without_the_3_s_hold_the_table_lines_chatter():
    # The hold is what bounds the chatter: without it, the same lines at
    # the real noise lose and regain a level 8 times, in Table E's escapes
    # (3 times with the exact vertical speed: the warning flickers as the
    # pull-up levels the projected path onto the clearance).
    p = T.with_params(alert_hold_s=0.0)
    seeds = iter(range(1, 1000))
    res = T.every_line(p, noise=lambda: T.Noise(seed=next(seeds), **REAL))
    assert sum(T.chatter(r["log"]["levels"]) for _, _, r in res) == 8
    assert sum(T.chatter(r["log"]["levels"]) for _, _, r in T.every_line(p)) == 3


# --- the record's extras -------------------------------------------------------
@pytest.mark.parametrize("vs", [-200.0, 200.0])
@pytest.mark.parametrize("alt,must", [(5340.0, False), (5290.0, False), (5240.0, True), (5190.0, True)])
def test_table_b_with_vs_reading_the_edge_of_level_while_the_height_holds(vs, alt, must):
    # App. 3 para. 1.3: within 200 fpm is level flight, projected level.
    r = T.table_b(T.Params(), 150.0, alt, must, vs_bias=vs)
    assert r["ok"]
    rec = SPIKE_EXTRAS["150 kt %d ft, VS reading %+d fpm, %s" % (alt, vs, "must alert" if must else "no alert")]
    assert r["first_alert_s_before_cell"] == rec["first_alert_s_before_cell"]


@pytest.mark.parametrize("alt", [300.0, 700.0, 900.0])
def test_mesa_runway_the_warning_stands_to_the_wall(alt):
    # R2: a runway on a mesa at 1,000 ft, its escarpment 0.4 nm short;
    # level below the threshold toward the wall.  Inside 1 nm of the
    # threshold in the landing phase, but more than 50 ft below it: no
    # inhibit, and the warning never drops before impact.
    r = T.mesa(T.Params(), alt)
    assert r["ok"] and r["dropped_s_before_wall"] is None
    assert r["warning_s_before_wall"] == pytest.approx(39.6, abs=0.3)


@pytest.mark.parametrize("alt", [300.0, 700.0, 900.0])
def test_mesa_runway_the_warning_stands_until_the_escape_clears(alt):
    # R2: the same, climbing at 1,500 fpm from the warning.  The escape
    # clears the wall, and the warning ends only when the climb it projects
    # clears it: never because the ring silenced it, while the aircraft was
    # more than 50 ft below the threshold.
    r = T.mesa(T.Params(), alt, escape=True)
    assert r["cleared"] and r["ring_below"] == 0
    assert r["warning_s_before_wall"] == pytest.approx(39.6, abs=0.3)


def test_mesa_without_the_floor_would_drop_the_warning():
    # The floor is what keeps it: with the inhibit allowed at any height,
    # the warning drops inside the ring.
    r = T.mesa(T.with_params(inhibit_floor_ft=1e6), 700.0)
    assert r["dropped_s_before_wall"] is not None and r["ring_below"] > 0


@pytest.mark.parametrize("mode,rate,where,want", [
    ("arc+straight", 3.0, "arc", True), ("arc+straight", 3.0, "straight", True),
    ("arc+straight", 6.0, "arc", True), ("arc+straight", 6.0, "straight", True),
    ("arc", 3.0, "arc", True), ("arc", 3.0, "straight", False),
    ("arc", 6.0, "arc", True), ("arc", 6.0, "straight", False)])
def test_turning_flight_both_paths_are_searched(mode, rate, where, want):
    # App. 1 para. 3.1.3 asks for turning flight and gives no test: a 0.3 nm
    # box 50 ft above the aircraft 30 s ahead on the turn or straight ahead.
    # The shipped search (arc+straight) alerts for both; arc alone misses
    # a roll-out.
    r = T.turning(T.with_params(turn_paths=mode), rate, where)
    assert r["alerted"] == want


@pytest.mark.parametrize("gs,warn_s", [(90.0, 19.9), (120.0, 14.9)])
def test_r4_pinned_over_a_field_at_500_ft_toward_a_ridge_beyond(gs, warn_s):
    # R4's pinned case, whatever its result: level at 500 ft along a
    # sea-level field's 5,000 ft runway toward a 1,000 ft ridge 1.5 nm past
    # its far end.  The ring (1 nm of either threshold, landing) holds the
    # alert until 1.0 nm past the far end: the caution and the warning come
    # together, 19.9 s before the ridge at 90 kt and 14.9 s at 120 kt, and
    # Table G's escape (a 6 degree climb) does not clear it; a turn must.
    # Without the ring, the caution comes 60 s out, the warning 40 s, and
    # the same escape from the warning clears by 109 ft at 90 kt.
    base = T.ridge_beyond_field(T.Params(), gs=gs)
    assert base["caution_s_before_ridge"] == base["warning_s_before_ridge"] == warn_s
    assert base["caution_nm_past_far_end"] == pytest.approx(1.0, abs=0.02)
    esc = T.ridge_beyond_field(T.Params(), gs=gs, escape_on="warning")
    assert esc["ridge_clearance_ft"] < -150.0
    ring_off = T.with_params(inhibit_nm=0.0)
    assert T.ridge_beyond_field(ring_off, gs=gs)["warning_s_before_ridge"] == pytest.approx(39.5, abs=0.3)
    assert T.ridge_beyond_field(ring_off, gs=gs, escape_on="warning")["ridge_clearance_ft"] > 100.0


@pytest.mark.parametrize("seed", [None, 1, 2, 3])
def test_c1_a_pass_at_pattern_height_never_flips_phase_or_strobes(seed):
    # C1 (Safety and Compliance, fix-gateway#926): level at exactly 1,000
    # ft above the field, the terminal height, along the runway toward a
    # wall past the far end, the height read with the real noise.  Once the
    # height dips under 1,000 ft the phase is landing or takeoff until it
    # is above 1,100 ft, so it changes only at the first dip and at the
    # threshold passes: one warning, raised once, with no chatter.  Before
    # the fix the phase flipped each tick and the ring cut the warning on
    # and off at 4 Hz.
    noise = None if seed is None else T.Noise(seed=seed, **REAL)
    r = T.pattern_height_pass(T.Params(), noise)
    assert r["phase_changes"] <= 4
    assert r["warned"] and r["warning_onsets"] == 1 and r["chatter"] == 0


def test_c1_without_the_band_the_pass_strobes():
    # The band is what fixes it: with none, the same noisy pass flips
    # phase hundreds of times and strobes the warning.
    r = T.pattern_height_pass(T.with_params(terminal_hyst_ft=0.0), T.Noise(seed=1, **REAL))
    assert r["phase_changes"] > 100 and r["chatter"] > 10


def test_c1_a_descent_below_900_ft_enters_the_landing_phase():
    r = T.pattern_height_pass(T.Params(), alt=850.0)
    assert "landing" in r["phases"]


@pytest.mark.parametrize("slope_ft", [30.0, 54.0, 60.0, 100.0])
def test_c1a_landing_at_the_low_end_of_a_sloped_runway_raises_nothing(slope_ft):
    # C1a (Safety and Compliance, fix-gateway#926): the phase takes the
    # height against the runway's higher end, but the ring's 50 ft floor
    # and the on-ground test take it against the nearest end's threshold.
    # Against the higher end, a correct 3 degree landing at the low end of
    # a runway sloped more than 50 ft (3U2 slopes 54) dropped the ring in
    # the flare and warned.
    r = T.sloped_landing(T.Params(), slope_ft)
    assert r["level"] == 0, r


# --- the bounds the record found are load-bearing ----------------------------------
def test_a_warning_look_ahead_under_its_bound_fails_table_g():
    # Table G with its -200 ft error needs at least 35.6 s (record section 2).
    p = T.with_params(warning_s=35.0)
    assert not T.table_g(p, 200.0, 10000.0, 30.0, 9000.0, 200.0)["ok"]
    assert T.table_g(T.Params(), 200.0, 10000.0, 30.0, 9000.0, 200.0)["ok"]


def test_a_warning_descent_under_its_bound_fails_table_a():
    # Table A at 2,000 fpm needs the descent carried at least 3.8 s.
    assert not T.table_a(T.with_params(v_warning_s=3.5), 2000, 317, 800, 150.0)["ok"]


def test_a_caution_descent_over_its_bound_fails_the_level_off():
    # App. 3 para. 4.2's level-off allows at most 14.75 s of descent carried.
    assert not T.nuisance(T.with_params(v_caution_s=15.5), 2000.0, 500.0, False, 150.0)["ok"]
