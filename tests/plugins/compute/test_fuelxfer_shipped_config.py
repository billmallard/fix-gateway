"""FUELXFER, the fullest tank above its own lowWarn (FUELMM3, AER-8928).

CAS's FUEL n LOW names it as the tank that still holds fuel. compute's
``fullest`` function writes it on the shipped compute.yaml, from the tank
pattern, so it follows the tank count.

Coverage:
  - The shipped block: fullest over FUELQt above lowWarn, written by compute
  - The fullest tank above its own limit, a tie to the lower tank, 0 with
    none above
  - A tank never written, old, bad or failed, or with no lowWarn, is left out
  - A limit written later is read at once
"""

import pytest

import fixgw.database as fixdatabase
import fixgw.plugins.compute as compute
from fixgw import cfg

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"
DEFAULT_INI = "src/fixgw/config/init_data/default.ini"


def _compute_config():
    with open(COMPUTE_YAML) as f:
        return cfg.from_yaml(f.read(), metadata=True)


@pytest.fixture
def db(database):
    database.load_init_file(DEFAULT_INI)
    cc, meta = _compute_config()
    blocks = [f for f in cc["compute"]["functions"] if f["output"] == "FUELXFER"]
    pl = compute.Plugin("compute", dict(cc["compute"], functions=blocks), meta)
    pl.run()
    yield database
    pl.stop()


def xfer(db):
    return db.read("FUELXFER")[0]


def test_the_shipped_block():
    cc, _ = _compute_config()
    blocks = [f for f in cc["compute"]["functions"] if f["output"] == "FUELXFER"]
    assert blocks == [{"function": "fullest", "inputs": ["FUELQt"],
                       "above": "lowWarn", "output": "FUELXFER"}]


def test_the_fullest_tank_above_its_own_limit(db):
    db.write("FUELQ1", 3.0)
    db.write("FUELQ2", 8.0)
    db.write("FUELQ3", 12.0)
    assert xfer(db) == 3
    assert "compute" in fixdatabase.writers()["FUELXFER"]
    db.write("FUELQ3", 8.0)
    assert xfer(db) == 2  # a tie: the lower tank
    db.write("FUELQ2", 4.0)
    db.write("FUELQ3", 5.0)  # at the limit is not above it
    assert xfer(db) == 0


def test_an_untrusted_or_unwritten_tank_is_left_out(db):
    db.write("FUELQ1", 8.0)  # FUELQ3 never written
    assert xfer(db) == 1
    db.write("FUELQ2", 12.0)
    assert xfer(db) == 2
    for flag in ("old", "bad", "fail"):
        db.get_raw_item("FUELQ2").set(12.0, **{flag: True})
        assert xfer(db) == 1, flag
        db.get_raw_item("FUELQ2").set(12.0, old=False, bad=False, fail=False)
        assert xfer(db) == 2


def test_a_tank_with_no_limit_is_left_out_until_one_is_set(db):
    db.get_raw_item("FUELQ2").set_aux_value("lowWarn", "None")
    db.write("FUELQ1", 8.0)
    db.write("FUELQ2", 12.0)
    assert xfer(db) == 1
    db.write("FUELQ2.lowWarn", 5.0)
    assert xfer(db) == 2
