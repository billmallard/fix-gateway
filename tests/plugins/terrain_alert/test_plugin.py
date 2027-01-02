# TERR4 (fix-gateway#885): the terrain_alert plugin on the shipped
# database.  Each test writes the inputs and calls tick() for the plugin's
# 4 Hz clock (tick_s is set long enough that its own thread never ticks
# during a test).  pyEfis docs/terrain_alerting.md is the spec: section 2.3
# for what each missing input does, doc/terrain_alert_keys.md for the keys.
import time

import numpy as np
import pytest
import yaml

import fixgw.plugins.terrain_alert as ta
import fixgw.quorum as quorum
from fixgw.plugins.terrain_alert import engine as eng
from tests.plugins.glide.helpers import airport_pack, ocean_record, tile
from tests.waiting import wait_until

POS = (44.3, -121.5)                 # in tile N44W122
POSTS = 361                          # 10 arc-seconds a post
INPUTS = {"LAT": POS[0], "LONG": POS[1], "TRACK": 0.0, "GS": 120.0}
KEYS = ("TERRSTAT", "TERRFLTA", "TERRVOICE", "TERRPHASE", "TERRBRG", "TERRDIS")
#: One usable runway far to the south (cruise), one helipad and a heliport.
APTS = """
CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO pack_meta VALUES ('kind', 'navdata');
CREATE TABLE airports (site_no TEXT PRIMARY KEY, icao TEXT NOT NULL, lat REAL, lon REAL,
    elev_ft REAL, site_type TEXT);
CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft REAL, surface TEXT);
CREATE TABLE runway_ends (site_no TEXT, rwy_id TEXT, end_id TEXT, true_alignment_deg REAL,
    lat REAL, lon REAL, elev_ft REAL);
INSERT INTO airports VALUES ('1', 'FAR', 44.05, -121.5, 0.0, 'A');
INSERT INTO runways VALUES ('1', '18/36', 5000, 'ASPH');
INSERT INTO runway_ends VALUES ('1', '18/36', '36', 0.0, 44.05, -121.5, 0.0),
    ('1', '18/36', '18', 180.0, 44.0637, -121.5, 0.0);
"""


def terrain(wall_nm=None, wall_m=1000, base_m=0):
    """Heights for tile N44W122: ``base_m`` everywhere, and a wall ``wall_m``
    high from ``wall_nm`` north of POS to the tile's north edge."""
    a = np.full((POSTS, POSTS), base_m, dtype=int)
    if wall_nm is not None:
        lat = POS[0] + wall_nm / 60.0
        row = int((45.0 - lat) * (POSTS - 1))
        a[:row + 1, :] = wall_m
    return a


class Clock:
    """The plugin's clock, stepped by the test: TALT's stamps and the
    search's time move together, 0.25 s a tick."""

    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


def make(tmp_path, heights=None, airports=APTS, **extra):
    root = tmp_path / "tiles"
    root.mkdir(parents=True, exist_ok=True)
    if heights is not False:
        tile(root, "N44W122", terrain() if heights is None else heights)
    apt = tmp_path / "airports.sqlite"
    if airports:
        airport_pack(apt, sql=airports)
    config = dict(airports_pack=str(apt), terrain_dir=str(root), tick_s=3600)
    config.update(extra)
    p = ta.Plugin("terrain_alert", config, {})
    p.clock = Clock()
    return p


@pytest.fixture
def plugin(database, tmp_path):
    p = make(tmp_path)
    p.start()
    yield p
    p.shutdown()


def feed(db, skip=(), **override):
    for key, value in dict(INPUTS, **override).items():
        if key not in skip:
            db.write(key, value)


def fly(db, p, talt=3000.0, fpm=0.0, ticks=8, lat=POS[0], gs=None, skip=(), **override):
    """``ticks`` ticks of flight north at GS (INPUTS' unless given), ending
    at ``lat`` and ``talt``, TALT changing at ``fpm``: every input written
    each tick, stamped on the plugin's clock, then a tick."""
    gs = INPUTS["GS"] if gs is None else gs
    for k in range(ticks - 1, -1, -1):
        p.clock.t += 0.25
        values = dict(INPUTS, GS=gs, LAT=lat - k * 0.25 * gs / 3600.0 / 60.0,
                      TALT=talt - k * 0.25 * fpm / 60.0)
        values.update(override)
        for key, value in values.items():
            if key not in skip:
                db.write(key, value)
                db.get_raw_item(key).timestamp = p.clock.t
        p.tick()


def climb(db, p, talt, fpm=0.0, ticks=8):
    fly(db, p, talt=talt, fpm=fpm, ticks=ticks)


def read(db, key):
    return db.read(key)


def status(db):
    return db.read("TERRSTAT")[0]


def alert(db):
    return db.read("TERRFLTA")[0]


def cell_failed(db):
    return db.read("TERRBRG")[4] and db.read("TERRDIS")[4]


def runway_ahead(nm, elev_ft=0.0):
    """APTS with its runway (threshold 36) ``nm`` north of POS."""
    lat = POS[0] + nm / 60.0
    return APTS.replace("44.05, -121.5, 0.0, 'A'", "%f, -121.5, %f, 'A'" % (lat, elev_ft)).replace(
        "'36', 0.0, 44.05, -121.5, 0.0", "'36', 0.0, %f, -121.5, %f" % (lat, elev_ft)).replace(
        "'18', 180.0, 44.0637, -121.5, 0.0", "'18', 180.0, %f, -121.5, %f" % (lat + 0.0137, elev_ft))


def setup_wall(tmp_path, database, wall_nm=1.2, **extra):
    p = make(tmp_path, terrain(wall_nm=wall_nm), **extra)
    feed(database)
    return p


# --- the good case, and the alert ---------------------------------------------
def test_every_input_fresh_and_clear_terrain_is_zero_with_no_bit(database, plugin):
    feed(database)
    climb(database, plugin, 3000.0)
    assert status(database) == 0
    assert alert(database) == 0
    assert read(database, "TERRVOICE")[0] == 0
    assert read(database, "TERRPHASE")[0] == 2                 # cruise
    assert cell_failed(database)
    for key in ("TERRSTAT", "TERRFLTA", "TERRVOICE", "TERRPHASE"):
        v = read(database, key)
        assert not (v[2] or v[3] or v[4]), key


def test_a_wall_36_s_ahead_is_a_warning_with_its_bearing_and_distance(database, tmp_path):
    # 3,000 ft toward a 3,281 ft wall 1.2 nm north at 120 kt: inside the 40 s
    # warning search.
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    assert status(database) == 0
    assert alert(database) == 2
    assert read(database, "TERRVOICE")[0] == ta.VOICE_TERRAIN
    brg, dis = read(database, "TERRBRG"), read(database, "TERRDIS")
    assert not (brg[4] or dis[4])
    assert brg[0] == pytest.approx(0.0, abs=0.5) or brg[0] == pytest.approx(359.9, abs=0.5)
    assert dis[0] == pytest.approx(1.2, abs=0.05)


def test_a_wall_50_s_ahead_is_a_caution(database, tmp_path):
    p = setup_wall(tmp_path, database, wall_nm=50.0 * 120.0 / 3600.0)
    climb(database, p, 3000.0)
    assert status(database) == 0
    assert alert(database) == 1
    assert read(database, "TERRVOICE")[0] == ta.VOICE_CAUTION_TERRAIN


def test_the_vertical_speed_is_talts_rate_not_vs(database, tmp_path):
    # 300 ft over a 3,281 ft wall 1.8 nm (54 s) ahead.  TALT climbing at
    # 1,000 fpm keeps it clear whatever VS reads; TALT falling at 1,000 fpm
    # is a caution (12 s of descent carried: 200 ft lower, within the 200 ft
    # descending clearance), whatever VS reads.  FLTA never reads VS.
    wall = 1000 / 0.3048
    p = setup_wall(tmp_path, database, wall_nm=1.8)
    database.write("VS", -3000.0)
    climb(database, p, wall + 300.0, fpm=1000.0)
    assert status(database) == 0 and alert(database) == 0
    p2 = setup_wall(tmp_path / "b", database, wall_nm=1.8)
    database.write("VS", 3000.0)
    climb(database, p2, wall + 300.0, fpm=-1000.0)
    assert status(database) == 0 and alert(database) == 1


def test_an_alert_stands_3_s_after_its_condition_last_held(database, tmp_path):
    # R5: the hold that keeps a noisy margin from chattering.  The wall
    # clears (the aircraft now well above it): the warning stands through
    # 3 s of clear updates, then drops, and the cell fails with it.
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    assert alert(database) == 2
    levels = []
    for _ in range(16):
        fly(database, p, talt=5000.0, ticks=1)
        levels.append(alert(database))
    assert levels[:11] == [2] * 11 and levels[13:] == [0] * 3
    assert cell_failed(database)


# --- brief section 2.3, row by row -------------------------------------------------
def spoil(db, key, how):
    item = db.get_raw_item(key)
    if how == "old":
        item.timestamp -= 10.0
    elif how == "bad":
        item.bad = True
    elif how == "fail":
        item.fail = True


@pytest.mark.parametrize("how", ["old", "bad", "fail"])
def test_each_position_input_stale_is_no_position_and_no_alert(database, tmp_path, how):
    # Row 1: LAT, LONG, TRACK or GS old, bad or failed: FLTA unavailable.
    p = setup_wall(tmp_path, database)
    for key in ("LAT", "LONG", "TRACK", "GS"):
        climb(database, p, 3000.0)
        assert alert(database) == 2, key
        spoil(database, key, how)
        p.tick()
        assert status(database) == ta.NO_POSITION, key
        assert alert(database) == 0, key
        assert read(database, "TERRVOICE")[0] == 0
        assert read(database, "TERRPHASE")[0] == 0
        assert cell_failed(database)
        database.get_raw_item(key).bad = False
        database.get_raw_item(key).fail = False


def test_position_never_written_is_no_position(database, plugin):
    fly(database, plugin, skip=("LAT", "LONG", "TRACK", "GS"))
    assert status(database) & ta.NO_POSITION
    assert alert(database) == 0 and cell_failed(database)


@pytest.mark.parametrize("how", ["old", "bad", "fail"])
def test_talt_stale_is_no_height_and_no_alert(database, tmp_path, how):
    # Row 2: TALT old, bad or failed.
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    assert alert(database) == 2
    spoil(database, "TALT", how)
    p.tick()
    assert status(database) == ta.NO_HEIGHT
    assert alert(database) == 0 and cell_failed(database)


def test_one_talt_sample_is_no_height_until_its_rate_is_known(database, tmp_path):
    # Two samples 0.9 s apart by TALT's own stamps make a rate; until then
    # no alert is computed.
    p = setup_wall(tmp_path, database)
    fly(database, p, ticks=1)
    assert status(database) == ta.NO_HEIGHT and alert(database) == 0 and cell_failed(database)
    fly(database, p, ticks=2, skip=("TALT",))         # TALT not rewritten: one sample
    assert status(database) == ta.NO_HEIGHT
    fly(database, p, ticks=4)
    assert status(database) == 0 and alert(database) == 2


def test_poor_accuracy_above_the_limit_and_bad(database, tmp_path):
    # Row 3: GPS_ACCURACY_HORIZ above the limit (POS-002).
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    assert p.get_status()["Accuracy"] == "not reported"
    assert status(database) == 0 and alert(database) == 2   # not sent: no gate
    database.write("GPS_ACCURACY_HORIZ", 304.0)
    p.tick()
    assert status(database) == 0 and alert(database) == 2   # at the limit
    assert p.get_status()["Accuracy"] == "reported"
    database.write("GPS_ACCURACY_HORIZ", 305.0)
    p.tick()
    assert status(database) == ta.POOR_ACCURACY and alert(database) == 0
    assert cell_failed(database)
    database.write("GPS_ACCURACY_HORIZ", 30.0)
    database.get_raw_item("GPS_ACCURACY_HORIZ").bad = True
    p.tick()
    assert status(database) == ta.POOR_ACCURACY and alert(database) == 0


def test_poor_vertical_accuracy_at_its_200_ft_clamp(database, tmp_path):
    # C3: the height error binds.  GPS_ACCURACY_VERTICAL clamps at 200 ft,
    # so 200 reads "200 or worse" and trips POOR ACCURACY; 199 does not.
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    database.write("GPS_ACCURACY_VERTICAL", 199.0)
    climb(database, p, 3000.0)
    assert status(database) == 0 and alert(database) == 2
    assert p.get_status()["Accuracy"] == "reported"
    database.write("GPS_ACCURACY_VERTICAL", 250.0)          # clamped to 200
    p.tick()
    assert database.read("GPS_ACCURACY_VERTICAL")[0] == 200.0
    assert status(database) == ta.POOR_ACCURACY and alert(database) == 0
    database.write("GPS_ACCURACY_VERTICAL", 20.0)
    database.get_raw_item("GPS_ACCURACY_VERTICAL").bad = True
    p.tick()
    assert status(database) == ta.POOR_ACCURACY


def test_vs_stale_changes_nothing(database, tmp_path):
    # Row 4: VS stale is Mode 1's (not built); FLTA runs on TALT's rate.
    p = setup_wall(tmp_path, database)
    database.write("VS", 0.0)
    database.get_raw_item("VS").fail = True
    climb(database, p, 3000.0)
    assert database.read("VS")[4]
    assert status(database) == 0 and alert(database) == 2
    assert not database.get_raw_item("TERRSINK").written


def test_a_missing_tile_in_the_search_is_no_terrain(database, tmp_path):
    # Row 5: a tile missing, the search area unknown: unavailable, not clear.
    p = make(tmp_path, heights=False)
    feed(database)
    climb(database, p, 3000.0)
    assert status(database) == ta.NO_TERRAIN
    assert alert(database) == 0 and cell_failed(database)
    assert read(database, "TERRPHASE")[0] == 2


def test_a_void_post_in_the_search_is_no_terrain(database, tmp_path):
    h = terrain()
    row = int((45.0 - (POS[0] + 0.5 / 60.0)) * (POSTS - 1))
    h[row, :] = -32768
    p = make(tmp_path, heights=h)
    feed(database)
    climb(database, p, 3000.0)
    assert status(database) == ta.NO_TERRAIN and alert(database) == 0


def test_an_ocean_tile_is_sea_level_and_the_search_runs(database, tmp_path):
    p = make(tmp_path, heights=False)
    ocean_record(tmp_path / "tiles", {"pacific": ["N44/N44W122.hgt"]})
    feed(database)
    climb(database, p, 200.0)
    assert status(database) == 0 and alert(database) == 2      # 200 ft over the sea
    climb(database, p, 1000.0, ticks=16)                        # past the 3 s hold
    assert status(database) == 0 and alert(database) == 0


def test_no_airport_pack_is_no_airports_and_cruise_clearance_everywhere(database, tmp_path):
    # Row 6: phase-from-runway unavailable, FLTA on the cruise RTC, said in
    # TERRSTAT.  Table F's layout: level at 550 ft toward a 100 m (328 ft)
    # cell 2 nm short of a runway, landing.  Landing's 150 ft RTC is clear
    # of it (222 ft); cruise's 250 ft is not.
    h = terrain(wall_nm=1.2, wall_m=100)
    with_pack = make(tmp_path / "a", heights=h, airports=runway_ahead(3.2))
    fly(database, with_pack, talt=550.0)
    assert read(database, "TERRPHASE")[0] == 3
    assert status(database) == 0 and alert(database) == 0
    without = make(tmp_path / "b", heights=h, airports=None)
    fly(database, without, talt=550.0)
    assert status(database) == ta.NO_AIRPORTS
    assert read(database, "TERRPHASE")[0] == 0
    assert alert(database) == 2


def test_the_plugin_stopped_every_key_goes_old_in_3_s(database, tmp_path):
    # Row 8 and the DoD: every key this row writes has tol 3000 ms.
    p = make(tmp_path, tick_s=0.05)
    p.start()
    feed(database)
    database.write("TALT", 3000.0)
    wait_until(lambda: database.get_raw_item("TERRSTAT").written, message="TERRSTAT")
    p.shutdown()
    assert not p.is_running()
    for k in KEYS:
        assert database.get_raw_item(k).tol == 3000, k
    stopped = time.time()
    wait_until(lambda: all(database.read(k)[2] for k in KEYS), timeout=4.0,
               message="every key old")
    assert time.time() - stopped <= 3.5


def test_the_inhibit_silences_the_alert_and_says_so(database, tmp_path):
    p = setup_wall(tmp_path, database)
    climb(database, p, 3000.0)
    assert status(database) == 0 and alert(database) == 2   # never written: false
    database.write("TERRINH", True)
    climb(database, p, 3000.0)
    assert status(database) == ta.INHIBITED
    assert alert(database) == 0 and read(database, "TERRVOICE")[0] == 0 and cell_failed(database)
    database.write("TERRINH", False)
    climb(database, p, 3000.0)
    assert status(database) == 0 and alert(database) == 2


def test_on_the_ground_until_airborne(database, tmp_path):
    # App. 1 para. 10.4's example: below 35 kt within 75 ft of the nearest
    # threshold is on the ground; airborne above 50 kt and 100 ft above it.
    p = make(tmp_path, terrain(wall_nm=1.2), airports=runway_ahead(0.0))
    fly(database, p, talt=10.0, gs=0.0)
    assert status(database) == ta.ON_GROUND and alert(database) == 0
    assert cell_failed(database)
    fly(database, p, talt=60.0, gs=45.0)
    assert status(database) & ta.ON_GROUND                    # not yet airborne
    fly(database, p, talt=3000.0, gs=60.0)
    assert not status(database) & ta.ON_GROUND


def test_near_runway_in_the_landing_phase_is_silent_with_its_bit(database, tmp_path):
    # The runway 0.5 nm ahead, a wall 1.2 nm on; approaching at 500 ft:
    # landing, inside 1 nm, not below the threshold.  Silent (D6), with
    # NEAR RUNWAY set.
    p = make(tmp_path, terrain(wall_nm=1.2), airports=runway_ahead(0.5))
    fly(database, p, talt=500.0)
    assert read(database, "TERRPHASE")[0] == 3
    assert status(database) == ta.NEAR_RUNWAY
    assert alert(database) == 0 and cell_failed(database)


@pytest.mark.parametrize("which", ["helipad id", "heliport site"])
def test_a_helipad_never_opens_the_ring_or_sets_the_phase(database, tmp_path, which):
    # Safety and Compliance R3 (AER-9566): only usable landing sites set
    # the phase and the ring.  A helipad 0.3 nm beside the track, 0.5 nm
    # ahead, a wall 1.2 nm on: the warning stands, in cruise.
    lat, lon = POS[0] + 0.5 / 60.0, POS[1] + 0.3 / (60.0 * np.cos(np.radians(POS[0])))
    if which == "helipad id":
        sql = APTS + ("INSERT INTO airports VALUES ('2', 'HOSP', %f, %f, 0.0, 'A');"
                      "INSERT INTO runways VALUES ('2', 'H1', 60, 'CONC');"
                      "INSERT INTO runway_ends VALUES ('2', 'H1', 'H1', NULL, %f, %f, 0.0);"
                      % (lat, lon, lat, lon))
    else:
        sql = APTS + ("INSERT INTO airports VALUES ('2', 'HOSP', %f, %f, 0.0, 'H');"
                      "INSERT INTO runways VALUES ('2', '18/36', 100, 'CONC');"
                      "INSERT INTO runway_ends VALUES ('2', '18/36', '36', 0.0, %f, %f, 0.0);"
                      % (lat, lon, lat, lon))
    p = make(tmp_path, terrain(wall_nm=1.2), airports=sql)
    fly(database, p, talt=300.0)
    assert p.runways.ready and p.runways.labels == ["FAR 36", "FAR 18"]
    assert read(database, "TERRPHASE")[0] == 2
    assert status(database) == 0 and alert(database) == 2


# --- leader, faults, config --------------------------------------------------------
def test_a_follower_writes_nothing(database, plugin):
    quorum.enabled = True
    quorum.leader = False
    try:
        feed(database)
        climb(database, plugin, 3000.0)
        assert not database.get_raw_item("TERRSTAT").written
        quorum.leader = True
        database.write("LEADER", 1)
        plugin.tick()
        assert database.get_raw_item("TERRSTAT").written
    finally:
        quorum.enabled = False
        quorum.leader = True


def test_a_tick_that_raises_writes_nothing_and_the_worker_lives(database, tmp_path, monkeypatch):
    p = make(tmp_path, tick_s=0.05)
    monkeypatch.setattr(p, "compute", lambda now: 1 / 0)
    p.start()
    try:
        time.sleep(0.3)
        assert p.is_running()
        assert not database.get_raw_item("TERRSTAT").written
    finally:
        p.shutdown()


def test_the_stock_config_ships_it_off_with_the_records_numbers(database):
    with open("src/fixgw/config/preferences.yaml") as f:
        prefs = yaml.safe_load(f)
    assert prefs["enabled"]["TERRAIN_ALERT"] is False
    assert prefs["includes"]["TERRAIN_ALERT_CONFIG"] == "connections/terrain_alert.yaml"
    with open("src/fixgw/config/connections/terrain_alert.yaml") as f:
        conn = yaml.safe_load(f)["terrain_alert"]
    assert conn["module"] == "fixgw.plugins.terrain_alert" and conn["load"] == "TERRAIN_ALERT"
    assert "require_leader" not in conn
    # The shipped numbers are the engine's defaults, the ones every table
    # test here runs.
    defaults = eng.Params()
    numbers = {k: v for k, v in conn.items()
               if k not in ("load", "module", "accuracy_limit_ft", "vertical_limit_ft")}
    assert numbers
    for k, v in numbers.items():
        assert getattr(defaults, k) == pytest.approx(float(v)), k
    assert conn["accuracy_limit_ft"] == ta.ACCURACY_LIMIT_FT
    assert conn["vertical_limit_ft"] == ta.VERTICAL_LIMIT_FT
    assert ta.params_from(conn) == defaults


@pytest.mark.parametrize("bad", [{"caution_s": "soon"}, {"warning_s": -1}, {"warning_s": 90},
                                 {"turn_paths": "zigzag"}, {"caution_s": float("nan")}])
def test_a_bad_number_is_refused_not_replaced(bad):
    with pytest.raises(ValueError):
        ta.params_from(bad)


def test_the_search_takes_well_under_a_tick(database, tmp_path):
    # Full-size tiles (3601 posts a side) round the aircraft, 200 kt, a 6
    # deg/s turn (both paths searched): the widest search this row makes.
    for lat in (43, 44, 45):
        for lon in (-123, -122, -121):
            tile(tmp_path / "tiles", "N%02dW%03d" % (lat, -lon), np.zeros((3601, 3601), int))
    p = make(tmp_path, heights=False)
    fly(database, p, gs=200.0)
    for trk in (3.0, 6.0, 9.0, 12.0):                 # 12 deg/s, held to 8
        fly(database, p, gs=200.0, ticks=1, TRACK=trk)
    assert p.engine.tracks and abs(p.engine._turn_rate(p.clock.t, 12.0)) > 0.5
    t0 = time.perf_counter()
    fly(database, p, gs=200.0, ticks=1, TRACK=15.0)
    took = time.perf_counter() - t0
    assert status(database) == 0
    assert took < 0.25 * 0.5, took
