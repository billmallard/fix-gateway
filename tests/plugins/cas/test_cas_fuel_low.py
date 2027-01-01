"""FUELMM3 (fix-gateway#585, AER-8928): a tank low while fuel remains in
another, and fuel pressure low, as CAS cautions.

Bill's rulings on AER-8928 (2026-12-25): amber at the yellow band, red at
the alarm, and an acknowledged FUEL n LOW flashes again at takeoff power.
So FUEL n LOW is a caution at the tank's lowWarn, beside the FUEL QTY n
warning at its lowAlarm, and FUEL PRESS LOW a caution at fuel pressure's
lowWarn with the engine running, off while no lowWarn is set.

These tests run the real annunciate plugin on the shipped annunciate.yaml,
compute's shipped FUELXFER block and the cas plugin on the shipped cas.yaml,
on the shipped database and init_data/default.ini, with cas stepped by hand.

Coverage:
  - The entries: one per tank and one for fuel pressure, exact id, text
    and level
  - A tank crossing its lowWarn raises its line, and it clears past the
    deadband; at the alarm the red FUEL QTY n joins it
  - The detail names the fullest other tank above its own lowWarn, never
    the line's own tank, and nothing when no tank is above it
  - A failed tank never raises the limit line, and clears one it raised; a
    listed tank never written raises its NO DATA line and never the limit
    line; an unfitted tank never raises
  - Fuel pressure with no low limit never raises; with one, only with the
    engine running, and not while a starting pump brings it up; the red
    FUEL PRESS no longer shows on the ramp with the engine stopped
  - An acknowledged FUEL n LOW flashes again at takeoff power on the
    ground, once per edge, never in flight, and never with no takeoff rpm
"""

import pytest
import yaml

from fixgw import cfg
from fixgw.plugins import annunciate, cas, compute

ANNUNCIATE_YAML = "src/fixgw/config/connections/annunciate.yaml"
COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"
CAS_YAML = "src/fixgw/config/connections/cas.yaml"
DEFAULT_INI = "src/fixgw/config/init_data/default.ini"

WARNING = cas.LEVELS["warning"]
CAUTION = cas.LEVELS["caution"]
TANKS = ["FUELQ1", "FUELQ2", "FUELQ3"]


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def _yaml(path):
    with open(path) as f:
        return cfg.from_yaml(f.read(), metadata=True)


def _start(database, **cas_options):
    database.load_init_file(DEFAULT_INI)
    conf, meta = _yaml(ANNUNCIATE_YAML)
    ann = annunciate.Plugin("annunciate", conf["annunciate"], meta)
    ann.run()
    conf, meta = _yaml(COMPUTE_YAML)
    blocks = [f for f in conf["compute"]["functions"] if f["function"] == "fullest"]
    assert [b["output"] for b in blocks] == ["FUELXFER"]
    comp = compute.Plugin("compute", dict(conf["compute"], functions=blocks), meta)
    comp.run()
    conf, meta = _yaml(CAS_YAML)
    p = cas.Plugin("cas", dict(conf["cas"], **cas_options), meta)
    p.clock = Clock()
    p.setup()
    return p, [p, comp, ann]


@pytest.fixture
def gateway(database):
    p, plugins = _start(database)
    yield database, p
    for pl in plugins:
        pl.stop()


def step(p, dt=0.1):
    p.clock.t += dt
    p.step(now=p.clock.t)


def lines(database):
    """id -> (level, acked, text, detail) from the bus slots."""
    out = {}
    for k in cas.SLOT_KEYS:
        s = database.read(k)[0]
        if s:
            level, ack, ident, text, detail = s.split("|")
            out[ident] = (int(level), ack == "1", text, detail)
    return out


def fuel_lines(database):
    return {i: v for i, v in lines(database).items()
            if i.startswith("FUELLOW") or i.startswith("FUELPLOW")}


def tanks(database, p, *values):
    for key, value in zip(TANKS, values):
        if value is not None:  # None: leave that tank as it is
            database.write(key, value)
    step(p)


def ack_all(database, p):
    database.write("CASACK", database.read("CASSEQ")[0])
    step(p)


def on_ground_running(database, p, rpm=1000):
    database.write("IAS", 0.0)
    database.write("TACH1", rpm)
    step(p)


# -- the catalogue ------------------------------------------------------------

def test_every_fuel_entry_has_its_exact_text_and_level(gateway):
    _db, p = gateway
    assert p.refused == []
    got = {m.entry.id: (m.entry.level, m.entry.text, m.entry.condition.key)
           for m in p.messages
           if m.entry.id.startswith(("FUELLOW", "FUELPLOW"))}
    assert got == {
        "FUELLOW1": (CAUTION, "FUEL 1 LOW", "FUELLOW1"),
        "FUELLOW2": (CAUTION, "FUEL 2 LOW", "FUELLOW2"),
        "FUELLOW3": (CAUTION, "FUEL 3 LOW", "FUELLOW3"),
        "FUELPLOW1": (CAUTION, "FUEL PRESS LOW", "FUELPLOW1"),
    }


# -- a tank in its yellow band --------------------------------------------------

def test_a_tank_crossing_its_low_warn_raises_its_caution_and_clears(gateway):
    db, p = gateway
    assert db.read("FUELQ1.lowWarn") == 5.0
    tanks(db, p, 10.0, 10.0, 10.0)
    assert fuel_lines(db) == {}
    tanks(db, p, 5.1)
    assert fuel_lines(db) == {}
    tanks(db, p, 4.9)
    # 10 and 10: the tie names the lower tank
    assert fuel_lines(db) == {"FUELLOW1": (CAUTION, False, "FUEL 1 LOW",
                                           "FUEL IN TANK 2")}
    # annunciate's deadband, 1% of the key's 0-200 range: held to 7 gal
    tanks(db, p, 6.5)
    assert "FUELLOW1" in fuel_lines(db)
    tanks(db, p, 7.5)
    assert fuel_lines(db) == {}


def test_red_at_the_alarm_beside_the_amber(gateway):
    db, p = gateway
    tanks(db, p, 10.0, 10.0, 10.0)
    tanks(db, p, 0.5)
    got = lines(db)
    assert got["FUELQ1"][:3] == (WARNING, False, "FUEL QTY 1")
    assert got["FUELLOW1"][:3] == (CAUTION, False, "FUEL 1 LOW")


def test_the_detail_names_the_fullest_other_tank(gateway):
    db, p = gateway
    tanks(db, p, 3.0, 8.0, 12.0)
    assert fuel_lines(db)["FUELLOW1"][3] == "FUEL IN TANK 3"
    tanks(db, p, 3.0, 8.0, 4.0)
    got = fuel_lines(db)
    assert got["FUELLOW1"][3] == "FUEL IN TANK 2"
    assert got["FUELLOW3"][3] == "FUEL IN TANK 2"
    # no tank above its lowWarn: the lines stay, with no tank to name
    tanks(db, p, 3.0, 4.5, 4.0)
    assert {i: v[3] for i, v in fuel_lines(db).items()} == {
        "FUELLOW1": "", "FUELLOW2": "", "FUELLOW3": ""}


def test_a_detail_change_keeps_the_acknowledge(gateway):
    db, p = gateway
    tanks(db, p, 3.0, 8.0, 12.0)
    ack_all(db, p)
    assert fuel_lines(db)["FUELLOW1"] == (CAUTION, True, "FUEL 1 LOW",
                                          "FUEL IN TANK 3")
    tanks(db, p, 3.0, 8.0, 4.0)
    assert fuel_lines(db)["FUELLOW1"] == (CAUTION, True, "FUEL 1 LOW",
                                          "FUEL IN TANK 2")


def test_the_detail_never_names_the_lines_own_tank(gateway):
    """A tank held low inside the deadband reads above its lowWarn, and can
    be the fullest: its own line names nothing, the others' name it."""
    db, p = gateway
    tanks(db, p, 4.0, 3.0, 3.0)
    tanks(db, p, 6.0)  # above 5, inside the 2 gal deadband: still low
    assert db.read("FUELXFER")[0] == 1
    got = fuel_lines(db)
    assert got["FUELLOW1"][3] == ""
    assert got["FUELLOW2"][3] == "FUEL IN TANK 1"


# -- failed, never written, unfitted --------------------------------------------

def test_a_failed_tank_never_raises_the_limit_line(gateway):
    db, p = gateway
    tanks(db, p, 10.0, 10.0, 10.0)
    db.get_raw_item("FUELQ1").set(2.0, old=False, bad=False, fail=True)
    step(p)
    assert "FUELLOW1" not in fuel_lines(db)
    # and failing clears a line it had raised
    tanks(db, p, None, 3.0)
    assert "FUELLOW2" in fuel_lines(db)
    db.get_raw_item("FUELQ2").set(3.0, old=False, bad=True, fail=False)
    step(p)
    assert "FUELLOW2" not in fuel_lines(db)
    # nor is a failed tank named as the one holding fuel
    db.get_raw_item("FUELQ3").set(15.0, old=False, bad=False, fail=True)
    db.get_raw_item("FUELQ1").set(3.0, old=False, bad=False, fail=False)
    step(p)
    assert fuel_lines(db)["FUELLOW1"][3] == ""


def test_a_listed_tank_never_written_raises_no_data_not_the_limit_line(database):
    p, plugins = _start(database, fuel_no_data_tanks=[3], fuel_no_data_grace=10)
    try:
        database.write("FUELQ1", 10.0)
        database.write("FUELQ2", 10.0)
        step(p, 11.0)
        database.get_raw_item("FUELQ3").expire()  # reads its initial 0
        step(p)
        got = lines(database)
        assert got["FUELQ3ND"][:3] == (CAUTION, False, "FUEL QTY 3 NO DATA")
        assert "FUELLOW3" not in got
    finally:
        for pl in plugins:
            pl.stop()


def test_an_unfitted_tank_never_raises(gateway):
    db, p = gateway
    tanks(db, p, 3.0, 10.0)
    db.get_raw_item("FUELQ3").expire()
    step(p, 5.0)
    got = fuel_lines(db)
    assert "FUELLOW3" not in got
    assert got["FUELLOW1"][3] == "FUEL IN TANK 2"


# -- fuel pressure --------------------------------------------------------------

def test_fuel_pressure_with_no_low_limit_never_raises(gateway):
    db, p = gateway
    assert db.read("FUELP1.lowWarn") is None
    assert db.read("FUELP1.lowAlarm") is None
    db.write("IAS", 120.0)
    db.write("TACH1", 2400)
    db.write("FUELP1", 0.0)  # held at its Min, 35
    step(p)
    assert "FUELPLOW1" not in fuel_lines(db)
    assert "FUELP1" not in lines(db)


def test_fuel_pressure_low_with_the_engine_running(gateway):
    db, p = gateway
    db.write("FUELP1.Min", 0.0)
    db.write("FUELP1.lowWarn", 20.0)
    db.write("IAS", 120.0)
    db.write("TACH1", 2400)
    db.write("FUELP1", 40.0)
    step(p)
    assert fuel_lines(db) == {}
    db.write("FUELP1", 15.0)
    step(p)
    assert fuel_lines(db) == {"FUELPLOW1": (CAUTION, False, "FUEL PRESS LOW", "")}


def test_fuel_pressure_low_not_on_the_ramp_nor_while_the_pump_brings_it_up(gateway):
    db, p = gateway
    db.write("FUELP1.Min", 0.0)
    db.write("FUELP1.lowWarn", 20.0)
    db.write("FUELP1.lowAlarm", 10.0)
    db.write("IAS", 0.0)
    db.write("TACH1", 0)
    db.write("FUELP1", 0.0)
    step(p)
    # the engine stopped on the ground: neither the amber nor the red
    assert "FUELPLOW1" not in lines(db)
    assert "FUELP1" not in lines(db)
    on_ground_running(db, p)
    db.write("FUELP1", 5.0)  # the engine started, the pressure still coming up
    step(p)
    assert "FUELPLOW1" not in lines(db)
    assert "FUELP1" not in lines(db)
    db.write("FUELP1", 40.0)  # up: from here a drop is real
    step(p)
    db.write("FUELP1", 15.0)
    step(p)
    assert "FUELPLOW1" in lines(db)
    db.write("FUELP1", 5.0)
    step(p)
    assert lines(db)["FUELP1"][:3] == (WARNING, False, "FUEL PRESS")


# -- the re-flash at takeoff power -----------------------------------------------

def test_an_acknowledged_line_flashes_again_at_takeoff_power(gateway):
    db, p = gateway
    assert db.read("TACH1.takeoff") == 2200
    on_ground_running(db, p, 1000)
    tanks(db, p, 3.0, 10.0, 10.0)
    ack_all(db, p)
    assert fuel_lines(db)["FUELLOW1"][1] is True
    seq = db.read("CASSEQ")[0]
    db.write("TACH1", 1800)  # the run-up
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is True
    db.write("TACH1", 2500)  # takeoff power, still on the ground
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is False
    assert db.read("CASSEQ")[0] > seq
    assert db.read("CASTOP")[0] == CAUTION
    # acknowledged again at takeoff power, it stays acknowledged
    ack_all(db, p)
    db.write("TACH1", 2600)
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is True


def test_no_flash_again_in_flight(gateway):
    db, p = gateway
    db.write("IAS", 120.0)
    db.write("TACH1", 1500)  # a descent at low power
    tanks(db, p, 3.0, 10.0, 10.0)
    ack_all(db, p)
    db.write("TACH1", 2500)  # power for a go-around
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is True


def test_no_flash_again_without_a_takeoff_rpm(gateway):
    db, p = gateway
    db.get_raw_item("TACH1").set_aux_value("takeoff", "None")
    assert db.read("TACH1.takeoff") is None
    on_ground_running(db, p, 1000)
    tanks(db, p, 3.0, 10.0, 10.0)
    ack_all(db, p)
    db.write("TACH1", 2500)
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is True


def test_a_line_raised_at_takeoff_power_flashes_once(gateway):
    """The edge is the moment takeoff power is reached: a line that comes
    up after it is a new onset already, and acknowledged then it stays."""
    db, p = gateway
    on_ground_running(db, p, 2500)
    tanks(db, p, 3.0, 10.0, 10.0)
    assert fuel_lines(db)["FUELLOW1"][1] is False
    ack_all(db, p)
    step(p)
    assert fuel_lines(db)["FUELLOW1"][1] is True


# -- the catalogue fields ---------------------------------------------------------

@pytest.mark.parametrize("defn, why", [
    ({"detail_key": "FUELXFER"}, "detail_key and detail_text go together"),
    ({"detail_text": "FUEL IN TANK %v"}, "detail_key and detail_text go together"),
    ({"detail_key": "FUELXFER", "detail_text": "FUEL IN TANK"}, "%v"),
    ({"detail_key": "NOSUCH", "detail_text": "X %v"}, "no FIX key NOSUCH"),
    ({"detail_skip": 1}, "detail_skip needs a detail_key"),
    ({"reflash": ["TACH1 >="]}, "reflash must read"),
    ({"reflash": ["TACH1 >= NOSUCH.takeoff"]}, "neither a number nor"),
    ({"reflash": ["NOSUCH >= 1"]}, "no FIX key NOSUCH"),
])
def test_bad_detail_and_reflash_fields_are_refused(database, defn, why):
    entry = dict({"id": "X", "level": "caution", "text": "X",
                  "when": {"value": "FUELLOW1 == true"}}, **defn)

    def has_key(k):
        try:
            return database.get_raw_item(k) is not None
        except KeyError:
            return False

    with pytest.raises(cas.CatalogueError, match=why):
        cas.Entry(entry, has_key)


def test_the_shipped_detail_text_fits(database):
    with open(CAS_YAML) as f:
        defs = yaml.safe_load(f)["cas"]["entries"]
    texts = [d["detail_text"] for d in defs if "detail_text" in d]
    assert texts == ["FUEL IN TANK %v"]
