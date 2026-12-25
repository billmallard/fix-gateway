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


def test_only_config_relative_names_have_a_shipped_copy(database):
    assert database.shipped_init_file("/etc/fixgw/default.ini") is None
    assert database.shipped_init_file("{CONFIG}/init_data/no_such.ini") is None
