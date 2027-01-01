# FUELC2 (AER-8023, fix-gateway#478): the fuel computer FIX key contract,
# database/fuel.yaml, from doc/fuel_computer.md section 1 as ratified in
# MAOS-DESIGN roadmap section 9.1 (Bill, AER-7686, 2026-12-10). The `database`
# fixture loads the shipped database.yaml, so every test here reads the keys
# as the default configuration defines them. Each key's writers.yaml row
# names its writer, or, in `no_writer`, the row that adds it (FUELC3 added
# the fuel plugin, FUELC6 its stage 2, FUELRING2 the basis key FUELEST).
# doc/fuel_keys.md is the contract in prose; a test keeps its table and the
# yaml in step.
import os
import re
import sys
from pathlib import Path

import pytest
import yaml

YAML = Path("src/fixgw/config/database/fuel.yaml")
DOC = Path("doc/fuel_keys.md")
REGISTER = Path("src/fixgw/database/writers.yaml")

sys.path.insert(0, os.path.abspath("tools"))
import check_key_writers as ckw  # noqa: E402

# key: (type, min, max, units, initial, tol, the row that adds its writer)
STAGE1 = {
    "FUELFT": ("float", 0.0, 200.0, "gal/hr", 0.0, 2000, "FUELC3"),
    "FUELUSED": ("float", 0.0, 999.9, "gal", 0.0, 2000, "FUELC3"),
    "FUELREM": ("float", 0.0, 999.9, "gal", 0.0, 2000, "FUELC3"),
    "ENDUR": ("int", 0, 86400, "s", 0, 2000, "FUELC3"),
    "FUELDIFF": ("float", -999.9, 999.9, "gal", 0.0, 2000, "FUELC3"),
    "FUELSTAT": ("int", 0, 7, "", 0, 2000, "FUELC3"),
    "FUELCMD": ("str", None, None, "", "", 0, "FUELC4"),
    "FUELCMDACK": ("int", -2147483648, 2147483647, "", 0, 0, "FUELC3"),
    "FUELMSG": ("str", None, None, "", "", 0, "FUELC3"),
    "FUELREMX": ("float", 0.0, 999.9, "gal", 0.0, 2000, "FUELC8"),
}
STAGE2 = {
    "FUELEST": ("int", 0, 15, "", 8, 2000, "FUELRING2"),
    "FUELRNG": ("float", 0.0, 9999.9, "nM", 0.0, 2000, "FUELC6"),
    "FUELDEST": ("float", -999.9, 999.9, "gal", 0.0, 2000, "FUELC6"),
}
# FUELMM4 (fix-gateway#586): CAS's two fuel-computer lines, their own block.
FUELMM4 = {
    "FUELDISAG": ("bool", None, None, "", False, 2000, "FUELMM4"),
    "FUELLOADHI": ("bool", None, None, "", False, 0, "FUELMM4"),
}
# FUELMM7 (fix-gateway#589): CAS's FUEL LOAD NOT SET, its own block.
FUELMM7 = {
    "FUELNOLOAD": ("bool", None, None, "", False, 2000, "FUELMM7"),
}
CONTRACT = {**STAGE1, **STAGE2, **FUELMM4, **FUELMM7}
WRITER = {"FUELC3": "fuel plugin", "FUELC4": "panel", "FUELC6": "fuel plugin",
          "FUELC8": "external fuel computer", "FUELMM4": "fuel plugin",
          "FUELMM7": "fuel plugin", "FUELRING2": "fuel plugin"}


def yaml_items():
    return yaml.safe_load(YAML.read_text())["items"]


def test_fuel_yaml_defines_exactly_the_contract():
    keys = [item["key"] for item in yaml_items()]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(CONTRACT)


def test_fuel_yaml_is_included_before_custom_yaml():
    lines = Path("src/fixgw/config/database.yaml").read_text().splitlines()
    assert lines.index("- include: database/fuel.yaml") < lines.index(
        "- include: database/custom.yaml")


@pytest.mark.parametrize("key", sorted(CONTRACT))
def test_key_loads_with_its_type_range_units_and_default(database, key):
    typestring, minval, maxval, units, initial, tol, _ = CONTRACT[key]
    item = database.get_raw_item(key)
    assert item.typestring == typestring
    if typestring in ("int", "float"):
        assert (item.min, item.max) == (minval, maxval)
    assert item.units == units
    assert item.tol == tol
    value = database.read(key)[0]
    assert value == initial and type(value) is type(initial)
    assert item.written is False


# Frozen decision (e): no alert, threshold or reserve belongs to this block,
# so no key carries the warning or alarm aux FUELQT has. FUELMM4's alert
# keys are bools; their magnitude and time are connections/fuel.yaml's.
def test_no_key_carries_an_alert_aux():
    for item in yaml_items():
        assert not set(item.get("aux") or []) & {"lowWarn", "lowAlarm", "highWarn",
                                                  "highAlarm"}, item["key"]


# The tanks are unchanged (frozen decision (c)): the block adds keys and
# redefines none, and the tank keys load as misc.yaml defines them.
def test_the_tank_and_flow_keys_are_used_not_redefined(database):
    keys = {item["key"] for item in yaml_items()}
    assert not {"FUELQT", "FUELQ1", "FUELF1"} & keys
    assert database.get_raw_item("FUELQT").units == "gal"
    assert database.get_raw_item("FUELF1").units == "gal/hr"


# FUELC3 (fix-gateway#479) added the fuel plugin as the writer of its stage 1
# keys, FUELC6 (fix-gateway#481) of FUELRNG and FUELDEST, FUELMM4 of its
# keys, FUELMM7 of FUELNOLOAD, and FUELRING2 (fix-gateway#680) of FUELEST;
# FUELC4 (pyEfis#814) landed FUELCMD's; every other key still names the row
# that adds its writer.
LANDED = {"FUELC3": "fuel", "FUELC6": "fuel", "FUELMM4": "fuel", "FUELMM7": "fuel",
          "FUELRING2": "fuel"}
# FUELC4 (pyEfis#814) landed FUELCMD's writer on the panel: the pyEfis module
# that writes it, which pyEfis's own writer check holds to this list.
PANEL_LANDED = {"FUELC4": ["pyefis/instruments/fuel_computer"]}


def test_every_key_is_registered_with_its_writer_or_the_row_that_adds_it():
    reg = yaml.safe_load(REGISTER.read_text())
    for key, spec in CONTRACT.items():
        e = reg[key]
        assert e["units"] == spec[3], key
        if spec[6] in LANDED:
            assert e["writers"] == [LANDED[spec[6]]], key
            assert "no_writer" not in e, key
            continue
        if spec[6] in PANEL_LANDED:
            assert e["pyefis"] == PANEL_LANDED[spec[6]], key
            assert "no_writer" not in e, key
            continue
        assert not any(e.get(f) for f in ckw.REGISTER_LISTS), key
        assert e["no_writer"].startswith(spec[6] + " "), key


# The grant: FUELCMD is a command channel arbitrated by seq, granted to the
# panel alone, as FPLCMD is. A second head is a ruling.
def test_fuelcmd_is_a_closed_command_channel_for_the_panel():
    assert ckw.COMMAND_KEYS["FUELCMD"] == (ckw.PANEL,)
    reg = yaml.safe_load(REGISTER.read_text())
    assert reg["FUELCMD"]["kind"] == "command"
    panel = reg["FUELCMD"]
    assert ckw.granted_command("FUELCMD", panel)
    tessera = dict(panel, writers=["tessera"])
    assert ckw.check_settings({"FUELCMD": tessera}) == [
        "FUELCMD: tessera writes a command channel that grants only pyefis; a new writer "
        "needs its own ruling (roadmap 9.1(c)), then a change to COMMAND_KEYS in "
        "tools/check_key_writers.py"]


def test_the_writer_check_passes_with_the_fuel_keys():
    fails = [f for group in ckw.run_checks(ckw.ROOT) for f in group]
    assert not fails, "\n".join(fails)


def doc_rows():
    rows = {}
    for line in DOC.read_text().splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) == 8 and re.fullmatch(r"`[A-Z]+`", cells[0]):
            key, typestring, units, _range, initial, tol, writer, _ = cells
            key = key.strip("`")
            assert key not in rows, key + " has two rows in the doc"
            rows[key] = (typestring, units, initial, int(tol), writer)
    return rows


def test_doc_table_matches_the_yaml():
    rows = doc_rows()
    assert set(rows) == set(CONTRACT)
    for key, (typestring, _min, _max, units, initial, tol, row) in CONTRACT.items():
        doc_type, doc_units, doc_initial, doc_tol, writer = rows[key]
        assert doc_type == typestring, key
        assert doc_units == (units or "-"), key
        assert doc_initial == ('""' if initial == "" else str(initial)), key
        assert doc_tol == tol, key
        assert writer == "%s (%s)" % (WRITER[row], row), key


# The keys ship in their own database file so an update delivers them (G39's
# pattern, as test_autopilot_keys.py does for AFC1). Reproduce an install from
# before FUELC2 -- an unedited (timestamp-stamped) database.yaml with no fuel
# include and no fuel.yaml -- run the real update, and load the result.
def test_update_delivers_fuel_keys_to_an_install_without_them(tmp_path):
    import fixgw.database as database
    import fixgw.server as server

    root = tmp_path / "makerplane" / "fixgw"
    server.create_config_dir(str(root))
    config = root / "config"
    (config / "database" / "fuel.yaml").unlink()
    dbyaml = config / "database.yaml"
    dbyaml.write_text(dbyaml.read_text().replace("- include: database/fuel.yaml\n", ""))
    server.os.utime(dbyaml, (350039106.789, 350039106.789))

    database.init(str(dbyaml))
    assert "FUELREM" not in database.listkeys()

    server.create_config_dir(str(root))
    database.init(str(dbyaml))
    assert set(CONTRACT) <= set(database.listkeys())
    assert database.get_raw_item("FUELCMD").tol == 0
