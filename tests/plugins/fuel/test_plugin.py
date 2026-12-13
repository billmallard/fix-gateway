# FUELC3 (AER-8045, fix-gateway#479): the fuel plugin on the shipped
# database.  Writes reach the plugin's callbacks on the writing thread, so
# each test drives the bus and a clock it owns, and calls tick() for the
# plugin's 1 s clock (tick_s is set long enough that its own thread never
# ticks during a test).  doc/fuel_computer.md is the spec.
import importlib
import json

import pytest

import fixgw.database as fixdatabase
import fixgw.plugins.fuel as fuel
import fixgw.quorum as quorum
from fixgw.plugins.fuel.computer import GAP, RESTORED, SET
from tests.waiting import wait_until


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path, clock, **extra):
    config = {"state_file": str(tmp_path / "fuel_state.json"),
              "log_file": str(tmp_path / "fuel_log.jsonl"), "tick_s": 3600}
    config.update(extra)
    return fuel.Plugin("fuel", config, {}, clock=clock, wall=lambda: 1797000000.0)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def started(database, tmp_path, clock):
    p = make(tmp_path, clock)
    p.start()
    yield p
    p.shutdown()


@pytest.fixture
def twin():
    importlib.reload(fixdatabase)
    importlib.reload(quorum)
    fixdatabase.init("src/fixgw/config/database.yaml", overrides={"e": 2})
    wait_until(lambda: "ZZLOADER" in fixdatabase.listkeys(), message="ZZLOADER")
    return fixdatabase


def bus(db, key):
    return db.read(key)


def flags(db, key):
    v = db.read(key)
    return {"old": v[2], "bad": v[3], "fail": v[4]}


def capacity(db, gal=(16.0, 16.0, 16.0)):
    for n, g in enumerate(gal, 1):
        db.get_raw_item(f"FUELQ{n}").set_aux_value("Max", g)


def run(db, p, clock, seconds, gph=10.0, rpm=2400.0, step=1.0, tach=True, engines=1):
    """A sample of every engine's flow (and tach) each `step` s, and the
    plugin's tick each second."""
    n = int(round(seconds / step))
    for _ in range(n):
        clock.t += step
        for e in range(1, engines + 1):
            db.write(f"FUELF{e}", gph)
            if tach:
                db.write(f"TACH{e}", rpm)
        p.tick()


def command(db, line):
    db.write("FUELCMD", line)
    return db.read("FUELCMDACK")[0], db.read("FUELMSG")[0]


# ---- FUELFT (section 4) -------------------------------------------------
# Section 10: a twin with engine 2 unwritten fails FUELFT.
def test_a_twin_with_engine_2_unwritten_fails_fuelft(twin, tmp_path, clock):
    p = make(tmp_path, clock)
    p.start()
    try:
        run(twin, p, clock, 60.0, gph=10.0)
        assert bus(twin, "FUELFT")[0] == 10.0 and flags(twin, "FUELFT")["fail"]
        # Half the burn is never integrated as if it were all of it.
        assert bus(twin, "FUELUSED")[0] == 0.0
        run(twin, p, clock, 60.0, gph=10.0, engines=2)
        assert bus(twin, "FUELFT")[0] == 20.0 and not any(flags(twin, "FUELFT").values())
        assert bus(twin, "FUELUSED")[0] == pytest.approx(20.0 * 59.0 / 3600.0, rel=1e-3)
    finally:
        p.shutdown()


def test_fuelft_carries_a_written_engines_flags(database, started, clock):
    run(database, started, clock, 5.0)
    database.get_raw_item("FUELF1").set(10.0, bad=True)
    assert flags(database, "FUELFT")["bad"]


# ---- the integrator (section 2) -----------------------------------------
def test_an_hour_at_ten_gph(database, started, clock):
    run(database, started, clock, 3600.0)
    assert bus(database, "FUELUSED")[0] == pytest.approx(10.0 * 3599.0 / 3600.0, rel=1e-4)


# Section 10: a 5 s flow silence sets GAP and adds nothing.
def test_a_five_second_flow_silence_sets_gap_and_adds_nothing(database, started, clock):
    capacity(database)
    assert command(database, "1 FULL") == (1, "FULL 48.0")
    run(database, started, clock, 60.0)
    used = bus(database, "FUELUSED")[0]
    for _ in range(5):                    # nothing written for 5 s
        clock.t += 1.0
        started.tick()
    assert bus(database, "FUELSTAT")[0] == SET | GAP
    assert flags(database, "FUELREM")["bad"]
    run(database, started, clock, 1.0)    # the flow is back
    assert bus(database, "FUELUSED")[0] == used
    run(database, started, clock, 1.0)
    assert bus(database, "FUELUSED")[0] == pytest.approx(used + 10.0 / 3600.0)


# ---- restore (section 2, D3) --------------------------------------------
# Section 10: a restart restores RESTORED with FUELREM bad.
def test_a_restart_restores_restored_with_fuelrem_bad(database, tmp_path, clock):
    capacity(database)
    p = make(tmp_path, clock)
    p.start()
    command(database, "1 FULL")
    run(database, p, clock, 600.0)
    used = bus(database, "FUELUSED")[0]
    p.shutdown()

    q = make(tmp_path, clock)
    q.start()
    try:
        assert bus(database, "FUELSTAT")[0] == SET | RESTORED
        assert bus(database, "FUELUSED")[0] == pytest.approx(used)
        assert bus(database, "FUELREM")[0] == pytest.approx(48.0 - used)
        assert flags(database, "FUELREM") == {"old": False, "bad": True, "fail": False}
        assert flags(database, "ENDUR")["bad"]
        assert command(database, "7 ADD 5") == (-7, "RESTORED: SAME OR NEW LOAD")
        assert command(database, "8 SAME") == (8, "CONFIRMED")
        assert bus(database, "FUELSTAT")[0] == SET
        assert not any(flags(database, "FUELREM").values())
    finally:
        q.shutdown()


def test_a_restart_with_the_engine_running_sets_gap(database, tmp_path, clock):
    capacity(database)
    p = make(tmp_path, clock)
    p.start()
    command(database, "1 FULL")
    run(database, p, clock, 60.0)
    p.shutdown()
    q = make(tmp_path, clock)
    q.start()
    try:
        clock.t += 30.0
        run(database, q, clock, 2.0)
        assert bus(database, "FUELSTAT")[0] == SET | RESTORED | GAP
    finally:
        q.shutdown()


def test_an_unreadable_state_file_starts_with_no_load(database, tmp_path, clock, caplog):
    (tmp_path / "fuel_state.json").write_text("{not json")
    p = make(tmp_path, clock)
    p.start()
    try:
        assert flags(database, "FUELREM")["fail"]
        assert bus(database, "FUELSTAT")[0] == 0
    finally:
        p.shutdown()


def test_the_state_file_follows_a_command_and_the_flow(database, started, tmp_path, clock):
    capacity(database)
    command(database, "1 FULL")
    path = tmp_path / "fuel_state.json"
    assert json.loads(path.read_text())["load"] == 48.0
    run(database, started, clock, 25.0)
    state = json.loads(path.read_text())
    # Rewritten every 10 s while fuel flows: at most 10 s behind.
    assert state["used"] >= bus(database, "FUELUSED")[0] - 10.0 * 10.0 / 3600.0
    assert sorted(state) == ["last_flow", "load", "run_burn", "run_gap", "running",
                             "status", "used", "wall_time"]
    assert list(tmp_path.glob("*.tmp")) == []


# ---- the verbs (section 3) ----------------------------------------------
# Section 10: FULL is refused with a Max unset.
def test_full_is_refused_with_a_max_unset(database, started):
    capacity(database, (16.0, 16.0))      # FUELQ3's Max is unset
    assert command(database, "3 FULL") == (-3, "TANK MAX UNSET")
    assert flags(database, "FUELREM")["fail"]


# Section 10: TANKS is refused on an old FUELQT.
def test_tanks_is_refused_on_an_old_fuelqt(database, started):
    assert command(database, "1 TANKS") == (-1, "TANKS INVALID")      # never written
    database.get_raw_item("FUELQT").set(30.0, old=True)
    assert command(database, "2 TANKS") == (-2, "TANKS INVALID")
    database.get_raw_item("FUELQT").set(30.0, old=False)
    assert command(database, "3 TANKS") == (3, "TANKS 30.0")
    assert bus(database, "FUELREM")[0] == 30.0
    assert bus(database, "FUELDIFF")[0] == 0.0


def test_tabs_reads_its_config(database, tmp_path, clock):
    p = make(tmp_path, clock, tabs_gal=30.0)
    p.start()
    try:
        assert command(database, "1 TABS") == (1, "TABS 30.0")
    finally:
        p.shutdown()


# Section 10: unconsumed tokens and @START on TANKS, ADD or SAME are
# refused PARSE.
def test_unconsumed_tokens_and_a_misplaced_at_start_are_refused_parse(database, started):
    capacity(database)
    database.get_raw_item("FUELQT").set(30.0, old=False)
    command(database, "1 FULL")
    for n, line in enumerate(["FULL 30", "SET 30 31", "TANKS @START", "ADD 5 @START",
                              "SAME @START", "SET 30 @NOW"], start=2):
        assert command(database, "%d %s" % (n, line)) == (-n, "PARSE"), line
    assert bus(database, "FUELREM")[0] == 48.0


def test_a_flag_change_on_fuelcmd_is_not_a_second_command(database, started, tmp_path):
    capacity(database)
    command(database, "1 FULL")
    database.get_raw_item("FUELCMD").bad = True
    database.get_raw_item("FUELCMD").bad = False
    lines = (tmp_path / "fuel_log.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_every_load_goes_to_the_calibration_log(database, started, tmp_path, clock):
    capacity(database)
    command(database, "1 FULL")
    run(database, started, clock, 360.0)
    command(database, "2 SET 40")
    command(database, "3 ADD 2")
    rows = [json.loads(x) for x in (tmp_path / "fuel_log.jsonl").read_text().splitlines()]
    assert [r["verb"] for r in rows] == ["FULL", "SET", "ADD"]
    assert rows[1]["used"] == pytest.approx(1.0, rel=1e-2) and rows[1]["load"] == 40.0
    assert rows[0]["time"] == "2026-12-11T14:40:00+00:00"


# ---- @START and the engine run (sections 2 and 3) -----------------------
# Section 10: FULL @START an hour into a run reads FULL minus the run's burn.
def test_full_at_start_an_hour_into_a_run(database, started, clock):
    capacity(database)
    run(database, started, clock, 5.0, gph=0.0, rpm=0.0)    # powered up before the start
    run(database, started, clock, 3600.0, gph=9.5)
    burn = bus(database, "FUELUSED")[0]
    assert command(database, "14 FULL @START") == (14, "FULL 48.0 @START")
    assert bus(database, "FUELUSED")[0] == pytest.approx(burn)
    assert bus(database, "FUELREM")[0] == pytest.approx(48.0 - burn)
    assert bus(database, "FUELSTAT")[0] == SET
    # The plain FULL it replaces would have read the hour's burn high.
    assert burn == pytest.approx(9.5, rel=1e-3)


# Section 10: @START is refused with TACHe unwritten or not fresh.
def test_at_start_is_refused_with_the_tach_unwritten_or_not_fresh(database, started, clock):
    capacity(database)
    run(database, started, clock, 10.0, tach=False)
    assert command(database, "1 FULL @START") == (-1, "NO TACH")
    database.get_raw_item("TACH1").set(2400.0, fail=True)
    assert command(database, "2 FULL @START") == (-2, "TACH INVALID")
    database.get_raw_item("TACH1").set(2400.0, fail=False)
    assert command(database, "3 FULL @START") == (3, "FULL 48.0 @START")


# Section 10: on a fresh boot with every engine stopped, @START equals a
# plain load.
def test_on_a_fresh_boot_with_engines_stopped_at_start_equals_a_plain_load(database, started,
                                                                           clock):
    capacity(database)
    run(database, started, clock, 5.0, gph=0.0, rpm=0.0)
    command(database, "1 FULL @START")
    at_start = [bus(database, k)[0] for k in ("FUELUSED", "FUELREM", "FUELSTAT")]
    command(database, "2 FULL")
    assert [bus(database, k)[0] for k in ("FUELUSED", "FUELREM", "FUELSTAT")] == at_start


# Section 10: idle flow at 0 in a descent does not end the run.
def test_idle_flow_at_zero_in_a_descent_does_not_end_the_run(database, started, clock):
    run(database, started, clock, 600.0)
    run(database, started, clock, 120.0, gph=0.0, rpm=1100.0)
    assert started.computer.running is True
    assert started.computer.run_burn == pytest.approx(bus(database, "FUELUSED")[0])


# Section 10: TACHe fail for 15 s mid-run does not end the run.
def test_a_tach_failed_for_fifteen_seconds_does_not_end_the_run(database, started, clock):
    run(database, started, clock, 600.0)
    for _ in range(15):
        clock.t += 1.0
        database.write("FUELF1", 10.0)
        database.get_raw_item("TACH1").set(0.0, fail=True)
        started.tick()
    assert started.computer.running is True
    database.get_raw_item("TACH1").set(2400.0, fail=False)
    run(database, started, clock, 5.0)
    assert started.computer.running is True
    assert started.computer.run_burn == pytest.approx(bus(database, "FUELUSED")[0])


# ---- outputs ------------------------------------------------------------
def test_before_a_load(database, started, clock):
    run(database, started, clock, 5.0)
    for key in ("FUELREM", "ENDUR"):
        assert flags(database, key)["fail"], key
    assert not any(flags(database, "FUELUSED").values())
    assert flags(database, "FUELDIFF")["fail"]


def test_endurance_and_diff_on_the_bus(database, started, clock):
    capacity(database)
    database.get_raw_item("FUELQT").set(42.0, old=False)
    command(database, "1 SET 40")
    run(database, started, clock, 3.0, gph=10.0)
    rem = bus(database, "FUELREM")[0]
    assert bus(database, "ENDUR")[0] == int(rem / 10.0 * 3600.0)
    assert bus(database, "FUELDIFF")[0] == pytest.approx(rem - 42.0)


def test_it_writes_no_tank_key_and_not_fuelremx(database, started, clock):
    capacity(database)
    database.get_raw_item("FUELQT").set(42.0, old=False)
    command(database, "1 TANKS")
    run(database, started, clock, 30.0)
    for key in ("FUELQT", "FUELQ1", "FUELREMX", "FUELF1", "TACH1"):
        assert "fuel" not in database.get_raw_item(key).writers, key
    for key in ("FUELFT", "FUELUSED", "FUELREM", "ENDUR", "FUELDIFF", "FUELSTAT",
                "FUELCMDACK", "FUELMSG"):
        assert database.get_raw_item(key).writers == ["fuel"], key


# ---- quorum (section 2) -------------------------------------------------
def follower(database):
    quorum.enabled = True
    quorum.nodeid = 1
    quorum.total_nodes = 2
    quorum.leader = False
    database.write("LEADER", False)


@pytest.fixture
def following(database, tmp_path, clock):
    follower(database)
    p = make(tmp_path, clock)
    p.start()
    yield p
    p.shutdown()


def test_a_follower_neither_publishes_nor_acts_on_fuelcmd(database, following, clock):
    started = following
    capacity(database)
    database.write("FUELCMDACK", 0)       # as left by an earlier leader
    run(database, started, clock, 10.0)
    assert database.get_raw_item("FUELUSED").writers == []
    database.write("FUELCMD", "5 FULL")
    assert database.read("FUELCMDACK")[0] == 0


def test_no_node_publishes_before_the_quorum_has_voted(database, tmp_path, clock):
    quorum.enabled = True
    quorum.leader = True                  # every node's start-up value
    started = make(tmp_path, clock)
    started.start()
    run(database, started, clock, 5.0)
    started.shutdown()
    assert database.get_raw_item("FUELUSED").writers == []


def test_a_follower_takes_over_from_the_relayed_state(database, following, clock):
    started = following
    run(database, started, clock, 60.0)
    # The leader's state, as netfix writes it here, and its votes.
    for _ in range(3):
        clock.t += 0.5
        database.write("FUELF1", 10.0)
        database.write("TACH1", 2400.0)
        database.write("FUELUSED", 2.0)
        database.write("FUELREM", 30.0)
        database.write("FUELSTAT", SET)
        database.write("QVOTE2", 2)
        started.tick()
    used_at_copy = started.computer.odometer
    run(database, started, clock, 30.0)   # the leader is gone; we still burn
    burn = started.computer.odometer - used_at_copy
    assert burn == pytest.approx(10.0 * 30.0 / 3600.0)
    quorum.leader = True
    clock.t += 1.0
    started.tick()
    assert database.read("FUELMSG")[0] == "TOOK OVER"
    assert bus(database, "FUELUSED")[0] == pytest.approx(2.0 + burn)
    assert bus(database, "FUELREM")[0] == pytest.approx(32.0 - bus(database, "FUELUSED")[0])
    assert bus(database, "FUELSTAT")[0] == SET
    assert not flags(database, "FUELREM")["bad"]
    # And it now acts on commands.
    capacity(database)
    assert command(database, "9 SAME") == (9, "CONFIRMED")


def test_a_follower_with_a_stale_relay_takes_over_restored(database, following, clock):
    started = following
    database.write("FUELUSED", 2.0)
    database.write("FUELREM", 30.0)
    database.write("FUELSTAT", SET)
    for _ in range(10):                   # votes, and no state
        clock.t += 1.0
        database.write("QVOTE2", 2)
        started.tick()
    quorum.leader = True
    clock.t += 1.0
    started.tick()
    assert database.read("FUELMSG")[0] == "RELAY STALE"
    assert bus(database, "FUELSTAT")[0] == SET | RESTORED
    assert flags(database, "FUELREM")["bad"]


# ---- stock config ---------------------------------------------------------
def test_it_ships_off():
    import yaml
    prefs = yaml.safe_load(open("src/fixgw/config/preferences.yaml"))
    assert prefs["enabled"]["FUEL"] is False
    assert prefs["includes"]["FUEL_CONFIG"] == "connections/fuel.yaml"
    conn = yaml.safe_load(open("src/fixgw/config/connections/fuel.yaml"))["fuel"]
    assert conn["load"] == "FUEL" and conn["module"] == "fixgw.plugins.fuel"
    assert "FUEL_CONFIG" in open("src/fixgw/config/default.yaml").read()
