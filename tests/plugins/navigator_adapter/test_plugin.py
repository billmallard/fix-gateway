"""Tests for the navigator_adapter Plugin class.

Covers adapter registry lookup, unknown adapter rejection, and get_status().
Serial I/O is not exercised (no port opened).
"""

import unittest
from unittest.mock import MagicMock

from fixgw.plugins.navigator_adapter import Plugin, _ADAPTERS
from fixgw.plugins.navigator_adapter.adapters.garmin_nmea import GarminNmeaAdapter


def _make_plugin(adapter_name="garmin_nmea", extra=None):
    config = {"port": "/dev/null", "baud": "9600", "adapter": adapter_name}
    if extra:
        config.update(extra)
    p = Plugin.__new__(Plugin)
    p.log = MagicMock()
    p.config = config

    # Call __init__ via PluginBase without the thread machinery
    from fixgw.plugins.navigator_adapter import Plugin as P
    P.__init__(p, "test_navigator", config, None)
    return p


class TestPluginRegistry(unittest.TestCase):

    def test_garmin_nmea_in_registry(self):
        self.assertIn("garmin_nmea", _ADAPTERS)
        self.assertIs(_ADAPTERS["garmin_nmea"], GarminNmeaAdapter)

    def test_unknown_adapter_raises(self):
        with self.assertRaises((ValueError, Exception)):
            _make_plugin(adapter_name="nonexistent_vendor")

    def test_known_adapter_instantiates(self):
        p = _make_plugin("garmin_nmea")
        self.assertIsInstance(p._adapter, GarminNmeaAdapter)

    def test_get_status_keys(self):
        p = _make_plugin("garmin_nmea")
        status = p.get_status()
        self.assertIn("Adapter", status)
        self.assertIn("Parse Errors", status)
        self.assertIn("Last Sentence", status)

    def test_get_status_adapter_name(self):
        p = _make_plugin("garmin_nmea")
        self.assertEqual(p.get_status()["Adapter"], "garmin_nmea")

    def test_custom_cdi_scale_stored(self):
        p = _make_plugin("garmin_nmea", {"cdi_full_scale_nm": "0.3"})
        self.assertAlmostEqual(p._thread.cdi_full_scale_nm, 0.3, places=4)


if __name__ == "__main__":
    unittest.main()


class TestPositionSlot(unittest.TestCase):
    def tearDown(self):
        from fixgw import autopilot
        autopilot.release_all()

    def _start(self, p):
        p.log = MagicMock()
        p._thread.start = MagicMock()
        p.db_get_item = MagicMock()
        p.run()

    def test_the_plugin_takes_its_slot_and_gives_it_back(self):
        from fixgw import position
        p = _make_plugin("garmin_nmea", {"position_slot": 2})
        self._start(p)
        self.assertEqual(p._thread.slot, 2)
        self.assertEqual(position.claim_slot(2, "x", object()), "test_navigator")
        p._thread.is_alive = MagicMock(return_value=False)
        p.stop()
        self.assertIsNone(position.claim_slot(2, "x", object()))

    def test_a_slot_another_source_holds_writes_no_position(self):
        from fixgw import position
        self.assertIsNone(position.claim_slot(1, "gpsd", object()))
        p = _make_plugin("garmin_nmea")
        self._start(p)
        self.assertIsNone(p._thread.slot)
        p.log.error.assert_called_once_with(
            "test_navigator: no position written: position slot 1 is already gpsd's; "
            "give this plugin another position_slot (1 to 3)")
        p._thread.is_alive = MagicMock(return_value=False)
        p.stop()

    def test_a_bad_slot_is_a_config_error(self):
        with self.assertRaises(ValueError):
            _make_plugin("garmin_nmea", {"position_slot": 4})
