"""NAV through the missed approach point's suspend (GOMISS3,
fix-gateway#863; doc/flight_guidance.md section 4.5; the guidance rules
table's MAP row, makerplane/briefs/flight_plan_plan.md 3.3.1).

At the MAP the plan suspends (``FPLSTATE`` 3, ``FPLSUSPMAP`` 1) and the
engine goes on FROM the MAP on the final course's extension. NAV flies that
extension, and is still on when Fly the missed (``FPLCMD RESUME``) makes
the first missed leg active, so it flies the missed's first turn from where
the engine starts it. The pilot's SUSP and vectors still refuse or drop
NAV, and HDG takes over at a press (pyEfis ``docs/going_missed_spike.md``,
hazards GM-2 and GM-3).

The procedures are the committed cycle 2611 CIFP excerpts, turned into
slots by ``fixgw.sim.fplroute`` as the synthetic tier loads them: KSSF
RNAV (GPS) 28, whose missed climbs on the runway course to 1,100 ft and
then turns right the long way direct GANLE (the shape of GOMISS1's m1 at
KTRI RNAV 09), and KDED RNAV (GPS) 30, whose missed goes straight on to
XEHMO (the shape of t1 at KTRI RNAV 05).
"""

import itertools
import types
from pathlib import Path

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.flightplan import MainThread as FlightplanThread
from fixgw.plugins.guidance import laws
from fixgw.sim import fplroute
from fixgw.sim.cifp import Cifp

from .test_nav import NavFlight, track_of

CIFP = Path(__file__).resolve().parents[3] / "src/fixgw/sim/profiles/cifp"
MAGVAR = -3.0       # FIX MAGVAR, positive west: KSSF's E0030, KDED's taken as the same
TAS = 110.0


def procedure(name, airport, approach, transition):
    slots, segs = fplroute.procedure_slots(Cifp(CIFP / name), airport, approach, transition, MAGVAR)
    wps = [engine.Waypoint(s["ID"], s["LAT"], s["LON"], s["TYPE"], s["PT"], s["CRS"], s["DST"], s["ALT"],
                           s["SPD"], s["SGI"], s["FLAGS"], s["CTRLAT"], s["CTRLON"], s["TURN"]) for s in slots]
    segments = [engine.Segment(g["KIND"], g["ID"], g["ENT"], g["EXT"], g["FIRST"], g["LAST"]) for g in segs]
    return wps, segments


def kssf():
    return procedure("FAACIFP18-2611-KSSF-R28", "KSSF", "R28", "XTEND")


def kded():
    return procedure("FAACIFP18-2611-KDED-R30", "KDED", "R30", "OAKIE")


def slot(wps, flag=None, pt=None):
    return next(i for i, w in enumerate(wps, start=1)
                if (flag is not None and w.flags & flag) or (pt is not None and w.pt == pt))


def final_course(wps):
    m = slot(wps, flag=engine.FLAG_MAP)
    faf, mp = wps[m - 2], wps[m - 1]
    return geo.bearing_deg(faf.lat, faf.lon, mp.lat, mp.lon)


def on_final(database, level, wps, segments, before_nm=1.5, alt=1500.0, tas=TAS, **kw):
    """Coupled in NAV and VS 0 on the final course, ``before_nm`` short of
    the MAP, with the MAP leg active."""
    m = slot(wps, flag=engine.FLAG_MAP)
    mp = wps[m - 1]
    crs = final_course(wps)
    start = geo.destination_point(mp.lat, mp.lon, crs + 180.0, before_nm)
    f = NavFlight(database, wps, act=m, start=start, segments=segments, heading=crs,
                  magvar=MAGVAR, tas=tas, alt=alt, level=level, engine_alt=True, **kw)
    f.set("ALTSEL", 5000)
    f.engage()
    f.nav()
    return f


def past_map(f):
    f.until(lambda: f.out["susp_map"] == 1, 120.0, "the MAP's suspend")
    assert f.out["state"] == engine.STATE_SUSP and f.out["tf"] == engine.TF_FROM


def watch(f, seconds, until=None):
    """Step, recording (APLAT, APMSG, track flown, ALT) each cycle; stop
    early when ``until`` holds."""
    rows = []
    for _ in range(int(round(seconds / 0.1))):
        f.step()
        rows.append((f.r("APLAT"), f.r("APMSG"), f.il.heading % 360.0, f.il.alt_ft))
        if until is not None and until():
            break
    return rows


def never_lost(rows):
    assert {r[0] for r in rows} == {"GPS"}
    assert not [r[1] for r in rows if r[1].startswith("NAV ")], "NAV lost or disarmed"


# --------------------------------------------------------------------------
# The suspend is flown (GM-2: NAV flies straight on, and turns only after
# Fly the missed)
# --------------------------------------------------------------------------
def test_nav_flies_the_final_course_extension_through_the_maps_suspend(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    past_map(f)
    rows = watch(f, 60.0)
    never_lost(rows)
    crs = final_course(wps)
    assert max(abs(laws.wrap180(r[2] - crs)) for r in rows) < 2.0, "it turned before Fly the missed"
    assert abs(f.xtk()) < 0.02
    assert f.out["susp_map"] == 1, "still suspended: nothing sequenced by itself"


def test_nav_pressed_during_the_maps_suspend_engages_on_the_extension(database, level):
    # Off before the MAP (ROL), NAV pressed after it: accepted, not refused.
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    f.press("NAV")
    f.until(lambda: f.r("APLAT") == "ROL", 2.0, "NAV off")
    past_map(f)
    f.step(2.0)
    f.nav()
    assert not f.r("APMSG").startswith("NAV ")
    assert f.il.lat.verb == "TRK"
    assert abs(laws.wrap180(track_of(f.il.lat) - final_course(wps))) < 3.0


# --------------------------------------------------------------------------
# Fly the missed: the turn starts where the chart allows
# --------------------------------------------------------------------------
def test_from_above_the_climb_legs_altitude_the_coded_right_turn_starts_at_the_press(database, level):
    # m1's shape: at 1,500 ft the CA (to 1,100) ends at once, and the right
    # turn direct GANLE is flown coupled from where the airplane is.
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    past_map(f)
    f.step(5.0)
    crs = final_course(wps)
    f.command("RESUME")
    df = slot(wps, pt="DF")
    rows = watch(f, 900.0, until=lambda: f.leg() > df)
    never_lost(rows)
    assert f.out["apr"] == engine.APR_MISSED
    # The first heading change is to the right, within 10 s of the press.
    turned = next(i for i, r in enumerate(rows) if abs(laws.wrap180(r[2] - crs)) > 5.0)
    assert turned * 0.1 < 10.0
    assert laws.wrap180(rows[turned][2] - crs) > 0.0, "turned left"
    # Right the long way round: through north, never back through the final course's left.
    swept = sum(laws.wrap180(b[2] - a[2]) for a, b in zip(rows, rows[1:]))
    assert swept > 180.0, "the short way, left"
    assert f.leg() > df, "GANLE reached"


def test_from_below_the_climb_legs_altitude_it_climbs_on_course_and_turns_at_its_altitude(database, level):
    # A balked landing: at 700 ft, climbing at 700 fpm, the CA holds the
    # runway course to 1,100 ft and only then does the right turn start.
    wps, segments = kssf()
    f = on_final(database, level, wps, segments, alt=700.0)
    past_map(f)
    f.set("VSSEL", 700)
    f.command("RESUME")
    assert f.engine.act_leg == slot(wps, pt="CA")
    rows = watch(f, 120.0, until=lambda: abs(laws.wrap180(f.il.heading - final_course(wps))) > 10.0)
    never_lost(rows)
    crs = final_course(wps)
    below = [r for r in rows if r[3] < 1090.0]
    assert below and max(abs(laws.wrap180(r[2] - crs)) for r in below) < 5.0, "turned below 1,100"
    assert f.il.alt_ft >= 1100.0
    assert laws.wrap180(f.il.heading - crs) > 0.0, "turned left"


def test_a_fast_slow_climb_past_the_climb_legs_point_keeps_nav(database, level):
    # CATF1 (fix-gateway#911): the CA has no fix, and its slot is a point
    # 2 nm along its course. At 180 kt and 500 fpm from 700 ft the 1,100 ft
    # comes about 2.4 nm on, past that point. The leg still reads TO, so
    # NAV flies the course up to the altitude, and the turn starts there.
    wps, segments = kssf()
    f = on_final(database, level, wps, segments, alt=700.0, tas=180.0)
    past_map(f)
    f.set("VSSEL", 500)
    f.command("RESUME")
    ca = slot(wps, pt="CA")
    assert f.engine.act_leg == ca
    point = wps[ca - 1]
    tfs, passed = [], False
    rows = []
    for _ in range(1200):
        f.step()
        rows.append((f.r("APLAT"), f.r("APMSG"), f.il.heading % 360.0, f.il.alt_ft))
        if f.engine.act_leg != ca:
            break
        tfs.append(f.out["tf"])
        passed = passed or geo.along_track_distance_to_waypoint_nm(
            f.out["fr_lat"], f.out["fr_lon"], point.lat, point.lon, f.lat, f.lon) < 0.0
    assert f.engine.act_leg > ca, "the CA never ended on its altitude"
    assert passed, "the climb ended before the CA's point: the case is not exercised"
    assert set(tfs) == {engine.TF_TO}
    never_lost(rows)
    assert f.il.alt_ft >= 1100.0 - engine.ALT_TERM_BAND_FT


def test_a_straight_missed_flies_on_to_its_fix_coupled(database, level):
    # t1's shape: KDED 30's missed goes straight on to XEHMO.
    wps, segments = kded()
    f = on_final(database, level, wps, segments, alt=1000.0)
    past_map(f)
    f.step(3.0)
    f.command("RESUME")
    fix = wps[slot(wps, pt="DF") - 1]
    rows = watch(f, 600.0, until=lambda: geo.distance_nm(f.lat, f.lon, fix.lat, fix.lon) < 2.0)
    never_lost(rows)
    crs = final_course(wps)
    assert max(abs(laws.wrap180(r[2] - crs)) for r in rows) < 5.0
    assert geo.distance_nm(f.lat, f.lon, fix.lat, fix.lon) < 2.0, "on to XEHMO"


# --------------------------------------------------------------------------
# What stays as it was (GM-3)
# --------------------------------------------------------------------------
def test_hdg_takes_over_from_nav_while_suspended_at_the_map(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    past_map(f)
    f.set("HEADBUG", geo.wrap360(final_course(wps) + 60.0 + MAGVAR))
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 2.0, "HDG")
    assert f.out["susp_map"] == 1
    f.step(30.0)
    assert f.r("APLAT") == "HDG"
    assert abs(laws.wrap180(f.il.heading - (final_course(wps) + 60.0))) < 5.0


def test_the_pilots_susp_in_the_missed_still_drops_nav(database, level):
    wps, segments = kded()
    f = on_final(database, level, wps, segments, alt=1000.0)
    past_map(f)
    f.command("RESUME")
    f.step(3.0)
    f.command("SUSP")
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "dropped")
    assert f.out["susp_map"] == 0
    assert f.r("APMSG") == "NAV lost: SUSP"


def test_the_pilots_susp_held_through_the_map_still_drops_nav(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments, before_nm=0.3)
    f.command("SUSP")
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "dropped")
    assert f.r("APMSG") == "NAV lost: SUSP"
    f.step(20.0)
    assert f.out["susp_map"] == 0, "the auto-suspend never fires over a SUSP"


def test_lost_guidance_at_the_map_still_drops_nav(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    past_map(f)
    f.db.write("GPS_FIX_TYPE", 1)
    f.fix_type_ok = False
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "dropped")
    assert f.out["susp_map"] == 1
    assert f.r("APMSG") == "NAV lost: GPS fix lost"


def test_an_old_fplsuspmap_reads_as_a_susp(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments)
    past_map(f)
    f.silent.add("FPLSUSPMAP")
    f.db.get_raw_item("FPLSUSPMAP").timestamp -= 10.0
    f.until(lambda: f.r("APLAT") == "ROL", 3.0, "dropped")
    assert f.r("APMSG") == "NAV lost: SUSP"


# --------------------------------------------------------------------------
# The engine's writes, read across (the plugin's order)
# --------------------------------------------------------------------------
# The keys NAV reads, as the GPSSRC selects copy them (GPSSRC 0).
SELECTED = {"FPLCRS": "GPSCRS", "FPLXTK": "XTRACK", "FPLTF": "GPSTF",
            "FPLSTATE": "FPLSTATE", "FPLSUSPMAP": "FPLSUSPMAP"}


def plugin_writes(out):
    """The flightplan plugin's writes of one cycle's outputs, in its order:
    (key NAV reads, value, fail), the other keys left out."""
    writes = []
    fake = types.SimpleNamespace(
        _setval=lambda key, value, fail=False, bad=False: writes.append((key, value, fail or bad)),
        _intmon_out=False, _phase_written="", parent=types.SimpleNamespace(db_write=lambda *a: None),
        _write_dest=lambda *a: None, _write_turn=lambda *a: None,
        _write_hold_entry=lambda *a: None, _write_vertical=lambda *a: None)
    FlightplanThread._write_outputs(fake, out)
    return [(SELECTED[k], v, bad) for k, v, bad in writes if k in SELECTED]


def read_across(f, before, after):
    """NAV's guidance read with each of its reads landing anywhere in the
    plugin's writes from ``before``'s cycle to ``after``'s, in order: every
    way one guidance cycle can interleave with one plugin cycle. Returns the
    refusals seen."""
    writes = plugin_writes(after)
    reads = 6      # FPLSUSPMAP, FPLSTATE, GPSCRS, XTRACK, GPSTF, FPLSUSPMAP
    inp = {"MAGVAR": MAGVAR, "TAS": TAS}
    seen = set()
    for cuts in itertools.combinations_with_replacement(range(len(writes) + 1), reads):
        for key, value, bad in plugin_writes(before):
            f.db.write(key, value)
            f.db.get_raw_item(key).bad = bad
        done, calls = [0], [0]
        valid = type(f.gc)._valid

        def interleaved(self, key, cuts=cuts, done=done, calls=calls):
            if key in ("FPLSUSPMAP", "FPLSTATE", "GPSCRS", "XTRACK", "GPSTF") and calls[0] < reads:
                while done[0] < cuts[calls[0]]:
                    k, v, bad = writes[done[0]]
                    f.db.write(k, v)
                    f.db.get_raw_item(k).bad = bad
                    done[0] += 1
                calls[0] += 1
            return valid(self, key)
        f.gc._valid = types.MethodType(interleaved, f.gc)
        try:
            nav, why = f.gc._gps(inp)
        finally:
            del f.gc._valid
        if nav is None:
            seen.add((cuts, why))
    return seen


def test_no_read_across_the_maps_suspend_or_fly_the_missed_sees_a_refusal(database, level):
    wps, segments = kssf()
    f = on_final(database, level, wps, segments, before_nm=0.2)
    outs = []
    f.until(lambda: outs.append(f.out) or f.out["susp_map"] == 1, 60.0, "the MAP's suspend")
    before, at_map = outs[-2], outs[-1]
    assert (before["state"], before["susp_map"], before["tf"]) == (engine.STATE_LEG, 0, engine.TF_TO)
    assert (at_map["state"], at_map["susp_map"], at_map["tf"]) == (engine.STATE_SUSP, 1, engine.TF_FROM)
    assert read_across(f, before, at_map) == set(), "the MAP's suspend"
    f.step(5.0)
    suspended = f.out
    f.command("RESUME")
    f.step()
    missed = f.out
    assert (missed["state"], missed["susp_map"], missed["tf"]) == (engine.STATE_LEG, 0, engine.TF_TO)
    assert read_across(f, suspended, missed) == set(), "Fly the missed"
