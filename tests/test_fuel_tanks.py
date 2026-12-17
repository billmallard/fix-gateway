"""Tank contents to usable fuel (FUELT2, fix-gateway#579).

FUELQn reads usable fuel, zero when only the unusable supply is left (14 CFR
25.1337(b)(1)).  A source that reports contents subtracts the profile's
unusable fuel for that tank; with none in the profile the contents pass
unchanged.
"""

import json

import pytest

from fixgw import fuel_tanks
from fixgw.fuel_tanks import UsableFuel, profile_tanks, usable


def tank(slot, capacity=42.0, unusable=3.0, **extra):
    t = {"id": "tk_%d" % slot, "label": "T%d" % slot, "role": "main", "slot": slot,
         "feeds": [{"to": "engine", "n": 1}], "capacity": capacity, "unusable": unusable}
    t.update(extra)
    return t


def profile(*tanks):
    return {"meta": {"engines": 1, "fuel": {"schema": 2, "tanks": list(tanks)}},
            "values": {}}


def write(path, doc):
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_profile_tanks_reads_slot_capacity_and_unusable():
    got = profile_tanks(profile(tank(1), tank(2, 20.0, 0.0), tank(3, None, None)))
    assert got == {1: (42.0, 3.0), 2: (20.0, 0.0), 3: (None, 0.0)}


def test_profile_tanks_ignores_schema_1_and_a_profile_with_no_fuel():
    assert profile_tanks({"meta": {"fuel": [{"feeds": "E1"}]}}) == {}
    assert profile_tanks({"meta": {}}) == {}
    assert profile_tanks([]) == {}


def test_profile_tanks_refuses_what_the_configurator_refuses():
    # unusable >= capacity, or unusable with no capacity: treated as none.
    got = profile_tanks(profile(tank(1, 5.0, 5.0), tank(2, None, 1.0), tank(True)))
    assert got == {1: (5.0, 0.0), 2: (None, 0.0)}


def test_usable_is_contents_less_unusable_floored_at_zero():
    assert usable(42.0, 3.0) == 39.0
    assert usable(3.0, 3.0) == 0.0
    assert usable(1.0, 3.0) == 0.0


def test_a_contents_source_with_unusable_set_writes_usable_fuel(tmp_path):
    u = UsableFuel(write(tmp_path / "p.json", profile(tank(1), tank(2, 42.0, 1.5))))
    assert u.convert("FUELQ1", 42.0) == 39.0          # full reads FUELQ1.Max
    assert u.convert("FUELQ1", 3.0) == 0.0            # zero at the unusable quantity
    assert u.convert("FUELQ1", 2.0) == 0.0            # below it, still zero
    assert u.convert("FUELQ1", 10.5) == 7.5
    assert u.convert("FUELQ2", 10.5) == 9.0


def test_a_profile_with_no_unusable_writes_contents_unchanged(tmp_path):
    u = UsableFuel(write(tmp_path / "p.json", profile(tank(1, 42.0, 0.0), tank(2, 42.0, None))))
    for v in (0.0, 3.0, 42.0):
        assert u.convert("FUELQ1", v) == v
        assert u.convert("FUELQ2", v) == v
    assert u.convert("FUELQ3", 7.0) == 7.0            # a tank the profile does not list


def test_no_profile_and_no_option_write_contents_unchanged(tmp_path):
    for u in (UsableFuel(str(tmp_path / "missing.json")), UsableFuel.from_config(None),
              UsableFuel.from_config(False)):
        assert u.convert("FUELQ1", 3.0) == 3.0


def test_a_broken_profile_writes_contents_unchanged(tmp_path, caplog):
    p = tmp_path / "p.json"
    p.write_text("{not json", encoding="utf-8")
    u = UsableFuel(str(p))
    assert u.convert("FUELQ1", 3.0) == 3.0
    assert any("FUELQn reads tank contents" in r.getMessage() for r in caplog.records)


def test_only_tank_keys_are_converted(tmp_path):
    u = UsableFuel(write(tmp_path / "p.json", profile(tank(1))))
    assert u.convert("FUELQT", 42.0) == 42.0
    assert u.convert("FUELF1", 9.5) == 9.5


def test_true_means_the_default_profile_path():
    assert UsableFuel.from_config(True).path.endswith("makerplane/pyefis/config/aircraft_profile.json")


def test_an_edited_profile_takes_effect_after_the_recheck(tmp_path):
    clock = Clock()
    p = tmp_path / "p.json"
    u = UsableFuel(write(p, profile(tank(1, 42.0, 0.0))), clock=clock)
    assert u.convert("FUELQ1", 42.0) == 42.0
    write(p, profile(tank(1, 42.0, 3.0, label="L MAIN")))   # a different size too
    clock.t = fuel_tanks.RECHECK_S - 0.1
    assert u.convert("FUELQ1", 42.0) == 42.0          # not yet re-read
    clock.t = fuel_tanks.RECHECK_S
    assert u.convert("FUELQ1", 42.0) == 39.0


def test_a_missing_profile_is_logged_once(tmp_path, caplog):
    clock = Clock()
    caplog.set_level("INFO", logger="fixgw.fuel_tanks")
    u = UsableFuel(str(tmp_path / "missing.json"), clock=clock)
    for n in range(5):
        clock.t = n * fuel_tanks.RECHECK_S
        u.convert("FUELQ1", 1.0)
    assert sum("no aircraft profile" in r.getMessage() for r in caplog.records) == 1


def test_a_written_value_through_the_real_database_reads_usable(tmp_path, database):
    u = UsableFuel(write(tmp_path / "p.json", profile(tank(1))))
    for contents, want in ((42.0, 39.0), (3.0, 0.0), (0.0, 0.0)):
        database.write("FUELQ1", u.convert("FUELQ1", contents))
        assert database.read("FUELQ1")[0] == pytest.approx(want)


# AER-8264 ruling: FUELQt carries the 25.1553 red band as redDepth, gal below
# Min.  Each tank's indicator is marked, so the total does not carry it, and
# it is init data from the configurator, so nothing shipped sets it.
def test_tank_carries_red_depth_and_total_does_not(database):
    assert database.get_raw_item("FUELQ1").get_aux_list() == [
        "Min", "Max", "lowWarn", "lowAlarm", "redDepth"]
    assert "redDepth" not in database.get_raw_item("FUELQT").get_aux_list()
    assert database.read("FUELQ1.redDepth") is None
    database.write("FUELQ1.redDepth", "4.5")
    assert database.read("FUELQ1.redDepth") == 4.5


def test_no_shipped_config_sets_red_depth():
    import re
    from pathlib import Path
    for f in Path("src/fixgw/config").rglob("*"):
        if f.suffix in (".ini", ".yaml"):
            assert not re.search(r"FUELQ\d\.redDepth", f.read_text()), f
