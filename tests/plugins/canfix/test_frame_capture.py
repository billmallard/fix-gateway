"""Raw CAN-FIX frame capture (WEB4): the canfix receive thread hands every
frame to the recorder, which writes it beside the open segment."""

import threading

import can
import pytest

from fixgw.plugins import data_recorder
from fixgw.plugins.data_recorder import frames, segments
from tests.waiting import wait_until


def _recorder(tmp_path, can_frames):
    pl = data_recorder.Plugin(
        "data_recorder",
        {
            "CONFIGPATH": str(tmp_path),
            "filepath": "{CONFIG}/fdr",
            "frequency": 50,
            "key_prefixes": ["IAS"],
            "flush_seconds": 0,
            "can_frames": can_frames,
        },
        None,
    )
    pl.start()
    return pl


SENT = [
    can.Message(arbitration_id=0x183, data=bytes.fromhex("FF0000E803"), is_extended_id=False),
    can.Message(arbitration_id=0x184, data=bytes.fromhex("FF0000E8030000"), is_extended_id=False),
    # Node specific: the plugin rewrites this one in place after receiving it
    can.Message(arbitration_id=0x700 + 0x23, data=bytes.fromhex("0C830100E803"), is_extended_id=False),
    # Not CAN-FIX at all; still on the bus, so still captured
    can.Message(arbitration_id=0x1ABCDE, data=b"\x01", is_extended_id=True),
]


def _read(path):
    with open(path) as f:
        return f.readlines()


def _frame_files(tmp_path):
    return sorted(tmp_path.rglob("*.can"))


def test_frames_on_are_written_beside_the_segment_as_received(tmp_path, plugin, database):
    rec = _recorder(tmp_path, can_frames=True)
    try:
        for msg in SENT:
            plugin.bus.send(msg)
        wait_until(lambda: plugin.pl.recvcount >= len(SENT))
        wait_until(
            lambda: _frame_files(tmp_path)
            and len(_frame_files(tmp_path)[0].read_text().splitlines()) >= len(SENT)
        )
    finally:
        rec.stop()
    assert frames.sink is None

    [frame_file] = _frame_files(tmp_path)
    [seg] = segments.list_segments(str(tmp_path / "fdr"))
    assert str(frame_file) == seg.frames_path
    got = list(can.CanutilsLogReader(str(frame_file)))
    assert [(m.arbitration_id, bytes(m.data), m.is_extended_id) for m in got] == [
        (m.arbitration_id, bytes(m.data), m.is_extended_id) for m in SENT
    ]
    assert all(m.timestamp > 0 for m in got)
    assert {m.channel for m in got} == {plugin.channel}


def test_frames_off_write_no_frame_file(tmp_path, plugin, database):
    rec = _recorder(tmp_path, can_frames=False)
    try:
        assert frames.sink is None
        for msg in SENT:
            plugin.bus.send(msg)
        wait_until(lambda: plugin.pl.recvcount >= len(SENT))
        # The recorder has run several intervals since
        wait_until(
            lambda: segments.list_segments(str(tmp_path / "fdr"))
            and len(_read(segments.list_segments(str(tmp_path / "fdr"))[0].path)) >= 4
        )
    finally:
        rec.stop()
    assert _frame_files(tmp_path) == []


def test_a_stalled_disk_does_not_stall_the_bus(tmp_path, plugin, database):
    rec = _recorder(tmp_path, can_frames=True)
    release = threading.Event()
    entered = threading.Event()
    real_write = data_recorder.SegmentStore.write

    def stalled_write(store, lines, frame_lines=()):
        entered.set()
        release.wait(10)
        return real_write(store, lines, frame_lines)

    try:
        rec.thread.store.write = stalled_write.__get__(rec.thread.store)
        wait_until(entered.is_set)
        # The recorder thread is stuck in a write; the bus keeps going
        before = plugin.pl.recvcount
        for n in range(200):
            plugin.bus.send(
                can.Message(arbitration_id=0x183, data=bytes([0xFF, 0, 0, n, 3]), is_extended_id=False)
            )
        wait_until(lambda: plugin.pl.recvcount >= before + 200, timeout=5)
        wait_until(lambda: database.read("IAS")[0] == pytest.approx((199 + 3 * 256) / 10))
        assert not release.is_set()
    finally:
        release.set()
        rec.stop()
    lines = _frame_files(tmp_path)[0].read_text().splitlines()
    assert len(lines) == 200
