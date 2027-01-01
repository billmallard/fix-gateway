"""Unit tests for the X-Plane fix-gateway plugin.

Exercises the data-driven recv/send mappings, packet parsing, and the
legacy ``idxN:`` config form. Real UDP sockets are mocked via patches
on ``socket.socket`` so the tests don't bind any ports.
"""

import struct
import sys
import types
from unittest.mock import MagicMock, patch, call

import pytest

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import (
    HEADER,
    NO_VALUE,
    RREF_BASE,
    TALT_DATAREF,
    MainThread,
    Plugin,
    _build_dataref_map,
    _build_index_map,
    _normalise_slot,
    _parse_slot_list,
)
from fixgw.plugins.xplane import apoff, fixq


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def test_normalise_slot_handles_skip_aliases():
    for empty in (None, "", "_", "x", "X", " _ ", "  "):
        assert _normalise_slot(empty) is None
    assert _normalise_slot("ias") == "IAS"
    assert _normalise_slot("LAT") == "LAT"
    assert _normalise_slot(" Long ") == "LONG"


def test_parse_slot_list_list_form_pads_to_eight():
    slots = _parse_slot_list(["PITCH", "ROLL", "_", "HEAD"])
    assert slots == ["PITCH", "ROLL", None, "HEAD", None, None, None, None]


def test_parse_slot_list_legacy_comma_form():
    slots = _parse_slot_list("IAS,X,X,TAS,X,X,X,X")
    assert slots == ["IAS", None, None, "TAS", None, None, None, None]


def test_parse_slot_list_truncates_to_eight():
    extra = list("ABCDEFGHIJ")  # 10 entries
    slots = _parse_slot_list(extra)
    assert len(slots) == 8
    assert slots == [c.upper() for c in "ABCDEFGH"]


def test_build_index_map_str_and_int_keys():
    m = _build_index_map({
        20: ["LAT", "LONG", "ALT", "AGL", "_", "_", "_", "_"],
        "17": "PITCH,ROLL,_,HEAD,_,_,_,_",
        "not-an-index": ["IAS"],
    })
    assert set(m.keys()) == {17, 20}
    assert m[20] == ["LAT", "LONG", "ALT", "AGL", None, None, None, None]
    assert m[17] == ["PITCH", "ROLL", None, "HEAD", None, None, None, None]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_parent():
    parent = MagicMock()
    parent.config = {
        "ipaddress": "10.0.0.99",
        "udp_in": 49001,
        "udp_out": 49002,
        "recv": {
            3:  ["IAS", "_", "TAS", "GS", "_", "_", "_", "_"],
            17: ["PITCH", "ROLL", "_", "HEAD", "_", "_", "_", "_"],
            20: ["LAT", "LONG", "ALT", "AGL", "_", "_", "_", "_"],
        },
        "send": {
            25: ["THR1", "_", "_", "_", "_", "_", "_", "_"],
        },
    }
    parent.log = MagicMock()
    parent.db_write = MagicMock()
    # db_read returns (value, ...) tuples in the netfix client; some plugin
    # builds return scalars. The plugin handles both.
    parent.db_read = MagicMock(return_value=(0.75,))
    return parent


@pytest.fixture
def main_thread(mock_parent):
    with patch("socket.socket"):
        return MainThread(mock_parent)


# ---------------------------------------------------------------------------
# writedata — X-Plane -> FIX
# ---------------------------------------------------------------------------

def test_writedata_speeds(mock_parent, main_thread):
    main_thread.writedata(3, [105.0, 102.0, 110.0, 95.0, 0, 0, 0, 0])
    mock_parent.db_write.assert_has_calls([
        call("IAS", 105.0),
        call("TAS", 110.0),
        call("GPS1GS", 95.0),
    ], any_order=True)
    # "_" slots must not produce writes
    written_keys = [c.args[0] for c in mock_parent.db_write.call_args_list]
    assert "X" not in written_keys
    assert "_" not in written_keys


def test_writedata_attitude(mock_parent, main_thread):
    main_thread.writedata(17, [-2.5, 8.3, 271.0, 273.0, 0, 0, 0, 0])
    mock_parent.db_write.assert_has_calls([
        call("PITCH", -2.5),
        call("ROLL", 8.3),
        call("HEAD", 273.0),
    ], any_order=True)


def test_a_map_naming_the_canonical_position_writes_slot_1_and_says_so(mock_parent, main_thread):
    # SRC5a: only compute's position select writes LAT; a map edited before
    # the slots (this fixture's rows name GS, LAT and LONG) writes slot 1.
    assert main_thread.recv_map[20][:2] == ["GPS1LAT", "GPS1LONG"]
    assert main_thread.recv_map[3][3] == "GPS1GS"
    [warning] = [c for c in mock_parent.log.warning.call_args_list
                 if "position select" in c.args[0]]
    assert warning.args[1] == "GS, LAT, LONG"


def test_the_shipped_map_names_slot_1_and_no_canonical_position_key():
    import yaml
    from fixgw import position
    with open("src/fixgw/config/connections/xplane.yaml") as f:
        cfg = yaml.safe_load(f)["xplane"]
    keys = {k for row in cfg["recv"].values() for k in row} | set(cfg["datarefs"])
    assert {"GPS1LAT", "GPS1LONG", "GPS1TALT", "GPS1GS", "GPS1TRACK"} <= keys
    assert not keys & set(position.GROUP)


def test_writedata_position(mock_parent, main_thread):
    main_thread.writedata(20, [34.42, -119.85, 12000.0, 11500.0, 0, 0, 0, 0])
    mock_parent.db_write.assert_has_calls([
        call("GPS1LAT", 34.42),
        call("GPS1LONG", -119.85),
        call("ALT", 12000.0),
        call("AGL", 11500.0),
    ], any_order=True)


def test_writedata_unmapped_index_is_silent(mock_parent, main_thread):
    main_thread.writedata(99, [0.0] * 8)
    mock_parent.db_write.assert_not_called()
    mock_parent.log.debug.assert_called_with("xplane: unmapped index %d", 99)


def test_writedata_filters_no_value_sentinel(mock_parent, main_thread):
    """X-Plane fills slots that aren't enabled in the data-output
    panel with -999.0. The plugin must NOT propagate that value to the
    FIX database — it would silently turn downstream consumers (e.g.
    ``HEAD - MAGVAR`` correction in pyEfis) into nonsense."""
    main_thread.writedata(20, [-999.0, -999.0, -999.0, -999.0, 0, 0, 0, 0])
    # No db_write call should have fired for the four sentinel slots
    # (the remaining four are mapped to "_" so they wouldn't write anyway).
    mock_parent.db_write.assert_not_called()


def test_writedata_filters_sentinel_per_slot(mock_parent, main_thread):
    """A mixed row with some valid floats and some -999 sentinels must
    publish only the valid slots."""
    # idx 20 slots: [LAT, LONG, ALT, AGL, _, _, _, _]
    main_thread.writedata(20, [34.5, -999.0, 1000.0, -999.0, 0, 0, 0, 0])
    keys_written = sorted(c.args[0] for c in mock_parent.db_write.call_args_list)
    assert keys_written == ["ALT", "GPS1LAT"]
    # And the values came through unmodified
    by_key = {c.args[0]: c.args[1] for c in mock_parent.db_write.call_args_list}
    assert by_key["GPS1LAT"] == 34.5
    assert by_key["ALT"] == 1000.0


def test_writedata_db_failure_is_logged_not_raised(mock_parent, main_thread):
    mock_parent.db_write.side_effect = RuntimeError("no such key")
    # Should not propagate; the loop must keep running across bad keys.
    main_thread.writedata(20, [34.0, -120.0, 1000.0, 800.0, 0, 0, 0, 0])
    assert mock_parent.log.warning.called


# ---------------------------------------------------------------------------
# Packet parsing
# ---------------------------------------------------------------------------

def _make_packet(rows):
    """Build a well-formed X-Plane DATA packet from (index, [8 floats])."""
    buf = HEADER + b"\x00"
    for idx, floats in rows:
        pad = list(floats) + [0.0] * (8 - len(floats))
        buf += struct.pack("<i", idx) + struct.pack("<8f", *pad)
    return buf


def test_ingest_packet_dispatches_each_row(mock_parent, main_thread):
    pkt = _make_packet([
        (3,  [120.0, 0, 130.0, 110.0, 0, 0, 0, 0]),
        (17, [1.5, -2.0, 270.0, 272.0, 0, 0, 0, 0]),
    ])
    main_thread._ingest_packet(pkt)
    keys = sorted(c.args[0] for c in mock_parent.db_write.call_args_list)
    assert "IAS" in keys and "TAS" in keys and "GPS1GS" in keys
    assert "PITCH" in keys and "ROLL" in keys and "HEAD" in keys


def test_ingest_packet_rejects_bad_header(mock_parent, main_thread):
    main_thread._ingest_packet(b"XXXX\x00" + b"\x00" * 36)
    mock_parent.db_write.assert_not_called()
    assert mock_parent.log.error.called


def test_ingest_packet_rejects_bad_length(mock_parent, main_thread):
    # 5-byte header + 17 body bytes (not a 36-byte multiple)
    main_thread._ingest_packet(HEADER + b"\x00" + b"\x00" * 17)
    mock_parent.db_write.assert_not_called()
    assert mock_parent.log.error.called


# ---------------------------------------------------------------------------
# senddata — FIX -> X-Plane
# ---------------------------------------------------------------------------

def test_senddata_packs_one_row_per_index(mock_parent, main_thread):
    sent = []
    main_thread.sock.sendto = MagicMock(side_effect=lambda buf, addr: sent.append((buf, addr)))
    main_thread.senddata()
    assert len(sent) == 1
    buf, addr = sent[0]
    assert addr == ("10.0.0.99", 49002)
    assert buf[:4] == HEADER
    # idx i32 + 8 floats
    idx = struct.unpack_from("<i", buf, HEADER_LEN := 5)[0]
    assert idx == 25
    # slot 0 holds THR1; mock_parent.db_read returned (0.75,)
    slot0 = struct.unpack_from("<f", buf, 5 + 4)[0]
    assert slot0 == pytest.approx(0.75)
    # slots 1..7 must be the NO_VALUE sentinel
    for i in range(1, 8):
        s = buf[5 + 4 + i * 4: 5 + 4 + (i + 1) * 4]
        assert s == NO_VALUE


def test_senddata_falls_back_to_zero_on_db_read_error(mock_parent, main_thread):
    mock_parent.db_read.side_effect = RuntimeError("unknown key")
    sent = []
    main_thread.sock.sendto = MagicMock(side_effect=lambda buf, addr: sent.append(buf))
    main_thread.senddata()
    slot0 = struct.unpack_from("<f", sent[0], 9)[0]
    assert slot0 == 0.0


# ---------------------------------------------------------------------------
# Legacy idxN config form (kept for backwards compatibility)
# ---------------------------------------------------------------------------

def test_legacy_idx_keys_become_send_map():
    parent = MagicMock()
    parent.config = {
        "ipaddress": "127.0.0.1",
        "udp_in": 49001,
        "udp_out": 49002,
        "idx25": "THR1, THR2, x, x, x, x, x, x",
        "idx29": "MIX1, _, _, _, _, _, _, _",
    }
    parent.log = MagicMock()
    parent.db_read = MagicMock(return_value=(0.5,))
    with patch("socket.socket"):
        t = MainThread(parent)
    assert set(t.send_map.keys()) == {25, 29}
    assert t.send_map[25][:2] == ["THR1", "THR2"]
    assert t.send_map[29] == ["MIX1", None, None, None, None, None, None, None]
    # recv_map left empty when no `recv:` block is provided.
    assert t.recv_map == {}


# ---------------------------------------------------------------------------
# Named-dataref (RREF) subscriptions — X-Plane nav radios -> FIX
# ---------------------------------------------------------------------------

def test_build_dataref_map_assigns_indices_and_scale():
    m = _build_dataref_map({
        "COURSE": "sim/cockpit/radios/nav1_obs_degm",
        "CDI": ["sim/cockpit/radios/nav1_hdef_dot", 0.4],
        "_": "skip/me",                       # skip-alias key dropped
    })
    assert len(m) == 2
    by_key = {e[0]: e for e in m.values()}
    assert set(by_key) == {"COURSE", "CDI"}
    assert by_key["CDI"][1] == "sim/cockpit/radios/nav1_hdef_dot"
    assert by_key["CDI"][2] == 0.4            # scale parsed
    assert by_key["COURSE"][2] == 1.0         # default scale
    assert min(m.keys()) == RREF_BASE         # indices start at RREF_BASE


@pytest.fixture
def main_thread_nav(mock_parent):
    cfg = dict(mock_parent.config)
    cfg["datarefs"] = {
        "COURSE": "sim/cockpit/radios/nav1_obs_degm",
        "CDI": ["sim/cockpit/radios/nav1_hdef_dot", 0.4],
    }
    mock_parent.config = cfg
    with patch("socket.socket"):
        return MainThread(mock_parent)


def test_ingest_rref_writes_scaled_values(mock_parent, main_thread_nav):
    idx_by_key = {e[0]: i for i, e in main_thread_nav.dataref_map.items()}
    # RREF response: "RREF," 5-byte header + (int32 index, float32 value) pairs
    pkt = (b"RREF,"
           + struct.pack("<If", idx_by_key["COURSE"], 52.0)
           + struct.pack("<If", idx_by_key["CDI"], 1.25))   # 1.25 dots
    main_thread_nav._ingest_rref(pkt)
    by_key = {c.args[0]: c.args[1] for c in mock_parent.db_write.call_args_list}
    assert by_key["COURSE"] == pytest.approx(52.0)          # degrees, unscaled
    assert by_key["CDI"] == pytest.approx(0.5)              # 1.25 * 0.4


# fix-gateway#20: with a localizer tuned but not received, X-Plane sent
# nav1_hdef_dot and nav1_vdef_dot as the same raw float32, bits 0x80000004 (a
# negative subnormal). Scaled by the shipped +0.4 / -0.4 it read back as
# -2.2420775429197074e-45 / +2.2420775429197074e-45 on CDI / GSI.
NOT_RECEIVED_BYTES = struct.pack("<I", 0x80000004)


@pytest.fixture
def main_thread_dev(mock_parent):
    cfg = dict(mock_parent.config)
    cfg["datarefs"] = {
        "NAV1CDI": ["sim/cockpit/radios/nav1_hdef_dot", 0.4],
        "NAV1GSI": ["sim/cockpit/radios/nav1_vdef_dot", -0.4],
    }
    mock_parent.config = cfg
    with patch("socket.socket"):
        return MainThread(mock_parent)


def _rref_raw(index, value_bytes):
    return struct.pack("<I", index) + value_bytes


def test_ingest_rref_flushes_subnormal_to_clean_zero(mock_parent, main_thread_dev):
    idx = {e[0]: i for i, e in main_thread_dev.dataref_map.items()}
    pkt = (b"RREF,"
           + _rref_raw(idx["NAV1CDI"], NOT_RECEIVED_BYTES)
           + _rref_raw(idx["NAV1GSI"], NOT_RECEIVED_BYTES))
    main_thread_dev._ingest_rref(pkt)
    by_key = {c.args[0]: c.args[1] for c in mock_parent.db_write.call_args_list}
    # A clean, positive 0.0 at both scales -- not +/-2.24e-45, and not -0.0.
    for key in ("NAV1CDI", "NAV1GSI"):
        assert by_key[key] == 0.0
        assert repr(by_key[key]) == "0.0"


def test_ingest_rref_flush_leaves_real_deflections_alone(mock_parent, main_thread_dev):
    idx = {e[0]: i for i, e in main_thread_dev.dataref_map.items()}
    # Full scale, a small real deflection, and the smallest normal float32.
    for raw in (2.5, -2.5, 0.01, -0.01, 1.1754943508222875e-38):
        mock_parent.db_write.reset_mock()
        pkt = (b"RREF,"
               + struct.pack("<If", idx["NAV1CDI"], raw)
               + struct.pack("<If", idx["NAV1GSI"], raw))
        main_thread_dev._ingest_rref(pkt)
        by_key = {c.args[0]: c.args[1] for c in mock_parent.db_write.call_args_list}
        f32 = struct.unpack("<f", struct.pack("<f", raw))[0]
        assert by_key["NAV1CDI"] == f32 * 0.4
        assert by_key["NAV1GSI"] == f32 * -0.4
        assert by_key["NAV1CDI"] != 0.0


def test_ingest_rref_ignores_unknown_index(mock_parent, main_thread_nav):
    main_thread_nav._ingest_rref(b"RREF," + struct.pack("<If", 99999, 12.0))
    mock_parent.db_write.assert_not_called()


def test_subscribe_datarefs_sends_rref_requests(mock_parent, main_thread_nav):
    sent = []
    main_thread_nav.sock.sendto = MagicMock(
        side_effect=lambda buf, addr: sent.append((buf, addr)))
    main_thread_nav.subscribe_datarefs(10)
    # The two nav datarefs, plus the sim elevation for TALT, which the config
    # maps LAT but not TALT (TALTSRC1, AER-6458), plus X-Plane's servos and
    # flight director, kept off while ours flies (XPAPOFF1): X-Plane is not
    # the autopilot source in this config; and X-Plane's GPS failure, for
    # the fix quality (VNAV4).
    assert len(sent) == 6
    for buf, addr in sent:
        assert buf[:4] == b"RREF"
        assert addr == ("10.0.0.99", 49002)   # sent to udp_out (X-Plane receiver)
        # "<4sxii400s": "RREF" + pad byte + freq + index + 400-byte dref field.
        # X-Plane silently drops RREF requests whose dref field isn't 400 bytes,
        # so the packet must be exactly 4 + 1 + 4 + 4 + 400 = 413 bytes.
        assert len(buf) == 413
        freq, index = struct.unpack_from("<II", buf, 5)
        assert freq == 10 and index >= RREF_BASE
        dref = buf[13:].rstrip(b"\x00")
        assert (dref.startswith(b"sim/cockpit/radios/nav1_")
                or dref == TALT_DATAREF[0].encode()
                or dref.decode() in dict(apoff.DATAREFS).values()
                or dref.decode() == fixq.GPS_FAIL_DREF)


def test_no_datarefs_config_subscribes_only_talt(main_thread):
    # Nav RREF is opt-in. A config that maps LAT on a data output row gets
    # the sim elevation for TALT and nothing else (TALTSRC1, AER-6458).
    assert list(main_thread.dataref_map.values()) == [("GPS1TALT",) + TALT_DATAREF]


# ---------------------------------------------------------------------------
# Plugin lifecycle
# ---------------------------------------------------------------------------

def test_plugin_lifecycle(mock_parent):
    with patch("socket.socket"):
        plugin_instance = Plugin("xplane", mock_parent.config, MagicMock())
    with patch.object(plugin_instance.thread, "start") as mock_start, \
            patch.object(plugin_instance.thread, "stop") as mock_stop, \
            patch.object(plugin_instance.thread, "is_alive", return_value=False):
        plugin_instance.run()
        mock_start.assert_called_once()
        plugin_instance.stop()
        mock_stop.assert_called_once()


def test_plugin_takes_the_position_slot_its_map_writes(mock_parent, database):
    from fixgw import position
    with patch("socket.socket"):
        p = Plugin("xplane", mock_parent.config, MagicMock())
    with patch.object(p.thread, "start"), patch.object(p.thread, "is_alive", return_value=False):
        p.run()
        assert p.slots == [1]
        assert position.claim_slot(1, "gpsd", object()) == "xplane"
        p.stop()
    assert position.claim_slot(1, "gpsd", object()) is None


def test_plugin_writes_no_slot_another_source_holds(mock_parent, database):
    from fixgw import position
    assert position.claim_slot(1, "gpsd", object()) is None
    with patch("socket.socket"):
        p = Plugin("xplane", mock_parent.config, MagicMock())
    p.log = MagicMock()
    with patch.object(p.thread, "start"):
        p.run()
    assert p.slots == []
    written = {k for row in p.thread.recv_map.values() for k in row if k}
    written |= {e[0] for e in p.thread.dataref_map.values()}
    assert not {k for k in written if k.startswith("GPS1")}, written
    assert {"IAS", "PITCH", "ALT"} <= written
    p.log.error.assert_called_once_with(
        "xplane: no position written: position slot 1 is already gpsd's; give this "
        "plugin another position_slot (1 to 3)")


# ---------------------------------------------------------------------------
# One key, one writer: refuse to start beside the demo source
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_server(monkeypatch):
    mod = types.ModuleType("fixgw.server")
    mod.plugins = {}
    monkeypatch.setitem(sys.modules, "fixgw.server", mod)
    return mod


def test_plugin_refuses_to_start_beside_demo(mock_parent, fake_server):
    demo = type("Plugin", (), {"__module__": "fixgw.plugins.demo"})()
    cfg = dict(mock_parent.config,
               datarefs={"COURSE": "sim/cockpit/radios/nav1_obs_degm"})
    with patch("socket.socket"):
        p = Plugin("xplane", cfg, MagicMock())
    fake_server.plugins.update({"demo": demo, "xplane": p})
    with patch.object(p.thread, "start") as mock_start:
        with pytest.raises(plugin_base.PluginFail,
                           match="xplane: not starting: demo also loaded"):
            p.start()
        mock_start.assert_not_called()
    assert not p.is_running()
    assert p.thread.sock_closed             # the udp_in port is released
    p.shutdown()                            # server stops every plugin at exit
    p.thread.sock.sendto.assert_not_called()  # no RREF cancel on a closed socket


def test_plugin_starts_beside_unrelated_plugins(mock_parent, fake_server):
    other = type("Plugin", (), {"__module__": "fixgw.plugins.netfix"})()
    with patch("socket.socket"):
        p = Plugin("xplane", mock_parent.config, MagicMock())
    fake_server.plugins.update({"netfix": other, "xplane": p})
    with patch.object(p.thread, "start") as mock_start:
        p.start()
        mock_start.assert_called_once()
    # start() went through; the worker never runs here, so is_running(),
    # which is the worker's liveness (BUS1, AER-6931), is False.
    assert p.running
