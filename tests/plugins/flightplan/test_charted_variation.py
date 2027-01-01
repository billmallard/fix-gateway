#  SPDX-License-Identifier: GPL-2.0-or-later
"""CRSVAR2 (fix-gateway#898): a coded course is made true with the variation
it was charted in.

A coded course is magnetic, in the variation the procedure was charted with.
The engine used to make it true with the live MAGVAR, so a final course, a
hold or a procedure turn was turned by the difference. Bill flew the KHKY ILS
RWY 24 on 2026-12-31 0.23 nm off the line through TAWBA and the runway: coded
241.0, charted at 6.0 W, live 7.8 W. FPLfCRSVAR carries the charted value on
the slot ("" none), and the engine uses it wherever it makes a coded course
true. Its outputs stay true plus the live MAGVAR, because the guidance
computer takes the live MAGVAR off again to fly them, so the HSI reads
241.0 + 1.8 there.

The records are FAA CIFP cycle 2613, public domain. The aircraft is
fixgw.sim's point mass, steered only by the engine's course and cross-track,
as a coupled autopilot is."""

import ast
import inspect

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.sim.aircraft import Aircraft, Performance, State

from .routes import load
from .test_procedure_turn import KHKY, _diff, _fly, _khky, _part

# The airport records (PA): magnetic variation in columns 52-56.
KHKY_PA = ("SUSAP KHKYK7AHKY     0     064YHN35442812W081232238W006001190         "
           "1800018000C    MNAR    HICKORY RGNL                  119052010")
KAST_PA = ("SUSAP KASTK1AAST     0     057YHN46092872W123524305E015000015         "
           "1800018000C    MNAR    ASTORIA RGNL                  245512401")
# KAST ILS RWY 26's final: JUNSA (FAF) and RW26, both CF 261.0.
KAST_FINAL = ("SUSAP KASTK1FI26   I      020JUNSAK1PC0E  F    CF IASTK1      0805013226100062PI  H "
              "0400004000            AST   K1D 0 DS   245812105",
              "SUSAP KASTK1FI26   I      030RW26 K1PG0GY M    CF IASTK1      0805000926100123PI    "
              "00068             -300          0 DS   245821808")
# KHKY ILS RWY 24's missed approach hold at BZM: HM, inbound 183.0, left turns.
KHKY_HM = ("SUSAP KHKYK7FI24   I      070BZM  K7D 0VE  L   HM                     1830T010    + 04000"
           "                           0 NS   119281406")

W = engine.Waypoint
TAWBA = (35.786575, -81.305625)
MIRTY = (35.82449167, -81.238075)
RW24 = (35.74498333, -81.37956111)
BZM = (35.86885278, -81.24052778)
JUNSA = (46.13840833, -123.57523611)
RW26 = (46.15850278, -123.86978333)
KHKY_LIVE = 7.8       # the live variation on Bill's flight
KHKY_CHARTED = "6.0"  # KHKY's PA record, and IHKY's station declination


def _pa_variation(record):
    """The PA record's variation, positive west as MAGVAR."""
    field = record[51:56]
    return (1.0 if field[0] == "W" else -1.0) * int(field[1:]) / 10.0


def test_the_records_are_coded_as_these_tests_fly_them():
    assert (_pa_variation(KHKY_PA), _pa_variation(KAST_PA)) == (6.0, -15.0)
    assert [(r[29:34].strip(), r[47:49], int(r[70:74]) / 10.0) for r in KAST_FINAL] == [
        ("JUNSA", "CF", 261.0), ("RW26", "CF", 261.0)]
    assert (KHKY_HM[29:34].strip(), KHKY_HM[47:49], KHKY_HM[43], int(KHKY_HM[70:74]) / 10.0) == (
        "BZM", "HM", "L", 183.0)


def _fly_final(fix, rwy, crs, crsvar, live, start_nm=10.0, line=None):
    """Fly the CF to fix and then the CF to rwy, from start_nm out on the
    line from the fix to the runway. Returns (act_leg, nm to the runway,
    nm right of line, FPLCRS) each second; line is fix -> rwy unless
    given."""
    line = line or (fix, rwy)
    route = [W("START", *geo.destination_point(*rwy, geo.bearing_deg(*rwy, *fix), start_nm + 5.0), pt="IF"),
             W("FAF", *fix, pt="CF", crs=crs, crsvar=crsvar, flags=engine.FLAG_FAF),
             W("RW", *rwy, pt="CF", crs=crs, crsvar=crsvar, flags=engine.FLAG_MAP)]
    e = engine.Engine()
    load(e, route, "T", 1)
    back = geo.bearing_deg(*rwy, *fix)
    lat, lon = geo.destination_point(*rwy, back, start_nm)
    ac = Aircraft(Performance(tas_kt=120.0), State(lat, lon, 3000.0, geo.wrap360(back + 180.0)))
    e.handle_command("1 ACT 2", (lat, lon, True))
    log = []
    for n in range(1000):
        s = ac.s
        out = e.update(s.lat, s.lon, s.gs_kt, live, True, None, None, 1000.0 + n)
        to_rwy = geo.distance_nm(s.lat, s.lon, *rwy)
        log.append((e.act_leg, to_rwy, geo.cross_track_nm(*line[0], *line[1], s.lat, s.lon), out["crs"]))
        if to_rwy < 0.3:
            return log
        ac.step(1.0, geo.wrap360(out["crs"] - live), out["xtk"], 3000.0)
    raise AssertionError("never reached the runway")


def _worst_on_final(log):
    return max(abs(r[2]) for r in log if r[0] == 3)


def test_khky_i24_flies_the_line_from_tawba_to_the_runway():
    # Live 7.8 W, charted 6.0 W: the CF to RW24 is the line into the
    # runway, to the whole degree the course is coded in (0.3 deg).
    log = _fly_final(TAWBA, RW24, 241.0, KHKY_CHARTED, KHKY_LIVE)
    assert _worst_on_final(log) < 0.02
    # The HSI reads the course true plus the live variation: 1.8 deg more
    # than the charted 241.
    assert _diff(log[-1][3], 241.0 + (KHKY_LIVE - 6.0)) == pytest.approx(0.0, abs=0.1)


def test_khky_i24_without_a_charted_variation_is_flown_as_before():
    # "" is today's engine: the course made true with the live 7.8 W, 0.1 nm
    # off the line by TAWBA, and the HSI reading the charted 241.
    log = _fly_final(TAWBA, RW24, 241.0, "", KHKY_LIVE)
    assert _worst_on_final(log) > 0.1
    assert _diff(log[-1][3], 241.0) == pytest.approx(0.0, abs=0.1)


def test_an_east_variation_airport_uses_its_charted_value():
    # KAST ILS 26, charted 15.0 E: 261.0 is 276.0 true, the line into RW26
    # measured here. The live value is set 2 deg away from the charted one,
    # as on 609 of the 2,272 finals CRSVAR1 measured. The line from JUNSA is
    # 0.3 deg off 276.0, the whole degree the course is coded in (0.07 nm at
    # JUNSA, 12.3 nm out), so it is judged from 1 nm past JUNSA, once the
    # aircraft has joined the coded course.
    live = -13.0
    line = (geo.destination_point(*RW26, 96.0, 20.0), RW26)

    def worst(crsvar):
        log = _fly_final(JUNSA, RW26, 261.0, crsvar, live, start_nm=16.0, line=line)
        return max(abs(r[2]) for r in log if r[0] == 3 and r[1] < 11.3), log[-1][3]

    off, crs = worst("-15.0")
    assert off < 0.01
    assert _diff(crs, 261.0 + (live + 15.0)) == pytest.approx(0.0, abs=0.1)
    # The live value would turn the course by 2 deg: 0.37 nm there.
    assert worst("")[0] > 0.3


def test_the_procedure_turn_uses_the_charted_value():
    # The PTURN1 flight of the KHKY procedure turn, with 6.0 W on the PI and
    # on the CFs it comes back in on. Every course of the turn is the
    # charted one made true with 6.0, so the HSI reads each 1.8 deg more.
    def route():
        r = _khky()
        for w in r:
            if w.pt in ("PI", "CF"):
                w.crsvar = KHKY_CHARTED
        return r

    shift = KHKY_LIVE - 6.0
    log = _fly(KHKY, route=route())
    assert [p for p in dict.fromkeys(r["phase"] for r in log)] == [
        engine.LEGPHASE_OUTBOUND, engine.LEGPHASE_PT_OUT, engine.LEGPHASE_PT_REVERSE, engine.LEGPHASE_PT_IN, None]
    for phase, course in ((engine.LEGPHASE_OUTBOUND, KHKY["outbound"]), (engine.LEGPHASE_PT_OUT, KHKY["coded"]),
                          (engine.LEGPHASE_PT_IN, KHKY["coded"] + 180.0), (None, KHKY["inbound"])):
        for r in _part(log, phase):
            assert abs(_diff(r["crs"], course + shift)) < 0.2, (phase, r["crs"])


def test_a_procedure_turn_across_a_restart_keeps_the_charted_value():
    def route():
        r = _khky()
        for w in r:
            if w.pt in ("PI", "CF"):
                w.crsvar = KHKY_CHARTED
        return r

    straight, restarted = _fly(KHKY, route=route()), _fly(KHKY, route=route(), persist_every=7)
    assert [r["crs"] for r in restarted] == pytest.approx([r["crs"] for r in straight], abs=0.05)


def _hold_route(crsvar):
    # The KHKY missed approach hold at BZM, flown from 6 nm south of it.
    # The record codes a 1 minute leg; 4 nm stands in for it.
    start = geo.destination_point(*BZM, 180.0, 6.0)
    return [W("START", *start, pt="IF"),
            W("BZM", *BZM, pt="HM", crs=183.0, crsvar=crsvar, dst=4.0, turn="L")]


def _fly_hold(crsvar, live=KHKY_LIVE):
    """Fly into the hold and once round it. Returns the (FPLCRS, position)
    of each second on the inbound leg of the circuit."""
    route = _hold_route(crsvar)
    e = engine.Engine()
    load(e, route, "T", 1)
    lat, lon = route[0].lat, route[0].lon
    ac = Aircraft(Performance(tas_kt=120.0), State(lat, lon, 4000.0, 0.0))
    e.handle_command("1 ACT 2", (lat, lon, True))
    seen, inbound = [], []
    for n in range(3000):
        s = ac.s
        out = e.update(s.lat, s.lon, s.gs_kt, live, True, None, None, 1000.0 + n)
        seen.append(e._leg_phase)
        if engine.LEGPHASE_TURN_IN in seen and e._leg_phase == engine.LEGPHASE_INBOUND:
            inbound.append((out["crs"], (s.lat, s.lon)))
        elif inbound:
            return inbound
        ac.step(1.0, geo.wrap360(out["crs"] - live), out["xtk"], 4000.0)
    raise AssertionError("the hold's circuit never ended")


def test_a_hold_is_flown_on_its_charted_inbound_course():
    inbound_true = 183.0 - 6.0
    inbound = _fly_hold(KHKY_CHARTED)
    # Established: the last 1.5 nm to the fix.
    late = [(c, p) for c, p in inbound if geo.distance_nm(*p, *BZM) < 1.5]
    assert late
    assert all(abs(_diff(c, inbound_true + KHKY_LIVE)) < 0.2 for c, _ in late)
    back = geo.destination_point(*BZM, inbound_true + 180.0, 5.0)
    assert all(abs(geo.cross_track_nm(*back, *BZM, *p)) < 0.02 for _, p in late)


def test_a_hold_without_a_charted_variation_is_flown_as_before():
    late = [(c, p) for c, p in _fly_hold("") if geo.distance_nm(*p, *BZM) < 1.5]
    assert late and all(abs(_diff(c, 183.0)) < 0.2 for c, _ in late)


def test_the_hold_entry_is_picked_from_the_charted_inbound_course():
    # Between 175.2 (the course made true with 7.8) and 177.0 (with 6.0)
    # lies an arrival for which the two give different entries; the engine
    # names the charted one's.
    charted, live_true = 183.0 - 6.0, 183.0 - KHKY_LIVE
    differ = [a / 10.0 for a in range(3600)
              if engine.hold_entry(charted, "L", a / 10.0) != engine.hold_entry(live_true, "L", a / 10.0)]
    # The middle of each run of them, clear of the sector boundaries.
    runs = [[differ[0]]]
    for a in differ[1:]:
        if a - runs[-1][-1] > 0.15:
            runs.append([])
        runs[-1].append(a)
    assert len(runs) >= 2
    for arrival in (run[len(run) // 2] for run in runs):
        start = geo.destination_point(*BZM, arrival + 180.0, 6.0)
        e = engine.Engine()
        load(e, [W("START", *start, pt="IF"), W("BZM", *BZM, pt="HM", crs=183.0, crsvar=KHKY_CHARTED, dst=4.0,
                                                 turn="L")], "T", 1)
        e.handle_command("1 ACT 2", (start[0], start[1], True))
        out = e.update(*start, 120.0, KHKY_LIVE, True, None, None, 1000.0)
        assert out["hold_ent"] == engine.hold_entry(charted, "L", arrival), arrival


@pytest.mark.parametrize("bad", ["6,0", "W006", "180.5", "-181", "nan", "inf", " ", "6.0 W"])
def test_a_variation_the_engine_cannot_read_rejects_the_route(bad):
    e = engine.Engine()
    good = [W("MIRTY", *MIRTY, pt="IF"), W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar="6.0")]
    load(e, good, "GOOD", 1)
    with pytest.raises(engine.RouteRejected, match="^BADVAR CF TAWBA$"):
        load(e, [good[0], W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar=bad)], "BAD", 2)
    assert e.route_name == "GOOD"


def test_zero_is_a_variation_not_none():
    # The agonic line's airports are coded E0000: 0.0 is their value, and
    # the live MAGVAR is not used in its place.
    fix, rwy = (41.0, -90.0), (41.0, -90.1)
    log = _fly_final(fix, rwy, geo.bearing_deg(*fix, *rwy), "0.0", 2.0, start_nm=6.0)
    assert _worst_on_final(log) < 0.01


def test_an_edit_that_changes_only_the_variation_changes_the_leg():
    # The course flown is the coded one and its variation together, so a
    # commit that gives the active CF another variation is another leg
    # (HOLDFIX0), as one that changes its course is.
    a = W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar="6.0")
    assert engine._same_leg(a, W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar="6.0"))
    assert not engine._same_leg(a, W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar=""))
    assert engine._same_leg(a, W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar="6"))


def test_the_saved_plan_keeps_the_variation():
    e = engine.Engine()
    load(e, [W("MIRTY", *MIRTY, pt="IF"), W("TAWBA", *TAWBA, pt="CF", crs=241.0, crsvar="6.0")], "T", 1)
    restored = engine.Engine()
    restored.restore_from_dict(e.to_persisted_dict())
    assert [w.crsvar for w in restored.route] == ["", "6.0"]
    # A file from before CRSVAR2 has none.
    d = e.to_persisted_dict()
    for w in d["route"]:
        del w["crsvar"]
    restored.restore_from_dict(d)
    assert [w.crsvar for w in restored.route] == ["", ""]



def _live_variation_subtractions(source, allowed=("_obs_anchor",)):
    """(function, line) of each `x - magvar_deg` / `x - self._cycle_magvar_deg`
    outside the allowed functions."""
    def live(node):
        return ((isinstance(node, ast.Name) and node.id == "magvar_deg")
                or (isinstance(node, ast.Attribute) and node.attr == "_cycle_magvar_deg"))

    found = set()
    for fn in ast.walk(ast.parse(source)):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name not in allowed:
            found |= {(fn.name, n.lineno) for n in ast.walk(fn)
                      if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Sub) and live(n.right)}
    return sorted(found)


def test_every_coded_course_is_made_true_in_one_place():
    # A site that subtracts the live variation itself is the defect this
    # item fixes, missed: only course_true makes a coded course true. The
    # OBS anchor keeps the live variation, because the pilot set that course.
    assert _live_variation_subtractions(inspect.getsource(engine)) == []
    # The check finds such a site, and the OBS anchor's.
    bad = "class E:\n    def _hold(self, w):\n        return w.crs - self._cycle_magvar_deg\n"
    assert _live_variation_subtractions(bad) == [("_hold", 3)]
    assert [f for f, _ in _live_variation_subtractions(inspect.getsource(engine), allowed=())] == ["_obs_anchor"]
