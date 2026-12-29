"""Unit tests for fixgw.plugins.flightplan.engine.Engine -- the flight-plan
navigation engine's pure-Python core (FP2, fix-gateway#23).

Spec: makerplane/briefs/flight_plan_plan.md section 3.3 (the maos-workspace
repo), Appendix C. Bill's ruling of 2026-09-08: CDI scaling is the full
DO-229 lateral behaviour including the approach phase -- there is no
VFR-advisory mode.
"""

import math

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine

from .routes import hold_circuit_points, load

# A hold is built on WGS-84 and its course read on the sphere between the
# points it was built with (AER-4218): within 0.193 deg of the coded course,
# the worst case being here at the equator.
HOLD_CRS_DEG = 0.2


def wp(id, lat, lon, type=engine.TYPE_UNKNOWN, flags=0):
    return engine.Waypoint(id, lat, lon, type, flags=flags)


def nm_to_deg_lon(nm):
    # Along the equator, for building synthetic straight-line routes.
    return nm / geo.distance_nm(0.0, 0.0, 0.0, 1.0)


# ---------------------------------------------------------------------------
# Turn anticipation table (spec section 3.3)
# ---------------------------------------------------------------------------

# TURN1 (AER-4759): a fly-by turn is sized from a nominal 15 deg bank, the
# Garmin guides' figure: R = GS^2 / (68625.4 tan 15), 0.783 nm at 120 kt,
# flown at 120 / 3600 / 0.783 rad/s = 2.439 deg/s. Standard rate (0.637 nm,
# 3 deg/s) until then. Holds keep standard rate (AIM 5-3-8).
R_120 = 0.7831
RATE_120 = 2.4389


@pytest.mark.parametrize(
    "gs,delta,expected",
    [
        (120, 90, 0.783),
        (90, 90, 0.441),
        (120, 45, 0.324),
        (150, 120, 2.119),
    ],
)
def test_turn_anticipation_table(gs, delta, expected):
    assert engine.turn_anticipation_nm(gs, delta) == pytest.approx(expected, abs=1e-3)


def test_turn_anticipation_is_r_tan_half_the_turn_with_no_120_deg_cap():
    # TURN2 (AER-4760): the 120 deg cap is gone. A turn over 120 deg is
    # flown as a fly-over, so the engine never anticipates one, and a cap
    # here only hid that. 150 deg at 120 kt: 0.783 tan 75 = 2.923 nm.
    assert engine.turn_anticipation_nm(120, 150) == pytest.approx(2.923, abs=1e-3)
    assert engine.turn_anticipation_nm(150, 170) == pytest.approx(5.0)


def test_turn_anticipation_has_no_floor_and_a_5nm_cap():
    # AER-4675: no 0.1 nm floor -- a straight-through fix has nothing to
    # anticipate. The floor made it sequence 0.1 nm early at every one.
    assert engine.turn_anticipation_nm(120, 0) == 0.0
    assert engine.turn_anticipation_nm(1, 1) == pytest.approx(4.75e-7, rel=1e-2)
    assert engine.turn_anticipation_nm(100000, 120) == pytest.approx(5.0)


def test_turn_anticipation_takes_its_bank_from_the_config():
    # 25 deg at 120 kt: R = 14400 / (68625.4 tan 25) = 0.450 nm.
    assert engine.turn_anticipation_nm(120, 90, 25.0) == pytest.approx(0.450, abs=1e-3)
    assert engine.Engine().turn_bank_deg == 15.0
    assert engine.Engine({"turn_bank_deg": 25.0}).turn_bank_deg == 25.0


def test_hold_turns_stay_standard_rate_up_to_25_deg_of_bank():
    # AIM 5-3-8: holding turns at 3 deg/s or 25 deg of bank (flight
    # director), whichever needs less bank -- not the fly-by 15 deg. At
    # 120 kt standard rate is the lesser bank (18 deg); at 200 kt it would
    # take 28.6 deg, so the 25 deg radius, 40000 / (68625.4 tan 25), applies.
    assert engine.hold_turn_radius_nm(120) == pytest.approx(120 / 188.5, abs=1e-4)
    assert engine.hold_turn_radius_nm(200) == pytest.approx(1.2500, abs=1e-3)


# ---------------------------------------------------------------------------
# A synthetic straight-line 3/4-waypoint track: sequencing, TO/FROM, DTO,
# DTOX, SUSP.
# ---------------------------------------------------------------------------


def straight_route(n=4, spacing_nm=60.04):
    step = nm_to_deg_lon(spacing_nm)
    names = ["A", "B", "C", "D", "E"]
    return [wp(names[i], 0.0, i * step) for i in range(n)]


def test_collinear_fix_changes_course_and_waypoint_together_at_the_fix():
    # AER-4675: a straight-through fix has no turn, so d_ta is 0 and both
    # events -- the course change and the waypoint sequence -- happen at the
    # fix. With the old 0.1 nm floor this sequenced 0.05 nm before B.
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    ack, msg = e.handle_command("1 ACT 2", (0.0, 0.0, True))
    assert ack == 1
    assert e.mode == "LEG" and e.act_leg == 2

    b_lon = route[1].lon
    # First cycle also posts the once-per-activation "no accuracy source"
    # message (no integrity_key data supplied here) -- consume it before
    # asserting on sequencing-specific messages below.
    e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 999.0)

    # 0.05 nm (1.5 s at 120 kt) before B, a bit off track: still B's leg.
    out = e.update(0.001, b_lon - nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["wp_name"] == "B"
    assert out["tf"] == engine.TF_TO
    assert out["crs"] == pytest.approx(90.0, abs=0.01)
    assert out.get("msg") is None

    # 0.01 nm past B: sequenced to C.
    out = e.update(0.001, b_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 3
    assert out["wp_from"] == "B"
    assert out["wp_name"] == "C"
    assert out["tf"] == engine.TF_TO
    assert out["crs"] == pytest.approx(90.0, abs=0.01)
    assert out.get("msg") == "SEQ B -> C"


def test_sequencing_abeam_backstop_when_atd_goes_negative():
    # A very large course change (delta capped 120) still sequences once atd
    # goes negative even if the aircraft blew through the turn-anticipation
    # window (e.g. autopilot overshoot) -- the "or when the along-track
    # distance goes negative" backstop.
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(60.04)), wp("C", 5.0, nm_to_deg_lon(60.04))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    # Fly straight past B without ever entering the (small) d_ta window from
    # the previous cycle's position -- simulate a coarse timestep landing
    # just past the waypoint.
    out = e.update(0.0, route[1].lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert out.get("msg") == "SEQ B -> C"


def _turn_route(b_flags=0):
    # A -> B east, then a 90 degree left turn to C: 0.783 nm of anticipation
    # at 120 kt if B is flown fly-by.
    b_lon = nm_to_deg_lon(60.04)
    return [wp("A", 0.0, 0.0), wp("B", 0.0, b_lon, flags=b_flags), wp("C", 1.0, b_lon)]


@pytest.mark.parametrize("b_flags,turned_crs", [(0, 0.0), (engine.FLAG_FLYOVER, 90.0)])
def test_coded_flyover_fix_is_not_turn_anticipated(b_flags, turned_crs):
    # fix-gateway#44: FPLfFLAGS 0x01 is fly-over -- abeam-only. The fly-by
    # row is the control: same route,
    # same position, inside its 0.783 nm d_ta, where the course has turned
    # to C's leg (AER-4675: the waypoint waits for the bisector).
    e = engine.Engine()
    route = _turn_route(b_flags)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, route[1].lon - nm_to_deg_lon(0.3), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["crs"] == pytest.approx(turned_crs, abs=0.01)


def _left_turn_route(turn_deg):
    # A -> B east, then a turn_deg left turn at B to C, 10 nm on.
    b_lon = nm_to_deg_lon(60.04)
    c_lat, c_lon = geo.destination_point(0.0, b_lon, geo.wrap360(90.0 - turn_deg), 10.0)
    return [wp("A", 0.0, 0.0), wp("B", 0.0, b_lon), wp("C", c_lat, c_lon)]


@pytest.mark.parametrize("turn_deg", [121.0, 150.0, 179.0])
def test_flyby_turn_over_120_deg_is_flown_as_a_flyover(turn_deg):
    # TURN2 (AER-4760, Bill's card 2026-11-04): row 3 of brief 3.3.1. The
    # turn is not anticipated: 0.5 nm before B the course is still A->B's,
    # inside the 1.356 nm (120 deg at 120 kt) where it used to turn. Abeam
    # B it sequences, and the needle is from the B->C line, as at a coded
    # fly-over fix.
    e = engine.Engine()
    route = _left_turn_route(turn_deg)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b, c = route[1], route[2]
    out = e.update(0.0, b.lon - nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["crs"] == pytest.approx(90.0, abs=0.01)
    assert e._turn_arc is None
    lat, lon = 0.0, b.lon + nm_to_deg_lon(0.01)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 3 and out["wp_name"] == "C"
    assert out["crs"] == pytest.approx(geo.bearing_deg(lat, lon, c.lat, c.lon), abs=0.1)
    assert out["xtk"] == pytest.approx(geo.cross_track_nm(b.lat, b.lon, c.lat, c.lon, lat, lon), abs=1e-9)


def test_flyby_turn_just_under_120_deg_is_still_anticipated():
    # The control for the test above: up to 120 deg is row 2, a fly-by.
    # (A route built at exactly 120 measures 120 + 1.5e-11 on the sphere.)
    e = engine.Engine()
    route = _left_turn_route(119.9)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, route[1].lon - nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["crs"] == pytest.approx(330.1, abs=0.1)
    assert e._turn_arc is not None


def test_a_150_deg_turn_flown_through_shows_the_overshoot_not_a_tight_arc():
    # TURN2: what the pilot sees. Until TURN2 the turn started 1.356 nm
    # before B and the needle was measured from an arc of 0.46 R_turn,
    # which the aircraft does not fly. Now it reaches B on A->B, turns at
    # 3 deg/s, and rolls out R (1 - cos 150) = 1.19 nm (R = 120/188.5)
    # outside the B->C line, which the needle shows.
    e = engine.Engine()
    route = _left_turn_route(150.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    e.update(0.0, b.lon - nm_to_deg_lon(3.0), 120.0, 0.0, True, None, None, 999.0)  # posts NO INTEGRITY DATA

    rows = _fly_turn(e, 0.0, b.lon - nm_to_deg_lon(3.0), 1000.0, 150.0)
    before = [r[3] for r in rows if r[3]["act_leg"] == 2]
    after = [r[3] for r in rows if r[3]["act_leg"] == 3]
    assert before and after
    assert all(out["crs"] == pytest.approx(90.0, abs=0.01) for out in before)
    assert all(abs(out["xtk"]) < 0.01 for out in before)
    r_rate = 120.0 / 188.5
    assert max(out["xtk"] for out in after) == pytest.approx(r_rate * (1 - math.cos(math.radians(150.0))), abs=0.03)


def _fly_hand_turn(e, lat, lon, t0, turn_at_lon, turn_deg, seconds, gs_kt=120.0, dt=0.25, rate_deg_s=3.0):
    """Fly east from (lat, lon), ignoring the engine (hand-flown, or HDG
    mode): at turn_at_lon turn left at rate_deg_s through turn_deg, then
    fly straight. Returns one (t, lat, lon, out) per cycle."""
    hdg, turned = 90.0, 0.0
    rows = []
    t = t0
    while t < t0 + seconds:
        out = e.update(lat, lon, gs_kt, 0.0, True, None, None, t)
        rows.append((t, lat, lon, out))
        if lon >= turn_at_lon and turned < turn_deg:
            step = min(rate_deg_s * dt, turn_deg - turned)
            hdg, turned = geo.wrap360(hdg - step), turned + step
        lat, lon = geo.destination_point(lat, lon, hdg, gs_kt * dt / 3600.0)
        t += dt
    return rows


@pytest.mark.parametrize("turn_deg", [150.0, 179.0])
def test_a_reversal_turned_back_short_sequences_past_its_closest_approach(turn_deg):
    # TURN2b (AER-5324, Bill's card 2026-11-12): row 3 sequences abeam the
    # fix, and an aircraft that turns back 1 nm short never gets abeam.
    # Until TURN2b the engine stayed on B for good. It now sequences once
    # the distance to B has opened REVERSAL_PASSED_NM past its closest
    # approach, which is inside the lead a fly-by turn would take.
    e = engine.Engine()
    route = _left_turn_route(turn_deg)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    a, b = route[0], route[1]
    rows = _fly_hand_turn(e, 0.0, b.lon - nm_to_deg_lon(3.0), 1000.0, b.lon - nm_to_deg_lon(1.0), turn_deg, 180.0)
    seq = next(i for i, r in enumerate(rows) if r[3]["act_leg"] == 3)
    dist = [geo.distance_nm(lat, lon, b.lat, b.lon) for _, lat, lon, _ in rows]
    closest = min(dist[:seq])
    assert rows[seq][3]["wp_name"] == "C"
    assert all(geo.along_track_distance_to_waypoint_nm(a.lat, a.lon, b.lat, b.lon, lat, lon) > 0.0
               for _, lat, lon, _ in rows)  # never abeam B
    assert closest <= engine.turn_anticipation_nm(120.0, turn_deg)
    assert dist[seq] >= closest + engine.REVERSAL_PASSED_NM
    assert dist[seq - 1] < closest + engine.REVERSAL_PASSED_NM
    assert all(r[3]["act_leg"] == 3 for r in rows[seq:])


def test_the_same_turn_back_at_a_coded_flyover_fix_does_not_sequence():
    # Row 4 is unchanged: a coded fly-over fix must be overflown, so an
    # aircraft that turns back short of it is still guided back to it.
    e = engine.Engine()
    route = _left_turn_route(150.0)
    route[1] = wp("B", route[1].lat, route[1].lon, flags=engine.FLAG_FLYOVER)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    rows = _fly_hand_turn(e, 0.0, b.lon - nm_to_deg_lon(3.0), 1000.0, b.lon - nm_to_deg_lon(1.0), 150.0, 180.0)
    assert all(r[3]["act_leg"] == 2 for r in rows)


def test_straight_flight_off_course_past_a_reversal_fix_still_sequences_abeam():
    # In straight flight the closest approach to the fix is the abeam
    # point, so the TURN2b trigger never fires before abeam does.
    e = engine.Engine()
    route = _left_turn_route(150.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    off = -0.5 / 60.0  # 0.5 nm right of A->B, away from the turn
    rows = _fly_hand_turn(e, off, b.lon - nm_to_deg_lon(3.0), 1000.0, b.lon + 1.0, 0.0, 120.0)
    seq = next(i for i, r in enumerate(rows) if r[3]["act_leg"] == 3)
    assert rows[seq - 1][2] < b.lon <= rows[seq][2]


def test_an_orbit_outside_the_turns_lead_does_not_sequence_a_reversal_fix():
    # The trigger is gated on the lead a fly-by turn would take (2.92 nm
    # at 150 deg and 120 kt). A 360 flown 5 nm before B comes no nearer.
    e = engine.Engine()
    route = _left_turn_route(150.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    rows = _fly_hand_turn(e, 0.0, b.lon - nm_to_deg_lon(8.0), 1000.0, b.lon - nm_to_deg_lon(5.0), 360.0, 150.0)
    assert all(r[3]["act_leg"] == 2 for r in rows)


def _fly_turn(e, lat, lon, t0, seconds, gs_kt=120.0, dt=0.25, rate_deg_s=3.0):
    """Fly an aircraft that steers onto the engine's FPLCRS at up to
    rate_deg_s, from (lat, lon) heading east. Returns one (t, lat, lon,
    out) per cycle."""
    hdg = 90.0
    rows = []
    t = t0
    while t < t0 + seconds:
        out = e.update(lat, lon, gs_kt, 0.0, True, None, None, t)
        rows.append((t, lat, lon, out))
        turn = (out["crs"] - hdg + 180.0) % 360.0 - 180.0
        hdg = geo.wrap360(hdg + max(-rate_deg_s * dt, min(rate_deg_s * dt, turn)))
        lat, lon = geo.destination_point(lat, lon, hdg, gs_kt * dt / 3600.0)
        t += dt
    return rows


def test_flyby_turn_changes_track_at_turn_start_and_waypoint_at_the_bisector():
    # AER-4675 (Bill's ruling on AER-4671): a 90 deg fly-by at 120 kt. The
    # desired track moves to the B->C leg at turn start, d_ta = 0.783 nm
    # before B. The waypoint stays B -- name, distance, TO, active leg and
    # the map's FROM anchor -- until the turn bisector, half the turn later:
    # 45 deg at 2.439 deg/s = 18.45 s. Before AER-4675 both changed at turn
    # start. _fly_turn turns at full rate from turn start, with no roll-in, so
    # the engine here has no roll-in lead (ROLLIN1; test_roll_in_lead.py).
    e = engine.Engine({"roll_rate_dps": 0})
    route = _turn_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    e.update(0.0, b.lon - nm_to_deg_lon(3.0), 120.0, 0.0, True, None, None, 999.0)  # posts NO INTEGRITY DATA

    rows = _fly_turn(e, 0.0, b.lon - nm_to_deg_lon(3.0), 1000.0, 120.0, rate_deg_s=RATE_120)
    i_turn = next(i for i, r in enumerate(rows) if r[3]["crs"] < 45.0)
    i_seq = next(i for i, r in enumerate(rows) if r[3]["act_leg"] == 3)
    t_turn, lat_turn, lon_turn, _ = rows[i_turn]
    t_seq, lat_seq, lon_seq, seq_out = rows[i_seq]

    # Turn start: 0.783 nm before B, within one 0.25 s step (0.008 nm).
    assert geo.distance_nm(lat_turn, lon_turn, b.lat, b.lon) == pytest.approx(R_120, abs=0.01)
    # The waypoint changes 18.45 s later, at the bisector, R(sqrt 2 - 1) from B.
    assert t_seq - t_turn == pytest.approx(18.45, abs=0.5)
    assert geo.distance_nm(lat_seq, lon_seq, b.lat, b.lon) == pytest.approx(R_120 * (2 ** 0.5 - 1), abs=0.02)
    assert seq_out["wp_name"] == "C" and seq_out["wp_from"] == "B"
    assert seq_out.get("msg") == "SEQ B -> C"

    # FPLALERT runs up to turn start and stops there.
    assert rows[i_turn - 1][3]["alert"] is True
    window = [r[3] for r in rows[i_turn:i_seq]]
    assert len(window) >= 55
    for out in window:
        assert out["act_leg"] == 2
        assert out["wp_name"] == "B" and out["wp_next"] == "C"
        assert out["tf"] == engine.TF_TO
        assert out["alert"] is False
        assert out.get("msg") is None
        # The FROM anchor stays A, so the map's active leg stays A->B.
        assert (out["fr_lat"], out["fr_lon"]) == (0.0, 0.0)
        # The course is the B->C leg's, due north. The deviation is from
        # the turn's arc (AER-4715), which this aircraft flies.
        assert out["crs"] == pytest.approx(0.0, abs=0.5)
        assert abs(out["xtk"]) < 0.01
    dists = [out["wp_dis"] for out in window]
    assert all(b2 < b1 for b1, b2 in zip(dists, dists[1:]))


def test_flyby_turn_cross_track_is_from_the_arc_until_the_arc_ends():
    # AER-4715: a well-flown fly-by turn shows a centred CDI. The arc of the
    # 90 deg turn at B joins A->B 0.783 nm before B to B->C 0.783 nm past
    # it (radius 0.783 nm at 120 kt, a 15 deg bank). An aircraft that turns
    # at that radius's rate from turn start is on it for 36.9 s, on both
    # sides of the bisector. Measured from the B->C line, as from AER-4675
    # until #123, its cross-track started at -0.783 nm and shrank through
    # the turn. No roll-in, so no roll-in lead (ROLLIN1), as above.
    e = engine.Engine({"roll_rate_dps": 0})
    route = _turn_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    e.update(0.0, b.lon - nm_to_deg_lon(3.0), 120.0, 0.0, True, None, None, 999.0)  # posts NO INTEGRITY DATA

    rows = _fly_turn(e, 0.0, b.lon - nm_to_deg_lon(3.0), 1000.0, 120.0, rate_deg_s=RATE_120)
    i_turn = next(i for i, r in enumerate(rows) if r[3]["crs"] < 45.0)
    i_seq = next(i for i, r in enumerate(rows) if r[3]["act_leg"] == 3)
    t_turn, lat_turn, lon_turn, _ = rows[i_turn]
    i_end = next(i for i, r in enumerate(rows) if r[0] >= t_turn + 36.9)
    assert i_turn < i_seq < i_end

    # The straight-line measure this replaces, at turn start.
    line_xtk = geo.cross_track_nm(b.lat, b.lon, route[2].lat, route[2].lon, lat_turn, lon_turn)
    assert line_xtk == pytest.approx(-R_120, abs=0.01)

    for _, _, _, out in rows[i_turn:i_end]:
        assert abs(out["xtk"]) < 0.01
        assert abs(out["cdi"]) < 0.01

    # Past the arc's end it is the B->C line again, and the arc is gone.
    assert e._turn_arc is None
    for _, lat, lon, out in rows[i_end + 8:]:
        assert out["xtk"] == pytest.approx(
            geo.cross_track_nm(b.lat, b.lon, route[2].lat, route[2].lon, lat, lon), abs=1e-9)


def test_off_the_arc_in_a_flyby_turn_reads_the_distance_from_the_arc():
    # AER-4715: still on the A->B line, 0.3 nm before B, past turn start.
    # The left turn's arc is centred 0.783 nm north of turn start, so the
    # aircraft is outside it: right of the path by
    # hypot(0.483, 0.783) - 0.783 = 0.137 nm. From the B->C line it read
    # 0.3 nm left.
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    out = e.update(*pos, 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 2 and out["crs"] == pytest.approx(0.0, abs=0.01)
    assert out["xtk"] == pytest.approx(math.hypot(R_120 - 0.3, R_120) - R_120, abs=0.002)
    assert out["cdi"] < 0.0  # fly left, back toward the arc


def test_arc_cross_track_survives_a_restart_and_ignores_a_new_gs():
    # The arc is fixed at turn start: a restart, and a slower GS that would
    # give a tighter turn, both leave it where it was.
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    want = e.update(*pos, 120.0, 0.0, True, None, None, 1001.0)["xtk"]
    restored = engine.Engine()
    restored.restore_from_dict(e.to_persisted_dict())
    out = restored.update(*pos, 40.0, 0.0, True, None, None, 1002.0)
    assert out["xtk"] == pytest.approx(want, abs=1e-9)


def test_a_state_file_from_before_the_arc_measures_the_turn_from_the_next_leg():
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    d = e.to_persisted_dict()
    del d["turn_arc"]
    restored = engine.Engine()
    restored.restore_from_dict(d)
    out = restored.update(*pos, 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 2 and out["crs"] == pytest.approx(0.0, abs=0.01)
    assert out["xtk"] == pytest.approx(-0.3, abs=0.001)


def _in_turn_window(e, route):
    """Engine on the _turn_route A->B leg, 0.3 nm before B: past turn start
    (0.783 nm), short of the bisector. Returns that position."""
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    pos = (0.0, route[1].lon - nm_to_deg_lon(0.3))
    out = e.update(*pos, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2 and out["crs"] == pytest.approx(0.0, abs=0.01)
    return pos


def test_susp_in_the_turn_window_keeps_the_waypoint_and_its_leg():
    # AER-4675: SUSP keeps the TO waypoint, so it keeps that waypoint's leg.
    # A SUSP between turn start and the bisector takes the course back to
    # A->B and nothing names C. RESUME re-enters the turn while it is ahead,
    # and the bisector then sequences.
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    assert e.handle_command("2 SUSP", (*pos, True))[0] == 2

    out = e.update(*pos, 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["act_leg"] == 2 and out["wp_name"] == "B"
    assert out["crs"] == pytest.approx(90.0, abs=0.01)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-6)
    assert out["tf"] == engine.TF_TO

    # Suspended past B: no sequence, FROM B on the A->B course.
    out = e.update(0.0, route[1].lon + nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1002.0)
    assert out["act_leg"] == 2 and out["tf"] == engine.TF_FROM
    assert out["crs"] == pytest.approx(90.0, abs=0.01)

    # Still suspended, back at the window position; RESUME there.
    out = e.update(*pos, 120.0, 0.0, True, None, None, 1003.0)
    assert out["act_leg"] == 2 and out["crs"] == pytest.approx(90.0, abs=0.01)
    assert e.handle_command("3 RESUME", (*pos, True))[0] == 3
    out = e.update(*pos, 120.0, 0.0, True, None, None, 1004.0)
    assert out["state"] == engine.STATE_LEG
    assert out["act_leg"] == 2 and out["wp_name"] == "B"
    assert out["crs"] == pytest.approx(0.0, abs=0.01)

    # Across the bisector (here 0.2 nm north of the A->B line, 0.1 nm short
    # of B: past the 45 deg line through B), the waypoint sequences.
    lat, lon = geo.destination_point(0.0, route[1].lon - nm_to_deg_lon(0.1), 0.0, 0.2)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1005.0)
    assert out["act_leg"] == 3 and out["wp_name"] == "C"
    assert out.get("msg") == "SEQ B -> C"


def test_resume_past_the_fix_after_a_susp_in_the_turn_window_sequences():
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    e.handle_command("2 SUSP", (*pos, True))
    past = (0.0, route[1].lon + nm_to_deg_lon(0.05))
    e.update(*past, 120.0, 0.0, True, None, None, 1001.0)
    e.handle_command("3 RESUME", (*past, True))
    out = e.update(*past, 120.0, 0.0, True, None, None, 1002.0)
    assert out["act_leg"] == 3 and out["wp_name"] == "C"
    assert out.get("msg") == "SEQ B -> C"


def test_direct_to_in_the_turn_window_drops_the_turn():
    # AER-4675: a Direct-To between turn start and the bisector is a fresh
    # activation; nothing of the B turn carries over.
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    assert e.handle_command("2 DTO 3", (*pos, True))[0] == 2
    out = e.update(*pos, 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_DIRECT
    assert out["act_leg"] == 3 and out["wp_name"] == "C"
    assert (out["fr_lat"], out["fr_lon"]) == pytest.approx(pos)
    assert out["crs"] == pytest.approx(geo.bearing_deg(*pos, route[2].lat, route[2].lon), abs=0.01)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-6)

    # Direct-To B itself from inside the window: B from present position,
    # and the B->C turn is anticipated again from there.
    e2 = engine.Engine()
    pos = _in_turn_window(e2, route)
    e2.handle_command("2 DTO 2", (*pos, True))
    assert e2._turning is False
    out = e2.update(*pos, 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_DIRECT
    assert out["act_leg"] == 2 and out["wp_name"] == "B"
    assert (out["fr_lat"], out["fr_lon"]) == pytest.approx(pos)
    assert out["crs"] == pytest.approx(0.0, abs=0.01)


def test_turn_window_survives_a_restart():
    e = engine.Engine()
    route = _turn_route()
    pos = _in_turn_window(e, route)
    restored = engine.Engine()
    restored.restore_from_dict(e.to_persisted_dict())
    # Slower now: d_ta shrinks to 0.21 nm, inside 0.3, but the turn has
    # already started.
    out = restored.update(*pos, 40.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 2 and out["wp_name"] == "B"
    assert out["crs"] == pytest.approx(0.0, abs=0.01)

    out = e.update(0.0, route[1].lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 3


def test_leg_into_a_hold_at_its_to_fix_is_not_turn_anticipated():
    # fix-gateway#44: TF WINCH then HM WINCH (KSMX RNAV 30 missed). The HM
    # sits on the TO fix, so the bearing to it is a zero-length leg's, not a
    # turn -- the engine used to enter the hold ~0.25 nm early from it.
    # Abeam-only, in both directions, like every other Tier-2 transition.
    e = engine.Engine()
    b_lon = nm_to_deg_lon(20.0)
    route = [
        wp("A", 0.0, 0.0),
        wp("B", 0.0, b_lon),
        hold_wp("B", 0.0, b_lon, crs=270.0, dst=4.0, turn="L"),
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    for i, nm_before in enumerate((0.6, 0.3, 0.1, 0.02)):
        out = e.update(0.0, b_lon - nm_to_deg_lon(nm_before), 120.0, 0.0, True, None, None, 1000.0 + i)
        assert out["act_leg"] == 2, nm_before

    out = e.update(0.0, b_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1010.0)
    assert out["act_leg"] == 3
    assert out.get("msg") == "SEQ B -> B"


def test_hold_coded_at_the_fix_just_sequenced_starts_its_entry_at_once():
    # fix-gateway#44, exposed once the leg into it stopped sequencing early:
    # TF B then HM B means B is already reached when the HM goes active. It
    # used to start on a zero-length leg from B to B, whose bearing is
    # meaningless (the FP8 replay showed FPLCRS 348.1 with outbound 301.4).
    # The entry is picked from the TF leg's own track into B: 090, the
    # outbound course of a 270 left hold, is a teardrop (fix-gateway#45),
    # 30 deg off the outbound course toward the holding side (south).
    e = engine.Engine()
    b_lon = nm_to_deg_lon(20.0)
    route = [
        wp("A", 0.0, 0.0),
        wp("B", 0.0, b_lon),
        hold_wp("B", 0.0, b_lon, crs=270.0, dst=4.0, turn="L"),
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, b_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert (e._leg_phase, e._hold_entry) == (engine.LEGPHASE_ENTRY, engine.HOLD_ENTRY_TEARDROP)
    assert out["crs"] == pytest.approx(120.0, abs=HOLD_CRS_DEG)
    assert out["xtk"] == pytest.approx(-0.01 * math.sin(math.radians(30.0)), abs=1e-4)
    assert out.get("phase") == "HOLD"


def test_hold_with_its_own_inbound_leg_still_flies_to_the_fix_first():
    # The coincident-fix start above must not apply when the hold slot is
    # the leg to its fix (A -> HM HOLD): there the fix is not yet reached.
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    out = e.update(0.0, -nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert e._leg_phase is None


def test_last_waypoint_never_sequences_flips_to_from():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    c_lon = route[2].lon

    out = e.update(0.0, c_lon - nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3 and out["tf"] == engine.TF_TO

    out = e.update(0.0, c_lon + nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 3  # no advance -- there is no slot 4
    assert out["tf"] == engine.TF_FROM
    assert out.get("msg") is None


def test_direct_to_slot_resumes_normal_sequencing_on_arrival():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    ack, msg = e.handle_command("1 DTO 2", (0.0, -nm_to_deg_lon(5), True))
    assert ack == 1
    assert e.mode == "DIRECT" and e.act_leg == 2

    b_lon = route[1].lon
    out = e.update(0.0, b_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert out["state"] == engine.STATE_LEG  # DIRECT -> LEG once resumed into the plan


def test_off_route_direct_to_leaves_actleg_zero_plan_stays_loaded():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    ack, msg = e.handle_command("1 DTO", (0.0, 0.0, True), dto_staged=("XYZ", 9.0, 9.0, engine.TYPE_FIX))
    assert ack == 1
    assert e.mode == "DIRECT"
    assert e.act_leg == 0
    assert e.count == 3  # plan still loaded


def test_off_route_direct_to_flies_a_plain_tf_not_the_last_slots_leg():
    # fix-gateway #81: guidance took route[-1] as the TO leg for act_leg 0, so
    # a plan ending in a CF (a missed-approach course) bent the direct-to
    # onto that published course instead of the bearing to the target.
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), engine.Waypoint("B", 0.0, nm_to_deg_lon(5.0), pt="CF", crs=90.0)]
    load(e, route, "T", 1)
    e.handle_command("1 DTO", (0.0, 0.0, True), dto_staged=("XYZ", 1.0, 0.0, engine.TYPE_FIX))
    out = e.update(0.0, 0.0, 120.0, 0.0, True, True, 0.01, 1000.0)
    assert out["state"] == engine.STATE_DIRECT
    assert out["act_leg"] == 0
    assert out["wp_name"] == "XYZ"
    assert out["crs"] == pytest.approx(0.0, abs=0.01)  # due north to XYZ
    assert out["xtk"] == pytest.approx(0.0, abs=0.01)


def test_dto_bare_matching_staged_slot_behaves_as_dto_k():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    c = route[2]
    ack, msg = e.handle_command(
        "1 DTO", (0.0, 0.0, True), dto_staged=(c.id, c.lat + 0.00001, c.lon - 0.00002, engine.TYPE_UNKNOWN)
    )
    assert ack == 1
    assert e.act_leg == 3
    assert e.mode == "DIRECT"


def test_dtox_reactivates_nearest_leg_by_cross_track():
    e = engine.Engine()
    route = straight_route(4)  # A B C D
    load(e, route, "T", 1)
    # Aircraft abeam the B-C leg (slightly north of it).
    mid_lon = (route[1].lon + route[2].lon) / 2.0
    ack, msg = e.handle_command("1 DTOX", (0.01, mid_lon, True))
    assert ack == 1
    assert e.mode == "LEG"
    assert e.act_leg == 3  # TO = C, the leg B->C
    assert e.from_point.id == "B"


def test_dtox_falls_back_to_nearest_waypoint_when_no_leg_window_contains_aircraft():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    # Aircraft far behind A, off every leg's along-track window.
    ack, msg = e.handle_command("1 DTOX", (0.0, -nm_to_deg_lon(50), True))
    assert ack == 1
    assert e.act_leg == 1  # nearest waypoint is A (slot 1)
    assert e.from_point.lat == 0.0 and e.from_point.lon == pytest.approx(-nm_to_deg_lon(50))


def test_dtox_cancels_a_direct_to_flown_with_no_plan_loaded():
    # fix-gateway #81: a bare DTO is accepted with no plan, and DTOX used to
    # reject it with NO PLAN, leaving DIRECT stuck until a new plan.
    e = engine.Engine()
    ack, msg = e.handle_command("1 DTO", (0.0, 0.0, True), dto_staged=("XYZ", 1.0, 1.0, engine.TYPE_FIX))
    assert ack == 1
    assert e.mode == "DIRECT"
    out = e.update(0.0, 0.0, 120.0, 0.0, True, True, 0.01, 1000.0)
    assert out["state"] == engine.STATE_DIRECT

    ack, msg = e.handle_command("2 DTOX", (0.0, 0.0, True))
    assert (ack, msg) == (2, "")
    assert e.mode == "NONE"
    assert e.to_point is None and e.from_point is None
    out = e.update(0.0, 0.0, 120.0, 0.0, True, True, 0.01, 1001.0)
    assert out["state"] == engine.STATE_NONE


def test_dtox_with_no_plan_and_nothing_active_is_still_rejected():
    e = engine.Engine()
    assert e.handle_command("1 DTOX", (0.0, 0.0, True)) == (-1, "NO PLAN")
    assert e.mode == "NONE"


def test_susp_freezes_sequencing_and_dtk():
    e = engine.Engine()
    route = straight_route(3)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.handle_command("2 SUSP", (0.0, 0.0, True))
    assert e.suspended is True

    b_lon = route[1].lon
    # Well within sequencing distance, but suspended -- must not sequence.
    out = e.update(0.0, b_lon - nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["state"] == engine.STATE_SUSP

    ack, msg = e.handle_command("3 RESUME", (0.0, 0.0, True))
    assert ack == 3
    assert e.suspended is False


# ---------------------------------------------------------------------------
# CDI scale / flight phase (ENR/TERM, no approach marked)
# ---------------------------------------------------------------------------


def test_enr_term_transition_at_30nm_from_airport_departure_or_destination():
    e = engine.Engine()
    route = [
        wp("KSBA", 34.42621, -119.84037, type=engine.TYPE_AIRPORT),
        wp("KSMX", 34.89892, -120.45758, type=engine.TYPE_AIRPORT),
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    # Far from both -- ENR/2.0.
    out = e.update(30.0, -100.0, 120.0, 0.0, True, None, None, 1000.0)
    assert out["phase"] == "ENR" and out["cdiscale"] == pytest.approx(2.0)

    # Within 30nm of the destination -- TERM/1.0.
    near_lat, near_lon = geo.destination_point(route[1].lat, route[1].lon, 0.0, 10.0)
    out = e.update(near_lat, near_lon, 120.0, 0.0, True, None, None, 1001.0)
    assert out["phase"] == "TERM" and out["cdiscale"] == pytest.approx(1.0)


def test_no_term_scaling_when_endpoint_not_typed_airport():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]  # neither typed airport
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, nm_to_deg_lon(4.9), 120.0, 0.0, True, None, None, 1000.0)
    assert out["phase"] == "ENR"


# ---------------------------------------------------------------------------
# Full DO-229 approach behaviour
# ---------------------------------------------------------------------------


def approach_route():
    # IAF -> FAF -> MAP -> MAHP, 5nm IAF-FAF, 5nm FAF-MAP, 2nm MAP-MAHP.
    return [
        wp("IAF", 0.0, 0.0, type=engine.TYPE_FIX, flags=engine.FLAG_IAF),
        wp("FAF", 0.0, nm_to_deg_lon(5.0), type=engine.TYPE_FIX, flags=engine.FLAG_FAF),
        wp("MAP", 0.0, nm_to_deg_lon(10.0), type=engine.TYPE_MAPPOINT, flags=engine.FLAG_MAP),
        wp("MAHP", 0.0, nm_to_deg_lon(12.0), type=engine.TYPE_FIX, flags=engine.FLAG_MAHP),
    ]


def test_approach_armed_within_30nm_of_map_with_active_leg_at_or_before_faf():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))  # TO = FAF, before it
    out = e.update(0.0, -nm_to_deg_lon(15), 120.0, 0.0, True, None, None, 1000.0)  # 25nm from MAP
    assert out["apr"] == engine.APR_ARMED
    assert out["phase"] == "TERM"
    assert out["cdiscale"] == pytest.approx(1.0)


def test_approach_not_armed_beyond_30nm_of_map():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, -nm_to_deg_lon(40), 120.0, 0.0, True, None, None, 1000.0)  # 45nm from MAP
    assert out["apr"] == engine.APR_NONE


def test_approach_ramp_linear_1_0_to_0_3_over_2nm_before_faf():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    faf_lon = route[1].lon

    # Exactly 2nm before the FAF: ramp starts, scale == 1.0, apr active.
    out = e.update(0.0, faf_lon - nm_to_deg_lon(2.0), 120.0, 0.0, True, None, None, 1000.0)
    assert out["apr"] == engine.APR_ACTIVE
    assert out["phase"] == "LNAV"
    assert out["cdiscale"] == pytest.approx(1.0, abs=1e-3)

    # 1nm before the FAF: spec's explicit assertion -- scale == 0.65.
    out = e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1001.0)
    assert out["cdiscale"] == pytest.approx(0.65, abs=1e-3)

    # Just before the FAF itself: scale approaches 0.3.
    out = e.update(0.0, faf_lon - nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1002.0)
    assert out["cdiscale"] == pytest.approx(0.3, abs=0.01)


def _offset_approach_route(turn_at, flyover):
    # IAF -> FAF -> SDF -> MAP, final course 090. turn_at "FAF": the
    # intermediate course is 060, a 30 deg turn at the FAF (the LNAV
    # maximum, Order 8260.58A 3-1-4.b). turn_at "SDF": straight through the
    # FAF and a 10 deg turn at a stepdown fix 2 nm on.
    faf = (0.0, nm_to_deg_lon(5.0))
    sdf = (0.0, nm_to_deg_lon(7.0))
    in_brg = 240.0 if turn_at == "FAF" else 270.0
    iaf = geo.destination_point(faf[0], faf[1], in_brg, 5.0)
    out_brg = 100.0 if turn_at == "SDF" else 90.0
    map_ = geo.destination_point(sdf[0], sdf[1], out_brg, 3.0)
    fo = engine.FLAG_FLYOVER if flyover else 0
    return [
        wp("IAF", *iaf, type=engine.TYPE_FIX, flags=engine.FLAG_IAF),
        wp("FAF", *faf, type=engine.TYPE_FIX, flags=engine.FLAG_FAF | (fo if turn_at == "FAF" else 0)),
        wp("SDF", *sdf, type=engine.TYPE_FIX, flags=fo if turn_at == "SDF" else 0),
        wp("MAP", *map_, type=engine.TYPE_MAPPOINT, flags=engine.FLAG_MAP),
    ]


@pytest.mark.parametrize("turn_at,slot,in_crs,out_crs,before_nm", [
    # Inside d_ta at 120 kt: 0.171 / 0.056 nm at standard rate, 0.210 /
    # 0.069 nm at a 15 deg bank.
    ("FAF", 2, 60.0, 90.0, 0.1),
    ("SDF", 3, 90.0, 100.0, 0.03),
])
@pytest.mark.parametrize("flyover", [False, True])
def test_faf_and_stepdown_follow_their_coding(turn_at, slot, in_crs, out_crs, before_nm, flyover):
    # TURN4 (AER-4761): the FAF and the fixes between it and the MAP are
    # flown as coded, like any other fix. Fly-by: the course moves to the
    # next leg at turn start and the waypoint waits for the bisector.
    # Coded fly-over: abeam only. Before AER-4761 every fix from the FAF to
    # the MAP was forced fly-over whatever the coding.
    e = engine.Engine()
    route = _offset_approach_route(turn_at, flyover)
    load(e, route, "T", 1)
    e.handle_command(f"1 ACT {slot}", (0.0, 0.0, True))
    fix = route[slot - 1]
    lat, lon = geo.destination_point(fix.lat, fix.lon, geo.wrap360(in_crs + 180.0), before_nm)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == slot
    assert out["wp_name"] == fix.id
    assert out["crs"] == pytest.approx(in_crs if flyover else out_crs, abs=0.05)


def test_scale_holds_0_3_from_faf_to_map():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    faf_lon = route[1].lon

    # Just past a straight-through FAF: sequenced onto the FAF->MAP leg,
    # and the scale holds 0.3 nm from there to the MAP.
    out = e.update(0.0, faf_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3  # sequenced onto the FAF->MAP leg
    assert out["cdiscale"] == pytest.approx(0.3, abs=1e-6)
    assert out["apr"] == engine.APR_ACTIVE


def test_map_no_auto_sequence_auto_suspend_to_from_scale_stays_0_3():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))  # already on the FAF->MAP leg
    map_lon = route[2].lon

    out = e.update(0.0, map_lon - nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["tf"] == engine.TF_TO
    assert out["state"] == engine.STATE_DIRECT or out["state"] == engine.STATE_LEG

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1001.0)
    assert out["act_leg"] == 3  # no advance past the MAP
    assert out["tf"] == engine.TF_FROM
    assert out["state"] == engine.STATE_SUSP
    assert out["cdiscale"] == pytest.approx(0.3)
    assert out["apr"] == engine.APR_ACTIVE


def test_resume_at_map_sets_missed_term_scale_and_sequences_to_mahp():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert e._map_suspended is True

    ack, msg = e.handle_command("2 RESUME", (0.0, map_lon + nm_to_deg_lon(0.01), True))
    assert ack == 2
    assert msg == "SEQ MAP -> MAHP"
    assert e.act_leg == 4
    assert e.suspended is False

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1001.0)
    assert out["apr"] == engine.APR_MISSED
    assert out["cdiscale"] == pytest.approx(1.0)  # TERM
    assert out["wp_name"] == "MAHP"
    assert out["wp_from"] == "MAP"


def test_resume_at_map_with_no_mahp_posts_no_missed_approach_message():
    e = engine.Engine()
    route = approach_route()[:3]  # no MAHP slot after the MAP
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)

    ack, msg = e.handle_command("2 RESUME", (0.0, map_lon + nm_to_deg_lon(0.01), True))
    assert ack == 2
    assert msg == "NO MISSED APPROACH LEGS"
    assert e.act_leg == 3  # stays FROM the MAP, no slot to advance to

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1001.0)
    # "guidance stays FROM the MAP" means the extended FAF->MAP course keeps
    # being flown (TF=FROM, WPNAME=MAP) -- the leg's own endpoints (FROM=FAF)
    # are unchanged, since there is nothing to sequence onto.
    assert out["wp_from"] == "FAF"
    assert out["wp_name"] == "MAP"
    assert out["tf"] == engine.TF_FROM
    assert out["apr"] == engine.APR_MISSED


# ---------------------------------------------------------------------------
# FPLSUSPMAP (G49): 1 only for the MAP auto-suspend, where RESUME flies the
# missed. A pilot SUSP reads 0 wherever the aircraft is, so a display labels
# the RESUME it will send correctly ("Fly the missed" vs "Resume").
# ---------------------------------------------------------------------------


def test_susp_map_is_1_at_the_map_auto_suspend_and_0_after_resume():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon

    out = e.update(0.0, map_lon - nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["susp_map"] == 0  # short of the MAP, not suspended

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["susp_map"] == 1
    out = e.update(0.0, map_lon + nm_to_deg_lon(0.2), 120.0, 0.0, True, None, None, 1002.0)
    assert out["susp_map"] == 1  # holds while it waits for RESUME
    # Failed guidance still identifies the state, like FPLSTATE/FPLACTLEG.
    out = e.update(0.0, map_lon + nm_to_deg_lon(0.2), 120.0, 0.0, True, False, None, 1003.0)
    assert out["fail"] is True and out["susp_map"] == 1

    e.handle_command("2 RESUME", (0.0, map_lon + nm_to_deg_lon(0.2), True))
    out = e.update(0.0, map_lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1004.0)
    assert out["apr"] == engine.APR_MISSED
    assert out["susp_map"] == 0


def test_susp_map_survives_a_restart_while_suspended_at_the_map():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)

    restored = engine.Engine()
    restored.restore_from_dict(e.to_persisted_dict())
    out = restored.update(0.0, map_lon + nm_to_deg_lon(0.02), 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["susp_map"] == 1


def test_susp_map_is_0_for_a_pilot_susp_short_of_the_map():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.handle_command("2 SUSP", (0.0, map_lon - nm_to_deg_lon(1.0), True))

    out = e.update(0.0, map_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["tf"] == engine.TF_TO
    assert out["susp_map"] == 0


def test_susp_map_is_0_for_a_pilot_susp_held_from_before_the_map_past_it():
    # Rare case 1: the pilot suspends on final and flies on past the MAP. The
    # auto-suspend never fires over an existing SUSP, so RESUME here would only
    # un-suspend -- the display must not offer "Fly the missed".
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon - nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1000.0)
    e.handle_command("2 SUSP", (0.0, map_lon - nm_to_deg_lon(0.5), True))

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.2), 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["act_leg"] == 3 and out["tf"] == engine.TF_FROM  # on the MAP, past it
    assert out["susp_map"] == 0

    # RESUME only un-suspends; the auto-suspend then fires on the next cycle
    # and the key goes to 1 -- the second press is the one that goes missed.
    ack, _ = e.handle_command("3 RESUME", (0.0, map_lon + nm_to_deg_lon(0.2), True))
    assert ack == 3
    out = e.update(0.0, map_lon + nm_to_deg_lon(0.25), 120.0, 0.0, True, None, None, 1002.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["susp_map"] == 1


def test_susp_map_is_0_for_a_pilot_susp_after_a_missed_with_no_mahp():
    # Rare case 2: RESUME at the MAP with no MAHP slot leaves the active leg on
    # the MAP (TF=FROM). A later pilot SUSP there is a plain suspend.
    e = engine.Engine()
    route = approach_route()[:3]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    e.handle_command("2 RESUME", (0.0, map_lon + nm_to_deg_lon(0.01), True))
    e.handle_command("3 SUSP", (0.0, map_lon + nm_to_deg_lon(0.3), True))

    out = e.update(0.0, map_lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["act_leg"] == 3 and out["tf"] == engine.TF_FROM
    assert out["apr"] == engine.APR_MISSED
    assert out["susp_map"] == 0


def test_susp_map_is_0_when_not_suspended_or_no_plan():
    e = engine.Engine()
    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1000.0)
    assert out["susp_map"] == 0
    load(e, approach_route(), "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] != engine.STATE_SUSP
    assert out["susp_map"] == 0


def test_off_route_direct_to_drops_approach_back_to_armed_or_none():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    faf_lon = route[1].lon
    out = e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert out["apr"] == engine.APR_ACTIVE

    e.handle_command("2 DTO", (0.0, 0.0, True), dto_staged=("OFF", 9.0, 9.0, engine.TYPE_FIX))
    out = e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1001.0)
    assert out["apr"] in (engine.APR_ARMED, engine.APR_NONE)
    assert out["apr"] != engine.APR_ACTIVE


def test_act_before_faf_drops_approach_back_to_armed():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    faf_lon = route[1].lon
    e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert e.apr == engine.APR_ACTIVE

    e.handle_command("2 ACT 1", (0.0, 0.0, True))  # IAF, before the FAF
    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1001.0)
    assert out["apr"] == engine.APR_ARMED


def test_direct_to_between_faf_and_map_does_not_activate_approach_scaling():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    faf_lon, map_lon = route[1].lon, route[2].lon
    # Direct-to a synthetic fix between the FAF and the MAP.
    mid = wp("MID", 0.0, (faf_lon + map_lon) / 2.0, type=engine.TYPE_FIX)
    route.insert(2, mid)
    load(e, route, "T", 2)  # re-load with MID inserted at slot 3

    ack, msg = e.handle_command("1 DTO 3", (0.0, 0.0, True))  # DTO to MID (slot 3)
    assert ack == 1
    out = e.update(0.0, mid.lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["apr"] != engine.APR_ACTIVE


def test_scale_manual_ceiling_is_minimum_of_phase_and_manual():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(200))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.handle_command("2 SCALE 0.3", (0.0, 0.0, True))

    out = e.update(50.0, -100.0, 120.0, 0.0, True, None, None, 1000.0)  # ENR normally 2.0
    assert out["cdiscale"] == pytest.approx(0.3)
    assert out["phase"] == "0.30 NM"

    e.handle_command("3 SCALE AUTO", (0.0, 0.0, True))
    out = e.update(50.0, -100.0, 120.0, 0.0, True, None, None, 1001.0)
    assert out["cdiscale"] == pytest.approx(2.0)
    assert out["phase"] == "ENR"


def test_scale_manual_ceiling_does_not_widen_a_tighter_phase_scale():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))  # on the FAF->MAP leg, 0.3nm
    e.handle_command("2 SCALE 2.0", (0.0, 0.0, True))
    out = e.update(0.0, route[1].lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1000.0)
    assert out["cdiscale"] == pytest.approx(0.3)  # min(0.3, 2.0)


# ---------------------------------------------------------------------------
# Integrity gate
# ---------------------------------------------------------------------------


def test_fix_type_below_3d_fails_guidance():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, nm_to_deg_lon(1), 120.0, 0.0, True, False, None, 1000.0)
    assert out["fail"] is True


def test_accuracy_above_hal_sets_integ_false_bad_loi_and_reverts_approach():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    faf_lon = route[1].lon
    out = e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, True, 0.05, 1000.0)
    assert out["apr"] == engine.APR_ACTIVE  # good accuracy: still active

    # LNAV HAL is 0.3nm; 0.5nm accuracy exceeds it.
    out = e.update(0.0, faf_lon - nm_to_deg_lon(1.0), 120.0, 0.0, True, True, 0.5, 1001.0)
    assert out["integ"] is False
    assert out["bad"] is True
    assert out["phase"] == "LOI"
    assert out["apr"] == engine.APR_ARMED
    assert out["cdiscale"] == pytest.approx(1.0)


def test_no_accuracy_source_posts_no_integrity_data_once_per_activation():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    out = e.update(0.0, nm_to_deg_lon(1), 120.0, 0.0, True, None, None, 1000.0)
    assert out["integ"] is True
    assert out.get("msg") == "NO INTEGRITY DATA"

    out = e.update(0.0, nm_to_deg_lon(2), 120.0, 0.0, True, None, None, 1001.0)
    assert out.get("msg") is None  # not spammed every cycle


# ---------------------------------------------------------------------------
# WPETE / staleness
# ---------------------------------------------------------------------------


def test_wpete_bad_under_30kt():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, 0.0, 20.0, 0.0, True, None, None, 1000.0)
    assert out["wp_ete_bad"] is True

    out = e.update(0.0, 0.0, 90.0, 0.0, True, None, None, 1001.0)
    assert out["wp_ete_bad"] is False


def test_outputs_fail_after_2s_of_bad_position():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1000.0)
    assert out.get("fail", False) is False

    out = e.update(0.0, 0.0, 120.0, 0.0, False, None, None, 1001.9)  # 1.9s stale
    assert out.get("fail", False) is False

    out = e.update(0.0, 0.0, 120.0, 0.0, False, None, None, 1002.1)  # 2.1s stale
    assert out["fail"] is True


def test_position_bound_runs_from_the_fix_time_not_the_cycle():
    # AER-4217: a position still flagged good on the bus (its database tol
    # is longer) but not refreshed since position_time fails on the bound.
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1001.9, position_time=1000.0)
    assert out.get("fail", False) is False

    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1002.1, position_time=1000.0)
    assert out["fail"] is True

    out = e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 1003.0, position_time=1003.0)
    assert out.get("fail", False) is False  # a fresh fix clears it at once


# ---------------------------------------------------------------------------
# Commands: parse / ack / reject
# ---------------------------------------------------------------------------


def test_command_ack_and_reject_reasons():
    e = engine.Engine()
    assert e.handle_command("1 ACT 1", (0.0, 0.0, True)) == (-1, "NO PLAN")

    load(e, [wp("A", 0, 0), wp("B", 0, 1)], "T", 1)
    assert e.handle_command("2 ACT 9", (0.0, 0.0, True)) == (-2, "BAD SLOT")
    assert e.handle_command("3 DTO 2", (0.0, 0.0, False)) == (-3, "NO POSITION")
    assert e.handle_command("x ACT 1", (0.0, 0.0, True)) == (-1, "PARSE")
    assert e.handle_command("4 FROB", (0.0, 0.0, True)) == (-4, "PARSE")
    assert e.handle_command("5 SCALE 9.9", (0.0, 0.0, True)) == (-5, "PARSE")

    ack, msg = e.handle_command("6 ACT 1", (0.0, 0.0, True))
    assert ack == 6 and msg == ""


def test_unknown_verb_rejected_never_ignored():
    e = engine.Engine()
    load(e, [wp("A", 0, 0)], "T", 1)
    ack, msg = e.handle_command("1 BOGUS arg", (0.0, 0.0, True))
    assert ack == -1
    assert msg == "PARSE"


# ---------------------------------------------------------------------------
# Persistence round-trip
# ---------------------------------------------------------------------------


def test_persistence_round_trip_including_approach_state():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "RNAV1", 3)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    e.handle_command("2 SCALE 1.0", (0.0, 0.0, True))
    snapshot = e.to_persisted_dict()

    e2 = engine.Engine()
    e2.restore_from_dict(snapshot)
    assert e2.route_name == "RNAV1"
    assert e2.seq == 3
    assert e2.act_leg == 3
    assert e2.mode == "LEG"
    assert e2.scale_manual == pytest.approx(1.0)
    assert [w.id for w in e2.route] == [w.id for w in route]
    assert e2.to_point.id == "MAP"
    assert e2.from_point.id == "FAF"


def test_persistence_round_trip_preserves_missed_approach_state():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (0.0, 0.0, True))
    map_lon = route[2].lon
    e.update(0.0, map_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    e.handle_command("2 RESUME", (0.0, map_lon + nm_to_deg_lon(0.01), True))

    snapshot = e.to_persisted_dict()
    e2 = engine.Engine()
    e2.restore_from_dict(snapshot)
    out = e2.update(0.0, map_lon + nm_to_deg_lon(0.5), 120.0, 0.0, True, None, None, 1001.0)
    assert out["apr"] == engine.APR_MISSED


# ---------------------------------------------------------------------------
# Budget: one cycle with 100 slots (PA3 raised the block from 50 to 100)
# ---------------------------------------------------------------------------


def test_update_cycle_budget_with_100_slots():
    import time

    e = engine.Engine()
    route = [wp(f"W{i}", 0.0, nm_to_deg_lon(i * 5)) for i in range(100)]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 50", (0.0, 0.0, True))

    start = time.perf_counter()
    for i in range(50):
        e.update(0.0, nm_to_deg_lon(49 * 5 + 0.1), 120.0, 0.0, True, None, None, 1000.0 + i)
    elapsed_per_cycle = (time.perf_counter() - start) / 50
    assert elapsed_per_cycle < 0.010  # generous 10ms CI ceiling (spec target 2ms)


# ---------------------------------------------------------------------------
# PA3: leg model -- new per-slot fields and block-level provenance
# ---------------------------------------------------------------------------


def test_leg_fields_round_trip_through_waypoint_dict():
    w = engine.Waypoint(
        "CFFIX", 1.0, 2.0, type=engine.TYPE_FIX, pt="CF", crs=270.0, dst=4.2,
        alt="B2900,4000", spd=180, sgi=3, flags=engine.FLAG_FAF,
    )
    w2 = engine.Waypoint.from_dict(w.to_dict())
    assert w2.pt == "CF" and w2.crs == 270.0 and w2.dst == 4.2
    assert w2.alt == "B2900,4000" and w2.spd == 180
    assert w2.sgi == 3 and w2.flags == engine.FLAG_FAF


def test_waypoint_defaults_to_enroute_tf_point():
    # A bare point (no procedure data) is still a valid leg -- FPLfPT
    # defaults to "TF", the pre-PA3 implicit behaviour.
    w = engine.Waypoint("A", 0.0, 0.0)
    assert w.pt == "TF"
    assert w.sgi == 0  # unassigned until the route's segment table says otherwise (RS1)
    assert w.flags == 0


def test_load_route_carries_block_level_provenance():
    e = engine.Engine()
    load(e, [wp("A", 0.0, 0.0)], "T", 1, aprtype="ILS", dbcyc="2609")
    assert e.aprtype == "ILS"
    assert e.dbcyc == "2609"


def test_persistence_round_trip_preserves_leg_fields_and_provenance():
    e = engine.Engine()
    route = approach_route()
    load(e, route, "RNAV1", 3, aprtype="ILS", dbcyc="2609")
    snapshot = e.to_persisted_dict()

    e2 = engine.Engine()
    e2.restore_from_dict(snapshot)
    assert e2.aprtype == "ILS" and e2.dbcyc == "2609"
    assert [w.flags for w in e2.route] == [w.flags for w in route]


# ---------------------------------------------------------------------------
# PA4: whole-procedure rejection of unsupported leg types (guardrail 1) --
# the most important test in this item, per the brief, is negative.
# ---------------------------------------------------------------------------


def test_unsupported_leg_reason_names_terminator_and_ident():
    # FC (track from a fix, fixed distance) is still outside PT_SUPPORTED
    # even after PA13 -- unlike RF/HM/etc, nothing phases it in.
    route = [wp("A", 0.0, 0.0), engine.Waypoint("FCFIX", 0.0, nm_to_deg_lon(5.0), pt="FC")]
    assert engine.unsupported_leg_reason(route) == "UNSUPP FC FCFIX"


def test_unsupported_leg_reason_none_for_an_all_supported_route():
    route = [wp("A", 0.0, 0.0), engine.Waypoint("B", 0.0, nm_to_deg_lon(5.0), pt="CF")]
    assert engine.unsupported_leg_reason(route) is None


def test_load_route_rejects_whole_route_containing_an_unsupported_terminator():
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), engine.Waypoint("FCFIX", 0.0, nm_to_deg_lon(5.0), pt="FC")]
    with pytest.raises(engine.RouteRejected) as exc:
        load(e, route, "BAD", 2)
    assert exc.value.reason == "UNSUPP FC FCFIX"
    assert e.count == 0
    assert e.route_name == ""


def test_load_route_rejects_hold_with_no_turn_direction_coded():
    # HM is Tier 2 (PA13) but still needs its type-specific fields --
    # guardrail 1 extends to "supported type, incomplete data" the same
    # way it covers a wholly unrecognized terminator (never invent a turn
    # direction the data didn't carry).
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), engine.Waypoint("HOLD", 0.0, nm_to_deg_lon(5.0), pt="HM", crs=90.0, dst=4.0)]
    with pytest.raises(engine.RouteRejected) as exc:
        load(e, route, "BAD", 2)
    assert exc.value.reason == "BADTURN HM HOLD"
    assert e.count == 0
    assert e.route_name == ""


def test_load_route_rejection_leaves_previously_loaded_route_and_activation_untouched():
    e = engine.Engine()
    load(e, straight_route(3), "GOOD", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    bad = [wp("A", 0.0, 0.0), engine.Waypoint("ARC", 0.0, nm_to_deg_lon(5.0), pt="RF")]
    with pytest.raises(engine.RouteRejected):
        load(e, bad, "BAD", 2)

    assert e.route_name == "GOOD"
    assert e.seq == 1
    assert e.act_leg == 2
    assert e.mode == "LEG"


@pytest.mark.parametrize("pt", ["IF", "TF", "CF", "DF", "VA", "VM", "FM", "VI"])
def test_every_supported_leg_type_loads_without_rejection(pt):
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), engine.Waypoint("B", 0.0, nm_to_deg_lon(5.0), pt=pt, crs=90.0)]
    load(e, route, "T", 1)  # must not raise
    assert e.count == 2


# ---------------------------------------------------------------------------
# PA4: CF (course to fix) -- the one Tier-1 terminator that flies a
# published course rather than the bearing from the previous fix.
# ---------------------------------------------------------------------------


def test_cf_leg_flies_published_course_not_bearing_from_previous_fix():
    e = engine.Engine()
    route = [
        wp("A", 0.0, -1.0),  # well off the CF leg's north-south course line
        engine.Waypoint("CFFIX", 0.0, 0.0, type=engine.TYPE_FIX, pt="CF", crs=0.0),  # fly 000 into the fix
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, -1.0, True))

    # Aircraft south of the fix, exactly on the published course's line
    # (lon 0) -- not on the great-circle bearing from A, which runs east.
    out = e.update(-0.5, 0.0, 120.0, 0.0, True, None, None, 1000.0)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-6)
    assert out["crs"] == pytest.approx(0.0, abs=0.1)
    assert out["tf"] == engine.TF_TO


def test_cf_leg_course_is_converted_from_magnetic_with_magvar():
    e = engine.Engine()
    route = [
        wp("A", 0.0, -1.0),
        engine.Waypoint("CFFIX", 0.0, 0.0, type=engine.TYPE_FIX, pt="CF", crs=10.0),  # 010 magnetic
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, -1.0, True))
    # 10 deg east variation: true course = magnetic - magvar = 0 (due north)
    out = e.update(-0.5, 0.0, 120.0, 10.0, True, None, None, 1000.0)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-6)
    assert out["crs"] == pytest.approx(10.0, abs=0.1)  # displayed back out as magnetic


# ---------------------------------------------------------------------------
# PA4: vector legs (VA/VM/FM/VI) -- SUSP annunciated VECTORS, guardrail 4.
# ---------------------------------------------------------------------------


def vector_route():
    return [
        wp("RW33", 0.0, 0.0, type=engine.TYPE_AIRPORT),
        engine.Waypoint("VEC", 0.0, nm_to_deg_lon(5.0), type=engine.TYPE_MAPPOINT, pt="VA", crs=330.0),
        wp("ENRTRY", 0.0, nm_to_deg_lon(25.0), type=engine.TYPE_FIX),
    ]


def test_activating_a_vector_leg_suspends_and_annunciates_vectors_no_invented_course():
    e = engine.Engine()
    route = vector_route()
    load(e, route, "T", 1)
    ack, msg = e.handle_command("1 ACT 2", (0.0, 0.0, True))
    assert ack == 1

    out = e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert out["state"] == engine.STATE_SUSP
    assert out["phase"] == "VECTORS"
    assert out["crs"] == 0.0 and out["xtk"] == 0.0 and out["tf"] == engine.TF_OFF
    assert out["wp_name"] == "VEC"
    assert e.suspended is True


def test_sequencing_onto_a_vector_leg_mid_flight_also_suspends():
    e = engine.Engine()
    route = straight_route(2)
    route.append(engine.Waypoint("VEC", 0.0, route[1].lon + nm_to_deg_lon(60.04), pt="VM", crs=270.0))
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, 0.0, 120.0, 0.0, True, None, None, 999.0)

    b_lon = route[1].lon
    out = e.update(0.0, b_lon + nm_to_deg_lon(0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert out["state"] == engine.STATE_SUSP
    assert out["phase"] == "VECTORS"


def test_resume_from_vectors_sequences_onto_next_leg_direct_from_aircraft_position():
    e = engine.Engine()
    route = vector_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)
    assert e.suspended is True

    ack, msg = e.handle_command("2 RESUME", (1.0, nm_to_deg_lon(6.0), True))
    assert ack == 2
    assert msg == "RESUME NAV -> ENRTRY"
    assert e.act_leg == 3
    assert e.mode == "LEG"
    assert e.suspended is False
    assert e.from_point.lat == 1.0 and e.from_point.lon == pytest.approx(nm_to_deg_lon(6.0))
    assert e.to_point.id == "ENRTRY"


@pytest.mark.parametrize("pt,turn", [("TF", ""), ("DF", ""), ("DF", "R")])
def test_resume_from_vectors_flies_a_tf_or_df_next_leg_direct_from_the_aircraft(pt, turn):
    # fix-gateway #174: the line from where the aircraft is, so the needle
    # reads centred at the RESUME. A DF's coded turn is not flown, even with
    # the track known: off vectors the RESUME is a fresh "proceed direct",
    # and on vectors ATC owns the turn (Bill, AER-6294). The track given is
    # one where the coded R is the long way round.
    e = engine.Engine()
    route = vector_route()
    route[2] = engine.Waypoint("ENRTRY", 0.0, nm_to_deg_lon(25.0), type=engine.TYPE_FIX, pt=pt, turn=turn)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)

    ac = (3.0 / 60.0, nm_to_deg_lon(6.0))  # 3 nm north of the next leg's line
    e.handle_command("2 RESUME", (ac[0], ac[1], True, 0.0))
    out = e.update(ac[0], ac[1], 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_LEG and out["wp_name"] == "ENRTRY"
    assert out["xtk"] == pytest.approx(0.0, abs=1e-3)
    assert out["crs"] == pytest.approx(geo.bearing_deg(ac[0], ac[1], 0.0, nm_to_deg_lon(25.0)), abs=0.1)
    assert out["turn"] == ""
    assert out["wp_from"] == ""  # present position, as after a DTO: no fix to name


def test_resume_from_vectors_intercepts_a_cf_next_legs_coded_course():
    # fix-gateway #174, KSBA FLOUT5: VA then CF FLOUT 197. A CF's path is
    # its coded course into the fix, so RESUME is an intercept of that
    # course, not a line from the aircraft: the needle shows the 3 nm the
    # aircraft is off it, and the course pointer the coded course.
    e = engine.Engine()
    route = vector_route()
    route[2] = engine.Waypoint("ENRTRY", 0.0, nm_to_deg_lon(25.0), type=engine.TYPE_FIX, pt="CF", crs=90.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)

    ac = (3.0 / 60.0, nm_to_deg_lon(6.0))
    ack, msg = e.handle_command("2 RESUME", (ac[0], ac[1], True))
    assert msg == "RESUME NAV -> ENRTRY"
    out = e.update(ac[0], ac[1], 120.0, 0.0, True, None, None, 1001.0)
    assert out["state"] == engine.STATE_LEG and out["wp_name"] == "ENRTRY"
    assert out["crs"] == pytest.approx(90.0, abs=0.1)
    assert abs(out["xtk"]) == pytest.approx(3.0, abs=0.02)
    assert out["wp_from"] == ""  # the VA ended at an altitude: no fix to name


def test_resume_from_vectors_with_no_next_leg_stays_suspended():
    e = engine.Engine()
    route = vector_route()[:2]  # nothing after the vector leg
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)

    ack, msg = e.handle_command("2 RESUME", (0.0, nm_to_deg_lon(1.0), True))
    assert ack == 2
    assert msg == "NO NEXT LEG"
    assert e.act_leg == 2
    assert e.suspended is True  # nothing safe to fly toward -- stay suspended


def test_resume_from_vectors_requires_position():
    e = engine.Engine()
    route = vector_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e.update(0.0, nm_to_deg_lon(1.0), 120.0, 0.0, True, None, None, 1000.0)

    ack, msg = e.handle_command("2 RESUME", (0.0, 0.0, False))
    assert ack == -2
    assert msg == "NO POSITION"
    assert e.suspended is True


# ---------------------------------------------------------------------------
# PA13 -- Tier-2 leg types: RF/AF arcs, CA/FA altitude-terminated legs,
# HM/HF/HA holds, PI procedure turns.
# ---------------------------------------------------------------------------

CTR = (34.0, -120.0)  # a real-ish arc center, away from the (0,0) "unset" sentinel


def arc_wp(id, lat, lon, radius_nm, turn, ctrlat=CTR[0], ctrlon=CTR[1]):
    return engine.Waypoint(id, lat, lon, pt="RF", dst=radius_nm, turn=turn, ctrlat=ctrlat, ctrlon=ctrlon)


def hold_wp(id, lat, lon, crs, dst, turn, pt="HM", alt=""):
    return engine.Waypoint(id, lat, lon, pt=pt, crs=crs, dst=dst, turn=turn, alt=alt)


# --- Load-time validation: guardrail 1 extends to incomplete Tier-2 data ---


def test_tier2_happy_path_routes_all_load_without_rejection():
    to_lat, to_lon = geo.destination_point(*CTR, 90.0, 10.0)
    a_lat, a_lon = geo.destination_point(*CTR, 0.0, 10.0)
    cases = {
        "RF": [wp("A", a_lat, a_lon), arc_wp("ARC", to_lat, to_lon, 10.0, "R")],
        "AF": [wp("A", a_lat, a_lon), arc_wp("ARC", to_lat, to_lon, 10.0, "L")],
        "CA": [wp("A", 0.0, 0.0), engine.Waypoint("LVL", 0.1, 0.1, pt="CA", crs=90.0, alt="+3500")],
        "FA": [wp("A", 0.0, 0.0), engine.Waypoint("FIX", 0.1, 0.1, pt="FA", crs=90.0, alt="+3500")],
        "HM": [wp("A", 0.0, 0.0), hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=5.0, turn="R", pt="HM")],
        "HF": [wp("A", 0.0, 0.0), hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=5.0, turn="L", pt="HF")],
        "HA": [wp("A", 0.0, 0.0), hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=5.0, turn="R", pt="HA", alt="+3000")],
        "PI": [wp("A", 0.0, 0.0), hold_wp("PT", 0.0, 1.0, crs=250.0, dst=10.0, turn="R", pt="PI")],
    }
    for label, route in cases.items():
        assert engine.unsupported_leg_reason(route) is None, label


@pytest.mark.parametrize(
    "leg,expected_reason",
    [
        (arc_wp("ARC", 0.0, 1.0, 10.0, turn=""), "BADTURN"),
        (arc_wp("ARC", 0.0, 1.0, 0.0, turn="R"), "BADRADIUS"),
        (engine.Waypoint("ARC", 0.0, 1.0, pt="RF", dst=10.0, turn="R", ctrlat=0.0, ctrlon=0.0), "BADCENTER"),
        (engine.Waypoint("LVL", 0.1, 0.1, pt="CA", crs=90.0, alt=""), "BADALT"),
        (engine.Waypoint("LVL", 0.1, 0.1, pt="CA", crs=90.0, alt="garbage"), "BADALT"),
        (engine.Waypoint("FIX", 0.1, 0.1, pt="FA", crs=90.0, alt=""), "BADALT"),
        (hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=5.0, turn="", pt="HM"), "BADTURN"),
        (hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=0.0, turn="R", pt="HF"), "BADLEGLEN"),
        (hold_wp("HOLD", 0.0, 1.0, crs=90.0, dst=5.0, turn="R", pt="HA", alt=""), "BADALT"),
        (hold_wp("PT", 0.0, 1.0, crs=250.0, dst=10.0, turn="", pt="PI"), "BADTURN"),
        (hold_wp("PT", 0.0, 1.0, crs=250.0, dst=0.0, turn="R", pt="PI"), "BADLEGLEN"),
    ],
)
def test_tier2_leg_missing_required_field_rejects_whole_route(leg, expected_reason):
    route = [wp("A", 0.0, 0.0), leg]
    reason = engine.unsupported_leg_reason(route)
    assert reason is not None and reason.startswith(expected_reason)


# --- RF/AF arcs: real circular geometry, not a straight-line trick ---------


def test_arc_geometry_xtk_sign_matches_turn_direction_atd_independent_of_radial_distance():
    e = engine.Engine()
    to_wp_r = arc_wp("ARC", *geo.destination_point(*CTR, 90.0, 10.0), 10.0, "R")

    on_lat, on_lon = geo.destination_point(*CTR, 45.0, 10.0)
    _, atd_on, xtk_on, dtk_on = e._arc_geometry(to_wp_r, on_lat, on_lon)
    assert xtk_on == pytest.approx(0.0, abs=1e-9)
    assert atd_on == pytest.approx(7.854, abs=1e-3)
    assert dtk_on == pytest.approx(135.0)

    out_lat, out_lon = geo.destination_point(*CTR, 45.0, 11.0)  # 1nm outside the arc
    _, atd_out, xtk_out, _ = e._arc_geometry(to_wp_r, out_lat, out_lon)
    assert xtk_out == pytest.approx(-1.0, abs=1e-3)  # outside a right (CW) turn is left of course
    assert atd_out == pytest.approx(atd_on, abs=1e-6)  # progress is angular, not radial

    in_lat, in_lon = geo.destination_point(*CTR, 45.0, 9.0)  # 1nm inside
    _, _, xtk_in, _ = e._arc_geometry(to_wp_r, in_lat, in_lon)
    assert xtk_in == pytest.approx(1.0, abs=1e-3)  # inside a right turn is right of course

    to_wp_l = arc_wp("ARC", *geo.destination_point(*CTR, 90.0, 10.0), 10.0, "L")
    _, _, xtk_out_l, _ = e._arc_geometry(to_wp_l, out_lat, out_lon)
    assert xtk_out_l == pytest.approx(1.0, abs=1e-3)  # sign flips for the opposite turn direction


def test_arc_sequences_to_next_leg_exactly_at_exit_radial():
    e = engine.Engine()
    a_lat, a_lon = geo.destination_point(*CTR, 0.0, 10.0)
    to_lat, to_lon = geo.destination_point(*CTR, 90.0, 10.0)
    route = [wp("A", a_lat, a_lon), arc_wp("ARCFIX", to_lat, to_lon, 10.0, "R"), wp("B", *CTR)]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (a_lat, a_lon, True))

    before_lat, before_lon = geo.destination_point(*CTR, 89.9, 10.0)
    out = e.update(before_lat, before_lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2
    assert out["wp_dis"] == pytest.approx(10.0 * math.radians(0.1), abs=1e-4)

    after_lat, after_lon = geo.destination_point(*CTR, 90.1, 10.0)
    out2 = e.update(after_lat, after_lon, 120.0, 0.0, True, None, None, 1001.0)
    assert out2["act_leg"] == 3
    assert out2.get("msg") == "SEQ ARCFIX -> B"


# --- CA/FA: altitude-terminated, never a distance guess --------------------


def test_ca_leg_holds_course_and_terminates_only_on_altitude():
    e = engine.Engine()
    lvl_lat, lvl_lon = geo.destination_point(0.0, 0.0, 90.0, 10.0)
    route = [wp("A", 0.0, 0.0), engine.Waypoint("CALVL", lvl_lat, lvl_lon, pt="CA", crs=90.0, alt="+3000"), wp("B", 0.0, nm_to_deg_lon(30.0))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    mid_lat, mid_lon = geo.destination_point(0.0, 0.0, 90.0, 3.0)
    below = e.update(mid_lat, mid_lon, 120.0, 0.0, True, None, None, 1000.0, alt_ft=2000.0)
    assert below["act_leg"] == 2
    assert below["crs"] == pytest.approx(90.0)  # the published course, not a bearing to the level-off estimate

    no_alt_data = e.update(mid_lat, mid_lon, 120.0, 0.0, True, None, None, 1001.0, alt_ft=None)
    assert no_alt_data["act_leg"] == 2  # no altitude input -- never a guessed termination

    above = e.update(mid_lat, mid_lon, 120.0, 0.0, True, None, None, 1002.0, alt_ft=3200.0)
    assert above["act_leg"] == 3
    assert above.get("msg") == "SEQ ALT -> B"  # no ident invented for where it terminated


def test_fa_leg_flies_to_fix_then_holds_course_to_altitude():
    e = engine.Engine()
    fix_lat, fix_lon = geo.destination_point(0.0, 0.0, 90.0, 10.0)
    route = [wp("A", 0.0, 0.0), engine.Waypoint("FAFIX", fix_lat, fix_lon, pt="FA", crs=90.0, alt="+3000"), wp("B", 0.0, nm_to_deg_lon(30.0))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))

    before_lat, before_lon = geo.destination_point(fix_lat, fix_lon, 90.0, -0.05)
    approaching = e.update(before_lat, before_lon, 120.0, 0.0, True, None, None, 1000.0, alt_ft=1000.0)
    assert approaching["act_leg"] == 2
    assert e._leg_phase is None  # still a plain fix arrival, not altitude-terminated yet

    past_lat, past_lon = geo.destination_point(fix_lat, fix_lon, 90.0, 0.05)
    just_past = e.update(past_lat, past_lon, 120.0, 0.0, True, None, None, 1001.0, alt_ft=1000.0)
    assert just_past["act_leg"] == 2  # not sequenced away -- now holding course past the fix
    assert e._leg_phase == engine.LEGPHASE_FA_COURSE

    further_lat, further_lon = geo.destination_point(fix_lat, fix_lon, 90.0, 2.0)
    done = e.update(further_lat, further_lon, 120.0, 0.0, True, None, None, 1002.0, alt_ft=3500.0)
    assert done["act_leg"] == 3
    assert done.get("msg") == "SEQ ALT -> B"


def _fly_alt_leg_level(pt, alt, levels_ft):
    """A CA or FA leg coded ``alt``, flown with the airplane leveling off
    along ``levels_ft`` (an autopilot capture, one sample a second). The
    FA is flown past its fix first. Returns the last update."""
    e = engine.Engine()
    fix_lat, fix_lon = geo.destination_point(0.0, 0.0, 90.0, 10.0)
    route = [wp("A", 0.0, 0.0), engine.Waypoint("LEG", fix_lat, fix_lon, pt=pt, crs=90.0, alt=alt),
             wp("B", 0.0, nm_to_deg_lon(30.0))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    t = 1000.0
    if pt == "FA":
        e.update(*geo.destination_point(fix_lat, fix_lon, 90.0, 0.05), 120.0, 0.0, True, None, None, t,
                 alt_ft=levels_ft[0])
        assert e._leg_phase == engine.LEGPHASE_FA_COURSE
    lat, lon = geo.destination_point(fix_lat, fix_lon, 90.0, 1.0)
    for alt_ft in levels_ft:
        t += 1.0
        out = e.update(lat, lon, 120.0, 0.0, True, None, None, t, alt_ft=alt_ft)
        if out["act_leg"] == 3:
            break
    return out


def _capture(start_ft, level_ft, n=60):
    """A capture's altitudes: from ``start_ft`` toward ``level_ft`` on a
    10 s time constant, never reaching it, then held there."""
    return [level_ft + (start_ft - level_ft) * math.exp(-i / 10.0) for i in range(n)] + [level_ft] * 30


def test_the_engine_and_the_reference_share_one_altitude_band():
    from fixgw.sim import refnav
    assert engine.ALT_TERM_BAND_FT == refnav.ALT_BAND_FT


@pytest.mark.parametrize("pt", ["CA", "FA"])
def test_an_altitude_leg_ends_when_the_airplane_levels_just_short_of_its_altitude(pt):
    # CALEG1 (fix-gateway#849): "course 096 until 2,000 ft" with 2,000
    # selected. The capture from below settles 10 to 20 ft short, and with
    # no band the leg never ended: NAV flew the course on.
    for alt, start, level in (("+2000", 1500.0, 1990.0), ("+2000", 1500.0, 1980.0),
                              ("-2000", 2500.0, 2010.0), ("-2000", 2500.0, 2020.0)):
        out = _fly_alt_leg_level(pt, alt, _capture(start, level))
        assert out["act_leg"] == 3, (alt, level)
        assert out.get("msg") == "SEQ ALT -> B"


@pytest.mark.parametrize("pt", ["CA", "FA"])
def test_an_altitude_leg_leveled_well_short_of_its_altitude_does_not_end(pt):
    # The band is the altimeter's error near sea level, not a way to turn
    # early: an airplane leveled 30 ft or more short is still short.
    for alt, start, level in (("+2000", 1500.0, 1970.0), ("+2000", 1500.0, 1900.0),
                              ("-2000", 2500.0, 2030.0), ("-2000", 2500.0, 2100.0)):
        out = _fly_alt_leg_level(pt, alt, _capture(start, level))
        assert out["act_leg"] == 2, (alt, level)


# --- HM/HF/HA holds and PI procedure turns: outbound/inbound state machine -


def _hold_route(pt, turn="R", alt=""):
    return [
        wp("A", 0.0, -nm_to_deg_lon(20.0)),
        hold_wp("HOLD", 0.0, 0.0, crs=90.0, dst=5.0, turn=turn, pt=pt, alt=alt),
        wp("B", 0.0, nm_to_deg_lon(20.0)),
    ]


def _circuit(gs=120.0, turn="R"):
    # The _hold_route hold: fix (0, 0), inbound 090, 5 nm legs.
    return hold_circuit_points(0.0, 0.0, 90.0, 5.0, turn, gs)


def _fly_circuit(e, t0, alt_ft=None, turn="R"):
    """TURN_OUT -> OUTBOUND -> TURN_IN -> INBOUND, then the fix passage."""
    past_turn_out, past_outbound, past_turn_in, past_fix = _circuit(turn=turn)
    for i, (phase, pos) in enumerate(((engine.LEGPHASE_OUTBOUND, past_turn_out),
                                      (engine.LEGPHASE_TURN_IN, past_outbound),
                                      (engine.LEGPHASE_INBOUND, past_turn_in))):
        e.update(*pos, 120.0, 0.0, True, None, None, t0 + i, alt_ft=alt_ft)
        assert e._leg_phase == phase
    return e.update(*past_fix, 120.0, 0.0, True, None, None, t0 + 3, alt_ft=alt_ft)


def test_hm_hold_repeats_until_resume_arms_exit_at_next_fix_passage():
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))

    # Arriving on the inbound course itself: a direct entry, straight into
    # the turn outbound.
    entry = e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert (e._leg_phase, e._hold_entry) == (engine.LEGPHASE_TURN_OUT, engine.HOLD_ENTRY_DIRECT)
    assert entry["act_leg"] == 2
    assert entry.get("phase") == "HOLD"

    no_exit = _fly_circuit(e, 1001.0)
    assert no_exit["act_leg"] == 2  # HM: no RESUME yet -- go around again
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT

    ack, msg = e.handle_command("2 RESUME", (0.0, nm_to_deg_lon(0.05), True))
    assert ack == 2 and msg == "HOLD EXIT ARMED"
    assert e.suspended is False

    exited = _fly_circuit(e, 1010.0)
    assert exited["act_leg"] == 3
    assert exited.get("msg") == "SEQ HOLD -> B"
    assert e._leg_phase is None
    assert e._hold_exit_requested is False


def test_hm_hold_in_the_last_slot_resume_says_no_next_leg_until_a_leg_is_added():
    # HOLDFIX4: the hold is the plan's last slot, so RESUME has nothing to
    # exit to. It says so, as off a vector leg, and the hold goes on.
    e = engine.Engine()
    load(e, _hold_route("HM")[:2], "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT

    ack, msg = e.handle_command("2 RESUME", (0.0, nm_to_deg_lon(0.05), True))
    assert ack == 2 and msg == "NO NEXT LEG"
    assert e._hold_exit_requested is False
    assert e.suspended is False

    held = _fly_circuit(e, 1001.0)
    assert held["act_leg"] == 2
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT

    # A later commit adds a leg after the hold: RESUME arms the exit.
    load(e, _hold_route("HM"), "T", 2)
    e.handle_command("3 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1010.0)
    ack, msg = e.handle_command("4 RESUME", (0.0, nm_to_deg_lon(0.05), True))
    assert ack == 4 and msg == "HOLD EXIT ARMED"

    exited = _fly_circuit(e, 1011.0)
    assert exited["act_leg"] == 3
    assert exited.get("msg") == "SEQ HOLD -> B"


def test_hf_hold_exits_automatically_after_one_circuit():
    e = engine.Engine()
    load(e, _hold_route("HF", turn="L"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    out = _fly_circuit(e, 1001.0, turn="L")
    assert out["act_leg"] == 3
    assert out.get("msg") == "SEQ HOLD -> B"


def test_ha_hold_repeats_until_altitude_then_exits():
    e = engine.Engine()
    load(e, _hold_route("HA", alt="+3000"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0, alt_ft=2000.0)

    below = _fly_circuit(e, 1001.0, alt_ft=2500.0)
    assert below["act_leg"] == 2  # below the coded altitude -- go around again
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT

    above = _fly_circuit(e, 1010.0, alt_ft=3200.0)
    assert above["act_leg"] == 3
    assert above.get("msg") == "SEQ HOLD -> B"


def test_ha_hold_exits_leveled_just_short_of_its_altitude_and_not_well_short():
    # CALEG1: the HA hold's altitude has the CA/FA band, climbing and
    # descending.
    for alt, level, exits in (("+3000", 2980.0, True), ("+3000", 2970.0, False),
                              ("-3000", 3020.0, True), ("-3000", 3030.0, False)):
        e = engine.Engine()
        load(e, _hold_route("HA", alt=alt), "T", 1)
        e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
        e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0, alt_ft=level)
        out = _fly_circuit(e, 1001.0, alt_ft=level)
        assert out["act_leg"] == (3 if exits else 2), (alt, level)


# --- Hold entries and the racetrack (fix-gateway#45) -----------------------


@pytest.mark.parametrize(
    "turn,arrival,expected",
    [
        # Right hold, inbound 090: the holding side is south, the outbound
        # course 270. Turning from 270 toward the south (200..270) is the
        # teardrop's 70 deg; toward the north up to 110 deg (270..020) the
        # parallel's; the other 180 deg (020..200, around through 090) direct.
        ("R", 90.0, "DIRECT"),
        ("R", 270.0, "TEARDROP"),
        ("R", 240.0, "TEARDROP"),
        ("R", 200.0, "TEARDROP"),
        ("R", 199.0, "DIRECT"),
        ("R", 300.0, "PARALLEL"),
        ("R", 20.0, "PARALLEL"),
        ("R", 21.0, "DIRECT"),
        # Left hold, inbound 090: the mirror image, holding side north.
        ("L", 90.0, "DIRECT"),
        ("L", 270.0, "TEARDROP"),
        ("L", 300.0, "TEARDROP"),
        ("L", 340.0, "TEARDROP"),
        ("L", 341.0, "DIRECT"),
        ("L", 240.0, "PARALLEL"),
        ("L", 160.0, "PARALLEL"),
        ("L", 159.0, "DIRECT"),
    ],
)
def test_hold_entry_sectors_follow_aim_5_3_8(turn, arrival, expected):
    assert engine.hold_entry(90.0, turn, arrival) == expected


def _hold_from(arrival_true, pt="HM", turn="R"):
    """_hold_route's hold, reached from 20 nm out on arrival_true."""
    a_lat, a_lon = geo.destination_point(0.0, 0.0, arrival_true + 180.0, 20.0)
    return [
        wp("A", a_lat, a_lon),
        hold_wp("HOLD", 0.0, 0.0, crs=90.0, dst=5.0, turn=turn, pt=pt),
        wp("B", 0.0, nm_to_deg_lon(20.0)),
    ], (a_lat, a_lon)


def test_parallel_entry_flies_the_outbound_course_one_minute_then_returns_inbound():
    # Right hold inbound 090, arriving on 300: the parallel sector. AIM
    # 5-3-8: parallel the holding course outbound on the non-holding side
    # for one minute (2.0 nm at 120 kt), turn back and return to the fix.
    e = engine.Engine()
    route, a = _hold_from(300.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (*a, True))

    at_fix = geo.destination_point(0.0, 0.0, 300.0, 0.01)
    out = e.update(*at_fix, 120.0, 0.0, True, None, None, 1000.0)
    assert (e._leg_phase, e._hold_entry) == (engine.LEGPHASE_ENTRY, engine.HOLD_ENTRY_PARALLEL)
    assert out["crs"] == pytest.approx(270.0, abs=0.01)
    assert out.get("phase") == "HOLD"

    e.update(*geo.destination_point(0.0, 0.0, 270.0, 1.9), 120.0, 0.0, True, None, None, 1001.0)
    assert e._leg_phase == engine.LEGPHASE_ENTRY
    back = e.update(*geo.destination_point(0.0, 0.0, 270.0, 2.05), 120.0, 0.0, True, None, None, 1002.0)
    assert e._leg_phase == engine.LEGPHASE_INBOUND
    assert back["crs"] == pytest.approx(90.0, abs=0.01)
    assert back["xtk"] == pytest.approx(0.0, abs=1e-6)  # still on the inbound course line

    # The return reaches the fix like any inbound leg, then the racetrack.
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1003.0)
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT
    assert e._hold_entry == engine.HOLD_ENTRY_PARALLEL


def test_teardrop_entry_flies_30_degrees_toward_the_holding_side():
    # Right hold inbound 090 (holding side south), arriving on 240.
    e = engine.Engine()
    route, a = _hold_from(240.0)
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (*a, True))
    out = e.update(*geo.destination_point(0.0, 0.0, 240.0, 0.01), 120.0, 0.0, True, None, None, 1000.0)
    assert (e._leg_phase, e._hold_entry) == (engine.LEGPHASE_ENTRY, engine.HOLD_ENTRY_TEARDROP)
    assert out["crs"] == pytest.approx(240.0, abs=HOLD_CRS_DEG)
    e.update(*geo.destination_point(0.0, 0.0, 240.0, 2.05), 120.0, 0.0, True, None, None, 1001.0)
    assert e._leg_phase == engine.LEGPHASE_INBOUND


def test_hf_hold_after_a_parallel_entry_exits_at_the_return_to_the_fix():
    # The entry is the course reversal: established inbound at the fix,
    # an HF (hold in lieu of a procedure turn) has nothing left to fly.
    e = engine.Engine()
    route, a = _hold_from(300.0, pt="HF")
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (*a, True))
    e.update(*geo.destination_point(0.0, 0.0, 300.0, 0.01), 120.0, 0.0, True, None, None, 1000.0)
    e.update(*geo.destination_point(0.0, 0.0, 270.0, 2.05), 120.0, 0.0, True, None, None, 1001.0)
    out = e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1002.0)
    assert out["act_leg"] == 3
    assert out.get("msg") == "SEQ HOLD -> B"


def _on_turn_out(e):
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.001), 120.0, 0.0, True, None, None, 1000.0)
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT


def test_turn_outbound_is_guided_round_a_standard_rate_half_circle():
    # Right hold inbound 090 at 120 kt: R = 120 / 188.5 nm, centred R south
    # of the fix. A quarter of the way round the aircraft heads south.
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    _on_turn_out(e)
    r = 120.0 / 188.5
    c_lat, c_lon = geo.destination_point_wgs84(0.0, 0.0, 180.0, r)
    on_lat, on_lon = geo.destination_point_wgs84(c_lat, c_lon, 90.0, r)
    out = e.update(on_lat, on_lon, 120.0, 0.0, True, None, None, 1001.0)
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT
    assert out["crs"] == pytest.approx(180.0, abs=HOLD_CRS_DEG)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-6)
    wide = e.update(*geo.destination_point_wgs84(c_lat, c_lon, 90.0, r + 0.1), 120.0, 0.0, True, None, None, 1002.0)
    # outside a right turn is left of track; read on the sphere, a WGS-84
    # distance is up to 0.6% long or short (meridian radius 3420 nm here)
    assert wide["xtk"] == pytest.approx(-0.1, rel=0.006)


def test_outbound_leg_is_the_reciprocal_course_on_the_racetrack_side():
    # The outbound leg is flown on the reciprocal course two turn radii
    # off the inbound course line: a pilot flying the reciprocal heading
    # from the end of the turn sees the needle centred, and the inbound
    # course extended reads two radii right of track (south of a westbound
    # leg is left, so the inbound line to the north is right).
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    _on_turn_out(e)
    past_turn_out, _, _, _ = _circuit()
    e.update(*past_turn_out, 120.0, 0.0, True, None, None, 1001.0)
    assert e._leg_phase == engine.LEGPHASE_OUTBOUND
    r = 120.0 / 188.5
    on_track = e.update(*geo.destination_point_wgs84(0.0, 0.0, 180.0, 2.0 * r), 120.0, 0.0, True, None, None, 1002.0)
    assert on_track["crs"] == pytest.approx(270.0, abs=HOLD_CRS_DEG)
    assert on_track["xtk"] == pytest.approx(0.0, abs=1e-4)
    on_inbound_line = e.update(*geo.destination_point(0.0, 0.0, 270.0, 1.0), 120.0, 0.0, True, None, None, 1003.0)
    assert on_inbound_line["xtk"] == pytest.approx(2.0 * r, rel=0.006)  # the sphere's scale, as above


def test_outbound_leg_ends_at_the_coded_along_track_distance_from_the_fix():
    # FAA-H-8083-16B ch. 3: for a GPS hold "the end of the outbound leg is
    # determined by the ATD". 5.0 nm coded: still outbound at 4.95 nm along
    # track, the turn inbound at 5.05 nm -- wherever the aircraft is across
    # track, so a pilot flying a heading gets the same cue.
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    _on_turn_out(e)
    past_turn_out, _, _, _ = _circuit()
    e.update(*past_turn_out, 120.0, 0.0, True, None, None, 1001.0)
    for across_nm in (0.0, 1.27, 2.5):
        e._leg_phase = engine.LEGPHASE_OUTBOUND
        lat, lon = geo.destination_point(*geo.destination_point(0.0, 0.0, 270.0, 4.95), 180.0, across_nm)
        e.update(lat, lon, 120.0, 0.0, True, None, None, 1002.0)
        assert e._leg_phase == engine.LEGPHASE_OUTBOUND, across_nm
        lat, lon = geo.destination_point(*geo.destination_point(0.0, 0.0, 270.0, 5.05), 180.0, across_nm)
        e.update(lat, lon, 120.0, 0.0, True, None, None, 1003.0)
        assert e._leg_phase == engine.LEGPHASE_TURN_IN, across_nm


def test_hold_as_the_last_slot_keeps_flying_the_racetrack():
    e = engine.Engine()
    load(e, _hold_route("HF")[:2], "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT
    out = _fly_circuit(e, 1001.0)
    assert out["act_leg"] == 2  # nothing to exit to, even for an HF
    assert e._leg_phase == engine.LEGPHASE_TURN_OUT


def test_pi_outbound_target_offsets_45_degrees_by_turn_direction():
    e = engine.Engine()
    to_wp_r = hold_wp("PT", 0.0, 0.0, crs=90.0, dst=5.0, turn="R", pt="PI")
    target_r = e._hold_outbound_target(to_wp_r, 0.0)
    assert geo.bearing_deg(0.0, 0.0, target_r.lat, target_r.lon) == pytest.approx(315.0, abs=1e-6)

    to_wp_l = hold_wp("PT", 0.0, 0.0, crs=90.0, dst=5.0, turn="L", pt="PI")
    target_l = e._hold_outbound_target(to_wp_l, 0.0)
    assert geo.bearing_deg(0.0, 0.0, target_l.lat, target_l.lon) == pytest.approx(225.0, abs=1e-6)


def test_pi_procedure_turn_exits_automatically_after_one_turn():
    e = engine.Engine()
    route = [
        wp("A", 0.0, -nm_to_deg_lon(20.0)),
        hold_wp("PT", 0.0, 0.0, crs=90.0, dst=5.0, turn="R", pt="PI"),
        wp("B", 0.0, nm_to_deg_lon(20.0)),
    ]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    entry = e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    assert entry.get("phase") == "PTURN"

    to_wp = hold_wp("PT", 0.0, 0.0, crs=90.0, dst=5.0, turn="R", pt="PI")
    target = e._hold_outbound_target(to_wp, 0.0)
    past_lat, past_lon = geo.destination_point(target.lat, target.lon, geo.bearing_deg(0.0, 0.0, target.lat, target.lon), 0.05)
    e.update(past_lat, past_lon, 120.0, 0.0, True, None, None, 1001.0)
    assert e._leg_phase == engine.LEGPHASE_INBOUND

    out = e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1002.0)
    assert out["act_leg"] == 3
    assert out.get("msg") == "SEQ PT -> B"


# --- Persistence round-trip includes the Tier-2 sub-leg state --------------


def test_persistence_round_trips_leg_phase_and_hold_exit_requested():
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    e.update(0.0, nm_to_deg_lon(0.05), 120.0, 0.0, True, None, None, 1000.0)
    e._hold_exit_requested = True

    d = e.to_persisted_dict()
    e2 = engine.Engine()
    e2.restore_from_dict(d)
    assert e2._leg_phase == engine.LEGPHASE_TURN_OUT
    assert e2._hold_exit_requested is True
    assert e2._hold_entry == engine.HOLD_ENTRY_DIRECT
    assert e2._hold_r_nm == pytest.approx(120.0 / 188.5)
    assert e2._hold_entry_nm == pytest.approx(2.0)


def test_state_file_from_before_hold_entries_resumes_the_hold():
    # A pre-#45 file has leg_phase OUTBOUND and none of the hold fields: the
    # radius is re-derived from the GS of the first cycle after restore.
    e = engine.Engine()
    load(e, _hold_route("HM"), "T", 1)
    e.handle_command("1 ACT 2", (0.0, -nm_to_deg_lon(20.0), True))
    d = e.to_persisted_dict()
    d["leg_phase"] = engine.LEGPHASE_OUTBOUND
    for k in ("hold_entry", "hold_r_nm", "hold_entry_nm"):
        del d[k]
    e2 = engine.Engine()
    e2.restore_from_dict(d)
    r = 120.0 / 188.5
    out = e2.update(*geo.destination_point_wgs84(0.0, 0.0, 180.0, 2.0 * r), 120.0, 0.0, True, None, None, 1000.0)
    assert e2._leg_phase == engine.LEGPHASE_OUTBOUND
    assert out["crs"] == pytest.approx(270.0, abs=HOLD_CRS_DEG)
    assert out["xtk"] == pytest.approx(0.0, abs=1e-4)


# ---------------------------------------------------------------------------
# Past the TO: DTK is the leg course extended through the TO, never its
# reciprocal (fix-gateway#35). A mid-latitude leg on a 304-ish course (the
# RZS -> KSMX geometry the FP7 HSI check found it on), so meridian
# convergence is real and the course is not a cardinal one.
# ---------------------------------------------------------------------------

PAST_TO_LAT, PAST_TO_LON = 34.6, -120.0
PAST_TO_COURSE = 304.0


def diagonal_route(specs):
    """specs: [(id, nm from the first point, type, flags)] along a great
    circle leaving (PAST_TO_LAT, PAST_TO_LON) on PAST_TO_COURSE."""
    out = []
    for id, nm, type, flags in specs:
        lat, lon = geo.destination_point(PAST_TO_LAT, PAST_TO_LON, PAST_TO_COURSE, nm)
        out.append(wp(id, lat, lon, type=type, flags=flags))
    return out


def inbound_course(fr, to):
    """The leg's true course as it arrives at the TO (final bearing)."""
    return geo.wrap360(geo.bearing_deg(to.lat, to.lon, fr.lat, fr.lon) + 180.0)


def past_to(fr, to, past_nm, right_nm=0.0):
    """A point past_nm beyond the TO along the extended leg, then right_nm
    to the right of it (positive = right of the extended track)."""
    crs = inbound_course(fr, to)
    lat, lon = geo.destination_point(to.lat, to.lon, crs, past_nm)
    if right_nm:
        lat, lon = geo.destination_point(lat, lon, geo.wrap360(crs + 90.0), right_nm)
    return lat, lon


def angle_diff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def assert_extended_course(out, fr, to, right):
    assert out["tf"] == engine.TF_FROM
    assert angle_diff(out["crs"], inbound_course(fr, to)) < 0.01
    if right:
        # Right of the extended track: XTK positive, needle deflects left
        # (fly left) against a pointer on the inbound course.
        assert out["xtk"] > 0.0
        assert out["cdi"] < 0.0


@pytest.mark.parametrize("right", [False, True])
def test_past_last_waypoint_course_continues_through_it(right):
    route = diagonal_route([
        ("A", 0.0, engine.TYPE_FIX, 0),
        ("B", 20.0, engine.TYPE_FIX, 0),
        ("C", 40.0, engine.TYPE_FIX, 0),
    ])
    e = engine.Engine()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (route[1].lat, route[1].lon, True))
    lat, lon = past_to(route[1], route[2], 0.5, 0.3 if right else 0.0)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert_extended_course(out, route[1], route[2], right)


@pytest.mark.parametrize("right", [False, True])
def test_past_map_auto_susp_course_continues_along_final(right):
    route = diagonal_route([
        ("IAF", 0.0, engine.TYPE_FIX, engine.FLAG_IAF),
        ("FAF", 5.0, engine.TYPE_FIX, engine.FLAG_FAF),
        ("MAP", 10.0, engine.TYPE_MAPPOINT, engine.FLAG_MAP),
        ("MAHP", 12.0, engine.TYPE_FIX, engine.FLAG_MAHP),
    ])
    route[3] = wp("MAHP", *geo.destination_point(route[2].lat, route[2].lon, 34.0, 2.0),
                  type=engine.TYPE_FIX, flags=engine.FLAG_MAHP)  # missed turns off final
    e = engine.Engine()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 3", (route[1].lat, route[1].lon, True))
    lat, lon = past_to(route[1], route[2], 0.5, 0.15 if right else 0.0)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 3
    assert out["state"] == engine.STATE_SUSP
    assert out["cdiscale"] == pytest.approx(0.3)
    assert_extended_course(out, route[1], route[2], right)


@pytest.mark.parametrize("right", [False, True])
def test_suspended_past_intermediate_waypoint_course_continues_through_it(right):
    route = diagonal_route([
        ("A", 0.0, engine.TYPE_FIX, 0),
        ("B", 20.0, engine.TYPE_FIX, 0),
        ("C", 40.0, engine.TYPE_FIX, 0),
    ])
    e = engine.Engine()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (route[0].lat, route[0].lon, True))
    e.handle_command("2 SUSP", (route[0].lat, route[0].lon, True))
    lat, lon = past_to(route[0], route[1], 0.5, 0.3 if right else 0.0)
    out = e.update(lat, lon, 120.0, 0.0, True, None, None, 1000.0)
    assert out["act_leg"] == 2  # suspended: B is not sequenced
    assert out["state"] == engine.STATE_SUSP
    assert_extended_course(out, route[0], route[1], right)


def test_desired_track_is_continuous_through_the_to_waypoint():
    # Straddling the TO by a hair either side, DTK must not jump.
    route = diagonal_route([("A", 0.0, 0, 0), ("B", 20.0, 0, 0)])
    fr, to = route
    crs = inbound_course(fr, to)
    for d in (-0.01, -0.0001, 0.0001, 0.01, 5.0):
        lat, lon = geo.destination_point(to.lat, to.lon, crs, d)
        dtk = geo.desired_track_true(fr.lat, fr.lon, to.lat, to.lon, lat, lon)
        assert angle_diff(dtk, crs) < 0.1, d


def test_no_integrity_data_waits_out_a_sequencing_message_instead_of_vanishing():
    # pyEfis FHA NAV-9: the engine marked NO INTEGRITY DATA posted before it
    # checked FPLMSG was free, so a SEQ message in the same cycle swallowed
    # it for the whole activation.  It now posts on the next free cycle.
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    e._pending_msg = None
    e._integrity_msg_posted = False

    real = e._compute_phase_and_integrity

    def with_seq(out, *args):
        e._pending_msg = "SEQ A -> B"
        return real(out, *args)

    e._compute_phase_and_integrity = with_seq
    out = e.update(0.0, nm_to_deg_lon(1), 120.0, 0.0, True, None, None, 1000.0)
    assert out.get("msg") == "SEQ A -> B"

    e._compute_phase_and_integrity = real
    out = e.update(0.0, nm_to_deg_lon(2), 120.0, 0.0, True, None, None, 1001.0)
    assert out.get("msg") == "NO INTEGRITY DATA"


@pytest.mark.parametrize("monitored", [True, False])
def test_integmon_reports_whether_the_bound_is_a_protection_level(monitored):
    e = engine.Engine()
    route = [wp("A", 0.0, 0.0), wp("B", 0.0, nm_to_deg_lon(5))]
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    out = e.update(0.0, nm_to_deg_lon(1), 120.0, 0.0, True, True, 0.1, 1000.0, integrity_monitored=monitored)
    assert out["integmon"] is monitored
    # Failed guidance (fix type lost) still reports it: the monitor's state
    # is not the position's.
    out = e.update(0.0, nm_to_deg_lon(1), 120.0, 0.0, True, False, 0.1, 1001.0, integrity_monitored=monitored)
    assert out["integmon"] is monitored
