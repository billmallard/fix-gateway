# GLIDE3 (AER-8478, fix-gateway#614): the glide arithmetic of pyEfis
# docs/glide_guidance.md section 1.1, with no database and no pack.  Terrain
# comes from a function of position, so each test builds exactly the ground
# it argues about.
import math

import numpy as np
import pytest

from fixgw import geo
from fixgw.plugins.flightplan.engine import Point
from fixgw.plugins.glide import reach

FT_PER_NM = 1852.0 / 0.3048
START = (44.5, -121.5)


def perf(**kw):
    p = dict(glide_ratio=10.0, arrival_ft=1000.0, bank_deg=30.0, vg_kt=105.0)
    p.update(kw)
    return reach.Perf(**p)


def state(**kw):
    s = dict(lat=START[0], lon=START[1], track_true=0.0, talt_ft=6500.0,
             dalt_ft=6500.0, wind_from_true=0.0, wind_kt=0.0)
    s.update(kw)
    return reach.State(**s)


def flat(height_ft=0.0):
    return lambda lats, lons: np.full(np.shape(lats), float(height_ft))


def distance_from_start(lats, lons):
    la1, lo1 = map(math.radians, START)
    la2, lo2 = np.radians(lats), np.radians(lons)
    a = (np.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2)
    return 2 * np.arctan2(np.sqrt(a), np.sqrt(1 - a)) * geo.EARTH_RADIUS_NM


def one_radial(p, s, bearing, sampler, step=0.25):
    return float(reach.ring(p, s, sampler, [bearing], step, 400.0)[0])


def closed_form_nm(p, s, wind_along_kt, terrain_ft=0.0):
    """Ground distance to the arrival height over flat terrain, straight
    ahead (no turn), with a pure head- or tailwind.  ds/dh = (L/D / ft per
    nm) * (1 + w / TAS(h)), TAS(h) = Vg / sqrt(sigma), and sqrt(sigma) =
    (1 - k DA)^(p/2), so the integral of 1/TAS over the descent is closed."""
    k, pw = 1 / 145442.2, (1 / 0.190261 - 1) / 2.0    # fixgw.airdata isa_density_ratio
    h0, h1 = s.talt_ft, terrain_ft + p.arrival_ft
    c = s.dalt_ft - s.talt_ft                 # DA(h) = c + h

    def prim(h):
        return -(1.0 - k * (c + h)) ** (pw + 1.0) / (k * (pw + 1.0))

    inv_tas = (prim(h0) - prim(h1)) / p.vg_kt
    return p.glide_ratio / FT_PER_NM * ((h0 - h1) + wind_along_kt * inv_tas)


# --- step 3 and 4: the wind --------------------------------------------------
def test_still_air_radial_is_the_closed_form():
    p, s = perf(), state()
    assert one_radial(p, s, 0.0, flat()) == pytest.approx(closed_form_nm(p, s, 0.0), rel=1e-4)
    # 5,500 ft at 10:1 is 9.05 nm.
    assert closed_form_nm(p, s, 0.0) == pytest.approx(5500 * 10 / FT_PER_NM, rel=1e-9)


def test_a_headwind_radial_is_shorter_and_a_tailwind_one_longer_by_the_closed_form():
    # GLIDE3 DoD: wind from the north at 20 kt.  The north radial flies into
    # it, the south one with it; each flown along the present track, so no
    # turn.  Each is the closed-form ratio to still air, to 0.1 %.
    p = perf()
    still = closed_form_nm(p, state(), 0.0)
    head = one_radial(p, state(wind_from_true=0.0, wind_kt=20.0, track_true=0.0), 0.0, flat())
    tail = one_radial(p, state(wind_from_true=0.0, wind_kt=20.0, track_true=180.0), 180.0, flat())
    s = state()
    assert head < still < tail
    assert head / still == pytest.approx(closed_form_nm(p, s, -20.0) / still, rel=1e-3)
    assert tail / still == pytest.approx(closed_form_nm(p, s, +20.0) / still, rel=1e-3)
    # The brief's example, as a magnitude check: 113 kt true at 5,000 ft DA,
    # 20 kt of wind, so about 0.82 upwind and 1.18 downwind.
    assert 0.78 < head / still < 0.86 and 1.14 < tail / still < 1.22


def test_a_crosswind_as_fast_as_the_glide_is_no_reach_on_that_radial():
    p = perf(vg_kt=60.0)
    s = state(dalt_ft=0.0, wind_from_true=270.0, wind_kt=80.0, track_true=0.0)
    assert one_radial(p, s, 0.0, flat()) == 0.0
    # Downwind it still goes far.
    assert one_radial(p, state(dalt_ft=0.0, wind_from_true=270.0, wind_kt=80.0,
                               track_true=90.0), 90.0, flat()) > 9.0


def test_a_headwind_faster_than_the_glide_is_no_reach():
    p = perf(vg_kt=60.0)
    s = state(dalt_ft=0.0, wind_from_true=0.0, wind_kt=70.0)
    assert one_radial(p, s, 0.0, flat()) == 0.0


# --- step 5: the turn ---------------------------------------------------------
def test_the_turn_costs_height_by_its_duration_and_load_factor():
    p = perf()
    s = state(talt_ft=6500.0, dalt_ft=6500.0)
    loss = reach.turn_loss_ft(p, s, np.array([0.0, 90.0, 180.0, 270.0]))
    assert loss[0] == 0.0
    assert loss[1] == pytest.approx(loss[3])            # either way round
    assert loss[2] == pytest.approx(2 * loss[1])
    # 180 deg at 30 deg bank: TAS 115.9 kt, rate g tan(bank) / V, and the
    # sink rate V / (L/D) raised by (1 + n^2) / 2 = 7/6.
    tas = 105.0 / math.sqrt((1 - 6500 / 145442.2) ** (1 / 0.190261 - 1)) * 1852 / 3600
    t = math.pi / (9.80665 * math.tan(math.radians(30)) / tas)
    expect = tas / 10.0 * (1 + (1 / math.cos(math.radians(30))) ** 2) / 2 * t / 0.3048
    assert loss[2] == pytest.approx(expect, rel=1e-9)
    # And the ring is shorter behind the aircraft than ahead in still air.
    r = reach.ring(p, s, flat(), [0.0, 180.0], 0.25, 400.0)
    assert r[1] < r[0]
    assert r[0] - r[1] == pytest.approx(loss[2] * p.glide_ratio / FT_PER_NM, rel=0.02)


# --- step 6: terrain ends a radial --------------------------------------------
def ridge(from_nm, to_nm, height_ft, bearing_lo=-20.0, bearing_hi=20.0):
    """A ridge across the north radial, from_nm to to_nm out, height_ft high;
    flat ground at 0 elsewhere."""
    def sampler(lats, lons):
        d = distance_from_start(lats, lons)
        b = np.array([[geo.bearing_deg(*START, la, lo) if dd > 1e-9 else 0.0
                       for la, lo, dd in zip(rl, ro, rd)]
                      for rl, ro, rd in zip(np.atleast_2d(lats), np.atleast_2d(lons),
                                            np.atleast_2d(d))]).reshape(np.shape(lats))
        rel = (b + 180.0) % 360.0 - 180.0
        on = (d >= from_nm) & (d <= to_nm) & (rel >= bearing_lo) & (rel <= bearing_hi)
        return np.where(on, height_ft, 0.0)
    return sampler


def test_a_ridge_ends_the_radial_at_the_ridge():
    # GLIDE3 DoD.  Without it the north radial reaches 9 nm; a 4,000 ft
    # ridge from 4.1 to 4.6 nm stops it at the ridge's face: inside the
    # 0.25 nm step that holds the face (the march's resolution), between the
    # last clear sample at 4.0 and the first on the ridge at 4.25.  The ground
    # beyond the ridge does not count.  The south radial is untouched.
    p, s = perf(), state()
    clear = one_radial(p, s, 0.0, flat())
    assert clear > 9.0
    r = reach.ring(p, s, ridge(4.1, 4.6, 4000.0), [0.0, 180.0], 0.25, 400.0)
    assert 4.0 <= r[0] <= 4.25
    assert r[1] == pytest.approx(one_radial(p, s, 180.0, flat()))


def test_the_radial_ends_where_the_margin_reaches_the_arrival_height():
    # Rising ground: terrain at 0 until 2 nm, then climbing 400 ft per nm.
    # The end is where h(s) - T(s) = arrival, found in closed form here as
    # the root of the straight-line path against the ramp.
    p, s = perf(), state(dalt_ft=0.0, talt_ft=6500.0)
    slope = 400.0

    def ramp(lats, lons):
        d = distance_from_start(lats, lons)
        return np.maximum(d - 2.0, 0.0) * slope

    r = one_radial(p, s, 0.0, ramp, step=0.05)
    # The path loses about FT_PER_NM / (L/D * GS / TAS) per nm; solve by
    # bisection on a fine profile from the same profile function.
    d = np.linspace(0, 20, 40001)[None, :]
    h = reach.profile(p, s, [0.0], d)[0]
    m = h - np.maximum(d[0] - 2.0, 0.0) * slope
    want = d[0][np.argmax(m <= p.arrival_ft)]
    assert r == pytest.approx(want, abs=0.01)


def test_already_below_the_arrival_height_is_zero_reach():
    p, s = perf(), state(talt_ft=900.0)
    assert np.all(reach.ring(p, s, flat(), np.arange(36) * 10.0, 0.25, 400.0) == 0.0)


def test_unknown_terrain_before_the_end_is_no_ring():
    p, s = perf(), state()

    def hole(lats, lons):
        d = distance_from_start(lats, lons)
        return np.where((d > 3.0) & (d < 3.5), np.nan, 0.0)

    with pytest.raises(reach.NoTerrain):
        reach.ring(p, s, hole, np.arange(36) * 10.0, 0.25, 400.0)

    # Unknown ground beyond every radial's end is not needed.
    def far_hole(lats, lons):
        d = distance_from_start(lats, lons)
        return np.where(d > 15.0, np.nan, 0.0)

    r = reach.ring(p, s, far_hole, np.arange(36) * 10.0, 0.25, 400.0)
    assert np.all(r > 5.0)


# --- step 7: airports ----------------------------------------------------------
def airport(ident, brg, dist_nm, elev_ft=0.0, runway_ft=3000):
    lat, lon = geo.destination_point(*START, brg, dist_nm)
    return {"point": Point(lat, lon, ident), "elev_ft": elev_ft, "runway_ft": runway_ft}


def test_an_airport_behind_a_ridge_is_not_listed_though_its_arrival_height_would_pass():
    # GLIDE3 DoD.  12:1 from 6,500 ft: an airport 8 nm north arrives about
    # 2,450 ft above its field, well over the 1,000 ft set.  A 4,000 ft
    # ridge at 4.1 nm, where the path is near 4,420 ft, stands within the
    # arrival height of it, so the airport is out.  Its twin to the south,
    # with no ridge, is in.
    p = perf(glide_ratio=12.0)
    north, south = airport("NRTH", 0.0, 8.0), airport("SOTH", 180.0, 8.0)
    s_turnless = state(dalt_ft=0.0, track_true=0.0)
    clear = reach.airports(p, s_turnless, flat(), [north], 0.25)
    assert [a["point"].id for a in clear] == ["NRTH"] and clear[0]["arrive_ft"] > 2000.0
    listed = reach.airports(p, s_turnless, ridge(4.1, 4.6, 4000.0), [north, south], 0.25)
    assert [a["point"].id for a in listed] == ["SOTH"]


def test_airports_are_nearest_first_with_their_arrival_height_above_the_field():
    p, s = perf(glide_ratio=12.0), state(dalt_ft=0.0)
    a = [airport("FAR", 90.0, 7.0, elev_ft=500.0), airport("NEAR", 270.0, 3.0, elev_ft=200.0),
         airport("HIGH", 0.0, 2.0, elev_ft=5500.0), airport("OUT", 180.0, 40.0)]
    listed = reach.airports(p, s, flat(), a, 0.25)
    assert [x["point"].id for x in listed] == ["NEAR", "FAR"]
    near = listed[0]
    assert near["dist_nm"] == pytest.approx(3.0, abs=1e-6)
    assert near["brg_true"] == pytest.approx(270.0, abs=0.01)
    # Its arrival height is the profile's height at the field less the field.
    h = reach.profile(p, s, [270.0], np.array([[0.0, 1.0, 2.0, 3.0]]))[0, -1]
    assert near["arrive_ft"] == pytest.approx(h - 200.0, abs=1.0)


def test_unknown_terrain_on_an_airport_path_is_no_terrain():
    p, s = perf(), state()

    def hole(lats, lons):
        d = distance_from_start(lats, lons)
        return np.where((d > 1.0) & (d < 1.5), np.nan, 0.0)

    with pytest.raises(reach.NoTerrain):
        reach.airports(p, s, hole, [airport("A", 0.0, 3.0)], 0.25)


def test_unknown_terrain_past_a_ridge_that_already_rules_an_airport_out_is_not_no_terrain():
    # Architecture's case on fix-gateway#632.  Still air, 8,000 ft: an
    # 8,000 ft ridge from 2.4 to 3.4 nm east, and terrain unknown beyond 5 nm
    # east.  The ring ends at the ridge, so its unknown ground is not needed,
    # and an airport 8 nm east is ruled out by the ridge before the path
    # reaches the unknown ground: out of reach, not blind, so the ring
    # stands.  The same unknown ground before any ridge is still NO TERRAIN.
    p, s = perf(), state(talt_ft=8000.0, dalt_ft=0.0, track_true=90.0)
    ridge_e = ridge(2.4, 3.4, 8000.0, bearing_lo=80.0, bearing_hi=100.0)

    def blind_east(lats, lons):
        t = ridge_e(lats, lons)
        d = distance_from_start(lats, lons)
        east = (np.asarray(lons) - START[1]) > 0.05
        return np.where((d > 5.0) & east, np.nan, t)

    r = reach.ring(p, s, blind_east, [90.0, 270.0], 0.25, 400.0)
    assert 2.25 <= r[0] <= 2.5 and r[1] > 10.0        # the step holding the face
    assert reach.airports(p, s, blind_east, [airport("EAST", 90.0, 8.0)], 0.25) == []
    west = airport("WEST", 270.0, 4.0)
    assert [a["point"].id for a in reach.airports(p, s, blind_east, [west], 0.25)] == ["WEST"]

    def blind_no_ridge(lats, lons):
        d = distance_from_start(lats, lons)
        east = (np.asarray(lons) - START[1]) > 0.05
        return np.where((d > 5.0) & east, np.nan, 0.0)

    with pytest.raises(reach.NoTerrain):
        reach.airports(p, s, blind_no_ridge, [airport("EAST", 90.0, 8.0)], 0.25)
