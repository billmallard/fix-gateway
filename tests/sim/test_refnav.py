"""The reference navigator (SYN1) on its own: geometry, sequencing, CDI
scaling and hold entries, checked against GeographicLib directly and
against the standards' numbers -- never against the engine."""

import math
from pathlib import Path

import pytest

from fixgw.sim import refnav
from fixgw.sim.cifp import Cifp

CIFP = Path(__file__).resolve().parents[2] / "src/fixgw/sim/profiles/cifp/FAACIFP18-2611-KSMX-R30"
MV = -11.9


@pytest.fixture(scope="module")
def cifp():
    return Cifp(CIFP)


@pytest.fixture(scope="module")
def legs(cifp):
    return refnav.legs_from_cifp(cifp, "KSMX", "R30", "GVO", MV)


def test_cifp_header_cycle_and_a_decoded_fix(cifp):
    assert cifp.cycle == "2611"
    # SUSAP KSMXK2CANIBY K20    W     N34500954W120242388 ... E0119
    f = cifp.fix("ANIBY", airport="KSMX")
    assert f.lat == pytest.approx(34 + 50 / 60 + 9.54 / 3600, abs=1e-9)
    assert f.lon == pytest.approx(-(120 + 24 / 60 + 23.88 / 3600), abs=1e-9)
    assert f.magvar_east == pytest.approx(11.9)


def test_procedure_legs_merge_the_double_coded_iaf_and_keep_the_missed(legs):
    assert [(lg.pt, lg.ident) for lg in legs] == [
        ("IF", "GVO"), ("TF", "NIRLE"), ("TF", "ELZUS"), ("TF", "PAMJI"), ("TF", "CIMSO"),
        ("TF", "ANIBY"), ("TF", "RW30"), ("CA", ""), ("DF", "HANNU"), ("TF", "WINCH"), ("HM", "WINCH")]
    by = {lg.ident: lg for lg in legs if lg.ident}
    assert by["CIMSO"].faf and by["RW30"].map and by["RW30"].flyover
    ca = legs[7]
    assert ca.first_missed and ca.alt_ft == 661.0
    assert ca.course_true == pytest.approx(316.5 - MV)
    hm = legs[-1]
    assert (hm.turn, hm.leg_nm) == ("L", 4.0)
    assert hm.course_true == pytest.approx(121.4 - MV)


def test_unsupported_leg_type_refuses_the_whole_procedure(cifp, monkeypatch):
    real = cifp.approach_legs

    def with_rf(airport, approach):
        out = real(airport, approach)
        out[4] = out[4].__class__(**{**out[4].__dict__, "path_term": "RF"})
        return out

    monkeypatch.setattr(cifp, "approach_legs", with_rf)
    with pytest.raises(refnav.ReferenceError_, match="RF"):
        refnav.legs_from_cifp(cifp, "KSMX", "R30", "GVO", MV)


@pytest.mark.parametrize("side_deg,expected", [(90.0, 1.0), (-90.0, -1.0)])
def test_cross_track_sign_and_size_on_the_ellipsoid(side_deg, expected):
    line = refnav.GeoLine.between(34.72, -120.33, 34.89, -120.45)
    mid_lat, mid_lon, azi = line.position(5.0)
    lat, lon = refnav.direct(mid_lat, mid_lon, azi + side_deg, 1.0)
    s, xtk, az_abeam = line.project(lat, lon)
    assert xtk == pytest.approx(expected, abs=1e-6)
    assert s == pytest.approx(5.0, abs=1e-6)
    assert az_abeam == pytest.approx(azi, abs=1e-6)


def _nav(legs, active_ident, position=None):
    k = next(i for i, lg in enumerate(legs) if lg.ident == active_ident and i > 0)
    return refnav.ReferenceNavigator(legs, MV, (34.8994, -120.4581), k, 110.0, position=position)


def _on_leg(legs, k, before_nm, side_nm=0.0):
    a, b = legs[k - 1], legs[k]
    line = refnav.GeoLine.between(a.lat, a.lon, b.lat, b.lon)
    lat, lon, azi = line.position(line.length_nm - before_nm)
    if side_nm:
        lat, lon = refnav.direct(lat, lon, azi + 90.0, side_nm)
    return lat, lon, azi


def test_right_of_track_reads_negative_cdi_and_magnetic_course(legs):
    nav = _nav(legs, "PAMJI")
    lat, lon, azi = _on_leg(legs, 3, 3.0, side_nm=0.5)
    o = nav.update(0.0, lat, lon, 2500.0, 110.0, azi)
    assert o.xtk_nm == pytest.approx(0.5, abs=1e-3)
    assert o.scale_nm == 1.0 and o.cdi == pytest.approx(-0.5, abs=1e-3)
    assert o.crs_mag == pytest.approx(refnav.wrap360(o.dtk_true + MV))


@pytest.mark.parametrize("d_faf,scale", [(2.0, 1.0), (1.0, 0.65), (0.5, 0.475), (0.1, 0.335)])
def test_cdi_scale_ramps_over_the_two_miles_before_the_faf(legs, d_faf, scale):
    nav = _nav(legs, "CIMSO")
    k = nav.i
    lat, lon, azi = _on_leg(legs, k, d_faf + 1e-6)
    o = nav.update(0.0, lat, lon, 2200.0, 110.0, azi)
    assert o.wpt == "CIMSO" and o.scale_nm == pytest.approx(scale, abs=1e-4)


# TURN1 (AER-4759): a fly-by turn is sized from a nominal 15 deg bank, the
# Garmin guides' figure, not rate one: at 110 kt,
# (110 * 1852 / 3600 m/s)^2 / (9.80665 tan 15) = 1218.7 m = 0.6580 nm
# (rate one, 0.5836 nm, until then). Holds keep rate one or 25 deg.
FLYBY_R_110 = 0.6580


def test_fly_by_turn_radius_is_a_15_deg_bank_and_the_hold_radius_rate_one():
    assert refnav.flyby_turn_radius_nm(110.0) == pytest.approx(FLYBY_R_110, abs=1e-4)
    assert refnav.turn_radius_nm(110.0) == pytest.approx(110.0 / 188.5, abs=1e-3)


def test_fly_by_fix_turns_at_anticipation_sequences_at_bisector_fly_over_abeam(legs):
    # HANNU is fly-by into HANNU-WINCH. Turn start, R*tan(delta/2) early:
    # course and cross-track move to HANNU-WINCH, the TO waypoint stays
    # HANNU (AER-4675). Past the turn bisector -- here just past HANNU on
    # the outbound leg -- the waypoint sequences.
    nav = _nav(legs, "HANNU", position=(34.90, -120.44))
    hannu, winch = legs[8], legs[9]
    line = nav._line
    d_out = refnav.inverse(hannu.lat, hannu.lon, winch.lat, winch.lon)[1]
    _, _, az_in = line.position(line.length_nm)
    delta = abs(refnav.wrap180(d_out - az_in))
    assert delta > 10.0
    lead = FLYBY_R_110 * math.tan(math.radians(delta / 2))
    lead += refnav.roll_in_lead_nm(110.0, lead)      # ROLLIN1: turn start leads the arc
    lat, lon, _ = line.position(line.length_nm - lead - 0.01)
    o = nav.update(0.0, lat, lon, 3000.0, 110.0, az_in)
    assert o.wpt == "HANNU" and o.dtk_true == pytest.approx(az_in, abs=0.1)
    lat, lon, _ = line.position(line.length_nm - lead + 0.01)
    o = nav.update(1.0, lat, lon, 3000.0, 110.0, az_in)
    assert o.wpt == "HANNU" and o.pt == "DF"
    assert o.dtk_true == pytest.approx(d_out, abs=0.1)
    assert o.dis_nm == pytest.approx(lead - 0.01, abs=0.005)
    assert not nav.sequences
    lat, lon = refnav.direct(hannu.lat, hannu.lon, d_out, 0.01)
    o = nav.update(2.0, lat, lon, 3000.0, 110.0, d_out)
    assert o.wpt == "WINCH"
    assert [(sq.from_ident, sq.to_ident) for sq in nav.sequences] == [("HANNU", "WINCH")]
    # WINCH (TF) is coded fly-over: still WINCH TF 0.05 nm before, the hold only once abeam
    k = nav.i
    lat, lon, azi = _on_leg(legs, k, 0.05)
    o = nav.update(3.0, lat, lon, 4000.0, 110.0, azi)
    assert (o.wpt, o.pt) == ("WINCH", "TF")
    lat, lon, azi = _on_leg(legs, k, -0.01)
    o = nav.update(4.0, lat, lon, 4000.0, 110.0, azi)
    assert (o.wpt, o.pt) == ("WINCH", "HM")


def test_fly_by_cross_track_is_from_the_turn_arc_until_its_end(legs):
    # AER-4715: from turn start at HANNU to the end of the turn's arc, on
    # both sides of the bisector, cross-track is from the arc tangent to
    # both legs `lead` from the fix. The arc here is built from the fix, on
    # the bisector, not from the tangent point as refnav builds it.
    nav = _nav(legs, "HANNU", position=(34.90, -120.44))
    hannu, winch = legs[8], legs[9]
    line = nav._line
    d_out = refnav.inverse(hannu.lat, hannu.lon, winch.lat, winch.lon)[1]
    _, _, az_in = line.position(line.length_nm)
    delta = refnav.wrap180(d_out - az_in)
    half = math.radians(abs(delta)) / 2
    lead = FLYBY_R_110 * math.tan(half)
    radius = lead / math.tan(half)
    inside = refnav.wrap360(az_in + 180.0 + refnav.wrap180(d_out - az_in - 180.0) / 2.0)
    c_lat, c_lon = refnav.direct(hannu.lat, hannu.lon, inside, lead / math.sin(half))
    # Tangent to the outbound course at its end, too: the centre is radius
    # abeam the exit point.
    e_lat, e_lon = refnav.direct(hannu.lat, hannu.lon, d_out, lead)
    assert refnav.inverse(c_lat, c_lon, e_lat, e_lon)[0] == pytest.approx(radius, abs=1e-4)

    lat, lon, _ = line.position(line.length_nm - lead + 0.005)
    o = nav.update(0.0, lat, lon, 3000.0, 110.0, az_in)
    assert o.wpt == "HANNU" and o.dtk_true == pytest.approx(d_out, abs=0.1)
    assert o.xtk_nm == pytest.approx(0.0, abs=0.002)
    s_az = refnav.inverse(c_lat, c_lon, lat, lon)[1]
    sign = 1.0 if delta > 0 else -1.0
    seen = set()
    for k, f in enumerate((0.1, 0.3, 0.5, 0.7, 0.9)):
        az = s_az + sign * f * abs(delta)
        lat, lon = refnav.direct(c_lat, c_lon, az, radius)
        o = nav.update(1.0 + k, lat, lon, 3000.0, 110.0, az + sign * 90.0)
        seen.add(o.wpt)
        assert o.xtk_nm == pytest.approx(0.0, abs=0.002), f
        assert o.dtk_true == pytest.approx(d_out, abs=0.5)
    assert seen == {"HANNU", "WINCH"}   # both sides of the bisector
    # Outside the arc by 0.1 nm, in its second half: outside a right turn
    # is left of the path, and the other way round.
    lat, lon = refnav.direct(c_lat, c_lon, s_az + sign * 0.8 * abs(delta), radius + 0.1)
    o = nav.update(6.0, lat, lon, 3000.0, 110.0, d_out)
    assert o.xtk_nm == pytest.approx(-0.1 * sign, abs=0.002)
    # Past the arc's end, the WINCH leg's own line again.
    lat, lon = refnav.direct(hannu.lat, hannu.lon, d_out, lead + 0.2)
    o = nav.update(7.0, lat, lon, 3000.0, 110.0, d_out)
    assert nav._arc is None
    assert o.xtk_nm == pytest.approx(nav._line.project(lat, lon)[1], abs=1e-9)


def _turn_legs(turn_deg, flyover=False):
    # A 10 nm leg north into B, then 10 nm on, turning turn_deg right at B.
    b = (34.8, -120.4)
    a = refnav.direct(*b, 180.0, 10.0)
    c = refnav.direct(*b, turn_deg, 10.0)
    return [refnav.RefLeg("IF", "A", *a), refnav.RefLeg("TF", "B", *b, flyover=flyover),
            refnav.RefLeg("TF", "C", *c)]


@pytest.mark.parametrize("turn_deg", [121.0, 150.0, 179.0])
def test_fly_by_turn_over_120_deg_is_flown_as_a_fly_over(turn_deg):
    # TURN2 (AER-4760, Bill's card 2026-11-04): row 3 of brief 3.3.1. Until
    # then the reference refused the turn (#122). Now there is no lead: 0.5
    # nm before B, inside the 1.14 nm a 120 deg turn leads by at 110 kt, the
    # course is still the leg into B. Just past abeam B it sequences, and
    # the cross-track is from the B->C line, with no arc.
    lg = _turn_legs(turn_deg)
    nav = refnav.ReferenceNavigator(lg, MV, (lg[1].lat, lg[1].lon), 1, 110.0)
    lat, lon, azi = _on_leg(lg, 1, 0.5)
    o = nav.update(0.0, lat, lon, 3000.0, 110.0, azi)
    assert o.wpt == "B" and o.dtk_true == pytest.approx(0.0, abs=0.1)
    assert nav._arc is None
    lat, lon, azi = _on_leg(lg, 1, -0.05)
    o = nav.update(1.0, lat, lon, 3000.0, 110.0, azi)
    assert o.wpt == "C" and nav._arc is None
    line = refnav.GeoLine.between(lg[1].lat, lg[1].lon, lg[2].lat, lg[2].lon)
    assert o.xtk_nm == pytest.approx(line.project(lat, lon)[1], abs=1e-6)


@pytest.mark.parametrize("turn_deg", [119.6, 120.0, 120.4])
def test_a_fly_by_turn_within_half_a_degree_of_120_is_refused(turn_deg):
    # QA on #126 (AER-4785): the engine's sphere and the reference's WGS-84
    # read a turn near 120 deg up to 0.29 deg apart, so the two can land on
    # opposite sides of the limit and the comparison would fail a correct
    # engine. Inside the band the reference does not judge.
    lg = _turn_legs(turn_deg)
    nav = refnav.ReferenceNavigator(lg, MV, (lg[1].lat, lg[1].lon), 1, 110.0)
    lat, lon, azi = _on_leg(lg, 1, 5.0)
    with pytest.raises(refnav.ReferenceError_, match=r"too close for the reference to tell fly-by from fly-over"):
        nav.update(0.0, lat, lon, 3000.0, 110.0, azi)


@pytest.mark.parametrize("turn_deg, expect_turned", [(119.0, True), (121.0, False)])
def test_just_outside_the_band_a_turn_is_flown_by_its_side_of_120(turn_deg, expect_turned):
    # 119 is a fly-by (the course turns 0.5 nm before B), 121 a fly-over.
    lg = _turn_legs(turn_deg)
    nav = refnav.ReferenceNavigator(lg, MV, (lg[1].lat, lg[1].lon), 1, 110.0)
    lat, lon, azi = _on_leg(lg, 1, 0.5)
    o = nav.update(0.0, lat, lon, 3000.0, 110.0, azi)
    assert o.wpt == "B"
    assert o.dtk_true == pytest.approx(turn_deg if expect_turned else 0.0, abs=0.1)


@pytest.mark.parametrize("turn_deg, flyover", [(119.0, False), (150.0, True)], ids=["fly-by-119", "fly-over-150"])
def test_a_fly_by_turn_to_120_deg_or_a_fly_over_turn_is_still_flown(turn_deg, flyover):
    lg = _turn_legs(turn_deg, flyover)
    nav = refnav.ReferenceNavigator(lg, MV, (lg[1].lat, lg[1].lon), 1, 110.0)
    lat, lon, azi = _on_leg(lg, 1, 5.0)
    assert nav.update(0.0, lat, lon, 3000.0, 110.0, azi).wpt == "B"
    lat, lon, azi = _on_leg(lg, 1, -0.05)     # just past abeam B: sequenced either way
    assert nav.update(1.0, lat, lon, 3000.0, 110.0, azi).wpt == "C"


@pytest.mark.parametrize("turn_deg", [90.0, 105.0, 119.0])
def test_turn_start_lead_between_90_and_120_deg_is_r_tan_half_the_turn_at_the_fix(turn_deg):
    # QA on #122: with the 120 deg cap gone nothing pinned the lead in this
    # range. The lead is R tan(delta/2) with delta the turn at the fix.
    lg = _turn_legs(turn_deg)
    nav = refnav.ReferenceNavigator(lg, MV, (lg[1].lat, lg[1].lon), 1, 110.0)
    lead = FLYBY_R_110 * math.tan(math.radians(turn_deg / 2.0))
    lead += refnav.roll_in_lead_nm(110.0, lead)      # ROLLIN1: turn start leads the arc
    lat, lon, azi = _on_leg(lg, 1, lead + 0.003)
    assert nav.update(0.0, lat, lon, 3000.0, 110.0, azi).dtk_true == pytest.approx(0.0, abs=0.1)
    lat, lon, azi = _on_leg(lg, 1, lead - 0.003)
    o = nav.update(1.0, lat, lon, 3000.0, 110.0, azi)
    assert o.wpt == "B" and o.dtk_true == pytest.approx(turn_deg, abs=0.1)


def test_map_suspends_until_the_pilot_goes_missed(legs):
    nav = _nav(legs, "RW30")
    k = nav.i
    lat, lon, azi = _on_leg(legs, k, -0.3)
    o = nav.update(0.0, lat, lon, 330.0, 110.0, azi)
    assert nav.map_suspended and o.wpt == "RW30" and o.scale_nm == 0.3
    o = nav.update(1.0, lat, lon, 900.0, 110.0, azi)        # altitude alone never leaves the MAP
    assert o.wpt == "RW30"
    nav.go_missed(2.0, (lat, lon))
    o = nav.update(2.0, lat, lon, 400.0, 110.0, azi)
    assert (o.pt, o.wpt, o.scale_nm) == ("CA", "", 1.0)
    assert o.crs_mag == pytest.approx(316.5, abs=0.2)
    o = nav.update(3.0, lat, lon, 661.0, 110.0, azi)          # CA ends at the altitude
    assert (o.pt, o.wpt) == ("DF", "HANNU")


def test_go_missed_before_the_map_is_refused(legs):
    nav = _nav(legs, "ANIBY")
    with pytest.raises(refnav.ReferenceError_):
        nav.go_missed(0.0, (34.8, -120.4))


def _hold(turn, inbound, arrival):
    leg = refnav.RefLeg("HM", "X", 35.0, -120.0, course_true=inbound, turn=turn, leg_nm=4.0)
    return refnav._Hold(leg, 0.6, arrival, 4.0)


@pytest.mark.parametrize("turn,arrival,entry", [
    # arrival track relative to the outbound course (inbound + 180)
    ("R", 180.0, "DIRECT"),        # straight in on the inbound course
    ("R", 0.0 - 30.0, "TEARDROP"),  # 30 deg toward the holding side (left of outbound for right turns)
    ("R", 0.0 + 30.0, "PARALLEL"),
    ("L", 0.0 + 30.0, "TEARDROP"),
    ("L", 0.0 - 30.0, "PARALLEL"),
    ("L", 0.0 - 120.0, "DIRECT"),
    ("R", 0.0 + 120.0, "DIRECT"),
])
def test_hold_entry_sectors(turn, arrival, entry):
    inbound = 180.0                 # outbound 000
    assert _hold(turn, inbound, refnav.wrap360(arrival)).entry == entry


def test_hold_racetrack_guidance_is_centred_on_every_element():
    h = _hold("L", 90.0, 90.0)        # inbound east, holding side north; straight in, direct entry
    assert h.entry == "DIRECT"
    R, L = h.R, h.L

    def at(x, y):
        # local plane -> lat/lon through the same azimuthal-equidistant map
        d = math.hypot(x, y)
        return refnav.direct(h.leg.lat, h.leg.lon, math.degrees(math.atan2(x, y)), d)

    # walk the racetrack: turn 1 top, outbound middle, turn 2 far end, inbound middle
    for (x, y), phase, dtk in [((R, R), "TURN1", 0.0), ((-L / 2, 2 * R), "OUTBOUND", 270.0),
                               ((-L - R, R), "TURN2", 180.0), ((-L / 2, 0.0), "INBOUND", 90.0),
                               ((0.01, 0.0), "TURN1", 90.0)]:
        lat, lon = at(x, y)
        g_dtk, xtk, _ = h.guidance(lat, lon, 1.83)
        assert h.phase == phase
        assert xtk == pytest.approx(0.0, abs=2e-3)
        assert abs(refnav.wrap180(g_dtk - dtk)) < 1.5
    assert h.circuits == 1


# -- a DF's coded turn (AER-4541) ---------------------------------------------

def _coded_df_legs(turn):
    # A runway A, a CA on 090 true to 1,000 ft, then a DF to X, 130 deg to
    # the left of the climb-out 5 nm away: right is a 230 deg turn.
    a = (34.8, -120.4)
    p = refnav.direct(*a, 90.0, 2.0)
    x = refnav.direct(*p, 90.0 - 130.0, 5.0)
    return [refnav.RefLeg("TF", "A", *a), refnav.RefLeg("CA", course_true=90.0, alt_ft=1000.0),
            refnav.RefLeg("DF", "X", *x, turn=turn)], p


def test_the_reference_reads_a_df_turn_direction_from_the_cifp():
    cifp = Cifp(CIFP.parent / "FAACIFP18-2611-KSSF-R28")
    lg = refnav.legs_from_cifp(cifp, "KSSF", "R28", "XTEND", -3.0)
    df = next(x for x in lg if x.pt == "DF")
    assert (df.ident, df.turn) == ("GANLE", "R")


@pytest.mark.parametrize("turn", ["R", "L"])
def test_a_coded_df_turns_the_coded_way_on_a_rate_one_circle_then_flies_the_tangent_to_the_fix(turn):
    lg, p = _coded_df_legs(turn)
    nav = refnav.ReferenceNavigator(lg, MV, (34.0, -120.0), 1, 110.0)
    o = nav.update(0.0, *p, 1000.0, 110.0, 90.0)       # the CA ends here, on 090
    assert (o.pt, o.wpt, o.turn_hint, o.phase) == ("DF", "X", turn, "DF TURN")
    assert o.dtk_true == pytest.approx(90.0, abs=0.01) and o.xtk_nm == pytest.approx(0.0, abs=1e-6)
    # Around the circle: centre R to the turn side of P, rate one at 110 kt.
    r = refnav.turn_radius_nm(110.0)
    side = 90.0 + (90.0 if turn == "R" else -90.0)
    c = refnav.direct(*p, side, r)
    start_az = refnav.inverse(*c, *p)[1]
    sign = 1.0 if turn == "R" else -1.0
    seen = []
    for k, swept in enumerate(range(10, 400, 10)):
        q = refnav.direct(*c, start_az + sign * swept, r)
        o = nav.update(1.0 + k, *q, 1000.0, 110.0, 0.0)
        if o.phase != "DF TURN":
            break
        assert o.xtk_nm == pytest.approx(0.0, abs=1e-6)
        assert refnav.wrap180(o.dtk_true - 90.0 - sign * swept) == pytest.approx(0.0, abs=0.05)
        seen.append(swept)
    # Out of the turn: the line from where the circle's tangent points at X.
    t = nav._line
    assert refnav.inverse(t.lat, t.lon, *c)[0] == pytest.approx(r, abs=1e-6)
    tangent_az = refnav.inverse(*c, t.lat, t.lon)[2] + sign * 90.0
    assert refnav.wrap180(t.azimuth - tangent_az) == pytest.approx(0.0, abs=0.05)
    assert refnav.inverse(t.lat, t.lon, lg[2].lat, lg[2].lon)[1] == pytest.approx(t.azimuth, abs=1e-9)
    assert o.turn_hint == ""
    # The turn swept to that line's course the coded way: right the long
    # way round (over 180 deg), left the short way.
    total = (t.azimuth - 90.0) % 360.0 if turn == "R" else (90.0 - t.azimuth) % 360.0
    assert (total > 180.0) == (turn == "R")
    assert total - 10.0 <= seen[-1] <= total


def test_a_df_with_no_turn_coded_is_the_line_from_where_it_began():
    lg, p = _coded_df_legs("")
    nav = refnav.ReferenceNavigator(lg, MV, (34.0, -120.0), 1, 110.0)
    o = nav.update(0.0, *p, 1000.0, 110.0, 90.0)
    assert (o.wpt, o.turn_hint) == ("X", "")
    assert o.dtk_true == pytest.approx(refnav.inverse(*p, lg[2].lat, lg[2].lon)[1], abs=0.01)


def test_no_fly_by_turn_is_anticipated_into_a_coded_df():
    # B to a coded DF: the DF's turn starts abeam B, so B has no lead.
    b = (34.8, -120.4)
    a = refnav.direct(*b, 180.0, 10.0)
    c = refnav.direct(*b, 90.0, 10.0)
    lg = [refnav.RefLeg("IF", "A", *a), refnav.RefLeg("TF", "B", *b), refnav.RefLeg("DF", "C", *c, turn="L")]
    nav = refnav.ReferenceNavigator(lg, MV, b, 1, 110.0)
    lat, lon, azi = _on_leg(lg, 1, 0.5)
    o = nav.update(0.0, lat, lon, 3000.0, 110.0, azi)
    assert o.wpt == "B" and o.dtk_true == pytest.approx(0.0, abs=0.1) and nav._arc is None
    lat, lon, azi = _on_leg(lg, 1, -0.01)
    o = nav.update(1.0, lat, lon, 3000.0, 110.0, azi)
    assert (o.wpt, o.turn_hint, o.phase) == ("C", "L", "DF TURN")
