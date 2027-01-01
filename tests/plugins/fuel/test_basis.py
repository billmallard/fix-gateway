# FUELRING2 (AER-8913, fix-gateway#680): the basis of FUELDEST and FUELRNG,
# and FUELEST.  pyEfis docs/fuel_range_rings.md (FUELRING1, ratified by Bill
# 2026-12-24, D1 and D2) is the design: sections 1.1 and 1.4 the rule,
# section 7 the key.  Each FUELEST state is reached here with exactly one
# bit set; the flights are in test_basis_flights.py.
import pytest

from fixgw.plugins.fuel.basis import HELD, NO_BASIS, PLANNED, SETTLED, Basis
from fixgw.plugins.fuel.computer import Computer
from tests.plugins.fuel.test_computer import ok

FRESH = True
GS = (150.0, False, False, False, True)
TAS = (160.0, False, False, False, True)          # a 10 kt headwind
DEST = (60.0, False, False, False, True, True)     # 60 nm to go, a plan active


def cruise(b, t0, seconds, flow=16.0, gs=150.0, vs=0.0, track=90.0):
    t = t0
    for _ in range(int(seconds)):
        t += 1.0
        b.sample(t, (flow, FRESH), (gs, FRESH), (vs, FRESH), (track, FRESH))
    return t


def one_bit(state):
    return state in (SETTLED, HELD, PLANNED, NO_BASIS) and bin(state).count("1") == 1


def test_no_basis_with_no_plan_numbers():
    b = Basis()
    assert b.current(GS, TAS) == (NO_BASIS, None, False, False)
    cruise(b, 0.0, 60)                              # a minute is not settled
    assert b.current(GS, TAS)[0] == NO_BASIS


def test_planned_before_the_first_settle():
    b = Basis(cruise_ff_gph=16.0, cruise_tas_kt=170.0)
    est, per_nm, old, bad = b.current(GS, TAS)
    # The plan's TAS plus this instant's wind component (GS - TAS = -10 kt).
    assert (est, old, bad) == (PLANNED, False, False)
    assert per_nm == pytest.approx(16.0 / 160.0)


def test_planned_carries_the_flags_of_gs_and_tas():
    b = Basis(cruise_ff_gph=16.0, cruise_tas_kt=170.0)
    assert b.current(GS[:1] + (True,) + GS[2:], TAS)[2]             # GS old
    assert b.current(GS, TAS[:2] + (True,) + TAS[3:])[3]            # TAS bad
    # Without a fresh GS and TAS there is no wind component: NO BASIS.
    assert b.current(GS[:3] + (True, True), TAS)[0] == NO_BASIS     # GS fail
    assert b.current(GS, TAS[:4] + (False,))[0] == NO_BASIS         # TAS never written
    assert b.current(None, TAS)[0] == NO_BASIS
    assert b.current(GS, None)[0] == NO_BASIS


def test_settled_after_two_minutes_level_and_steady():
    b = Basis(cruise_ff_gph=16.0, cruise_tas_kt=170.0)
    t = cruise(b, 0.0, 110)
    assert b.current(GS, TAS)[0] == PLANNED
    cruise(b, t, 12)
    est, per_nm, old, bad = b.current(GS, TAS)
    assert (est, old, bad) == (SETTLED, False, False)
    assert per_nm == pytest.approx(16.0 / 150.0)


def test_held_through_a_climb_and_a_power_change():
    b = Basis()
    t = cruise(b, 0.0, 130)
    t = cruise(b, t, 1, flow=26.0, gs=90.0, vs=900.0)
    est, per_nm, _, _ = b.current()
    assert est == HELD and per_nm == pytest.approx(16.0 / 150.0)
    # A power change alone (the flow leaves its 10 % band) holds it too.
    b = Basis()
    t = cruise(b, 0.0, 130)
    cruise(b, t, 1, flow=18.0)
    assert b.current()[0] == HELD


def test_the_window_holds_every_test():
    """|VS| under 300 fpm, flow within 10 % of its mean, track within 30 deg
    of its mean, mean GS of 40 kt: each one alone keeps it from settling."""
    for name, kw in (("VS", {"vs": 300.0}), ("flow", {"flow": 20.0}),
                     ("track", {"track": 130.0}), ("GS", {"gs": 39.0})):
        b = Basis()
        t = cruise(b, 0.0, 60)
        if name == "GS":
            cruise(b, 0.0, 130, gs=39.0)
        else:
            t = cruise(b, t, 1, **kw)
            cruise(b, t, 60)
        assert b.current()[0] == NO_BASIS, name


def test_a_track_through_north_is_one_track():
    b = Basis()
    t = 0.0
    for i in range(130):
        t += 1.0
        b.sample(t, (16.0, FRESH), (150.0, FRESH), (0.0, FRESH), ((355.0 + (i % 10)) % 360, FRESH))
    assert b.current()[0] == SETTLED


def test_a_stale_input_or_a_gap_starts_the_window_over():
    for stale in range(4):
        b = Basis()
        t = cruise(b, 0.0, 100)
        args = [(16.0, FRESH), (150.0, FRESH), (0.0, FRESH), (90.0, FRESH)]
        args[stale] = (args[stale][0], False)
        b.sample(t + 1, *args)
        cruise(b, t + 1, 100)
        assert b.current()[0] == NO_BASIS, stale
    b = Basis()
    t = cruise(b, 0.0, 100)
    cruise(b, t + 4.0, 100)                        # a 5 s step
    assert b.current()[0] == NO_BASIS


def test_the_end_of_the_engine_run_clears_the_basis():
    c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0)
    c.tach(0.0, [(2400.0, True)])
    cruise(c.basis, 0.0, 130)
    assert c.basis.current()[0] == SETTLED
    for t in range(200, 212):
        c.tach(float(t), [(0.0, True)])
    assert c.running is False and c.basis.current()[0] == NO_BASIS


# ---- FUELDEST and FUELRNG on the basis ---------------------------------
def outputs(c, gs=GS, tas=TAS, dest=DEST, flow=(16.0, False, False, False)):
    out = c.outputs(flow, (40.0, False, False, False, True), gs, dest, tas)
    return out["FUELEST"], out["FUELRNG"], out["FUELDEST"]


def loaded(**basis):
    c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0, basis=Basis(**basis))
    ok(c, "1 SET 40", capacity=999.9)
    return c


def test_every_state_on_fuelest_has_one_bit():
    c = loaded(cruise_ff_gph=16.0, cruise_tas_kt=170.0)
    seen = set()
    seen.add(outputs(c, gs=None)[0][0])            # NO BASIS
    seen.add(outputs(c)[0][0])                     # PLANNED
    t = cruise(c.basis, 0.0, 130)
    seen.add(outputs(c)[0][0])                     # SETTLED
    cruise(c.basis, t, 1, vs=800.0)
    seen.add(outputs(c)[0][0])                     # HELD
    assert seen == {NO_BASIS, PLANNED, SETTLED, HELD}
    assert all(one_bit(s) for s in seen)


def test_no_basis_fails_both():
    est, rng, dest = outputs(loaded())
    assert est == (NO_BASIS, False, False, False)
    assert rng == (0.0, False, False, True) and dest == (0.0, False, False, True)


def test_planned_figures():
    est, rng, dest = outputs(loaded(cruise_ff_gph=16.0, cruise_tas_kt=170.0))
    assert est[0] == PLANNED
    # 0.1 gal/nm: 400 nm of range, 6 gal for the 60 nm to go.
    assert rng == (pytest.approx(400.0), False, False, False)
    assert dest == (pytest.approx(34.0), False, False, False)


def test_settled_figures_ignore_this_instants_flow_and_groundspeed():
    c = loaded()
    t = cruise(c.basis, 0.0, 130)
    cruise(c.basis, t, 1, flow=26.0, gs=90.0, vs=900.0)
    est, rng, dest = outputs(c, gs=(90.0,) + GS[1:], flow=(26.0, False, False, False))
    assert est[0] == HELD
    assert rng[0] == pytest.approx(40.0 * 150.0 / 16.0)
    assert dest[0] == pytest.approx(40.0 - 16.0 / 150.0 * 60.0)
    # GS failing does not fail a held basis's figures; it stops a new settle.
    assert not outputs(c, gs=GS[:3] + (True, True))[2][3]


def test_fueldest_fails_with_no_plan_or_fpldestdis_unwritten():
    c = loaded(cruise_ff_gph=16.0, cruise_tas_kt=170.0)
    assert outputs(c, dest=DEST[:5] + (False,))[2] == (0.0, False, False, True)
    assert outputs(c, dest=DEST[:4] + (False, True))[2][3]
    assert outputs(c, dest=None)[2][3]
    assert not outputs(c, dest=None)[1][3]         # FUELRNG needs no plan
