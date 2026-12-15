"""FTIME is read from the spec's Flight Time, 1350 (CFX1, AER-6930).

canfix-spec puts Flight Time at 1350 (0x546), UINT hours x0.1, and 1349
(0x545) is Strut Pressure #4.  python-canfix 0.3.0 still has the older table,
Flight Time at 1349 and Strut Pressure #3 (x0.01) at 1350.  The frames here
are built by hand to the spec, so the library's table cannot hide a wrong row.
"""

import struct

import can
import pytest

import fixgw.plugins.canfix
from fixgw import cfg
from tests.waiting import wait_until


def _spec_frame(canid, raw, index=0):
    # node, index, function code, then the UINT value little-endian
    return can.Message(arbitration_id=canid, is_extended_id=False,
                       data=bytes([0x30, index, 0]) + struct.pack("<H", raw))


@pytest.fixture(params=["map.yaml", "two_lane_map.yaml"])
def shipped(request, config_data, database):
    cc, cc_meta = cfg.from_yaml(
        config_data.replace(
            "tests/config/canfix/map.yaml", "src/fixgw/config/canfix/" + request.param
        ),
        metadata=True,
    )
    pl = fixgw.plugins.canfix.Plugin("canfix", cc, cc_meta)
    pl.start()
    bus = can.Bus(cc["channel"], interface=cc["interface"])
    wait_until(pl.is_running)
    yield pl, bus
    pl.stop()
    bus.shutdown()


def test_a_spec_flight_time_frame_reaches_ftime(shipped, database):
    pl, bus = shipped
    bus.send(_spec_frame(0x546, 1234))  # 123.4 hours
    wait_until(lambda: database.read("FTIME")[0] == pytest.approx(123.4))
    assert database.read("FTIME")[0] == pytest.approx(123.4)
    assert pl.get_status()["Invalid Frames"] == 0


def test_a_spec_strut_pressure_frame_does_not_reach_ftime(shipped, database):
    pl, bus = shipped
    database.write("FTIME", 5.0)
    bus.send(_spec_frame(0x545, 1500))  # Strut Pressure #4, 15.00 psi
    # 0x545 is unmapped: the frame is handled once the plugin counts it ignored.
    wait_until(lambda: pl.get_status()["Ignored Frames"] == 1)
    assert database.read("FTIME")[0] == 5.0
