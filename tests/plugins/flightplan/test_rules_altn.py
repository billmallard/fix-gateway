"""FUELRING4 (fix-gateway#681): the plan's flight rules and alternate.

``FPLCMD RULES VFR|IFR`` and ``FPLCMD ALTN <ident> <lat> <lon>`` (a bare
``ALTN`` removes the alternate), published as ``FPLRULES``, ``FPLALTN``,
``FPLALTNLAT``/``FPLALTNLON`` and ``FPLALTNDIS``, with the destination slot
``FPLDESTIDX`` beside them. pyEfis ``docs/fuel_range_rings.md`` sections 3.2
and 7; Bill's ruling of 2026-12-25 on packet AER-8899 ("as written").
"""

import importlib
import json
import math
import time

import pytest

import fixgw.database as fixdatabase
import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine
from tests.waiting import wait_until

from .routes import load
from .test_destination import MAP_SLOT, approach_route, nm_to_deg_lon
from .test_plugin import make_config, write_route

POS = (0.0, 0.0, True)

# One degree of great circle on the sphere fixgw.geo uses (R = 3440.065 nm):
# R * pi / 180 = 3440.065 * 0.01745329 = 60.0405 nm, by hand.
ONE_DEG_NM = 60.0405


def _cmd(e, line):
    return e.handle_command(line, POS)


def _plain_route():
    return [engine.Waypoint("W0", 0.0, 0.0), engine.Waypoint("W1", 0.0, 0.5), engine.Waypoint("DEST", 0.0, 1.0)]


# ---------------------------------------------------------------------------
# The verbs
# ---------------------------------------------------------------------------


def test_rules_vfr_and_ifr_are_accepted_in_any_case():
    e = engine.Engine()
    assert e.rules == engine.RULES_UNSET
    assert _cmd(e, "4 RULES IFR") == (4, "")
    assert e.rules == engine.RULES_IFR
    assert _cmd(e, "5 rules vfr") == (5, "")
    assert e.rules == engine.RULES_VFR


@pytest.mark.parametrize("line", ["6 RULES", "6 RULES DAY", "6 RULES VFR IFR", "6 RULES 1", "6 RULES SVFR"])
def test_a_malformed_rules_is_refused_and_changes_nothing(line):
    e = engine.Engine()
    _cmd(e, "5 RULES IFR")
    assert _cmd(e, line) == (-6, "PARSE")
    assert e.rules == engine.RULES_IFR


def test_altn_takes_the_ident_and_position_as_sent():
    e = engine.Engine()
    assert _cmd(e, "7 ALTN KSBP 35.23706 -120.64239") == (7, "")
    out = e.flight_outputs()
    assert out["altn"] == "KSBP"
    assert out["altn_lat"] == pytest.approx(35.23706) and out["altn_lon"] == pytest.approx(-120.64239)
    assert out["altn_fail"] is False


@pytest.mark.parametrize("args", [
    "KSBP", "KSBP 35.2", "KSBP 35.2 -120.6 X", "KSBP N35 -120.6", "KSBP 35.2 W120",
    "KSBP 90.1 0", "KSBP -90.1 0", "KSBP 0 180.1", "KSBP 0 -180.1",
    "KSBP nan 0", "KSBP 0 nan", "KSBP inf 0", "KSBP 0 -inf",
])
def test_a_malformed_altn_is_refused_and_keeps_the_alternate(args):
    e = engine.Engine()
    _cmd(e, "7 ALTN KSMX 34.89892 -120.45758")
    assert _cmd(e, f"8 ALTN {args}") == (-8, "PARSE")
    assert e.altn.id == "KSMX" and e.altn.lat == pytest.approx(34.89892)


def test_the_poles_and_the_antimeridian_are_positions():
    e = engine.Engine()
    for line in ("1 ALTN P 90 0", "2 ALTN P -90 0", "3 ALTN P 0 180", "4 ALTN P 0 -180"):
        assert _cmd(e, line)[0] > 0, line


def test_a_bare_altn_removes_the_alternate():
    e = engine.Engine()
    _cmd(e, "7 ALTN KSBP 35.23706 -120.64239")
    assert _cmd(e, "8 ALTN") == (8, "")
    out = e.flight_outputs()
    assert e.altn is None
    assert out["altn"] == "" and out["altn_fail"] is True and out["altn_dis_fail"] is True


def test_neither_verb_changes_what_is_flown():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    _cmd(e, "1 ACT 2")
    before = dict(e.to_persisted_dict(), rules=None, altn=None)
    _cmd(e, "2 RULES IFR")
    _cmd(e, "3 ALTN KSBP 35.2 -120.6")
    assert dict(e.to_persisted_dict(), rules=None, altn=None) == before


def test_an_engine_without_the_keys_refuses_both_verbs_as_an_older_one_does():
    e = engine.Engine({"rules_available": False})
    assert _cmd(e, "3 RULES IFR") == (-3, "PARSE")
    assert _cmd(e, "4 ALTN KSBP 35.2 -120.6") == (-4, "PARSE")
    assert _cmd(e, "5 ALTN") == (-5, "PARSE")
    assert e.rules == engine.RULES_UNSET and e.altn is None


# ---------------------------------------------------------------------------
# FPLALTNDIS and FPLDESTIDX
# ---------------------------------------------------------------------------


def test_fplaltndis_is_the_great_circle_from_the_destination_by_hand():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    # DEST is at 0N 1E; the alternate one degree due north of it, 1N 1E.
    _cmd(e, "1 ALTN ALT1 1.0 1.0")
    out = e.flight_outputs()
    assert out["dest_idx"] == 3 and out["dest_idx_fail"] is False
    assert out["altn_dis"] == pytest.approx(ONE_DEG_NM, abs=0.001)
    assert out["altn_dis_fail"] is False

    # Half a degree east along the equator: R * pi / 360 = 30.0203 nm.
    _cmd(e, "2 ALTN ALT2 0.0 1.5")
    assert e.flight_outputs()["altn_dis"] == pytest.approx(30.0203, abs=0.001)


def test_fplaltndis_runs_from_the_map_not_the_end_of_a_loaded_missed():
    # The destination is FPLDESTDIS's: the MAP (slot 7, 30 nm east), not the
    # MAHP the missed approach ends at (slot 9, 40 nm east).
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    map_lon = nm_to_deg_lon(30.0)
    _cmd(e, f"1 ALTN ALT1 1.0 {map_lon!r}")
    out = e.flight_outputs()
    assert out["dest_idx"] == MAP_SLOT
    assert out["altn_dis"] == pytest.approx(ONE_DEG_NM, abs=0.001)


def test_the_destination_slot_is_the_one_fpldestdis_measures_to():
    e = engine.Engine()
    route, segments = approach_route()
    load(e, route, "APR", 1, segments)
    e.handle_command("1 ACT 3", POS)
    out = e.update(0.0, nm_to_deg_lon(7.5), 120.0, 0.0, True, None, None, 1000.0)
    k = e.flight_outputs()["dest_idx"]
    wp = route[k - 1]
    # Along the plan from A1 to slot k is FPLDESTDIS, less the 2.5 nm to A1.
    assert out["dest_dis"] == pytest.approx(2.5 + 5.0 * (k - 3), abs=0.05)
    assert wp.id == "MAP"


@pytest.mark.parametrize("case", ["no plan", "missed", "off-route direct-to", "vectors"])
def test_with_no_destination_slot_both_fail_and_the_alternate_stays(case):
    e = engine.Engine()
    route, segments = approach_route()
    if case == "vectors":
        route[3].pt = "VM"
    if case != "no plan":
        load(e, route, "APR", 1, segments)
    if case == "missed":
        e.handle_command(f"1 ACT {MAP_SLOT + 1}", POS)
    elif case == "off-route direct-to":
        assert e.handle_command("1 DTO", POS, ("KXYZ", 1.0, 1.0, engine.TYPE_AIRPORT))[0] == 1
        assert e.mode == "DIRECT" and e.act_leg == 0
    elif case == "vectors":
        e.handle_command("1 ACT 4", POS)
    _cmd(e, "2 ALTN ALT1 1.0 1.0")
    out = e.flight_outputs()
    assert out["dest_idx_fail"] is True and out["dest_idx"] == 0
    assert out["altn_dis_fail"] is True and out["altn_dis"] == 0.0
    assert out["altn"] == "ALT1" and out["altn_fail"] is False


def test_the_destination_slot_does_not_need_a_position():
    # A plan fact: loaded and not activated, on the ground with no GPS yet.
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    assert e.update(0.0, 0.0, 0.0, 0.0, False, None, None, 1000.0)["fail"] is True
    assert e.flight_outputs()["dest_idx"] == 3


# ---------------------------------------------------------------------------
# Persisted with the plan, cleared with it
# ---------------------------------------------------------------------------


def test_rules_and_alternate_ride_the_state_file():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    _cmd(e, "1 RULES IFR")
    _cmd(e, "2 ALTN KSBP 35.23706 -120.64239")
    d = json.loads(json.dumps(e.to_persisted_dict()))

    e2 = engine.Engine()
    e2.restore_from_dict(d)
    assert e2.rules == engine.RULES_IFR
    assert (e2.altn.id, e2.altn.lat, e2.altn.lon) == ("KSBP", 35.23706, -120.64239)


def test_a_state_file_from_before_fuelring4_restores_unset():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    d = e.to_persisted_dict()
    del d["rules"], d["altn"]
    e2 = engine.Engine()
    e2.restore_from_dict(d)
    assert e2.rules == engine.RULES_UNSET and e2.altn is None


def test_an_edit_keeps_them_and_clearing_the_plan_clears_them():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    _cmd(e, "1 RULES VFR")
    _cmd(e, "2 ALTN KSBP 35.2 -120.6")
    load(e, _plain_route()[:2], "P", 2)  # an edit: a slot removed
    assert e.rules == engine.RULES_VFR and e.altn is not None
    load(e, [], "", 3)
    assert e.rules == engine.RULES_UNSET and e.altn is None


def test_a_rejected_commit_clears_nothing():
    e = engine.Engine()
    load(e, _plain_route(), "P", 1)
    _cmd(e, "1 RULES IFR")
    with pytest.raises(engine.RouteRejected):
        load(e, [engine.Waypoint("X", 0.0, 0.0, pt="FC")], "BAD", 2)
    assert e.rules == engine.RULES_IFR


# ---------------------------------------------------------------------------
# On the bus
# ---------------------------------------------------------------------------


def _plugin(database, tmp_path, **cfg):
    pl = flightplan.Plugin("flightplan", make_config(tmp_path, **cfg), {})
    database.write("GPS_FIX_TYPE", 3)
    return pl


def test_the_verbs_answer_on_fplcmdack_and_the_keys_follow(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, _plain_route(), seq=1)
    database.write("FPLCMD", "11 RULES IFR")
    assert database.read("FPLCMDACK")[0] == 11
    database.write("FPLCMD", "12 ALTN ALT1 1.0 1.0")
    assert database.read("FPLCMDACK")[0] == 12
    assert database.read("FPLRULES")[0] == engine.RULES_IFR
    assert database.read("FPLALTN")[0] == "ALT1"
    assert database.read("FPLALTNLAT")[0] == pytest.approx(1.0)
    assert database.read("FPLALTNLON")[0] == pytest.approx(1.0)
    assert database.read("FPLALTNDIS")[0] == pytest.approx(ONE_DEG_NM, abs=0.001)
    assert database.read("FPLDESTIDX")[0] == 3
    for key in ("FPLALTNLAT", "FPLALTNLON", "FPLALTNDIS", "FPLDESTIDX"):
        assert database.get_raw_item(key).fail is False, key

    database.write("FPLCMD", "13 ALTN KSBP 95 0")
    assert database.read("FPLCMDACK")[0] == -13
    assert database.read("FPLMSG")[0] == "PARSE"
    assert database.read("FPLALTN")[0] == "ALT1"
    assert pl.thread.engine.altn.id == "ALT1"


def test_with_no_alternate_its_position_and_distance_are_flagged_failed(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, _plain_route(), seq=1)
    pl.thread._run_update_cycle()
    assert database.read("FPLALTN")[0] == ""
    assert database.read("FPLRULES")[0] == engine.RULES_UNSET
    for key in ("FPLALTNLAT", "FPLALTNLON", "FPLALTNDIS"):
        assert database.get_raw_item(key).fail is True, key
    assert database.get_raw_item("FPLDESTIDX").fail is False


def test_clearing_the_plan_on_the_bus_clears_them(database, tmp_path):
    _plugin(database, tmp_path)
    write_route(database, _plain_route(), seq=1)
    database.write("FPLCMD", "1 RULES VFR")
    database.write("FPLCMD", "2 ALTN ALT1 1.0 1.0")
    write_route(database, [], name="", seq=2)
    assert database.read("FPLRULES")[0] == engine.RULES_UNSET
    assert database.read("FPLALTN")[0] == ""
    for key in ("FPLALTNLAT", "FPLALTNLON", "FPLALTNDIS", "FPLDESTIDX"):
        assert database.get_raw_item(key).fail is True, key


def _fresh_database():
    # A gateway restart: every key back at its initial value.
    importlib.reload(fixdatabase)
    fixdatabase.init("src/fixgw/config/database.yaml")
    wait_until(lambda: fixdatabase.get_raw_item("ZZLOADER") is not None, message="ZZLOADER in the database")


def _feed_position(lat, lon, seconds):
    # A 5 Hz GPS, as on the bench: the pacing is the scenario, not a wait.
    deadline = time.time() + seconds
    while time.time() < deadline:
        fixdatabase.write("LAT", lat)
        fixdatabase.write("LONG", lon)
        time.sleep(0.2)


def test_rules_and_alternate_survive_a_restart_with_the_position_live(database, tmp_path):
    state_file = tmp_path / "flightplan_state.json"
    cfg = {"state_file": str(state_file), "restore_delay": 1.0}

    # In flight: the plan active on its first leg, the GPS streaming.
    pl = _plugin(database, tmp_path, **cfg)
    pl.run()
    try:
        wait_until(lambda: pl.thread._restore_done, timeout=3.0)
        write_route(database, _plain_route(), seq=1)
        database.write("LAT", 0.0)
        database.write("LONG", 0.1)
        assert database.read("FPLCMD")[0] == "" and pl.thread.engine.mode == "NONE"
        database.write("FPLCMD", "1 ACT 2")
        database.write("FPLCMD", "2 RULES IFR")
        database.write("FPLCMD", "3 ALTN ALT1 1.0 1.0")
        assert database.read("FPLCMDACK")[0] == 3
        _feed_position(0.0, 0.1, 0.4)
    finally:
        pl.stop()
        pl.thread.join(5.0)
    saved = json.loads(state_file.read_text())
    assert saved["rules"] == engine.RULES_IFR and saved["altn"]["id"] == "ALT1"

    # The restart: a fresh database, and the GPS streaming from the first
    # moment, through the restore window (fix-gateway#50's case).
    _fresh_database()
    assert fixdatabase.read("FPLRULES")[0] == engine.RULES_UNSET
    pl2 = flightplan.Plugin("flightplan", make_config(tmp_path, **cfg), {})
    fixdatabase.write("GPS_FIX_TYPE", 3)
    pl2.run()
    try:
        _feed_position(0.0, 0.11, 0.4)
        assert not pl2.thread._restore_done  # still inside the window
        assert pl2.thread._position_seen  # the cycles really ran
        assert fixdatabase.read("FPLRULES")[0] == engine.RULES_UNSET
        assert json.loads(state_file.read_text()) == saved
        wait_until(lambda: pl2.thread._restore_done, timeout=3.0)
        _feed_position(0.0, 0.12, 0.6)
    finally:
        pl2.stop()
        pl2.thread.join(5.0)

    assert pl2.thread.engine.mode == "LEG" and pl2.thread.engine.act_leg == 2
    assert fixdatabase.read("FPLRULES")[0] == engine.RULES_IFR
    assert fixdatabase.read("FPLALTN")[0] == "ALT1"
    assert fixdatabase.read("FPLALTNDIS")[0] == pytest.approx(ONE_DEG_NM, abs=0.001)
    for key in ("FPLALTNLAT", "FPLALTNLON", "FPLALTNDIS", "FPLDESTIDX"):
        assert fixdatabase.get_raw_item(key).fail is False, key
    after = json.loads(state_file.read_text())
    assert after["rules"] == engine.RULES_IFR and after["altn"] == saved["altn"]


def test_hand_value_matches_the_sphere():
    # The literal above, checked against the radius it was worked from.
    assert ONE_DEG_NM == pytest.approx(3440.065 * math.pi / 180.0, abs=0.0001)
