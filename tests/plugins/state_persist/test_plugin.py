"""Tests for fixgw.plugins.state_persist configuration handling."""

import json

import yaml

import fixgw.plugins.state_persist as state_persist
from tests.waiting import wait_until


def test_state_file_config_placeholder_resolves_under_the_config_directory(database, tmp_path, monkeypatch):
    # fix-gateway#129 (G64): connections/state_persist.yaml documents
    # `state_file: "{CONFIG}/persist_state.json"` as the default. Uncommented
    # as shown, it must read and write in the config directory, not in a
    # literal ./{CONFIG}/ directory under the working directory.
    monkeypatch.chdir(tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    state_file = config_dir / "x.json"
    state_file.write_text(json.dumps({"NAVSRC": 2}))

    config = {
        "CONFIGPATH": str(config_dir),
        "state_file": "{CONFIG}/x.json",
        "keys": ["NAVSRC"],
        "restore_delay": 0.0,
    }
    pl = state_persist.Plugin("state_persist", config, {})

    assert pl.thread.path == str(state_file)
    assert pl.thread._to_restore == {"NAVSRC": 2}

    pl.thread.state["NAVSRC"] = 1
    pl.thread.dirty = True
    pl.thread._flush()
    assert json.loads(state_file.read_text()) == {"NAVSRC": 1}
    assert not (tmp_path / "{CONFIG}").exists()


def test_a_saved_declutter_level_is_restored_at_start(database, tmp_path):
    # DCLTR2 (CAP-217): the shipped connection lists MAPDCLTR, so the map's
    # declutter level the pilot left survives a restart on every head.
    with open("src/fixgw/config/connections/state_persist.yaml") as f:
        keys = yaml.safe_load(f)["state_persist"]["keys"]
    assert "MAPDCLTR" in keys
    state_file = tmp_path / "persist_state.json"
    state_file.write_text(json.dumps({"MAPDCLTR": 2}))
    assert database.read("MAPDCLTR")[0] == 0  # the database's initial level

    pl = state_persist.Plugin(
        "state_persist",
        {"state_file": str(state_file), "keys": keys, "restore_delay": 0.0},
        {},
    )
    pl.run()
    try:
        wait_until(lambda: database.read("MAPDCLTR")[0] == 2, timeout=3.0)
        assert database.read("MAPDCLTR")[0] == 2
        # And a level set after the restore is saved back.
        database.write("MAPDCLTR", 3)
        wait_until(lambda: json.loads(state_file.read_text()).get("MAPDCLTR") == 3, timeout=3.0)
        assert json.loads(state_file.read_text())["MAPDCLTR"] == 3
    finally:
        pl.stop()


MAP_LAYER_KEYS = ["MAPAIRPORTS", "MAPAIRSPACE", "MAPFIXES", "MAPNAVAIDS", "MAPAIRWAYS", "MAPROADS", "MAPRIVERS",
                  "MAPGLIDE"]


def test_shipped_config_restores_the_map_layer_keys_at_start(database, tmp_path):
    # DCLTR8 (fix-gateway#362): each map layer's toggle is a shared bool key,
    # and a layer the pilot turned off stays off after a restart.  Start from
    # the shipped connections/state_persist.yaml, save every layer flipped from
    # its catalog initial, and check the restore lands each saved value.
    import fixgw.database as fixdatabase

    with open("src/fixgw/config/connections/state_persist.yaml") as f:
        shipped = yaml.safe_load(f)["state_persist"]
    assert set(MAP_LAYER_KEYS) <= set(shipped["keys"])

    initial = {k: fixdatabase.read(k)[0] for k in MAP_LAYER_KEYS}
    assert initial == {"MAPAIRPORTS": True, "MAPAIRSPACE": True, "MAPFIXES": False, "MAPNAVAIDS": True,
                       "MAPAIRWAYS": False, "MAPROADS": True, "MAPRIVERS": True, "MAPGLIDE": False}
    saved = {k: not v for k, v in initial.items()}
    state_file = tmp_path / "persist_state.json"
    state_file.write_text(json.dumps(saved))

    config = dict(shipped, CONFIGPATH=str(tmp_path), restore_delay=0.0)
    pl = state_persist.Plugin("state_persist", config, {})
    pl.thread._restore()

    assert {k: fixdatabase.read(k)[0] for k in MAP_LAYER_KEYS} == saved

    # A toggle after the restore is saved back for the next start.
    fixdatabase.write("MAPFIXES", False)
    pl.thread._flush()
    assert json.loads(state_file.read_text())["MAPFIXES"] is False


MAP_CONTROL_INITIAL = {"MAPSTYLE": 0, "MAPRADAR": False, "MAPMETAR": False, "MAPTRAFFIC": True}


def test_shipped_config_restores_the_map_style_and_weather_keys_at_start(database, tmp_path):
    # MAPCTL1 (fix-gateway#413): the map style and the radar, METAR and
    # traffic toggles survive a restart as the DCLTR8 layer keys do.  Save
    # each one changed from its catalog initial, restore from the shipped
    # config, and check a later change is saved back.
    import fixgw.database as fixdatabase

    with open("src/fixgw/config/connections/state_persist.yaml") as f:
        shipped = yaml.safe_load(f)["state_persist"]
    assert set(MAP_CONTROL_INITIAL) <= set(shipped["keys"])

    assert {k: fixdatabase.read(k)[0] for k in MAP_CONTROL_INITIAL} == MAP_CONTROL_INITIAL
    saved = {"MAPSTYLE": 1, "MAPRADAR": True, "MAPMETAR": True, "MAPTRAFFIC": False}
    state_file = tmp_path / "persist_state.json"
    state_file.write_text(json.dumps(saved))

    config = dict(shipped, CONFIGPATH=str(tmp_path), restore_delay=0.0)
    pl = state_persist.Plugin("state_persist", config, {})
    pl.thread._restore()

    assert {k: fixdatabase.read(k)[0] for k in MAP_CONTROL_INITIAL} == saved

    fixdatabase.write("MAPSTYLE", 0)
    fixdatabase.write("MAPTRAFFIC", True)
    pl.thread._flush()
    on_disk = json.loads(state_file.read_text())
    assert (on_disk["MAPSTYLE"], on_disk["MAPTRAFFIC"]) == (0, True)
