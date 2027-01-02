# TERR2 (AER-9583, fix-gateway#883): the terrain alerting FIX key contract,
# database/terrain_alert.yaml, from pyEfis docs/terrain_alerting.md section
# 3, the proposed roadmap section 9.1 block "Terrain alerting" (CAP-405).
# The `database` fixture loads the shipped database.yaml, so every test here
# reads the keys as the default configuration defines them. TERR4
# (fix-gateway#885) added the terrain_alert plugin, the writer of TERRSTAT,
# TERRFLTA, TERRVOICE, TERRPHASE, TERRBRG and TERRDIS; every other key's
# register row names the row that adds its writer (TERR5, TERR9, and D5's
# source for TERRSINK). Architecture's review (AER-9591) changed the brief's block, and
# MAOS-DESIGN#79 records it: no TERRDSNK, TERRSTAT 0x400, TERRINH one writer.
# doc/terrain_alert_keys.md is the contract in prose; a test keeps
# its table and the yaml in step.
import os
import re
import sys
from pathlib import Path

import yaml

YAML = Path("src/fixgw/config/database/terrain_alert.yaml")
DOC = Path("doc/terrain_alert_keys.md")
REGISTER = Path("src/fixgw/database/writers.yaml")

sys.path.insert(0, os.path.abspath("tools"))
import check_key_writers as ckw  # noqa: E402

PLUGIN = "terrain_alert plugin"
# key: (type, min, max, units, initial, tol, writer, the rows that add it)
CONTRACT = {
    "TERRSTAT": ("int", 0, 2047, "", 0, 3000, PLUGIN, ["TERR4"]),
    "TERRFLTA": ("int", 0, 2, "", 0, 3000, PLUGIN, ["TERR4"]),
    "TERRSINK": ("int", 0, 2, "", 0, 3000, PLUGIN, ["after D5"]),
    "TERRPDA": ("int", 0, 1, "", 0, 3000, PLUGIN, ["TERR5"]),
    "TERRVOICE": ("int", 0, 9999, "", 0, 3000, PLUGIN, ["TERR4"]),
    "TERRCALL": ("int", 0, 9999, "", 0, 3000, PLUGIN, ["TERR5"]),
    "TERRCALLSEQ": ("int", 0, 2147483647, "", 0, 3000, PLUGIN, ["TERR5"]),
    "TERRPHASE": ("int", 0, 3, "", 0, 3000, PLUGIN, ["TERR4"]),
    "TERRBRG": ("float", 0.0, 359.9, "deg", 0.0, 3000, PLUGIN, ["TERR4"]),
    "TERRDIS": ("float", 0.0, 999.9, "nM", 0.0, 3000, PLUGIN, ["TERR4"]),
    # The pilot settings: the panel writes them, as CASACK (one writer
    # class, frozen decision (a)).
    "TERRINH": ("bool", None, None, "", False, 0, "panel", ["TERR9"]),
    "TERRCALLSET": ("int", 0, 9999, "ft", 500, 0, "panel", ["TERR9"]),
}

# The block's TERRSTAT bits, in order (brief section 3).
STAT_BITS = ["NO POSITION", "NO HEIGHT", "POOR ACCURACY", "NO VS",
             "NO TERRAIN", "NO AIRPORTS", "NO OBSTACLES", "INHIBITED",
             "ON GROUND", "TEST", "NEAR RUNWAY"]


def yaml_items():
    return yaml.safe_load(YAML.read_text())["items"]


def test_terrain_alert_yaml_defines_exactly_the_block():
    keys = [item["key"] for item in yaml_items()]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(CONTRACT)
    # No variable: one level key per function, no indexed block.
    assert not [k for k in keys if any(c.islower() for c in k)]


def test_no_other_database_file_defines_a_terr_key():
    for f in sorted(YAML.parent.glob("*.yaml")):
        if f == YAML:
            continue
        for item in (yaml.safe_load(f.read_text()) or {}).get("items") or []:
            assert not item["key"].startswith("TERR"), (f.name, item["key"])


def test_terrain_alert_yaml_is_included_before_custom_yaml():
    lines = Path("src/fixgw/config/database.yaml").read_text().splitlines()
    assert lines.index("- include: database/terrain_alert.yaml") < lines.index(
        "- include: database/custom.yaml")


def test_keys_load_with_their_type_range_units_and_default(database):
    for key, (typestring, minval, maxval, units, initial, tol, _, _) in CONTRACT.items():
        item = database.get_raw_item(key)
        assert item.typestring == typestring, key
        if typestring in ("int", "float"):
            assert (item.min, item.max) == (minval, maxval), key
        assert item.units == units, key
        assert item.tol == tol, key
        value = database.read(key)[0]
        assert value == initial and type(value) is type(initial), key
        assert item.written is False, key
    terr = {k for k in database.listkeys() if k.startswith("TERR")}
    assert terr == set(CONTRACT)


# Frozen decision (d): a level key holds only its levels. A write past the
# top level is clamped by the database, so a reader never sees a level the
# block lacks.
def test_a_level_past_the_top_is_clamped(database):
    for key in ("TERRFLTA", "TERRSINK", "TERRPDA", "TERRPHASE"):
        top = CONTRACT[key][2]
        database.write(key, top + 1)
        assert database.read(key)[0] == top, key


# TERRSTAT's description carries every bit, in the block's order, so a
# reader querying @q sees what each means.
def test_terrstat_names_every_bit_in_order(database):
    desc = database.get_raw_item("TERRSTAT").description
    for n, name in enumerate(STAT_BITS):
        assert "0x%02X %s" % (1 << n, name) in desc, name
    assert 1 << len(STAT_BITS) == CONTRACT["TERRSTAT"][2] + 1


# Frozen decision (g): Mode 3 waits for an envelope (D8), so TERRDSNK is
# not minted.
def test_mode_3_is_not_minted(database):
    assert "TERRDSNK" not in database.listkeys()


# Frozen decision (a): TERRINH is clear at every start because it starts
# false and nothing persists it, so no shipped persister may list it.
def test_no_shipped_persister_lists_terrinh():
    conn = Path("src/fixgw/config/connections")
    keys = yaml.safe_load((conn / "state_persist.yaml").read_text())[
        "state_persist"]["keys"]
    assert "MAPGLIDE" in keys and "TERRINH" not in keys
    for f in sorted(conn.rglob("*")):
        if f.is_file():
            assert "TERRINH" not in f.read_text(errors="replace"), f


# Frozen decision (f): no threshold, so no key carries an aux.
def test_no_terr_key_carries_an_aux():
    for item in yaml_items():
        assert not item.get("aux"), item["key"]


#: The keys TERR4's plugin writes (doc/plugins/terrain_alert.md).
WRITTEN = {"TERRSTAT", "TERRFLTA", "TERRVOICE", "TERRPHASE", "TERRBRG", "TERRDIS"}


def test_every_key_is_registered_with_its_writer_or_the_row_that_adds_it():
    reg = yaml.safe_load(REGISTER.read_text())
    for key, spec in CONTRACT.items():
        e = reg[key]
        assert e["units"] == spec[3], key
        if key in WRITTEN:
            assert spec[7] == ["TERR4"], key
            assert e["writers"] == ["terrain_alert"], key
            assert "no_writer" not in e, key
            continue
        assert not any(e.get(f) for f in ckw.REGISTER_LISTS), key
        note = e["no_writer"]
        assert note.startswith(spec[7][0] + " "), key
    # The plugin never writes TERRINH (frozen decision (a)).
    assert "TERR4" not in reg["TERRINH"]["no_writer"]
    extra = {k for k in reg if k.startswith("TERR")} - set(CONTRACT)
    assert not extra


def test_the_writer_check_passes_with_the_terrain_alert_keys():
    fails = [f for group in ckw.run_checks(ckw.ROOT) for f in group]
    assert not fails, "\n".join(fails)


def doc_rows():
    rows = {}
    for line in DOC.read_text().splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) == 8 and re.fullmatch(r"`TERR[A-Z]+`", cells[0]):
            key, typestring, units, _range, initial, tol, writer, _ = cells
            key = key.strip("`")
            assert key not in rows, key + " has two rows in the doc"
            rows[key] = (typestring, units, initial, int(tol), writer)
    return rows


def test_doc_table_matches_the_yaml():
    rows = doc_rows()
    assert set(rows) == set(CONTRACT)
    for key, (typestring, _min, _max, units, initial, tol, writer, adds) in CONTRACT.items():
        doc_type, doc_units, doc_initial, doc_tol, doc_writer = rows[key]
        assert doc_type == typestring, key
        assert doc_units == (units or "-"), key
        shown = str(initial).lower() if isinstance(initial, bool) else str(initial)
        assert doc_initial == shown, key
        assert doc_tol == tol, key
        assert doc_writer == "%s (%s)" % (writer, adds[0]), key


# The keys ship in their own database file so an update delivers them, as
# test_glide_keys.py proves for GLIDE2. Reproduce an install from before
# TERR2 -- an unedited (timestamp-stamped) database.yaml with no
# terrain_alert include and no terrain_alert.yaml -- run the real update,
# and load the result.
def test_update_delivers_the_keys_to_an_install_without_them(tmp_path):
    import fixgw.database as database
    import fixgw.server as server

    root = tmp_path / "makerplane" / "fixgw"
    server.create_config_dir(str(root))
    config = root / "config"
    (config / "database" / "terrain_alert.yaml").unlink()
    dbyaml = config / "database.yaml"
    dbyaml.write_text(dbyaml.read_text().replace(
        "- include: database/terrain_alert.yaml\n", ""))
    server.os.utime(dbyaml, (350039106.789, 350039106.789))

    database.init(str(dbyaml))
    assert "TERRSTAT" not in database.listkeys()

    server.create_config_dir(str(root))
    database.init(str(dbyaml))
    assert set(CONTRACT) <= set(database.listkeys())
