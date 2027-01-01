"""X-Plane's fuel_quantity[n] is tank contents; FUELQn reads usable fuel
(FUELT2, fix-gateway#579).

The bench profile that showed it (2026-12-15): two 42 gal tanks with 3 gal
unusable, so FUELQ1.Max = 39, while the shipped mapping wrote 42 into FUELQ1.
"""

import json
import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from fixgw.plugins.xplane import MainThread

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"
GAL_PER_KG = 0.367437


def shipped():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


def write_profile(path, unusable=(3.0, 3.0)):
    tanks = [{"id": "tk_%d" % n, "label": "T%d" % n, "role": "main", "slot": n,
              "feeds": [{"to": "engine", "n": 1}], "capacity": 42.0, "unusable": u}
             for n, u in enumerate(unusable, 1)]
    path.write_text(json.dumps({"meta": {"fuel": {"schema": 2, "tanks": tanks}}}))
    return str(path)


def plugin(config):
    parent = MagicMock()
    parent.config = config
    with patch("socket.socket"):
        return MainThread(parent)


def feed_gal(xp, key, gal):
    [index] = [i for i, e in xp.dataref_map.items() if e[0] == key]
    xp._ingest_rref(b"RREF," + struct.pack("<If", index, gal / GAL_PER_KG))


def written(xp, key):
    return [c.args[1] for c in xp.parent.db_write.call_args_list if c.args[0] == key]


def test_the_shipped_config_takes_unusable_from_the_delivered_profile():
    assert shipped()["tank_unusable"] == "~/makerplane/pyefis/config/aircraft_profile.json"


def test_tank_contents_reach_fuelq_as_usable_fuel(tmp_path):
    cfg = dict(shipped(), tank_unusable=write_profile(tmp_path / "p.json", (3.0, 0.0)))
    xp = plugin(cfg)
    for gal in (42.0, 20.0, 3.0, 1.0):
        feed_gal(xp, "FUELQ1", gal)
        feed_gal(xp, "FUELQ2", gal)
    assert written(xp, "FUELQ1") == pytest.approx([39.0, 17.0, 0.0, 0.0], abs=1e-4)
    # Tank 2 has no unusable fuel in the profile: contents unchanged.
    assert written(xp, "FUELQ2") == pytest.approx([42.0, 20.0, 3.0, 1.0], abs=1e-4)


def test_without_the_option_contents_are_written_unchanged(tmp_path):
    cfg = shipped()
    del cfg["tank_unusable"]
    xp = plugin(cfg)
    feed_gal(xp, "FUELQ1", 42.0)
    assert written(xp, "FUELQ1") == pytest.approx([42.0], abs=1e-4)


def test_a_data_row_tank_slot_is_converted_too(tmp_path):
    xp = plugin({"recv": {62: ["FUELQ1", "IAS", "_", "_", "_", "_", "_", "_"]},
                 "tank_unusable": write_profile(tmp_path / "p.json")})
    xp.writedata(62, [10.0, 90.0, 0, 0, 0, 0, 0, 0])
    assert written(xp, "FUELQ1") == [7.0]
    assert written(xp, "IAS") == [90.0]
