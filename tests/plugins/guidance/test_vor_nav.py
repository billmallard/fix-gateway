"""NAV on a VOR (VORNAV1, fix-gateway#717; doc/flight_guidance.md section 4.5).

The stand-in inner loop flies over a flat earth near a VOR station at the
origin, in a wind: it steers a TRK target as a course over ground, as
ArduPlane does, so the wind correction is the inner loop's. The needle is
the station's geometry, as a receiver measures it: the bearing to the
station against the OBS course, 10 deg full scale, TO or FROM, written as
the NAVSRC select writes its outputs with NAV1 on the HSI. The cross-track
recorded is the airplane's distance from the radial line, which the
guidance computer never sees.
"""

import math

import pytest

from fixgw.inner_loop import Target
from fixgw.plugins.guidance import laws
from fixgw.plugins.guidance.station import Station
from tests.standin_inner_loop import StandIn, wrap180

from .test_guidance import DT, Flight
from .test_nav import NavFlight, route_two_turns

TAS = 130.0
FREQ = 113.9


class WindStandIn(StandIn):
    """The stand-in in a wind ``(from deg true, kt)``: TRK is a course over
    ground, so its heading carries the wind correction."""

    wind = (0.0, 0.0)

    def ground(self):
        """(track true deg, groundspeed kt)."""
        h = math.radians(self.heading)
        wd, ws = self.wind
        to = math.radians(wd + 180.0)
        e = self.tas_kt * math.sin(h) + ws * math.sin(to)
        n = self.tas_kt * math.cos(h) + ws * math.cos(to)
        return math.degrees(math.atan2(e, n)) % 360.0, math.hypot(e, n)

    def _fly(self, dt):
        lat = self.lat
        if lat is not None and lat.verb == "TRK":
            off = wrap180(self.ground()[0] - self.heading)
            self.lat = Target("TRK", ((lat.values[0] - off) % 360.0, lat.values[1]))
        try:
            super()._fly(dt)
        finally:
            self.lat = lat


def needle(x, y, course):
    """(CDI, TO/FROM) at ``x`` nm east and ``y`` nm north of the station, for
    the OBS ``course``: + is the course to the right, 10 deg full scale."""
    to = math.degrees(math.atan2(-x, -y)) % 360.0
    d = wrap180(to - course)
    if abs(d) <= 90.0:
        tf, dev = 1, d
    else:
        tf, dev = 2, wrap180(course - (to - 180.0))
    return max(-1.0, min(1.0, dev / 10.0)), tf


class VorFlight(Flight):
    """The stand-in near the station with NAV1 on the HSI. ``cone_nm``: a
    receiver that flags (CDIV 0, TO/FROM off) this close to the station;
    0 for one that never does. ``override`` replaces a key the harness
    writes; ``silent`` stops one."""

    def __init__(self, database, x=0.0, y=-8.0, course=0.0, heading=0.0, wind=(0.0, 0.0),
                 tas=TAS, magvar=0.0, cone_nm=0.0, **kw):
        self.x, self.y, self.course, self.cone_nm = x, y, course, cone_nm
        self.override, self.silent = {}, set()
        self.started = False
        self.peak = {}              # phase -> worst |cross-track|, nm
        self.trace = []             # (t, x, y, xtk, APLAT, sent track)
        wind_ = wind

        class _In(WindStandIn):
            wind = wind_

        super().__init__(database, heading=heading, tas=tas, magvar=magvar, standin=_In, **kw)
        self.started = True
        self.write_sensors()
        self.write_sensors()
        self.step(0.2)

    def xtk(self):
        """nm right of the radial line through the station along the course."""
        c = math.radians(self.course)
        return self.x * math.cos(c) - self.y * math.sin(c)

    def along(self):
        """nm past the station along the course (negative before it)."""
        c = math.radians(self.course)
        return self.x * math.sin(c) + self.y * math.cos(c)

    def write_sensors(self):
        super().write_sensors()
        if not self.sensors or not getattr(self, "started", False):
            return
        trk, gs = self.il.ground()
        if self.il.t > getattr(self, "_moved_at", -1.0):
            self._moved_at = self.il.t
            self.x += gs * math.sin(math.radians(trk)) * DT / 3600.0
            self.y += gs * math.cos(math.radians(trk)) * DT / 3600.0
        w = self.db.write
        w("TRACK", round(trk, 2))
        cdi, tf = needle(self.x, self.y, self.course)
        flagged = math.hypot(self.x, self.y) < self.cone_nm
        keys = {"NAVSRC": 0, "NAVTYPE": 1, "NAVSUPP": 0, "NAV1FREQ": FREQ, "GS": gs,
                "COURSE": (self.course + self.magvar) % 360.0, "CDI": round(cdi, 4),
                "CDIV": 0 if flagged else 1, "TOFROM": 0 if flagged else tf}
        keys.update(self.override)
        for key, value in keys.items():
            if key not in self.silent:
                w(key, value)
        mode = self.r("APLAT")
        if mode == "VOR":
            phase = "in" if self.along() < 0 else "out"
            self.peak[phase] = max(self.peak.get(phase, 0.0), abs(self.xtk()))
        sent = self.il.lat.values[0] if self.il.lat is not None else None
        self.trace.append((self.il.t, self.x, self.y, self.xtk(), mode, sent))

    def nav(self, limit_s=3.0):
        self.press("NAV")
        self.until(lambda: self.r("APLAT") == "VOR", limit_s, "VOR shown")


@pytest.fixture
def vor_flight(database):
    def make(**kw):
        return VorFlight(database, **kw)
    return make


def sent_track(f):
    return f.il.lat.values[0]


# --------------------------------------------------------------------------
# The law, alone
# --------------------------------------------------------------------------
def test_the_needle_is_a_deviation_right_of_the_course():
    # CDI + is the course to the right: the airplane is left of it.
    assert laws.vor_deviation(0.5) == -5.0
    assert laws.vor_deviation(-1.0) == 10.0


def test_the_angular_intercept_turns_toward_the_course_and_never_past_45_deg():
    assert laws.vor_intercept(0.0) == 0.0
    assert laws.vor_intercept(5.0) == -15.0         # right of it: turn left
    assert laws.vor_intercept(-10.0) == 30.0        # full scale: 30 deg
    assert laws.vor_intercept(-10.0, gain=6.0) == 45.0
    assert laws.vor_track(0.0, 5.0) == 345.0


def test_armed_vor_captures_with_the_needle_alive_and_closing():
    # Pegged: never, whatever the track.
    assert not laws.vor_captures(1.0, 45.0, 0.0)
    # Left of a north course (CDI +), heading 045 toward it: alive, captured.
    assert laws.vor_captures(0.9, 45.0, 0.0)
    # Alive but flying away from it.
    assert not laws.vor_captures(0.9, 315.0, 0.0)
    # A shallow cut: not until the law's intercept is no steeper than it.
    assert not laws.vor_captures(0.5, 10.0, 0.0)
    assert laws.vor_captures(0.3, 10.0, 0.0)
    # On the course, whatever the track.
    assert laws.vor_captures(0.05, 180.0, 0.0)


def test_after_a_passage_the_gain_grows_with_the_time_flown_outbound():
    assert laws.vor_gain_after_passage(3.0, None) == 3.0
    assert laws.vor_gain_after_passage(3.0, 0.0) == 0.0
    assert laws.vor_gain_after_passage(3.0, 20.0) == 1.0
    assert laws.vor_gain_after_passage(3.0, 600.0) == 3.0


def test_the_station_holds_through_a_fast_needle_and_a_flip():
    st = Station()
    t = 0.0
    for i in range(30):         # a steady needle: no hold
        assert st.update(t, 0.0, 1.0, 1, None) is None
        t += 0.1
    assert not st.holding
    for i in range(20):         # 1 deg/s: the cone
        st.update(t, 0.0, 1.0 + 0.1 * i, 1, None)
        t += 0.1
    assert st.holding
    st.update(t, 0.0, 2.0, 2, None)     # FROM: the passage
    assert st.passed == t and st.holding
    for i in range(40):
        st.update(t + 0.1 * i, 0.0, 2.0, 2, None)
    assert not st.holding
    assert st.gain(3.0, st.passed + 10.0) == pytest.approx(0.5)


def test_a_flag_is_flown_through_for_2_s_away_from_the_station_60_s_near_it():
    st = Station()
    for i in range(20):         # FROM: not the station ahead
        st.update(0.1 * i, 0.0, 0.0, 2, None)
    assert st.update(2.0, 0.0, None, 1, "no signal") is None
    assert st.update(4.0, 0.0, None, 1, "no signal") is None
    assert st.update(4.2, 0.0, None, 1, "no signal") == "no signal"
    st = Station()
    for i in range(20):         # cued by the needle
        st.update(0.1 * i, 0.0, 1.0 * i, 1, None)
    assert st.holding and st.near
    assert st.update(30.0, 0.0, None, 1, "no signal") is None
    assert st.update(62.0, 0.0, None, 1, "no signal") == "no signal"
    st = Station()
    for i in range(20):         # TO, the needle centred, then a flag
        st.update(0.1 * i, 0.0, 0.3, 1, None)
    assert not st.holding
    assert st.update(30.0, 0.0, None, 1, "no signal") is None
    st = Station()
    for i in range(20):         # TO, off centre: a lost signal
        st.update(0.1 * i, 0.0, 4.0, 1, None)
    assert st.update(3.0, 0.0, None, 1, "no signal") is None
    assert st.update(5.1, 0.0, None, 1, "no signal") == "no signal"


def flicker(st, t0, dev, tf, until, flag_s=1.5, good_s=0.2, dt=0.1):
    """A flag on for flag_s, good for good_s, again and again from t0, the
    needle at dev: the time NAV is lost, or None by ``until``."""
    t = t0
    while t < until:
        end = t + flag_s
        while t < end:
            if st.update(t, 0.0, None, tf, "no signal"):
                return t
            t += dt
        end = t + good_s
        while t < end:
            st.update(t, 0.0, dev, tf, None)
            t += dt
    return None


@pytest.mark.parametrize("dev, tf, by", [
    (4.0, 1, 4.0),          # TO, off centre: a lost signal, 2 s
    (6.0, 2, 4.0),          # FROM: 2 s
    (0.5, 1, 61.0),         # TO, centred: the cone's 60 s, from the first flag
])
def test_a_flickering_flag_is_lost_on_the_clock_of_its_first_flag(dev, tf, by):
    """Safety and Compliance, AER-9200: a flag good for one cycle in every
    2 s once beat both limits; it was never lost, held on the bare course."""
    st = Station()
    for i in range(30):
        st.update(0.1 * i, 0.0, dev, tf, None)
    lost = flicker(st, 3.0, dev, tf, until=400.0)
    assert lost is not None and lost - 3.0 <= by


def test_the_flag_clock_starts_again_only_after_3_s_of_good_signal():
    st = Station()
    for i in range(30):
        st.update(0.1 * i, 0.0, 4.0, 1, None)
    assert st.update(3.0, 0.0, None, 1, "x") is None
    assert st.update(4.5, 0.0, None, 1, "x") is None
    for i in range(36):         # 3.5 s good: the clock is cleared
        st.update(4.6 + 0.1 * i, 0.0, 4.0, 1, None)
    assert st.update(8.2, 0.0, None, 1, "x") is None
    assert st.update(10.0, 0.0, None, 1, "x") is None
    assert st.update(10.3, 0.0, None, 1, "x") == "x"


# --------------------------------------------------------------------------
# The first step: the true reason, never the GPS plan
# --------------------------------------------------------------------------
@pytest.mark.parametrize("override, why", [
    ({"NAVTYPE": 2}, "NAV refused: NAV1 is a localizer, no approach mode"),
    ({"NAVTYPE": 0}, "NAV refused: no VOR on NAV1"),
    ({"CDIV": 0}, "NAV refused: no NAV1 signal"),
    ({"TOFROM": 0}, "NAV refused: no NAV1 signal"),
])
def test_nav_with_a_radio_on_the_hsi_and_no_vor_to_fly_says_why(vor_flight, override, why):
    f = vor_flight()
    f.override.update(override)
    f.engage()
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLAT") == "ROL" and f.r("APLATARM") == ""
    assert f.r("APMSG") == why


def test_a_localizer_on_the_hsi_never_flies_a_good_gps_plan(database):
    # The engine's plan is good, and NAV on it engages at once with GPS on
    # the HSI; with NAV2's localizer there instead it is refused for that.
    f = NavFlight(database, route_two_turns())
    f.override.update({"NAVSRC": 1, "NAVTYPE": 2})
    f.write_sensors()
    f.engage()
    f.press("NAV")
    f.step(0.5)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "NAV refused: NAV2 is a localizer, no approach mode"
    f.override["NAVSRC"] = 2
    f.step(0.2)
    f.nav()


def test_navsrc_never_written_is_the_gps(database):
    f = NavFlight(database, route_two_turns())
    f.engage()
    f.nav()
    assert f.r("APLAT") == "GPS"


# --------------------------------------------------------------------------
# Engage, arm, capture, track, the station
# --------------------------------------------------------------------------
def test_nav_on_the_course_engages_vor_at_once(vor_flight):
    f = vor_flight(x=0.05, heading=0.0)
    f.engage()
    f.press("NAV")
    f.step(0.2)
    assert f.r("APLATARM") == ""
    f.until(lambda: f.r("APLAT") == "VOR", 2.0, "VOR shown")
    assert f.state() == (True, "VOR", "VS")
    assert f.il.lat.verb == "TRK"
    assert sent_track(f) == pytest.approx(0.0, abs=2.0) or sent_track(f) > 358.0


def test_intercept_track_inbound_cross_the_station_and_track_outbound_in_a_crosswind(vor_flight):
    """The definition of done, on the stand-in: from HDG 045, 2 nm west of
    the 180 radial 8 nm out, with 20 kt from the west, NAV arms, captures,
    tracks the 360 course in, holds it over the station and tracks it out."""
    f = vor_flight(x=-2.0, y=-8.0, heading=45.0, wind=(270.0, 20.0))
    f.set("HEADBUG", 45.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLATARM") == "VOR" and f.r("APLAT") == "HDG"
    f.until(lambda: f.r("APLAT") == "VOR", 120.0, "captured")
    # Settled inbound: on the radial within 0.05 nm from 3 nm out.
    f.until(lambda: f.along() > -3.0, 300.0, "3 nm out")
    assert abs(f.xtk()) < 0.05
    # Over the station the course is held: no chase of the needle.
    f.until(lambda: f.along() > -0.3, 120.0, "at the station")
    held = []
    while f.along() < 0.5:
        f.step()
        held.append(sent_track(f))
    assert max(abs(wrap180(h)) for h in held) < 3.0
    # Outbound to 5 nm, on the radial.
    f.until(lambda: f.along() > 5.0, 300.0, "5 nm out")
    assert f.r("APLAT") == "VOR"
    assert f.peak["out"] < 0.1
    assert abs(f.xtk()) < 0.03
    # The heading carried the wind correction, about 9 deg left.
    assert wrap180(f.il.heading) == pytest.approx(-8.8, abs=1.0)


def test_a_receiver_that_flags_in_the_cone_is_flown_through(vor_flight):
    f = vor_flight(x=0.02, y=-3.0, heading=0.0, wind=(270.0, 20.0), cone_nm=0.4)
    f.engage()
    f.nav()
    f.until(lambda: f.along() > 3.0, 200.0, "3 nm out")
    assert f.r("APLAT") == "VOR"
    assert f.peak["out"] < 0.1


def test_a_flag_away_from_the_station_drops_to_rol_after_2_s(vor_flight):
    # Half scale off the course: not the station's cone.
    f = vor_flight(x=-0.7, heading=30.0)
    f.engage()
    f.nav()
    f.step(1.0)
    f.override["CDIV"] = 0
    f.step(1.5)
    assert f.r("APLAT") == "VOR"
    f.step(1.0)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "NAV lost: no NAV1 signal"


def test_a_flickering_flag_drops_vor_to_rol_through_the_guidance_computer(vor_flight):
    """Safety and Compliance, AER-9200: off centre, a flag on 1.5 s and off
    0.2 s is NAV lost by 4 s after the first flag, said on APMSG, ROL shown;
    while flown through it is said as flagged."""
    f = vor_flight(x=-0.7, heading=30.0)
    f.engage()
    f.nav()
    f.step(1.0)
    t0, said, lost = f.il.t, set(), None
    while f.il.t - t0 < 20.0 and lost is None:
        for value, secs in ((0, 1.5), (1, 0.2)):
            f.override["CDIV"] = value
            for _ in range(int(round(secs / 0.1))):
                f.step()
                said.add(f.r("APMSG"))
                if f.r("APLAT") == "ROL":
                    lost = f.il.t
                    break
            if lost is not None:
                break
    assert lost is not None and lost - t0 <= 4.0
    assert f.r("APMSG") == "NAV lost: no NAV1 signal"
    assert "NAV1 flagged: holding course" in said


def test_a_flag_flown_through_is_said_and_cleared_when_good(vor_flight):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.step(5.0)
    f.override["CDIV"] = 0
    f.step(1.0)
    assert f.r("APLAT") == "VOR"
    assert f.r("APMSG") == "NAV1 flagged: holding course"
    del f.override["CDIV"]
    f.step(1.0)                 # good, but not yet for 3 s: still said
    assert f.r("APMSG") == "NAV1 flagged: holding course"
    f.step(2.5)
    assert f.r("APMSG") == ""
    assert f.r("APLAT") == "VOR"


def test_a_flag_flown_through_never_hides_another_message(vor_flight):
    """Safety and Compliance, AER-9205: re-said every cycle, the flag text
    erased a speed caution in 0.1 s. Another message stays its full time;
    the flag text comes back after it, while the flag is still flown."""
    from fixgw import autopilot
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.step(5.0)
    f.override["CDIV"] = 0          # centred, TO: flown through up to 60 s
    f.step(1.0)
    assert f.r("APMSG") == "NAV1 flagged: holding course"
    f.gc._say("Speed low: add power", f.il.t)
    shown = 0
    for _ in range(int(autopilot.MSG_HOLD_S / 0.1) - 2):
        f.step()
        shown += f.r("APMSG") == "Speed low: add power"
    assert shown >= int(autopilot.MSG_HOLD_S / 0.1) - 3
    f.step(1.0)
    assert f.r("APLAT") == "VOR"
    assert f.r("APMSG") == "NAV1 flagged: holding course"


def test_a_flickering_flag_is_said_once_per_flag_clock(vor_flight):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.step(5.0)
    for _ in range(8):              # 1.5 s flagged, 0.2 s good, 13.6 s
        f.override["CDIV"] = 0
        f.step(1.5)
        del f.override["CDIV"]
        f.step(0.2)
    assert f.r("APLAT") == "VOR"
    said = [t for t in f.gc.status["nav"] if t == "NAV1 flagged: holding course"]
    assert len(said) == 1


def test_a_supplemental_receiver_is_coupled_and_said(vor_flight):
    """Bill, AER-6245: no adapter refuses coupling on NAVSUPP 1; until
    SDRVOR4's caution exists the press says so."""
    f = vor_flight(x=0.05, heading=0.0)
    f.override["NAVSUPP"] = 1
    f.engage()
    f.press("NAV")
    f.step(0.3)
    assert f.r("APMSG") == "NAV1 is supplemental: not a certified receiver"
    f.until(lambda: f.r("APLAT") == "VOR", 2.0, "VOR shown")


def test_a_flag_under_2_s_is_flown_through(vor_flight):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.step(5.0)
    f.override["TOFROM"] = 0
    f.step(1.0)
    del f.override["TOFROM"]
    f.step(5.0)
    assert f.r("APLAT") == "VOR"


def test_a_course_gone_old_drops_to_rol_at_once(vor_flight, database):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.silent.add("COURSE")
    database.get_raw_item("COURSE").fail = True
    f.step(0.3)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "NAV lost: no NAV1 course"


@pytest.mark.parametrize("override, why", [
    ({"NAVSRC": 2}, "NAV lost: nav source changed"),
    ({"NAVSRC": 1, "NAVTYPE": 1}, "NAV lost: nav source changed"),
    ({"NAV1FREQ": 114.0}, "NAV lost: NAV1 retuned"),
    ({"NAVTYPE": 2}, "NAV lost: NAV1 is a localizer, no approach mode"),
])
def test_a_changed_source_or_a_retuned_radio_drops_to_rol(vor_flight, override, why):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.step(2.0)
    f.override.update(override)
    f.step(0.3)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == why


def test_a_vor_selected_under_gps_nav_drops_to_rol(database):
    f = NavFlight(database, route_two_turns())
    f.engage()
    f.nav()
    f.override.update({"NAVSRC": 0, "NAVTYPE": 1, "CDIV": 1, "TOFROM": 1,
                       "COURSE": 90.0, "CDI": 0.0})
    f.step(0.3)
    assert f.r("APLAT") == "ROL"
    assert f.r("APMSG") == "NAV lost: nav source changed"


def test_armed_vor_disarms_on_a_flag(vor_flight):
    f = vor_flight(x=-3.0, y=-8.0, heading=90.0)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLATARM") == "VOR"
    f.override["CDIV"] = 0
    f.step(0.3)
    assert f.r("APLATARM") == ""
    assert f.r("APMSG") == "NAV disarmed: no NAV1 signal"
    assert f.r("APLAT") == "HDG"


def test_nav_pressed_in_vor_cancels_to_rol(vor_flight):
    f = vor_flight(x=0.02)
    f.engage()
    f.nav()
    f.press("NAV")
    f.until(lambda: f.r("APLAT") == "ROL", 3.0)


def test_vor_is_flown_true_with_a_large_variation(vor_flight):
    # MAGVAR is positive west: COURSE 020 magnetic with 20 deg west is 000 true.
    f = vor_flight(x=0.02, heading=0.0, magvar=20.0)
    f.engage()
    f.nav()
    f.step(10.0)
    assert abs(wrap180(sent_track(f))) < 3.0
    assert abs(f.xtk()) < 0.05


def test_vor_with_the_fd_alone_steers_the_bars(vor_flight):
    f = vor_flight(x=-0.1, heading=0.0)
    f.press("FD")
    f.until(lambda: f.r("FDENG"), 2.0)
    f.press("NAV")
    f.step(0.3)
    assert f.r("APLAT") == "VOR" and f.r("APENG") is False
    assert f.r("FDROLL") > 0.0          # left of the course: bank right
