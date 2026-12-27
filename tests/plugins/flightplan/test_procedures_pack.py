"""VNAV2b (fix-gateway#663): the loaded approach's coded vertical path, read
from makerplane-data's procedures pack.

The approach is found by its coded ident, the plan's AIRAC cycle and the
MAP slot's ident and position, and its legs from the FAF to the MAP must
match the slots. Anything else gives no path: the approach is then flown
laterally, as before VNAV2b, never on a guessed path.
"""

import fixgw.plugins.flightplan.procedures_pack as pp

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
