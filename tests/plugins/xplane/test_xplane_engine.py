"""The shipped xplane.yaml maps the engine and fuel gauges (XPENG1,
fix-gateway#556), and a datarefs row may carry an offset.

Before, the shipped config mapped no engine or fuel data, so with X-Plane in
the loop every engine gauge sat at zero. Oil temperature needs the offset: the
SR22's oil_temperature_deg_C reads degF (its .acf sets _oilT_is_C 0), and
OILT1 is degC.
"""

import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from fixgw.plugins.xplane import MainThread, _build_dataref_map

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"

ENG = "sim/cockpit2/engine/indicators/"
FUEL_GAL_PER_KG = 0.367437    # 6.0 lb per US gal of avgas
FUEL_GPH_PER_KG_S = 1322.78   # the same, times 3600 s/hr

# key: (dataref, scale, offset) the shipped config maps it with.
EXPECTED = {
    "TACH1": (ENG + "engine_speed_rpm[0]", 1.0, 0.0),
    "MAP1": (ENG + "MPR_in_hg[0]", 1.0, 0.0),
    "OILP1": (ENG + "oil_pressure_psi[0]", 1.0, 0.0),
    "OILT1": (ENG + "oil_temperature_deg_C[0]", 0.555556, -17.7778),
    "FUELF1": (ENG + "fuel_flow_kg_sec[0]", FUEL_GPH_PER_KG_S, 0.0),
    "FUELP1": (ENG + "fuel_pressure_psi[0]", 1.0, 0.0),
    "FUELQ1": ("sim/cockpit2/fuel/fuel_quantity[0]", FUEL_GAL_PER_KG, 0.0),
    "FUELQ2": ("sim/cockpit2/fuel/fuel_quantity[1]", FUEL_GAL_PER_KG, 0.0),
}
for _n in range(6):
    EXPECTED[f"CHT1{_n + 1}"] = (
        f"sim/flightmodel2/engines/CHT_CYL_cel[{_n}]", 1.0, 0.0)
    EXPECTED[f"EGT1{_n + 1}"] = (
        f"sim/flightmodel2/engines/EGT_CYL_cel[{_n}]", 1.0, 0.0)


def shipped():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


def plugin(config):
    parent = MagicMock()
    parent.config = config
    with patch("socket.socket"):
        return MainThread(parent)


def written(xp, key):
    return [c.args[1] for c in xp.parent.db_write.call_args_list
            if c.args[0] == key]


def feed(xp, key, value):
    [index] = [i for i, e in xp.dataref_map.items() if e[0] == key]
    xp._ingest_rref(b"RREF," + struct.pack("<If", index, value))


def test_the_offset_form_parses_to_a_scale_offset_pair():
    m = _build_dataref_map({"OILT1": ["a/b[0]", 0.5, -10]})
    assert list(m.values()) == [("OILT1", "a/b[0]", (0.5, -10.0))]


def test_the_two_element_form_is_unchanged():
    m = _build_dataref_map({"CDI": ["a/b", 0.4], "COURSE": "c/d"})
    assert sorted(m.values()) == [("CDI", "a/b", 0.4), ("COURSE", "c/d", 1.0)]


def test_the_offset_is_added_after_the_scale():
    xp = plugin({"datarefs": {"OILT1": ["oil", 0.555556, -17.7778]}})
    for degf in (212.0, 32.0, 0.0):
        feed(xp, "OILT1", degf)
    assert written(xp, "OILT1") == pytest.approx([100.0, 0.0, -17.7778],
                                                 abs=1e-3)


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_the_shipped_config_maps_each_engine_and_fuel_key(key):
    rows = [e for e in _build_dataref_map(shipped()["datarefs"]).values()
            if e[0] == key]
    assert len(rows) == 1
    _key, dref, scale = rows[0]
    scale, offset = scale if isinstance(scale, tuple) else (scale, 0.0)
    assert (dref, scale, offset) == EXPECTED[key]


def test_shipped_rows_convert_the_sim_units():
    xp = plugin({"datarefs": shipped()["datarefs"]})
    # 46 gal of avgas per side, at 6.0 lb/gal, as X-Plane reports it in kg.
    feed(xp, "FUELQ1", 46 * 6.0 * 0.45359237)
    # 14 gal/hr in kg/s.
    feed(xp, "FUELF1", 14 * 6.0 * 0.45359237 / 3600)
    feed(xp, "OILT1", 185.0)       # degF on the SR22
    feed(xp, "CHT11", 180.0)       # already degC
    assert written(xp, "FUELQ1") == pytest.approx([46.0], abs=0.01)
    assert written(xp, "FUELF1") == pytest.approx([14.0], abs=0.01)
    assert written(xp, "OILT1") == pytest.approx([85.0], abs=0.01)
    assert written(xp, "CHT11") == [180.0]
