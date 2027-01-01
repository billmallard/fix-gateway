# The position slot keys (SRC5a, fix-gateway#313): database/position.yaml
# defines each slot's copy of the group by hand. The position select copies
# a slot's value into the canonical key, so a slot item whose range, units or
# tol drifted from its canonical item would clamp or age differently, with no
# error. They are held equal here.
from pathlib import Path

import yaml

from fixgw import position

DB = Path("src/fixgw/config/database")
FIELDS = ("type", "min", "max", "units", "initial", "tol")


def items(name):
    return {it["key"]: it for it in yaml.safe_load((DB / name).read_text())["items"]}


def test_every_slot_item_matches_its_canonical_item():
    canonical, slots = items("ahrs.yaml"), items("position.yaml")
    for n in range(1, position.SLOTS + 1):
        for key in position.GROUP:
            got = slots[position.slot_key(n, key)]
            want = canonical[key]
            assert {f: got.get(f) for f in FIELDS} == {f: want.get(f) for f in FIELDS}, (n, key)


def test_position_yaml_defines_exactly_the_slots_and_the_two_selector_keys():
    want = {position.slot_key(n, k) for n in range(1, position.SLOTS + 1) for k in position.GROUP}
    assert set(items("position.yaml")) == want | {position.SELECTOR, position.USED}


def test_position_yaml_is_included_before_custom_yaml():
    text = Path("src/fixgw/config/database.yaml").read_text()
    assert text.index("database/position.yaml") < text.index("database/custom.yaml")
