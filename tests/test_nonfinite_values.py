"""NANKEY1 (fix-gateway#537): a NaN or an infinity written to a float key is
not stored.  The item keeps its last finite value and reads bad until a
finite value is written; an aux (an alarm limit) takes the same rule.

Every comparison with a NaN is false, so before this a NaN oil pressure
passed every limit test as in range and cleared an alarm already showing,
with clean flags, and a NaN lowAlarm never alarmed again.  An infinity on a
bounded key was clamped to min or max and shown as good.

Each writer path is driven for real: the netfix server's `@w` and value
sentences, the state_persist restore, a plugin's db_write, and the init file
that sets limits at start.
"""

import io
import json
import logging
import math
import time
from types import SimpleNamespace

import pytest

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.plugins.netfix as netfix
import fixgw.plugins.state_persist as state_persist
from fixgw.plugins import annunciate

DB_CONFIG = """
entries:
- key: OILP1
  description: Oil Pressure Engine 1
  type: float
  min: 0.0
  max: 120.0
  units: psi
  initial: 60.0
  tol: 2000
  aux: [lowAlarm, highAlarm, lowWarn]
- key: PITCHSET
  description: Pitch angle setting
  type: float
  min: -10.0
  max: 10.0
  initial: 0.0
  tol: 0
- key: COUNT
  description: An int key
  type: int
  min: 0
  max: 10
  initial: 3
  tol: 0
- key: SWITCH
  description: A bool key
  type: bool
  initial: false
  tol: 0
- key: NAME
  description: A str key
  type: str
  initial: abc
  tol: 0
"""

# The non-finite values a writer can hand the database: floats, and the text
# a netfix client or a hand-edited file carries.
NON_FINITE = [float("nan"), -float("nan"), float("inf"), float("-inf"),
              "nan", "-nan", "inf", "-inf", "Infinity"]
NON_FINITE_TEXT = ["nan", "-nan", "NaN", "inf", "-inf"]


@pytest.fixture
def db():
    database.init(io.StringIO(DB_CONFIG))
    database.write("OILP1.lowAlarm", 25.0)
    database.write("OILP1.highAlarm", 100.0)
    database.write("OILP1.lowWarn", 30.0)
    yield database
    database._stop_update_thread()


def _flags(key):
    v, annunc, old, bad, fail, secfail = database.read(key)
    return v, bad


# -- the rule, on the item ----------------------------------------------


@pytest.mark.parametrize("key", ["OILP1", "PITCHSET"])
def test_a_non_finite_value_keeps_the_last_finite_one_and_reads_bad(db, key):
    """FIXGW-DB-008 | A non finite value keeps the last finite one and reads bad."""
    for x in NON_FINITE:
        database.write(key, 4.5)
        assert _flags(key) == (4.5, False)
        database.write(key, x)
        assert _flags(key) == (4.5, True), x
        assert database.get_raw_item(key).bad is True


def test_an_unbounded_float_item_takes_the_same_rule(db):
    # Every shipped float key has bounds (add_item refuses a missing one), but
    # the rule does not rest on them.
    """FIXGW-DB-008 | An unbounded float item takes the same rule."""
    item = database.db_item("FREE", "float")
    item.value = 42.0
    for x in NON_FINITE:
        item.value = x
        assert (item.value[0], item.bad) == (42.0, True), x


def test_an_infinity_on_a_bounded_key_is_no_longer_clamped_to_good(db):
    """FIXGW-DB-008 | An infinity on a bounded key is no longer clamped to good."""
    database.write("OILP1", 42.0)
    database.write("OILP1", float("inf"))
    assert _flags("OILP1") == (42.0, True)     # not (120.0, False)
    database.write("OILP1", float("-inf"))
    assert _flags("OILP1") == (42.0, True)     # not (0.0, False)


@pytest.mark.parametrize("path", ["value", "tuple", "set"])
def test_every_item_write_refuses_it(db, path):
    """FIXGW-DB-008 | Every item write refuses it."""
    item = database.get_raw_item("OILP1")
    item.value = 42.0
    if path == "value":
        item.value = float("nan")
    elif path == "tuple":
        item.value = (float("nan"), False, False, False, False)
    else:
        item.set(float("nan"), old=False, bad=False, fail=False)
    # A writer that sends the NaN with bad clear still gets bad.
    assert _flags("OILP1") == (42.0, True)


def test_a_refused_write_fires_the_callbacks_with_the_bad_flag(db):
    """FIXGW-DB-008 | A refused write fires the callbacks with the bad flag."""
    seen = []
    database.callback_add("t", "OILP1", lambda k, v, u: seen.append(v), None)
    database.write("OILP1", 42.0)
    database.write("OILP1", float("nan"))
    assert seen[-1][0] == 42.0 and seen[-1][3] is True
    assert all(not (isinstance(v[0], float) and math.isnan(v[0])) for v in seen)


def test_a_refused_write_does_not_stamp_the_value(db):
    # The value kept is the old one, so its age is the old one's: a key
    # with a time to live also goes old if no finite value follows.
    """FIXGW-DB-008 | A refused write does not stamp the value."""
    item = database.get_raw_item("OILP1")
    item.value = 42.0
    item.timestamp -= 5.0
    database.write("OILP1", float("nan"))
    assert item.age > 4000
    assert database.read("OILP1")[2] is True   # old


# -- the clear rule -----------------------------------------------------


def test_the_next_finite_write_clears_the_bad_it_set(db):
    """FIXGW-DB-008 | The next finite write clears the bad it set."""
    database.write("OILP1", 42.0)
    database.write("OILP1", float("nan"))
    database.write("OILP1", 43.0)
    assert _flags("OILP1") == (43.0, False)


def test_a_finite_write_that_clamps_still_clears_it(db):
    """FIXGW-DB-008 | A finite write that clamps still clears it."""
    database.write("OILP1", float("nan"))
    database.write("OILP1", 500.0)
    assert _flags("OILP1") == (120.0, False)


def test_clearing_bad_by_hand_does_not_end_the_episode(db):
    # The value is still the stale one, so only a finite value ends it.
    """FIXGW-DB-008 | Clearing bad by hand does not end the episode."""
    item = database.get_raw_item("OILP1")
    database.write("OILP1", float("nan"))
    item.bad = False
    assert item.bad is True
    item.set(float("nan"), bad=False)
    assert item.bad is True
    database.write("OILP1", 44.0)
    assert item.bad is False


def test_a_writers_own_bad_flag_survives_the_finite_write(db):
    """FIXGW-DB-008 | A writers own bad flag survives the finite write."""
    item = database.get_raw_item("OILP1")
    item.set(42.0, bad=True)
    database.write("OILP1", float("nan"))
    item.set(43.0)                    # a finite value, the writer's flag left alone
    assert _flags("OILP1") == (43.0, True)
    item.bad = False
    assert _flags("OILP1") == (43.0, False)


def test_one_log_line_per_episode(db, caplog):
    """FIXGW-DB-008 | One log line per episode."""
    with caplog.at_level(logging.WARNING, logger="database"):
        for _ in range(5):
            database.write("OILP1", float("nan"))
        database.write("OILP1", 50.0)
        database.write("OILP1", 51.0)
        database.write("OILP1", float("inf"))
    lines = [r.getMessage() for r in caplog.records
             if r.levelno == logging.WARNING and "OILP1" in r.getMessage()]
    assert len(lines) == 3, lines
    assert "not a finite number" in lines[0] and "stays 60.0" in lines[0]
    assert "again" in lines[1]
    assert "inf" in lines[2]


# -- guardrails ---------------------------------------------------------


def test_int_bool_and_str_keys_are_unchanged(db):
    """FIXGW-DB-008 | Int bool and str keys are unchanged."""
    with pytest.raises(ValueError):
        database.write("COUNT", "nan")
    with pytest.raises(ValueError):
        database.write("COUNT", float("nan"))
    with pytest.raises(OverflowError):
        database.write("COUNT", float("inf"))
    database.write("SWITCH", float("nan"))
    assert database.read("SWITCH")[0] is False
    database.write("NAME", "nan")
    assert database.read("NAME")[0] == "nan"
    for key in ("COUNT", "SWITCH", "NAME"):
        assert database.read(key)[3] is False


def test_finite_clamping_is_unchanged(db):
    """Gap G1 in doc/pfd_path_requirements.md, not a requirement: a finite value past a
    bound is stored at the bound with bad clear. A fix that flags it turns the first two
    asserts red."""
    database.write("OILP1", 500.0)
    assert _flags("OILP1") == (120.0, False)
    database.write("OILP1", -5.0)
    assert _flags("OILP1") == (0.0, False)
    database.write("OILP1.lowAlarm", 500.0)
    assert database.read("OILP1.lowAlarm") == 120.0
    database.write("OILP1.lowAlarm", "None")
    assert database.read("OILP1.lowAlarm") is None


# -- aux values ---------------------------------------------------------


@pytest.mark.parametrize("aux", ["lowAlarm", "highAlarm", "lowWarn"])
def test_a_non_finite_aux_keeps_its_last_finite_value_and_the_item_reads_bad(db, aux):
    """FIXGW-DB-009 | A non finite aux keeps its last finite value and the item reads bad."""
    before = database.read("OILP1." + aux)
    for x in NON_FINITE:
        database.write("OILP1." + aux, x)
        assert database.read("OILP1." + aux) == before, x
        assert _flags("OILP1") == (60.0, True), x


def test_an_unset_aux_stays_unset(db):
    """FIXGW-DB-009 | An unset aux stays unset."""
    database.write("OILP1.lowWarn", "None")
    database.write("OILP1.lowWarn", float("nan"))
    assert database.read("OILP1.lowWarn") is None
    assert database.get_raw_item("OILP1").bad is True


def test_a_refused_aux_fires_the_item_callbacks_not_the_aux_ones(db):
    """FIXGW-DB-009 | A refused aux fires the item callbacks not the aux ones."""
    seen = []
    database.callback_add("t", "OILP1", lambda k, v, u: seen.append((k, v)), None)
    database.write("OILP1.lowAlarm", float("nan"))
    assert [k for k, _ in seen] == ["OILP1"]
    assert seen[0][1][3] is True


def test_only_that_aux_written_finite_or_none_clears_it(db):
    """FIXGW-DB-009 | Only that aux written finite or none clears it."""
    item = database.get_raw_item("OILP1")
    database.write("OILP1.lowAlarm", float("nan"))
    database.write("OILP1.highAlarm", float("nan"))
    database.write("OILP1", 61.0)               # a value write does not clear an aux
    database.write("OILP1.lowWarn", 31.0)       # nor does another aux
    assert item.bad is True
    database.write("OILP1.lowAlarm", 20.0)
    assert item.bad is True                     # highAlarm is still out
    database.write("OILP1.highAlarm", "None")
    assert item.bad is False
    assert database.read("OILP1.lowAlarm") == 20.0


# -- writer paths -------------------------------------------------------


class _Sock:
    def sendall(self, data):
        pass

    def shutdown(self, how):
        pass


def _netfix_connection():
    nf = netfix.Plugin("netfix", {"type": "server", "host": "127.0.0.1",
                                  "port": 0, "buffer_size": 1024}, None)
    return netfix.Connection(nf, _Sock(), ("127.0.0.1", 1))


def _replies(conn):
    out = []
    while not conn.queue.empty():
        out.append(conn.queue.get().decode())
    return out


@pytest.mark.parametrize("text", NON_FINITE_TEXT)
def test_netfix_w_write(db, text):
    """FIXGW-DB-008 | Netfix w write."""
    conn = _netfix_connection()
    conn.handle_request("@wOILP1;42.0")
    _replies(conn)
    conn.handle_request("@wOILP1;" + text)
    assert _flags("OILP1") == (42.0, True)
    # The reply tells the writer what the gateway holds: the kept value, bad.
    assert _replies(conn) == ["@wOILP1;42.0;00100\n"]


@pytest.mark.parametrize("text", NON_FINITE_TEXT)
def test_netfix_value_sentence(db, text):
    """FIXGW-DB-008 | Netfix value sentence."""
    conn = _netfix_connection()
    conn.handle_request("@sOILP1")
    conn.handle_request("OILP1;42.0;0000")
    _replies(conn)
    conn.handle_request("OILP1;{};0000".format(text))
    assert _flags("OILP1") == (42.0, True)
    # The client sent bad clear; the gateway set it, so the client is told.
    assert _replies(conn) == ["OILP1;42.0;00100\n"]
    conn.handle_request("OILP1;43.0;0000")
    assert _flags("OILP1") == (43.0, False)


@pytest.mark.parametrize("text", NON_FINITE_TEXT)
def test_netfix_w_aux_write(db, text):
    """FIXGW-DB-009 | Netfix w aux write."""
    conn = _netfix_connection()
    conn.handle_request("@wOILP1.lowAlarm;" + text)
    assert database.read("OILP1.lowAlarm") == 25.0
    assert database.get_raw_item("OILP1").bad is True
    assert _replies(conn) == ["@wOILP1.lowAlarm;25.0\n"]


# JSON (Python's) writes NaN and +/-Infinity, and json.load reads them back;
# a hand-edited file can also hold the text.
@pytest.mark.parametrize("saved", ["NaN", "Infinity", "-Infinity", '"-nan"', '"inf"'])
def test_state_persist_restore(db, tmp_path, saved):
    """FIXGW-DB-008 | State persist restore."""
    state_file = tmp_path / "persist_state.json"
    state_file.write_text('{"PITCHSET": %s}' % saved)
    database.write("PITCHSET", 2.5)
    pl = state_persist.Plugin("state_persist", {"state_file": str(state_file),
                                                "keys": ["PITCHSET"]}, {})
    pl.thread._restore()
    assert _flags("PITCHSET") == (2.5, True)


def test_state_persist_restore_of_an_aux(db, tmp_path):
    # state_persist subscribes to each key it saves, and an aux name cannot
    # be subscribed to, so no shipped config can persist one.  Its restore
    # still goes through the guarded write, shown here with the restore list
    # set directly.
    """FIXGW-DB-009 | State persist restore of an aux."""
    pl = state_persist.Plugin("state_persist", {"state_file": str(tmp_path / "s.json"),
                                                "keys": []}, {})
    pl.thread._to_restore = {"OILP1.lowAlarm": float("nan")}
    pl.thread._restore()
    assert database.read("OILP1.lowAlarm") == 25.0
    assert database.get_raw_item("OILP1").bad is True


@pytest.mark.parametrize("x", NON_FINITE)
def test_plugin_db_write(db, x):
    """FIXGW-DB-008 | Plugin db write."""
    p = plugin.PluginBase("test", {}, {})
    p.db_write("OILP1", 42.0)
    p.db_write("OILP1", x)
    assert _flags("OILP1") == (42.0, True)
    p.db_write("OILP1.lowAlarm", x)
    assert database.read("OILP1.lowAlarm") == 25.0


def test_init_file_aux(db, tmp_path):
    """FIXGW-DB-009 | Init file aux."""
    ini = tmp_path / "limits.ini"
    ini.write_text("OILP1.lowAlarm = nan\nOILP1.highAlarm = inf\n")
    database.load_init_file(str(ini))
    assert database.read("OILP1.lowAlarm") == 25.0
    assert database.read("OILP1.highAlarm") == 100.0
    assert database.get_raw_item("OILP1").bad is True


# -- annunciate ----------------------------------------------------------


def _alerter():
    p = annunciate.Plugin("annunciate", {"defaults": {
        "low_aux_point": "lowAlarm", "high_aux_point": "highAlarm",
        "deadband": 1.0, "start_bypass": None, "cond_bypass": "None",
    }, "items": [{"key": "OILP1"}]}, None)
    p.run()
    return p


@pytest.mark.parametrize("x", [float("nan"), float("inf"), float("-inf")])
def test_an_alarm_showing_is_not_cleared_by_a_non_finite_value(db, x):
    p = _alerter()
    p.db_write("OILP1", 10.0)                  # below lowAlarm 25
    assert database.read("OILP1")[1] is True
    p.db_write("OILP1", x)
    v, annunc, old, bad, fail, secfail = database.read("OILP1")
    assert (v, annunc, bad) == (10.0, True, True)
    p.stop()


@pytest.mark.parametrize("aux", ["lowAlarm", "highAlarm"])
@pytest.mark.parametrize("path", ["netfix", "plugin", "init file"])
def test_annunciate_still_alarms_on_a_limit_written_non_finite(db, tmp_path, aux, path):
    p = _alerter()
    if path == "netfix":
        _netfix_connection().handle_request("@wOILP1.{};nan".format(aux))
    elif path == "plugin":
        p.db_write("OILP1." + aux, float("nan"))
    else:
        ini = tmp_path / "limits.ini"
        ini.write_text("OILP1.{} = nan\n".format(aux))
        database.load_init_file(str(ini))
    p.db_write("OILP1", 10.0 if aux == "lowAlarm" else 110.0)
    assert database.read("OILP1")[1] is True
    p.stop()
