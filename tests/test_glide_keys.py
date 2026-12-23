# GLIDE2 (AER-8094, fix-gateway#536): the engine-out glide reach FIX key
# contract, database/glide.yaml, MAPGLIDE in database/map.yaml and the IAS.Vg
# aux slot, from pyEfis docs/glide_guidance.md section 2 as ratified in
# MAOS-DESIGN roadmap section 9.1 (Bill, AER-7991, 2026-12-14). The `database`
# fixture loads the shipped database.yaml, so every test here reads the keys
# as the default configuration defines them. GLIDE3 (AER-8478) added the
# writer of every GLD* key, the glide plugin; GLIDE5 (AER-8755) made the
# pyEfis map MAPGLIDE's writer, as for the other map layer toggles.
# doc/glide_keys.md is the contract in prose; a test keeps its table and the
# yaml in step.
import os
import re
import sys
from pathlib import Path

import yaml

YAML = Path("src/fixgw/config/database/glide.yaml")
MAPYAML = Path("src/fixgw/config/database/map.yaml")
VARIABLES = Path("src/fixgw/config/database/variables.yaml")
DOC = Path("doc/glide_keys.md")
REGISTER = Path("src/fixgw/database/writers.yaml")

sys.path.insert(0, os.path.abspath("tools"))
import check_key_writers as ckw  # noqa: E402

RADIALS = 36  # a literal range, not a variable (Architecture item 7)
AIRPORTS = 5  # j, the ratified count

# template: (type, min, max, units, initial, tol, the row that adds its writer)
TEMPLATES = {
    "GLDSTAT": ("int", 0, 255, "", 0, 3000, "GLIDE3"),
    "GLDRNG<i>": ("float", 0.0, 999.9, "nM", 0.0, 3000, "GLIDE3"),
    "GLDAPTCNT": ("int", 0, 99, "", 0, 3000, "GLIDE3"),
    "GLDAPT<j>": ("str", None, None, "", "", 3000, "GLIDE3"),
    "GLDAPTBRG<j>": ("float", 0.0, 359.9, "deg", 0.0, 3000, "GLIDE3"),
    "GLDAPTDIS<j>": ("float", 0.0, 999.9, "nM", 0.0, 3000, "GLIDE3"),
    "GLDAPTARR<j>": ("float", 0.0, 60000.0, "ft", 0.0, 3000, "GLIDE3"),
    "GLDAPTRWY<j>": ("int", 0, 30000, "ft", 0, 3000, "GLIDE3"),
    "MAPGLIDE": ("bool", None, None, "", False, 0, "GLIDE5"),
}
WRITER = {"GLIDE3": "glide plugin", "GLIDE5": "panel"}


def expand(template):
    if template.endswith("<i>"):
        return [template[:-3] + str(n) for n in range(1, RADIALS + 1)]
    if template.endswith("<j>"):
        return [template[:-3] + str(n) for n in range(1, AIRPORTS + 1)]
    return [template]


CONTRACT = {key: spec for t, spec in TEMPLATES.items() for key in expand(t)}
GLD = {key for key in CONTRACT if key.startswith("GLD")}


def yaml_items():
    return yaml.safe_load(YAML.read_text())["items"]


def test_the_contract_is_64_keys():
    assert len(GLD) == 1 + RADIALS + 1 + 5 * AIRPORTS == 63
    assert len(CONTRACT) == 64


def test_glide_yaml_defines_exactly_the_gld_keys_and_one_variable():
    keys = [item["key"] for item in yaml_items()]
    assert len(keys) == len(set(keys))
    # The ring is written out: 36 literal keys, no variable letter.
    assert [k for k in keys if k.startswith("GLDRNG")] == [
        "GLDRNG%d" % n for n in range(1, RADIALS + 1)]
    templated = {k for k in keys if any(c.islower() for c in k)}
    assert {c for k in templated for c in k if c.islower()} == {"j"}
    assert templated == {"GLDAPTj", "GLDAPTBRGj", "GLDAPTDISj", "GLDAPTARRj",
                         "GLDAPTRWYj"}
    assert yaml.safe_load(VARIABLES.read_text())["variables"]["j"] == AIRPORTS


# j was free: no other shipped database file names a key with it.
def test_no_other_database_file_uses_j():
    for f in sorted(YAML.parent.glob("*.yaml")):
        if f.name in ("glide.yaml", "variables.yaml"):
            continue
        for item in (yaml.safe_load(f.read_text()) or {}).get("items") or []:
            assert "j" not in item["key"], (f.name, item["key"])


def test_glide_yaml_is_included_before_custom_yaml():
    lines = Path("src/fixgw/config/database.yaml").read_text().splitlines()
    assert lines.index("- include: database/glide.yaml") < lines.index(
        "- include: database/custom.yaml")


def test_mapglide_sits_with_the_map_toggles():
    keys = [item["key"] for item in yaml.safe_load(MAPYAML.read_text())["items"]]
    assert "MAPGLIDE" in keys and "MAPTRAFFIC" in keys
    assert "MAPGLIDE" not in [item["key"] for item in yaml_items()]


def test_keys_load_with_their_type_range_units_and_default(database):
    for key, (typestring, minval, maxval, units, initial, tol, _) in CONTRACT.items():
        item = database.get_raw_item(key)
        assert item.typestring == typestring, key
        if typestring in ("int", "float"):
            assert (item.min, item.max) == (minval, maxval), key
        assert item.units == units, key
        assert item.tol == tol, key
        value = database.read(key)[0]
        assert value == initial and type(value) is type(initial), key
        assert item.written is False, key
    # Exactly the contract: no sixth airport, no thirty-seventh radial.
    gld = {k for k in database.listkeys() if k.startswith("GLD")}
    assert gld == GLD


# The radial's index is its true bearing (frozen decision (b)); the
# description says it, so a reader querying @q sees the bearing.
def test_each_radial_names_its_true_bearing(database):
    for n in range(1, RADIALS + 1):
        desc = database.get_raw_item("GLDRNG%d" % n).description
        assert desc.endswith("true bearing %03d deg" % ((n - 1) * 10)), desc


# D2: Vg is an IAS aux beside Vy. D3, frozen decision (f): no shipped
# default, so it loads unset.
def test_ias_carries_vg_beside_vy_and_unset(database):
    aux = database.get_raw_item("IAS").get_aux_list()
    assert aux.index("Vg") == aux.index("Vy") + 1
    assert database.read("IAS.Vg") is None
    database.write("IAS.Vg", "72")
    assert database.read("IAS.Vg") == 72.0


def test_no_shipped_init_file_sets_vg():
    for f in Path("src/fixgw/config").rglob("*.ini"):
        assert not re.search(r"^\s*IAS\.Vg\s*=", f.read_text(), re.M), f


# Frozen decision (f): no alert or threshold, so no key carries an aux.
def test_no_gld_key_carries_an_aux():
    for item in yaml_items():
        assert not item.get("aux"), item["key"]


# GLIDE3 (AER-8478) replaced every GLD* key's no_writer with its writer, the
# glide plugin; GLIDE5 (AER-8755) replaced MAPGLIDE's with the pyEfis map,
# the writer of every map layer toggle (MAPAIRPORTS, MAPTRAFFIC, ...).
WRITTEN_BY = {"GLIDE3": "glide"}
PYEFIS_BY = {"GLIDE5": "pyefis/instruments/map"}


def test_every_key_is_registered_with_its_writer_or_the_row_that_adds_it():
    reg = yaml.safe_load(REGISTER.read_text())
    for key, spec in CONTRACT.items():
        e = reg[key]
        assert e["units"] == spec[3], key
        if spec[6] in WRITTEN_BY:
            assert e.get("writers") == [WRITTEN_BY[spec[6]]], key
            assert "no_writer" not in e, key
            assert not any(e.get(f) for f in ckw.REGISTER_LISTS if f != "writers"), key
        elif spec[6] in PYEFIS_BY:
            assert e.get("pyefis") == [PYEFIS_BY[spec[6]]], key
            assert "no_writer" not in e, key
            assert not any(e.get(f) for f in ckw.REGISTER_LISTS if f != "pyefis"), key
        else:
            assert not any(e.get(f) for f in ckw.REGISTER_LISTS), key
            assert e["no_writer"].startswith(spec[6] + " "), key
    # No register row for a key the database does not define.
    extra = {k for k in reg if k.startswith("GLD")} - GLD
    assert not extra


def test_the_writer_check_passes_with_the_glide_keys():
    fails = [f for group in ckw.run_checks(ckw.ROOT) for f in group]
    assert not fails, "\n".join(fails)


def doc_rows():
    rows = {}
    for line in DOC.read_text().splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) == 8 and re.fullmatch(r"`[A-Z]+(<[ij]>)?`", cells[0]):
            key, typestring, units, _range, initial, tol, writer, _ = cells
            key = key.strip("`")
            assert key not in rows, key + " has two rows in the doc"
            rows[key] = (typestring, units, initial, int(tol), writer)
    return rows


def test_doc_table_matches_the_yaml():
    rows = doc_rows()
    assert set(rows) == set(TEMPLATES)
    for key, (typestring, _min, _max, units, initial, tol, row) in TEMPLATES.items():
        doc_type, doc_units, doc_initial, doc_tol, writer = rows[key]
        assert doc_type == typestring, key
        assert doc_units == (units or "-"), key
        if isinstance(initial, bool):
            shown = str(initial).lower()
        else:
            shown = '""' if initial == "" else str(initial)
        assert doc_initial == shown, key
        assert doc_tol == tol, key
        assert writer == "%s (%s)" % (WRITER[row], row), key


def _install(tmp_path):
    import fixgw.server as server

    root = tmp_path / "makerplane" / "fixgw"
    server.create_config_dir(str(root))
    return server, root, root / "config"


# The keys ship in their own database file so an update delivers them, as
# test_fuel_keys.py proves for FUELC2. Reproduce an install from before
# GLIDE2 -- unedited (timestamp-stamped) database.yaml and variables.yaml
# with no glide include, no j and no glide.yaml -- run the real update, and
# load the result.
def test_update_delivers_glide_keys_to_an_install_without_them(tmp_path):
    import fixgw.database as database

    server, root, config = _install(tmp_path)
    (config / "database" / "glide.yaml").unlink()
    dbyaml = config / "database.yaml"
    dbyaml.write_text(dbyaml.read_text().replace("- include: database/glide.yaml\n", ""))
    variables = config / "database" / "variables.yaml"
    variables.write_text(re.sub(r"(?m)^  j: .*\n", "", variables.read_text()))
    for f in (dbyaml, variables):
        server.os.utime(f, (350039106.789, 350039106.789))

    database.init(str(dbyaml))
    assert "GLDSTAT" not in database.listkeys()

    server.create_config_dir(str(root))
    database.init(str(dbyaml))
    assert GLD <= set(database.listkeys())


# An install whose variables.yaml was edited never receives j. The keys
# without a variable still load, the airport rows do not, and the documented
# preferences override brings them back without editing a shipped file.
def test_an_edited_variables_yaml_without_j_is_mended_by_a_preference(tmp_path, caplog):
    import fixgw.database as database

    _, _, config = _install(tmp_path)
    variables = config / "database" / "variables.yaml"
    variables.write_text(re.sub(r"(?m)^  j: .*\n", "", variables.read_text()))
    dbyaml = config / "database.yaml"

    database.init(str(dbyaml))
    keys = set(database.listkeys())
    assert {"GLDSTAT", "GLDAPTCNT", "GLDRNG36"} <= keys
    assert not {k for k in keys if k.startswith("GLDAPT") and k != "GLDAPTCNT"}
    assert "Variable j not set for GLDAPTj" in caplog.text

    database.init(str(dbyaml), overrides={"j": 3})
    keys = set(database.listkeys())
    assert {"GLDAPT3", "GLDAPTRWY3"} <= keys and "GLDAPT4" not in keys
