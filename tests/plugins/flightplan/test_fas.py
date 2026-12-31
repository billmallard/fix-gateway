"""VNAV2c (fix-gateway#664): the engine re-computes a FAS data block's
CRC-32Q from the pack's decoded columns.

The blocks are the FAA's, from makerplane-data's CIFP fixture
(kssf_fas.py): each must re-compute to the CRC the FAA published, and a
change to any one column the CRC wraps must not.
"""

import pytest

from fixgw.plugins.flightplan import fas

from . import kssf_fas as fx


@pytest.mark.parametrize("row", [fx.KSSF_FAS, fx.PAMR_LPV_FAS, fx.PAMR_LP_FAS, fx.LP_02A_FAS],
                         ids=["KSSF-R28", "PAMR-R08-Y", "PAMR-R08-Z", "02A-R08"])
def test_the_faas_blocks_re_compute_to_their_published_crc(row):
    assert fas.crc(row) == row["crc"]
    assert fas.crc_ok(row)


def test_the_off_grid_ltp_longitude_rounds_to_the_nearest_step():
    # PAMR R08-Y's LTP longitude ends ...7784 in 0.0001 arc-seconds; only
    # the nearest 0.0005 step, ...7785, gives the FAA's CRC.
    row = dict(fx.PAMR_LPV_FAS)
    tenth_ms = round(row["ltp_lon"] * 36_000_000.0)
    assert tenth_ms % 5 != 0
    assert fas.crc(row) == "39AFF456"


#: A changed value for each column the CRC wraps, one step of its
#: resolution where it has one.
CHANGED = {
    "airport": "KSSG", "runway": "RW28L", "route_indicator": "Y", "operation_type": 1, "sbas_provider": 1,
    "ref_path_data_selector": 1, "ref_path_ident": "W28B", "apd": 1, "ltp_lat": 29.3355638889 + 0.0005 / 3600,
    "ltp_lon": -98.4656193056 + 0.0005 / 3600, "ltp_ellipsoid_height_m": 146.8,
    "fpap_lat": 29.3409454167 + 0.0005 / 3600, "fpap_lon": -98.4932627778 + 0.0005 / 3600,
    "glidepath_angle_deg": 3.01, "tch": 40.1, "tch_units": "M", "course_width_m": 107.0,
    "length_offset_m": 1232, "hal_m": 40.2, "val_m": 50.2,
}


@pytest.mark.parametrize("column", fas.COLUMNS)
def test_a_change_to_any_wrapped_column_fails_the_crc(column):
    assert set(CHANGED) == set(fas.COLUMNS)
    row = dict(fx.KSSF_FAS, **{column: CHANGED[column]})
    assert not fas.crc_ok(row)


@pytest.mark.parametrize("column, value", [("runway", "RX28"), ("tch_units", "X"), ("glidepath_angle_deg", None),
                                           ("hal_m", 60.0), ("airport", "KSSFX")])
def test_a_block_that_does_not_encode_has_no_crc(column, value):
    # HAL 60 m is 300 steps of 0.2 m, past the field's 8 bits.
    row = dict(fx.KSSF_FAS, **{column: value})
    assert fas.crc(row) is None
    assert not fas.crc_ok(row)


def test_the_columns_outside_the_wrap_do_not_change_the_crc():
    # The continuation's orthometric heights and channel, and the cycle.
    row = dict(fx.KSSF_FAS, ltp_orthometric_height_m=0.0, gnss_channel=40000, cycle="2701", area="CAN")
    assert fas.crc_ok(row)
