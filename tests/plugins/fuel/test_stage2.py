# FUELC6 (AER-8131, fix-gateway#481): FUELRNG and FUELDEST, the fuel
# plugin's stage 2 (doc/fuel_computer.md section 6, the formulas in section
# 1).  FUELRNG = ENDUR / 3600 * GS, with the flags of FUELREM, FUELFT and GS.
# FUELDEST = FUELREM - FUELFT * FPLDESTETE / 3600, with the flags of every
# input, and fail with no active plan and in VECTORS.  The first half drives
# the computer alone; the second puts the plugin on the shipped database.
import pytest

from fixgw.plugins.fuel.computer import Computer
from tests.plugins.fuel.test_computer import ok
from tests.plugins.fuel.test_plugin import Clock, bus, command, flags, follower, make, run

FLOW = (10.0, False, False, False)
TANKS = (40.0, False, False, False, True)
GS = (120.0, False, False, False, True)
DEST = (3600, False, False, False, True, True)    # an hour out, a plan active


def loaded(gal=40.0):
    c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0)
    ok(c, "1 SET %g" % gal, capacity=999.9)
    return c


def stage2(c, flow=FLOW, gs=GS, dest=DEST):
    out = c.outputs(flow, TANKS, gs, dest)
    return out["FUELRNG"], out["FUELDEST"]


def with_flag(t, i):
    """`t` with its old (i=1), bad (2) or fail (3) flag set."""
    return t[:i] + (True,) + t[i + 1:]


# ---- the computer ------------------------------------------------------
def test_range_is_endurance_at_groundspeed():
    rng, _ = stage2(loaded())
    # 40 gal at 10 gal/hr is 4 h; at 120 kt that is 480 nm.
    assert rng == (pytest.approx(480.0), False, False, False)


def test_fuel_at_the_destination():
    _, dest = stage2(loaded())
    assert dest == (pytest.approx(30.0), False, False, False)


def test_fuel_at_the_destination_is_signed():
    _, dest = stage2(loaded(5.0))
    assert dest == (pytest.approx(-5.0), False, False, False)


def test_range_carries_the_flags_of_fuelrem_fuelft_and_gs():
    c = loaded()
    for i, name in ((1, "old"), (2, "bad"), (3, "fail")):
        rng, _ = stage2(c, gs=with_flag(GS, i))
        assert rng[i], ("GS", name)
        rng, _ = stage2(c, flow=with_flag(FLOW, i))
        assert rng[i], ("FUELFT", name)
    c.status |= 0x02                                   # RESTORED: FUELREM bad
    assert stage2(c)[0][2]
    assert stage2(Computer())[0][3]                    # no load: FUELREM fail


def test_range_fails_with_gs_never_written_or_absent():
    c = loaded()
    assert stage2(c, gs=GS[:4] + (False,))[0] == (0.0, False, False, True)
    assert stage2(c, gs=None)[0][3]


def test_range_is_bad_while_the_flow_is_zero():
    rng, _ = stage2(loaded(), flow=(0.0, False, False, False))
    assert rng[2] and not rng[3]


def test_range_is_bounded_by_the_key():
    rng, _ = stage2(loaded(999.0), flow=(1.0, False, False, False), gs=(500.0,) + GS[1:])
    assert rng[0] == 9999.9


def test_fuel_at_the_destination_carries_the_flags_of_every_input():
    c = loaded()
    for i, name in ((1, "old"), (2, "bad"), (3, "fail")):
        assert stage2(c, dest=with_flag(DEST, i))[1][i], ("FPLDESTETE", name)
        assert stage2(c, flow=with_flag(FLOW, i))[1][i], ("FUELFT", name)
    c.status |= 0x02
    assert stage2(c)[1][2]                             # FUELREM bad
    assert stage2(Computer())[1][3]                    # FUELREM fail


# Section 6: with no active plan, or in VECTORS, FUELDEST is fail, not a
# number computed from the engine's zero.  The plugin folds both into `plan`.
def test_fuel_at_the_destination_fails_with_no_plan_or_in_vectors():
    _, dest = stage2(loaded(), dest=(0, False, False, False, True, False))
    assert dest == (0.0, False, False, True)


def test_fuel_at_the_destination_fails_with_fpldestete_never_written_or_absent():
    assert stage2(loaded(), dest=DEST[:4] + (False, True))[1][3]
    assert stage2(loaded(), dest=None)[1][3]


# ---- the plugin on the bus ---------------------------------------------
@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def flying(database, tmp_path, clock):
    """A plan active en route, an hour from the destination at 120 kt, and
    40 gal set; the plugin then runs 3 s at 10 gal/hr."""
    database.write("FPLSTATE", 1)
    database.write("FPLPHASE", "ENR")
    database.write("FPLDESTETE", 3600)
    database.write("GS", 120.0)
    p = make(tmp_path, clock)
    p.start()
    command(database, "1 SET 40")
    run(database, p, clock, 3.0, gph=10.0)
    yield p
    p.shutdown()


def test_the_plugin_writes_range_and_fuel_at_the_destination(database, flying):
    rem = bus(database, "FUELREM")[0]
    assert bus(database, "FUELRNG")[0] == pytest.approx(
        bus(database, "ENDUR")[0] / 3600.0 * 120.0, abs=0.05)
    assert bus(database, "FUELDEST")[0] == pytest.approx(rem - 10.0, abs=0.05)
    for key in ("FUELRNG", "FUELDEST"):
        assert not any(flags(database, key).values()), key
        assert database.get_raw_item(key).writers == ["fuel"], key


def test_no_active_plan_fails_fueldest_on_the_bus(database, flying, clock):
    database.write("FPLSTATE", 0)        # the engine's NONE: FPLDESTETE reads 0
    database.write("FPLDESTETE", 0)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELDEST")["fail"]
    assert not flags(database, "FUELRNG")["fail"]


def test_vectors_fails_fueldest_on_the_bus(database, flying, clock):
    database.write("FPLSTATE", 3)        # a vector leg forces SUSP
    database.write("FPLPHASE", "VECTORS")
    database.write("FPLDESTETE", 0)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELDEST")["fail"]
    database.write("FPLPHASE", "TERM")   # the vector leg ends
    database.write("FPLDESTETE", 600)
    run(database, flying, clock, 1.0)
    assert not flags(database, "FUELDEST")["fail"]


def test_flags_reach_the_bus(database, flying, clock):
    # The engine's FPLDESTETE is bad below 30 kt GS.
    database.get_raw_item("GS").set(20.0, bad=True)
    database.get_raw_item("FPLDESTETE").set(3600, bad=True)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELRNG")["bad"] and flags(database, "FUELDEST")["bad"]
    database.get_raw_item("GS").set(120.0, fail=True)
    database.get_raw_item("FPLDESTETE").set(3600, fail=True)
    run(database, flying, clock, 1.0)
    assert flags(database, "FUELRNG")["fail"] and flags(database, "FUELDEST")["fail"]


def test_never_written_inputs_fail_both(database, tmp_path, clock):
    p = make(tmp_path, clock)
    p.start()
    try:
        command(database, "1 SET 40")
        run(database, p, clock, 3.0, gph=10.0)
        assert flags(database, "FUELRNG")["fail"]      # GS never written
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
        for key in ("FUELRNG", "FUELDEST"):
            assert not database.get_raw_item(key).written, key
    finally:
        p.shutdown()
