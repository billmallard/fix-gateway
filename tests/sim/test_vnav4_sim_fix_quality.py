"""VNAV4 (fix-gateway#277) in the synthetic tier: the generator reports its
fix as a WAAS receiver would, so the real ``flightplan`` plugin offers LPV on
KSSF RNAV (GPS) RWY 28 with nothing laid over the stream and no sim case in
the engine.

The flight is QA1's KSSF R28 profile (qa1-missed-coded-turn-kssf-r28.yaml),
through plugin_replay, with the pack holding the runway's real FAS block.
A ``gps_degraded_s`` event raises the VPL to 200 ft (61 m), over the
block's VAL and over LNAV/VNAV's 50 m:

- after activation (20 s into the final segment, BEFOR to LANDD): the level
  stays LPV and the vertical flag rises, cause 4, VPL over VAL (Bill's
  hold-and-flag ruling of 2026-12-15; AIM 1-1-18.d.2);
- before activation (from the start of GEARE to BEFOR for 600 s, past the
  missed approach): LPV and LNAV/VNAV are not offered, and the best level
  left, the advisory LNAV+V, is offered and held.

A degraded HPL (200 ft, over LPV's 40 m HAL) before activation is offered
LNAV/VNAV: LP and LPV need the FAS block's HAL, and the coded path's levels
the 0.3 nm LNAV HAL, which 200 ft still passes, with the VPL inside 50 m.
"""

import dataclasses
from pathlib import Path

import pytest

from fixgw.plugins.flightplan.engine import APR_ACTIVE, APR_ARMED
from fixgw.sim import fix_quality, generator, geoid
from fixgw.sim.profile import Event, load_profile

from ..plugins.flightplan import kssf_fas as kf
from . import plugin_replay

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "src/fixgw/sim/profiles/qa1-missed-coded-turn-kssf-r28.yaml"
BAD_FT = 200.0


def _fly(tmp_path, *events):
    profile = load_profile(str(PROFILE))
    profile = dataclasses.replace(profile, events=list(events) + profile.events)
    run = generator.generate(profile)
    pack = kf.write_pack(tmp_path / "procedures.sqlite")
    config = {"procedures_pack": pack, "integrity_key": "GPS_PROTECTION_HORIZ",
              "stand_in_key": "GPS_ACCURACY_HORIZ"}
    # The demo writes TALT beside ALT from the same number (TALTSRC1), and
    # compute's position select copies it; the replay has no compute.
    rows = [(t, dict(row, TALT=row["ALT"]) if "ALT" in row else row) for t, row in run.rows]
    return run, plugin_replay.replay(rows, config=config)


def _levels(rows, apr):
    return {r["FPLAPRLVL"] for _t, r in rows if r["FPLAPR"] == apr}


def test_the_generator_reports_a_waas_fix(tmp_path):
    run = generator.generate(load_profile(str(PROFILE)))
    for _t, row in run.rows:
        assert row["GPS_FIX_TYPE"] == 3
        assert row["GPS_PROTECTION_HORIZ"] == pytest.approx(fix_quality.HPL_FT, abs=0.01)
        assert row["GPS_PROTECTION_VERT"] == pytest.approx(fix_quality.VPL_FT, abs=0.01)
        want = row["ALT"] + geoid.separation_m(row["LAT"], row["LONG"]) / 0.3048
        assert row["GPS_ELLIPSOID_ALT"] == pytest.approx(want, abs=0.01)
    # Inside the tightest alert limits an approach publishes (AIM 1-1-18.d.1):
    # LPV's 40 m lateral, and 35 m vertical with minima below 250 ft.
    assert fix_quality.HPL_FT * 0.3048 < 40.0 and fix_quality.VPL_FT * 0.3048 < 35.0


def test_a_perfect_fix_is_offered_lpv_and_holds_it_unflagged(tmp_path):
    _run, rows = _fly(tmp_path)
    assert _levels(rows, APR_ARMED) == {"LPV"}
    assert _levels(rows, APR_ACTIVE) == {"LPV"}
    active = [r for _t, r in rows if r["FPLAPR"] == APR_ACTIVE]
    assert len(active) > 500
    assert all((r["FPLVMODE"], r["FPLVFLGC"], r["FPLVDEVV"], r["FPLGSV"]) == ("GP", 0, 1.0, 1.0) for r in active)


def test_degraded_after_activation_holds_lpv_and_raises_the_vertical_flag(tmp_path):
    event = Event("vpl-high", {"leg": "BEFOR-LANDD", "after_s": 20.0},
                  {"gps_degraded_s": 20.0, "vpl_ft": BAD_FT})
    run, rows = _fly(tmp_path, event)
    fired = next(e["t"] for e in run.timeline if e.get("id") == "vpl-high" and e["what"] == "event")
    ended = next(e["t"] for e in run.timeline if e.get("id") == "vpl-high" and e["what"] == "done")
    active = [(t, r) for t, r in rows if r["FPLAPR"] == APR_ACTIVE]
    assert active[0][0] < fired                      # activated before it degraded
    assert {r["FPLAPRLVL"] for _t, r in active} == {"LPV"}   # never a switch to LNAV

    during = [r for t, r in active if fired + 0.5 < t < ended]
    assert during and all(r["GPS_PROTECTION_VERT"] == BAD_FT for r in during)
    for r in during:
        assert (r["FPLAPRLVL"], r["FPLVFLGC"], r["FPLVDEVV"], r["FPLGSV"]) == ("LPV", 4, 0.0, 0.0)
    after = [r for t, r in active if t > ended + 0.5]
    assert after and all((r["FPLVFLGC"], r["FPLGSV"]) == (0, 1.0) for r in after)


def test_degraded_before_activation_is_offered_the_best_level_left(tmp_path):
    event = Event("vpl-high", {"leg": "GEARE-BEFOR", "after_s": 0.0},
                  {"gps_degraded_s": 600.0, "vpl_ft": BAD_FT})
    _run, rows = _fly(tmp_path, event)
    # Armed, the level is re-evaluated every cycle: LPV until the event fires.
    armed = [r for _t, r in rows if r["FPLAPR"] == APR_ARMED and r["GPS_PROTECTION_VERT"] == BAD_FT]
    assert armed
    assert {r["FPLAPRLVL"] for r in armed} == {"LNAV+V"}
    assert _levels(rows, APR_ACTIVE) == {"LNAV+V"}
    # The advisory level has no VAL, so nothing flags it.
    assert {r["FPLVFLGC"] for _t, r in rows if r["FPLAPR"] == APR_ACTIVE} == {0}


def test_a_degraded_hpl_before_activation_gets_no_lp_or_lpv(tmp_path):
    event = Event("hpl-high", {"leg": "GEARE-BEFOR", "after_s": 0.0},
                  {"gps_degraded_s": 600.0, "hpl_ft": BAD_FT})
    _run, rows = _fly(tmp_path, event)
    degraded = [r for _t, r in rows if r["FPLAPR"] in (APR_ARMED, APR_ACTIVE)
                and r["GPS_PROTECTION_HORIZ"] == BAD_FT]
    assert degraded
    assert {r["FPLAPRLVL"] for r in degraded} == {"LNAV/VNAV"}
