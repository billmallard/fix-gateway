# BRF36 (AER-7826, fix-gateway#453): every numeric FIX key declares both
# bounds.  A float or int key with no min or max is a key a panel has to
# guess a range for (pyEfis gauges fall back to 0..100), and on the gateway
# itself add_item hands None to float()/int(): the TypeError is not caught and
# init() stops.  A bound that does not parse as the key's type is logged and
# left None, so the key loads with no clamp at all.  Static: the entries are
# read with the loader's own cfg.from_yaml, includes resolved, and no
# database is built.

import os

import pytest

from fixgw import cfg

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CATALOG = os.path.join(ROOT, "src", "fixgw", "config", "database.yaml")
NUMERIC = {"float": float, "int": int}


def unbounded(path):
    """'KEY: reason' for every numeric entry in the catalog at `path` that
    lacks a bound or has one its type cannot parse.  Templated keys (CHTec)
    are checked once, as written: every key they expand to shares the entry."""
    fails = []
    for entry in cfg.from_yaml(path)["entries"]:
        dtype = NUMERIC.get(entry.get("type"))
        if dtype is None:
            continue
        for bound in ("min", "max"):
            if entry.get(bound) is None:
                fails.append("{}: no {}".format(entry["key"], bound))
                continue
            try:
                dtype(entry[bound])
            except (TypeError, ValueError):
                fails.append("{}: {} {!r} is not {}".format(
                    entry["key"], bound, entry[bound], entry["type"]))
    return fails


def test_every_numeric_key_declares_min_and_max():
    fails = unbounded(CATALOG)
    assert not fails, "\n" + "\n".join(fails)


def test_the_catalog_has_numeric_keys_to_check():
    # The rule passes vacuously if the entries stop loading (299 numeric
    # entries on 2026-12-11, before templates expand).
    numeric = [e for e in cfg.from_yaml(CATALOG)["entries"] if e.get("type") in NUMERIC]
    assert len(numeric) > 200


def plant(tmp_path, extra):
    """A copy of the shipped catalog with `extra` appended to custom.yaml."""
    src = os.path.dirname(CATALOG)
    (tmp_path / "database").mkdir()
    for name in os.listdir(os.path.join(src, "database")):
        with open(os.path.join(src, "database", name)) as f:
            text = f.read()
        if name == "custom.yaml":
            text += "\n" + extra
        (tmp_path / "database" / name).write_text(text)
    with open(CATALOG) as f:
        (tmp_path / "database.yaml").write_text(f.read())
    return str(tmp_path / "database.yaml")


@pytest.mark.parametrize("extra, expected", [
    ("- key: PLANTED\n  description: no max\n  type: float\n  min: 0\n", "PLANTED: no max"),
    ("- key: PLANTED\n  description: no min\n  type: int\n  max: 10\n", "PLANTED: no min"),
    ("- key: PLANTED\n  description: null max\n  type: float\n  min: 0\n  max:\n",
     "PLANTED: no max"),
    ("- key: PLANTED\n  description: bad max\n  type: int\n  min: 0\n  max: lots\n",
     "PLANTED: max 'lots' is not int"),
    ("- key: PLANTEDc\n  description: templated\n  type: float\n  max: 5\n",
     "PLANTEDc: no min"),
])
def test_a_planted_unbounded_key_fails(tmp_path, extra, expected):
    assert unbounded(plant(tmp_path, extra)) == [expected]


def test_bool_and_str_keys_need_no_bounds(tmp_path):
    extra = ("- key: PLANTEDB\n  description: flag\n  type: bool\n"
             "- key: PLANTEDS\n  description: text\n  type: str\n")
    assert unbounded(plant(tmp_path, extra)) == []
