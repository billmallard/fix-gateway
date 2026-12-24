"""X-Plane writes the pilot's indicated altitude into ALT, not MSL (PROV2).

The shipped ``connections/xplane.yaml`` used to map Data Output row 20's
alt_ft_msl into ALT, so the tape showed true altitude whatever the altimeter
setting. ALT is "Indicated Altitude": it now comes from the pilot-side
altimeter dataref, and row 20 leaves it alone so the key has one path.

This runs the shipped recv and datarefs maps, without a sim, into the real
database.
"""

import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

import fixgw.database as database
from fixgw.plugins.xplane import HEADER, MainThread
from fixgw.plugins.xplane.autopilot import TARGET_KEYS

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"
INDICATED = "sim/cockpit2/gauges/indicators/altitude_ft_pilot"


def shipped_xplane():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


@pytest.fixture
def xp():
    database.init(str(CONFIG / "database.yaml"))
    cfg = shipped_xplane()
    parent = MagicMock()
    parent.config = {"recv": cfg["recv"], "datarefs": cfg["datarefs"]}
    parent.db_write = database.write
    with patch("socket.socket"):
        yield MainThread(parent)


def row(idx, floats):
    return HEADER + b"\x00" + struct.pack("<i", idx) + struct.pack("<8f", *floats)


def rref(xp, dref, value):
    idx = {e[1]: i for i, e in xp.dataref_map.items()}[dref]
    return b"RREF," + struct.pack("<If", idx, value)


def test_alt_is_read_from_the_pilot_altimeter_and_not_from_row_20():
    cfg = shipped_xplane()
    assert cfg["datarefs"]["ALT"] == INDICATED
    assert "ALT" not in cfg["recv"][20]
    # The autopilot adapter would drop a target row; ALT must not be one.
    assert "ALT" not in TARGET_KEYS


def test_alt_follows_the_indicated_altitude_not_msl(xp):
    database.write("ALT", 0.0)
    # 5,000 ft true, at a setting 0.20 inHg above standard air: the
    # altimeter reads about 200 ft high.
    xp._ingest_packet(row(20, [37.5, -122.25, 5000.0, 4980.0, 0, 0, 0, 0]))
    assert database.read("GPS1LAT")[0] == pytest.approx(37.5)
    assert database.read("ALT")[0] == 0.0
    xp._ingest_rref(rref(xp, INDICATED, 5200.0))
    assert database.read("ALT")[0] == pytest.approx(5200.0)
    # TALT keeps the geometric height for the SVS camera.
    assert any(e[0] == "GPS1TALT" and e[1] == "sim/flightmodel/position/elevation"
               for e in xp.dataref_map.values())
