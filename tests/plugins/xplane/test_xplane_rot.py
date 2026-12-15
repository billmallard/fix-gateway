"""The shipped xplane.yaml writes ROT in deg/s (BRF43, fix-gateway#460).

ROT came from Data Output row 16, slot Rrad_sec, written with no scale, so a
standard-rate turn (3 deg/s, about 0.052 rad/s) read 0.05 on the turn rate.
The shipped config now reads ROT by name from sim/flightmodel/position/R,
which X-Plane's DataRefs.txt gives in deg/sec, and row 16 no longer maps it.
"""

import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

from fixgw.plugins.xplane import HEADER, MainThread

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"

STANDARD_RATE_RAD = 0.05236  # 3 deg/s


def shipped():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


def plugin(config):
    parent = MagicMock()
    parent.config = config
    with patch("socket.socket"):
        return MainThread(parent)


def rot_writes(xp):
    return [c.args[1] for c in xp.parent.db_write.call_args_list
            if c.args[0] == "ROT"]


def test_the_shipped_config_writes_rot_in_degrees_per_second():
    cfg = shipped()
    xp = plugin({"recv": cfg["recv"], "datarefs": cfg["datarefs"]})

    # Row 16 as X-Plane sends it in a standard-rate turn: Q, P, R.
    row = struct.pack("<i8f", 16, 0.0, 0.0, STANDARD_RATE_RAD,
                      -999.0, -999.0, -999.0, -999.0, -999.0)
    xp._ingest_packet(HEADER + b"\x00" + row)
    assert rot_writes(xp) == []

    [index] = [i for i, e in xp.dataref_map.items() if e[0] == "ROT"]
    assert xp.dataref_map[index][1:] == ("sim/flightmodel/position/R", 1.0)
    xp._ingest_rref(b"RREF," + struct.pack("<If", index, 3.0))
    assert rot_writes(xp) == [3.0]
