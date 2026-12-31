"""NAV, the guidance computer's stage 2 (SITLNAV1, AER-8624; fix-gateway#595;
doc/flight_guidance.md section 4.5).

The stand-in inner loop (tests/standin_inner_loop.py) flies a position as
well as a heading here, and the real flight plan engine
(fixgw.plugins.flightplan.engine) navigates from that position, as the
gateway's flightplan plugin does. Its desired track, cross-track, TO/FROM
and state reach the bus as the GPSSRC select outputs (GPSCRS, XTRACK,
GPSTF) and FPLSTATE, written here as the compute selects write them with
GPSSRC 0. So the fly-by turns, the direct-to and the in-flight edit are the
engine's own, and the law is judged on the cross-track the engine
measures: from the leg, and from the turn's arc while it is flown.
"""

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.guidance import laws
from tests.plugins.flightplan.routes import load

from .test_guidance import Flight

TAS = 130.0


def wp(ident, lat, lon):
    return engine.Waypoint(ident, lat, lon, engine.TYPE_FIX)


def east(nm):
    """A point ``nm`` east of 0N 0E."""
    return geo.destination_point(0.0, 0.0, 90.0, nm)


def route_two_turns():
    """A 10 nm east to B; 90 deg left to C, 8 nm north; 60 deg right to D,
    8 nm; 90 deg right to E, 10 nm."""
    b = wp("B", *east(10.0))
    c = wp("C", *geo.destination_point(b.lat, b.lon, 0.0, 8.0))
    d = wp("D", *geo.destination_point(c.lat, c.lon, 60.0, 8.0))
    e_ = wp("E", *geo.destination_point(d.lat, d.lon, 150.0, 10.0))
    return [wp("A", 0.0, 0.0), b, c, d, e_]


class NavFlight(Flight):
    """The stand-in's airplane at a position, the engine navigating from it,
    and the guidance computer flying the engine's guidance. ``override``
    replaces a key the harness writes (a state the engine is not put in).
    ``start`` (lat, lon) and ``segments`` put it on a procedure; with
    ``engine_alt`` the engine reads the stand-in's altitude (a CA leg)."""

    def __init__(self, database, route, act=2, start_nm=2.0, offset_nm=0.0,
                 heading=90.0, magvar=0.0, tas=TAS, start=None, segments=None,
                 engine_alt=False, **kw):
        self.engine = None
        self.override = {}
        self.silent = set()         # keys the harness stops writing
        self.fix_type_ok = None     # the engine's fix-type gate (AER-4217)
        self.peaks = {}             # FPLACTLEG -> worst |XTRACK|, nm
        self.out = None
        self.route, self.seq = route, 1
        self.engine_alt = engine_alt
        lat, lon = east(start_nm) if start is None else start
        self.lat, self.lon = geo.destination_point(lat, lon, 0.0, offset_nm)
        super().__init__(database, heading=heading, tas=tas, magvar=magvar, **kw)
        self.engine = engine.Engine()
        load(self.engine, route, "T", self.seq, segments)
        self.command("ACT %d" % act)
        self.write_sensors()
        self.write_sensors()

    def command(self, text):
        self.seq += 1
        ack, msg = self.engine.handle_command(
            "%d %s" % (self.seq, text), (self.lat, self.lon, True, self.il.heading))
        assert ack > 0, msg

    def edit(self, route):
        """An accepted commit of a new plan: the editor's FPLSEQ moves."""
        self.seq += 1
        self.route = route
        load(self.engine, route, "T", self.seq)

    def write_sensors(self):
        super().write_sensors()
        if not self.sensors or self.engine is None:
            return
        if self.il.t > getattr(self, "_moved_at", -1.0):
            # The stand-in flies no wind: the track is the heading.
            self._moved_at = self.il.t
            dist = self.il.tas_kt * 0.1 / 3600.0
            self.lat, self.lon = geo.destination_point(self.lat, self.lon, self.il.heading, dist)
        self.out = o = self.engine.update(self.lat, self.lon, self.il.tas_kt, self.magvar,
                                          True, self.fix_type_ok, None, 1000.0 + self.il.t,
                                          alt_ft=self.il.alt_ft if self.engine_alt else None)
        keys = {"GPSSRC": 0, "GPSCRS": round(o["crs"], 1) % 360.0, "XTRACK": o["xtk"],
                "GPSTF": o["tf"], "FPLSTATE": o["state"], "FPLPHASE": o.get("phase", ""),
                "FPLSUSPMAP": o["susp_map"], "GS": self.il.tas_kt}
        keys.update(self.override)
        for key, value in keys.items():
            if key in self.silent:
                continue
            self.db.write(key, value)
            item = self.db.get_raw_item(key)
            if key in ("GPSCRS", "XTRACK", "GPSTF"):
                item.fail = bool(o.get("fail"))
        leg = o["act_leg"]
        if self.r("APLAT") == "GPS":
            self.peaks[leg] = max(self.peaks.get(leg, 0.0), abs(o["xtk"]))

    def nav(self, limit_s=3.0):
        self.press("NAV")
        self.until(lambda: self.r("APLAT") == "GPS", limit_s, "GPS shown")

    def xtk(self):
        return self.out["xtk"]

    def leg(self):
        return self.out["act_leg"]


@pytest.fixture
def nav_flight(database, level):
    def make(route=None, **kw):
        kw.setdefault("level", level)
        return NavFlight(database, route or route_two_turns(), **kw)
    return make


def track_of(target):
    return target.values[0]


# --------------------------------------------------------------------------
# The law, alone (section 4.5)
# --------------------------------------------------------------------------
def test_the_intercept_turns_toward_the_path_and_never_past_45_deg():
    reach = laws.nav_reach_nm(TAS)
    assert reach == pytest.approx(TAS * 20.0 / 3600.0)
    assert laws.nav_intercept(0.0, TAS) == 0.0
    # XTRACK is positive right of the path: right of it, turn left.
    assert laws.nav_intercept(0.1, TAS) < 0.0 < laws.nav_intercept(-0.1, TAS)
    assert laws.nav_intercept(reach, TAS) == pytest.approx(-45.0)
    assert laws.nav_intercept(5.0, TAS) == -45.0
    assert laws.nav_intercept(-5.0, TAS) == 45.0
    # Linear near the path: twice the cross-track, about twice the angle.
    small = laws.nav_intercept(0.02, TAS)
    assert laws.nav_intercept(0.04, TAS) == pytest.approx(2.0 * small, rel=0.01)
    assert laws.nav_track(90.0, 5.0, TAS) == 45.0
    assert laws.nav_track(10.0, -5.0, TAS) == 55.0
    assert laws.nav_track(10.0, 5.0, TAS) == 325.0


def test_a_slow_or_missing_groundspeed_never_steepens_the_law():
    assert laws.nav_reach_nm(None) == laws.nav_reach_nm(20.0) == laws.nav_reach_nm(60.0)


def test_armed_nav_captures_within_reach_closing_or_on_the_path():
    reach = laws.nav_reach_nm(TAS)
    # 1.5 reach right of an eastbound path, heading 045 toward it: not yet.
    assert not laws.nav_captures(1.5 * reach, 45.0, 90.0, TAS)
    assert laws.nav_captures(0.9 * reach, 45.0, 90.0, TAS)
    # Within reach but flying away: not until it turns back.
    assert not laws.nav_captures(0.9 * reach, 135.0, 90.0, TAS)
    # On the path, whatever the track.
    assert laws.nav_captures(0.05 * reach, 180.0, 90.0, TAS)


# --------------------------------------------------------------------------
# Engage and arm
# --------------------------------------------------------------------------
def test_nav_on_the_leg_engages_at_once_and_flies_trk_at_the_bank_limit(nav_flight):
    f = nav_flight()
    f.engage()
    f.press("NAV")
    f.step(0.2)
    assert f.r("APLATARM") == ""
    f.until(lambda: f.r("APLAT") == "GPS", 2.0, "GPS shown")
    assert f.state() == (True, "GPS", "VS")
    assert f.il.lat.verb == "TRK"
    assert track_of(f.il.lat) == pytest.approx(90.0, abs=0.5)
    assert f.il.lat.values[1] == laws.bank_limit(TAS)
    assert "NAV" in f.r("APCAPS").split(",")


def test_a_straight_leg_is_held_on_the_path(nav_flight):
    f = nav_flight(offset_nm=0.03)
    f.engage()
    f.nav()
    worst_late = 0.0
    for i in range(600):        # 60 s
        f.step()
        if i > 300:
            worst_late = max(worst_late, abs(f.xtk()))
    assert worst_late < 0.01
    assert f.leg() == 2


def test_nav_from_hdg_arms_then_captures_the_leg_without_overshoot(nav_flight):
    # 2 nm left of (north of) the eastbound leg, HDG 135 toward it.
    f = nav_flight(start_nm=1.0, offset_nm=2.0, heading=135.0)
    f.set("HEADBUG", 135.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.press("NAV")
    f.step(0.3)
    assert (f.r("APLAT"), f.r("APLATARM")) == ("HDG", "GPS")
    assert f.xtk() == pytest.approx(-2.0, abs=0.05)
    f.until(lambda: f.r("APLAT") == "GPS", 120.0, "captured")
    assert f.r("APLATARM") == ""
    assert abs(f.xtk()) <= laws.nav_reach_nm(TAS) + 0.01
    beyond = 0.0
    for _ in range(1500):       # 150 s
        f.step()
        beyond = max(beyond, f.xtk())       # past the path, to its right
    assert beyond < 0.02, "overshot the leg by %.3f nm" % beyond
    assert abs(f.xtk()) < 0.01


def test_nav_pressed_far_from_the_leg_in_rol_arms(nav_flight):
    f = nav_flight(offset_nm=-3.0, heading=90.0)    # parallel, 3 nm right
    f.engage()
    f.press("NAV")
    f.step(0.3)
    assert (f.r("APLAT"), f.r("APLATARM")) == ("ROL", "GPS")
    f.step(10.0)
    assert f.r("APLAT") == "ROL", "parallel: never closing, never captured"


def test_nav_pressed_in_gps_cancels_to_rol(nav_flight):
    f = nav_flight()
    f.engage()
    f.nav()
    f.press("NAV")
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "NAV cancelled to ROL")


def test_nav_pressed_while_armed_disarms(nav_flight):
    g = nav_flight(offset_nm=-3.0)
    g.engage()
    g.press("NAV")
    g.step(0.3)
    assert g.r("APLATARM") == "GPS"
    g.press("NAV")
    g.step(0.3)
    assert g.r("APLATARM") == ""


def test_lvl_disarms_nav(nav_flight):
    f = nav_flight(offset_nm=-3.0)
    f.engage()
    f.press("NAV")
    f.step(0.3)
    f.press("LVL")
    f.until(lambda: f.r("APLAT") == "LVL", 3.0)
    assert f.r("APLATARM") == ""


# --------------------------------------------------------------------------
# The turns, a direct-to and an edit, flown without disengaging
# --------------------------------------------------------------------------
def test_fly_by_turns_follow_the_engines_arc(nav_flight):
    f = nav_flight()
    f.engage()
    f.nav()
    shown = set()
    f.until(lambda: shown.add(f.r("APLAT")) or f.leg() == 5 and f.out["tf"] == 1
            and abs(f.xtk()) < 0.01 and f.il.t > 500, 900.0, "on the last leg")
    assert shown == {"GPS"}
    # Peak cross-track from the path or the arc, by the leg turned onto:
    # 3 after 90 deg left at B, 4 after 60 deg right at C, 5 after 90 deg
    # right at D. Measured 0.10, 0.03 and 0.10 nm on the stand-in at 130 kt;
    # 0.15, 0.07 and 0.15 since ROLLIN1 starts the turn the roll-in lead
    # early. Inside the arc: NAV banks at standard rate, 19.7 deg here,
    # steeper than the arc's 15 deg (doc/evidence/aer-8980-rollin1).
    for leg in (3, 4, 5):
        assert f.peaks[leg] < 0.16, (leg, f.peaks)
    assert f.r("APENG") is True


SLOW_FLOOR = {"nav_bank_floor_deg": 15.0, "nav_floor_vs_kias": 37.0}


@pytest.mark.parametrize("floor, worst", [(0.0, (0.10, 0.20)), (15.0, (0.0, 0.05))])
def test_slow_nav_flies_the_arc_only_with_the_bank_floor(nav_flight, floor, worst):
    # At 56 KTAS standard rate is 8.7 deg, less than the 15 deg the engine
    # sizes its fly-by arcs at: with HDG's rule NAV swings wide of the arc;
    # nav_bank_floor_deg 15 lets it bank as the arc needs, here with a
    # stall speed of 37 kt, so 56 KIAS is past the gate (54.7 KIAS).
    f = nav_flight(tas=56.0, config=SLOW_FLOOR if floor else {})
    f.engage()
    f.nav()
    assert f.il.lat.values[1] == (8.7 if floor == 0.0 else 15.0)
    f.until(lambda: f.leg() == 3 and f.il.t > 60.0 and abs(f.xtk()) < 0.01, 900.0, "on B -> C")
    assert worst[0] <= f.peaks[3] < worst[1], f.peaks


# --------------------------------------------------------------------------
# The floor's stall gate (Bill, 2026-12-22; reviews AER-8655, AER-8656)
# --------------------------------------------------------------------------
def test_the_stall_gate_arithmetic():
    # acos((k * Vs / IAS)^2): at k 1.4, 15 deg first allowed at 1.4245 Vs
    # (64.1 KIAS on Vs 45), nothing at or below k * Vs.
    k = 1.4
    assert laws.floor_gate_kt(15.0, 45.0, k) == pytest.approx(64.10, abs=0.01)
    assert laws.stall_bank(laws.floor_gate_kt(15.0, 45.0, k), 45.0, k) == pytest.approx(15.0)
    assert laws.stall_bank(62.0, 45.0, k) == 0.0
    assert laws.stall_bank(1.4 * 45.0, 45.0, k) == pytest.approx(0.0, abs=0.01)
    assert laws.stall_bank(64.0, 45.0, k) < 15.0 < laws.stall_bank(66.0, 45.0, k)
    assert laws.stall_bank(80.0, 45.0, k=1.3) > laws.stall_bank(80.0, 45.0, k)
    # The gate's IAS falls at once and rises over 2 s.
    assert laws.ias_for_gate(60.0, 50.0, 0.1) == 50.0
    assert laws.ias_for_gate(50.0, 60.0, 0.1) == pytest.approx(50.5)
    assert laws.ias_for_gate(50.0, 60.0, 5.0) == 60.0
    assert laws.ias_for_gate(None, 60.0, 0.0) == 60.0


def test_no_valid_tas_caps_the_bank_at_15_not_bank_max(nav_flight, database):
    # It was bank_max, 25 deg: the largest bank when the speed is unknown.
    assert laws.bank_limit(None) == 15.0
    assert laws.bank_limit(0.0) == 15.0
    assert laws.bank_limit(None, bank_max=10.0) == 10.0
    f = nav_flight()
    database.get_raw_item("TAS").bad = True
    inp = f.gc._inputs()
    assert inp["TAS"] is None
    assert f.gc._bank(inp) == 15.0


def slow_nav(nav_flight, config, **kw):
    f = nav_flight(tas=56.0, config=config, **kw)
    f.engage()
    f.nav()
    f.step(3.0)
    return f


def bank_sent(f):
    return f.il.lat.values[1]


@pytest.mark.parametrize("config, why", [
    ({"nav_bank_floor_deg": 15.0}, "no stall speed stated or in the profile"),
    (dict(SLOW_FLOOR, nav_floor_k=1.25), "k below 1.3"),
])
def test_the_floor_stays_off_unless_stated_soundly(nav_flight, caplog, config, why):
    f = slow_nav(nav_flight, config)
    assert bank_sent(f) == 8.7, why
    assert "floor off" in caplog.text


def test_the_profile_stall_speed_wins_when_higher(nav_flight, database, caplog):
    # IAS.Vs 45 against a stated 37: the gate is 66.1 KIAS, so at 56 the
    # floor stays shut and NAV keeps standard rate.
    database.get_raw_item("IAS").set_aux_value("Vs", 45.0)
    f = slow_nav(nav_flight, SLOW_FLOOR)
    assert bank_sent(f) == 8.7
    assert "IAS.Vs 45.0 above nav_floor_vs_kias 37.0" in caplog.text


def test_the_profiles_vs_alone_serves_the_floor(nav_flight, database, caplog):
    # STALLPROF1 (AER-8909): the owner's IAS.Vs 37, no stall speed stated.
    database.get_raw_item("IAS").set_aux_value("Vs", 37.0)
    f = slow_nav(nav_flight, {"nav_bank_floor_deg": 15.0})
    assert bank_sent(f) == 15.0
    assert "floor off" not in caplog.text


def test_the_shipped_vs_never_serves_the_floor(nav_flight, database, caplog):
    ini = "{CONFIG}/init_data/default.ini"
    database.load_init_file(database.shipped_init_file(ini),
                            shipped=database.shipped_init_file(ini))
    f = slow_nav(nav_flight, {"nav_bank_floor_deg": 15.0})
    assert bank_sent(f) == 8.7
    assert "no stall speed" in caplog.text and "NAV floor off" in caplog.text


def test_the_profiles_vs0_alone_never_serves_the_floor(nav_flight, database, caplog):
    # Review on AER-8937, R1: the flapped stall alone would open the floor low.
    database.get_raw_item("IAS").set_aux_value("Vs0", 37.0)
    f = slow_nav(nav_flight, {"nav_bank_floor_deg": 15.0})
    assert bank_sent(f) == 8.7
    assert "IAS.Vs0 alone is the flapped stall" in caplog.text and "NAV floor off" in caplog.text


def test_vs0_above_vs_is_bad_data_and_turns_the_floor_off(nav_flight, database, caplog):
    item = database.get_raw_item("IAS")
    item.set_aux_value("Vs", 30.0)
    item.set_aux_value("Vs0", 35.0)
    f = slow_nav(nav_flight, SLOW_FLOOR)
    assert bank_sent(f) == 8.7
    assert "IAS.Vs0 35.0 above IAS.Vs 30.0: NAV floor off" in caplog.text


def test_no_valid_ias_means_hdgs_rule(nav_flight, database):
    f = slow_nav(nav_flight, SLOW_FLOOR)
    assert bank_sent(f) == 15.0
    database.get_raw_item("IAS").fail = True
    f.step(2.0)
    assert bank_sent(f) == 8.7


def test_the_floor_follows_the_stall_margin_down_and_reopens_above_its_gate(nav_flight):
    # Vs 37, k 1.4: the gate for 15 deg is 52.7 KIAS, open from 54.7.
    # TAS stays 56 (standard rate 8.7 deg); only IAS moves.
    f = slow_nav(nav_flight, dict(SLOW_FLOOR, nav_floor_k=1.4))
    assert bank_sent(f) == 15.0
    f.ias = 53.0                    # acos((51.8 / 53)^2) = 17.2: still 15
    f.step(2.0)
    assert bank_sent(f) == 15.0
    f.ias = 52.2                    # 10.0 deg: between standard rate and 15
    f.step(2.0)
    assert bank_sent(f) == pytest.approx(10.0, abs=0.2)
    f.ias = 52.0                    # 7.1 deg, under standard rate: shut
    f.step(2.0)
    assert bank_sent(f) == 8.7
    f.ias = 54.0                    # past the gate, short of the opening
    f.step(5.0)
    assert bank_sent(f) == 8.7
    f.ias = 56.0                    # a rise is taken over 2 s
    f.step(0.3)
    assert bank_sent(f) == 8.7
    f.step(5.0)
    assert bank_sent(f) == 15.0
    f.ias = 50.0                    # a fall at once
    f.step(1.0)
    assert bank_sent(f) == 8.7


def test_a_direct_to_is_flown_at_once_without_leaving_gps(nav_flight):
    f = nav_flight()
    f.engage()
    f.nav()
    f.step(20.0)
    f.command("DTO 4")      # D, north-east, off the active leg
    dtk = geo.bearing_deg(f.lat, f.lon, f.route[3].lat, f.route[3].lon)
    f.step(1.0)
    assert f.out["state"] == engine.STATE_DIRECT
    # From where the airplane was, so the course over ground sent is the
    # engine's desired track, a 40 deg turn left, less the intercept back
    # from the ground the turn's first second drifted right of the new path.
    assert f.out["crs"] == pytest.approx(dtk, abs=0.5)
    assert track_of(f.il.lat) == pytest.approx(f.out["crs"], abs=3.0)
    assert laws.wrap180(dtk - 90.0) < -30.0
    shown = set()
    for _ in range(600):
        f.step()
        shown.add(f.r("APLAT"))
    assert shown == {"GPS"}
    assert abs(laws.wrap180(f.il.heading - dtk)) < 2.0
    assert abs(f.xtk()) < 0.05


def test_a_waypoint_added_ahead_in_flight_is_flown(nav_flight):
    f = nav_flight()
    f.engage()
    f.nav()
    f.step(10.0)
    # After B, a new fix X 6 nm south-east of B, then C as before: the turn
    # at B is now 45 deg right, not 90 deg left.
    r = f.route
    x = wp("X", *geo.destination_point(r[1].lat, r[1].lon, 135.0, 6.0))
    f.edit([r[0], r[1], x] + r[2:])
    f.step(0.5)
    assert f.leg() == 2, "the edit kept the active leg (HOLDFIX0)"
    closest = 99.0
    shown = set()
    for _ in range(4000):
        f.step()
        shown.add(f.r("APLAT"))
        closest = min(closest, geo.distance_nm(f.lat, f.lon, x.lat, x.lon))
        if f.leg() == 4:
            break
    assert f.leg() == 4, "sequenced past X"
    assert shown == {"GPS"}
    assert closest < 0.5        # a fly-by fix is passed inside its turn
    assert f.peaks[3] < 0.1


# --------------------------------------------------------------------------
# Loss of guidance: ROL, wings level on the track, never a stale course
# --------------------------------------------------------------------------
def lose(f, why, act, settle_s=8.0):
    """Engaged in GPS, in a turn so a stale course would show; ``act``
    takes the guidance away. The lateral mode drops to ROL with APMSG, the
    inner loop is asked for the track the airplane has, and the wings come
    level."""
    f.engage()
    f.nav()
    f.until(lambda: abs(f.il.bank) > 10.0, 400.0, "in the first turn")
    stale = track_of(f.il.lat)
    act()
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "dropped to ROL: " + why)
    assert f.r("APMSG") == "NAV lost: " + why
    assert f.r("APENG") is True
    assert f.il.lat.verb == "TRK"
    f.step(settle_s)
    assert abs(f.il.bank) < 3.0
    held = track_of(f.il.lat)
    assert abs(laws.wrap180(held - f.il.heading)) < 3.0
    assert abs(laws.wrap180(held - stale)) > 10.0, "a stale course was held"
    return f


def test_lost_guidance_old_course_drops_to_rol(nav_flight, database):
    f = nav_flight()

    def act():
        f.silent.add("GPSCRS")
        database.get_raw_item("GPSCRS").timestamp -= 5.0
    lose(f, "no GPS guidance", act)


def test_lost_guidance_failed_cross_track_drops_to_rol(nav_flight):
    f = nav_flight()

    def act():
        f.silent.add("XTRACK")
        f.db.get_raw_item("XTRACK").fail = True
    lose(f, "no GPS guidance", act)


def test_lost_fix_type_says_so(nav_flight):
    # FIXLATCH1: when the receiver's fix is what failed the guidance, the
    # message says that, not "no GPS guidance".
    f = nav_flight()

    def act():
        f.db.write("GPS_FIX_TYPE", 1)
        f.fix_type_ok = False
    lose(f, "GPS fix lost", act)


def test_a_fix_type_gone_old_refuses_nav_as_a_lost_fix(nav_flight):
    f = nav_flight()
    f.db.write("GPS_FIX_TYPE", 3)
    f.db.get_raw_item("GPS_FIX_TYPE").timestamp -= 10.0
    f.fix_type_ok = False
    f.engage()
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "NAV refused: GPS fix lost"


def test_susp_drops_to_rol(nav_flight):
    f = nav_flight()
    lose(f, "SUSP", lambda: f.command("SUSP"))


def test_vectors_drop_to_rol(nav_flight):
    f = nav_flight()
    lose(f, "VECTORS", lambda: f.override.update(FPLSTATE=engine.STATE_SUSP, FPLPHASE="VECTORS"))


def test_obs_drops_to_rol(nav_flight):
    f = nav_flight()
    lose(f, "OBS", lambda: f.command("OBS 0"))


def test_no_active_leg_drops_to_rol(nav_flight):
    f = nav_flight()
    lose(f, "no active leg", lambda: f.override.update(FPLSTATE=engine.STATE_NONE))


def test_an_external_navigator_selected_drops_to_rol(nav_flight):
    f = nav_flight()
    lose(f, "external navigator", lambda: f.override.update(GPSSRC=1))


def test_the_end_of_the_plan_drops_to_rol(nav_flight):
    a, b = wp("A", 0.0, 0.0), wp("B", *east(4.0))
    f = nav_flight(route=[a, b])
    f.engage()
    f.nav()
    f.until(lambda: f.r("APLAT") == "ROL", 120.0, "past B")
    assert f.r("APMSG") == "NAV lost: past the last waypoint"
    assert f.out["tf"] == 2
    assert f.il.lat.verb == "TRK" and abs(laws.wrap180(track_of(f.il.lat) - 90.0)) < 3.0


def test_armed_nav_disarms_on_lost_guidance(nav_flight):
    f = nav_flight(offset_nm=-3.0)
    f.engage()
    f.press("NAV")
    f.step(0.3)
    f.command("SUSP")
    f.step(0.3)
    assert f.r("APLATARM") == ""
    assert f.r("APMSG") == "NAV disarmed: SUSP"
    assert f.r("APLAT") == "ROL"


# --------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------
@pytest.mark.parametrize("override, why", [
    ({"GPSSRC": 1}, "external navigator"),
    ({"FPLSTATE": engine.STATE_NONE}, "no active leg"),
    ({"FPLSTATE": engine.STATE_SUSP}, "SUSP"),
    ({"FPLSTATE": engine.STATE_OBS}, "OBS"),
])
def test_nav_with_no_guidance_is_refused(nav_flight, override, why):
    f = nav_flight()
    f.override.update(override)
    f.engage()
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLAT") == "ROL"
    assert f.r("APLATARM") == ""
    assert f.r("APMSG") == "NAV refused: " + why


def test_nav_needs_ap_or_fd_on(nav_flight):
    f = nav_flight()
    f.press("NAV")
    f.step(0.3)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "NAV refused: engage AP or FD first"


def test_nav_with_the_fd_alone_steers_the_bars_not_the_inner_loop(nav_flight):
    # FGCFD: with the autopilot off, NAV is our law's, shown at once, and
    # the bars command the bank toward its track; nothing is sent.
    f = nav_flight()
    f.press("FD")
    f.step(0.2)
    f.lines.clear()
    f.press("NAV")
    f.step(0.2)
    assert (f.r("APENG"), f.r("FDENG"), f.r("APLAT")) == (False, True, "GPS")
    assert f.r("FDROLL") is not None
    assert abs(f.r("FDROLL")) <= laws.bank_limit(TAS)
    assert f.lines == [], "the inner loop is never asked"


def test_nav_is_flown_true_with_a_large_variation(nav_flight):
    # MAGVAR positive west: GPSCRS 110 magnetic with 20 deg west is 090 true,
    # the eastbound leg.
    f = nav_flight(magvar=20.0)
    f.engage()
    f.nav()
    assert f.r("GPSCRS") == pytest.approx(110.0, abs=0.1)
    assert track_of(f.il.lat) == pytest.approx(90.0, abs=0.5)
    f.step(30.0)
    assert abs(f.xtk()) < 0.01


def test_a_gps_target_the_inner_loop_never_takes_is_refused(nav_flight):
    from .test_guidance import StandIn

    class IgnoresTrack(StandIn):
        """Takes TRK only from ROL's first send: a course over ground the
        inner loop never holds."""

        def _act(self, request):
            if getattr(request, "verb", None) == "TRK" and self.lat is not None \
                    and self.lat.verb == "TRK":
                return
            super()._act(request)

    f = nav_flight(standin=IgnoresTrack, heading=80.0)
    f.engage()
    f.press("NAV")
    f.step(2.5)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "GPS not taken by the inner loop"
    assert f.r("APENG") is True
