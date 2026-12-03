# CYL3 (AER-7232): config-pull sets c in database/variables.yaml to the
# aircraft's cylinder count, so a 4-cylinder O-320 drops c from the shipped 6
# to 4 and CHT15/CHT16 leave the database.  An engine monitor still reports
# six: a plugin's write to a slot past c is dropped and logged once.  The init
# file loader still refuses a key the database lacks, because config-pull's
# dry run runs load_init_file to refuse a bad aircraft.ini.

import importlib
import logging
import shutil
import time

import pytest

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.plugins.grand_rapids_eis as eis
from tests.plugins.grand_rapids_eis.test_grand_rapids_eis import FakeSerial, frame_4000


@pytest.fixture
def four_cylinders(tmp_path):
    config = tmp_path / "config"
    shutil.copytree("src/fixgw/config", config)
    variables = config / "database" / "variables.yaml"
    text = variables.read_text()
    assert "  c: 6 " in text
    variables.write_text(text.replace("  c: 6 ", "  c: 4 ", 1))
    importlib.reload(database)
    database.init(str(config / "database.yaml"))
    deadline = time.time() + 5
    while "ZZLOADER" not in database.listkeys() and time.time() < deadline:
        time.sleep(0.01)
    yield config
    database._stop_update_thread()


class Parent(plugin.PluginBase):
    def __init__(self):
        super().__init__("grand_rapids_eis", {"port": "/dev/eis", "model": 4000}, {})


def dropped(caplog):
    return [r.getMessage() for r in caplog.records if "past the configured cylinder count" in r.getMessage()]


def test_the_database_has_four_cylinders(four_cylinders):
    keys = database.listkeys()
    assert {"CHT11", "CHT14", "EGT14"} <= set(keys)
    assert "CHT15" not in keys and "EGT16" not in keys


def test_grand_rapids_eis_six_cylinder_frame_on_a_four_cylinder_database(four_cylinders, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(eis.serial, "Serial", lambda *_a, **_k: FakeSerial([frame_4000(), frame_4000()]))
    parent = Parent()
    thread = eis.MainThread(parent)
    passes = []

    def db_write(key, value):
        plugin.PluginBase.db_write(parent, key, value)
        if key == "H2OT1":
            passes.append(key)
            thread.getout = len(passes) == 2

    parent.db_write = db_write
    thread.run()

    assert len(passes) == 2  # both frames ran to the end, past CHT15
    assert database.read("CHT14")[0] == 100
    assert database.read("EGT14")[0] == 500
    assert sorted(dropped(caplog)) == sorted(
        "{}1{} is past the configured cylinder count (c: 4); writes to it are dropped".format(k, n)
        for k in ("CHT", "EGT") for n in (5, 6)
    )


def test_a_plugin_write_to_cht15_is_dropped_and_logged_once(four_cylinders, caplog):
    caplog.set_level(logging.WARNING)
    p = Parent()
    for v in (180.0, 181.0, 182.0):
        p.db_write("CHT15", v)
    p.db_write("CHT15.Max", 260.0)
    assert dropped(caplog) == [
        "CHT15 is past the configured cylinder count (c: 4); writes to it are dropped"
    ]


@pytest.mark.parametrize("key", ["CHT", "CHT1", "CHT25", "TACH9", "NOSUCHKEY", "CHT11.noSuchAux"])
def test_any_other_missing_key_still_raises(four_cylinders, key):
    # CHT25 would be a second engine, and e: 1: a wrong key, not a smaller one.
    with pytest.raises(KeyError):
        Parent().db_write(key, 1.0)


def test_write_itself_still_raises_on_cht15(four_cylinders):
    with pytest.raises(KeyError):
        database.write("CHT15", 180.0)


def test_an_init_file_naming_cht15_still_fails_to_load(four_cylinders, tmp_path):
    ini = tmp_path / "aircraft.ini"
    ini.write_text("CHT14.highAlarm = 220\nCHT15.highAlarm = 220\n")
    with pytest.raises(KeyError):
        database.load_init_file(str(ini))


def test_the_shipped_init_file_loads_on_four_cylinders(four_cylinders):
    database.load_init_file(str(four_cylinders / "init_data" / "default.ini"))
    assert "CHT15" not in database.listkeys()
