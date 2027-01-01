"""readsb v2 -> TFC block fields (TFCNET2, AER-8760): the mapper against
synthetic readsb responses, doc/internet_traffic_spike.md section 4.

data/readsb_synthetic.json is built by data/make_fixture.py: made-up
aircraft in the shape adsb.fi's v3 point query returns, one per mapper case
(data/README.md).  No responses traffic is in it.
"""

import json
import os

import pytest

from fixgw import geo
from fixgw.plugins.tfcnet import readsb

DATA = os.path.join(os.path.dirname(__file__), "data", "readsb_synthetic.json")


@pytest.fixture(scope="module")
def responses():
    with open(DATA) as f:
        return json.load(f)


def aircraft(responses, area, hexid):
    (a,) = [a for a in responses[area]["ac"] if a["hex"] == hexid]
    return a


def target(responses, area, hexid):
    t = readsb.parse_aircraft(aircraft(responses, area, hexid))
    assert t is not None
    t.pos_time = 100.0
    return t


def test_the_response_gives_the_server_time_in_seconds_and_its_aircraft(responses):
    now, acs = readsb.parse_response(responses["atl"])
    assert now == 1798041278.0
    assert [a["hex"] for a in acs] == [a["hex"] for a in responses["atl"]["ac"]]
    # the older v3 name for the list, and an empty answer
    assert readsb.parse_response({"now": 1.0, "aircraft": [{"hex": "a"}]})[1] == [{"hex": "a"}]
    assert readsb.parse_response({"now": 1.0})[1] == []
    for bad in ([], {"ac": []}, {"now": "x", "ac": []}, {"now": 1, "ac": {}}):
        with pytest.raises(ValueError):
            readsb.parse_response(bad)


def test_an_airborne_adsb_target_maps_field_for_field(responses):
    a = aircraft(responses, "atl", "f00001")
    r = target(responses, "atl", "f00001").report(100.0)
    assert (r.atype, r.address) == (0, 0xF00001)
    assert (r.lat, r.lon, r.pos_bad) == (a["lat"], a["lon"], False)
    assert (r.alt, r.alt_bad, r.airborne) == (4650.0, False, True)
    assert (r.gs, r.gs_bad) == (173.4, False)
    # no baro_rate: the geometric rate stands in, it is a rate
    assert "baro_rate" not in a and (r.vs, r.vs_bad) == (-832.0, False)
    assert (r.trk, r.ttype, r.trk_bad) == (106.76, 1, False)
    assert (r.nic, r.nacp, r.cat) == (8, 10, 3)
    assert r.callsign == "TEST01" and r.emergency == 0 and r.alert == 0
    assert not r.extrapolated


def test_dir_is_never_the_track(responses):
    # readsb's dir is the bearing from the query point: here nearly the
    # reciprocal of the track.
    a = aircraft(responses, "atl", "f00001")
    assert abs(a["dir"] - a["track"]) > 150
    assert target(responses, "atl", "f00001").report(100.0).trk == a["track"]
    # A ground target with dir and nothing else has no track at all.
    a = aircraft(responses, "atl", "f00002")
    assert "dir" in a and not {"track", "true_heading", "mag_heading"} & set(a)
    r = target(responses, "atl", "f00002").report(100.0)
    assert (r.trk_bad, r.ttype) == (True, 0)


def test_a_ground_target_has_no_altitude_and_is_not_airborne(responses):
    a = aircraft(responses, "atl", "f00002")
    assert a["alt_baro"] == "ground" and "alt_geom" not in a
    r = target(responses, "atl", "f00002").report(100.0)
    assert (r.alt_bad, r.airborne) == (True, False)
    assert (r.vs_bad, r.gs, r.gs_bad) == (True, 0.5, False)
    # no nac_p in the record: 0, the degraded symbol
    assert "nac_p" not in a and (r.nic, r.nacp) == (8, 0)


def test_a_ground_target_with_no_speed_dashes_it(responses):
    a = aircraft(responses, "lhr", "f00004")
    assert a["alt_baro"] == "ground" and "gs" not in a
    r = target(responses, "lhr", "f00004").report(103.0)
    assert (r.gs_bad, r.trk_bad, r.alt_bad, r.airborne) == (True, True, True, False)
    # nothing to project along: held where reported, not extrapolated
    assert (r.lat, r.lon, r.extrapolated) == (a["lat"], a["lon"], False)


def test_geometric_altitude_is_never_substituted(responses):
    a = dict(aircraft(responses, "atl", "f00001"))
    assert "alt_geom" in a
    del a["alt_baro"]
    r = readsb.parse_aircraft(a)
    r.pos_time = 0.0
    assert r.report(0.0).alt_bad


def test_mlat_is_an_icao_address_with_no_integrity(responses):
    for area, hexid in (("fra", "f00007"), ("lhr", "f00005")):
        a = aircraft(responses, area, hexid)
        assert a["type"] == "mlat"
        r = target(responses, area, hexid).report(100.0)
        assert r.atype == 0 and r.address == int(hexid, 16)
        assert (r.nic, r.nacp) == (0, 0)  # the degraded (open) symbol
    # track wins over both headings when it is there
    a = aircraft(responses, "lhr", "f00005")
    assert {"true_heading", "mag_heading"} <= set(a)
    r = target(responses, "lhr", "f00005").report(100.0)
    assert (r.trk, r.ttype) == (a["track"], 1)


def test_a_tilde_hex_is_never_typed_icao(responses):
    cases = {
        ("den", "~f00101"): ("tisb_trackfile", 3),
        ("phx", "~f00103"): ("tisb_other", 3),
        ("nyc", "~f00102"): ("adsb_other", 1),
    }
    for (area, hexid), (kind, atype) in cases.items():
        a = aircraft(responses, area, hexid)
        assert a["type"] == kind
        r = target(responses, area, hexid).report(100.0)
        assert (r.atype, r.address) == (atype, int(hexid[1:], 16))
    # readsb's type could say ICAO on a ~ address; the ~ wins
    a = dict(aircraft(responses, "den", "~f00101"), type="adsb_icao")
    assert readsb.parse_aircraft(a).atype == 1
    a["type"] = "tisb_icao"
    assert readsb.parse_aircraft(a).atype == 3


def test_tisb_and_adsr_icao_types(responses):
    r = target(responses, "nyc", "f00008").report(100.0)
    assert (r.atype, r.alt, r.alt_bad) == (2, -100.0, False)
    r = target(responses, "atl", "f00003").report(100.0)
    assert r.atype == 0 and r.cat == 17  # C1, a surface emergency vehicle
    assert "emergency" not in aircraft(responses, "atl", "f00003") and r.emergency == 0
    assert target(responses, "lhr", "f00006").report(100.0).atype == 0  # adsb_icao_nt


def test_with_no_track_the_true_heading_is_used_and_typed_so(responses):
    a = aircraft(responses, "ord", "f00009")
    assert "track" not in a and a["true_heading"] == 90.0
    r = target(responses, "ord", "f00009").report(105.0)
    assert (r.trk, r.ttype, r.trk_bad) == (90.0, 3, False)
    # A heading is not the path over the ground: no projection along it.
    assert (r.lat, r.lon, r.extrapolated) == (a["lat"], a["lon"], False)
    # and a magnetic heading alone is type 2
    b = dict(a)
    del b["true_heading"]
    b["mag_heading"] = 85.5
    assert (readsb.parse_aircraft(b).trk, readsb.parse_aircraft(b).ttype) == (85.5, 2)


def test_what_cannot_be_slotted_is_refused():
    base = {"hex": "a12345", "lat": 35.0, "lon": -83.0, "seen_pos": 0.5}
    assert readsb.parse_aircraft(base) is not None
    for change in (
        {"lat": None},
        {"lon": "x"},
        {"seen_pos": None},
        {"seen_pos": -1},
        {"lat": 91.0},
        {"hex": "zz"},
        {"hex": "1000000"},
        {"hex": None},
    ):
        a = dict(base, **change)
        a = {k: v for k, v in a.items() if v is not None}
        assert readsb.parse_aircraft(a) is None, change


def test_a_value_outside_the_block_range_is_bad_not_clamped():
    base = {"hex": "a12345", "lat": 35.0, "lon": -83.0, "seen_pos": 0.5}
    t = readsb.parse_aircraft(dict(base, alt_baro=200000, gs=5000, baro_rate=40000))
    assert (t.alt, t.gs, t.vs) == (None, None, None)
    t = readsb.parse_aircraft(dict(base, alt_baro=True, gs=float("nan")))
    assert (t.alt, t.gs) == (None, None)


def test_category_and_emergency_tables():
    assert [readsb.category(c) for c in ("A0", "A1", "A7", "B1", "B7", "C1", "C7")] == [
        0, 1, 7, 9, 15, 17, 23]
    for c in ("B0", "C0", "D1", "A8", "A", None, 3):
        assert readsb.category(c) == 0
    base = {"hex": "a12345", "lat": 35.0, "lon": -83.0, "seen_pos": 0.5}
    assert readsb.parse_aircraft(dict(base, emergency="unlawful")).emergency == 5
    assert readsb.parse_aircraft(dict(base, emergency="new-kind")).emergency == 0


def test_dead_reckoning_projects_along_the_track_and_marks_it(responses):
    a = aircraft(responses, "atl", "f00001")
    t = target(responses, "atl", "f00001")
    r = t.report(100.0 + 0.5)  # half a second: projected, not yet marked
    assert not r.extrapolated
    r = t.report(100.0 + 5.0)
    assert r.extrapolated
    moved = geo.distance_nm(a["lat"], a["lon"], r.lat, r.lon)
    assert moved == pytest.approx(173.4 * 5.0 / 3600.0, rel=1e-6)
    assert geo.bearing_deg(a["lat"], a["lon"], r.lat, r.lon) == pytest.approx(106.76, abs=0.01)
    # never projected backwards
    assert t.report(99.0).lat == a["lat"]
