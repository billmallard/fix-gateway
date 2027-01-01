"""
Unit tests for the Stratux GDL90 FIX-Gateway plugin.

Covers:
  1. gdl90.decode_datagram — framing, byte-stuffing, CRC validation
  2. Stratux MainThread — AHRS (0x4C) and ownship (0x0A) message dispatch

Traffic (0x14) and the TFC block are covered in test_traffic.py.

The socket is never opened; we call the parse logic directly.
"""
import io
import struct
import unittest
from unittest.mock import MagicMock

import pytest

import fixgw.database as database
import fixgw.plugin as plugin_base
from fixgw import airdata
import fixgw.plugins.stratux as stratux
from fixgw.plugins.stratux import gdl90 as gdl90mod
from fixgw.plugins.stratux import MainThread, Plugin

DB_CONFIG = """
variables:
  e: 1
  c: 1
  a: 1
  b: 1
  r: 1
  t: 1

entries:
- key: PITCH
  description: Pitch
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 2000
- key: ROLL
  description: Roll
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 2000
- key: HEAD
  description: Heading
  type: float
  min: 0.0
  max: 360.0
  units: deg
  initial: 0.0
  tol: 2000
- key: ALAT
  description: Lateral Acceleration
  type: float
  min: -5.0
  max: 5.0
  units: g
  initial: 0.0
  tol: 2000
- key: ALT
  description: Altitude
  type: float
  min: -1500.0
  max: 60000.0
  units: ft
  initial: 0.0
  tol: 2000
- key: BARO
  description: Altimeter Setting
  type: float
  min: 0.0
  max: 35.0
  units: inHg
  initial: 29.92
- key: VS
  description: Vertical Speed
  type: int
  min: -6000
  max: 6000
  units: fpm
  initial: 0
  tol: 2000
- key: IAS
  description: Indicated Airspeed
  type: int
  min: 0
  max: 9999
  units: knots
  initial: 0
  tol: 2000
- key: GS
  description: Ground Speed
  type: float
  min: 0.0
  max: 2000.0
  units: knots
  initial: 0.0
  tol: 2000
- key: ZZLOADER
  description: DB load sentinel
  type: str
  initial: "Loaded"
"""


PALT_ENTRY = """- key: PALT
  description: Pressure Altitude
  type: float
  min: -1500.0
  max: 60000.0
  units: ft
  initial: 0.0
  tol: 2000
"""


# ── GDL90 framing helpers ────────────────────────────────────────────────────

def _stuff(payload: bytes) -> bytes:
    """Apply GDL90 byte stuffing: 0x7E → 0x7D 0x5E, 0x7D → 0x7D 0x5D."""
    out = bytearray()
    for b in payload:
        if b == 0x7E:
            out += b"\x7D\x5E"
        elif b == 0x7D:
            out += b"\x7D\x5D"
        else:
            out.append(b)
    return bytes(out)


def _frame(payload: bytes) -> bytes:
    """Wrap payload in GDL90 framing (start 0x7E, CRC LSB first, end 0x7E).

    The FCS is stuffed along with the data (G§2.2.1).  This helper used to
    append it raw, which the old decoder tolerated because it read the last
    two bytes without unstuffing: the stuffing tests below have FCS values
    0x7E01 and 0x7D02, so they only passed with both halves wrong.
    """
    crc = gdl90mod.calc_crc(payload)
    return b"\x7E" + _stuff(payload + struct.pack("<H", crc)) + b"\x7E"


def _build_ahrs(roll_10=0, pitch_10=0, heading_10=0, slipskid_10=0,
                yawrate_10=0, g_10=10, ias_10=0, alt_offset=0, vs=0) -> bytes:
    """Build a framed GDL90 AHRS message (type 0x4C)."""
    payload = struct.pack(">B3xhhhhhhhhh",
                          0x4C,                # msg type
                          roll_10,             # [4:6]
                          pitch_10,            # [6:8]
                          heading_10,          # [8:10]
                          slipskid_10,         # [10:12]
                          yawrate_10,          # [12:14]
                          g_10,                # [14:16]
                          ias_10,              # [16:18]
                          alt_offset,          # [18:20] — stored as (alt + 5000.5) rounded
                          vs)                  # [20:22]
    return _frame(payload)


def _build_ownship(alt=0, speed_raw=0) -> bytes:
    """Build a framed GDL90 ownship message (type 0x0A).

    speed_raw: 12-bit ground speed value; packed as two bytes where
               gnd_speed = (tmp[0] << 4) | (tmp[1] >> 4)
    """
    # Bytes 14-15 encode the 12-bit speed: first 8 bits in byte14, next 4 in high nibble of byte15
    byte14 = (speed_raw >> 4) & 0xFF
    byte15 = (speed_raw & 0x0F) << 4
    # Pad to 22 bytes total (enough to cover msg[11:16])
    payload = bytearray(22)
    payload[0] = 0x0A
    struct.pack_into(">h", payload, 11, alt)
    payload[14] = byte14
    payload[15] = byte15
    return _frame(bytes(payload))


def _decode1(framed: bytes) -> bytes:
    """The single message in a one-frame datagram, or b"" if it was discarded."""
    msgs = gdl90mod.decode_datagram(framed)
    return msgs[0] if msgs else b""


# ── Thread factory ───────────────────────────────────────────────────────────

def _make_thread():
    parent = MagicMock()
    parent.config = {}
    parent.log = MagicMock()
    # Patch socket so __init__ doesn't bind a real port
    import socket
    parent_socket = MagicMock(spec=socket.socket)
    thread = MainThread.__new__(MainThread)
    thread.getout = False
    thread.parent = parent
    thread.log = parent.log
    thread.s = parent_socket
    thread.traffic = None
    thread.ownship = None
    parent.db_write = lambda key, val: database.write(key, val)
    parent.db_read = database.read
    parent.db_get_item = database.get_raw_item
    return thread


def _db(key):
    return database.read(key)[0]


def _at_baro(palt, baro=29.92):
    """ALT for a Stratux pressure altitude, read at BARO (schema initial
    29.92, 1.2 ft off 29.92126)."""
    return palt - airdata.baro_offset_ft(baro)


# ── GDL90 codec tests ────────────────────────────────────────────────────────

class TestGdl90Codec(unittest.TestCase):
    def test_round_trip_simple(self):
        payload = bytes([0x00, 0x81, 0x41, 0xDB])
        framed = _frame(payload)
        decoded = _decode1(framed)
        self.assertEqual(decoded, payload)

    def test_crc_mismatch_returns_empty(self):
        """FIXGW-STRATUX-001 | Crc mismatch returns empty."""
        payload = bytes([0x4C, 0x00, 0x00, 0x00])
        framed = bytearray(_frame(payload))
        # Corrupt one CRC byte
        framed[-2] ^= 0xFF
        self.assertEqual(_decode1(bytes(framed)), b"")

    def test_byte_stuffing_0x7E(self):
        payload = bytes([0x7E, 0x01])
        framed = _frame(payload)
        decoded = _decode1(framed)
        self.assertEqual(decoded, payload)

    def test_byte_stuffing_0x7D(self):
        payload = bytes([0x7D, 0x02])
        framed = _frame(payload)
        decoded = _decode1(framed)
        self.assertEqual(decoded, payload)

    def test_known_crc_value(self):
        # CRC of single byte 0x00 is deterministic
        crc = gdl90mod.calc_crc(b"\x00")
        self.assertIsInstance(crc, int)
        self.assertGreaterEqual(crc, 0)
        self.assertLessEqual(crc, 0xFFFF)


# ── AHRS (0x4C) dispatch tests ───────────────────────────────────────────────

class TestStratuxAhrs(unittest.TestCase):
    def setUp(self):
        database.init(io.StringIO(DB_CONFIG))
        self.thread = _make_thread()

    def _dispatch(self, raw_framed: bytes):
        msg = _decode1(raw_framed)
        self.assertGreater(len(msg), 0, "GDL90 decode failed — check test helper")
        self.thread.dispatch(msg)

    def test_pitch(self):
        """FIXGW-STRATUX-004 | Pitch."""
        self._dispatch(_build_ahrs(pitch_10=150))
        self.assertAlmostEqual(_db("PITCH"), 15.0, places=3)

    def test_roll_negative(self):
        """FIXGW-STRATUX-004 | Roll negative."""
        self._dispatch(_build_ahrs(roll_10=-300))
        self.assertAlmostEqual(_db("ROLL"), -30.0, places=3)

    def test_heading(self):
        """FIXGW-STRATUX-004 | Heading."""
        self._dispatch(_build_ahrs(heading_10=900))
        self.assertAlmostEqual(_db("HEAD"), 90.0, places=3)

    def test_vertical_speed(self):
        """FIXGW-STRATUX-004 | Vertical speed."""
        self._dispatch(_build_ahrs(vs=500))
        self.assertEqual(_db("VS"), 500)

    def test_alat_zero_slipskid(self):
        # No slip → ALAT = -sin(0) = 0
        """FIXGW-STRATUX-004 | Alat zero slipskid."""
        self._dispatch(_build_ahrs(slipskid_10=0))
        self.assertAlmostEqual(_db("ALAT"), 0.0, places=5)

    def test_alat_sign(self):
        # slipskid = 30° → ALAT = -sin(30°) = -0.5
        """FIXGW-STRATUX-004 | Alat sign."""
        self._dispatch(_build_ahrs(slipskid_10=300))
        self.assertAlmostEqual(_db("ALAT"), -0.5, places=3)

    # Stratux sends 0x7FFF in a signed field and 0xFFFF in the altitude
    # field when the value is invalid: every attitude field without a GPS
    # fix, altitude and VS without a baro reading in the last 15 s
    # (makeAHRSGDL90Report, stratux main/gps.go).  An invalid field is not
    # written, so the key ages old instead of reading roll 3276.7.
    def test_invalid_fields_are_not_written(self):
        """FIXGW-STRATUX-002 | Invalid fields are not written."""
        self._dispatch(_build_ahrs(roll_10=-300, pitch_10=50, heading_10=900,
                                   slipskid_10=300, alt_offset=6500, vs=500))
        self._dispatch(_frame(struct.pack(">B3x9H", 0x4C, *([0x7FFF] * 7), 0xFFFF, 0x7FFF)))
        self.assertAlmostEqual(_db("ROLL"), -30.0, places=3)
        self.assertAlmostEqual(_db("PITCH"), 5.0, places=3)
        self.assertAlmostEqual(_db("HEAD"), 90.0, places=3)
        self.assertAlmostEqual(_db("ALAT"), -0.5, places=3)
        self.assertAlmostEqual(_db("ALT"), _at_baro(1500), places=6)
        self.assertEqual(_db("VS"), 500)

    def test_one_invalid_field_leaves_the_others(self):
        """FIXGW-STRATUX-002 | One invalid field leaves the others."""
        self._dispatch(_build_ahrs(roll_10=-300, vs=500))
        self._dispatch(_build_ahrs(roll_10=0x7FFF, pitch_10=-20, vs=-200))
        self.assertAlmostEqual(_db("ROLL"), -30.0, places=3)
        self.assertAlmostEqual(_db("PITCH"), -2.0, places=3)
        self.assertEqual(_db("VS"), -200)

    def test_altitude_is_unsigned_above_27767_ft(self):
        # The field is uint16 pressure altitude + 5000; FL300 is 35000.
        """FIXGW-STRATUX-004 | Altitude is unsigned above 27767 ft."""
        self._dispatch(_frame(struct.pack(">B3x7hHh", 0x4C, 0, 0, 0, 0, 0, 10, 0x7FFF, 35000, 0)))
        self.assertAlmostEqual(_db("ALT"), _at_baro(30000), places=6)

    def test_altitude_offset_is_5000_ft(self):
        # Stratux packs uint16(alt + 5000.5), a truncation: 1500 ft is 6500.
        """FIXGW-STRATUX-004 | Altitude offset is 5000 ft."""
        self._dispatch(_build_ahrs(alt_offset=6500))
        self.assertAlmostEqual(_db("ALT"), _at_baro(1500), places=6)

    # The field is pressure altitude, at 29.92; ALT is what the tape shows,
    # at BARO (ALTDATUM1, fix-gateway#875).  At 29.42 a pressure altitude
    # read as ALT is about 470 ft high.
    def test_alt_follows_baro(self):
        """FIXGW-STRATUX-005 | Alt follows baro."""
        for baro in (28.50, 29.42, 29.92126, 30.12, 31.00):
            database.write("BARO", baro)
            self._dispatch(_build_ahrs(alt_offset=6500))
            value, _ann, old, bad, fail, _sec = database.read("ALT")
            self.assertAlmostEqual(value, _at_baro(1500, baro), places=6)
            self.assertEqual((old, bad, fail), (False, False, False))
        database.write("BARO", 29.42)
        self._dispatch(_build_ahrs(alt_offset=6500))
        self.assertTrue(1000 < _db("ALT") < 1050)

    def test_alt_round_trips_through_compute_palt(self):
        """FIXGW-STRATUX-005 | Alt round trips through compute palt."""
        from fixgw.plugins import compute

        class Parent:
            db_get_item = staticmethod(database.get_raw_item)
            db_read = staticmethod(database.read)

        database.init(io.StringIO(DB_CONFIG.replace("- key: ZZLOADER", PALT_ENTRY + "- key: ZZLOADER")))
        database.write("BARO", 30.12)
        self._dispatch(_build_ahrs(alt_offset=9500))
        func = compute.altPressure(["BARO", "ALT"], "PALT", False)
        func("BARO", database.read("BARO"), Parent())
        func("ALT", database.read("ALT"), Parent())
        self.assertAlmostEqual(_db("PALT"), 4500, places=6)

    def test_unusable_baro_flags_alt_bad(self):
        """FIXGW-STRATUX-005 | Unusable baro flags alt bad."""
        for baro in ((29.92, False, True, False), (29.92, False, False, True)):
            database.write("BARO", baro)
            self._dispatch(_build_ahrs(alt_offset=6500))
            self.assertEqual(database.read("ALT")[2:5], (False, True, False))
        for setting in (0.0, 24.0, 34.0):
            database.write("BARO", (setting, False, False, False))
            self._dispatch(_build_ahrs(alt_offset=6500))
            self.assertEqual(database.read("ALT")[0], 1500)
            self.assertEqual(database.read("ALT")[2:5], (False, True, False))
        database.write("BARO", (30.12, False, False, False))
        self._dispatch(_build_ahrs(alt_offset=6500))
        self.assertEqual(database.read("ALT")[2:5], (False, False, False))

    def test_alt_keeps_its_annunciate_bit(self):
        # An ALT alert set by another plugin must not flicker off with each
        # AHRS message.
        """FIXGW-STRATUX-005 | Alt keeps its annunciate bit."""
        database.get_raw_item("ALT").annunciate = True
        for _ in range(3):
            self._dispatch(_build_ahrs(alt_offset=6500))
            self.assertTrue(database.read("ALT")[1])

    def test_no_baro_key_flags_alt_bad(self):
        """FIXGW-STRATUX-005 | No baro key flags alt bad."""
        database.init(io.StringIO(DB_CONFIG.replace("- key: BARO", "- key: XBARO")))
        self._dispatch(_build_ahrs(alt_offset=6500))
        self.assertEqual(database.read("ALT")[0], 1500)
        self.assertTrue(database.read("ALT")[3])

    def test_short_message_writes_nothing(self):
        """FIXGW-STRATUX-001 | Short message writes nothing."""
        self._dispatch(_build_ahrs(roll_10=-300))
        self.thread.dispatch(bytes([0x4C, 0x45, 0x01, 0x01, 0x00, 0x00]))
        self.assertAlmostEqual(_db("ROLL"), -30.0, places=3)


# ── Ownship (0x0A) dispatch tests ────────────────────────────────────────────

class TestStratuxOwnship(unittest.TestCase):
    def setUp(self):
        database.init(io.StringIO(DB_CONFIG))
        self.thread = _make_thread()

    def _dispatch(self, raw_framed: bytes):
        msg = _decode1(raw_framed)
        self.assertGreater(len(msg), 0)
        self.thread.dispatch(msg)

    def test_ownship_writes_no_gs(self):
        # GS is the position select's, from one position source's slot
        # (SRC5a); the report's ground speed is STXGS (ownship.py).
        self._dispatch(_build_ownship(speed_raw=120))
        self.assertFalse(database.get_raw_item("GS").written)

    def test_groundspeed_does_not_write_ias(self):
        # Ownship horizontal velocity is ground speed. It must never land on
        # the airspeed tape.
        database.write("IAS", 87)
        self._dispatch(_build_ownship(speed_raw=120))
        self.assertEqual(_db("IAS"), 87)


class FakeSocket:
    def __init__(self, packets=None):
        self.packets = list(packets or [])
        self.bound = None

    def bind(self, address):
        self.bound = address

    def settimeout(self, timeout):
        self.timeout = timeout

    def close(self):
        self.closed = True

    def recvfrom(self, _size):
        packet = self.packets.pop(0)
        if isinstance(packet, tuple):
            return packet
        return packet, ("127.0.0.1", 12345)


def test_main_thread_initializes_socket_and_stop(monkeypatch, capsys):
    fake_socket = FakeSocket()
    parent = MagicMock()
    parent.config = {"traffic": False}
    parent.log = MagicMock()
    monkeypatch.setattr(stratux.socket, "socket", lambda *_args: fake_socket)

    thread = MainThread(parent)
    thread.stop()

    assert "running stratux plugin" in capsys.readouterr().out
    assert fake_socket.bound == ("", 4000)
    assert thread.getout is True


def test_run_decodes_ahrs_ownship_and_skips_invalid_frames(monkeypatch):
    """FIXGW-STRATUX-001 | Run decodes ahrs ownship and skips invalid frames."""
    database.init(io.StringIO(DB_CONFIG))
    fake_socket = FakeSocket(
        [
            b"not a frame",
            _build_ahrs(roll_10=100, pitch_10=-50, heading_10=1234, slipskid_10=100, alt_offset=6000, vs=-123),
            _build_ownship(speed_raw=321),
        ]
    )
    parent = MagicMock()
    parent.log = MagicMock()
    parent.config = {}
    parent.db_write = lambda key, value: database.write(key, value)
    parent.db_read = database.read
    # This database has no TFC block, so the traffic writer stays off.
    parent.db_get_item = database.get_raw_item
    monkeypatch.setattr(stratux.socket, "socket", lambda *_args: fake_socket)
    thread = MainThread(parent)
    original_recvfrom = fake_socket.recvfrom

    def stop_after_last_packet(size):
        packet, address = original_recvfrom(size)
        if not fake_socket.packets:
            thread.getout = True
        return packet, address

    fake_socket.recvfrom = stop_after_last_packet
    thread.run()

    assert thread.running is False
    assert _db("ROLL") == 10.0
    assert _db("PITCH") == -5.0
    assert _db("HEAD") == 123.4
    assert _db("ALT") == pytest.approx(_at_baro(1000))
    assert _db("VS") == -123
    assert not database.get_raw_item("GS").written
    assert _db("IAS") == 0
    assert thread.traffic is None
    assert fake_socket.closed is True


STRATUX_ADDR = ("192.168.10.1", 4000)
INTRUDER_ADDR = ("192.168.10.23", 4000)


def _run_packets(monkeypatch, config, packets):
    """Run the real receive loop over packets, then stop."""
    database.init(io.StringIO(DB_CONFIG))
    fake_socket = FakeSocket(packets)
    parent = MagicMock()
    parent.log = MagicMock()
    parent.config = dict(config, traffic=False, ownship=False, status=False)
    parent.status = {}
    parent.db_write = lambda key, value: database.write(key, value)
    parent.db_read = database.read
    parent.db_get_item = database.get_raw_item
    monkeypatch.setattr(stratux.socket, "socket", lambda *_args: fake_socket)
    thread = MainThread(parent)
    original_recvfrom = fake_socket.recvfrom

    def stop_after_last_packet(size):
        result = original_recvfrom(size)
        if not fake_socket.packets:
            thread.getout = True
        return result

    fake_socket.recvfrom = stop_after_last_packet
    thread.run()
    return thread, parent


def test_source_drops_attitude_from_another_sender(monkeypatch):
    # A second GDL90 sender on the receiver's Wi-Fi must not move the
    # attitude display once source names the receiver (AER-5467).
    """FIXGW-STRATUX-003 | Source drops attitude from another sender."""
    thread, parent = _run_packets(
        monkeypatch,
        {"source": "192.168.10.1"},
        [
            (_build_ahrs(roll_10=50, pitch_10=20), STRATUX_ADDR),
            (_build_ahrs(roll_10=-600, pitch_10=-300), INTRUDER_ADDR),
            (_build_ahrs(roll_10=-600, pitch_10=-300), INTRUDER_ADDR),
        ],
    )

    assert _db("ROLL") == 5.0
    assert _db("PITCH") == 2.0
    assert thread.dropped == 2
    assert parent.status["Dropped datagrams"] == 2
    warnings = [c.args[0] for c in parent.log.warning.call_args_list]
    assert warnings == ["dropping GDL90 from 192.168.10.23: source is 192.168.10.1"]


def test_source_accepts_the_named_sender(monkeypatch):
    """FIXGW-STRATUX-003 | Source accepts the named sender."""
    thread, _parent = _run_packets(
        monkeypatch,
        {"source": "192.168.10.1"},
        [(_build_ahrs(roll_10=-300), STRATUX_ADDR)],
    )

    assert _db("ROLL") == -30.0
    assert thread.dropped == 0


def test_no_source_accepts_any_sender(monkeypatch):
    # The key is optional: an existing stratux.yaml behaves as before.
    """FIXGW-STRATUX-003 | No source accepts any sender."""
    thread, _parent = _run_packets(
        monkeypatch, {}, [(_build_ahrs(roll_10=-300), INTRUDER_ADDR)]
    )

    assert _db("ROLL") == -30.0
    assert thread.source is None


@pytest.mark.parametrize("value", ["stratux.local", "192.168.10", "fe80::1", 5])
def test_invalid_source_drops_everything(monkeypatch, value):
    # A typo must not turn the filter off.
    """FIXGW-STRATUX-003 | Invalid source drops everything."""
    thread, parent = _run_packets(
        monkeypatch,
        {"source": value},
        [(_build_ahrs(roll_10=-300), STRATUX_ADDR)],
    )

    assert _db("ROLL") == 0.0
    assert thread.dropped == 1
    parent.log.error.assert_called_once()


def test_drop_count_is_logged_periodically(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(stratux.time, "monotonic", lambda: clock[0])
    thread, parent = _run_packets(
        monkeypatch,
        {"source": "192.168.10.1"},
        [(_build_ahrs(), INTRUDER_ADDR)] * 3,
    )
    parent.log.warning.reset_mock()

    thread.report_drops()
    parent.log.warning.assert_not_called()

    clock[0] += stratux.DROP_REPORT_S
    thread.report_drops()
    parent.log.warning.assert_called_once_with(
        "dropped 3 GDL90 datagrams not from 192.168.10.1 (3 in the last 60 s)"
    )

    # Nothing new: no repeat line.
    clock[0] += stratux.DROP_REPORT_S
    thread.report_drops()
    parent.log.warning.assert_called_once()


def test_plugin_lifecycle_status_and_failure(monkeypatch):
    class DummyThread:
        def __init__(self, _parent):
            self.started = False
            self.stopped = False
            self.alive = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def is_alive(self):
            return self.alive

        def join(self, timeout):
            self.joined = timeout

    monkeypatch.setattr(stratux, "MainThread", DummyThread)
    plugin = Plugin("stratux", {}, {})

    plugin.run()
    plugin.stop()

    assert plugin.thread.started is True
    assert plugin.thread.stopped is True
    assert plugin.get_status() == stratux.OrderedDict()

    failing = Plugin("stratux", {}, {})
    failing.thread.alive = True
    with pytest.raises(plugin_base.PluginFail):
        failing.stop()


if __name__ == "__main__":
    unittest.main()
