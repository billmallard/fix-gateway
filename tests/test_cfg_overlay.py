"""Site overlays (<file>.custom), duplicate keys and parse errors in the
config loader (CFGOVL1, fix-gateway#441)."""

import importlib.resources as ir
import logging
import os

import pytest

from fixgw import cfg
from fixgw import server


@pytest.fixture(autouse=True)
def fresh_overlay_record():
    cfg.applied_overlays.clear()
    yield
    cfg.applied_overlays.clear()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


def test_an_overlay_merges_nested_mappings_key_by_key(tmp_path):
    base = write(
        tmp_path / "xplane.yaml",
        "xplane:\n"
        "  ipaddress: 127.0.0.1\n"
        "  udp_in: 49001\n"
        "  datarefs:\n"
        "    ROT: sim/flightmodel/position/R\n"
        "  crossfill:\n"
        "    enabled: false\n",
    )
    write(
        tmp_path / "xplane.yaml.custom",
        "xplane:\n"
        "  ipaddress: 10.0.0.5\n"
        "  datarefs:\n"
        "    LAT: sim/flightmodel/position/latitude\n"
        "  crossfill:\n"
        "    enabled: true\n"
        "    host: 10.0.0.5\n",
    )

    data = cfg.from_yaml(base)

    assert data == {
        "xplane": {
            "ipaddress": "10.0.0.5",
            "udp_in": 49001,
            "datarefs": {
                "ROT": "sim/flightmodel/position/R",
                "LAT": "sim/flightmodel/position/latitude",
            },
            "crossfill": {"enabled": True, "host": "10.0.0.5"},
        }
    }
    assert cfg.applied_overlays == [(base + ".custom", [])]


def test_an_overlaid_value_points_at_the_overlay_file_and_line(tmp_path):
    base = write(tmp_path / "a.yaml", "top:\n  kept: 1\n  changed: 2\n")
    write(tmp_path / "a.yaml.custom", "# site\ntop:\n  changed: 3\n")

    data, meta = cfg.from_yaml(base, metadata=True)

    assert data == {"top": {"kept": 1, "changed": 3}}
    assert cfg.message("bad", meta["top"], "changed", True) == (
        f"bad on line 3, column 12 in file '{base}.custom'"
    )
    assert cfg.message("bad", meta["top"], "kept", True) == (
        f"bad on line 2, column 9 in file '{base}'"
    )


def test_an_overlaid_list_replaces_the_shipped_list_whole_and_is_named(tmp_path, caplog):
    base = write(
        tmp_path / "tessera.yaml",
        "tessera:\n"
        "  port: /dev/ttyACM0\n"
        "  pages:\n"
        "    - file: a.yaml\n"
        "    - file: b.yaml\n"
        "  recv:\n"
        "    3: [IAS, _, TAS]\n"
        "    4: [_, _, VS]\n",
    )
    write(
        tmp_path / "tessera.yaml.custom",
        "tessera:\n"
        "  pages:\n"
        "    - file: c.yaml\n"
        "  recv:\n"
        "    3: [_, _, _]\n"
        "    5: [AOA, _, _]\n",
    )

    with caplog.at_level(logging.WARNING, logger="cfg"):
        data = cfg.from_yaml(base)

    assert data["tessera"]["pages"] == [{"file": "c.yaml"}]
    # A list under a new key (row 5) replaces nothing, so it is not named
    assert data["tessera"]["recv"] == {
        3: ["_", "_", "_"], 4: ["_", "_", "VS"], 5: ["AOA", "_", "_"]
    }
    assert cfg.applied_overlays == [
        (base + ".custom", ["tessera.pages", "tessera.recv.3"])
    ]
    notes = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert notes == [
        f"Config overlay applied: '{base}.custom'; it replaces these lists in "
        "full: tessera.pages, tessera.recv.3"
    ]


def test_null_in_an_overlay_is_a_value_not_a_delete(tmp_path):
    base = write(tmp_path / "d.yaml", "dronecan:\n  node_id: 42\n  bus: can0\n")
    write(tmp_path / "d.yaml.custom", "dronecan:\n  node_id: null\n")

    data = cfg.from_yaml(base)

    assert data == {"dronecan": {"node_id": None, "bus": "can0"}}


def test_a_scalar_overlay_replaces_a_shipped_mapping(tmp_path):
    base = write(tmp_path / "s.yaml", "a:\n  b: 1\n")
    write(tmp_path / "s.yaml.custom", "a: off\n")

    assert cfg.from_yaml(base) == {"a": False}


def test_no_overlay_loads_the_file_as_it_is(tmp_path, caplog):
    base = write(tmp_path / "plain.yaml", "top:\n  a: 1\n  b: [1, 2]\n")

    with caplog.at_level(logging.WARNING, logger="cfg"):
        data, meta = cfg.from_yaml(base, metadata=True)

    assert data == {"top": {"a": 1, "b": [1, 2]}}
    assert meta["top"]["a"]["file"] == base
    assert cfg.applied_overlays == []
    assert caplog.records == []


def test_an_empty_overlay_changes_nothing(tmp_path):
    base = write(tmp_path / "e.yaml", "top:\n  a: 1\n")
    write(tmp_path / "e.yaml.custom", "# nothing yet\n")

    assert cfg.from_yaml(base) == {"top": {"a": 1}}
    assert cfg.applied_overlays == [(base + ".custom", [])]


def test_an_included_file_takes_its_own_overlay(tmp_path):
    main = write(
        tmp_path / "default.yaml",
        "connections:\n  include:\n    - connections/x.yaml\n    - connections/y.yaml\n",
    )
    write(tmp_path / "connections/x.yaml", "x:\n  load: X\n  ipaddress: 127.0.0.1\n")
    write(tmp_path / "connections/x.yaml.custom", "x:\n  ipaddress: 10.0.0.5\n")
    write(tmp_path / "connections/y.yaml", "y:\n  load: Y\n  port: /dev/ttyACM0\n")

    data, meta = cfg.from_yaml(main, metadata=True)

    assert data == {
        "connections": {
            "x": {"load": "X", "ipaddress": "10.0.0.5"},
            "y": {"load": "Y", "port": "/dev/ttyACM0"},
        }
    }
    x_file = str(tmp_path / "connections/x.yaml")
    assert cfg.applied_overlays == [(x_file + ".custom", [])]
    assert meta["connections"]["x"]["ipaddress"]["value_meta"]["file"] == (
        x_file + ".custom"
    )


def test_an_overlay_reads_the_file_a_preferences_include_resolves_to(tmp_path):
    main = write(tmp_path / "default.yaml", "connections:\n  include:\n    - XPLANE_CONFIG\n")
    write(tmp_path / "connections/xplane.yaml", "xplane:\n  ipaddress: 127.0.0.1\n")
    write(tmp_path / "connections/xplane.yaml.custom", "xplane:\n  ipaddress: 1.1.1.1\n")
    write(tmp_path / "mine.yaml", "xplane:\n  ipaddress: 127.0.0.1\n  udp_in: 1\n")
    write(tmp_path / "mine.yaml.custom", "xplane:\n  ipaddress: 10.0.0.5\n")

    data = cfg.from_yaml(
        main, preferences={"includes": {"XPLANE_CONFIG": "mine.yaml"}}
    )

    assert data == {"connections": {"xplane": {"ipaddress": "10.0.0.5", "udp_in": 1}}}
    assert cfg.applied_overlays == [(str(tmp_path / "mine.yaml") + ".custom", [])]


def test_an_overlay_can_change_what_a_file_includes(tmp_path):
    main = write(tmp_path / "default.yaml", "connections:\n  include:\n    - a.yaml\n")
    write(tmp_path / "default.yaml.custom", "connections:\n  include:\n    - b.yaml\n")
    write(tmp_path / "a.yaml", "a:\n  load: A\n")
    write(tmp_path / "b.yaml", "b:\n  load: B\n")

    assert cfg.from_yaml(main) == {"connections": {"b": {"load": "B"}}}


def test_a_list_item_include_takes_its_overlay(tmp_path):
    main = write(
        tmp_path / "database.yaml",
        "entries:\n  - include: database/core.yaml\n  - key: LOCAL\n",
    )
    write(
        tmp_path / "database/core.yaml",
        "items:\n  - key: IAS\n  - key: ALT\n",
    )
    write(
        tmp_path / "database/core.yaml.custom",
        "items:\n  - key: IAS\n  - key: ALT\n  - key: SITE\n",
    )

    data = cfg.from_yaml(main)

    assert data == {
        "entries": [{"key": "IAS"}, {"key": "ALT"}, {"key": "SITE"}, {"key": "LOCAL"}]
    }
    assert cfg.applied_overlays == [
        (str(tmp_path / "database/core.yaml") + ".custom", ["items"])
    ]


def test_an_overlay_that_is_not_a_mapping_is_an_error(tmp_path):
    base = write(tmp_path / "l.yaml", "a: 1\n")
    write(tmp_path / "l.yaml.custom", "- a\n- b\n")

    with pytest.raises(ValueError) as excinfo:
        cfg.from_yaml(base)

    assert str(excinfo.value) == (
        f"Overlay '{base}.custom' must be a mapping of keys to lay over '{base}'"
    )


@pytest.mark.parametrize("which", ["base", "overlay"])
def test_a_duplicate_key_is_a_load_error_naming_the_file_and_line(tmp_path, which):
    clean = "xplane:\n  datarefs:\n    ALT: a\n"
    duplicated = "xplane:\n  datarefs:\n    ALT: a\n    LAT: b\n    ALT: c\n"
    base = write(tmp_path / "x.yaml", duplicated if which == "base" else clean)
    write(tmp_path / "x.yaml.custom", duplicated if which == "overlay" else clean)
    bad = base if which == "base" else base + ".custom"

    with pytest.raises(ValueError) as excinfo:
        cfg.from_yaml(base)

    assert str(excinfo.value) == (
        f"Duplicate key 'ALT' on line 5, column 5 in file '{bad}' (first on line 3)"
    )


def test_a_duplicate_top_level_key_is_a_load_error(tmp_path):
    base = write(tmp_path / "t.yaml", "a: 1\nb: 2\na: 3\n")

    with pytest.raises(ValueError, match=r"Duplicate key 'a' on line 3, column 1"):
        cfg.from_yaml(base)


def test_a_duplicate_key_inside_a_list_item_is_a_load_error(tmp_path):
    base = write(tmp_path / "t.yaml", "pages:\n  - file: a\n    file: b\n")

    with pytest.raises(ValueError, match=r"Duplicate key 'file' on line 3"):
        cfg.from_yaml(base)


@pytest.mark.parametrize("which", ["base", "overlay"])
def test_a_file_that_does_not_parse_is_an_error_not_an_empty_config(tmp_path, which):
    broken = "a:\n  b: [1, 2\n"
    base = write(tmp_path / "p.yaml", broken if which == "base" else "a: 1\n")
    if which == "overlay":
        write(tmp_path / "p.yaml.custom", broken)
    bad = base if which == "base" else base + ".custom"

    with pytest.raises(ValueError) as excinfo:
        cfg.from_yaml(base)

    assert str(excinfo.value).startswith(f"Cannot parse '{bad}': ")


def test_an_empty_file_still_loads_as_an_empty_config(tmp_path):
    base = write(tmp_path / "empty.yaml", "")

    assert cfg.from_yaml(base) == {}


def test_merge_dict_recursively_overrides_nested_values():
    dest = {"top": {"left": 1, "keep": True}, "plain": "old"}
    override = {"top": {"left": 2, "right": 3}, "plain": "new"}

    cfg.merge_dict(dest, override)

    assert dest == {"top": {"left": 2, "keep": True, "right": 3}, "plain": "new"}


def test_overlay_notes_wait_for_the_server_logging_setup(tmp_path, caplog):
    base = write(tmp_path / "h.yaml", "a: 1\n")
    write(tmp_path / "h.yaml.custom", "a: 2\n")

    with caplog.at_level(logging.WARNING, logger="cfg"):
        cfg.hold_overlay_log()
        try:
            cfg.from_yaml(base)
            held = list(caplog.records)
        finally:
            cfg.release_overlay_log()

    assert held == []
    assert [r.getMessage() for r in caplog.records] == [
        f"Config overlay applied: '{base}.custom'"
    ]


def test_an_overlay_with_no_file_beside_it_is_warned_about(tmp_path, caplog):
    write(tmp_path / "connections/kept.yaml", "a: 1\n")
    write(tmp_path / "connections/kept.yaml.custom", "a: 2\n")
    write(tmp_path / "connections/renamed.yaml.custom", "a: 2\n")

    with caplog.at_level(logging.WARNING, logger="fixgw"):
        server.warn_orphan_overlays(str(tmp_path))

    orphan = str(tmp_path / "connections/renamed.yaml")
    assert [r.getMessage() for r in caplog.records] == [
        f"Config overlay '{orphan}.custom' has no 'renamed.yaml' beside it and is not read"
    ]


def shipped_config_files():
    root = ir.files("fixgw").joinpath("config")
    stack = [root]
    while stack:
        for each in stack.pop().iterdir():
            if each.is_dir():
                stack.append(each)
            else:
                yield each


def test_the_package_ships_no_overlay_but_preferences_yaml_custom():
    # The updater freezes an edited shipped file, so a shipped overlay that a
    # site edits would stop following upstream, the problem overlays remove.
    root = str(ir.files("fixgw").joinpath("config"))
    shipped = sorted(
        os.path.relpath(str(f), root)
        for f in shipped_config_files()
        if f.name.endswith(cfg.OVERLAY_SUFFIX)
    )

    assert shipped == ["preferences.yaml.custom"]


def test_every_shipped_yaml_file_loads_without_a_duplicate_key():
    yamls = [f for f in shipped_config_files() if f.name.endswith((".yaml", ".custom"))]
    assert len(yamls) > 50
    for f in yamls:
        with open(str(f)) as stream:
            cfg.parse_yaml_with_metadata(stream, str(f))
