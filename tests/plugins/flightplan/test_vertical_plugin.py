"""VNAV2b (fix-gateway#663) through the real database: the eight vertical
keys on the bus, from a route committed by the editor, the procedures
pack on disk and the VPL and TALT inputs.

The engine's rules are in test_vertical.py; this checks the wiring.
"""

import pytest

import fixgw.plugins.flightplan as flightplan

from . import kssf_fas as kf
from . import vnav_fixture as fx
from .test_plugin import make_config, write_route

VERTICAL_KEYS = ("FPLAPRLVL", "FPLVMODE", "FPLVDEV", "FPLVDEVFS", "FPLVDEVV", "FPLVFLGC", "FPLGSI", "FPLGSV")


def bus(database):
    return {k: database.read(k)[0] for k in VERTICAL_KEYS}


def fly(database, pl, nm_before_map, talt):
    database.write("TALT", talt)
    database.write("LAT", 0.0)
    database.write("LONG", fx.lon_before_map(nm_before_map))
    pl.thread._run_update_cycle()


@pytest.fixture
def plugin(database, tmp_path):
    pack = fx.write_pack(tmp_path / "procedures.sqlite")
    pl = flightplan.Plugin("flightplan", make_config(tmp_path, procedures_pack=pack), {})
    database.write("GPS_FIX_TYPE", 3)
    database.write("GPS_ACCURACY_HORIZ", 30.0)
    database.write("GS", 120.0)
    database.write("MAGVAR", 0.0)
    write_route(database, fx.route(), name="R28", seq=1, segments=fx.segments(), aprtype="RNAV", dbcyc=fx.CYCLE)
    database.write("FPLCMD", "1 ACT 2")
    return pl


def test_the_commit_looks_up_the_coded_path(database, plugin):
    assert plugin.thread.engine.vertical.path == fx.coded_path()
    assert plugin.get_status()["Vertical"] == "RW28 3.00 deg, TCH 40 ft"


def test_lnav_vnav_reaches_the_bus_and_holds_with_a_flag(database, plugin):
    database.write("GPS_PROTECTION_VERT", 100.0)
    fly(database, plugin, 8.0, 3252.49)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVMODE"], v["FPLVDEVV"], v["FPLVFLGC"], v["FPLGSV"]) == ("LNAV/VNAV", "GP", 1.0, 0, 1.0)
    assert v["FPLVDEV"] == pytest.approx(100.0, abs=0.05)
    assert v["FPLVDEVFS"] == pytest.approx(492.13, abs=0.01)
    assert v["FPLGSI"] == pytest.approx(-100.0 / 492.13, abs=1e-4)

    fly(database, plugin, 6.0, 2515.0)
    fly(database, plugin, 4.0, 1800.0)
    assert database.read("FPLAPR")[0] == 2
    database.write("GPS_PROTECTION_VERT", 200.0)      # over the 164 ft VAL
    fly(database, plugin, 3.9, 1790.0)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVFLGC"], v["FPLVDEVV"], v["FPLGSV"]) == ("LNAV/VNAV", 4, 0.0, 0.0)


def test_no_vpl_ever_written_gives_lnav_and_no_glidepath(database, plugin):
    fly(database, plugin, 8.0, 3252.49)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVMODE"], v["FPLGSV"]) == ("LNAV", "", 0.0)


def test_a_failed_vpl_after_activation_flags_cause_3(database, plugin):
    database.write("GPS_PROTECTION_VERT", 100.0)
    fly(database, plugin, 8.0, 3252.49)
    fly(database, plugin, 6.0, 2515.0)
    fly(database, plugin, 4.0, 1800.0)
    database.get_raw_item("GPS_PROTECTION_VERT").fail = True
    fly(database, plugin, 3.9, 1790.0)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVFLGC"], v["FPLVDEVV"]) == ("LNAV/VNAV", 3, 0.0)


# ---------------------------------------------------------------------------
# VNAV2c: LPV from KSSF R28's real FAS block
# ---------------------------------------------------------------------------
def fly_fas(database, pl, nm_before_gpip, offset_ft=0.0):
    h = kf.path_height_ft(nm_before_gpip) + offset_ft
    lat, lon = kf.before_gpip(nm_before_gpip)
    database.write("GPS_ELLIPSOID_ALT", h)
    database.write("TALT", h + kf.GEOID_SEP_FT)
    database.write("LAT", lat)
    database.write("LONG", lon)
    pl.thread._run_update_cycle()


def lpv_plugin(database, tmp_path, **pack):
    pack_file = kf.write_pack(tmp_path / "procedures.sqlite", **pack)
    # The shipped gate: a protection level, the accuracy stand-in beside it.
    pl = flightplan.Plugin("flightplan", make_config(tmp_path, procedures_pack=pack_file,
                                                     integrity_key="GPS_PROTECTION_HORIZ",
                                                     stand_in_key="GPS_ACCURACY_HORIZ"), {})
    database.write("GPS_FIX_TYPE", 3)
    database.write("GS", 120.0)
    database.write("MAGVAR", 0.0)
    write_route(database, kf.route(), name="R28", seq=1, segments=kf.segments(), aprtype="RNAV", dbcyc=kf.CYCLE)
    database.write("FPLCMD", "1 ACT 2")
    return pl


def test_lpv_reaches_the_bus_with_both_protection_levels_and_holds_with_a_flag(database, tmp_path):
    pl = lpv_plugin(database, tmp_path)
    assert pl.get_status()["Vertical"] == "RW28 3.00 deg, TCH 40 ft; LPV W28A 3.00 deg"
    database.write("GPS_PROTECTION_HORIZ", 60.0)
    database.write("GPS_PROTECTION_VERT", 100.0)
    fly_fas(database, pl, 9.0, offset_ft=100.0)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVMODE"], v["FPLVDEVV"], v["FPLVFLGC"], v["FPLGSV"]) == ("LPV", "GP", 1.0, 0, 1.0)
    assert v["FPLVDEV"] == pytest.approx(100.0, abs=0.5)
    assert v["FPLVDEVFS"] == pytest.approx(492.13, abs=0.01)
    assert database.read("FPLINTMON")[0] is True

    for nm in (7.0, 6.0, 5.0, 4.0):
        fly_fas(database, pl, nm)
    assert database.read("FPLAPR")[0] == 2
    database.write("GPS_PROTECTION_VERT", 170.0)      # over the block's 50 m (164.04 ft) VAL
    fly_fas(database, pl, 3.9)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVFLGC"], v["FPLVDEVV"], v["FPLGSV"]) == ("LPV", 4, 0.0, 0.0)


def test_no_protection_level_written_gives_no_lpv(database, tmp_path):
    # The accuracy stand-in alone (unmonitored), as every bench has today.
    pl = lpv_plugin(database, tmp_path)
    database.write("GPS_ACCURACY_HORIZ", 30.0)
    fly_fas(database, pl, 9.0)
    v = bus(database)
    assert (v["FPLAPRLVL"], v["FPLVMODE"]) == ("LNAV", "")
    assert database.read("FPLINTMON")[0] is False


def test_a_block_with_a_bad_crc_is_refused_on_load(database, tmp_path, caplog):
    with caplog.at_level("WARNING"):
        pl = lpv_plugin(database, tmp_path, fas_rows=(dict(kf.KSSF_FAS, glidepath_angle_deg=3.1),))
    assert "fails its CRC" in pl.get_status()["Vertical"]
    assert any("fails its CRC" in r.getMessage() for r in caplog.records if r.levelno >= 30)
    database.write("GPS_PROTECTION_HORIZ", 60.0)
    database.write("GPS_PROTECTION_VERT", 100.0)
    fly_fas(database, pl, 9.0)
    assert database.read("FPLAPRLVL")[0] == "LNAV/VNAV"
