"""Stratux as a position source on a slot (STXPOS1, fix-gateway#685).

With position_slot set, the receiver's ownship report (0x0A) and geometric
altitude (0x0B) also write that position slot, GPSnLAT and the rest
(fixgw.position), which compute's position select copies into LAT, LONG, GS
and TRACK.  Without it the receiver writes the STX block only.  Bill's
ruling on the issue: shipped off; when on, slot 3, last in priority; NIC 0
or NACp 0 is no fix, so the slot is unhealthy.

Every frame goes through the real plugin on a UDP socket into the real
database; the select tests run the real compute plugin on the shipped
compute.yaml beside it.
"""

import pytest

from fixgw import cfg, position
import fixgw.plugins.compute as compute

from tests.plugins.stratux.test_ownship import geo, stratux_ownship
from tests.plugins.stratux.test_traffic import Gateway, ownship

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"

# A fix as Stratux sends it from its own GPS: NIC 8, NACp 9 (HFOM < 30 m).
LAT, LON, GS, TRK = 36.0986, -115.1739, 97.4, 271.0
# The 0x0B height, 5 ft per count (GDL90 3.8): 2500 ft.
HAE_RAW = 500

M_TO_FT = 1 / 0.3048
# GDL90 3.5.1.6 Table 10: NACp to the bound on the EPU, m.
NACP_EPU_M = {1: 18520.0, 2: 7408.0, 3: 3704.0, 4: 1852.0, 5: 926.0, 6: 555.6,
              7: 185.2, 8: 92.6, 9: 30.0, 10: 10.0, 11: 3.0}

SLOT3 = [position.slot_key(3, k) for k in position.GROUP]


def ff_id(caps):
    """A ForeFlight ID message (0x65 sub-ID 0, 39 bytes) with this
    capabilities mask, as Stratux's makeFFIDMessage builds it."""
    msg = bytearray(39)
    msg[0], msg[1], msg[2] = 0x65, 0x00, 1
    msg[3:11] = b"\xff" * 8
    msg[11:18] = b"Stratux"
    msg[35:39] = caps.to_bytes(4, "big")
    return bytes(msg)


def fix(nacp=9, track=TRK):
    return stratux_ownship(LAT, LON, 2175.0, GS, track, nacp)


def written(db, key):
    return db.get_raw_item(key).written


def flags(db, key):
    return dict(zip(("old", "bad", "fail"), db.read(key)[2:5]))


@pytest.fixture
def gw(database):
    g = Gateway(database, position_slot=3)
    yield g
    g.stop()


# --- Each field ---------------------------------------------------------------


def test_the_report_writes_position_speed_track_and_quality_to_the_slot(gw, database):
    gw.send(fix())
    assert database.read("GPS3LAT")[0] == pytest.approx(LAT, abs=2.2e-5)
    assert database.read("GPS3LONG")[0] == pytest.approx(LON, abs=2.2e-5)
    assert database.read("GPS3GS")[0] == 97
    # 271 deg at 8 bits, 1.40625 deg a count.
    assert database.read("GPS3TRACK")[0] == pytest.approx(271.0, abs=360 / 256)
    assert database.read("GPS3FIX_TYPE")[0] == 2
    # NACp 9 is HFOM < 30 m, in ft.
    assert database.read("GPS3ACCURACY_HORIZ")[0] == pytest.approx(30.0 * M_TO_FT)
    for key in ("GPS3LAT", "GPS3LONG", "GPS3GS", "GPS3TRACK", "GPS3FIX_TYPE",
                "GPS3ACCURACY_HORIZ"):
        assert flags(database, key) == {"old": False, "bad": False, "fail": False}, key


def test_each_nacp_code_is_its_epu_bound_in_feet(gw, database):
    for nacp, epu_m in NACP_EPU_M.items():
        gw.send(fix(nacp=nacp))
        assert database.read("GPS3ACCURACY_HORIZ")[0] == pytest.approx(epu_m * M_TO_FT), nacp


def test_the_stx_block_is_written_beside_the_slot(gw, database):
    gw.send(fix())
    assert database.read("STXLAT")[0] == pytest.approx(LAT, abs=2.2e-5)
    assert database.read("STXGS")[0] == 97
    assert database.read("STXNACP")[0] == 9


def test_a_heading_is_not_a_track(gw, database):
    # m = 2, true heading (GDL90 3.5.1.5 Table 9): no TRACK, the rest written.
    gw.send(ownship(misc=0x0A, nic=8, nacp=9, tt=0x40))
    assert not written(database, "GPS3TRACK")
    assert written(database, "GPS3LAT")


def test_an_invalid_ground_track_writes_no_track(gw, database):
    gw.send(fix(track=None))
    assert not written(database, "GPS3TRACK")
    assert written(database, "GPS3LAT")


def test_a_ground_speed_of_no_data_is_not_written(gw, database):
    gw.send(ownship(nic=8, nacp=9, hhh=0xFFF))
    assert not written(database, "GPS3GS")
    assert written(database, "GPS3LAT")


@pytest.mark.parametrize("nic, nacp", [(0, 9), (8, 0), (0, 0), (12, 9), (8, 15)])
def test_no_fix_writes_fix_type_0_and_nothing_else(gw, database, nic, nacp):
    gw.send(ownship(nic=nic, nacp=nacp), geo(HAE_RAW))
    assert database.read("GPS3FIX_TYPE")[0] == 0
    for key in SLOT3:
        if key != "GPS3FIX_TYPE":
            assert not written(database, key), key


def test_stratux_without_its_gps_sends_nacp_0_and_the_slot_has_no_fix(gw, database):
    # Its GPS lost, Stratux builds the report from our own ADS-B Out with
    # NACp 0 (main/gps.go isGPSValid): another receiver's position.
    gw.send(fix())
    gw.send(fix(nacp=0))
    assert database.read("GPS3FIX_TYPE")[0] == 0


def test_the_geometric_altitude_is_the_ellipsoid_height(gw, database):
    gw.send(fix(), geo(HAE_RAW))
    assert database.read("GPS3ELLIPSOID_ALT")[0] == 2500
    assert not written(database, "GPS3TALT")


def test_stratux_id_message_keeps_the_ellipsoid(gw, database):
    gw.send(ff_id(0x00), fix(), geo(HAE_RAW))
    assert database.read("GPS3ELLIPSOID_ALT")[0] == 2500
    assert not written(database, "GPS3TALT")


def test_an_id_message_saying_msl_makes_it_talt(gw, database):
    gw.send(ff_id(0x01), fix(), geo(HAE_RAW))
    assert database.read("GPS3TALT")[0] == 2500
    assert not written(database, "GPS3ELLIPSOID_ALT")
    # Bits 1-2 are the internet policy, not the datum.
    gw.send(ff_id(0x06), geo(HAE_RAW + 1))
    assert database.read("GPS3ELLIPSOID_ALT")[0] == 2505


def test_no_height_is_written_without_a_fix(gw, database):
    gw.send(fix(nacp=0), geo(HAE_RAW))
    assert not written(database, "GPS3ELLIPSOID_ALT")
    assert not written(database, "GPS3TALT")


def test_without_position_slot_no_slot_key_is_written(database):
    g = Gateway(database)
    try:
        g.send(fix(), geo(HAE_RAW))
        assert database.read("STXLAT")[0] == pytest.approx(LAT, abs=2.2e-5)
        for n in range(1, position.SLOTS + 1):
            for key in position.slot_keys(n).values():
                assert not written(database, key), key
        assert "Position" not in g.plugin.status
        assert position.claim_slot(3, "test", object()) is None
    finally:
        g.stop()


# --- The claim ----------------------------------------------------------------


def test_a_slot_another_source_holds_is_refused_and_the_rest_runs(database, caplog):
    assert position.claim_slot(3, "gpsd", object()) is None
    g = Gateway(database, position_slot=3)
    try:
        g.send(fix())
        for key in SLOT3:
            assert not written(database, key), key
        assert database.read("STXLAT")[0] == pytest.approx(LAT, abs=2.2e-5)
        assert g.plugin.status["Position"] == (
            "off: stratux: no position written: position slot 3 is already gpsd's")
        assert ("stratux: no position written: position slot 3 is already gpsd's; "
                "give this plugin another position_slot (1 to 3)") in caplog.text
    finally:
        g.stop()


@pytest.mark.parametrize("bad", [0, 4, "3", True])
def test_a_bad_position_slot_writes_no_slot(database, bad):
    g = Gateway(database, position_slot=bad)
    try:
        g.send(fix())
        assert g.plugin.status["Position"] == "off: bad position_slot"
        assert database.read("STXLAT")[0] == pytest.approx(LAT, abs=2.2e-5)
    finally:
        g.stop()


def test_the_slot_is_released_on_stop(database):
    g = Gateway(database, position_slot=3)
    assert g.plugin.status["Position"] == "slot 3"
    g.stop()
    g.plugin.thread.join(2.0)
    assert position.claim_slot(3, "test", object()) is None


# --- The select takes the Stratux slot last -----------------------------------


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(compute, "_now", lambda: now[0])
    return now


@pytest.fixture
def select(database, clock):
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = compute.Plugin("compute", cc["compute"], meta)
    pl.start()
    yield database
    pl.shutdown()


# The fix type first, so a slot without a fix is never healthy for a moment.
GPS1 = {"GPS_FIX_TYPE": 3, "LAT": 30.1, "LONG": -97.1, "TALT": 1100.0, "GS": 101.0,
        "TRACK": 11.0, "GPS_ACCURACY_HORIZ": 10.0}


def gps1(db, **change):
    for key, value in dict(GPS1, **change).items():
        db.write(position.slot_key(1, key), value)


def test_the_select_takes_stratux_only_while_the_better_slot_is_unhealthy(select, gw, clock):
    db = select
    gps1(db)
    gw.send(fix(), geo(HAE_RAW))
    assert db.read("POSUSED")[0] == 1
    assert db.read("LAT")[0] == pytest.approx(GPS1["LAT"])

    gps1(db, GPS_FIX_TYPE=1)                     # the real GPS loses its fix
    assert db.read("POSUSED")[0] == 3
    assert db.read("LAT")[0] == pytest.approx(LAT, abs=2.2e-5)
    assert db.read("LONG")[0] == pytest.approx(LON, abs=2.2e-5)
    assert db.read("GS")[0] == 97
    assert db.read("GPS_FIX_TYPE")[0] == 2
    assert db.read("GPS_ELLIPSOID_ALT")[0] == 2500
    # Stratux sends no MSL height: TALT fails, never slot 1's 1100 ft.
    assert flags(db, "TALT")["fail"]
    # NACp 9, HFOM < 30 m, never slot 1's 10 ft.
    assert db.read("GPS_ACCURACY_HORIZ")[0] == pytest.approx(30.0 * M_TO_FT)

    gps1(db)                                     # back, but not yet settled
    assert db.read("POSUSED")[0] == 3
    clock[0] += 11.0
    gw.send(fix())
    gps1(db)
    assert db.read("POSUSED")[0] == 1
    assert db.read("LAT")[0] == pytest.approx(GPS1["LAT"])


def test_a_stratux_slot_with_no_fix_is_never_taken(select, gw):
    db = select
    gps1(db, GPS_FIX_TYPE=1)                     # slot 1 written, no fix
    gw.send(fix(nacp=0))
    assert db.read("POSUSED")[0] == 0
    gw.send(fix())
    assert db.read("POSUSED")[0] == 3
    gw.send(fix(nacp=0))                         # Stratux loses its GPS
    # No slot is healthy, so the one in use holds, saying why.
    assert db.read("POSUSED")[0] == 3
    assert db.read("GPS_FIX_TYPE")[0] == 0
    gps1(db)
    assert db.read("POSUSED")[0] == 1
