#  SPDX-License-Identifier: GPL-2.0-or-later
"""PTURN1: a PI leg is the charted 45/180 procedure turn.

ARINC 424 codes a PI with the OUTBOUND course of its 45 deg leg (the charted
"106" of 106/286), the direction of the 180 that follows, and the "remain
within" distance. FAA-H-8083-16B ch. 6: it "includes outbound leg followed by
a left or right turn and 180 course reversal to intercept the next leg". The
engine used to read the course as the inbound one, and on the KHKY ILS RWY 24
flew from TAWBA toward the airport (Bill, X-Plane, 2026-12-31).

The expected courses and sides below are the chart's, not the engine's. The
aircraft is fixgw.sim's point mass, steered only by the engine's course and
cross-track, as a coupled autopilot is."""

import math

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.sim.aircraft import Aircraft, Performance, State

from .routes import load

# FAA CIFP cycle 2605, public domain; the same coding as cycle 2613.
KHKY_PI_RECORD = ("SUSAP KHKYK7FI24   ABZM   030TAWBAK7PC0EE AL   PI IHKYK7      "
                  "0614005610640100PI  + 03400                           0 NS   104512110")
W = engine.Waypoint
BZM = (35.86885278, -81.24052778)
TAWBA = (35.786575, -81.305625)
MIRTY = (35.82449167, -81.238075)
RW24 = (35.74498333, -81.37956111)
SSI = (31.05051389, -81.44596389)
MAVNK = (31.06988889, -81.43320833)


def _khky(mirty=False):
    """ILS RWY 24 via BZM. mirty: with the common route's IF between the
    turn and the final, as pyEfis loads it before PTURN2."""
    return [W("BZM", *BZM, pt="IF"),
            W("TAWBA", *TAWBA, pt="TF"),
            W("TAWBA", *TAWBA, pt="PI", crs=106.4, dst=10.0, turn="L", alt="+3400", flags=engine.FLAG_IAF),
            *([W("MIRTY", *MIRTY, pt="IF")] if mirty else []),
            W("TAWBA", *TAWBA, pt="CF", crs=241.0, flags=engine.FLAG_FAF),
            W("RW24", *RW24, pt="CF", crs=241.0, flags=engine.FLAG_MAP)]


def _09j():
    """09J VOR-A via SSI: a right 180, so the 45 deg leg is to the left."""
    start = geo.destination_point(*SSI, 300.0, 12.0)
    return [W("START", *start, pt="IF"),
            W("SSI", *SSI, pt="PI", crs=172.1, dst=10.0, turn="R", flags=engine.FLAG_IAF),
            W("SSI", *SSI, pt="CF", crs=37.1, flags=engine.FLAG_FAF),
            W("MAVNK", *MAVNK, pt="CF", crs=37.1, flags=engine.FLAG_MAP)]


KHKY = dict(route=_khky, fix=TAWBA, slot=3, magvar=7.8, outbound=61.0, coded=106.4, inbound=241.0, turn="L")
NINEJ = dict(route=_09j, fix=SSI, slot=2, magvar=6.0, outbound=217.1, coded=172.1, inbound=37.1, turn="R")
CASES = [pytest.param(KHKY, id="KHKY-I24-L"), pytest.param(NINEJ, id="09J-VOR-A-R")]


def _diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def _fly(case, tas=120.0, wind=(0.0, 0.0), route=None, persist_every=None, dt=1.0):
    """Fly the route from its first fix until the slot after the PI has been
    flown to its fix. One dict a step, from the PI's start on."""
    route = route or case["route"]()
    e = engine.Engine()
    load(e, route, "T", 1)
    lat, lon = route[0].lat, route[0].lon
    hdg = geo.bearing_deg(lat, lon, route[1].lat, route[1].lon)
    ac = Aircraft(Performance(tas_kt=tas), State(lat, lon, 4000.0, hdg), *wind)
    e.handle_command("1 ACT 2", (lat, lon, True))
    log = []
    for n in range(3000):
        s = ac.s
        if persist_every and n % persist_every == 0:
            d, e = e.to_persisted_dict(), engine.Engine()
            e.restore_from_dict(d)
        out = e.update(s.lat, s.lon, s.gs_kt, case["magvar"], True, None, None, 1000.0 + n * dt)
        if e.act_leg > case["slot"] + 1:
            return log
        if e._leg_phase in engine.LEGPHASES_PT or log:
            brg = geo.bearing_deg(*case["fix"], s.lat, s.lon)
            d = geo.distance_nm(*case["fix"], s.lat, s.lon)
            a = math.radians(brg + case["magvar"] - case["outbound"])
            log.append(dict(phase=e._leg_phase, act=e.act_leg, crs=out["crs"], xtk=out["xtk"], ann=out["phase"],
                            dist=d, along=d * math.cos(a), right=d * math.sin(a), track=s.track_true))
        ac.step(dt, geo.wrap360(out["crs"] - case["magvar"]), out["xtk"], 4000.0)
    raise AssertionError("the procedure turn never finished")


def _part(log, phase):
    return [r for r in log if r["phase"] == phase]


def test_the_khky_record_is_coded_as_these_tests_fly_it():
    r = KHKY_PI_RECORD
    assert (r[47:49], r[43], int(r[70:74]) / 10.0, int(r[74:78]) / 10.0) == ("PI", "L", 106.4, 10.0)


@pytest.mark.parametrize("case", CASES)
def test_the_courses_are_the_charted_ones_in_order(case):
    log = _fly(case)
    order = list(dict.fromkeys(r["phase"] for r in log))
    assert order == [engine.LEGPHASE_OUTBOUND, engine.LEGPHASE_PT_OUT, engine.LEGPHASE_PT_REVERSE,
                     engine.LEGPHASE_PT_IN, None]
    for phase, course in ((engine.LEGPHASE_OUTBOUND, case["outbound"]), (engine.LEGPHASE_PT_OUT, case["coded"]),
                          (engine.LEGPHASE_PT_IN, case["coded"] + 180.0), (None, case["inbound"])):
        for r in _part(log, phase):
            assert abs(_diff(r["crs"], course)) < 0.2, (phase, r["crs"])
    assert {r["ann"] for r in log if r["act"] == case["slot"]} == {"PTURN"}


@pytest.mark.parametrize("case", CASES)
def test_the_reversal_turns_the_coded_way_on_the_maneuvering_side(case):
    log = _fly(case)
    sign = 1.0 if case["turn"] == "R" else -1.0
    rev = _part(log, engine.LEGPHASE_PT_REVERSE)
    turned = sum(_diff(b["track"], a["track"]) for a, b in zip(rev, rev[1:]))
    assert turned * sign > 150.0
    # A left 180 is flown right of the outbound course, and the reverse.
    assert all(r["right"] * sign < 0.0 for r in rev)


@pytest.mark.parametrize("case", CASES)
def test_it_joins_the_leg_to_the_same_fix_at_the_intercept(case):
    log = _fly(case)
    joined = next(r for r in log if r["act"] == case["slot"] + 1)
    assert joined["along"] > 2.0          # out from the fix, not at it
    last = log[-1]
    assert abs(last["right"]) < 0.05 and abs(last["xtk"]) < 0.05   # established at the fix


@pytest.mark.parametrize("wind", [(0.0, 0.0), (60.0, 25.0), (240.0, 25.0), (330.0, 25.0)])
@pytest.mark.parametrize("tas", [80.0, 120.0, 160.0, 200.0])
@pytest.mark.parametrize("case", CASES)
def test_it_stays_inside_the_coded_distance_and_is_never_flown_toward_the_airport(case, tas, wind):
    log = _fly(case, tas=tas, wind=wind)
    assert max(r["dist"] for r in log) < 10.0
    # The turn from the arrival onto the outbound course overshoots the fix by
    # its own diameter at most.
    assert min(r["along"] for r in log) > -(2.0 * tas / 188.5 + 0.5)
    assert abs(log[-1]["right"]) < 0.1


# 5 nm is charted only for Category A and helicopters (FAA-H-8083-16B ch. 4);
# a turn at 200 kt does not fit it.
@pytest.mark.parametrize("dst,tas", [(5.0, 90.0), (5.0, 120.0), (5.0, 150.0), (10.0, 90.0), (10.0, 120.0),
                                     (10.0, 200.0), (15.0, 120.0), (15.0, 200.0)])
def test_the_planned_turn_fits_the_coded_distance(dst, tas):
    route = _khky()
    route[2].dst = dst
    e = engine.Engine()
    load(e, route, "T", 1)
    e.act_leg, e._pt_gs_kt = 3, tas
    p = e._pt_points(route[2], 7.8)
    points = [p[k] for k in ("turn_start", "reverse_start", "reverse_end", "intercept")]
    # The half circle flown: 106.4 turning left to 286.4, so its far side from
    # the start is toward 106.4.
    c = p["center"]
    points += [engine.Point(*geo.destination_point(c.lat, c.lon, 106.4 - 7.8 + off, p["radius"]))
               for off in range(-90, 91, 5)]
    assert max(geo.distance_nm(*TAWBA, q.lat, q.lon) for q in points) < dst
    assert geo.distance_nm(*TAWBA, p["turn_start"].lat, p["turn_start"].lon) <= tas / 30.0 + 0.01


def test_a_coded_distance_too_short_for_any_turn_still_flies_one():
    # KVDI I25 codes 1.0 nm. The smallest turn is flown, not a broken one.
    route = _khky()
    route[2].dst = 1.0
    log = _fly(KHKY, route=route)
    assert max(r["dist"] for r in log) < 5.0
    assert abs(log[-1]["right"]) < 0.1


def test_with_another_fix_next_it_comes_back_to_its_own_fix_on_the_final_course():
    # Until the loader drops MIRTY (PTURN2), the slot after the turn is not
    # the final: the inbound course is still the final's, 241.
    log = _fly(KHKY, route=_khky(mirty=True))
    inbound = _part(log, engine.LEGPHASE_INBOUND)
    assert inbound and all(abs(_diff(r["crs"], 241.0)) < 0.2 for r in inbound)
    assert min(r["dist"] for r in inbound) < 0.1


@pytest.mark.parametrize("out_nm,tas", [(3.8, 120.0), (6.5, 120.0), (6.5, 90.0), (4.0, 200.0)])
def test_a_next_leg_to_a_fix_on_the_outbound_side_is_joined_outside_it(out_nm, tas):
    # KCHS VORDME 33: the PI is at the VOR on the field and the next leg is to
    # BEVLY, 3.8 nm out. Flying back to the PI's fix first would pass the FAF
    # and the runway. In cycle 2613, 110 of the 985 PI legs are like this.
    y = geo.destination_point(*TAWBA, 61.0 - 7.8, out_nm)
    route = _khky()
    route[3:4] = [W("Y", *y, pt="CF", crs=241.0, flags=engine.FLAG_FAF)]
    log = _fly(KHKY, tas=tas, route=route)
    assert not _part(log, engine.LEGPHASE_INBOUND)
    joined = next(r for r in log if r["act"] == 4)
    assert joined["along"] > out_nm
    assert abs(log[-1]["along"] - out_nm) < 0.3 and abs(log[-1]["right"]) < 0.15
    assert max(r["dist"] for r in log) < 10.0


def test_a_next_leg_past_the_turns_own_fix_waits_for_that_fix():
    route = _khky()
    del route[3]                     # PI TAWBA, then CF RW24
    route[3].flags = 0               # the MAP never sequences; this flight has to end
    route.append(W("END", *geo.destination_point(*RW24, 233.0, 10.0)))
    log = _fly(KHKY, route=route)
    inbound = _part(log, engine.LEGPHASE_INBOUND)
    assert inbound and min(r["dist"] for r in inbound) < 0.1


@pytest.mark.parametrize("turn,coded,inbound", [("L", 106.4, 241.4), ("R", 172.1, 37.1)])
def test_with_no_final_course_the_coded_offset_gives_the_inbound_course(turn, coded, inbound):
    e = engine.Engine()
    pi = W("X", *TAWBA, pt="PI", crs=coded, dst=10.0, turn=turn)
    load(e, [W("A", *BZM), pi, W("B", *RW24)], "T", 1)
    e.act_leg = 2
    assert e._pt_inbound_mag(pi) == pytest.approx(inbound)


def test_a_restart_mid_turn_flies_the_same_turn():
    a, b = _fly(KHKY), _fly(KHKY, persist_every=20)
    assert len(a) == len(b)
    assert max(abs(x["along"] - y["along"]) + abs(x["right"] - y["right"]) for x, y in zip(a, b)) < 1e-6
