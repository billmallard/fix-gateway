# GLIDE3 (AER-8478, fix-gateway#614): the glide plugin on the shipped
# database.  Each test writes the inputs and calls tick() for the plugin's
# 1 s clock (tick_s is set long enough that its own thread never ticks
# during a test).  pyEfis docs/glide_guidance.md is the spec: section 2 for
# the keys, section 5 for what each missing input does.
import time

import numpy as np
import pytest

import fixgw.plugin as fixplugin
import fixgw.plugins.glide as glide
import fixgw.quorum as quorum
from tests.plugins.glide.helpers import airport_pack, ocean_record, tile
from tests.waiting import wait_until

POS = (44.5, -121.5)                 # the middle of tile N44W122
PERF = {"glide_ratio": 10.0, "arrival_height_ft": 1000.0, "turn_bank_deg": 30.0}
INPUTS = {"LAT": POS[0], "LONG": POS[1], "TRACK": 0.0, "TALT": 6500.0, "DALT": 6500.0,
          "MAGVAR": 0.0, "WINDSPD": 0.0, "WINDDIR": 0.0}
APTS = """
CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO pack_meta VALUES ('kind', 'navdata');
CREATE TABLE airports (site_no TEXT PRIMARY KEY, icao TEXT NOT NULL, name TEXT,
    lat REAL, lon REAL, elev_ft REAL, state TEXT, icao_id TEXT, site_type TEXT);
CREATE TABLE runways (site_no TEXT, rwy_id TEXT, length_ft INTEGER);
INSERT INTO airports VALUES ('1', 'NEA', 'NEAR', 44.55, -121.5, 500.0, 'OR', 'KNEA', 'A');
INSERT INTO runways VALUES ('1', '18/36', 3500), ('1', '09/27', 5100);
INSERT INTO airports VALUES ('2', 'MID', 'MIDDLE', 44.5, -121.58, 400.0, 'OR', 'KMID', 'A');
INSERT INTO airports VALUES ('3', 'HEL', 'A HELIPORT', 44.51, -121.5, 300.0, 'OR', NULL, 'H');
INSERT INTO airports VALUES ('4', 'FAR', 'TOO FAR', 45.4, -121.5, 300.0, 'OR', 'KFAR', 'A');
INSERT INTO airports VALUES ('5', 'TOP', 'ON A HILL', 44.45, -121.5, 6000.0, 'OR', 'KTOP', 'A');
"""


def make(tmp_path, terrain_m=300, airports=True, **extra):
    root = tmp_path / "tiles"
    if terrain_m is not None:
        tile(root, "N44W122", terrain_m)
    root.mkdir(parents=True, exist_ok=True)
    apt = tmp_path / "airports.sqlite"
    if airports:
        airport_pack(apt, sql=APTS)
    config = dict(PERF, airports_pack=str(apt), terrain_dir=str(root), tick_s=3600)
    config.update(extra)
    for key in [k for k, v in config.items() if v is None]:
        del config[key]
    return glide.Plugin("glide", config, {})


def feed(db, skip=(), **override):
    values = dict(INPUTS, **override)
    for key, value in values.items():
        if key not in skip:
            db.write(key, value)


def set_vg(db, kt=105.0):
    db.get_raw_item("IAS").set_aux_value("Vg", kt)


@pytest.fixture
def plugin(database, tmp_path):
    p = make(tmp_path)
    p.start()
    yield p
    p.shutdown()


def ring(db):
    return [db.read("GLDRNG%d" % i) for i in range(1, 37)]


def ring_ok(db):
    return all(not (v[2] or v[3] or v[4]) for v in ring(db))


def ring_failed(db):
    return all(v[4] for v in ring(db))


def status(db):
    return db.read("GLDSTAT")[0]


def apts(db):
    n = db.read("GLDAPTCNT")[0]
    return [db.read("GLDAPT%d" % j)[0] for j in range(1, n + 1)]


# --- the good case ---------------------------------------------------------
def test_every_input_fresh_publishes_the_ring_and_the_list(database, plugin):
    set_vg(database)
    feed(database)
    plugin.tick()
    assert status(database) == 0
    assert ring_ok(database)
    r = [v[0] for v in ring(database)]
    # 6,500 ft over 984 ft terrain at 10:1, 1,000 ft arrival: about 7.4 nm
    # ahead, less behind, where the turn costs height.
    assert 7.0 < r[0] < 7.8
    assert r[18] < r[0]
    assert r[9] == pytest.approx(r[27], rel=1e-6)            # 090 and 270
    # The list: nearest first; the heliport never; the one too far and the
    # one on a hill not; KNEA's runway the longest of its two.
    assert apts(database) == ["KNEA", "KMID"]
    assert database.read("GLDAPTRWY1")[0] == 5100
    assert database.read("GLDAPTBRG1")[0] == pytest.approx(0.0, abs=0.1)
    assert database.read("GLDAPTDIS1")[0] == pytest.approx(3.0, abs=0.02)
    assert 1000.0 <= database.read("GLDAPTARR1")[0] < 6500.0 - 500.0
    # Rows past the count fail.
    for j in range(3, 6):
        assert database.read("GLDAPT%d" % j)[4]
    for key in ("GLDSTAT", "GLDAPTCNT", "GLDAPT1", "GLDAPTBRG1", "GLDAPTARR2"):
        v = database.read(key)
        assert not (v[2] or v[3] or v[4]), key


def test_airport_bearings_are_magnetic_and_the_wind_is_read_as_magnetic(database, plugin):
    # MAGVAR 15 (west; MAG = TRUE + VAR).  KMID lies due west, true 270, so
    # magnetic 285.  A 20 kt wind from 015 magnetic is from 000 true: the
    # north radial is the shortest.
    set_vg(database)
    feed(database, MAGVAR=15.0, WINDDIR=15.0, WINDSPD=20.0, TRACK=0.0)
    plugin.tick()
    assert status(database) == 0
    j = apts(database).index("KMID") + 1
    assert database.read("GLDAPTBRG%d" % j)[0] == pytest.approx(285.0, abs=0.2)
    r = [v[0] for v in ring(database)]
    assert r[0] < r[9] and r[0] < r[27]


# --- section 5, row by row: no ring, the bit set -----------------------------
def test_each_missing_input_empties_the_ring_and_sets_its_bit(database, plugin):
    # GLIDE3 DoD: each row of section 5's table.  Each input in turn is bad,
    # then old, and the ring and list fail with the row's bit.
    set_vg(database)
    rows = [("LAT", glide.NO_POSITION), ("LONG", glide.NO_POSITION),
            ("TRACK", glide.NO_POSITION), ("TALT", glide.NO_HEIGHT),
            ("WINDSPD", glide.NO_WIND), ("WINDDIR", glide.NO_WIND),
            ("DALT", glide.NO_AIR_DATA), ("MAGVAR", glide.NO_AIR_DATA)]
    for key, bit in rows:
        for how in ("bad", "old", "fail"):
            feed(database)
            item = database.get_raw_item(key)
            if how == "bad":
                item.bad = True
            elif how == "fail":
                item.fail = True
            else:
                item.timestamp = time.time() - item.tol / 1000.0 - 1.0
            plugin.tick()
            assert status(database) == bit, (key, how)
            assert ring_failed(database), (key, how)
            assert database.read("GLDAPTCNT")[4], (key, how)
            assert all(database.read("GLDAPT%d" % j)[4] for j in range(1, 6)), (key, how)
            item.bad = False
            item.fail = False
        feed(database)
        plugin.tick()
        assert status(database) == 0 and ring_ok(database), key


def test_inputs_never_written_set_every_input_bit(database, plugin):
    set_vg(database)
    plugin.tick()
    assert status(database) == (glide.NO_POSITION | glide.NO_HEIGHT | glide.NO_WIND
                                | glide.NO_AIR_DATA)
    assert ring_failed(database)


def test_a_bad_wind_not_marked_held_is_no_ring_not_a_still_air_one(database, plugin):
    # A bad wind WIND2 does not mark held (WINDHELD never written, as from a
    # compute config before GLIDE-WIND, or false: the phantom wind of a turn
    # with nothing held) is NO WIND, and no still-air ring stands in.
    set_vg(database)
    for held in (None, False):
        feed(database, WINDSPD=20.0)
        if held is not None:
            database.write("WINDHELD", held)
        database.get_raw_item("WINDSPD").bad = True
        plugin.tick()
        assert status(database) == glide.NO_WIND, held
        assert ring_failed(database), held
        database.get_raw_item("WINDSPD").bad = False


# --- GLIDE-WIND (fix-gateway#638): the ring stays up on the held wind --------
def _ring_values(db):
    return [v[0] for v in ring(db)]


def test_a_held_wind_keeps_the_ring_and_the_list_marked_held(database, plugin):
    # Bill, 2026-12-20: in a turn the ring and the list use WIND2's held wind,
    # marked held.  The ring equals the one computed with that wind live.
    set_vg(database)
    feed(database, WINDSPD=20.0, WINDDIR=270.0)
    database.write("WINDHELD", False)
    plugin.tick()
    assert status(database) == 0
    live = _ring_values(database)
    live_apts = apts(database)
    for key in ("WINDSPD", "WINDDIR"):
        database.get_raw_item(key).bad = True
    database.write("WINDHELD", True)
    plugin.tick()
    assert status(database) == glide.WIND_HELD
    assert ring_ok(database)
    assert _ring_values(database) == live
    assert apts(database) == live_apts
    assert not database.read("GLDAPTCNT")[4]
    # The held wind is the wind used: a still-air ring would differ.
    assert live[9] != pytest.approx(live[27], rel=1e-3)        # 090 vs 270


@pytest.mark.parametrize("how", ["old", "bad", "fail", "false"])
def test_a_held_wind_is_used_only_while_windheld_is_fresh(database, plugin, how):
    set_vg(database)
    feed(database, WINDSPD=20.0, WINDDIR=270.0)
    for key in ("WINDSPD", "WINDDIR"):
        database.get_raw_item(key).bad = True
    database.write("WINDHELD", True)
    item = database.get_raw_item("WINDHELD")
    if how == "old":
        item.timestamp = time.time() - item.tol / 1000.0 - 1.0
    elif how == "bad":
        item.bad = True
    elif how == "fail":
        item.fail = True
    else:
        database.write("WINDHELD", False)
    plugin.tick()
    assert status(database) == glide.NO_WIND, how
    assert ring_failed(database), how


@pytest.mark.parametrize("how", ["old", "fail", "one-bad-one-old"])
def test_a_held_flag_does_not_rescue_an_old_or_failed_wind(database, plugin, how):
    set_vg(database)
    feed(database, WINDSPD=20.0, WINDDIR=270.0)
    database.write("WINDHELD", True)
    spd, wdir = database.get_raw_item("WINDSPD"), database.get_raw_item("WINDDIR")
    if how == "old":
        spd.bad = wdir.bad = True
        spd.timestamp = time.time() - spd.tol / 1000.0 - 1.0
    elif how == "fail":
        spd.bad = wdir.bad = True
        spd.fail = True
    else:
        spd.bad = True
        wdir.timestamp = time.time() - wdir.tol / 1000.0 - 1.0
    plugin.tick()
    assert status(database) == glide.NO_WIND, how
    assert ring_failed(database), how


def test_the_shipped_wind_stage_and_glide_through_a_turn(database, plugin, monkeypatch):
    # End to end on the shipped compute config: WIND2's gate and settle, then
    # glide.  Straight: the live wind.  A 30 deg bank turn: the ring stays,
    # on the wind from before it, marked held.  Rolled out and settled: the
    # live wind again.  A turn with nothing held (into a bank from start):
    # NO WIND, not a ring on the phantom wind.
    import fixgw.plugins.compute as compute
    from tests.plugins.compute.test_wind_triangle_shipped_config import (
        GS_270_20, TRACKM_270_20, Clock, _stock_functions)

    clock = Clock()
    monkeypatch.setattr(compute, "_now", clock)
    wanted = ("TRACKM", ["WINDSPD", "WINDDIR", "WINDHELD"])
    functions = [f for f in _stock_functions() if f["output"] in wanted]
    assert len(functions) == 2
    stage = compute.Plugin("compute", {"functions": functions}, {})
    stage.start()
    try:
        set_vg(database)

        def fly(seconds, roll, head):
            end = clock.t + seconds
            while clock.t < end:
                clock.t += 0.5
                for key in ("LAT", "LONG", "TALT", "DALT"):
                    database.write(key, INPUTS[key])
                database.write("ROLL", roll)
                database.write("ALAT", 0.0)
                database.write("MAGVAR", -10.0)
                database.write("TRACK", TRACKM_270_20 + 10.0)
                database.write("GS", GS_270_20)
                database.write("TAS", 120.0)
                database.write("HEAD", head)

        fly(6.0, 0.0, 0.0)
        plugin.tick()
        assert status(database) == 0 and ring_ok(database)
        live = _ring_values(database)
        fly(10.0, 30.0, 20.0)                   # the GPS-lag picture of a turn
        plugin.tick()
        assert status(database) == glide.WIND_HELD and ring_ok(database)
        assert _ring_values(database) == pytest.approx(live, rel=1e-9)
        fly(3.0, 0.0, 0.0)                      # rolled out, settling
        plugin.tick()
        assert status(database) == glide.WIND_HELD and ring_ok(database)
        fly(3.0, 0.0, 0.0)
        plugin.tick()
        assert status(database) == 0 and ring_ok(database)
        # A failure drops the held wind; the next turn has nothing held.
        database.get_raw_item("TAS").fail = True
        database.get_raw_item("TAS").fail = False
        fly(2.0, 30.0, 20.0)
        plugin.tick()
        assert database.read("WINDDIR")[0] == pytest.approx(109.0, abs=5.0)  # phantom
        assert status(database) == glide.NO_WIND and ring_failed(database)
    finally:
        stage.shutdown()


def test_a_live_wind_ignores_a_stale_held_flag(database, plugin):
    # WINDSPD/WINDDIR good: the live wind, no 0x80, whatever WINDHELD says.
    set_vg(database)
    feed(database, WINDSPD=20.0, WINDDIR=270.0)
    database.write("WINDHELD", True)
    plugin.tick()
    assert status(database) == 0 and ring_ok(database)


@pytest.mark.parametrize("unset", ["glide_ratio", "arrival_height_ft", "turn_bank_deg", "Vg"])
def test_an_unset_number_is_no_perf(database, tmp_path, unset):
    p = make(tmp_path, **({unset: None} if unset != "Vg" else {}))
    p.start()
    try:
        if unset != "Vg":
            set_vg(database)
        feed(database)
        p.tick()
        assert status(database) == glide.NO_PERF
        assert ring_failed(database)
    finally:
        p.shutdown()


@pytest.mark.parametrize("bad", [{"glide_ratio": 0}, {"glide_ratio": "ten"},
                                 {"arrival_height_ft": -5}, {"turn_bank_deg": 90}])
def test_a_number_out_of_range_is_no_perf(database, tmp_path, bad):
    p = make(tmp_path, **bad)
    p.start()
    try:
        set_vg(database)
        feed(database)
        p.tick()
        assert status(database) == glide.NO_PERF
    finally:
        p.shutdown()


def test_the_numbers_may_come_from_the_top_level_preferences(database, tmp_path, monkeypatch):
    # Where config-pull puts the aircraft profile (GLIDE4); the connection's
    # own value wins.
    monkeypatch.setattr(fixplugin, "preferences", {
        "glide_ratio": 12.0, "glide_arrival_height_ft": 800, "glide_turn_bank_deg": 25})
    p = make(tmp_path, glide_ratio=None, arrival_height_ft=None, turn_bank_deg=20)
    assert p.settings == {"glide_ratio": 12.0, "arrival_height_ft": 800.0,
                          "turn_bank_deg": 20.0}


def test_a_missing_tile_is_no_terrain_for_the_whole_ring(database, tmp_path):
    p = make(tmp_path, terrain_m=None)
    p.start()
    try:
        set_vg(database)
        feed(database)
        p.tick()
        assert status(database) == glide.NO_TERRAIN
        assert ring_failed(database)
        assert database.read("GLDAPTCNT")[4]
    finally:
        p.shutdown()


def test_an_ocean_tile_is_height_zero_and_the_ring_stands(database, tmp_path):
    # GLIDE3 DoD: GLIDE-OCEAN's record names the absent tile as ocean, so the
    # glide over it ends at the arrival height above the sea, not NO TERRAIN.
    p = make(tmp_path, terrain_m=None)
    ocean_record(tmp_path / "tiles", {"pnw": ["N44/N44W122.hgt"]})
    p.start()
    try:
        set_vg(database)
        feed(database, TRACK=0.0)
        p.tick()
        assert status(database) == 0
        # 5,500 ft at 10:1 to 1,000 ft above the sea: about 9 nm ahead.
        assert 8.8 < database.read("GLDRNG1")[0] < 9.3
    finally:
        p.shutdown()


def test_an_airports_only_pack_is_no_airports_and_the_plugin_stays_alive(database, tmp_path):
    # GLIDE3 DoD.  The ring still stands (section 5: "Airport table | NO
    # AIRPORTS | shown | none"); the list fails; the worker keeps running.
    apt = tmp_path / "only.sqlite"
    airport_pack(apt, sql="CREATE TABLE airports (site_no TEXT, icao TEXT, lat REAL, "
                          "lon REAL, elev_ft REAL);")
    p = make(tmp_path, airports_pack=str(apt), tick_s=0.05)
    p.start()
    try:
        set_vg(database)
        feed(database)
        wait_until(lambda: database.get_raw_item("GLDSTAT").written, message="GLDSTAT")
        feed(database)
        wait_until(lambda: status(database) == glide.NO_AIRPORTS, message="NO AIRPORTS")
        assert ring_ok(database)
        assert database.read("GLDAPTCNT")[4]
        time.sleep(0.3)
        assert p.is_running()
        assert "runways" in p.get_status()["Airport pack"]
    finally:
        p.shutdown()


def test_a_failed_airport_query_is_no_airports_not_an_exception(database, plugin, monkeypatch):
    set_vg(database)
    feed(database)

    def boom(*a, **k):
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(plugin.airports, "within", boom)
    plugin.tick()
    assert status(database) == glide.NO_AIRPORTS
    assert ring_ok(database)


# --- the plugin stops; the leader alone writes ------------------------------
def test_the_plugin_stopped_every_key_goes_old_in_3_s(database, tmp_path):
    # GLIDE3 DoD (section 5, last row).  Every GLD* key has tol 3000 ms and
    # nothing else writes it.
    p = make(tmp_path, tick_s=0.05)
    p.start()
    set_vg(database)
    feed(database)
    wait_until(lambda: database.get_raw_item("GLDSTAT").written, message="GLDSTAT")
    p.shutdown()
    assert not p.is_running()
    keys = [k for k in database.listkeys() if k.startswith("GLD")]
    assert len(keys) == 63
    for k in keys:
        assert database.get_raw_item(k).tol == 3000, k
    stopped = time.time()
    wait_until(lambda: all(database.read(k)[2] for k in keys), timeout=4.0,
               message="every GLD* key old")
    assert time.time() - stopped <= 3.5


def test_a_follower_writes_nothing(database, plugin):
    quorum.enabled = True
    quorum.leader = False
    try:
        set_vg(database)
        feed(database)
        plugin.tick()
        assert not database.get_raw_item("GLDSTAT").written
        assert not database.get_raw_item("GLDRNG1").written
        quorum.leader = True
        database.write("LEADER", 1)
        plugin.tick()
        assert database.get_raw_item("GLDSTAT").written
    finally:
        quorum.enabled = False
        quorum.leader = True


def test_a_tick_that_raises_writes_nothing_and_the_worker_lives(database, tmp_path, monkeypatch):
    p = make(tmp_path, tick_s=0.05)
    monkeypatch.setattr(p, "compute", lambda: 1 / 0)
    p.start()
    try:
        time.sleep(0.3)
        assert p.is_running()
        assert not database.get_raw_item("GLDSTAT").written
    finally:
        p.shutdown()


def test_the_stock_config_ships_it_off(database):
    import yaml
    with open("src/fixgw/config/preferences.yaml") as f:
        prefs = yaml.safe_load(f)
    assert prefs["enabled"]["GLIDE"] is False
    assert prefs["includes"]["GLIDE_CONFIG"] == "connections/glide.yaml"
    with open("src/fixgw/config/connections/glide.yaml") as f:
        conn = yaml.safe_load(f)["glide"]
    assert conn["module"] == "fixgw.plugins.glide" and conn["load"] == "GLIDE"
    # No default for any profile number (D3; frozen decision (f)).
    assert not {"glide_ratio", "arrival_height_ft", "turn_bank_deg"} & set(conn)
    # Leader-only, with no switch to turn it off.
    assert "require_leader" not in conn


def test_the_march_takes_well_under_a_tick(database, plugin, tmp_path):
    # 12,500 ft over sea-level terrain at 12:1: about 25 nm, the brief's
    # cost case (section 1.1): 36 radials of about 100 steps, over the four
    # tiles round the middle one, full-size (3601 posts a side).
    for lat in (43, 44, 45):
        for lon in (-123, -122, -121):
            tile(tmp_path / "tiles", "N%02dW%03d" % (lat, -lon), np.zeros((3601, 3601), int))
    set_vg(database)
    feed(database, TALT=13500.0, DALT=15000.0)
    plugin.settings["glide_ratio"] = 12.0
    t0 = time.perf_counter()
    plugin.tick()
    took = time.perf_counter() - t0
    assert status(database) == 0
    assert took < 0.5, took
    assert np.isfinite(database.read("GLDRNG1")[0])
