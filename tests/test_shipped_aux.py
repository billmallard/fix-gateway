"""An aux value the package ships is not the owner's (STALLPROF1, AER-8909).

default.ini sets IAS.Vs 45 and Vne 140 so the airspeed tape has arcs, but
they are no one's airplane, and a limit may not rest on them. The database
marks an aux a shipped default while it holds what the package's own copy of
its init file says; ``db_item.owner_aux`` reads None for it.
"""

from pathlib import Path

DEFAULT_INI = "{CONFIG}/init_data/default.ini"


def write_ini(path, text):
    path.write_text(text)
    return str(path)


def test_the_shipped_file_as_shipped_sets_no_owner_value(database):
    shipped = database.shipped_init_file(DEFAULT_INI)
    assert shipped and shipped.endswith("init_data/default.ini")
    database.load_init_file(shipped, shipped=shipped)
    ias = database.get_raw_item("IAS")
    assert ias.aux["Vs"] == 45.0 and ias.aux["Vne"] == 140.0
    for name in ("Vs", "Vs0", "Vne"):
        assert ias.owner_aux(name) is None, name


def test_an_edited_line_in_a_shipped_file_is_the_owners(database, tmp_path):
    shipped = database.shipped_init_file(DEFAULT_INI)
    text = Path(shipped).read_text().replace("IAS.Vs = 45.0", "IAS.Vs = 65")
    database.load_init_file(write_ini(tmp_path / "default.ini", text), shipped=shipped)
    ias = database.get_raw_item("IAS")
    assert ias.owner_aux("Vs") == 65.0
    assert ias.owner_aux("Vne") is None, "the line not edited is still the package's"


def test_a_file_the_package_does_not_ship_is_the_owners(database, tmp_path):
    shipped = database.shipped_init_file(DEFAULT_INI)
    database.load_init_file(shipped, shipped=shipped)
    # The configurator's aircraft.ini, loaded after default.ini; the same
    # number as the package's still counts, since the owner entered it.
    ini = write_ini(tmp_path / "aircraft.ini", "IAS.Vs = 45\nIAS.Vne = 205\n")
    assert database.shipped_init_file("{CONFIG}/init_data/aircraft.ini") is None
    database.load_init_file(ini, shipped=None)
    ias = database.get_raw_item("IAS")
    assert ias.owner_aux("Vs") == 45.0 and ias.owner_aux("Vne") == 205.0
    assert ias.owner_aux("Vs0") is None


def test_a_later_write_is_the_owners(database):
    shipped = database.shipped_init_file(DEFAULT_INI)
    database.load_init_file(shipped, shipped=shipped)
    database.write("IAS.Vs", 61.0)
    assert database.get_raw_item("IAS").owner_aux("Vs") == 61.0


def test_with_no_shipped_copy_named_every_value_counts(database):
    # The old call, as makerplane-data's dry run makes it.
    database.load_init_file(database.shipped_init_file(DEFAULT_INI))
    assert database.get_raw_item("IAS").owner_aux("Vs") == 45.0


def test_a_file_outside_the_config_dirs_has_no_shipped_copy(database, tmp_path):
    ini = write_ini(tmp_path / "default.ini", "IAS.Vs = 45.0\n")
    assert database.shipped_init_file(ini) is None
    assert database.shipped_init_file(ini, str(tmp_path / "config")) is None
    assert database.shipped_init_file("{CONFIG}/init_data/no_such.ini") is None


def user_config(tmp_path):
    """A config directory as create_config_dir leaves it: default.ini as
    the package ships it."""
    d = tmp_path / "config" / "init_data"
    d.mkdir(parents=True)
    shipped = database_module().shipped_init_file(DEFAULT_INI)
    (d / "default.ini").write_text(Path(shipped).read_text())
    return tmp_path / "config", shipped


def database_module():
    import fixgw.database
    return fixgw.database


def test_a_path_under_the_config_dir_finds_its_shipped_copy(database, tmp_path):
    # Review on AER-8937, R2: default.yaml may name the file by path. The
    # package's copy is found from where it resolves to, however it is spelt.
    config, shipped = user_config(tmp_path)
    for name in (str(config / "init_data" / "default.ini"),
                 str(config / "init_data" / ".." / "init_data" / "default.ini")):
        assert database.shipped_init_file(name, str(config)) == shipped, name
    # The package's own directory, named by path, is its own copy.
    assert database.shipped_init_file(shipped) == shipped
    database.load_init_file(str(config / "init_data" / "default.ini"),
                            shipped=database.shipped_init_file(
                                str(config / "init_data" / "default.ini"), str(config)))
    ias = database.get_raw_item("IAS")
    for name in ("Vs", "Vs0", "Vne"):
        assert ias.owner_aux(name) is None, name


def test_the_server_finds_the_shipped_copy_for_a_path(tmp_path, monkeypatch, caplog):
    import argparse
    import logging
    from unittest.mock import MagicMock, patch

    import fixgw.server as server

    saved = (server.config_path, server.preferences, server.plugin_mods,
             server.plugins, server.log, server.quorum.leader)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    import shutil
    shipped = database_module().shipped_init_file(DEFAULT_INI)
    config = tmp_path / "config"
    shutil.copytree("src/fixgw/config", config)
    src = config
    absolute = str(config / "init_data" / "default.ini")
    elsewhere = write_ini(tmp_path / "aircraft.ini", "IAS.Vs = 65\n")
    text = (src / "default.yaml").read_text()
    text = text.replace('"{CONFIG}/init_data/default.ini"', '"%s"' % absolute)
    text = text.replace('   - "{CONFIG}/init_data/tires.ini"\n', '   - "%s"\n' % elsewhere)
    text = text.replace('   - "{CONFIG}/init_data/custom.ini"\n', "")
    (config / "default.yaml").write_text(text)
    args = argparse.Namespace(
        debug=False, verbose=False, daemonize=True,
        config_file=open(config / "default.yaml"), log_config=None,
        playback_start_time=None,
    )
    try:
        with (
            patch.object(argparse.ArgumentParser, "parse_known_args", return_value=(args, [])),
            patch("fixgw.server.database.init"),
            patch("fixgw.server.database.load_init_file") as load,
            patch("fixgw.server.load_plugin"),
            patch("fixgw.server.status.initialize"),
            patch("fixgw.server.logging.config.dictConfig"),
        ):
            server.main_setup()
    finally:
        args.config_file.close()
        (server.config_path, server.preferences, server.plugin_mods,
         server.plugins, server.log, server.quorum.leader) = saved
    calls = {c.args[0]: c.kwargs.get("shipped") for c in load.call_args_list}
    assert calls[absolute] == shipped
    assert calls[elsewhere] is None


def test_the_shipped_airspeed_lines_are_pinned():
    # Review on AER-8937, N3: an owner's edited default.ini, which the
    # auto-refresh leaves alone, still holds these numbers. A release that
    # changes one would turn that old shipped number into the owner's, a
    # limit. Change them only on purpose, with a migration for edited copies.
    text = Path("src/fixgw/config/init_data/default.ini").read_text().splitlines()
    for line in ("IAS.Vs = 45.0", "IAS.Vs0 = 40", "IAS.Vne = 140"):
        assert line in text, line
