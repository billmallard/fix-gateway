"""NAV through a missed approach's coded heading (MISSHDG1, fix-gateway#899;
doc/flight_guidance.md section 4.5; doc/plugins/flightplan.md, "Heading
legs").

A VI ("fly heading 340 to intercept") followed by a CF used to be VECTORS:
the plan suspended, NAV dropped to wings level, and the pilot flew it in HDG
and activated the next leg by hand (Bill, KHKY ILS RWY 24, 2026-12-31). Now
the engine publishes the heading (``FPLPHASE`` HEADING, ``FPLCRS`` the
heading, ``FPLTURN`` its coded turn while owed), NAV flies it as a heading,
and the engine ends the leg with a fly-by turn where the track meets the
course.

The procedures are cycle 2613's CIFP records, turned into slots by
``fixgw.sim.fplroute`` as the synthetic tier loads them: KHKY ILS RWY 24
(climb on the runway course to 1,700 ft, turn right heading 340, join 094 to
BZM, hold) and KHSA ILS RWY 18 (climb to 700 ft, turn left heading 010, join
257 to STENN, hold). The stand-in flies a steady wind here: a TRK target is
flown as the heading that makes that track, a HDG target as the heading.
"""

import itertools
import math
import types
from pathlib import Path

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.flightplan import MainThread as FlightplanThread
from fixgw.inner_loop import Own
from fixgw.sim import fplroute
from fixgw.sim.cifp import Cifp
from tests.standin_inner_loop import StandIn, wrap180

from .test_nav import NavFlight

CIFP = Path(__file__).resolve().parents[3] / "src/fixgw/sim/profiles/cifp"

# MAGVAR is positive west (the airport records' W006 and W002).
KHKY = dict(file="FAACIFP18-2613-KHKY-I24", airport="KHKY", approach="I24", magvar=6.0,
            map_alt=1450.0, heading=340.0, turn="R", course=94.0, fix="BZM")
KHSA = dict(file="FAACIFP18-2613-KHSA-I18-Z", airport="KHSA", approach="I18-Z", magvar=2.0,
            map_alt=450.0, heading=10.0, turn="L", course=256.7, fix="STENN")


def procedure(case):
    slots, segs = fplroute.procedure_slots(Cifp(CIFP / case["file"]), case["airport"], case["approach"], "",
                                           case["magvar"], hold_speed_kt=90.0)
    wps = [engine.Waypoint(s["ID"], s["LAT"], s["LON"], s["TYPE"], s["PT"], s["CRS"], s["DST"], s["ALT"],
                           s["SPD"], s["SGI"], s["FLAGS"], s["CTRLAT"], s["CTRLON"], s["TURN"]) for s in slots]
    segments = [engine.Segment(g["KIND"], g["ID"], g["ENT"], g["EXT"], g["FIRST"], g["LAST"]) for g in segs]
    return wps, segments


def slot(wps, pt=None, flag=None):
    return next(i for i, w in enumerate(wps, start=1)
                if (pt is not None and w.pt == pt) or (flag is not None and w.flags & flag))


class WindStandIn(StandIn):
    """The stand-in in a steady wind, ``WIND_KT`` from ``WIND_FROM`` (true).
    Its heading is the nose; the track is the nose plus the drift. A TRK
    target is flown as the heading that makes that track, as a real inner
    loop's track hold does."""

    WIND_FROM = 0.0
    WIND_KT = 0.0

    def ground(self):
        """(GS kt, track true deg)."""
        h = math.radians(self.heading)
        w = math.radians(self.WIND_FROM + 180.0)
        ve = self.tas_kt * math.sin(h) + self.WIND_KT * math.sin(w)
        vn = self.tas_kt * math.cos(h) + self.WIND_KT * math.cos(w)
        return math.hypot(ve, vn), math.degrees(math.atan2(ve, vn)) % 360.0

    def heading_for(self, track):
        rel = math.radians(self.WIND_FROM - track)
        x = max(-1.0, min(1.0, self.WIND_KT * math.sin(rel) / self.tas_kt))
        return (track + math.degrees(math.asin(x))) % 360.0

    def own(self):
        o = super().own()
        return Own(o.alt, o.vs, o.heading, self.ground()[1], o.pitch, o.bank, o.tas, o.geo)

    def _roll_target(self, dt):
        if self.lat is None or self.lat.verb != "TRK":
            return super()._roll_target(dt)
        deg, limit = self.lat.values
        want = max(-limit, min(limit, self.BANK_GAIN * wrap180(self.heading_for(deg) - self.heading)))
        self.roll_cmd = want
        roll = self.ROLL_RATE * dt
        self.bank += max(-roll, min(roll, want - self.bank))
        self._turn(dt)


class MissedFlight(NavFlight):
    """NavFlight in the wind: the position moves along the track at the GS,
    TRACK and GS are the ground's, HEAD the nose's, and the engine reads the
    track. FPLTURN reaches the bus, and FPLCRS stays good on a heading leg
    (the plugin's crs_valid)."""

    def write_sensors(self):
        if not self.sensors:
            return
        il = self.il
        gs, trk = il.ground()

        def w(key, value):
            if key not in self.frozen:
                self.db.write(key, value)

        w("ROLL", round(il.bank, 2))
        w("PITCH", round(il.pitch_cmd if il.engaged else 0.0, 2))
        w("TRACK", round(trk, 2))
        w("HEAD", round((il.heading + self.magvar) % 360.0, 2))
        w("ALT", round(il.alt_ft, 1))
        w("VS", round(il.vs_fpm, 1))
        w("TAS", il.tas_kt)
        w("IAS", il.tas_kt)
        w("MAGVAR", self.magvar)
        w("ANORM", round(il.load, 3))
        if self.engine is None:
            return
        if il.t > getattr(self, "_moved_at", -1.0):
            self._moved_at = il.t
            self.lat, self.lon = geo.destination_point(self.lat, self.lon, trk, gs * 0.1 / 3600.0)
        self.out = o = self.engine.update(self.lat, self.lon, gs, self.magvar, True, self.fix_type_ok, None,
                                          1000.0 + il.t, alt_ft=il.alt_ft, track_true=trk)
        fail = bool(o.get("fail"))
        keys = {"GPSSRC": 0, "GPSCRS": round(o["crs"], 1) % 360.0, "XTRACK": o["xtk"],
                "GPSTF": o["tf"], "FPLSTATE": o["state"], "FPLPHASE": o.get("phase", ""),
                "FPLSUSPMAP": o["susp_map"], "FPLTURN": o["turn"], "GS": gs}
        keys.update(self.override)
        for key, value in keys.items():
            if key in self.silent:
                continue
            self.db.write(key, value)
            item = self.db.get_raw_item(key)
            if key == "GPSCRS":
                item.fail = fail and not o.get("crs_valid", False)
            elif key in ("XTRACK", "GPSTF"):
                item.fail = fail


def wind_standin(wind_from, wind_kt):
    return type("Wind", (WindStandIn,), {"WIND_FROM": wind_from, "WIND_KT": wind_kt})


def on_final(database, case, tas, wind=(0.0, 0.0), level="target", before_nm=1.0):
    """Coupled in NAV and VS 0 on the final course, ``before_nm`` short of
    the MAP, the MAP leg active, ALT armed at 5,000 ft."""
    wps, segments = procedure(case)
    m = slot(wps, flag=engine.FLAG_MAP)
    faf, mp = wps[m - 2], wps[m - 1]
    crs = geo.bearing_deg(faf.lat, faf.lon, mp.lat, mp.lon)
    start = geo.destination_point(mp.lat, mp.lon, crs + 180.0, before_nm)
    standin = wind_standin(*wind)
    f = MissedFlight(database, wps, act=m, start=start, segments=segments, heading=crs,
                     magvar=case["magvar"], tas=tas, alt=case["map_alt"], level=level,
                     engine_alt=True, standin=standin)
    f.il.heading = standin.heading_for(f.il, crs)
    f.set("ALTSEL", 5000)
    f.engage()
    f.nav()
    return f, wps


def fly_the_missed(f, wps, limit_s=1800.0):
    """Past the MAP's suspend, Fly the missed and climb at 1,000 fpm, then on
    until the hold's circuit has begun. One row a cycle: (APLAT, APMSG,
    FPLACTLEG, FPLPHASE, heading true, track true, XTRACK, CDISCALE-scaled
    needle, the lateral verb sent, FPLTURN)."""
    f.until(lambda: f.out["susp_map"] == 1, 300.0, "the MAP's suspend")
    f.step(2.0)
    f.command("RESUME")
    # 1,000 fpm from 250 ft below the climb leg's altitude: at 180 kt a
    # slower climb passes the CA slot's point first, and its TO/FROM reads
    # FROM there, which drops NAV (a CA matter, not this leg's).
    f.set("VSSEL", 1000)
    hm = slot(wps, pt="HM")
    rows = []
    for _ in range(int(limit_s / 0.1)):
        f.step()
        o = f.out
        rows.append(dict(aplat=f.r("APLAT"), msg=f.r("APMSG"), leg=o["act_leg"], phase=o["phase"],
                         heading=f.il.heading % 360.0, track=f.il.ground()[1], xtk=o["xtk"],
                         cdi=o["cdi"], verb=f.il.lat.verb if f.il.lat else "", turn=o["turn"],
                         fail=o.get("fail", False), alt=f.il.alt_ft))
        if o["act_leg"] == hm and o["phase"] == "HOLD":
            break
        if f.engine._leg_phase == engine.LEGPHASE_HDG_NO_INTC and len(rows) > 1 and rows[-2]["phase"] != "VECTORS":
            f.gave_up = (f.lat, f.lon, f.il.ground()[1], o.get("msg"))
        if getattr(f, "gave_up", None) and len(rows) > 150 and all(r["phase"] == "VECTORS" for r in rows[-150:]):
            break
    return rows


TASES = (80.0, 130.0, 180.0)


def meets_course_past_fix(lat, lon, track, case, wps):
    """Independently of the engine: on a flat local frame at the fix, does
    the line from (lat, lon) along ``track`` meet the CF's course beyond
    its fix?"""
    fix = wps[slot(wps, pt="VI")]
    course = math.radians(case["course"] - case["magvar"])
    d, b = geo.distance_nm(fix.lat, fix.lon, lat, lon), math.radians(geo.bearing_deg(fix.lat, fix.lon, lat, lon))
    px, py = d * math.sin(b), d * math.cos(b)                  # east, north of the fix
    ux, uy = math.sin(course), math.cos(course)                # along the course
    tx, ty = math.sin(math.radians(track)), math.cos(math.radians(track))
    # p + s t = q u: solve for q, the along-course distance from the fix
    det = ux * (-ty) - uy * (-tx)
    q = (px * (-ty) - py * (-tx)) / det
    return q > 0.0


# In 25 kt from the east heading 010 drifts west enough at 80 kt that its
# track meets STENN's course past STENN: the issue's "wind" case. The engine
# must say so and drop NAV, not join on a guess. (At 130 kt it meets the
# course just before STENN, and passes STENN inside the turn.)
WILL_NOT_MEET = {("KHSA", 80.0, 98.0)}


def winds(case):
    """No wind, and 25 kt across the heading from each side."""
    return [(0.0, 0.0), ((case["heading"] - case["magvar"] + 90.0) % 360.0, 25.0),
            ((case["heading"] - case["magvar"] - 90.0) % 360.0, 25.0)]


MATRIX = [pytest.param(case, tas, wind, id="%s-%dkt-%s" % (case["airport"], tas,
                                                           "calm" if not wind[1] else "%03.0f@25" % wind[0]))
          for case in (KHKY, KHSA) for tas in TASES for wind in winds(case)]


# --------------------------------------------------------------------------
# The coding the tests fly
# --------------------------------------------------------------------------
def test_the_missed_approaches_are_coded_as_these_tests_fly_them():
    for case in (KHKY, KHSA):
        wps, segments = procedure(case)
        vi = slot(wps, pt="VI")
        w, cf = wps[vi - 1], wps[vi]
        assert (w.crs, w.turn, cf.pt, cf.id, cf.crs) == (case["heading"], case["turn"], "CF", case["fix"],
                                                          case["course"])
        assert wps[vi - 2].pt == "CA" and wps[vi + 1].pt == "HM"
        assert segments[w.sgi - 1].kind == engine.SEGKIND_MISSED


# --------------------------------------------------------------------------
# Flown coupled from Fly the missed to the hold
# --------------------------------------------------------------------------
@pytest.mark.parametrize("case, tas, wind", MATRIX)
def test_the_missed_is_flown_coupled_to_the_hold(database, case, tas, wind):
    f, wps = on_final(database, case, tas, wind)
    rows = fly_the_missed(f, wps)
    vi, hm = slot(wps, pt="VI"), slot(wps, pt="HM")
    if (case["airport"], tas, round(wind[0])) in WILL_NOT_MEET:
        lat, lon, track, msg = f.gave_up
        assert msg == "HDG %03.0f NO INTERCEPT %s: PAST FIX" % (case["heading"], case["fix"])
        assert meets_course_past_fix(lat, lon, track, case, wps), "the engine gave up on a track that meets it"
        assert f.engine.act_leg == vi, "sequenced on a guess"
        assert rows[-1]["aplat"] == "ROL" and "NAV lost: VECTORS" in {r["msg"] for r in rows}
        print("%s %d kt wind %s: will not meet the course before the fix, %s" % (case["airport"], tas, wind, msg))
        return
    assert rows[-1]["leg"] == hm and rows[-1]["phase"] == "HOLD", "the hold was not entered"
    # NAV stayed on, and no leg was activated by hand: only RESUME was sent.
    assert {r["aplat"] for r in rows} == {"GPS"}
    assert not [r["msg"] for r in rows if r["msg"].startswith("NAV lost")]
    on_vi = [r for r in rows if r["leg"] == vi]
    heading = [r for r in on_vi if r["phase"] == "HEADING"]
    assert heading, "the heading leg was never flown"
    assert {r["verb"] for r in heading[20:]} == {"HDG"}, "flown as a track, not a heading"
    # The turn to the heading is the coded way.
    sign = 1.0 if case["turn"] == "R" else -1.0
    turns = [wrap180(b["heading"] - a["heading"]) for a, b in zip(heading, heading[1:])]
    assert sum(t for t in turns if t * sign < 0) > -1.0 * 3, "turned against the coded direction"
    assert sign * sum(turns) > 0.0
    # Held there: within 2 deg of the coded heading once turned to it.
    want = (case["heading"] - case["magvar"]) % 360.0
    held = [r for r in heading if abs(wrap180(r["heading"] - want)) < 2.0]
    assert held, "never on the heading"
    after = heading[heading.index(held[0]):]
    assert max(abs(wrap180(r["heading"] - want)) for r in after) < 2.0
    # From the capture (the turn onto the course, still on the heading leg's
    # slot) to the hold, the needle never reaches full scale. A turn that
    # ends past the fix goes on into the hold with no CF rows at all.
    turn = [r for r in on_vi if r["phase"] != "HEADING"]
    cf = [r for r in rows if r["leg"] == vi + 1]
    assert turn, "the turn onto the course was never flown"
    worst = max(abs(r["cdi"]) for r in turn + cf)
    print("%s %d kt wind %s: heading leg %.0f s, CF %.0f s, worst needle %.2f, msgs %s" % (
        case["airport"], tas, wind, len(on_vi) * 0.1, len(cf) * 0.1, worst,
        sorted({r["msg"] for r in rows if r["msg"]})))
    # Never full scale. The worst, 0.77 at 180 kt with a tailwind in the
    # turn, is NAV's law cutting inside the arc (it banks to 25 deg, the arc
    # is sized at 15), as on any fly-by turn that size and speed.
    assert worst < 1.0, "needle %.2f of full scale on the course" % worst


# --------------------------------------------------------------------------
# The pilot's ways out, and the failure path
# --------------------------------------------------------------------------
def on_the_heading(database, level="target"):
    """KHKY at 130 kt, calm, flown coupled from Fly the missed until the
    heading leg is being flown."""
    f, wps = on_final(database, KHKY, 130.0, level=level)
    f.until(lambda: f.out["susp_map"] == 1, 300.0, "the MAP's suspend")
    f.command("RESUME")
    f.set("VSSEL", 1000)
    f.until(lambda: f.out["phase"] == "HEADING", 120.0, "the heading leg")
    want = (KHKY["heading"] - KHKY["magvar"]) % 360.0
    f.until(lambda: abs(wrap180(f.il.heading - want)) < 1.0, 120.0, "on the heading")
    f.step(5.0)
    return f, wps


def test_nav_flies_the_heading_at_both_levels(database, level):
    f, wps = on_the_heading(database, level)
    f.step(40.0)
    assert f.r("APLAT") == "GPS"
    assert f.r("APMSG") in ("", "NAV: heading 340")
    want = (KHKY["heading"] - KHKY["magvar"]) % 360.0
    assert abs(wrap180(f.il.heading - want)) < 2.0


def test_hdg_takes_over_on_the_heading_leg(database):
    f, wps = on_the_heading(database)
    f.set("HEADBUG", 200)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 2.0, "HDG")
    f.step(60.0)
    assert f.r("APLAT") == "HDG"
    assert abs(wrap180(f.il.heading - (200 - KHKY["magvar"]))) < 3.0
    assert f.il.lat.verb == "HDG"


def test_a_nav_press_on_the_heading_leg_engages_at_once(database):
    f, wps = on_the_heading(database)
    f.set("HEADBUG", 250)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 2.0, "HDG")
    f.step(10.0)
    f.press("NAV")
    f.until(lambda: f.r("APLAT") == "GPS", 2.0, "GPS")
    assert f.r("APLATARM") == ""


def test_armed_nav_does_not_capture_a_heading_leg(database):
    # Armed over HDG before the heading leg began: it stays armed, and the
    # aircraft stays on the pilot's heading.
    f, wps = on_the_heading(database)
    f.set("HEADBUG", 250)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 2.0, "HDG")
    f.gc.lat_arm = "GPS"
    f.step(20.0)
    assert f.r("APLAT") == "HDG" and f.r("APLATARM") == "GPS"
    assert f.out["phase"] == "HEADING"


def test_no_intercept_drops_nav_and_says_why(database):
    # Moved past BZM, still south of its 094 course: the heading would
    # meet the course beyond the fix.
    f, wps = on_the_heading(database)
    bzm = wps[slot(wps, pt="VI")]
    lat, lon = geo.destination_point(bzm.lat, bzm.lon, 94.0 - KHKY["magvar"], 3.0)
    f.lat, f.lon = geo.destination_point(lat, lon, 94.0 - KHKY["magvar"] + 90.0, 2.0)
    f.until(lambda: f.out["phase"] == "VECTORS", 6.0, "the failure judged on a steady track")
    assert f.engine.act_leg == slot(wps, pt="VI"), "nothing sequenced on a guess"
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "NAV dropped")
    assert f.r("APMSG") == "NAV lost: VECTORS"


# --------------------------------------------------------------------------
# The engine's writes, read across (Architecture's handoff order, AER-9639)
# --------------------------------------------------------------------------
SELECTED = {"FPLCRS": "GPSCRS", "FPLXTK": "XTRACK", "FPLTF": "GPSTF", "FPLSTATE": "FPLSTATE",
            "FPLSUSPMAP": "FPLSUSPMAP", "FPLPHASE": "FPLPHASE", "FPLTURN": "FPLTURN"}
READ = tuple(SELECTED.values())


def plugin_writes(out, phase_before):
    """The flightplan plugin's writes of one cycle's outputs, in its order,
    after a cycle that wrote FPLPHASE ``phase_before``: (key NAV reads,
    value, flagged)."""
    writes = []
    fake = types.SimpleNamespace(
        _setval=lambda key, value, fail=False, bad=False: writes.append((key, value, fail or bad)),
        _intmon_out=False, _phase_written=phase_before, parent=types.SimpleNamespace(db_write=lambda *a: None),
        _write_dest=lambda *a: None, _write_turn=lambda turn: writes.append(("FPLTURN", turn, False)),
        _write_hold_entry=lambda *a: None, _write_vertical=lambda *a: None)
    FlightplanThread._write_outputs(fake, out)
    return [(SELECTED[k], v, bad) for k, v, bad in writes if k in SELECTED]


def put(f, key, value, flagged):
    """One write as the plugin makes it, its flag with it (the plugin's
    fail or bad; the harness's own flags cleared)."""
    f.db.write(key, value)
    item = f.db.get_raw_item(key)
    item.fail, item.bad = False, flagged


def read_across(f, before, after):
    """NAV's guidance read with each of its reads landing anywhere in the
    plugin's writes of ``after``'s cycle, in order, from ``before``'s:
    every way one guidance cycle can interleave with one plugin cycle.
    Returns the refusals seen."""
    writes = plugin_writes(after, before["phase"])
    reads = 10
    # The coded heading of the HEADING cycle, and what the guidance computer
    # read on the cycle before (a heading-leg course, or none).
    coded = after["crs"] if after["phase"] == "HEADING" else before["crs"]
    read_before = before["crs"] if before["phase"] == "HEADING" else None
    inp = {"MAGVAR": KHKY["magvar"], "TAS": 130.0}
    seen = set()
    for cuts in itertools.combinations_with_replacement(range(len(writes) + 1), reads):
        for key, value, bad in plugin_writes(before, ""):
            put(f, key, value, bad)
        done, calls = [0], [0]
        valid = type(f.gc)._valid

        def interleaved(self, key, cuts=cuts, done=done, calls=calls):
            if key in READ and calls[0] < reads:
                while done[0] < cuts[calls[0]]:
                    put(f, *writes[done[0]])
                    done[0] += 1
                calls[0] += 1
            return valid(self, key)
        f.gc._valid = types.MethodType(interleaved, f.gc)
        # One cycle, read twice as _nav_laws and then _lateral read it, on a
        # clock that moves on every call as the plugin's time.monotonic does.
        f.gc.cycle = getattr(f.gc, "cycle", 0) + 1
        f.gc.hdg_read, f.gc.hdg_prev = (f.gc.cycle - 1, read_before), None
        clock, f.gc.clock = f.gc.clock, (lambda tick=[f.il.t]: tick.__setitem__(0, tick[0] + 1e-4) or tick[0])
        try:
            f.gc._gps(inp)
            nav, why = f.gc._gps(inp)
        finally:
            del f.gc._valid
            f.gc.clock = clock
        if nav is None:
            seen.add((cuts, why))
        elif nav.heading and nav.turn is None and after["turn"]:
            seen.add((cuts, "a heading without its coded turn"))
        elif nav.heading and nav.confirmed and abs(wrap180(
                (nav.dtk + KHKY["magvar"]) - coded)) > 0.5:
            # Flown and said: it must be the coded heading (Architecture, #908).
            seen.add((cuts, "flies heading %.1f, coded %.1f" % ((nav.dtk + KHKY["magvar"]) % 360.0, coded)))
    return seen


def test_no_read_across_the_heading_legs_edges_sees_a_refusal(database):
    # Coded left here, so a read between FPLPHASE and FPLTURN would show.
    wps, segments = procedure(KHKY)
    wps[slot(wps, pt="VI") - 1].turn = "L"
    f, _ = on_final(database, KHKY, 130.0)
    f.engine.load_route(wps, "T", f.seq + 1, segments)
    f.seq += 1
    f.until(lambda: f.out["susp_map"] == 1, 300.0, "the MAP's suspend")
    f.command("RESUME")
    f.set("VSSEL", 1000)
    outs = []
    f.until(lambda: outs.append(f.out) or f.out["phase"] == "HEADING", 120.0, "the heading leg")
    before, into = outs[-2], outs[-1]
    # Straight from the climb leg into the heading: no cycle on the heading
    # leg's slot flown as a line to its synthetic point.
    assert before["act_leg"] == slot(wps, pt="CA") and into["act_leg"] == slot(wps, pt="VI")
    assert into["turn"] == "L"
    assert read_across(f, before, into) == set(), "into the heading leg"
    f.until(lambda: outs.append(f.out) or f.out["phase"] != "HEADING", 900.0, "the turn onto the course")
    last, out_of = outs[-2], outs[-1]
    assert (last["phase"], out_of["fail"]) == ("HEADING", False)
    assert read_across(f, last, out_of) == set(), "out of the heading leg"
