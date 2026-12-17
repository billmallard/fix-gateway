"""A loaded plan with no active leg publishes failed guidance (NOLEG1,
fix-gateway#578).

On the bench a plan was committed, NAVSRC was GPS and GPSSRC internal, and no
leg was activated: FPLCRS/GPSCRS/COURSE read 0.0 with no flag, so the HSI drew
a 000 needle and a centred CDI as if guidance were valid. The engine's no-leg
output now flags its guidance failed, and the shipped compute selects carry
the flag through GPSCRS/GPSCDI to COURSE/CDI, the keys the HSI and the
autopilot read. Runs the real flightplan plugin and the real compute plugin
on the shipped compute.yaml and database.
"""

import pytest

import fixgw.plugins.compute
import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine
from fixgw import cfg

from .test_plugin import make_config, write_route

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"
GUIDANCE = ("FPLCRS", "FPLCDI", "FPLXTK", "FPLTF", "GPSCRS", "GPSCDI", "COURSE", "CDI")


@pytest.fixture
def gateway(database, tmp_path):
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    compute = fixgw.plugins.compute.Plugin("compute", cc["compute"], meta)
    compute.start()
    pl = flightplan.Plugin("flightplan", make_config(tmp_path), {})
    database.write("GPSSRC", 0)    # internal plan
    database.write("NAVSRC", 2)    # GPS
    database.write("GPS_FIX_TYPE", 3)
    database.write("LAT", 0.0)
    database.write("LONG", 0.0)
    database.write("GS", 120.0)
    database.write("MAGVAR", 0.0)
    yield database, pl
    compute.shutdown()


def _failed(database):
    return {key: database.read(key)[4] for key in GUIDANCE}


def test_no_active_leg_flags_the_course_and_deviation_failed(gateway):
    database, pl = gateway
    write_route(database, [engine.Waypoint("A", 0.0, 0.0), engine.Waypoint("B", 0.5, 0.5),
                           engine.Waypoint("C", 1.0, 1.0)])
    pl.thread._run_update_cycle()

    assert database.read("FPLSTATE")[0] == engine.STATE_NONE
    assert database.read("FPLACTLEG")[0] == 0
    assert _failed(database) == {key: True for key in GUIDANCE}


def test_activating_a_leg_clears_the_flag_and_losing_it_sets_it(gateway):
    database, pl = gateway
    write_route(database, [engine.Waypoint("A", 0.0, 0.0), engine.Waypoint("B", 0.5, 0.5),
                           engine.Waypoint("C", 1.0, 1.0)])
    pl.thread._run_update_cycle()
    assert database.read("COURSE")[4]

    database.write("FPLCMD", "1 ACT 2")
    pl.thread._run_update_cycle()
    assert database.read("FPLSTATE")[0] == engine.STATE_LEG
    assert _failed(database) == {key: False for key in GUIDANCE}
    assert database.read("COURSE")[0] == pytest.approx(45.0, abs=0.5)

    # A commit that drops the active fix drops the activation (mode NONE).
    write_route(database, [engine.Waypoint("A", 0.0, 0.0), engine.Waypoint("D", -0.5, 0.5)], seq=2)
    pl.thread._run_update_cycle()
    assert database.read("FPLSTATE")[0] == engine.STATE_NONE
    assert _failed(database) == {key: True for key in GUIDANCE}


def test_no_plan_at_all_is_flagged_too(gateway):
    database, pl = gateway
    pl.thread._run_update_cycle()
    assert database.read("FPLCOUNT")[0] == 0
    assert _failed(database) == {key: True for key in GUIDANCE}


def test_a_no_leg_cycle_still_tracks_the_approach_state_for_raim(gateway):
    # The no-leg flag is on the guidance only. A failed cycle (lost
    # position) carries the last approach state and RAIM3 skips it; a no-leg
    # cycle computed its approach state fresh, so the arm tracking sees it.
    database, pl = gateway
    write_route(database, [engine.Waypoint("A", 0.0, 0.0), engine.Waypoint("B", 0.5, 0.5)])
    pl.thread._run_update_cycle()
    assert database.read("FPLCRS")[4]
    assert pl.thread._raim_prev_apr == database.read("FPLAPR")[0] == engine.APR_NONE


def test_an_external_navigator_with_no_leg_is_flagged_the_same(gateway):
    # X-Plane's FMS (or a GNX) with no active leg: course 0, deviation 0, no
    # flag on either, TO/FROM off. GPSCRS/GPSCDI and so COURSE/CDI read failed.
    database, _pl = gateway
    database.write("EXTCRS", 0.0)
    database.write("EXTCDI", 0.0)
    database.write("EXTTF", 0)
    database.write("GPSSRC", 1)
    external = ("GPSCRS", "GPSCDI", "COURSE", "CDI")
    assert {key: database.read(key)[4] for key in external} == {key: True for key in external}

    database.write("EXTCRS", 123.0)
    database.write("EXTTF", 1)                    # a leg is active: TO
    assert {key: database.read(key)[4] for key in external} == {key: False for key in external}
    assert database.read("COURSE")[0] == pytest.approx(123.0)
