"""The shipped CHT and EGT low alarms on a cold start (AER-6137, AER-8763).

A cold engine reads below its low CHT and EGT alarms, so every start used
to annunciate them all until the engine warmed.  Bill's first ruling
(2026-11-20) held the low alarms for a fixed 30 s from engine start; on a
cold morning a cylinder is still below its alarm then, and with CAS each
one became a warning.  His ruling of 2026-12-23 ends the hold per cylinder
instead: when that cylinder first reads above its low alarm (plus the
deadband), or when IAS reaches IAS.Vgnd, whichever comes first.  High
alarms never wait.

Engine start is TACH1 reaching 500 rpm with IAS below IAS.Vgnd.  These tests
run the real plugin on the shipped annunciate.yaml, database and
default.ini.  The hold has no clock, so neither do the tests.
"""

import time

import pytest

from fixgw import cfg
from fixgw.plugins import annunciate

ANNUNCIATE_YAML = "src/fixgw/config/connections/annunciate.yaml"
DEFAULT_INI = "src/fixgw/config/init_data/default.ini"

# default.ini: CHTec.lowAlarm 80.3, highAlarm 232.2; EGTec 380 and 650 degC.
# The deadband is 1% of each key's range: 10 degC for both.
COLD = {"CHT": 20.0, "EGT": 20.0}
WARM = {"CHT": 150.0, "EGT": 500.0}
HOT = {"CHT": 240.0, "EGT": 660.0}
# Above the low alarm, inside its deadband: not yet warm
EDGE = {"CHT": 85.0, "EGT": 385.0}


def _value(table, key):
    return table[key[:3]]


def _start(database, ini=True):
    if ini:
        database.load_init_file(DEFAULT_INI)  # the server's loader
    with open(ANNUNCIATE_YAML) as f:
        conf, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = annunciate.Plugin("annunciate", conf["annunciate"], meta)
    pl.run()
    return pl


@pytest.fixture
def gw(database):
    pl = _start(database)
    yield database
    pl.stop()


def _keys(db):
    # Every cylinder the database declares (CHTec, EGTec; c: 6 shipped)
    return [f"{k}1{c}" for k in ("CHT", "EGT") for c in range(1, db.variables["c"] + 1)]


def _write(db, table, keys=None):
    keys = keys or _keys(db)
    for key in keys:
        db.write(key, _value(table, key))
    return {key: db.get_raw_item(key).annunciate for key in keys}


def _all(flag):
    from fixgw import database

    return {key: flag for key in _keys(database)}


def _cold_start(db):
    """Engine stopped on the ground, cold; then the engine starts."""
    db.write("IAS", 0.0)
    db.write("TACH1", 0.0)
    _write(db, COLD)
    db.write("TACH1", 1000.0)


def test_the_shipped_config_names_no_fixed_period():
    with open(ANNUNCIATE_YAML) as f:
        items = cfg.from_yaml(f.read())["annunciate"]["items"]
    specs = [i["warmup"] for i in items if "warmup" in i]
    # CHT, EGT, and fuel pressure's alarm and warn items (FUELMM3)
    assert len(specs) == 4
    assert all(set(s) == {"start", "on_ground"} for s in specs)


def test_every_cylinder_is_covered(gw):
    assert len(_keys(gw)) == 2 * gw.variables["c"] == 12


def test_engine_stopped_on_ground_cold_sets_no_flag(gw):
    gw.write("TACH1", 0.0)
    gw.write("IAS", 0.0)
    assert _write(gw, COLD) == _all(False)


def test_a_cold_engine_on_the_ground_sets_no_flag_however_long(gw, monkeypatch):
    """The cold-morning case: ten minutes of idle and taxi below the low
    alarms raise nothing.  Under the 30 s rule every cylinder alarmed.  The
    monotonic clock is moved on, as the old rule's timer read it; the hold
    does not read a clock at all."""
    now = [time.monotonic()]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    _cold_start(gw)
    for _ in range(60):
        now[0] += 10.0
        gw.write("TACH1", 1000.0)
        assert _write(gw, COLD) == _all(False)


def test_inside_the_deadband_is_not_yet_warm(gw):
    _cold_start(gw)
    _write(gw, EDGE)
    assert _write(gw, COLD) == _all(False)


def test_a_cylinder_that_has_warmed_alarms_when_it_cools(gw):
    """The hold ends per cylinder: CHT 3 warms and then drops below its
    low alarm on the ground, and only CHT 3 alarms."""
    _cold_start(gw)
    gw.write("CHT13", 150.0)
    flags = _write(gw, COLD)
    assert flags == dict(_all(False), CHT13=True)


def test_the_take_off_roll_ends_every_hold(gw):
    """A cylinder that never warms (a dead cylinder) alarms once IAS
    reaches IAS.Vgnd, at the start of the take-off roll."""
    _cold_start(gw)
    assert _write(gw, COLD) == _all(False)
    gw.write("IAS", 45.0)
    assert _write(gw, COLD) == _all(True)


def test_the_hold_does_not_come_back_on_slowing(gw):
    """After a rejected take-off, slowing below IAS.Vgnd again is not a new
    engine start: the alarms stay armed."""
    _cold_start(gw)
    gw.write("IAS", 45.0)
    _write(gw, COLD)
    gw.write("IAS", 10.0)
    assert _write(gw, COLD) == _all(True)


def test_untrusted_airspeed_ends_the_hold(gw):
    """An on-ground condition that can no longer be trusted ends the hold:
    a lost airspeed leaves the alarms armed, never silenced."""
    _cold_start(gw)
    gw.get_raw_item("IAS").fail = True
    assert _write(gw, COLD) == _all(True)


def test_a_high_alarm_does_not_wait(gw):
    _cold_start(gw)
    assert _write(gw, HOT) == _all(True)


def test_warm_sets_no_flag(gw):
    _cold_start(gw)
    assert _write(gw, WARM) == _all(False)


def test_engine_started_before_the_gateway_is_still_held(gw):
    # Avionics master on after start: the first TACH1 reading is running
    gw.write("IAS", 0.0)
    gw.write("TACH1", 1100.0)
    assert _write(gw, COLD) == _all(False)
    gw.write("IAS", 45.0)
    assert _write(gw, COLD) == _all(True)


def test_gateway_restarted_in_flight_starts_no_hold(gw):
    gw.write("IAS", 120.0)
    gw.write("TACH1", 2400.0)
    assert _write(gw, COLD) == _all(True)


def test_tach_recovering_in_flight_starts_no_hold(gw):
    gw.write("IAS", 120.0)
    gw.write("TACH1", 2400.0)
    gw.get_raw_item("TACH1").fail = True
    gw.write("TACH1", 0.0)
    gw.get_raw_item("TACH1").fail = False
    gw.write("TACH1", 2400.0)
    assert _write(gw, COLD) == _all(True)


def test_tach_reading_zero_in_flight_leaves_alarms_armed(gw):
    gw.write("IAS", 120.0)
    gw.write("TACH1", 0.0)
    assert _write(gw, COLD) == _all(True)


def test_start_with_airspeed_untrusted_starts_no_hold(gw):
    # No trusted on-ground reading at start: the alarm stays armed
    gw.write("IAS", 0.0)
    gw.write("TACH1", 0.0)
    gw.get_raw_item("IAS").timestamp = time.time() - 3.0  # timed out
    gw.write("TACH1", 1000.0)
    assert _write(gw, COLD) == _all(True)


def test_tach_failed_at_start_starts_no_hold(gw):
    gw.write("IAS", 0.0)
    gw.write("TACH1", 0.0)
    gw.get_raw_item("TACH1").fail = True
    gw.write("TACH1", 1000.0)
    assert _write(gw, COLD) == _all(True)


def test_a_restart_on_the_ground_holds_again(gw):
    _cold_start(gw)
    _write(gw, WARM)  # warm: every hold over
    gw.write("TACH1", 0.0)  # shut down
    _write(gw, COLD)  # stopped on the ground: bypassed
    gw.write("TACH1", 1000.0)  # restart
    assert _write(gw, COLD) == _all(False)


def test_engine_running_on_the_ground_restarts_no_hold(gw):
    # Taxi after warming: rpm moving above 500 is not a new start
    _cold_start(gw)
    _write(gw, WARM)
    gw.write("TACH1", 1800.0)
    gw.write("TACH1", 900.0)
    assert _write(gw, COLD) == _all(True)


def test_an_old_spec_with_seconds_loads_and_is_warned(database, caplog):
    """An install's edited annunciate.yaml from before AER-8763 still names
    seconds: TACH1.warmup and default: 30.  It loads, the fixed period is
    not used, and the log says so once."""
    database.load_init_file(DEFAULT_INI)
    with open(ANNUNCIATE_YAML) as f:
        conf, meta = cfg.from_yaml(f.read(), metadata=True)
    for item in conf["annunciate"]["items"]:
        if "warmup" in item:
            item["warmup"] = dict(item["warmup"], seconds="TACH1.warmup",
                                  default=30)
    pl = annunciate.Plugin("annunciate", conf["annunciate"], meta)
    with caplog.at_level("WARNING"):
        pl.run()
    try:
        warned = [r for r in caplog.records if r.levelno >= 30
                  and "no longer used" in r.getMessage()]
        assert len(warned) == 1
        _cold_start(database)
        assert _write(database, COLD) == _all(False)
    finally:
        pl.stop()
