"""Measured keys: a database entry's ``sources`` (AER-9166).

TRIMP, TRIMR and TRIMY are measured positions with no tol, so before this a
key no plugin wrote read valid at its initial 0: a neutral trim pointer on an
airplane with no trim sensor (F1 of the trim indicator's safety review).  A
key that names its sources reads old until one of them writes it, and a write
from anything else stores the value but takes nothing over.
"""

import io
import os

import pytest

import fixgw.database as database

TRIMS = ("TRIMP", "TRIMR", "TRIMY")


def _plugin(module):
    g = {"__name__": "fixgw.plugins." + module, "database": database}
    exec(
        "def write(item, v):\n"
        "    item.value = v\n"
        "def call(fn, *a, **k):\n"
        "    return fn(*a, **k)\n"
        "def call_as(sender, fn, *a, **k):\n"
        "    with database.writing_as(sender):\n"
        "        return fn(*a, **k)\n",
        g,
    )
    return g


def _flags(key):
    return database.read(key)[2:5]  # (old, bad, fail)


@pytest.mark.parametrize("key", TRIMS)
def test_a_trim_key_nothing_has_written_reads_old(database, key):
    assert database.read(key)[0] == 0.0
    assert _flags(key) == (True, False, False)
    assert database.get_raw_item(key).old is True


@pytest.mark.parametrize("key", TRIMS)
def test_a_trim_key_names_the_plugins_that_measure_it(database, key):
    sources = database.get_raw_item(key).sources
    assert sources == {"xplane", "mavlink", "canfix", "rpi_mcp3008"}
    plugins = os.path.join(os.path.dirname(database.__file__), "plugins")
    for name in sources:
        assert os.path.isdir(os.path.join(plugins, name)) or os.path.isfile(
            os.path.join(plugins, name + ".py")), name


@pytest.mark.parametrize("source", ["xplane", "mavlink", "rpi_mcp3008"])
def test_a_sources_write_makes_it_fresh(database, source):
    item = database.get_raw_item("TRIMP")
    _plugin(source)["write"](item, 12.0)
    assert database.read("TRIMP")[0] == 12.0
    assert _flags("TRIMP") == (False, False, False)


def test_a_canfix_nodes_write_is_a_sources_write(database):
    item = database.get_raw_item("TRIMP")
    _plugin("canfix")["call_as"]("0x81", item.set, 5.0)
    assert _flags("TRIMP") == (False, False, False)


def test_an_unattributed_write_does_not_end_it(database):
    # an init file or state_persist: an initial value, not a measurement
    database.write("TRIMP", 7.0)
    assert database.read("TRIMP")[0] == 7.0
    assert _flags("TRIMP") == (True, False, False)


def test_an_outsiders_write_is_stored_and_leaves_it_old(database):
    item = database.get_raw_item("TRIMP")
    _plugin("netfix")["write"](item, (0.1, False, False, False, False))
    assert database.read("TRIMP")[0] == 0.1
    assert _flags("TRIMP") == (True, False, False)


def test_an_outsider_injects_a_flag_and_clears_its_own(database):
    # fixgwc flag / Net-FIX @f, on a key a source writes
    item = database.get_raw_item("TRIMP")
    xplane, netfix = _plugin("xplane"), _plugin("netfix")
    xplane["write"](item, 1.0)
    netfix["call"](setattr, item, "fail", True)
    xplane["write"](item, 2.0)
    assert _flags("TRIMP") == (False, False, True)
    netfix["call"](setattr, item, "fail", False)
    assert _flags("TRIMP") == (False, False, False)


def test_an_outsider_cannot_clear_a_sources_flags(database):
    item = database.get_raw_item("TRIMP")
    xplane, netfix = _plugin("xplane"), _plugin("netfix")
    xplane["call"](item.set, 1.0, old=True, bad=True, fail=True)
    netfix["write"](item, (0.0, False, False, False, False))
    for flag in ("old", "bad", "fail"):
        netfix["call"](setattr, item, flag, False)
    assert _flags("TRIMP") == (True, True, True)


def test_withdraw_puts_it_back_to_unsourced(database):
    item = database.get_raw_item("TRIMP")
    _plugin("xplane")["write"](item, 1.0)
    item.withdraw()
    _plugin("netfix")["write"](item, 2.0)
    assert _flags("TRIMP") == (True, False, False)


def test_a_key_without_sources_is_as_before(database):
    item = database.get_raw_item("PITCH")
    assert item.sources is None
    item.tol = 0
    assert item.value[2] is False
    _plugin("netfix")["write"](item, 1.0)
    assert item.value[2] is False


@pytest.mark.parametrize("bad", ["xplane", [], [1], {"a": 1}])
def test_a_malformed_sources_is_ignored_and_logged(bad, caplog):
    config = io.StringIO(
        "entries:\n"
        "- key: TRIMX\n"
        "  description: x\n"
        "  type: float\n"
        "  min: -100\n"
        "  max: 100\n"
        "  initial: 0\n"
        "  sources: {}\n".format(repr(bad) if not isinstance(bad, str) else bad)
    )
    database.init(config)
    try:
        assert database.get_raw_item("TRIMX").sources is None
        assert database.read("TRIMX")[2] is False
        assert "TRIMX: sources should be a list of plugin names" in caplog.text
    finally:
        database._stop_update_thread()
