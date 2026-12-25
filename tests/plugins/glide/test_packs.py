# GLIDE3 (AER-8478, fix-gateway#614): the glide plugin's pack readers,
# pyEfis docs/glide_guidance.md section 1.2 and section 5's open-water case.
# Neither reader raises on construction or on a query; a reader that cannot
# answer says so.
import hashlib
import json

import numpy as np
import pytest

from fixgw.plugins.glide import packs
from tests.plugins.glide.helpers import FIXTURES, airport_pack, ocean_record, tile


# --- airports ----------------------------------------------------------------
def test_a_missing_pack_is_not_ready_and_construction_never_raises(tmp_path):
    r = packs.AirportReader(str(tmp_path / "nowhere" / "airports.sqlite"))
    assert not r.ready
    assert r.refresh() is True
    assert not r.ready and "no airport pack" in r.why
    assert r.within(34.4, -119.8, 50.0) == []


def test_an_airports_only_pack_is_not_ready(tmp_path):
    # GLIDE3 DoD: the runways table is read too, so a pack without it is not
    # queryable, and the reader says so instead of raising on each query.
    p = airport_pack(tmp_path / "airports.sqlite", sql=(
        "CREATE TABLE airports (site_no TEXT, icao TEXT, lat REAL, lon REAL, elev_ft REAL);"
        "INSERT INTO airports VALUES ('1', 'SBA', 34.4, -119.8, 13.0);"))
    r = packs.AirportReader(str(p))
    r.refresh()
    assert not r.ready
    assert "runways" in r.why


def test_a_pack_of_another_kind_is_not_ready(tmp_path):
    sql = (FIXTURES / "airports_nasr.sql").read_text().replace(
        "('kind', 'navdata')", "('kind', 'airports')")
    r = packs.AirportReader(str(airport_pack(tmp_path / "airports.sqlite", sql=sql)))
    r.refresh()
    assert not r.ready and "kind" in r.why


def test_a_file_that_is_not_sqlite_is_not_ready(tmp_path):
    p = tmp_path / "airports.sqlite"
    p.write_bytes(b"not a database at all" * 100)
    r = packs.AirportReader(str(p))
    r.refresh()
    assert not r.ready


def test_a_new_pack_is_read_when_the_updater_installs_it(tmp_path):
    p = tmp_path / "airports.sqlite"
    r = packs.AirportReader(str(p))
    r.refresh()
    assert not r.ready
    airport_pack(p)
    assert r.refresh() is True and r.ready
    assert r.refresh() is False             # unchanged: not reloaded


def golden():
    return json.loads((FIXTURES / "golden.json").read_text())


@pytest.mark.parametrize("name", ["airports_nasr.sql", "airports_legacy.sql"])
def test_the_airport_reader_lists_what_pyefis_nearest_lists(tmp_path, name):
    # GLIDE3 DoD, the golden-file conformance test (brief section 1.2,
    # Architecture item 5).  golden.json is pyEfis WaypointIndex.nearest()'s
    # answer on the same fixture pack (types airport, heliports excluded);
    # pyEfis asserts it from its side in tests/flightplan/test_glide_golden.py.
    r = packs.AirportReader(str(airport_pack(tmp_path / "airports.sqlite", name)))
    r.refresh()
    assert r.ready, r.why
    got = sorted(({"ident": a["point"].id, "lat": a["point"].lat, "lon": a["point"].lon,
                   "elev_ft": a["elev_ft"], "runway_ft": a["runway_ft"]} for a in r.rows),
                 key=lambda a: (a["ident"], a["lat"]))
    assert got == golden()[name]


# The fixtures and the golden file are one artifact in two repos.  Their
# hash is pinned here and in pyEfis's twin, so a change on one side fails
# that side's test until both carry the same files.
FIXTURE_SHA256 = "55256ef16ce58f523fa50e2ab3c99f2661e3f69583b4e4889b1819c9542775f2"


def test_the_shared_fixtures_are_the_ones_pinned():
    h = hashlib.sha256()
    for name in ("airports_nasr.sql", "airports_legacy.sql", "golden.json"):
        h.update((FIXTURES / name).read_bytes())
    assert h.hexdigest() == FIXTURE_SHA256


def test_within_finds_airports_by_great_circle_across_the_antimeridian(tmp_path):
    p = airport_pack(tmp_path / "airports.sqlite", sql=(
        "CREATE TABLE airports (site_no TEXT, icao TEXT, lat REAL, lon REAL, elev_ft REAL);"
        "CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft INTEGER);"
        "INSERT INTO airports VALUES ('1', 'ATU', 52.83, 179.95, 100.0);"
        "INSERT INTO airports VALUES ('2', 'FAR', 52.83, 170.00, 100.0);"
        "INSERT INTO airports VALUES ('3', 'NOE', 52.83, -179.95, NULL);"))
    r = packs.AirportReader(str(p))
    r.refresh()
    near = r.within(52.83, -179.99, 10.0)
    assert [a["point"].id for a in near] == ["KATU"]   # NOE has no elevation


# --- terrain ------------------------------------------------------------------
def test_a_tile_is_sampled_bilinearly_in_feet_as_the_svs_samples(tmp_path):
    a = np.zeros((11, 11), dtype=int)
    a[0, 0], a[0, 1], a[1, 0], a[1, 1] = 100, 200, 300, 400    # NW corner cell
    tile(tmp_path, "N44W122", a)
    t = packs.TerrainSampler(str(tmp_path))
    t.refresh()
    # The cell's posts: row 0 is 45N, col 0 is 122W; 10 cells a degree.  A
    # point on 45N itself is the N45 tile's (its south edge), as for the SVS.
    lats = np.array([44.9, 44.9, 44.95, 44.95, 44.99])
    lons = np.array([-122.0, -121.9, -121.95, -121.9, -121.99])
    got = t(lats, lons)
    assert got == pytest.approx(np.array([300, 400, 250, 300, 130]) / 0.3048)
    assert np.isnan(t(np.array([45.0]), np.array([-121.5]))[0])


def test_a_tile_is_mapped_read_only_big_endian_and_never_decoded(tmp_path):
    tile(tmp_path, "N44W122", 1000)
    t = packs.TerrainSampler(str(tmp_path))
    t.refresh()
    t(np.array([44.5]), np.array([-121.5]))
    m = t.tiles["N44W122"]
    assert isinstance(m, np.memmap)
    assert m.dtype == np.dtype(">i2") and m.mode == "r"
    with pytest.raises((ValueError, TypeError)):
        m[0, 0] = 5


def test_an_ocean_tile_is_height_zero_and_a_tile_outside_the_region_is_unknown(tmp_path):
    # GLIDE3 DoD (brief section 5, open water; GLIDE-OCEAN's record).  The
    # tree has N44W122; N44W125 is absent and listed as ocean for an
    # installed region; N44W123 is absent and listed nowhere.
    tile(tmp_path, "N44W122", 500)
    ocean_record(tmp_path, {"us-west": ["N44/N44W125.hgt"]})
    t = packs.TerrainSampler(str(tmp_path))
    t.refresh()
    got = t(np.array([44.5, 44.5, 44.5]), np.array([-121.5, -124.5, -122.5]))
    assert got[0] == pytest.approx(500 / 0.3048)
    assert got[1] == 0.0
    assert np.isnan(got[2])


def test_no_ocean_record_claims_no_ocean(tmp_path):
    t = packs.TerrainSampler(str(tmp_path))
    t.refresh()
    assert np.isnan(t(np.array([44.5]), np.array([-124.5]))[0])
    (tmp_path / ".region_ocean.json").write_text("{not json")
    t.refresh()
    assert np.isnan(t(np.array([44.5]), np.array([-124.5]))[0])


def test_a_void_post_or_a_tile_that_is_not_square_is_unknown(tmp_path):
    a = np.full((11, 11), 100)
    a[5, 5] = packs.VOID
    tile(tmp_path, "N44W122", a)
    (tmp_path / "N44" / "N44W121.hgt").write_bytes(b"\x00" * 30)
    t = packs.TerrainSampler(str(tmp_path))
    t.refresh()
    got = t(np.array([44.5, 44.1, 44.5]), np.array([-121.5, -121.9, -120.5]))
    assert np.isnan(got[0]) and got[1] == pytest.approx(100 / 0.3048) and np.isnan(got[2])


def test_a_new_tree_drops_every_mapped_tile(tmp_path):
    # The updater swaps terrain/tiles for a new tree by flipping a link.
    old, new = tmp_path / ".tiles.a", tmp_path / ".tiles.b"
    tile(old, "N44W122", 100)
    tile(new, "N44W122", 900)
    link = tmp_path / "tiles"
    link.symlink_to(old.name)
    t = packs.TerrainSampler(str(link))
    t.refresh()
    assert t(np.array([44.5]), np.array([-121.5]))[0] == pytest.approx(100 / 0.3048)
    link.unlink()
    link.symlink_to(new.name)
    t.refresh()
    assert t(np.array([44.5]), np.array([-121.5]))[0] == pytest.approx(900 / 0.3048)


def test_the_default_paths_come_from_the_data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(packs, "pack_path", lambda rel, override=None: str(tmp_path / rel))
    airport_pack(tmp_path / "navdata" / "current" / "airports.sqlite")
    tile(tmp_path / "terrain" / "tiles", "N44W122", 100)
    r, t = packs.AirportReader(), packs.TerrainSampler()
    r.refresh()
    t.refresh()
    assert r.ready
    assert t(np.array([44.5]), np.array([-121.5]))[0] == pytest.approx(100 / 0.3048)
