"""Position from X-Plane's RPOS message, in double precision (XPPOS1).

Row 20 and the RREF datarefs carry latitude and longitude as float32: 0.42 m
of latitude and about 0.7 m of longitude in the contiguous US. pyEfis #1049
measured the SVS runway stepping 16 px between frames on short final from
that grid. RPOS sends longitude, latitude and elevation as doubles; with
``rpos_hz`` set the plugin writes position slot 1 from it, and from nothing
else (fix-gateway#793).
"""

import logging
import socket
import struct
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from fixgw.plugins.xplane import HEADER, MainThread
from tests.waiting import wait_until

CONFIG = Path(__file__).resolve().parents[3] / "src/fixgw/config"

# A latitude and longitude near KMRB a float32 cannot hold (its neighbours
# there are 3.8e-6 deg apart), and an elevation in metres.
LAT, LON, ELE_M = 39.232175771234, -77.983012345678, 152.4031


def shipped():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


def plugin(config):
    parent = MagicMock()
    parent.config = config
    parent.log = logging.getLogger("test.xplane")
    with patch("socket.socket"):
        return MainThread(parent)


def writes(xp, key):
    return [c.args[1] for c in xp.parent.db_write.call_args_list
            if c.args[0] == key]


def rpos_packet(lon, lat, ele, agl=30.0):
    """An RPOS reply as X-Plane 12 sends it: "RPOS4", three doubles, ten
    floats."""
    return b"RPOS4" + struct.pack(
        "<ddd10f", lon, lat, ele, agl, 2.5, 271.0, -1.0,
        -60.0, -1.5, 0.5, 0.0, 0.01, 0.0)


def data_packet(index, *slots):
    slots = list(slots) + [-999.0] * (8 - len(slots))
    return HEADER + b"\x00" + struct.pack("<i8f", index, *slots)


def test_rpos_writes_position_in_double_precision():
    assert struct.unpack("<f", struct.pack("<f", LAT))[0] != LAT
    xp = plugin({"rpos_hz": 20})
    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
    assert writes(xp, "GPS1LAT") == [LAT]
    assert writes(xp, "GPS1LONG") == [LON]
    assert writes(xp, "GPS1TALT") == [pytest.approx(ELE_M / 0.3048, abs=1e-9)]


def test_a_short_rpos_packet_writes_nothing():
    xp = plugin({"rpos_hz": 20})
    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M)[:40])
    xp.parent.db_write.assert_not_called()


def test_rpos_is_off_unless_configured():
    cfg = shipped()
    xp = plugin({"recv": cfg["recv"], "datarefs": cfg["datarefs"]})
    assert xp.rpos_keys() == {}
    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
    xp._ingest_packet(data_packet(20, 39.25, -77.98, 600.0, 100.0))
    assert writes(xp, "GPS1LAT") == [pytest.approx(39.25)]
    assert writes(xp, "GPS1LONG") == [pytest.approx(-77.98)]


def test_a_key_rpos_writes_is_not_also_written_from_row_20_or_a_dataref(caplog):
    cfg = shipped()
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp = plugin({"recv": cfg["recv"], "datarefs": cfg["datarefs"],
                     "rpos_hz": 20})

    # Row 20 still gives AGL; its latitude and longitude slots are dropped.
    xp._ingest_packet(data_packet(20, 39.25, -77.98, 600.0, 100.0))
    assert writes(xp, "GPS1LAT") == []
    assert writes(xp, "GPS1LONG") == []
    assert writes(xp, "AGL") == [pytest.approx(100.0)]
    # Neither the shipped elevation dataref nor the TALT fallback subscribes.
    assert not [e for e in xp.dataref_map.values() if e[0] == "GPS1TALT"]

    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
    assert writes(xp, "GPS1LAT") == [LAT]

    [line] = [r.getMessage() for r in caplog.records
              if r.levelno == logging.WARNING and "position from RPOS" in r.getMessage()]
    assert "GPS1LAT (row 20 slot 0)" in line
    assert "GPS1LONG (row 20 slot 1)" in line
    assert "GPS1TALT (datarefs: sim/flightmodel/position/elevation)" in line


def test_rpos_takes_position_slot_1_and_gives_it_up_with_it():
    xp = plugin({"rpos_hz": 20})
    assert xp.position_slots() == [1]
    assert {"GPS1LAT", "GPS1LONG", "GPS1TALT"} <= xp.written_keys()
    xp.drop_slot(1)            # another source holds slot 1
    assert xp.rpos_keys() == {}
    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
    xp.parent.db_write.assert_not_called()


def test_the_shipped_config_leaves_rpos_off():
    # X-Plane keeps one RPOS stream, and private gateways copy the shipped
    # config: on there, each would take position from the bench's gateway.
    cfg = shipped()
    assert cfg["rpos_hz"] == 0
    xp = plugin(cfg)
    assert xp.rpos_keys() == {}
    xp._ingest_packet(data_packet(20, 39.25, -77.98, 600.0, 100.0))
    assert writes(xp, "GPS1LAT") == [pytest.approx(39.25)]


def quiet_warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and "no RPOS position" in r.getMessage()]


def test_rpos_silent_while_the_sim_talks_is_said_once(caplog):
    xp = plugin({"rpos_hz": 20})
    xp._rpos_since = 100.0
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp._last_rx = 101.9
        xp.check_rpos(101.9)            # inside the 2 s allowance
        assert quiet_warnings(caplog) == []
        xp._last_rx = 102.5
        xp.check_rpos(102.5)            # RREF still arriving, no RPOS yet
        xp._last_rx = 104.0
        xp.check_rpos(104.0)
    [line] = quiet_warnings(caplog)
    assert "one RPOS stream" in line


def test_rpos_back_is_said_and_a_later_silence_warns_again(caplog):
    xp = plugin({"rpos_hz": 20})
    xp._rpos_since = 0.0
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp._last_rx = 5.0
        xp.check_rpos(5.0)
        xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
        assert any("RPOS position is back" in r.getMessage() for r in caplog.records)
        xp._last_rx = xp._rpos_rx + 3.0
        xp.check_rpos(xp._rpos_rx + 3.0)
    assert len(quiet_warnings(caplog)) == 2


def test_a_silent_sim_is_not_blamed_on_rpos(caplog):
    xp = plugin({"rpos_hz": 20})
    xp._rpos_since = 0.0
    xp._last_rx = 1.0                   # nothing at all from the sim since
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp.check_rpos(30.0)
    assert quiet_warnings(caplog) == []


# ----------------------------------------------------------------------
# The request on the wire, against a fake X-Plane over loopback UDP.
# ----------------------------------------------------------------------
def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeXPlane:
    """Records every RPOS request and, while the last one asked for a rate,
    answers each packet it receives with one RPOS reply to the sender."""

    def __init__(self, port):
        self.requests = []                  # the rate strings, in order
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.02)
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        addr = None
        while not self._stop:
            try:
                data, sender = self.sock.recvfrom(1024)
            except socket.timeout:
                data = None
            except OSError:
                return
            if data and data[:5] == b"RPOS\x00" and len(data) == 15:
                rate = data[5:].rstrip(b"\x00").decode()
                self.requests.append(rate)
                addr = sender if float(rate) > 0 else None
            if addr is not None:
                self.sock.sendto(rpos_packet(LON, LAT, ELE_M), addr)

    def stop(self):
        self._stop = True
        self._thread.join(1.0)
        self.sock.close()


def test_the_request_is_resent_and_cancelled_at_stop():
    parent = MagicMock()
    parent.config = {
        "ipaddress": "127.0.0.1",
        "udp_in": _free_udp_port(),
        "udp_out": _free_udp_port(),
        "send_interval": 0.05,
        "rref_resubscribe": 0.2,
        "rpos_hz": 20,
    }
    written = []
    parent.db_write.side_effect = lambda key, value: written.append((key, value))
    xp = FakeXPlane(parent.config["udp_out"])
    t = MainThread(parent)
    t.daemon = True
    try:
        t.start()
        wait_until(lambda: ("GPS1LAT", LAT) in written,
                   message="GPS1LAT from the fake sim's RPOS reply")
        wait_until(lambda: len(xp.requests) >= 3,
                   message="the RPOS request re-sent on rref_resubscribe")
        assert set(xp.requests) == {"20"}
        t.stop()
        t.join(2.0)
        wait_until(lambda: xp.requests[-1] == "0",
                   message="RPOS stopped (rate 0) when the plugin stops")
    finally:
        t.getout = True
        t.join(2.0)
        t.close()
        xp.stop()


def test_a_sim_that_comes_up_late_is_not_warned_about(caplog):
    # On the bench (2026-12-28) the gateway asked for RPOS 50 s before X-Plane
    # came up, and the sim's first packet drew "no RPOS position for 50 s".
    xp = plugin({"rpos_hz": 20})
    xp._rpos_since = 0.0                # requested at start, sim not up
    sent = []
    xp.send_rpos = sent.append
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp.heard(50.0)                  # the sim's first packet
        xp.check_rpos(50.0)
        xp.heard(51.0)
        xp.check_rpos(51.0)
    assert quiet_warnings(caplog) == []
    assert sent == [20]                 # asked again the moment the sim is up
    with caplog.at_level(logging.WARNING, logger="test.xplane"):
        xp.heard(51.8)                  # still talking, RPOS still silent
        xp.heard(52.5)
        xp.check_rpos(52.5)
    assert len(quiet_warnings(caplog)) == 1


def test_a_sim_back_after_a_gap_is_asked_again():
    xp = plugin({"rpos_hz": 20})
    xp._rpos_since = 0.0
    sent = []
    xp.send_rpos = sent.append
    xp.heard(1.0)
    xp.heard(1.5)                       # steady stream: no re-request
    xp.heard(10.0)                      # back after 8.5 s of silence
    assert sent == [20, 20]
    assert xp._rpos_since == 10.0
