"""annunciate's flag_key (FUELMM3, AER-8928): an item's result written to a
bool key of its own, so a second level, a warn point, has a flag beside the
alarm point's annunciate bit.

Coverage:
  - The flag key follows the set point, with the deadband, and the source's
    annunciate bit is left to the alarm item
  - The flag is false while the source is old, bad or failed
  - An unset set point raises nothing; it does not fall back to Min
  - The flag key is written only when it changes
  - A flag key that is not a bool, or does not expand with the key, is
    refused; one named with a variable expands in step
"""
import io

import pytest

import fixgw.database as database
from fixgw.plugins import annunciate

DB_CONFIG = """
variables:
  t: 2

entries:
- key: FUELQt
  description: Fuel Quantity Tank %t
  type: float
  min: 0.0
  max: 100.0
  units: gal
  initial: 0.0
  tol: 2000
  aux: [lowWarn, lowAlarm]

- key: FUELLOWt
  description: Tank %t below its lowWarn
  type: bool
  tol: 0

- key: FUELLOWX
  description: one flag for every tank
  type: bool
  tol: 0

- key: FUELNUM
  description: not a bool
  type: float
  min: 0.0
  max: 1.0
  initial: 0.0
  tol: 0
"""

DEFAULTS = {"low_aux_point": "lowAlarm", "high_aux_point": "highAlarm",
            "deadband": 1.0, "start_bypass": None, "cond_bypass": "None"}

WARN = {"key": "FUELQt", "flag_key": "FUELLOWt", "low_aux_point": "lowWarn",
        "high_aux_point": None}


@pytest.fixture
def db():
    database.init(io.StringIO(DB_CONFIG))
    for n in (1, 2):
        database.write("FUELQ{}.lowWarn".format(n), 5.0)
        database.write("FUELQ{}.lowAlarm".format(n), 1.0)
    yield database


def _plugin(items):
    p = annunciate.Plugin("annunciate", {"defaults": DEFAULTS, "items": items}, None)
    p.run()
    return p


def _flag(n):
    return database.read("FUELLOW{}".format(n))[0]


def test_the_flag_follows_the_warn_point_and_leaves_the_bit_alone(db):
    p = _plugin([{"key": "FUELQt"}, WARN])
    db.write("FUELQ1", 10.0)
    assert _flag(1) is False
    db.write("FUELQ1", 4.5)
    assert _flag(1) is True
    assert db.get_raw_item("FUELQ1").annunciate is False  # the alarm's, at 1
    db.write("FUELQ1", 5.5)  # inside the deadband
    assert _flag(1) is True
    db.write("FUELQ1", 6.5)
    assert _flag(1) is False
    db.write("FUELQ1", 0.5)
    assert _flag(1) is True
    assert db.get_raw_item("FUELQ1").annunciate is True
    assert _flag(2) is False  # its own tank, never written
    p.stop()


@pytest.mark.parametrize("flag", ["old", "bad", "fail"])
def test_the_flag_is_false_while_the_source_is_untrusted(db, flag):
    p = _plugin([WARN])
    db.write("FUELQ1", 3.0)
    assert _flag(1) is True
    db.get_raw_item("FUELQ1").set(3.0, **{flag: True})
    assert _flag(1) is False
    db.get_raw_item("FUELQ1").set(3.0, old=False, bad=False, fail=False)
    assert _flag(1) is True
    p.stop()


def test_an_unset_point_raises_nothing(db):
    db.get_raw_item("FUELQ1").set_aux_value("lowWarn", "None")
    p = _plugin([WARN])
    db.write("FUELQ1", 0.0)  # at Min: below any fallback
    assert _flag(1) is False
    db.write("FUELQ1.lowWarn", 5.0)  # the installer sets it
    assert _flag(1) is True
    p.stop()


def test_the_flag_is_written_only_when_it_changes(db):
    p = _plugin([WARN])
    writes = []
    db.callback_add("t", "FUELLOW1", lambda k, x, u: writes.append(x[0]), None)
    for v in (10.0, 9.0, 3.0, 2.0, 2.5, 8.0, 9.0):
        db.write("FUELQ1", v)
    assert writes == [False, True, False]
    p.stop()


def test_a_flag_key_that_is_not_a_bool_is_refused(db):
    with pytest.raises(ValueError, match="not a bool key"):
        _plugin([dict(WARN, key="FUELQ1", flag_key="FUELNUM")])


def test_a_flag_key_that_does_not_expand_with_the_key_is_refused(db):
    with pytest.raises(ValueError, match="does not expand"):
        _plugin([dict(WARN, flag_key="FUELLOWX")])


def test_the_status_names_the_flag_key(db):
    p = _plugin([WARN])
    assert [str(i).splitlines()[1] for i in p.items] == [
        "  Flag Key: FUELLOW1", "  Flag Key: FUELLOW2"]
    p.stop()
