"""VNAV2b (fix-gateway#663): the loaded approach's coded vertical path, read
from makerplane-data's procedures pack.

The approach is found by its coded ident, the plan's AIRAC cycle and the
MAP slot's ident and position, and its legs from the FAF to the MAP must
match the slots. Anything else gives no path: the approach is then flown
laterally, as before VNAV2b, never on a guessed path.
"""

import pytest

import fixgw.plugins.flightplan.procedures_pack as pp

from . import kssf_fas as kf
from . import vnav_fixture as fx


def look_up(pack_file, route=None, segments=None, dbcyc=fx.CYCLE):
    return pp.coded_path(pack_file, route or fx.route(), segments or fx.segments(), dbcyc)


def test_the_kssf_r28_shape_gives_its_coded_path(tmp_path):
    path, reason = look_up(fx.write_pack(tmp_path / "p.sqlite"))
    assert reason is None
    assert path == fx.coded_path()
    assert (path.angle_deg, path.map_alt_ft, path.lnav_vnav, path.lnav) == (3.0, 605.0, True, True)
    assert path.tch_ft == 40.0              # 605 coded at RW28, less its 565 ft threshold


def test_a_pack_from_before_the_threshold_elevation_gives_no_tch(tmp_path):
    path, reason = look_up(fx.write_pack(tmp_path / "p.sqlite", with_threshold=False))
    assert reason is None
    assert path == fx.coded_path(tch_ft=None)


def test_a_blank_threshold_elevation_gives_no_tch(tmp_path):
    path, _ = look_up(fx.write_pack(tmp_path / "p.sqlite", threshold_elev=None))
    assert path == fx.coded_path(tch_ft=None)


def test_a_tch_no_designer_may_publish_gives_no_tch(tmp_path):
    # PFTO RNV-A implies 0 ft and KRUG R30 611 ft in CIFP 2613; the bounds
    # are 10 and 75 ft (Order 8260.58D table 1-3-1).
    for elev, tch in ((605, None), (596, None), (595, 10.0), (530, 75.0), (529, None), (-6, None)):
        path, _ = look_up(fx.write_pack(tmp_path / f"p{elev}.sqlite", threshold_elev=elev))
        assert path.tch_ft == tch, elev


def test_an_approach_not_authorizing_lnav_vnav_says_so(tmp_path):
    # PAMR R08-Y's W record: "ALPV       N          ALNAV".
    pack = fx.write_pack(tmp_path / "p.sqlite", levels=(("LPV", 1), ("LNAV/VNAV", 0), ("LNAV", 1)))
    path, _ = look_up(pack)
    assert (path.lnav_vnav, path.lnav) == (False, True)


def test_a_pack_from_before_vnav2b_gives_no_path(tmp_path):
    path, reason = look_up(fx.write_pack(tmp_path / "p.sqlite", with_vertical=False))
    assert (path, reason) == (None, pp.OLD_PACK)


def test_no_pack_gives_no_path(tmp_path):
    assert look_up(str(tmp_path / "absent.sqlite")) == (None, pp.NO_PACK)
    assert look_up("") == (None, pp.NO_PACK)


def test_another_cycle_gives_no_path(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite")
    assert look_up(pack, dbcyc="2611") == (None, pp.NOT_FOUND)
    assert look_up(pack, dbcyc="") == (None, pp.NOT_FOUND)


def test_a_map_somewhere_else_gives_no_path(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite", map_offset_nm=1.0)
    assert look_up(pack) == (None, pp.NOT_FOUND)


def test_the_same_approach_at_two_airports_is_not_guessed_at(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite", extra_airport="KXXX")
    assert look_up(pack) == (None, pp.AMBIGUOUS)


def test_slots_that_differ_from_the_pack_legs_give_no_path(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite")
    route = fx.route()
    del route[2]                                  # LANDD dropped from the plan
    segs = fx.segments()
    segs[0].last, segs[1].first, segs[1].last = 3, 4, 4
    for w in route[3:]:
        w.sgi = 2
    assert look_up(pack, route, segs) == (None, pp.LEGS_DIFFER)


def test_no_coded_angle_gives_no_path(tmp_path):
    assert look_up(fx.write_pack(tmp_path / "p.sqlite", angle=None)) == (None, pp.NO_ANGLE)
    # A coded " 000", which the pack stores as 0.0 (makerplane-data#490).
    assert look_up(fx.write_pack(tmp_path / "z.sqlite", angle=0.0)) == (None, pp.NO_ANGLE)


def test_a_map_that_is_not_a_runway_gives_no_path(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite")
    route = fx.route()
    route[3].id = "MAPPT"
    assert look_up(pack, route) == (None, pp.NOT_RUNWAY_MAP)


def test_a_plan_with_no_coded_approach_gives_no_path(tmp_path):
    pack = fx.write_pack(tmp_path / "p.sqlite")
    segs = fx.segments()
    segs[0].pid = ""
    assert look_up(pack, segments=segs) == (None, pp.NO_APPROACH)


# ---------------------------------------------------------------------------
# VNAV2c: the FAS data block (KSSF R28's real block, kssf_fas.py)
# ---------------------------------------------------------------------------
def fas_look_up(pack_file):
    return pp.look_up(pack_file, kf.route(), kf.segments(), kf.CYCLE)


def test_the_kssf_r28_fas_block_is_found_and_its_crc_passes(tmp_path):
    found = fas_look_up(kf.write_pack(tmp_path / "p.sqlite"))
    assert found.fas_reason is None
    assert found.fas == pp.fas_path(kf.KSSF_FAS)
    assert (found.fas.level, found.fas.ref_path_ident, found.fas.angle_deg, found.fas.tch_ft) == ("LPV", "W28A", 3.0, 40.0)
    assert (found.fas.hal_m, found.fas.val_m, found.fas.ltp_height_m) == (40.0, 50.0, 146.7)
    assert found.path is not None and found.reason is None


@pytest.mark.parametrize("column, value", [("glidepath_angle_deg", 3.1), ("val_m", 60.0), ("ltp_lat", 29.3356),
                                           ("crc", "A433594D")])
def test_a_block_with_a_bad_crc_is_refused_and_the_coded_path_is_kept(tmp_path, column, value):
    pack = kf.write_pack(tmp_path / "p.sqlite", fas_rows=(dict(kf.KSSF_FAS, **{column: value}),))
    found = fas_look_up(pack)
    assert (found.fas, found.fas_reason) == (None, pp.FAS_BAD_CRC)
    assert found.path is not None


def test_a_pack_from_before_fas_blocks_gives_no_block(tmp_path):
    found = fas_look_up(kf.write_pack(tmp_path / "p.sqlite", with_fas=False))
    assert (found.fas, found.fas_reason) == (None, pp.NO_FAS)
    assert found.path is not None


def test_an_approach_with_no_block_gives_none(tmp_path):
    found = fas_look_up(kf.write_pack(tmp_path / "p.sqlite", fas_rows=()))
    assert (found.fas, found.fas_reason) == (None, pp.NO_FAS)


def test_lpv_not_authorized_gives_no_block(tmp_path):
    pack = kf.write_pack(tmp_path / "p.sqlite", levels=(("LPV", 0), ("LNAV/VNAV", 1), ("LNAV", 1)))
    assert fas_look_up(pack).fas_reason == pp.FAS_NOT_AUTHORIZED


def test_two_blocks_on_one_approach_are_not_guessed_at(tmp_path):
    pack = kf.write_pack(tmp_path / "p.sqlite", fas_rows=(kf.KSSF_FAS, dict(kf.KSSF_FAS, route_indicator="Z")))
    assert fas_look_up(pack).fas_reason == pp.FAS_TWICE


def test_a_block_for_another_runway_or_threshold_is_refused(tmp_path):
    # The PAMR R08-Y block (CRC good) attached to KSSF R28.
    pack = kf.write_pack(tmp_path / "p.sqlite", fas_rows=(kf.PAMR_LPV_FAS,))
    assert fas_look_up(pack).fas_reason == pp.FAS_NOT_AT_MAP


def test_the_fas_block_does_not_need_the_coded_path(tmp_path):
    # No coded vertical angle: no LNAV/VNAV path, but LPV still has its block.
    found = fas_look_up(kf.write_pack(tmp_path / "p.sqlite", angle=None))
    assert (found.path, found.reason) == (None, pp.NO_ANGLE)
    assert found.fas is not None


def test_an_lp_block_needs_no_glidepath_but_an_lpv_block_does():
    assert pp.fas_supported(kf.LP_02A_FAS)                      # GPA and TCH coded 0
    assert pp.fas_supported(kf.KSSF_FAS)
    assert not pp.fas_supported(dict(kf.KSSF_FAS, glidepath_angle_deg=0.0))
    assert not pp.fas_supported(dict(kf.KSSF_FAS, val_m=0.0))
    assert not pp.fas_supported(dict(kf.KSSF_FAS, operation_type=1))
    assert not pp.fas_supported(dict(kf.KSSF_FAS, approach_type="GLS"))
