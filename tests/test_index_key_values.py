# BRF38 (fix-gateway#455, Bill 2026-12-18): on an index key, max is the
# highest valid value, inclusive, not the number of values, and the value
# names live in the key's catalog entry as a `values:` map.  These tests hold
# the shipped catalog to that: every key with `values:` has min at its lowest
# name and max at its highest, and every Tessera `enum:` on such a key names
# only declared values.  The checks are functions so the last tests can show
# they fail on a planted wrong max and a planted stray enum value.
from pathlib import Path

import yaml

from fixgw.plugins.tessera.page import Page

DATABASE = Path("src/fixgw/config/database")
TESSERA = Path("src/fixgw/config/tessera")
# XPDR2 retired the spike page from the shipped rail to a test fixture.  It is
# still the only page that shows NAVSRC by name, so its enum stays checked.
SPIKE_PAGE = Path("tests/plugins/tessera/spike_page.yaml")

# The keys BRF38 gave names, and the max each now has.
BRF38_MAX = {"MAPDCLTR": 4, "MAPORIENT": 1, "MAPNDMODE": 2, "MAPSTYLE": 1, "NAVSRC": 3}


def catalog_entries():
    """Every item entry in the shipped database files, as written."""
    for path in sorted(DATABASE.glob("*.yaml")):
        for entry in (yaml.safe_load(path.read_text()) or {}).get("items") or []:
            yield path.name, entry


def named_keys(entries):
    """key -> its values: map, for every entry that has one."""
    return {e["key"]: e["values"] for _, e in entries if "values" in e}


def range_problems(entries):
    problems = []
    for name, e in entries:
        values = e.get("values")
        if values is None:
            continue
        key = e["key"]
        if not isinstance(values, dict) or not values or not all(
            type(v) is int and isinstance(n, str) and n for v, n in values.items()
        ):
            problems.append(f"{name} {key}: values maps whole numbers to names")
            continue
        if e.get("min") is None or e["min"] != min(values):
            problems.append(f"{name} {key}: min {e.get('min')} is not {min(values)}")
        if e.get("max") is None or e["max"] != max(values):
            problems.append(f"{name} {key}: max {e.get('max')} is not {max(values)}")
    return problems


def tessera_enums():
    """(page file, key id, shown FIX key, enum) for every Tessera key with
    an enum, as the plugin itself reads the page."""
    for path in sorted(TESSERA.glob("*.yaml")) + [SPIKE_PAGE]:
        for k in Page.load(str(path)).keys:
            if getattr(k, "enum", None):
                yield path.name, k.id, k.show, k.enum


def enum_problems(named, enums):
    return [
        f"{page} key {kid}: enum value {v} is not in {show}'s values"
        for page, kid, show, enum in enums
        if show in named
        for v in enum
        if v not in named[show]
    ]


def test_the_brf38_keys_name_their_values():
    named = named_keys(catalog_entries())
    assert set(BRF38_MAX) <= set(named)
    for key, top in BRF38_MAX.items():
        assert max(named[key]) == top, key
    assert named["NAVSRC"] == {0: "NAV1", 1: "NAV2", 2: "GPS", 3: "GPS2"}


def test_min_and_max_are_the_lowest_and_highest_named_value():
    assert range_problems(list(catalog_entries())) == []


def test_every_tessera_enum_uses_only_declared_values():
    enums = list(tessera_enums())
    named = named_keys(catalog_entries())
    # The shipped pages show MAPSTYLE, MAPORIENT and MAPNDMODE by name, and
    # the spike page fixture shows NAVSRC.
    assert {"MAPSTYLE", "MAPORIENT", "MAPNDMODE"} <= {
        show for page, _, show, _ in enums if page != SPIKE_PAGE.name
    }
    assert "NAVSRC" in {show for page, _, show, _ in enums if page == SPIKE_PAGE.name}
    assert enum_problems(named, enums) == []


def test_the_range_check_fails_on_a_planted_wrong_max():
    entries = list(catalog_entries())
    planted = [
        (name, dict(e, max=e["max"] + 1) if e["key"] == "MAPORIENT" else e)
        for name, e in entries
    ]
    assert range_problems(planted) == ["map.yaml MAPORIENT: max 2 is not 1"]
    planted = [
        (name, dict(e, min=1) if e["key"] == "MAPNDMODE" else e)
        for name, e in entries
    ]
    assert range_problems(planted) == ["map.yaml MAPNDMODE: min 1 is not 0"]


def test_the_enum_check_fails_on_a_stray_value():
    named = named_keys(catalog_entries())
    stray = [("map.yaml", 15, "MAPORIENT", {0: "TRK UP", 1: "N UP", 2: "HDG UP"})]
    assert enum_problems(named, stray) == [
        "map.yaml key 15: enum value 2 is not in MAPORIENT's values"
    ]


def test_the_database_keeps_values_on_the_item(database):
    assert database.get_raw_item("NAVSRC").values == {
        0: "NAV1", 1: "NAV2", 2: "GPS", 3: "GPS2"
    }
    assert database.get_raw_item("MAPORIENT").max == 1
    assert database.get_raw_item("MAPNDMODE").max == 2
    assert database.get_raw_item("IAS").values is None
