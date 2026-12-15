import datetime
import json
import os
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from fixgw import plugin as plugin_base
from fixgw.plugins import data_recorder
from fixgw.plugins.data_recorder import frames, segments


def _parent(config=None, values=None):
    parent = MagicMock()
    parent.config = {
        "CONFIGPATH": "",
        "filepath": "{CONFIG}",
        "frequency": 1000,
        "key_prefixes": ["ENG", "FUEL"],
    }
    if config:
        parent.config.update(config)
    parent.log = MagicMock()
    parent.db_callback_add = MagicMock()
    parent.db_read = MagicMock(side_effect=lambda key: values[key])
    return parent


def _value(value, annunciate=False, old=False, bad=False, fail=False, secfail=False):
    # The order database items read in
    return (value, annunciate, old, bad, fail, secfail)


def _make_thread(parent, keys):
    with patch.object(data_recorder.database, "listkeys", return_value=keys):
        return data_recorder.MainThread(parent)


def test_init_registers_callbacks_for_matching_prefixes_only():
    parent = _parent()

    _make_thread(parent, ["ENG1", "FUELQTY", "ALT", "ENGINE2"])

    assert [call.args[0] for call in parent.db_callback_add.call_args_list] == [
        "ENG1",
        "FUELQTY",
        "ENGINE2",
    ]
    assert all(
        call.args[1].__self__ is parent.db_callback_add.call_args_list[0].args[1].__self__
        for call in parent.db_callback_add.call_args_list
    )


def test_init_registers_all_callbacks_when_key_prefixes_is_all():
    parent = _parent({"key_prefixes": "all"})

    _make_thread(parent, ["ENG1", "ALT"])

    assert [call.args[0] for call in parent.db_callback_add.call_args_list] == [
        "ENG1",
        "ALT",
    ]


def test_non_all_string_prefix_registers_no_callbacks():
    parent = _parent({"key_prefixes": "ENG"})

    _make_thread(parent, ["ENG1", "ALT"])

    parent.db_callback_add.assert_not_called()


def test_persist_stores_only_tuple_database_values():
    parent = _parent()
    thread = _make_thread(parent, [])

    thread.persist("ENG1", _value(123.4, old=True, bad=False, fail=True, secfail=False))
    thread.persist("ENG1.Aux", 22.0)

    assert thread.data == {"ENG1": [123.4, 0, 1, 0, 1, 0]}


def test_get_all_data_snapshots_matching_keys_without_callbacks():
    parent = _parent(values={"ENG1": _value(10.0), "FUELQTY": _value(25.5)})
    thread = _make_thread(parent, ["ENG1", "FUELQTY", "ALT"])

    with patch.object(data_recorder.database, "listkeys", return_value=["ENG1", "FUELQTY", "ALT"]):
        thread.get_all_data(callbacks=False)

    assert thread.data == {
        "ENG1": [10.0, 0, 0, 0, 0, 0],
        "FUELQTY": [25.5, 0, 0, 0, 0, 0],
    }
    assert parent.db_read.call_count == 2


def test_get_all_data_snapshots_all_keys_without_callbacks():
    parent = _parent(
        {"key_prefixes": "all"},
        values={"ENG1": _value(10.0), "ALT": _value(2500.0, bad=True)},
    )
    thread = _make_thread(parent, ["ENG1", "ALT"])

    with patch.object(data_recorder.database, "listkeys", return_value=["ENG1", "ALT"]):
        thread.get_all_data(callbacks=False)

    assert thread.data == {
        "ENG1": [10.0, 0, 0, 0, 0, 0],
        "ALT": [2500.0, 0, 0, 1, 0, 0],
    }


def test_stop_sets_getout_flag():
    thread = _make_thread(_parent(), [])

    thread.stop()

    assert thread.getout is True


def test_plugin_lifecycle_starts_and_stops_thread():
    with patch.object(data_recorder, "MainThread") as thread_cls:
        thread = thread_cls.return_value
        thread.is_alive.return_value = False
        thread.store = None
        thread.frames = None
        plugin = data_recorder.Plugin("data_recorder", {}, None)

        plugin.run()
        plugin.stop()

    thread.open_store.assert_called_once()
    thread.start.assert_called_once()
    thread.stop.assert_called_once()
    thread.join.assert_not_called()
    assert plugin.get_status() == OrderedDict()


def test_plugin_stop_raises_when_thread_will_not_stop():
    with patch.object(data_recorder, "MainThread") as thread_cls:
        thread = thread_cls.return_value
        thread.is_alive.return_value = True
        plugin = data_recorder.Plugin("data_recorder", {}, None)

        with pytest.raises(plugin_base.PluginFail):
            plugin.stop()

    thread.stop.assert_called_once()
    thread.join.assert_called_once_with(1.0)


# The recorder on disk, run against a fake clock: sleep() advances both the
# monotonic and the wall clock, so a test can cross an hour or a flush
# interval without waiting for one.


class Clock:
    def __init__(self, wall):
        self.mono = 1000.0
        self.wall = wall
        self.on_sleep = None
        self.sleeps = 0
        self.time = SimpleNamespace(monotonic=self.monotonic, sleep=self.sleep)
        self.datetime = SimpleNamespace(datetime=SimpleNamespace(now=self.now))

    def monotonic(self):
        return self.mono

    def now(self):
        return self.wall

    def sleep(self, duration):
        self.mono += duration
        self.wall += datetime.timedelta(seconds=duration)
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep(self.sleeps)


KEYS = [f"KEY{n:02d}" for n in range(20)]


def _recorder(tmp_path, clock, values, **config):
    cfg = {
        "CONFIGPATH": str(tmp_path),
        "filepath": "{CONFIG}/fdr",
        "frequency": 1000,
        "key_prefixes": "all",
        "flush_seconds": 0,
    }
    cfg.update(config)
    parent = _parent(cfg, values=values)
    with patch.object(data_recorder.database, "listkeys", return_value=list(values)), patch.object(
        data_recorder, "time", clock.time
    ):
        return data_recorder.MainThread(parent)


def _run(thread, clock, values, ticks, each=None):
    def on_sleep(n):
        if each:
            each(n)
        if n >= ticks:
            thread.getout = True

    clock.on_sleep = on_sleep
    clock.sleeps = 0
    with patch.object(data_recorder.database, "listkeys", return_value=list(values)), patch.object(
        data_recorder, "time", clock.time
    ), patch.object(data_recorder, "datetime", clock.datetime):
        thread.run()


def _values(n=0):
    return {key: _value(1000.0 * i + n) for i, key in enumerate(KEYS)}


def _disk_bytes(root):
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def _lines(path):
    with open(path) as f:
        return [json.loads(line) for line in f]


def _assert_readable_alone(path):
    lines = _lines(path)
    assert "frequency" in lines[0] and "starttime" in lines[0]
    assert set(lines[1]) == set(KEYS)


def test_each_gateway_start_opens_a_new_segment(tmp_path):
    # Two starts in the same hour: before segments they shared one file
    for minute in (5, 20):
        clock = Clock(datetime.datetime(2026, 12, 10, 14, minute, 0))
        thread = _recorder(tmp_path, clock, _values())
        _run(thread, clock, _values(), ticks=2)

    segs = segments.list_segments(str(tmp_path / "fdr"))
    assert [os.path.basename(s.path) for s in segs] == [
        "2026-12-10.14-05-00.000.json",
        "2026-12-10.14-20-00.000.json",
    ]
    for seg in segs:
        assert seg.path.startswith(str(tmp_path / "fdr" / "2026" / "12" / "10"))
        _assert_readable_alone(seg.path)


def test_segment_names_sort_by_time(tmp_path):
    starts = [
        datetime.datetime(2026, 12, 9, 23, 59, 59),
        datetime.datetime(2026, 12, 10, 9, 0, 0),
        datetime.datetime(2026, 12, 10, 10, 0, 0),
    ]
    for start in starts:
        clock = Clock(start)
        _run(_recorder(tmp_path, clock, _values()), clock, _values(), ticks=1)

    names = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.json"))
    opened = [segments.parse(n).opened for n in names]
    assert opened == starts


def test_rotates_at_the_hour_and_each_segment_starts_with_a_snapshot(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 59, 58))
    thread = _recorder(tmp_path, clock, _values())
    _run(thread, clock, _values(), ticks=4)

    segs = segments.list_segments(str(tmp_path / "fdr"))
    assert [(s.opened.hour, s.index) for s in segs] == [(14, 0), (15, 1)]
    for seg in segs:
        _assert_readable_alone(seg.path)


def test_rotates_past_segment_bytes(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values, segment_bytes=3000)

    def change_every_key(n):
        for key, value in _values(n).items():
            thread.persist(key, value)

    _run(thread, clock, values, ticks=30, each=change_every_key)

    segs = segments.list_segments(str(tmp_path / "fdr"))
    assert len(segs) > 3
    assert [s.index for s in segs] == list(range(len(segs)))
    for seg in segs:
        _assert_readable_alone(seg.path)


def test_disk_cap_holds_under_a_flood(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    cap = 30_000
    thread = _recorder(tmp_path, clock, values, max_bytes=cap)
    root = tmp_path / "fdr"
    seen = []

    def flood(n):
        for key, value in _values(n).items():
            thread.persist(key, value)
        # Every flush has run by now (flush_seconds 0)
        used = _disk_bytes(root)
        assert used <= cap
        assert used == thread.store.used
        assert os.path.exists(thread.store.open.path)
        seen.append(thread.store.open.index)

    _run(thread, clock, values, ticks=400, each=flood)

    assert thread.store.pruned > 10
    assert thread.store.dropped == 0
    left = segments.list_segments(str(root))
    # Oldest first: what is left is the newest run of segments, unbroken
    assert [s.index for s in left] == list(range(seen[-1] - len(left) + 1, seen[-1] + 1))
    for seg in left:
        _assert_readable_alone(seg.path)


def test_free_space_floor_prunes_oldest_first(tmp_path):
    root = tmp_path / "fdr"
    disk = 1_000_000

    def free_bytes(store):
        return disk - _disk_bytes(root), disk

    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values, min_free="99%", segment_bytes=2500)

    def flood(n):
        for key, value in _values(n).items():
            thread.persist(key, value)
        assert disk - _disk_bytes(root) >= 990_000

    with patch.object(data_recorder.SegmentStore, "free_bytes", free_bytes):
        _run(thread, clock, values, ticks=200, each=flood)

    assert thread.store.pruned > 0
    assert thread.store.dropped == 0


def test_open_segment_survives_pruning_and_an_oversize_write_is_dropped(tmp_path):
    root = tmp_path / "fdr"
    # An earlier boot's segments are the first to go
    clock = Clock(datetime.datetime(2026, 12, 10, 9, 0, 0))
    before = _recorder(tmp_path, clock, _values(), segment_bytes=1000)

    def change(n):
        for key, value in _values(n).items():
            before.persist(key, value)

    _run(before, clock, _values(), ticks=6, each=change)
    earlier = [s.path for s in segments.list_segments(str(root))]
    assert len(earlier) > 1

    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values, max_bytes=8000)
    events = []

    def flood(n):
        open_path = thread.store.open.path
        assert os.path.exists(open_path)
        if n == 3:
            # One interval larger than the whole cap
            for i in range(400):
                thread.persist(f"FLOOD{i:03d}", _value(float(i)))
        else:
            # Small intervals, so the open segment stays under its size limit
            thread.persist("KEY00", _value(float(n)))
        events.append((n, thread.store.paused, open_path))

    _run(thread, clock, values, ticks=8, each=flood)

    assert not any(os.path.exists(p) for p in earlier)
    assert thread.store.dropped == 1
    assert [n for n, paused, _ in events if paused] == [4]
    assert len({p for _, _, p in events}) == 1  # never rotated away from
    lines = _lines(thread.store.open.path if thread.store.open else events[-1][2])
    assert not any("FLOOD000" in line for line in lines)
    # The interval after the drop carries every key again
    assert sum(1 for line in lines if set(KEYS) <= set(line)) == 2
    assert _disk_bytes(root) <= 8000


def test_flush_interval_bounds_what_a_power_cut_loses(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values, flush_seconds=5)
    on_disk = []

    def count(n):
        [path] = list((tmp_path / "fdr").rglob("*.json"))
        on_disk.append(max(0, len(path.read_text().splitlines()) - 1))  # less the header

    _run(thread, clock, values, ticks=23, each=count)

    # Intervals are written every 5 s, never one more than 5 behind
    for n, written in enumerate(on_disk, start=1):
        assert n - written <= 5
    assert on_disk[:4] == [0, 0, 0, 0]
    assert max(on_disk) < 23


def test_config_without_a_cap_still_gets_the_default(tmp_path):
    parent = _parent({"CONFIGPATH": str(tmp_path), "filepath": "{CONFIG}/fdr", "key_prefixes": []})
    with patch.object(data_recorder.database, "listkeys", return_value=[]):
        thread = data_recorder.MainThread(parent)
    thread.open_store()
    assert thread.store.max_bytes == data_recorder.DEFAULTS["max_bytes"]
    assert thread.store.segment_bytes == data_recorder.DEFAULTS["segment_bytes"]


@pytest.mark.parametrize("bad", [{"max_bytes": 0}, {"max_bytes": -1}, {"flush_seconds": 3600}])
def test_bad_cap_config_refuses_to_record(tmp_path, bad):
    cfg = {"CONFIGPATH": str(tmp_path), "filepath": "{CONFIG}/fdr", "key_prefixes": []}
    cfg.update(bad)
    with patch.object(data_recorder.database, "listkeys", return_value=[]):
        thread = data_recorder.MainThread(_parent(cfg))
    with pytest.raises(ValueError):
        thread.open_store()
    assert not (tmp_path / "fdr").exists()


def test_unwritable_directory_logs_once_and_does_not_crash(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values)
    thread.open_store()
    with patch.object(data_recorder.SegmentStore, "start_segment", side_effect=OSError("read-only")):
        _run(thread, clock, values, ticks=5)

    messages = [c.args[0] for c in thread.log.exception.call_args_list]
    assert len(messages) == 1 and messages[0].startswith("Unable to open a recording")
    assert thread.store.dropped >= 5


def test_frame_capture_off_installs_no_sink_and_writes_no_frame_file(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values)
    assert thread.frames is None
    _run(thread, clock, values, ticks=3)
    assert list(tmp_path.rglob("*.can")) == []


def test_frame_capture_on_writes_beside_its_segment_and_is_pruned_with_it(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    thread = _recorder(tmp_path, clock, values, can_frames=True, max_bytes=12_000)

    def frames_each_tick(n):
        for i in range(10):
            thread.frames.offer(
                "can0",
                SimpleNamespace(
                    timestamp=1765375200.0 + n + i / 100,
                    arbitration_id=0x183,
                    is_extended_id=False,
                    is_remote_frame=False,
                    data=bytearray(b"\xff\x00\x00\xe8\x03"),
                ),
            )

    _run(thread, clock, values, ticks=120, each=frames_each_tick)

    segs = segments.list_segments(str(tmp_path / "fdr"))
    for seg in segs:
        assert os.path.exists(seg.frames_path)
    # Every frame file belongs to a segment still on disk
    assert {str(p) for p in tmp_path.rglob("*.can")} == {s.frames_path for s in segs}
    assert thread.store.pruned > 0
    assert _disk_bytes(tmp_path / "fdr") <= 12_000
    with open(segs[-1].frames_path) as f:
        first = f.readline()
    assert first.endswith(" can0 183#FF0000E803\n")


def test_frame_queue_is_bounded_drops_oldest_and_counts():
    q = frames.FrameQueue(3)
    for n in range(5):
        q.offer(
            "can0",
            SimpleNamespace(
                timestamp=float(n), arbitration_id=n, is_extended_id=False,
                is_remote_frame=False, data=b"",
            ),
        )
    assert q.dropped == 2
    assert [f[2] for f in q.drain()] == [2, 3, 4]
    assert q.drain() == []


def test_format_frame_is_candump_log():
    assert frames.format_frame((1.5, "can0", 0x1ABCDEF, True, False, b"\x01\x02")) == (
        "(1.500000) can0 01ABCDEF#0102\n"
    )
    assert frames.format_frame((2.0, "vcan0", 0x7E0, False, True, b"")) == "(2.000000) vcan0 7E0#R\n"


def test_status_reports_the_store(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 10, 14, 0, 0))
    values = _values()
    with patch.object(data_recorder.database, "listkeys", return_value=list(values)), patch.object(
        data_recorder.Plugin, "db_callback_add"
    ), patch.object(data_recorder.Plugin, "db_read", side_effect=values.__getitem__):
        pl = data_recorder.Plugin(
            "data_recorder",
            {"CONFIGPATH": str(tmp_path), "filepath": "{CONFIG}/fdr", "frequency": 1000,
             "key_prefixes": "all", "can_frames": True},
            None,
        )
    pl.db_read = values.__getitem__
    pl.thread.open_store()
    _run(pl.thread, clock, values, ticks=2)
    status = pl.get_status()
    assert status["Cap Bytes"] == data_recorder.DEFAULTS["max_bytes"]
    assert status["Recorded Bytes"] == _disk_bytes(tmp_path / "fdr")
    assert status["Dropped Frames"] == 0
