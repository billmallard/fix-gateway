"""MAGVAR from position, end to end (BRF49, fix-gateway#466).

The real gpsd plugin, fed gpsd's own JSON, writes a position and a true track
into the real shipped database, with the real compute plugin running the
shipped compute.yaml.  With no simulator, MAGVAR is the World Magnetic
Model's value there, written by compute and fresh, and TRACKM is TRACK made
magnetic by it.  On a tree without the magvar function MAGVAR is never
written, and TRACKM is never computed.

A simulator supplies its own MAGVAR, so the function stands aside for one:
the register's one-writer rule, kept at run time.
"""

import json

import pytest

import fixgw.plugins.gpsd as gpsd_plugin
from fixgw import cfg, magmodel
from tests.magmodel_packs import make_pack, variant_cof

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"
KSBA = (34.42621, -119.84037)
NOAA_KSBA = 11.71162  # deg east, NOAA's calculator for 2026-12-11 (tests/test_magmodel.py)
DEC_11 = 2026.9425  # 2026-12-11 as a decimal year


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A home of its own, so packs are looked for only where a test puts one
    (MAGVAR2), never in the machine's own data root or updater config."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


@pytest.fixture
def compute(database, monkeypatch, home):
    """The shipped compute plugin, started."""
    import fixgw.plugins.compute

    monkeypatch.setattr(magmodel, "decimal_year", lambda _t: DEC_11)
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = fixgw.plugins.compute.Plugin("compute", cc["compute"], meta)
    pl.start()  # run() adds every callback before start() returns
    yield pl
    pl.shutdown()


@pytest.fixture
def plugin(compute, database):
    yield database


def _gpsd(monkeypatch, *tpvs):
    """Run the real gpsd plugin over these TPV reports, then stop."""
    p = gpsd_plugin.Plugin("gpsd", {}, {})
    reports = [{"class": "POLL", "active": 1, "tpv": [dict(t, **{"class": "TPV"})],
                "sky": [{"class": "SKY", "satellites": [{"used": True}] * 8}]} for t in tpvs]

    class Stream:
        def write(self, text):
            pass

        def flush(self):
            pass

        def readline(self):
            r = reports.pop(0)
            if not reports:
                p.stopping.set()
            return json.dumps(r) + "\n"

    monkeypatch.setattr(gpsd_plugin.gpsd2, "connect", lambda: None)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "gpsd_stream", Stream(), raising=False)
    monkeypatch.setattr(gpsd_plugin.time, "sleep", lambda _s: None)
    p._work()


def _fix(lat, lon, track):
    return {"mode": 3, "lat": lat, "lon": lon, "track": track, "speed": 60.0,
            "altMSL": 10.0, "epx": 3.0, "epy": 3.0, "epv": 5.0, "eps": 1.0}


def _write_as(module, key, value):
    """Write `key` as plugin `module` would: the registry names the writer by
    the innermost fixgw.plugins module on the stack."""
    import fixgw.database as database

    code = compile("database.write(key, value)", "<{}>".format(module), "exec")
    exec(code, {"__name__": "fixgw.plugins." + module, "database": database,
                "key": key, "value": value})


def test_gpsd_alone_gives_a_fresh_model_magvar_and_a_magnetic_track(plugin, monkeypatch):
    db = plugin
    _gpsd(monkeypatch, _fix(*KSBA, 300.0))
    value, _, old, bad, fail, _ = db.read("MAGVAR")
    assert db.get_raw_item("MAGVAR").writers == ["compute"]
    # gpsd writes its position slot; the position select is LAT's writer (SRC5a).
    assert db.get_raw_item("GPS1LAT").writers == ["gpsd"]
    assert db.get_raw_item("LAT").writers == ["compute"]
    assert (old, bad, fail) == (False, False, False)
    assert value == pytest.approx(-NOAA_KSBA, abs=0.01)  # 11.7 E is MAGVAR -11.7
    # TRACKM = TRACK + MAGVAR: true 300 is magnetic 288.3 at Santa Barbara.
    trackm, _, old, bad, fail, _ = db.read("TRACKM")
    assert trackm == pytest.approx(300.0 - NOAA_KSBA, abs=0.01)
    assert trackm != pytest.approx(db.read("TRACK")[0], abs=1.0)
    assert (old, bad, fail) == (False, False, False)


def test_magvar_follows_the_position(plugin, monkeypatch):
    db = plugin
    _gpsd(monkeypatch, _fix(*KSBA, 300.0), _fix(42.36454, -71.00518, 300.0))
    assert db.read("MAGVAR")[0] == pytest.approx(13.936, abs=0.01)  # KBOS, 13.9 W


def test_an_old_or_failed_position_gives_an_old_or_failed_magvar(plugin):
    db = plugin
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    assert db.read("MAGVAR")[2:5] == (False, False, False)
    db.get_raw_item("LAT").old = True
    assert db.read("MAGVAR")[2] is True
    db.get_raw_item("LONG").fail = True
    value, _, _, _, fail, _ = db.read("MAGVAR")
    assert fail is True and value == 0.0


def test_an_unwritten_position_expiring_writes_nothing(plugin):
    # At boot LAT/LONG expire unwritten, and their callbacks fire. A demo
    # watching for 3 s before its first write would see compute's MAGVAR and
    # refuse to start (tests/test_one_writer.py).
    db = plugin
    for key in ("LAT", "LONG"):
        item = db.get_raw_item(key)
        item.timestamp -= item.tol / 1000.0 + 1.0
    db.update()
    assert db.get_raw_item("LAT").old is True
    assert db.get_raw_item("MAGVAR").writers == []


def test_the_altitude_moves_it_by_hundredths(plugin):
    db = plugin
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    low = db.read("MAGVAR")[0]
    db.write("TALT", 33000.0)
    db.write("LAT", KSBA[0])
    high = db.read("MAGVAR")[0]
    assert high != low and abs(high - low) < 0.05


def test_bad_where_the_model_does_not_hold(plugin, monkeypatch):
    db = plugin
    # The WMM's blackout zone: H 1580 nT, under 2000.
    db.write("LAT", 89.0)
    db.write("LONG", -121.0)
    assert db.read("MAGVAR")[3] is True
    # 31 deg west of true at 72N 60W, past MAGVAR's +-30: the database would clamp it.
    db.write("LAT", 72.0)
    db.write("LONG", -60.0)
    assert db.read("MAGVAR")[0] == 30.0 and db.read("MAGVAR")[3] is True
    # Good again at Santa Barbara...
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    assert db.read("MAGVAR")[3] is False
    # ...and bad there with a clock outside the model's 2025-2030.
    monkeypatch.setattr(magmodel, "decimal_year", lambda _t: 1970.0)
    db.write("LAT", KSBA[0])
    assert db.read("MAGVAR")[3] is True


def test_stands_aside_for_a_simulators_position(plugin):
    db = plugin
    for sim in ("xplane", "demo", "fgfs"):
        db.get_raw_item("LAT").writers.clear()
        _write_as(sim, "LAT", KSBA[0])
        _write_as(sim, "LONG", KSBA[1])
        assert db.get_raw_item("MAGVAR").writers == [], sim


def test_stands_aside_for_any_other_magvar_writer(plugin):
    # A replay through netfix writes MAGVAR before the position (the sim
    # generator's row order), and the model then never writes it.
    db = plugin
    _write_as("netfix", "MAGVAR", -5.0)
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    assert db.get_raw_item("MAGVAR").writers == ["netfix"]
    assert db.read("MAGVAR")[0] == -5.0


def test_stands_aside_for_good_once_another_writer_shows(plugin):
    db = plugin
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    _write_as("netfix", "MAGVAR", -5.0)
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    assert db.read("MAGVAR")[0] == -5.0
    assert db.get_raw_item("MAGVAR").writers == ["compute", "netfix"]


def test_standing_aside_leaves_no_old_flag_behind(plugin):
    # The X-Plane bench, 2026-12-17 (MAGV1, fix-gateway#591): the model wrote
    # MAGVAR from a position that had gone old, then X-Plane took over with
    # bare writes, which keep the previous writer's flag.  MAGVAR, and TRACKM
    # made from it, read old all run and the HSI lost its track diamond.
    db = plugin
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    db.write("TRACK", 300.0)
    lat = db.get_raw_item("LAT")
    lat.timestamp -= lat.tol / 1000.0 + 1.0
    db.update()
    assert db.read("MAGVAR")[2] is True  # the model wrote it old
    _write_as("xplane", "MAGVAR", -11.0)
    _write_as("xplane", "LAT", KSBA[0])
    _write_as("xplane", "LONG", KSBA[1])
    _write_as("xplane", "TRACK", 300.0)
    assert db.read("MAGVAR")[:1] + db.read("MAGVAR")[2:] == (-11.0, False, False, False, False)
    trackm, _, old, bad, fail, _ = db.read("TRACKM")
    assert trackm == pytest.approx(289.0)
    assert (old, bad, fail) == (False, False, False)


def test_standing_aside_leaves_another_writers_flags_alone(plugin):
    # The model never wrote MAGVAR, so the flags are the other writer's.
    db = plugin
    _write_as("netfix", "MAGVAR", -5.0)
    db.get_raw_item("MAGVAR").bad = True
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    assert db.read("MAGVAR")[3] is True
    assert db.get_raw_item("MAGVAR").writers == ["netfix"]


def test_the_shipped_function():
    with open(COMPUTE_YAML) as f:
        functions = cfg.from_yaml(f.read())["compute"]["functions"]
    assert [f for f in functions if f["output"] == "MAGVAR"] == [
        {"function": "magvar", "inputs": ["LAT", "LONG"], "output": "MAGVAR",
         "altitude": "TALT", "model_output": "MAGMODEL", "require_leader": False}
    ]


# MAGVAR2 (AER-7889): a newer model from a data pack overrides the built-in.

KSBA_V2 = 10.715  # deg east at KSBA from tests/magmodel_packs.variant_cof()


def _updater_root(home, root):
    """Record `root` as the data root in the updater's own config, the file
    makerplane-data's pyefis_data.config reads and its pack picker writes."""
    cfg_file = home / ".makerplane" / "pyefis" / "data.yaml"
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text("# MakerPlane navigation-data updater config.\nroot: {}\n".format(root))


def _pack_under(root):
    path = root / "magmodel" / "current" / "magmodel.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def looked_at_often(compute, monkeypatch):
    import fixgw.plugins.compute

    monkeypatch.setattr(fixgw.plugins.compute, "MAGMODEL_CHECK_S", 0.0)


@pytest.fixture
def pack_at(looked_at_often, home):
    """Where the updater would install a pack, under the root its config
    names, looked at on every position."""
    root = home.parent / "data"
    _updater_root(home, root)
    return _pack_under(root)


def _ksba(db):
    db.write("LAT", KSBA[0])
    db.write("LONG", KSBA[1])
    return db.read("MAGVAR")


def _magvar_logs(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("magvar:")]


def test_no_pack_is_the_built_in_model_and_says_so(compute, database, pack_at, caplog):
    caplog.set_level("INFO")
    assert _ksba(database)[0] == pytest.approx(-NOAA_KSBA, abs=0.01)
    status = compute.get_status()
    assert (status["MAGVAR model"], status["MAGVAR model source"]) == ("WMM2025", "built-in")
    assert status["MAGVAR model expired"] is False
    _ksba(database)
    assert _magvar_logs(caplog) == ["magvar: using WMM2025 (built-in, valid to 2030.0)"]
    item = database.get_raw_item("MAGMODEL")
    assert (item.value[0], item.writers, item.annunciate) == ("WMM2025 BUILTIN", ["compute"], False)


def test_a_newer_pack_supplies_magvar_and_says_so(compute, database, pack_at):
    make_pack(pack_at, cof=variant_cof())
    value, _, old, bad, fail, _ = _ksba(database)
    assert value == pytest.approx(-KSBA_V2, abs=0.01)
    assert (old, bad, fail) == (False, False, False)
    assert database.get_raw_item("MAGVAR").writers == ["compute"]
    status = compute.get_status()
    assert (status["MAGVAR model"], status["MAGVAR model source"]) == ("WMM2025v2", "pack")
    assert status["MAGVAR model pack"] == str(pack_at)
    assert database.read("MAGMODEL")[0] == "WMM2025v2 PACK"


# AER-7919: the data root is the updater's, read from its config, not a copy.

def test_a_root_moved_in_the_updaters_config_is_followed(compute, database, home, looked_at_often):
    # A data disk: the pack picker moved the root to the M.2 and wrote it to
    # data.yaml.  The pack is found there, not left behind on the built-in.
    root = home.parent / "m2" / "makerplane-data"
    _updater_root(home, root)
    pack = _pack_under(root)
    make_pack(pack, cof=variant_cof())
    assert _ksba(database)[0] == pytest.approx(-KSBA_V2, abs=0.01)
    status = compute.get_status()
    assert (status["MAGVAR model source"], status["MAGVAR model pack"]) == ("pack", str(pack))


def test_the_updaters_root_wins_over_the_default(compute, database, home, looked_at_often):
    # A pack left at the default root is not the updater's once its config
    # names another root: the updater no longer maintains it.
    make_pack(_pack_under(home / "makerplane-data"), cof=variant_cof())
    _updater_root(home, home.parent / "elsewhere")
    assert _ksba(database)[0] == pytest.approx(-NOAA_KSBA, abs=0.01)
    status = compute.get_status()
    assert status["MAGVAR model source"] == "built-in"
    assert status["MAGVAR model pack"] == "none at {}".format(
        home.parent / "elsewhere" / "magmodel" / "current" / "magmodel.json")


def test_with_no_updater_config_the_root_is_the_updaters_default(compute, database, home,
                                                                 looked_at_often):
    make_pack(_pack_under(home / "makerplane-data"), cof=variant_cof())
    assert _ksba(database)[0] == pytest.approx(-KSBA_V2, abs=0.01)


@pytest.mark.parametrize("text", ["root: [1, 2]\n", "root: {unclosed\n", "- a list\n", ""])
def test_an_updater_config_without_a_usable_root_gives_the_default(compute, database, home,
                                                                   looked_at_often, text):
    # As the updater itself reads it: never raises, a bad value is the default.
    make_pack(_pack_under(home / "makerplane-data"), cof=variant_cof())
    cfg_file = home / ".makerplane" / "pyefis" / "data.yaml"
    cfg_file.parent.mkdir(parents=True)
    cfg_file.write_text(text)
    assert _ksba(database)[0] == pytest.approx(-KSBA_V2, abs=0.01)


def test_a_root_moved_while_running_takes_over(compute, database, home, looked_at_often):
    old_root, new_root = home.parent / "sd", home.parent / "m2"
    _updater_root(home, old_root)
    make_pack(_pack_under(new_root), cof=variant_cof())
    assert _ksba(database)[0] == pytest.approx(-NOAA_KSBA, abs=0.01)
    _updater_root(home, new_root)
    assert _ksba(database)[0] == pytest.approx(-KSBA_V2, abs=0.01)


def test_a_pack_installed_while_running_takes_over(compute, database, pack_at):
    assert _ksba(database)[0] == pytest.approx(-NOAA_KSBA, abs=0.01)
    make_pack(pack_at, cof=variant_cof())
    assert _ksba(database)[0] == pytest.approx(-KSBA_V2, abs=0.01)
    assert database.read("MAGMODEL")[0] == "WMM2025v2 PACK"
    pack_at.unlink()  # and removed again: back to the built-in
    assert _ksba(database)[0] == pytest.approx(-NOAA_KSBA, abs=0.01)
    assert database.read("MAGMODEL")[0] == "WMM2025 BUILTIN"
    assert compute.get_status()["MAGVAR model source"] == "built-in"


def test_a_corrupted_pack_falls_back_with_one_log_line(compute, database, pack_at, caplog):
    make_pack(pack_at, cof=variant_cof())
    pack_at.write_bytes(pack_at.read_bytes()[:3000])
    caplog.set_level("INFO")
    for _ in range(5):
        value, _, _, bad, _, _ = _ksba(database)
        assert value == pytest.approx(-NOAA_KSBA, abs=0.01) and bad is False
    logs = _magvar_logs(caplog)
    assert len(logs) == 1, logs
    assert logs[0].startswith("magvar: using WMM2025 (built-in, valid to 2030.0); pack ")
    assert "refused (unreadable" in logs[0]
    assert compute.get_status()["MAGVAR model source"] == "built-in"


def test_a_model_past_its_dates_is_a_caution_not_a_lockout(compute, database, pack_at,
                                                          monkeypatch, caplog):
    # A bad MAGVAR takes the SVS off the display; an old model is a fraction
    # of a degree a year out, so it keeps MAGVAR good and says so instead.
    monkeypatch.setattr(magmodel, "decimal_year", lambda _t: 2031.5)
    caplog.set_level("INFO")
    for _ in range(3):
        value, _, old, bad, fail, _ = _ksba(database)
        assert (old, bad, fail) == (False, False, False)
    assert compute.get_status()["MAGVAR model expired"] is True
    item = database.get_raw_item("MAGMODEL")
    assert item.annunciate is True and item.value[3] is False  # a caution, not bad
    assert [m for m in _magvar_logs(caplog) if "expired" in m] == [
        "magvar: WMM2025 expired at 2030.0; MAGVAR still uses it"]


def test_magmodel_annunciates_only_while_the_model_is_past_its_dates(compute, database, pack_at,
                                                                     monkeypatch):
    _ksba(database)
    assert database.get_raw_item("MAGMODEL").annunciate is False
    monkeypatch.setattr(magmodel, "decimal_year", lambda _t: 2030.5)
    _ksba(database)
    assert database.get_raw_item("MAGMODEL").annunciate is True
    # A newer model arrives by pack: the caution clears with the switch.
    from tests.magmodel_packs import make_pack, variant_cof
    make_pack(pack_at, cof=variant_cof(name="WMM-2030", epoch="2030.0"))
    _ksba(database)
    item = database.get_raw_item("MAGMODEL")
    assert (item.value[0], item.annunciate) == ("WMM2030 PACK", False)


def test_magmodel_is_emptied_when_a_simulator_takes_over(compute, database, pack_at):
    _ksba(database)
    assert database.read("MAGMODEL")[0] == "WMM2025 BUILTIN"
    _write_as("xplane", "MAGVAR", -5.0)
    _ksba(database)
    assert database.read("MAGMODEL")[0] == ""
    assert database.get_raw_item("MAGMODEL").writers == ["compute"]


def test_magmodel_never_written_in_a_sim_session(plugin):
    db = plugin
    _write_as("xplane", "LAT", KSBA[0])
    _write_as("xplane", "LONG", KSBA[1])
    assert db.get_raw_item("MAGMODEL").writers == []
