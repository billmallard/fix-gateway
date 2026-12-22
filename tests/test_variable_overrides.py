"""Database variables from preferences.yaml.custom (AER-7360, for AUD3).

The configurator's config-pull sets a count (the audio panel's headset
stations, the cylinders) for an installation.  Writing it into the device's
database/variables.yaml edits a shipped file, and the gateway never updates
an edited shipped file again (server.create_config_dir keeps only unedited
copies current), so every later change to variables.yaml would stop reaching
that device.  A top-level `variables:` in preferences.yaml.custom overrides
variables.yaml by name instead."""

import argparse
import importlib
import logging
import shutil
from unittest.mock import MagicMock, patch

import pytest

import fixgw.database as database
import fixgw.server as server

DB = "src/fixgw/config/database.yaml"
CONFIG = "src/fixgw/config"


@pytest.fixture
def fresh():
    importlib.reload(database)
    yield database
    importlib.reload(database)


def keys(db):
    return set(db.listkeys())


def test_without_overrides_the_file_rules(fresh):
    fresh.init(DB)
    assert fresh.variables["c"] == 6
    assert "CHT16" in keys(fresh)


def test_an_override_changes_the_count_the_keys_expand_to(fresh):
    fresh.init(DB, overrides={"c": 4})
    assert fresh.variables["c"] == 4
    assert "CHT14" in keys(fresh) and "CHT15" not in keys(fresh)
    # The other counts are the file's.
    assert fresh.variables["e"] == 1


def test_an_override_of_a_count_the_file_lacks_is_taken_and_warned(fresh, caplog):
    with caplog.at_level(logging.WARNING, logger="database"):
        fresh.init(DB, overrides={"q": 2})
    assert fresh.variables["q"] == 2
    assert any("q = 2" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


@pytest.mark.parametrize("bad", ["six", -1, 4.5, "4.5", True, None, [4]])
def test_a_bad_value_is_refused_and_the_file_stands(fresh, caplog, bad):
    with caplog.at_level(logging.ERROR, logger="database"):
        fresh.init(DB, overrides={"c": bad})
    assert fresh.variables["c"] == 6
    assert "CHT16" in keys(fresh)
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_a_string_of_digits_is_a_count(fresh):
    fresh.init(DB, overrides={"c": "4"})
    assert fresh.variables["c"] == 4


def test_overrides_that_are_not_a_mapping_are_ignored(fresh, caplog):
    with caplog.at_level(logging.ERROR, logger="database"):
        fresh.init(DB, overrides=["c", 4])
    assert fresh.variables["c"] == 6
    assert any("mapping" in r.getMessage() for r in caplog.records)


def test_an_init_file_expands_on_the_overridden_count(fresh, tmp_path):
    # load_init_file expands CHTec on the database's variables, so an
    # aircraft.ini limit on every cylinder follows the override too.
    fresh.init(DB, overrides={"c": 4})
    ini = tmp_path / "a.ini"
    ini.write_text("CHTec.highAlarm = 222\n")
    fresh.load_init_file(str(ini))
    assert fresh.read("CHT14.highAlarm") == 222


# ---- the server passes preferences.yaml.custom's variables ----------------

@pytest.fixture
def reset_server_globals(monkeypatch):
    saved = (server.config_path, server.preferences, server.plugin_mods,
             server.plugins, server.log, server.quorum.leader)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    yield
    (server.config_path, server.preferences, server.plugin_mods,
     server.plugins, server.log, server.quorum.leader) = saved


def database_init_call(tmp_path, custom):
    config_dir = tmp_path / "config"
    shutil.copytree(CONFIG, config_dir)
    (config_dir / "preferences.yaml.custom").write_text(custom)
    args = argparse.Namespace(
        debug=False, verbose=False, daemonize=True,
        config_file=open(config_dir / "default.yaml"), log_config=None,
        playback_start_time=None,
    )
    with (
        patch.object(argparse.ArgumentParser, "parse_known_args", return_value=(args, [])),
        patch("fixgw.server.database.init") as init,
        patch("fixgw.server.database.write"),
        patch("fixgw.server.load_plugin"),
        patch("fixgw.server.status.initialize"),
        patch("fixgw.server.logging.getLogger", return_value=MagicMock()),
        patch("fixgw.server.logging.config.dictConfig"),
    ):
        server.main_setup()
    return init.call_args


def test_the_server_passes_the_custom_variables(tmp_path, reset_server_globals):
    call = database_init_call(tmp_path, "variables:\n  c: 4\n")
    assert call.kwargs["overrides"] == {"c": 4}


def test_with_no_custom_variables_the_server_passes_none(tmp_path, reset_server_globals):
    call = database_init_call(tmp_path, "{}\n")
    assert call.kwargs["overrides"] is None



def test_an_empty_preferences_file_is_no_overrides(reset_server_globals, monkeypatch):
    monkeypatch.setattr(server.plugin, "preferences", {})     # main_setup sets it to {}
    # tests/config/minimal.yaml has an empty preferences.yaml, which loads as
    # {} (it loaded as None before cfg.load_file); the gateway must still
    # start (test_process.py runs it for real).
    args = argparse.Namespace(
        debug=False, verbose=False, daemonize=True,
        config_file=open("tests/config/minimal.yaml"), log_config=None,
        playback_start_time=None,
    )
    with (
        patch.object(argparse.ArgumentParser, "parse_known_args", return_value=(args, [])),
        patch("fixgw.server.database.init") as init,
        patch("fixgw.server.database.write"),
        patch("fixgw.server.load_plugin"),
        patch("fixgw.server.status.initialize"),
        patch("fixgw.server.logging.getLogger", return_value=MagicMock()),
        patch("fixgw.server.logging.config.dictConfig"),
    ):
        server.main_setup()
    assert server.preferences == {}
    assert init.call_args.kwargs["overrides"] is None
