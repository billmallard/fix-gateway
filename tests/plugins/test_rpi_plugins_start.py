"""The rpi_* plugins that run their own thread start and stop (RPIRUN1).

Each plugin runs on its shipped connection config, with its hardware
library stubbed in sys.modules. PluginBase.run() refuses a plugin that is
not on its loop_body() template, so a plugin that called it first never
started its thread (AER-7765). rpi_bno055 has its own test.
"""

import importlib
import os
import sys
import time
import types

import pytest

from fixgw import cfg

CONNECTIONS = os.path.join(
    os.path.dirname(__file__), "..", "..", "src", "fixgw", "config", "connections"
)


class FakeGPIO(types.ModuleType):
    BCM = "BCM"
    IN = "IN"
    PUD_UP = "PUD_UP"
    PUD_DOWN = "PUD_DOWN"

    def __init__(self):
        super().__init__("RPi.GPIO")

    def setmode(self, mode):
        pass

    def setup(self, pin, direction, pull_up_down=None):
        pass

    def input(self, pin):
        return 0


def stub_gpio():
    gpio = FakeGPIO()
    rpi = types.ModuleType("RPi")
    rpi.GPIO = gpio
    return {"RPi": rpi, "RPi.GPIO": gpio}


def stub_bmp085():
    class BMP085:
        def __init__(self, mode=None):
            pass

        def read_altitude(self):
            return 100.0

        def read_temperature(self):
            return 15.0

        def read_pressure(self):
            return 101325

    pkg = types.ModuleType("Adafruit_BMP")
    mod = types.ModuleType("Adafruit_BMP.BMP085")
    mod.BMP085 = BMP085
    mod.BMP085_ULTRAHIGHRES = 3
    pkg.BMP085 = mod
    return {"Adafruit_BMP": pkg, "Adafruit_BMP.BMP085": mod}


def stub_virtualwire():
    rx = types.SimpleNamespace(ready=lambda: False, cancel=lambda: None)
    pigpio = types.ModuleType("pigpio")
    pigpio.pi = lambda: types.SimpleNamespace(stop=lambda: None)
    pkg = types.ModuleType("virtualwire")
    pkg.virtualwire = types.SimpleNamespace(rx=lambda _pi, _pin, _bps: rx)
    return {"pigpio": pigpio, "virtualwire": pkg}


def stub_mcp3008():
    class MCP3008:
        def __init__(self, **_kw):
            pass

        def read_adc(self, channel):
            return 512

    gpio = types.ModuleType("Adafruit_GPIO")
    spi = types.ModuleType("Adafruit_GPIO.SPI")
    spi.SpiDev = lambda port, device: None
    gpio.SPI = spi
    mcp = types.ModuleType("Adafruit_MCP3008")
    mcp.MCP3008 = MCP3008
    return {"Adafruit_GPIO": gpio, "Adafruit_GPIO.SPI": spi, "Adafruit_MCP3008": mcp}


PLUGINS = {
    "rpi_rotary_encoder": ("baro_rpi_rotary_encoder.yaml", stub_gpio),
    "rpi_button": ("rpi_buttons.yaml", stub_gpio),
    "rpi_bmp085": ("rpi_bmp085.yaml", stub_bmp085),
    "rpi_virtualwire": ("rpi_virtualwire.yaml", stub_virtualwire),
    "rpi_mcp3008": ("mcp3008.yaml", stub_mcp3008),
}


def shipped_config(filename):
    path = os.path.join(CONNECTIONS, filename)
    with open(path) as f:
        data, meta = cfg.parse_yaml_with_metadata(f, path)
    (name,) = data
    return name, data[name], meta


@pytest.mark.parametrize("module", sorted(PLUGINS))
def test_the_plugin_starts_and_stops(module, monkeypatch):
    filename, stubs = PLUGINS[module]
    for name, stub in stubs().items():
        monkeypatch.setitem(sys.modules, name, stub)
    mod = importlib.reload(importlib.import_module("fixgw.plugins." + module))

    # Every loop sleeps between passes; keep the passes quick. A delay that
    # is not a number still raises, as the real sleep would.
    real_sleep = time.sleep
    monkeypatch.setattr(mod.time, "sleep", lambda s: real_sleep(min(s, 0.002)))

    name, config, meta = shipped_config(filename)
    plugin = mod.Plugin(name, config, meta)
    writes = []
    plugin.db_write = lambda key, value: writes.append((key, value))
    plugin.db_read = lambda key: (29.92, False, False, False, False, False)

    plugin.start()
    try:
        deadline = time.monotonic() + 2.0
        while plugin.thread.count < 3 and time.monotonic() < deadline:
            real_sleep(0.005)
        # Three passes of the plugin's own loop, and the worker still alive.
        assert plugin.thread.count >= 3
        assert plugin.is_running()
    finally:
        plugin.shutdown()
    assert not plugin.thread.is_alive()
