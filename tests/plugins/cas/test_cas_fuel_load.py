"""FUELMM7 (fix-gateway#589, AER-9151): no fuel load set, or a restored
load not confirmed, once the engine runs, as CAS advisories.

FUEL LOAD NOT SET reads the fuel plugin's FUELNOLOAD: no load, once an
engine run has begun by the fuel computer's own run rule (doc/fuel_computer.md
section 2). FUEL LOAD UNVERIFIED reads FUELSTAT & 3 == 3: a load carried
across a gateway restart, SET and RESTORED, not yet confirmed. Each clears
on a load or SAME.

These tests run the real fuel plugin and the cas plugin on the shipped
cas.yaml and database, each on a clock the test owns: the fuel plugin's tick
and cas's step are called by hand.

Coverage:
  - The two entries: exact id, text and level
  - On the ramp with no load, no line; the engine starts and NOT SET shows;
    a load clears it, and a run that ends without one does not
  - A restart with a load: UNVERIFIED shows at once, with the engine stopped
    and with it running (GAP set too); SAME clears it, and so does a new load
  - A restart from a state with no load: no UNVERIFIED, and NOT SET once
    the engine runs
  - With the fuel plugin off, an engine run raises neither line
"""

import pytest

import fixgw.plugins.fuel as fuel
from fixgw import cfg
from fixgw.plugins import cas
from fixgw.plugins.fuel.computer import GAP, RESTORED, SET

CAS_YAML = "src/fixgw/config/connections/cas.yaml"
ADVISORY = cas.LEVELS["advisory"]
NOT_SET = (ADVISORY, "FUEL LOAD NOT SET")
UNVERIFIED = (ADVISORY, "FUEL LOAD UNVERIFIED")


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_fuel(tmp_path, clock):
    config = {"state_file": str(tmp_path / "fuel_state.json"),
              "log_file": str(tmp_path / "fuel_log.jsonl"), "tick_s": 3600}
    return fuel.Plugin("fuel", config, {}, clock=clock, wall=lambda: 1797000000.0)


def make_cas():
    with open(CAS_YAML) as f:
        conf, meta = cfg.from_yaml(f.read(), metadata=True)
    p = cas.Plugin("cas", conf["cas"], meta)
    p.clock = Clock()
    p.setup()
    return p


def capacity(db, gal=(16.0, 16.0, 16.0)):
    for n, g in enumerate(gal, 1):
        db.get_raw_item(f"FUELQ{n}").set_aux_value("Max", g)


def lines(database):
    """id -> (level, text) from the bus slots, the two FUELMM7 lines only."""
    out = {}
    for k in cas.SLOT_KEYS:
        s = database.read(k)[0]
        if s:
            level, _ack, ident, text, _detail = s.split("|")
            if ident in ("FUELNOLOAD", "FUELUNCONF"):
                out[ident] = (int(level), text)
    return out


def step(p):
    p.clock.t += 0.1
    p.step(now=p.clock.t)


def run(db, f, clock, seconds, rpm=2400.0, gph=10.0):
    """Flow and tach each second, and the fuel plugin's tick."""
    for _ in range(int(seconds)):
        clock.t += 1.0
        db.write("FUELF1", gph)
        db.write("TACH1", rpm)
        f.tick()


def command(db, line):
    db.write("FUELCMD", line)
    return db.read("FUELCMDACK")[0], db.read("FUELMSG")[0]


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def plugins():
    started = []
    yield started
    for p in reversed(started):
        if isinstance(p, fuel.Plugin):
            p.shutdown()
        else:
            p.stop()


def start_fuel(tmp_path, clock, plugins):
    f = make_fuel(tmp_path, clock)
    f.start()
    plugins.append(f)
    return f


def start_cas(plugins):
    c = make_cas()
    plugins.append(c)
    return c


def test_the_two_entries_have_their_exact_text_and_level(database):
    p = make_cas()
    assert p.refused == []
    got = {m.entry.id: (m.entry.level, m.entry.text, m.entry.condition.key)
           for m in p.messages if m.entry.id in ("FUELNOLOAD", "FUELUNCONF")}
    assert got == {
        "FUELNOLOAD": (ADVISORY, "FUEL LOAD NOT SET", "FUELNOLOAD"),
        "FUELUNCONF": (ADVISORY, "FUEL LOAD UNVERIFIED", "FUELSTAT"),
    }


def test_no_load_shows_not_set_once_the_engine_runs(database, tmp_path, clock, plugins):
    capacity(database)
    f = start_fuel(tmp_path, clock, plugins)
    c = start_cas(plugins)
    run(database, f, clock, 5, rpm=0.0, gph=0.0)  # the ramp, engine stopped
    step(c)
    assert database.read("FUELSTAT")[0] == 0
    assert database.read("FUELNOLOAD")[0] is False
    assert lines(database) == {}

    run(database, f, clock, 2)  # the engine starts
    step(c)
    assert database.read("FUELNOLOAD")[0] is True
    assert lines(database) == {"FUELNOLOAD": NOT_SET}

    assert command(database, "1 SET 40") == (1, "SET 40.0")
    step(c)
    assert database.read("FUELNOLOAD")[0] is False
    assert lines(database) == {}


def test_a_run_that_ends_without_a_load_keeps_not_set(database, tmp_path, clock, plugins):
    f = start_fuel(tmp_path, clock, plugins)
    c = start_cas(plugins)
    run(database, f, clock, 5)
    run(database, f, clock, 15, rpm=0.0, gph=0.0)  # past the 10 s a stop takes
    assert f.computer.running is False
    step(c)
    assert lines(database) == {"FUELNOLOAD": NOT_SET}
    assert command(database, "1 FULL") == (-1, "TANK MAX UNSET")
    step(c)
    assert lines(database) == {"FUELNOLOAD": NOT_SET}
    capacity(database)
    assert command(database, "2 FULL")[0] == 2
    step(c)
    assert lines(database) == {}


def restart_with_a_load(database, tmp_path, clock, plugins, running):
    capacity(database)
    f = make_fuel(tmp_path, clock)
    f.start()
    command(database, "1 FULL")
    run(database, f, clock, 60)
    if not running:
        run(database, f, clock, 15, rpm=0.0, gph=0.0)
    f.shutdown()
    clock.t += 30.0
    return start_fuel(tmp_path, clock, plugins)


def test_a_restored_load_shows_unverified_until_same(database, tmp_path, clock, plugins):
    f = restart_with_a_load(database, tmp_path, clock, plugins, running=False)
    c = start_cas(plugins)
    step(c)
    assert database.read("FUELSTAT")[0] == SET | RESTORED
    assert lines(database) == {"FUELUNCONF": UNVERIFIED}  # before the engine starts
    run(database, f, clock, 5)
    step(c)
    assert lines(database) == {"FUELUNCONF": UNVERIFIED}
    assert command(database, "7 SAME") == (7, "CONFIRMED")
    step(c)
    assert database.read("FUELSTAT")[0] == SET
    assert lines(database) == {}


def test_a_restart_with_the_engine_running_shows_unverified_with_gap(database, tmp_path,
                                                                     clock, plugins):
    f = restart_with_a_load(database, tmp_path, clock, plugins, running=True)
    c = start_cas(plugins)
    run(database, f, clock, 2)
    step(c)
    assert database.read("FUELSTAT")[0] == SET | RESTORED | GAP
    assert lines(database) == {"FUELUNCONF": UNVERIFIED}
    assert command(database, "8 SET 30") == (8, "SET 30.0")  # a new load clears it too
    step(c)
    assert lines(database) == {}


def test_a_restored_state_with_no_load_is_not_unverified(database, tmp_path, clock, plugins):
    f = make_fuel(tmp_path, clock)
    f.start()
    run(database, f, clock, 5, rpm=0.0)  # flow persists the state, no load in it
    f.shutdown()
    f = start_fuel(tmp_path, clock, plugins)
    c = start_cas(plugins)
    step(c)
    assert database.read("FUELSTAT")[0] == RESTORED
    assert lines(database) == {}
    run(database, f, clock, 2)
    step(c)
    assert lines(database) == {"FUELNOLOAD": NOT_SET}


def test_with_the_fuel_plugin_off_neither_line_shows(database, plugins):
    c = start_cas(plugins)
    for _ in range(5):
        database.write("FUELF1", 10.0)
        database.write("TACH1", 2400.0)
        step(c)
    database.get_raw_item("FUELSTAT").expire()
    database.get_raw_item("FUELNOLOAD").expire()
    step(c)
    assert lines(database) == {}
