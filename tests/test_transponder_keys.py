# XPDR1 (AER-8407, fix-gateway#604): the transponder FIX key contract,
# database/transponder.yaml, from doc/transponder_control_spec.md section 4
# as Architecture passed it on AER-8341 (2026-12-17). The `database` fixture
# loads the shipped database.yaml, so every test here reads the keys as the
# default configuration defines them. doc/transponder_keys.md is the live key
# table; a test keeps it and the yaml in step.
import os
import re
import sys
from pathlib import Path

import yaml

YAML = Path("src/fixgw/config/database/transponder.yaml")
DATABASE = Path("src/fixgw/config/database.yaml")
DOC = Path("doc/transponder_keys.md")
REGISTER = Path("src/fixgw/database/writers.yaml")

sys.path.insert(0, os.path.abspath("tools"))
import check_key_writers as ckw  # noqa: E402

# key: (type, min, max, units, initial, tol)
CONTRACT = {
    "XPDRCODE": ("int", 0, 7777, "", 0, 2000),
    "XPDRMODE": ("int", 0, 5, "", 0, 2000),
    "XPDRREPLY": ("bool", None, None, "", False, 2000),
    "XPDRIDENT": ("bool", None, None, "", False, 2000),
    "XPDRALT": ("int", -1000, 126700, "ft", 0, 2000),
    "XPDRADSB": ("bool", None, None, "", False, 2000),
    "XPDRFLTID": ("str", None, None, "", "", 2000),
    "XPDRSPECIAL": ("int", 0, 4, "", 0, 2000),
    "XPDRCMD": ("str", None, None, "", "", 0),
}


def test_transponder_yaml_defines_exactly_the_contract():
    keys = [item["key"] for item in yaml.safe_load(YAML.read_text())["items"]]
    assert sorted(keys) == sorted(CONTRACT)


def test_transponder_yaml_is_included_before_custom_yaml():
    text = DATABASE.read_text()
    assert text.index("database/transponder.yaml") < text.index("database/custom.yaml")


def test_keys_load_with_their_type_range_units_and_default(database):
    for key, (typestring, lo, hi, units, initial, tol) in CONTRACT.items():
        item = database.get_raw_item(key)
        assert item.typestring == typestring, key
        if typestring == "int":
            assert (item.min, item.max) == (lo, hi), key
        assert item.units == units, key
        assert item.tol == tol, key
        value = database.read(key)[0]
        assert value == initial and type(value) is type(initial), key
    xpdr = {k for k in database.listkeys() if k.startswith("XPDR")}
    assert xpdr == set(CONTRACT)
    # Architecture, AER-8341: the VFR code is the adapter's configuration.
    assert "XPDRVFRCODE" not in xpdr


def test_no_key_carries_an_alert_aux():
    for item in yaml.safe_load(YAML.read_text())["items"]:
        assert not item.get("aux"), item["key"]


def test_every_key_is_registered_as_the_contract_says():
    reg = yaml.safe_load(REGISTER.read_text())
    # canfix is the one writer of every reported key when the transponder is
    # on CAN (XPDR6); X-Plane is the sim writer of what it reports.
    for key in ("XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRFLTID"):
        assert reg[key]["sim"] == ["xplane"], key
        assert reg[key]["writers"] == ["canfix"], key
    for key in ("XPDRALT", "XPDRADSB"):
        assert reg[key]["writers"] == ["canfix"], key
        assert not reg[key].get("sim"), key
        assert "no_writer" not in reg[key], key
    assert reg["XPDRSPECIAL"]["writers"] == ["compute"]
    assert reg["XPDRCMD"]["kind"] == "command"
    assert ckw.COMMAND_KEYS["XPDRCMD"] == (ckw.PANEL, "tessera")
    assert {k for k in reg if k.startswith("XPDR")} == set(CONTRACT)


def test_the_writer_check_passes_with_the_transponder_keys():
    fails = [f for group in ckw.run_checks(ckw.ROOT) for f in group]
    assert not fails, "\n".join(fails)


def doc_rows():
    """key -> the doc's Type cell, from the first table of the doc."""
    section = DOC.read_text().split("| Key | Type |", 1)[1].split("\n\n", 1)[0]
    rows = {}
    for line in section.splitlines():
        m = re.match(r"\| `(\w+)` \| ([^|]+) \|", line)
        if m:
            rows[m.group(1)] = m.group(2).strip()
    return rows


def test_doc_table_matches_the_yaml():
    rows = doc_rows()
    assert set(rows) == set(CONTRACT)
    for key, (typestring, lo, hi, units, _initial, _tol) in CONTRACT.items():
        cell = rows[key]
        assert cell.startswith(typestring), (key, cell)
        if units:
            assert units in cell, (key, cell)
    for item in yaml.safe_load(YAML.read_text())["items"]:
        row = [line for line in DOC.read_text().splitlines()
               if line.startswith("| `%s` |" % item["key"])][0]
        assert "tol %d" % item["tol"] in row, item["key"]
