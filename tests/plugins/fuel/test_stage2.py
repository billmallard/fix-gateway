# FUELC6 (AER-8131, fix-gateway#481) and FUELRING2 (AER-8913,
# fix-gateway#680): FUELRNG and FUELDEST, the fuel plugin's stage 2
# (doc/fuel_computer.md section 6).  FUELRNG = FUELREM over the basis's fuel
# per nm, FUELDEST = FUELREM - FPLDESTDIS times it, with the flags of every
# input, and fail with no active plan, in VECTORS and with NO BASIS.  The
# basis itself is in test_basis.py; here it is PLANNED at 10 gph and 120
# KTAS in still air, 1/12 gal per nm.  The first half drives the computer
# alone; the second puts the plugin on the shipped database.
import pytest

from fixgw.plugins.fuel.basis import Basis
from fixgw.plugins.fuel.computer import Computer
from tests.plugins.fuel.test_computer import ok
from tests.plugins.fuel.test_plugin import Clock, bus, command, flags, follower, make, run

FLOW = (10.0, False, False, False)
TANKS = (40.0, False, False, False, True)
GS = (120.0, False, False, False, True)
TAS = (120.0, False, False, False, True)
DEST = (120.0, False, False, False, True, True)   # an hour out, a plan active
PLAN = {"cruise_ff_gph": 10.0, "cruise_tas_kt": 120.0}


def loaded(gal=40.0):
    c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0, basis=Basis(**PLAN))
    ok(c, "1 SET %g" % gal, capacity=999.9)
    return c


def stage2(c, flow=FLOW, gs=GS, dest=DEST, tas=TAS):
    out = c.outputs(flow, TANKS, gs, dest, tas)
    return out["FUELRNG"], out["FUELDEST"]


def with_flag(t, i):
    """`t` with its old (i=1), bad (2) or fail (3) flag set."""
    return t[:i] + (True,) + t[i + 1:]


# ---- the computer ------------------------------------------------------
def test_range_is_fuelrem_over_the_fuel_per_nm():
    rng, _ = stage2(loaded())
    # 40 gal at 1/12 gal per nm is 480 nm.
    assert rng == (pytest.approx(480.0), False, False, False)


def test_fuel_at_the_destination():
    _, dest = stage2(loaded())
    assert dest == (pytest.approx(30.0), False, False, False)


def test_fuel_at_the_destination_is_signed():
    _, dest = stage2(loaded(5.0))
    assert dest == (pytest.approx(-5.0), False, False, False)


def test_range_carries_the_flags_of_fuelrem_fuelft_and_a_planned_basiss_gs():
    c = loaded()
    for i, name in ((1, "old"), (2, "bad"), (3, "fail")):
        rng, _ = stage2(c, gs=with_flag(GS, i))
        assert rng[i], ("GS", name)
        rng, _ = stage2(c, flow=with_flag(FLOW, i))
        assert rng[i], ("FUELFT", name)
        rng, _ = stage2(c, tas=with_flag(TAS, i))
        assert rng[i], ("TAS", name)
    c.status |= 0x02                                   # RESTORED: FUELREM bad
    assert stage2(c)[0][2]
    assert stage2(Computer())[0][3]                    # no load: FUELREM fail


def test_a_planned_range_fails_with_gs_or_tas_never_written_or_absent():
    c = loaded()
    assert stage2(c, gs=GS[:4] + (False,))[0] == (0.0, False, False, True)
    assert stage2(c, gs=None)[0][3]
    assert stage2(c, tas=None)[0][3]


def test_range_does_not_divide_by_this_instants_flow():
    # The basis is the fuel per nm; an engine at idle does not change it.
    rng, _ = stage2(loaded(), flow=(0.0, False, False, False))
    assert rng == (pytest.approx(480.0), False, False, False)


def test_range_is_bounded_by_the_key():
    rng, _ = stage2(loaded(999.0), gs=(500.0,) + GS[1:], tas=(500.0,) + TAS[1:])
    assert rng[0] == 9999.9


def test_fuel_at_the_destination_carries_the_flags_of_every_input():
    c = loaded()
    for i, name in ((1, "old"), (2, "bad"), (3, "fail")):
        assert stage2(c, dest=with_flag(DEST, i))[1][i], ("FPLDESTDIS", name)
        assert stage2(c, flow=with_flag(FLOW, i))[1][i], ("FUELFT", name)
    c.status |= 0x02
    assert stage2(c)[1][2]                             # FUELREM bad
    assert stage2(Computer())[1][3]                    # FUELREM fail


# Section 6: with no active plan, or in VECTORS, FUELDEST is fail, not a
# number computed from the engine's zero.  The plugin folds both into `plan`.
def test_fuel_at_the_destination_fails_with_no_plan_or_in_vectors():
    _, dest = stage2(loaded(), dest=(0, False, False, False, True, False))
    assert dest == (0.0, False, False, True)


def test_fuel_at_the_destination_fails_with_fpldestdis_never_written_or_absent():
    assert stage2(loaded(), dest=DEST[:4] + (False, True))[1][3]
    assert stage2(loaded(), dest=None)[1][3]


# ---- the plugin on the bus ---------------------------------------------
@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def flying(database, tmp_path, clock):
    """A plan active en route, 120 nm from the destination at 120 kt in
    still air, and 40 gal set; the plugin then runs 3 s at 10 gal/hr, on a
    PLANNED basis of 10 gph at 120 KTAS."""
    database.write("FPLSTATE", 1)
    database.write("FPLPHASE", "ENR")
    database.write("FPLDESTDIS", 120.0)
    database.write("GS", 120.0)
    database.write("TAS", 120.0)
    p = make(tmp_path, clock, **PLAN)
    p.start()
    command(database, "1 SET 40")
    run(database, p, clock, 3.0, gph=10.0)
    yield p
    p.shutdown()


def test_the_plugin_writes_range_and_fuel_at_the_destination(database, flying):
    rem = bus(database, "FUELREM")[0]
    assert bus(database, "FUELEST")[0] == 0x04                 # PLANNED
    assert bus(database, "FUELRNG")[0] == pytest.approx(rem * 12.0, abs=0.05)
    assert bus(database, "FUELDEST")[0] == pytest.approx(rem - 10.0, abs=0.05)
    for key in ("FUELEST", "FUELRNG", "FUELDEST"):
        assert not any(flags(database, key).values()), key
        assert database.get_raw_item(key).writers == ["fuel"], key


def test_no_active_plan_fails_fueldest_on_the_bus(database, flying, clock):
    database.write("FPLSTATE", 0)        # the engine's NONE: FPLDESTDIS reads 0
    database.write("FPLDESTDIS", 0.0)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELDEST")["fail"]
    assert not flags(database, "FUELRNG")["fail"]


def test_vectors_fails_fueldest_on_the_bus(database, flying, clock):
    database.write("FPLSTATE", 3)        # a vector leg forces SUSP
    database.write("FPLPHASE", "VECTORS")
    database.write("FPLDESTDIS", 0.0)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELDEST")["fail"]
    database.write("FPLPHASE", "TERM")   # the vector leg ends
    database.write("FPLDESTDIS", 20.0)
    run(database, flying, clock, 1.0)
    assert not flags(database, "FUELDEST")["fail"]


def test_flags_reach_the_bus(database, flying, clock):
    database.get_raw_item("GS").set(120.0, bad=True)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELRNG")["bad"] and flags(database, "FUELDEST")["bad"]
    database.get_raw_item("GS").set(120.0, bad=False)
    database.get_raw_item("FPLDESTDIS").set(120.0, bad=True)
    run(database, flying, clock, 1.0)
    assert not flags(database, "FUELRNG")["bad"] and flags(database, "FUELDEST")["bad"]
    database.get_raw_item("GS").set(120.0, fail=True)       # no wind component: NO BASIS
    run(database, flying, clock, 1.0)
    assert bus(database, "FUELEST")[0] == 0x08
    assert flags(database, "FUELRNG")["fail"] and flags(database, "FUELDEST")["fail"]


def test_never_written_inputs_fail_both(database, tmp_path, clock):
    p = make(tmp_path, clock)
    p.start()
    try:
        command(database, "1 SET 40")
        run(database, p, clock, 3.0, gph=10.0)
        assert flags(database, "FUELRNG")["fail"]      # no plan numbers: NO BASIS
        assert bus(database, "FUELEST")[0] == 0x08
        assert flags(database, "FUELDEST")["fail"]     # no flight plan engine
        assert not flags(database, "ENDUR")["fail"]
    finally:
        p.shutdown()


def test_a_follower_writes_neither(database, tmp_path, clock):
    follower(database)
    p = make(tmp_path, clock)
    p.start()
    try:
        run(database, p, clock, 3.0)
        for key in ("FUELEST", "FUELRNG", "FUELDEST"):
            assert not database.get_raw_item(key).written, key
    finally:
        p.shutdown()
