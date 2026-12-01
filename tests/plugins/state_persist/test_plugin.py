"""Tests for fixgw.plugins.state_persist configuration handling."""

import json
import time

import yaml

import fixgw.plugins.state_persist as state_persist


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
        deadline = time.monotonic() + 3.0
        while database.read("MAPDCLTR")[0] != 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert database.read("MAPDCLTR")[0] == 2
        # And a level set after the restore is saved back.
        database.write("MAPDCLTR", 3)
        deadline = time.monotonic() + 3.0
        while json.loads(state_file.read_text()).get("MAPDCLTR") != 3 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert json.loads(state_file.read_text())["MAPDCLTR"] == 3
    finally:
        pl.stop()
