"""VNAV2b (fix-gateway#663) through the real database: the eight vertical
keys on the bus, from a route committed by the editor, the procedures
pack on disk and the VPL and TALT inputs.

The engine's rules are in test_vertical.py; this checks the wiring.
"""

import pytest

import fixgw.plugins.flightplan as flightplan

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
