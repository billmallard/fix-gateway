"""A key mapped by a Data Output row and by a dataref has one path (XPDUP1).

On 2026-12-14 X-Plane's Data Output reached the bench gateway for the first
time. The bench's xplane.yaml mapped PITCH, ROLL, HEAD, IAS and ten more keys
both by DATA row slot and by RREF dataref, the two streams took turns writing
each key, and the attitude indicator bounced. The plugin now keeps the
dataref and drops the slot at load (fix-gateway#553).

The same capture showed the shipped config reading ALAT from the axial load.
"""

import logging
import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from fixgw.plugins.xplane import HEADER, MainThread

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"


def plugin(config):
    parent = MagicMock()
    parent.config = config
    parent.log = logging.getLogger("test.xplane")
    with patch("socket.socket"):
        return MainThread(parent)


# The bench's xplane.yaml on 2026-12-14 (DATA rows as shipped, plus its
# standing RREF block), cut to the rows that collided and one that did not.
BENCH = {
    "recv": {
        17: ["PITCH", "ROLL", "_", "_", "HEAD", "MAGVAR", "_", "_"],
        18: ["AOA", "_", "TRACK", "VPATH", "_", "_", "_", "_"],
    },
    "datarefs": {
        "PITCH": "sim/flightmodel/position/theta",
        "ROLL": "sim/flightmodel/position/phi",
        "HEAD": "sim/flightmodel/position/mag_psi",
        "MAGVAR": "sim/flightmodel/position/magnetic_variation",
        "TRACK": "sim/flightmodel/position/hpath",
        "VPATH": "sim/flightmodel/position/vpath",
    },
}


def writes(xp, key):
    return [c.args[1] for c in xp.parent.db_write.call_args_list
            if c.args[0] == key]


def data_packet(index, *slots):
    slots = list(slots) + [-999.0] * (8 - len(slots))
    return HEADER + b"\x00" + struct.pack("<i8f", index, *slots)


def rref_index(xp, key):
    [index] = [i for i, e in xp.dataref_map.items() if e[0] == key]
    return index


def test_a_key_mapped_both_ways_is_written_only_by_its_dataref():
    xp = plugin(BENCH)

    # Row 17 then the RREF reply, each with its own pitch sample.
    xp._ingest_packet(data_packet(17, 4.0, -20.0, 0.0, 0.0, 90.0, 3.0))
    xp._ingest_rref(b"RREF," + struct.pack("<If", rref_index(xp, "PITCH"), 5.0))

    assert writes(xp, "PITCH") == [5.0]
    assert writes(xp, "ROLL") == []
    assert writes(xp, "HEAD") == []


def test_a_slot_no_dataref_maps_still_writes():
    xp = plugin(BENCH)
    xp._ingest_packet(data_packet(18, 2.5, 0.0, 91.0, -1.0))
    assert writes(xp, "AOA") == [2.5]
    assert writes(xp, "TRACK") == []
    assert writes(xp, "VPATH") == []


def test_the_dropped_slots_are_named_in_one_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        plugin(BENCH)
    [line] = [r.getMessage() for r in caplog.records
              if r.levelno == logging.WARNING and "slots ignored" in r.getMessage()]
    assert "PITCH (row 17 slot 0; datarefs: sim/flightmodel/position/theta)" in line
    for key in ("ROLL", "HEAD", "MAGVAR", "TRACK", "VPATH"):
        assert key + " (row " in line
    assert "AOA" not in line


def test_a_config_with_no_overlap_keeps_every_slot(caplog):
    cfg = {"recv": BENCH["recv"],
           "datarefs": {"ALT": "sim/cockpit2/gauges/indicators/altitude_ft_pilot"}}
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp = plugin(cfg)
    assert xp.recv_map[17] == ["PITCH", "ROLL", None, None, "HEAD", "MAGVAR", None, None]
    assert not [r for r in caplog.records if "slots ignored" in r.getMessage()]


# Row 4 as X-Plane 12 sent it in the 2026-12-14 configuration's climb
# (bench capture, session 247d44e1c83d): Mach, -, VVI, ?, g_nrml, -g_axil,
# g_side, -. A probe subscribed to the forces datarefs matched slot 6 to
# g_side within 0.0004 g over 1184 packets; slot 5 is the axial load.
ROW4_CLIMB = (0.1716, -999.0, 747.2943, -143.1976, 0.9601, 0.0911, 0.0010, -999.0)


def test_the_shipped_config_reads_alat_from_the_side_load_slot():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        cfg = yaml.safe_load(f)["xplane"]
    xp = plugin({"recv": cfg["recv"], "datarefs": cfg["datarefs"]})
    xp._ingest_packet(data_packet(4, *ROW4_CLIMB))
    assert writes(xp, "ALAT") == [pytest.approx(0.0010)]
    assert writes(xp, "VS") == [pytest.approx(747.2943)]


def test_the_shipped_config_reads_no_key_two_ways():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        cfg = yaml.safe_load(f)["xplane"]
    drefs = {str(k).upper() for k in cfg["datarefs"]}
    slots = {k for row in cfg["recv"].values() for k in row if k not in ("_", None)}
    assert slots & drefs == set()
