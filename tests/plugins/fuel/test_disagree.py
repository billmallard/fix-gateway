"""FUELMM4 (fix-gateway#586, AER-8963): the fuel computer disagreeing with
the tanks, and a load set above the tanks, as CAS lines.

FUEL DISAGREE, a caution, while FUELDIFF has been beyond the installer's
magnitude (disagree_gal) for the installer's time (disagree_s). FUEL LOAD >
TANKS, an advisory, when a load just set reads above the tanks by more than
the same magnitude, latched until acknowledged. Neither refuses or changes
the load. Both are off until the installer sets the two numbers.

The bus tests run the fuel plugin on the shipped connections/fuel.yaml and
the cas plugin on the shipped cas.yaml, on the shipped database, each on a
clock the test owns.

Coverage:
  - The rule: beyond the magnitude for the time, either way, raises; a
    shorter excursion does not; it clears only after as long within; an
    invalid FUELDIFF clears it at once and carries its flags; off fails
  - The at-load check: above the tanks by more than the magnitude, with
    both valid, and nothing else
  - The CAS entries: exact id, text and level
  - Shipped off: no line however far the load and the tanks differ
  - FULL after a partial fill: the advisory, held past FUELLOADHI's pulse
    and gone on acknowledge; the load is unchanged
  - A load the tanks agree with raises nothing; nor does a load above an
    invalid FUELQT
  - FUEL DISAGREE raised after the time, not before, and cleared after
    TANKS; silent while FUELQT is failed
  - A magnitude without a time, or not a number, is off and logged
"""

import pytest
import yaml

import fixgw.plugins.fuel as fuel
from fixgw import cfg
from fixgw.plugins import cas
from fixgw.plugins.fuel.computer import Computer

FUEL_YAML = "src/fixgw/config/connections/fuel.yaml"
CAS_YAML = "src/fixgw/config/connections/cas.yaml"
CAUTION = cas.LEVELS["caution"]
ADVISORY = cas.LEVELS["advisory"]


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


# -- the rule, in the computer --------------------------------------------------

def test_off_fails_and_never_raises():
    c = Computer()
    for t in range(0, 600, 10):
        assert c.disagree(float(t), (20.0, False, False, False)) == (False, False, False, True)
    assert not c.load_over_tanks((20.0, False, False, False))


def test_beyond_the_magnitude_for_the_time_either_way():
    for sign in (1.0, -1.0):
        c = Computer(disagree_gal=3.0, disagree_s=60.0)
        assert c.disagree(0.0, (sign * 2.9, False, False, False))[0] is False
        assert c.disagree(10.0, (sign * 3.1, False, False, False))[0] is False
        assert c.disagree(69.0, (sign * 3.1, False, False, False))[0] is False
        assert c.disagree(70.0, (sign * 3.1, False, False, False)) == (True, False, False, False)


def test_a_shorter_excursion_does_not_raise_and_a_dip_does_not_clear():
    c = Computer(disagree_gal=3.0, disagree_s=60.0)
    c.disagree(0.0, (5.0, False, False, False))
    c.disagree(50.0, (1.0, False, False, False))      # back within before 60 s
    assert c.disagree(100.0, (5.0, False, False, False))[0] is False
    assert c.disagree(160.0, (5.0, False, False, False))[0] is True
    # Within for less than the time: still disagreeing (no flap).
    assert c.disagree(200.0, (1.0, False, False, False))[0] is True
    assert c.disagree(259.0, (1.0, False, False, False))[0] is True
    assert c.disagree(259.5, (5.0, False, False, False))[0] is True
    assert c.disagree(260.0, (1.0, False, False, False))[0] is True
    assert c.disagree(320.0, (1.0, False, False, False))[0] is False


def test_an_invalid_diff_clears_at_once_and_carries_its_flags():
    c = Computer(disagree_gal=3.0, disagree_s=60.0)
    c.disagree(0.0, (5.0, False, False, False))
    assert c.disagree(60.0, (5.0, False, False, False))[0] is True
    assert c.disagree(61.0, (5.0, False, True, False)) == (False, False, True, False)
    assert c.disagree(62.0, (5.0, True, False, False)) == (False, True, False, False)
    assert c.disagree(63.0, (5.0, False, False, True)) == (False, False, False, True)
    # Valid again: the time starts over.
    assert c.disagree(64.0, (5.0, False, False, False))[0] is False
    assert c.disagree(124.0, (5.0, False, False, False))[0] is True


def test_the_load_check():
    c = Computer(disagree_gal=3.0, disagree_s=60.0)
    assert c.load_over_tanks((3.1, False, False, False))
    assert not c.load_over_tanks((3.0, False, False, False))
    assert not c.load_over_tanks((-10.0, False, False, False))  # tanks above: not this alert
    for flags in ((True, False, False), (False, True, False), (False, False, True)):
        assert not c.load_over_tanks((10.0,) + flags)


# -- on the bus, through CAS ----------------------------------------------------

def _yaml(path):
    with open(path) as f:
        return cfg.from_yaml(f.read(), metadata=True)


def _capacity(db, gal=(16.0, 16.0, 16.0)):
    for n, g in enumerate(gal, 1):
        db.get_raw_item(f"FUELQ{n}").set_aux_value("Max", g)


class Gateway:
    def __init__(self, db, tmp_path, **fuel_options):
        self.db = db
        self.clock = Clock()
        conf, meta = _yaml(FUEL_YAML)
        conf = dict(conf["fuel"], state_file=str(tmp_path / "fuel_state.json"),
                    log_file=str(tmp_path / "fuel_log.jsonl"), tick_s=3600, **fuel_options)
        self.fuel = fuel.Plugin("fuel", conf, meta, clock=self.clock,
                                wall=lambda: 1797000000.0)
        conf, meta = _yaml(CAS_YAML)
        self.cas = cas.Plugin("cas", conf["cas"], meta)
        self.cas.clock = self.clock
        self.cas.setup()
        self.fuel.start()
        _capacity(db)

    def stop(self):
        self.fuel.shutdown()
        self.cas.stop()

    def run(self, seconds, tanks=30.0):
        """Each second: the tanks, the engine at 10 gal/hr, the fuel tick
        and a CAS step."""
        for _ in range(int(seconds)):
            self.clock.t += 1.0
            if tanks is not None:
                self.db.write("FUELQT", tanks)
            self.db.write("FUELF1", 10.0)
            self.db.write("TACH1", 2400.0)
            self.fuel.tick()
            self.cas.step(now=self.clock.t)

    def command(self, line):
        self.db.write("FUELCMD", line)
        self.cas.step(now=self.clock.t)
        return self.db.read("FUELCMDACK")[0]

    def ack(self):
        self.db.write("CASACK", self.db.read("CASSEQ")[0])
        self.cas.step(now=self.clock.t)

    def lines(self):
        """id -> (level, acked, text) for the two FUELMM4 lines."""
        out = {}
        for k in cas.SLOT_KEYS:
            s = self.db.read(k)[0]
            if s:
                level, ack, ident, text, _detail = s.split("|")
                if ident in ("FUELDISAG", "FUELLOADHI"):
                    out[ident] = (int(level), ack == "1", text)
        return out


@pytest.fixture
def armed(database, tmp_path):
    g = Gateway(database, tmp_path, disagree_gal=3.0, disagree_s=120)
    yield g
    g.stop()


def test_the_cas_entries(armed):
    assert armed.cas.refused == []
    got = {m.entry.id: (m.entry.level, m.entry.text, m.entry.condition.key, m.entry.latch)
           for m in armed.cas.messages if m.entry.id in ("FUELDISAG", "FUELLOADHI")}
    assert got == {"FUELDISAG": (CAUTION, "FUEL DISAGREE", "FUELDISAG", False),
                   "FUELLOADHI": (ADVISORY, "FUEL LOAD > TANKS", "FUELLOADHI", True)}


def test_it_ships_off(database, tmp_path, caplog):
    with open(FUEL_YAML) as f:
        conn = yaml.safe_load(f)["fuel"]
    assert "disagree_gal" not in conn and "disagree_s" not in conn
    g = Gateway(database, tmp_path)
    try:
        g.run(2)
        assert g.command("1 FULL") == 1       # 48 gal over tanks reading 30
        g.run(600)
        assert g.lines() == {}
        assert database.read("FUELDIFF")[0] > 15.0
        assert database.read("FUELDISAG")[4]  # fail: off
    finally:
        g.stop()


def test_full_after_a_partial_fill(armed):
    db = armed.db
    armed.run(2)
    assert armed.command("1 FULL") == 1
    assert armed.lines() == {"FUELLOADHI": (ADVISORY, False, "FUEL LOAD > TANKS")}
    # Nothing refuses or changes the load.
    assert db.read("FUELMSG")[0] == "FULL 48.0"
    assert db.read("FUELREM")[0] == pytest.approx(48.0)
    # FUELLOADHI is a pulse; the line is latched until acknowledged.
    armed.run(5)
    assert db.read("FUELLOADHI")[0] is False
    assert "FUELLOADHI" in armed.lines()
    armed.ack()
    assert "FUELLOADHI" not in armed.lines()
    assert db.read("FUELREM")[0] == pytest.approx(48.0 - 10.0 * 5 / 3600.0, abs=1e-3)


def test_a_load_the_tanks_agree_with_raises_nothing(armed):
    armed.run(2)
    assert armed.command("1 TANKS") == 1
    assert armed.command("2 SET 32.0") == 2   # within 3 gal of the tanks
    assert armed.command("3 ADD 0.5") == 3    # 32.5: still within
    armed.run(3)
    assert armed.lines() == {}
    assert armed.command("4 ADD 1.0") == 4    # 33.5: beyond
    assert "FUELLOADHI" in armed.lines()


def test_a_load_above_an_invalid_fuelqt_raises_nothing(armed):
    db = armed.db
    armed.run(2)
    db.get_raw_item("FUELQT").set(30.0, fail=True)
    assert armed.command("1 FULL") == 1
    armed.run(300, tanks=None)
    assert armed.lines() == {}
    assert db.read("FUELDISAG")[4]


def test_fuel_disagree_after_the_time_and_cleared_by_tanks(armed):
    db = armed.db
    armed.run(2)
    armed.command("1 FULL")
    armed.ack()
    armed.run(119)
    assert armed.lines() == {}
    armed.run(2)
    assert armed.lines() == {"FUELDISAG": (CAUTION, False, "FUEL DISAGREE")}
    # The pilot takes the tanks' figure: agreement, held as long, clears it.
    assert armed.command("2 TANKS") == 2
    armed.run(118)
    assert "FUELDISAG" in armed.lines()
    armed.run(3)
    assert armed.lines() == {}
    assert db.read("FUELREM")[0] < 30.0       # the TANKS load, then burn


def test_fuel_disagree_is_silent_on_a_failed_fuelqt(armed):
    db = armed.db
    armed.run(2)
    armed.command("1 FULL")
    armed.ack()
    armed.run(125)
    assert "FUELDISAG" in armed.lines()
    for _ in range(3):
        db.get_raw_item("FUELQT").set(30.0, fail=True)
        armed.run(1, tanks=None)
    assert armed.lines() == {}
    armed.run(300, tanks=None)
    assert armed.lines() == {}


@pytest.mark.parametrize("options", [{"disagree_gal": 3.0}, {"disagree_s": 60},
                                     {"disagree_gal": "three", "disagree_s": 60},
                                     {"disagree_gal": 0.0, "disagree_s": 60},
                                     {"disagree_gal": 3.0, "disagree_s": 0},
                                     {"disagree_gal": 3.0, "disagree_s": -1}])
def test_a_bad_setting_is_off_and_logged(database, tmp_path, caplog, options):
    g = Gateway(database, tmp_path, **options)
    try:
        assert g.fuel.computer.disagree_gal is None
        assert "FUEL DISAGREE and FUEL LOAD > TANKS are off" in caplog.text
        g.run(2)
        g.command("1 FULL")
        g.run(200)
        assert g.lines() == {}
    finally:
        g.stop()
