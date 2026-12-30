"""rpi_bno055 and the PITCHSET pitch offset (PSET1, fix-gateway#316).

The plugin runs against the shipped database. Adafruit_BNO055 is stubbed in
sys.modules, as the rotary-encoder test stubs RPi.GPIO.
"""

import json
import os
import sys
import time
import types

import pytest
import yaml

STATE_PERSIST_YAML = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "src", "fixgw", "config",
    "connections", "state_persist.yaml",
)

# read_euler pitch -180 comes out of the plugin's axis remap as pitch 0.
LEVEL = (0.0, 0.0, -180.0)


class FakeBNO:
    def __init__(self, serial_port=None, rst=None):
        self.thread = None

    def begin(self):
        return True

    def read_euler(self):
        self.thread.getout = True  # one pass of the loop
        return LEVEL

    def read_accelerometer(self):
        return 0.0, 0.0, 0.0

    def get_calibration_status(self):
        return 3, 3, 3, 3


class FakeLog:
    def __getattr__(self, name):
        return lambda *a, **k: None


class Parent:
    """The plugin's db calls, straight onto the real database."""

    def __init__(self, database):
        self.log = FakeLog()
        self.db_read = database.read
        self.db_write = database.plugin_write


@pytest.fixture
def bno(monkeypatch):
    pkg = types.ModuleType("Adafruit_BNO055")
    pkg.BNO055 = types.SimpleNamespace(BNO055=FakeBNO)
    monkeypatch.setitem(sys.modules, "Adafruit_BNO055", pkg)
    monkeypatch.setitem(sys.modules, "Adafruit_BNO055.BNO055", pkg.BNO055)
    monkeypatch.delitem(sys.modules, "fixgw.plugins.rpi_bno055", raising=False)
    import fixgw.plugins.rpi_bno055 as mod

    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    return mod


def run_once(mod, database):
    thread = mod.MainThread(Parent(database))
    thread.bno.thread = thread
    thread.run()
    return database.read("PITCH")[0]


def test_a_level_sensor_reads_pitch_zero_with_no_offset(bno, database):
    """FIXGW-BNO-002 | A level sensor reads pitch zero with no offset."""
    assert run_once(bno, database) == 0


def test_a_valid_offset_is_applied(bno, database):
    """FIXGW-BNO-001 | A valid offset is applied."""
    database.write("PITCHSET", 5.0)
    assert run_once(bno, database) == 5


def test_a_fractional_offset_is_applied_whole(bno, database):
    # The pyEfis system menu sets the offset in 0.1 deg steps (PSET2): the
    # confirmed value is what moves PITCH, not its whole-degree part.
    """FIXGW-BNO-001 | A fractional offset is applied whole."""
    database.write("PITCHSET", 2.7)
    assert run_once(bno, database) == pytest.approx(2.7)
    database.write("PITCHSET", -0.4)
    assert run_once(bno, database) == pytest.approx(-0.4)


def test_pitchset_write_past_the_bound_is_clamped_to_ten(database):
    """FIXGW-BNO-001 | Pitchset write past the bound is clamped to ten."""
    database.write("PITCHSET", 45.0)
    assert database.read("PITCHSET")[0] == 10.0
    database.write("PITCHSET", -45.0)
    assert database.read("PITCHSET")[0] == -10.0


def test_an_offset_past_the_bound_never_moves_pitch_past_it(bno, database):
    # A custom database with a wider PITCHSET: the plugin clamps on its own.
    """FIXGW-BNO-001 | An offset past the bound never moves pitch past it."""
    item = database.get_raw_item("PITCHSET")
    item.min, item.max = -180.0, 180.0
    database.write("PITCHSET", 45.0)
    assert run_once(bno, database) == 10
    database.write("PITCHSET", -45.0)
    assert run_once(bno, database) == -10


@pytest.mark.parametrize("flag", ["bad", "fail", "old"])
def test_an_offset_flagged_invalid_is_not_applied(bno, database, flag):
    """FIXGW-BNO-001 | An offset flagged invalid is not applied."""
    database.write("PITCHSET", 5.0)
    setattr(database.get_raw_item("PITCHSET"), flag, True)
    assert run_once(bno, database) == 0


@pytest.mark.parametrize("text", ["nan", "-nan"])
def test_an_offset_that_is_not_a_number_is_not_applied(bno, database, text):
    # A NaN passes the database's min/max clamp (every comparison with it is
    # false) and is stored with clean flags; min(10.0, nan) is 10.0, so the
    # plugin applied the full bound (AER-8000). netfix hands "@wPITCHSET;nan"
    # to plugin_write as text, and state_persist restores a saved NaN from
    # JSON at every boot.
    """FIXGW-BNO-001 | An offset that is not a number is not applied."""
    database.write("PITCHSET", 5.0)
    database.plugin_write("PITCHSET", text)
    assert run_once(bno, database) == 0
    database.write("PITCHSET", json.loads(json.dumps(float(text))))
    assert run_once(bno, database) == 0


def test_a_held_offset_does_not_go_old(bno, database):
    # tol 0: set once and left alone, it stays valid and stays applied.
    """FIXGW-BNO-001 | A held offset does not go old."""
    database.write("PITCHSET", 5.0)
    item = database.get_raw_item("PITCHSET")
    item.timestamp = time.time() - 3600
    assert database.read("PITCHSET")[2] is False
    assert run_once(bno, database) == 5


def test_the_plugin_starts_and_stops(bno, database, monkeypatch):
    # The base's run() refuses a plugin that is not on its loop_body()
    # template; this plugin called it first, so it never started.
    monkeypatch.setattr(FakeBNO, "read_euler", lambda self: LEVEL)
    plugin = bno.Plugin("bno055", {}, {})
    plugin.start()
    try:
        assert plugin.is_running()
    finally:
        plugin.shutdown()
    assert not plugin.thread.is_alive()


def test_state_persist_holds_pitchset_across_a_restart():
    """FIXGW-BNO-001 | State persist holds pitchset across a restart."""
    with open(STATE_PERSIST_YAML) as f:
        keys = yaml.safe_load(f)["state_persist"]["keys"]
    assert "PITCHSET" in keys


def test_acceleration_is_written_in_g(bno, database, monkeypatch):
    # read_accelerometer returns m/s^2 (Adafruit_BNO055/BNO055.py), and ALAT,
    # ANORM and ALONG are in g. Dividing by 60 read 1 g as about 0.16 g, so
    # the slip ball barely moved (BRF43, fix-gateway#460). The plugin negates
    # each axis for the board's mounting.
    """FIXGW-BNO-002 | Acceleration is written in g."""
    g = 9.80665
    monkeypatch.setattr(FakeBNO, "read_accelerometer",
                        lambda self: (-0.5 * g, -1.0 * g, -0.25 * g))
    run_once(bno, database)
    assert database.read("ALAT")[0] == pytest.approx(0.5)
    assert database.read("ANORM")[0] == pytest.approx(1.0)
    assert database.read("ALONG")[0] == pytest.approx(0.25)
