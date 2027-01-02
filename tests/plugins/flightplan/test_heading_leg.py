"""MISSHDG1 (fix-gateway#899): a coded heading leg in a missed approach.

A VI or VA followed by a CF, in a missed-approach segment, is flown: the
engine publishes the heading (FPLPHASE HEADING, FPLCRS the heading, FPLTURN
the coded turn while owed) and ends the leg where the track meets the
course, or at the VA's altitude. Every other vector leg stays guardrail 4's
VECTORS. The aircraft here is moved by hand, along the track each test
names: the engine reads only the position and the track.

The procedure is cycle 2613's KHKY ILS RWY 24, turned into slots by
fixgw.sim.fplroute: climb on 241 to 1,700 ft, turn right heading 340, join
094 to BZM, hold."""

from pathlib import Path

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.sim import fplroute
from fixgw.sim.cifp import Cifp

CIFP = Path(__file__).resolve().parents[3] / "src/fixgw/sim/profiles/cifp"
MAGVAR = 6.0        # KHKY's W006, positive west
VI, CF = 5, 6       # the slots of the heading leg and the course it joins
HEADING_TRUE = 340.0 - MAGVAR
COURSE_TRUE = 94.0 - MAGVAR


def khky(**vi):
    slots, segs = fplroute.procedure_slots(Cifp(CIFP / "FAACIFP18-2613-KHKY-I24"), "KHKY", "I24", "", MAGVAR,
                                           hold_speed_kt=90.0)
    wps = [engine.Waypoint(s["ID"], s["LAT"], s["LON"], s["TYPE"], s["PT"], s["CRS"], s["DST"], s["ALT"],
                           s["SPD"], s["SGI"], s["FLAGS"], s["CTRLAT"], s["CTRLON"], s["TURN"]) for s in slots]
    segments = [engine.Segment(g["KIND"], g["ID"], g["ENT"], g["EXT"], g["FIRST"], g["LAST"]) for g in segs]
    for name, value in vi.items():
        setattr(wps[VI - 1], name, value)
    return wps, segments


class Leg:
    """The engine on the KHKY missed, the heading leg activated from the end
    of the climb, and an aircraft moved along a given track."""

    def __init__(self, wps=None, segments=None, start=None, track=241.4 - MAGVAR, gs=120.0):
        if wps is None:
            wps, segments = khky()
        self.e = engine.Engine()
        self.e.load_route(wps, "KHKY", 1, segments)
        ca = wps[VI - 2]
        self.lat, self.lon = start or (ca.lat, ca.lon)
        self.track, self.gs, self.t = track, gs, 1000.0
        self.alt = 2000.0
        ack, msg = self.e.handle_command("1 ACT %d" % VI, (self.lat, self.lon, True, track))
        assert ack > 0, msg
        self.out = self.update()

    def update(self):
        self.out = self.e.update(self.lat, self.lon, self.gs, MAGVAR, True, None, None, self.t,
                                 alt_ft=self.alt, track_true=self.track)
        return self.out

    def fly(self, seconds, track=None, dt=1.0):
        """Fly straight along ``track`` (the current one by default)."""
        if track is not None:
            self.track = track
        for _ in range(int(round(seconds / dt))):
            self.lat, self.lon = geo.destination_point(self.lat, self.lon, self.track, self.gs * dt / 3600.0)
            self.t += dt
            self.update()
        return self.out


def south_of_the_course(nm_south, nm_before):
    """A point ``nm_south`` right of the 094 course to BZM, ``nm_before``
    short of BZM."""
    bzm = khky()[0][CF - 1]
    lat, lon = geo.destination_point(bzm.lat, bzm.lon, COURSE_TRUE + 180.0, nm_before)
    return geo.destination_point(lat, lon, COURSE_TRUE + 90.0, nm_south)


# --------------------------------------------------------------------------
# What stays VECTORS
# --------------------------------------------------------------------------
@pytest.mark.parametrize("pt", ["VM", "FM"])
def test_vm_and_fm_in_the_missed_still_give_no_guidance(pt):
    # VM and FM end on ATC's word: guardrail 4 as before.
    wps, segments = khky(pt=pt)
    leg = Leg(wps, segments)
    out = leg.fly(5.0, HEADING_TRUE)
    assert (out["phase"], out["state"], out["crs"], out["tf"]) == ("VECTORS", engine.STATE_SUSP, 0.0,
                                                                   engine.TF_OFF)
    assert leg.e.act_leg == VI


def test_a_heading_leg_not_followed_by_a_cf_stays_vectors():
    wps, segments = khky()
    wps[CF - 1].pt = "DF"
    assert Leg(wps, segments).fly(5.0, HEADING_TRUE)["phase"] == "VECTORS"


def test_a_heading_leg_outside_a_missed_approach_stays_vectors():
    wps, segments = khky()
    segments[wps[VI - 1].sgi - 1].kind = engine.SEGKIND_DEPARTURE
    assert Leg(wps, segments).fly(5.0, HEADING_TRUE)["phase"] == "VECTORS"


def test_a_heading_leg_with_an_unreadable_turn_stays_vectors():
    wps, segments = khky(turn="X")
    assert Leg(wps, segments).fly(5.0, HEADING_TRUE)["phase"] == "VECTORS"


# --------------------------------------------------------------------------
# The heading, as published
# --------------------------------------------------------------------------
def test_the_heading_leg_publishes_the_coded_heading_and_no_path():
    out = Leg().out
    assert (out["phase"], out["state"], out["crs"]) == ("HEADING", engine.STATE_LEG, 340.0)
    # The course is good; the path keys and the synthetic point are not.
    assert out["fail"] and out["crs_valid"] and out["wp_fail"] and out["fr_fail"]
    assert out["wp_next"] == "BZM"
    # 99 deg right from 235: the short way is the coded way, so nothing is owed.
    assert out["turn"] == ""


def test_a_coded_turn_the_long_way_is_owed_until_the_short_way_is_the_coded_way():
    # Coded left from 235 to 334 true: 261 deg the coded way.
    wps, segments = khky(turn="L")
    leg = Leg(wps, segments)
    assert leg.out["turn"] == "L"
    assert leg.fly(1.0, 200.0)["turn"] == "L"      # 226 deg still to go, left
    assert leg.fly(1.0, 100.0)["turn"] == ""       # 126 deg to go, left: the short way
    # Once done it is never owed again, whatever the track does.
    assert leg.fly(1.0, 250.0)["turn"] == ""
    # A restart keeps it.
    d = leg.e.to_persisted_dict()
    leg.e = engine.Engine()
    leg.e.restore_from_dict(d)
    assert leg.update()["turn"] == ""


def test_a_drift_past_the_heading_is_not_a_turn_owed():
    # Coded right; the track settles 20 deg right of the heading (drift).
    wps, segments = khky()
    leg = Leg(wps, segments, track=(HEADING_TRUE + 20.0) % 360.0)
    assert leg.out["turn"] == ""


# --------------------------------------------------------------------------
# Joining the course
# --------------------------------------------------------------------------
def test_the_heading_joins_the_course_with_a_fly_by_turn():
    leg = Leg()
    out = leg.fly(20.0, HEADING_TRUE)
    for _ in range(900):
        if out["phase"] != "HEADING":
            break
        out = leg.fly(1.0)
    # The turn onto the course has started on the heading leg's slot: the
    # course is the CF's, the needle is measured from the turn's arc.
    assert leg.e.act_leg == VI and leg.e._turning and leg.e._turn_arc is not None
    assert abs(((out["crs"] - 94.0) + 180.0) % 360.0 - 180.0) < 1.0
    assert not out["fail"]
    # The track met the course this far from BZM: still ahead of it.
    bzm = khky()[0][CF - 1]
    assert geo.distance_nm(leg.e.to_point.lat, leg.e.to_point.lon, bzm.lat, bzm.lon) > 5.0
    # No map turn is drawn at the heading leg's synthetic point.
    assert leg.e.turn_anticipations(leg.gs, MAGVAR)[VI - 1] == 0.0


def test_crossing_the_course_ends_the_leg_at_once():
    # A jump across the course (a coarse cycle): sequenced where it crossed.
    leg = Leg(start=south_of_the_course(3.0, 8.0), track=HEADING_TRUE)
    assert leg.e.act_leg == VI
    leg.lat, leg.lon = south_of_the_course(-0.5, 8.0)
    out = leg.update()
    assert leg.e.act_leg == CF
    assert out.get("msg") == "SEQ HDG 340 -> BZM"


def test_on_the_course_already_it_joins_at_once():
    # KABE ILS 06's shape: a heading within a few degrees of the course,
    # flown from on it. It would never cross it.
    wps, segments = khky(crs=100.0, turn="")
    leg = Leg(wps, segments, start=south_of_the_course(0.2, 8.0), track=COURSE_TRUE + 6.0)
    assert leg.e.act_leg == CF


# --------------------------------------------------------------------------
# When the heading will not meet the course
# --------------------------------------------------------------------------
def test_past_the_fix_it_says_so_and_goes_vectors():
    # South of the course and past BZM: the heading meets the course beyond
    # the fix. Judged once the track is steady.
    bzm = khky()[0][CF - 1]
    start = geo.destination_point(bzm.lat, bzm.lon, COURSE_TRUE + 30.0, 3.0)
    leg = Leg(start=start, track=HEADING_TRUE)
    assert leg.out["phase"] == "HEADING"
    out = leg.fly(4.0)
    assert (out["phase"], out["state"]) == ("VECTORS", engine.STATE_SUSP)
    assert leg.e.act_leg == VI, "nothing sequenced on a guess"
    assert leg.e._leg_phase == engine.LEGPHASE_HDG_NO_INTC


def test_the_msg_says_why_once():
    bzm = khky()[0][CF - 1]
    leg = Leg(start=geo.destination_point(bzm.lat, bzm.lon, COURSE_TRUE + 30.0, 3.0), track=HEADING_TRUE)
    msgs = [leg.fly(1.0).get("msg") for _ in range(6)]
    assert [m for m in msgs if m] == ["HDG 340 NO INTERCEPT BZM: PAST FIX"]


def test_abeam_past_the_fix_on_a_wide_intercept_still_joins_before_it():
    # KHSA ILS 18's shape: 113 deg onto the course, starting abeam-past the
    # fix; the heading meets the course before it.
    bzm = khky()[0][CF - 1]
    lat, lon = geo.destination_point(bzm.lat, bzm.lon, COURSE_TRUE, 1.0)
    start = geo.destination_point(lat, lon, COURSE_TRUE + 90.0, 5.0)
    leg = Leg(start=start, track=HEADING_TRUE)
    out = leg.fly(10.0)
    assert out["phase"] == "HEADING" and leg.e._leg_phase != engine.LEGPHASE_HDG_NO_INTC


def test_diverging_is_judged_only_on_a_steady_track():
    # North of the course on the heading: leading away from it.
    leg = Leg(start=south_of_the_course(-3.0, 8.0), track=HEADING_TRUE)
    assert leg.fly(2.0)["phase"] == "HEADING", "judged before the track was steady"
    out = leg.fly(2.0)
    assert out["phase"] == "VECTORS"
    assert leg.e._leg_phase == engine.LEGPHASE_HDG_NO_INTC


def test_after_no_intercept_the_pilot_activates_the_course():
    leg = Leg(start=south_of_the_course(-3.0, 8.0), track=HEADING_TRUE)
    leg.fly(5.0)
    assert leg.out["phase"] == "VECTORS"
    ack, msg = leg.e.handle_command("2 ACT %d" % CF, (leg.lat, leg.lon, True, leg.track))
    assert ack > 0, msg
    out = leg.fly(1.0)
    assert out["phase"] != "VECTORS" and out["state"] == engine.STATE_LEG and not out["fail"]


def test_after_no_intercept_resume_intercepts_the_course():
    leg = Leg(start=south_of_the_course(-3.0, 8.0), track=HEADING_TRUE)
    leg.fly(5.0)
    ack, msg = leg.e.handle_command("2 RESUME", (leg.lat, leg.lon, True, leg.track))
    assert ack > 0, msg
    assert leg.e.act_leg == CF
    assert leg.fly(1.0)["phase"] != "VECTORS"


def test_no_intercept_survives_a_restart():
    leg = Leg(start=south_of_the_course(-3.0, 8.0), track=HEADING_TRUE)
    leg.fly(5.0)
    d = leg.e.to_persisted_dict()
    leg.e = engine.Engine()
    leg.e.restore_from_dict(d)
    assert leg.update()["phase"] == "VECTORS"


def test_a_pilot_susp_holds_the_heading_leg():
    leg = Leg()
    leg.e.handle_command("2 SUSP", (leg.lat, leg.lon, True, leg.track))
    out = leg.fly(2.0)
    assert (out["phase"], out["state"]) == ("HEADING", engine.STATE_SUSP)
    leg.e.handle_command("3 RESUME", (leg.lat, leg.lon, True, leg.track))
    assert leg.fly(1.0)["state"] == engine.STATE_LEG


# --------------------------------------------------------------------------
# A VA ends at its altitude
# --------------------------------------------------------------------------
def test_a_va_holds_the_heading_to_its_altitude_then_joins():
    wps, segments = khky(pt="VA", alt="+2500")
    leg = Leg(wps, segments)
    leg.alt = 2400.0
    assert leg.fly(5.0, HEADING_TRUE)["phase"] == "HEADING"
    leg.alt = 2490.0
    out = leg.fly(1.0)
    assert leg.e.act_leg == CF
    assert out.get("msg") == "SEQ HDG 340 -> BZM"


def test_a_va_with_no_altitude_stays_vectors():
    wps, segments = khky(pt="VA", alt="")
    assert Leg(wps, segments).fly(2.0, HEADING_TRUE)["phase"] == "VECTORS"


# --------------------------------------------------------------------------
# A track that is never quiet is judged too (Safety and Compliance, R1)
# --------------------------------------------------------------------------
def fly_wobbling(leg, seconds, centre, wobble=1.5, period_s=2.0, dt=1.0):
    """Fly ``seconds`` along ``centre`` plus or minus ``wobble`` deg,
    alternating every ``period_s / 2``: light chop, or a loose heading hold."""
    out = leg.out
    for n in range(int(round(seconds / dt))):
        side = 1.0 if int(n * dt / (period_s / 2.0)) % 2 == 0 else -1.0
        out = leg.fly(dt, (centre + side * wobble) % 360.0)
        if out["phase"] == "VECTORS":
            return out, n * dt
    return out, None


def test_a_wobbling_diverging_track_is_judged_within_the_settling_time():
    # Safety's probe: 2 nm north of the course, 6 nm short of BZM, on the
    # heading away from it, the track 1.5 deg either side at 1 Hz. On the
    # steady-only rule this flew 600 s, 20 nm, with no message.
    leg = Leg(start=south_of_the_course(-2.0, 6.0), track=HEADING_TRUE)
    out, at = fly_wobbling(leg, 60.0, HEADING_TRUE)
    assert out["phase"] == "VECTORS" and at is not None and at <= engine.HDG_SETTLED_S + 2.0, at
    assert leg.e._leg_phase == engine.LEGPHASE_HDG_NO_INTC


def test_a_settled_track_drifting_over_30_deg_is_judged():
    # About 40 kt across at 80 kt: the track settles 35 deg off the heading.
    leg = Leg(start=south_of_the_course(-2.0, 6.0), track=(HEADING_TRUE + 35.0) % 360.0)
    out = leg.fly(engine.HDG_SETTLED_S + 2.0)
    assert out["phase"] == "VECTORS"


def test_a_track_still_turning_is_never_judged():
    # Turning at 3 deg/s: the halves never agree, so no verdict mid-turn.
    leg = Leg(start=south_of_the_course(-2.0, 6.0), track=HEADING_TRUE)
    for n in range(40):
        out = leg.fly(1.0, (HEADING_TRUE + 3.0 * n) % 360.0)
        assert out["phase"] == "HEADING", n


def test_a_leg_never_judged_and_not_closing_is_ended_by_the_backstop():
    # A slow circle (1 deg/s) never settles; past HDG_JUDGE_MAX_S and not
    # closing on the course, it is DIVERGING.
    leg = Leg(start=south_of_the_course(-3.0, 8.0), track=HEADING_TRUE)
    at = None
    for n in range(int(engine.HDG_JUDGE_MAX_S + 60)):
        out = leg.fly(1.0, (HEADING_TRUE + 1.0 * n) % 360.0)
        if out["phase"] == "VECTORS":
            at = n
            break
    assert at is not None and at <= engine.HDG_JUDGE_MAX_S + engine.HDG_CLOSING_S + 5, at
    assert out["msg"] == "HDG 340 NO INTERCEPT BZM: DIVERGING"


def test_the_published_heading_is_the_one_the_engine_judges_with_a_charted_variation():
    # FPLfCRSVAR 9.0 W against a live MAGVAR of 6.0 W: the coded 340 is made
    # true with 9 (331 true), and FPLCRS is that true heading plus the live
    # MAGVAR (337), as every leg publishes it, so NAV flies what the engine
    # judges the intercept from.
    wps, segments = khky(crsvar="9.0")
    leg = Leg(wps, segments, track=331.0)
    assert leg.out["phase"] == "HEADING"
    assert abs(leg.out["crs"] - 337.0) < 1e-6
    # With no charted variation, the coded figure as before.
    assert abs(Leg().out["crs"] - 340.0) < 1e-6
