# TERR3 (AER-9633, fix-gateway#884): the pack readers glide and the terrain
# alert engine share (fixgw.pack_readers).  glide's own tests
# (tests/plugins/glide) hold the airport reader and the bilinear sample; these
# hold what TERR3 added: the cell maximum, the swept area and the runway ends.
import importlib.util
import math
import os
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from fixgw import pack_readers
from fixgw.plugins.glide import packs
from tests.plugins.glide.helpers import airport_pack, ocean_record, tile

ROOT = Path(__file__).resolve().parents[1]
FLTA = ROOT / "doc" / "evidence" / "aer-9545-taws2" / "flta.py"


def flta():
    """The TAWS2 spike's prototype, as merged with its record."""
    spec = importlib.util.spec_from_file_location("taws2_flta", FLTA)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_glide_reads_the_shared_module_itself():
    assert packs is pack_readers
    assert packs.TerrainSampler is pack_readers.TerrainSampler


# --- terrain: the cell maximum ---------------------------------------------------
def test_the_cell_maximum_matches_the_spikes_post_max_sampler(tmp_path):
    # TERR3 DoD: on a fixture tile of random heights with a void in it, beside
    # an ocean tile and an unknown one, the shared reader answers what flta.py's
    # PostMaxSampler answered for every line of the spike's record.
    rng = np.random.default_rng(884)
    a = rng.integers(-50, 3000, size=(121, 121))
    a[60, 60] = pack_readers.VOID
    tile(tmp_path, "N44W122", a)
    ocean_record(tmp_path, {"us-west": ["N44/N44W123.hgt"]})
    t = pack_readers.TerrainSampler(str(tmp_path))
    t.refresh()
    lats = np.concatenate([rng.uniform(44.0, 45.0, 4000), [44.5, 44.505, 45.0 - 1e-9, 44.0],
                           rng.uniform(44.0, 45.0, 50), rng.uniform(44.0, 45.0, 50)])
    lons = np.concatenate([rng.uniform(-122.0, -121.0, 4000), [-121.5, -121.495, -121.0 - 1e-9, -122.0],
                           rng.uniform(-123.0, -122.0, 50), rng.uniform(-124.0, -123.0, 50)])
    got = t.cell_max(lats, lons)
    want = flta().PostMaxSampler(t)(lats, lons)
    np.testing.assert_array_equal(got, want)
    assert np.isnan(got[4000]) and np.isnan(got[4001])       # the void's four cells
    assert (got[-100:-50] == 0.0).all()                       # the listed ocean tile
    assert np.isnan(got[-50:]).all()                          # a tile listed nowhere
    known = ~np.isnan(got)
    assert (got[known] >= t(lats, lons)[known] - 1e-9).all()  # never under the bilinear


def test_the_cell_maximum_is_the_highest_of_the_four_posts(tmp_path):
    a = np.zeros((11, 11), dtype=int)
    a[0, 0], a[0, 1], a[1, 0], a[1, 1] = 100, 200, 300, 400    # NW corner cell
    a[2, 0] = 250
    tile(tmp_path, "N44W122", a)
    t = pack_readers.TerrainSampler(str(tmp_path))
    t.refresh()
    got = t.cell_max(np.array([44.99, 44.91, 44.75]), np.array([-121.99, -121.91, -121.95]))
    assert got[:2] == pytest.approx(np.array([400, 400]) / 0.3048)
    assert got[2] == pytest.approx(250 / 0.3048)              # two cells down: posts 250, 0, 0, 0
    assert t(np.array([44.99]), np.array([-121.99]))[0] < got[0]


# --- terrain: the swept area -------------------------------------------------------
def peak_tile(tmp_path, n=601):
    """A flat 100 m tile of n posts with one 900 m post, and the sampler."""
    a = np.full((n, n), 100)
    a[300, 330] = 900                  # 44.5 N, 121.45 W
    tile(tmp_path, "N44W122", a)
    t = pack_readers.TerrainSampler(str(tmp_path))
    t.refresh()
    return t


def test_a_peak_beside_the_track_is_found_inside_the_half_width_only(tmp_path):
    t = peak_tile(tmp_path)
    # Northbound along 121.46 W, through 44.5 N: the peak is 0.01 deg of
    # longitude east, 0.01 * 60 * cos(44.5) = 0.43 nm right of track.
    lats = np.linspace(44.45, 44.55, 41)
    lons = np.full(lats.shape, -121.46)
    off = (-121.45 - lons[0]) * 60 * math.cos(math.radians(44.5))
    wide = t.swept_max(lats, lons, 0.0, off + 0.1)
    narrow = t.swept_max(lats, lons, 0.0, off - 0.1)
    assert wide.max() == pytest.approx(900 / 0.3048)
    assert narrow.max() == pytest.approx(100 / 0.3048)
    # The peak is abeam one path point (and its neighbours in the cell), not
    # the whole path.
    hit = np.flatnonzero(wide > 200 / 0.3048)
    assert 0 < len(hit) < 5 and abs(lats[hit].mean() - 44.5) < 0.005
    # Southbound, the peak is left of track: the sweep is both sides.
    assert t.swept_max(lats[::-1], lons, 180.0, off + 0.1).max() == pytest.approx(900 / 0.3048)


def test_the_half_width_is_per_point(tmp_path):
    t = peak_tile(tmp_path)
    lats = np.full(3, 44.5)
    lons = np.full(3, -121.46)
    off = 0.01 * 60 * math.cos(math.radians(44.5))
    got = t.swept_max(lats, lons, 0.0, np.array([0.0, off - 0.1, off + 0.05]))
    assert got == pytest.approx(np.array([100, 100, 900]) / 0.3048)


def test_a_sweep_of_no_width_is_the_cell_maximum(tmp_path):
    t = peak_tile(tmp_path)
    rng = np.random.default_rng(3)
    lats, lons = rng.uniform(44.4, 44.6, 200), rng.uniform(-121.6, -121.4, 200)
    np.testing.assert_array_equal(t.swept_max(lats, lons, rng.uniform(0, 360, 200), 0.0),
                                  t.cell_max(lats, lons))


def test_any_unknown_sample_in_the_sweep_makes_the_point_unknown(tmp_path):
    # N44W122 is installed, N44W121 (east of 121 W) is not, nor listed as
    # ocean: a point 0.3 nm west of the edge is known with a narrow sweep and
    # unknown once the sweep reaches past the edge.
    tile(tmp_path, "N44W122", 100)
    t = pack_readers.TerrainSampler(str(tmp_path))
    t.refresh()
    lon = -121.0 - 0.3 / (60 * math.cos(math.radians(44.5)))
    narrow = t.swept_max([44.5], [lon], 0.0, 0.2)
    wide = t.swept_max([44.5], [lon], 0.0, 0.4)
    assert narrow[0] == pytest.approx(100 / 0.3048)
    assert np.isnan(wide[0])


def test_a_sweep_across_the_antimeridian_reads_the_tile_beyond(tmp_path):
    tile(tmp_path, "N52E179", 100)
    tile(tmp_path, "N52W180", 400)
    t = pack_readers.TerrainSampler(str(tmp_path))
    t.refresh()
    got = t.swept_max([52.5], [179.99], 0.0, 1.0)
    assert got[0] == pytest.approx(400 / 0.3048)


# --- runway ends -------------------------------------------------------------------
PACK = """
CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO pack_meta VALUES ('kind', 'navdata');
CREATE TABLE airports (site_no TEXT PRIMARY KEY, icao TEXT NOT NULL, lat REAL, lon REAL,
    elev_ft REAL{site_type_col});
CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft REAL, surface TEXT);
CREATE TABLE runway_ends (site_no TEXT, rwy_id TEXT, end_id TEXT, true_alignment_deg REAL,
    lat REAL, lon REAL, elev_ft REAL);
-- KAAA: one runway, 08/26, and three helipads beside it, ids as NASR
-- writes them (H1, HA, H-B).
INSERT INTO airports VALUES ('1', 'AAA', 40.0, -105.0, 5000.0{a});
INSERT INTO runways VALUES ('1', '08/26', 5000, 'ASPH'), ('1', 'H1', 60, 'CONC'),
    ('1', 'HA', 100, 'CONC'), ('1', 'H-B', 100, 'ASPH');
INSERT INTO runway_ends VALUES ('1', '08/26', '08', 80.0, 39.9990, -105.0150, 5000.0),
    ('1', '08/26', '26', 260.0, 40.0010, -104.9850, 5021.0),
    ('1', 'H1', 'H1', NULL, 40.0030, -105.0000, 5003.0),
    ('1', 'HA', 'HA', NULL, 40.0030, -105.0020, 5003.0),
    ('1', 'H-B', 'H-B', NULL, 40.0030, -104.9980, 5003.0);
-- A water lane and a roof-top pad with runway-shaped ids.
INSERT INTO airports VALUES ('2', 'W01', 40.05, -105.0, 4990.0{c});
INSERT INTO runways VALUES ('2', '09W/27W', 4000, 'WATER');
INSERT INTO runway_ends VALUES ('2', '09W/27W', '09W', 90.0, 40.05, -105.01, 4990.0),
    ('2', '09W/27W', '27W', 270.0, 40.05, -104.99, 4990.0);
INSERT INTO airports VALUES ('3', 'R01', 40.0, -105.02, 5100.0{h});
INSERT INTO runways VALUES ('3', '18/36', 60, 'ROOF-TOP');
INSERT INTO runway_ends VALUES ('3', '18/36', '18', 180.0, 40.0005, -105.02, 5100.0);
-- A heliport and an ultralight park with turf strips, and a gliderport.
INSERT INTO airports VALUES ('4', 'HP1', 40.0, -105.03, 5000.0{h});
INSERT INTO runways VALUES ('4', '17/35', 300, 'TURF');
INSERT INTO runway_ends VALUES ('4', '17/35', '17', 170.0, 40.001, -105.03, 5000.0),
    ('4', '17/35', '35', 350.0, 39.999, -105.03, 5000.0);
INSERT INTO airports VALUES ('5', 'UL1', 40.1, -105.0, 5000.0{u});
INSERT INTO runways VALUES ('5', '18/36', 1200, 'TURF');
INSERT INTO runway_ends VALUES ('5', '18/36', '18', 180.0, 40.102, -105.0, 5000.0),
    ('5', '18/36', '36', 0.0, 40.098, -105.0, 4990.0);
INSERT INTO airports VALUES ('6', 'GL1', 40.2, -105.0, 5000.0{g});
INSERT INTO runways VALUES ('6', '04/22', 3000, 'TURF');
INSERT INTO runway_ends VALUES ('6', '04/22', '04', 40.0, 40.195, -105.005, 4980.0),
    ('6', '04/22', '22', 220.0, 40.205, -104.995, NULL);
-- An end with no elevation is left out.
INSERT INTO runway_ends VALUES ('6', '04/22', '22X', 220.0, 40.205, -104.995, NULL);
"""


def runway_pack(tmp_path, site_types):
    if site_types:
        cols = {"site_type_col": ", site_type TEXT", "a": ", 'A'", "c": ", 'C'", "h": ", 'H'",
                "u": ", 'U'", "g": ", 'G'"}
    else:
        cols = {k: "" for k in ("site_type_col", "a", "c", "h", "u", "g")}
    return airport_pack(tmp_path / "airports.sqlite", sql=PACK.format(**cols))


@pytest.mark.parametrize("site_types", [False, True])
def test_a_helipad_beside_the_track_is_not_returned_as_a_runway(tmp_path, site_types):
    # TERR3 DoD (Safety and Compliance R3, AER-9566).  Flying west along
    # 40.003 N over KAAA's three helipads, the reader returns only the ends
    # of runway 08/26.
    r = pack_readers.RunwayEndReader(str(runway_pack(tmp_path, site_types)))
    r.refresh()
    assert r.ready, r.why
    for lon in np.linspace(-104.99, -105.01, 9):
        i, d = r.nearest(40.003, lon)
        assert r.labels[i] in ("AAA 08", "AAA 26")
        assert d > 0.1
    idx, dist = r.within(40.003, -105.0, 0.9)
    assert sorted(r.labels[i] for i in idx) == ["AAA 08", "AAA 26"]
    assert list(dist) == sorted(dist)
    assert not any(label.split()[1].startswith("H") for label in r.labels)


def test_which_sites_count_without_a_site_type_and_with_one(tmp_path):
    # With no site_type (NASR cycle 2613), the runway id and surface rule
    # alone: the water lane and the roof-top pad go, the heliport's and the
    # ultralight park's turf strips stay.  With one, only airports (A) and
    # gliderports (G).
    old = pack_readers.RunwayEndReader(str(runway_pack(tmp_path / "old", False)))
    old.refresh()
    assert sorted(old.labels) == ["AAA 08", "AAA 26", "GL1 04", "HP1 17", "HP1 35",
                                  "UL1 18", "UL1 36"]
    new = pack_readers.RunwayEndReader(str(runway_pack(tmp_path / "new", True)))
    new.refresh()
    assert sorted(new.labels) == ["AAA 08", "AAA 26", "GL1 04"]


def test_each_end_carries_its_alignment_and_the_far_ends_elevation(tmp_path):
    r = pack_readers.RunwayEndReader(str(runway_pack(tmp_path, True)))
    r.refresh()
    ends = {label: i for i, label in enumerate(r.labels)}
    i08, i26, i04 = ends["AAA 08"], ends["AAA 26"], ends["GL1 04"]
    assert (r.lats[i08], r.lons[i08], r.elev_ft[i08]) == (39.999, -105.015, 5000.0)
    assert r.align_deg[i08] == 80.0 and r.far_elev_ft[i08] == 5021.0
    assert r.align_deg[i26] == 260.0 and r.far_elev_ft[i26] == 5000.0
    assert np.isnan(r.far_elev_ft[i04])          # its far end has no elevation


def test_a_pack_without_runway_ends_is_not_ready_and_nothing_raises(tmp_path):
    r = pack_readers.RunwayEndReader(str(tmp_path / "nowhere.sqlite"))
    assert r.nearest(40.0, -105.0) == (None, math.inf)
    r.refresh()
    assert not r.ready and "no airport pack" in r.why
    p = airport_pack(tmp_path / "airports.sqlite")          # glide's fixture: no runway_ends
    r = pack_readers.RunwayEndReader(str(p))
    r.refresh()
    assert not r.ready and "runway_ends" in r.why
    idx, dist = r.within(40.0, -105.0, 10.0)
    assert idx.size == 0 and dist.size == 0


def test_a_new_pack_is_read_when_the_updater_installs_it(tmp_path):
    p = tmp_path / "airports.sqlite"
    r = pack_readers.RunwayEndReader(str(p))
    r.refresh()
    assert not r.ready
    runway_pack(tmp_path, True)
    assert r.refresh() is True and r.ready and len(r.labels) == 3
    assert r.refresh() is False
    con = sqlite3.connect(p)
    con.execute("DELETE FROM runway_ends WHERE site_no = '6'")
    con.commit()
    con.close()
    # A rewrite in place changes the stamp (size or mtime): reloaded.
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert r.refresh() is True and sorted(r.labels) == ["AAA 08", "AAA 26"]
