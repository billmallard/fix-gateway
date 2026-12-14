"""FUELC5 (fix-gateway#480): FPLDESTDIS / FPLDESTETE, the distance and time
to the destination -- the last slot before a loaded missed-approach
segment, or the plan's last slot when there is none. doc/fuel_computer.md
section 10.

FPLREMDIS runs to the end of the plan, and a loaded approach brings its
missed with it, so fuel at the destination computed from FPLREMETE would
charge the missed approach to every arrival. The route here is synthetic:
points along the equator 5 nm apart, shaped like test_engine_segments.py's
every-kind route.
"""

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine

from .routes import load
from .test_plugin import make_config, write_route

IDS = ["RW33L", "D1", "A1", "A2", "IAF", "FAF", "MAP", "MA1", "MAHP"]
SGI = [1, 1, 2, 2, 3, 3, 3, 4, 4]
MAP_SLOT = 7


def nm_to_deg_lon(nm):
    return nm / geo.distance_nm(0.0, 0.0, 0.0, 1.0)


def approach_route(missed=True):
    """A departure, an airway, an approach ending at the MAP (slot 7) and,
    with `missed`, its missed approach (slots 8 and 9) to the MAHP."""
    n = len(IDS) if missed else MAP_SLOT
    route = [
        engine.Waypoint(i, 0.0, nm_to_deg_lon(5.0 * k), sgi=s)
        for k, (i, s) in enumerate(zip(IDS[:n], SGI[:n]))
    ]
    segments = [
        engine.Segment(engine.SEGKIND_DEPARTURE, "HYDRR6.RW33L", "RW33L", "D1", 1, 2),
        engine.Segment(engine.SEGKIND_AIRWAY, "V27", "A1", "A2", 3, 4),
        engine.Segment(engine.SEGKIND_APPROACH, "RNAV33L.HENER", "IAF", "MAP", 5, 7),
    ]
    if missed:
        segments.append(engine.Segment(engine.SEGKIND_MISSED, "RNAV33L", "MA1", "MAHP", 8, 9))
    return route, segments


def _fly(e, lon_nm, gs=120.0, now=1000.0):
    return e.update(0.0, nm_to_deg_lon(lon_nm), gs, 0.0, True, None, None, now)


def test_a_loaded_missed_approach_is_not_charged_to_the_destination():
    # Red on dev: there is no dest_dis at all, and FPLREMDIS is the only
    # distance -- 10 nm of missed approach longer than the destination.
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))  # D1 -> A1

    out = _fly(e, 7.5)  # 2.5 nm short of A1
    assert out["dest_dis"] < out["rem_dis"]
    # To A1, then A1 .. MAP: 2.5 + 20 nm. The missed's 10 nm is left out.
    assert out["dest_dis"] == pytest.approx(22.5, abs=0.05)
    assert out["rem_dis"] - out["dest_dis"] == pytest.approx(10.0, abs=0.05)
    assert out["dest_ete"] == int(round(out["dest_dis"] / 120.0 * 3600.0))
    assert out["dest_ete"] < out["rem_ete"]


def test_with_no_missed_segment_the_destination_is_the_end_of_the_plan():
    e = engine.Engine()
    route, segments = approach_route(missed=False)
    load(e, route, "APR", 1, segments)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))

    out = _fly(e, 7.5)
    assert out["dest_dis"] == out["rem_dis"]
    assert out["dest_ete"] == out["rem_ete"]


def test_a_plain_waypoint_route_reads_the_same_as_fplremdis():
    e = engine.Engine()
    route = [engine.Waypoint(f"W{i}", 0.0, nm_to_deg_lon(10.0 * i)) for i in range(4)]
    load(e, route, "WPT", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    out = _fly(e, 4.0)
    assert out["dest_dis"] == out["rem_dis"] == pytest.approx(26.0, abs=0.05)


def test_flying_to_the_map_the_destination_is_the_map():
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    e.handle_command(f"1 ACT {MAP_SLOT}", (0.0, 0.0, True))  # FAF -> MAP

    out = _fly(e, 27.0)
    assert out["dest_dis"] == pytest.approx(out["wp_dis"], abs=1e-9)
    assert out["dest_dis"] == pytest.approx(3.0, abs=0.05)


def test_flying_the_missed_the_destination_is_behind_and_fails():
    # Bill, AER-8050: while the TO slot is inside the missed, the
    # destination is behind the aircraft, so the keys fail rather than
    # copy FPLREMDIS to the MAHP.
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    for slot in (MAP_SLOT + 1, MAP_SLOT + 2):  # MAP -> MA1, MA1 -> MAHP
        e.handle_command(f"1 ACT {slot}", (0.0, 0.0, True))
        out = _fly(e, 5.0 * (slot - 1) - 2.0)
        assert out["dest_fail"] is True, slot
        assert out["dest_dis"] == 0.0 and out["dest_ete"] == 0
        assert out["fail"] is False and out["rem_dis"] > 0.0  # guidance itself is good


def test_the_destination_comes_back_when_the_plan_points_at_one_again():
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    e.handle_command(f"1 ACT {MAP_SLOT + 1}", (0.0, 0.0, True))
    assert _fly(e, 32.0)["dest_fail"] is True

    e.handle_command("1 ACT 5", (0.0, 0.0, True))  # re-fly the approach from the IAF
    out = _fly(e, 18.0, now=1001.0)
    assert out["dest_fail"] is False
    assert out["dest_dis"] == pytest.approx(12.0, abs=0.05)  # 2 nm to IAF, then IAF .. MAP


def test_no_plan_and_vectors_read_zero_with_rem():
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    out = _fly(e, 7.5)
    assert out["dest_dis"] == 0.0 and out["dest_ete"] == 0

    route[3].pt = "VM"  # A2 becomes a vector leg
    e2 = engine.Engine()
    load(e2, route, "APR", 1, segments)
    e2.handle_command("1 ACT 4", (0.0, 0.0, True))
    out = _fly(e2, 12.0)
    assert out["phase"] == "VECTORS"
    assert out["dest_dis"] == out["rem_dis"] == 0.0
    assert out["dest_ete"] == out["rem_ete"] == 0


def test_fail_outputs_carry_no_destination_distance():
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    _fly(e, 7.5, now=1000.0)
    out = e.update(0.0, 0.0, 120.0, 0.0, False, None, None, 1010.0)  # position stale past the bound
    assert out["fail"] is True
    assert out["dest_dis"] == 0.0 and out["dest_ete"] == 0


# ---------------------------------------------------------------------------
# On the bus, with FPLREMDIS's flags
# ---------------------------------------------------------------------------


def _on_the_bus(database, tmp_path, gs):
    pl = flightplan.Plugin("flightplan", make_config(tmp_path), {})
    route, segments = approach_route()
    write_route(database, route, seq=1, segments=segments)
    database.write("GPS_FIX_TYPE", 3)  # 0 is not yet "old" and would fail guidance
    database.write("LAT", 0.0)
    database.write("LONG", nm_to_deg_lon(7.5))
    database.write("GS", gs)
    database.write("MAGVAR", 0.0)
    database.write("FPLCMD", "1 ACT 3")
    pl.thread._run_update_cycle()
    return pl


def test_fpldestdis_and_fpldestete_are_written_short_of_fplremdis(database, tmp_path):
    _on_the_bus(database, tmp_path, 120.0)
    dest = database.read("FPLDESTDIS")[0]
    rem = database.read("FPLREMDIS")[0]
    assert dest < rem
    assert rem - dest == pytest.approx(10.0, abs=0.05)
    assert database.read("FPLDESTETE")[0] < database.read("FPLREMETE")[0]
    item = database.get_raw_item("FPLDESTETE")
    assert item.bad is False and item.fail is False


def test_fpldestete_is_bad_below_30kt_as_fplremete_is(database, tmp_path):
    _on_the_bus(database, tmp_path, 20.0)
    assert database.get_raw_item("FPLREMETE").bad is True
    assert database.get_raw_item("FPLDESTETE").bad is True
    assert database.get_raw_item("FPLDESTDIS").bad is False


def test_fpldestdis_and_fpldestete_fail_on_the_bus_while_the_missed_is_flown(database, tmp_path):
    pl = _on_the_bus(database, tmp_path, 120.0)
    database.write("LONG", nm_to_deg_lon(32.0))
    database.write("FPLCMD", f"2 ACT {MAP_SLOT + 1}")
    pl.thread._run_update_cycle()
    for key in ("FPLDESTDIS", "FPLDESTETE"):
        assert database.get_raw_item(key).fail is True, key
    assert database.get_raw_item("FPLREMDIS").fail is False

    database.write("LONG", nm_to_deg_lon(18.0))
    database.write("FPLCMD", "3 ACT 5")
    pl.thread._run_update_cycle()
    for key in ("FPLDESTDIS", "FPLDESTETE"):
        assert database.get_raw_item(key).fail is False, key
    assert database.read("FPLDESTDIS")[0] == pytest.approx(12.0, abs=0.05)
