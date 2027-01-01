"""The xplane provider maps NAVSRC onto X-Plane's HSI source itself (PROV3,
fix-gateway#320).

X-Plane's HSI_source_select numbering used to reach the sim as XPHSISRC, a
catalog key a shared compute remap made from NAVSRC for this one
integration. It is the provider's encoding, so it lives in the provider:
``dataref_writes`` takes ``[dataref, {code: value}]``, as ``datarefs`` does,
and XPHSISRC is gone from the catalog and compute.

These run the shipped database and the shipped ``connections/xplane.yaml``
with no compute plugin and no sim: the DREF packets the plugin sends are
read off a mocked socket.
"""

import logging
import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

import fixgw.database as database
import fixgw.plugins.compute
from fixgw import cfg
from fixgw.plugins.xplane import MainThread

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"
HSI = "sim/cockpit2/radios/actuators/HSI_source_select_pilot"


def shipped(name):
    with open(CONFIG / "connections" / name) as f:
        return yaml.safe_load(f)


def _thread(dataref_writes):
    parent = MagicMock()
    parent.config = {"dataref_writes": dataref_writes}
    parent.db_read = database.read
    with patch("socket.socket"):
        xp = MainThread(parent)
    return xp


def _sent(xp):
    """(dataref, value) for each DREF the plugin has sent, in order."""
    out = []
    for call in xp.sock.sendto.call_args_list:
        packet = call.args[0]
        if packet[:4] == b"DREF":
            value, dref = struct.unpack("<xxxxxf500s", packet)
            out.append((dref.rstrip(b"\x00").decode(), value))
    return out


@pytest.fixture
def shipped_db():
    database.init(str(CONFIG / "database.yaml"))


def test_xphsisrc_is_retired():
    with open(CONFIG / "database" / "ahrs.yaml") as f:
        assert "XPHSISRC" not in [e.get("key") for e in yaml.safe_load(f)["items"]]
    for function in shipped("compute.yaml")["compute"]["functions"]:
        assert function.get("output") != "XPHSISRC"


def test_a_navsrc_change_sends_the_hsi_source(shipped_db):
    """NAV1, NAV2 and GPS each reach the sim's HSI source, with no
    XPHSISRC in the database and no compute running."""
    with pytest.raises(KeyError):
        database.get_raw_item("XPHSISRC").value  # noqa: B018
    xp = _thread(shipped("xplane.yaml")["xplane"]["dataref_writes"])
    for navsrc in (0, 1, 2, 0):
        database.write("NAVSRC", navsrc)
        xp.senddref()
        assert _sent(xp)[-1] == (HSI, float(navsrc))
    assert len(_sent(xp)) == 4       # once per change


def test_gps2_goes_to_xplanes_one_gps(shipped_db):
    xp = _thread(shipped("xplane.yaml")["xplane"]["dataref_writes"])
    database.write("NAVSRC", 3)
    xp.senddref()
    assert _sent(xp) == [(HSI, 2.0)]


def _warnings(xp, text):
    return [c for c in xp.log.warning.call_args_list if text in c.args[0] % c.args[1:]]


def test_a_code_the_table_does_not_list_sends_nothing(shipped_db):
    xp = _thread({"NAVSRC": [HSI, {0: 0, 1: 1}]})
    database.write("NAVSRC", 2)
    xp.senddref()
    xp.reassert_drefs()
    xp.senddref()
    assert _sent(xp) == []
    assert len(_warnings(xp, "not in its table")) == 1     # said once


def test_a_plain_dataref_is_sent_unchanged(shipped_db):
    xp = _thread({"NAVSRC": HSI})
    database.write("NAVSRC", 1)
    xp.senddref()
    assert _sent(xp) == [(HSI, 1.0)]


def test_an_edited_map_naming_xphsisrc_sends_navsrc(shipped_db):
    """An xplane.yaml edited before PROV3 keeps the sim's HSI following
    the EFIS, and says once to rename the line."""
    xp = _thread({"XPHSISRC": HSI})
    assert "XPHSISRC" not in xp.dref_writes
    assert len(_warnings(xp, "XPHSISRC, which is retired")) == 1
    for navsrc, sent in ((0, 0.0), (1, 1.0), (3, 2.0)):
        database.write("NAVSRC", navsrc)
        xp.senddref()
        assert _sent(xp)[-1] == (HSI, sent)


def test_an_edited_compute_remap_into_xphsisrc_is_said_once(shipped_db, caplog):
    """A compute.yaml edited before PROV3 still remaps NAVSRC into
    XPHSISRC: compute says so once at start, and a NAVSRC change raises
    nothing in the callbacks."""
    functions = [{"function": "remap", "inputs": ["NAVSRC"], "output": "XPHSISRC",
                  "table": [0, 1, 2], "require_leader": False}]
    cc, cc_meta = cfg.from_yaml(yaml.safe_dump({"functions": functions}), metadata=True)
    pl = fixgw.plugins.compute.Plugin("compute", cc, cc_meta)
    with caplog.at_level(logging.ERROR):
        pl.start()
        try:
            database.write("NAVSRC", 1)
        finally:
            pl.shutdown()
    # The rest are compute's missing-select errors for this one-block config.
    said = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR and "XPHSISRC" in r.getMessage()]
    assert len(said) == 1 and "remap XPHSISRC off" in said[0], said
