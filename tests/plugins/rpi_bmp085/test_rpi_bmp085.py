"""rpi_bmp085: the altitude filter starts on the first sample (SRCSEED1).

The plugin smooths the sensor's altitude, 0.8 of the last value and 0.2 of
the new one. Started at 0, a start at 8000 ft wrote ALT about 1600 ft,
clean, and took over a second to come up (AER-9547).
"""

from types import ModuleType, SimpleNamespace
import importlib
import logging
import sys

import pytest

FEET_PER_METRE = 3.28083989502


@pytest.fixture
def sensor(monkeypatch):
    """The BMP085 stubbed, reading the altitudes in `feet` in turn, and a
    run() that stops after len(feet) passes. Returns the ALT writes."""
    state = SimpleNamespace(feet=[])

    class BMP085:
        def __init__(self, mode=None):
            pass

        def read_altitude(self):
            return state.feet.pop(0) / FEET_PER_METRE

        def read_temperature(self):
            return 15.0

        def read_pressure(self):
            return 101325

    pkg = ModuleType("Adafruit_BMP")
    mod = ModuleType("Adafruit_BMP.BMP085")
    mod.BMP085 = BMP085
    mod.BMP085_ULTRAHIGHRES = 3
    pkg.BMP085 = mod
    monkeypatch.setitem(sys.modules, "Adafruit_BMP", pkg)
    monkeypatch.setitem(sys.modules, "Adafruit_BMP.BMP085", mod)
    module = importlib.reload(importlib.import_module("fixgw.plugins.rpi_bmp085"))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)

    def run(feet, baro=29.92):
        state.feet = list(feet)
        alts = []

        def db_write(key, value):
            if key == "ALT":
                alts.append(value)
                thread.getout = not state.feet

        parent = SimpleNamespace(
            log=logging.getLogger("test.rpi_bmp085"),
            config={},
            db_write=db_write,
            db_read=lambda key: (baro, False, False, False, False, False),
        )
        thread = module.MainThread(parent)
        thread.run()
        return alts

    return run


def test_the_first_altitude_after_a_start_is_the_sample(sensor):
    """FIXGW-BMP-001 | The first altitude after a start is the sample."""
    alts = sensor([8000, 8100])
    assert alts[0] == pytest.approx(8000)
    # Later samples are smoothed: 0.8 of the last value, 0.2 of the new.
    assert alts[1] == pytest.approx(8020)


def test_the_first_altitude_is_corrected_by_baro(sensor):
    """FIXGW-BMP-001 | The first altitude is corrected by baro."""
    # 0.5 inHg above standard reads 500 ft higher, from the first write.
    alts = sensor([8000], baro=30.42)
    assert alts[0] == pytest.approx(8500)
