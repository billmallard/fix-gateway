import datetime
import os

from fixgw.plugins.data_recorder import segments

DT = datetime.datetime


def _touch(root, *names):
    paths = []
    for name in names:
        seg = segments.parse(name)
        path = os.path.join(
            root, seg.opened.strftime("%Y"), seg.opened.strftime("%m"), seg.opened.strftime("%d"), name
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        paths.append(path)
    return paths


def test_segment_path_round_trips_through_parse(tmp_path):
    opened = DT(2026, 12, 10, 14, 3, 22)
    path = segments.segment_path(str(tmp_path), opened, 7)
    assert path == str(tmp_path / "2026" / "12" / "10" / "2026-12-10.14-03-22.007.json")
    seg = segments.parse(path)
    assert (seg.opened, seg.index, seg.dup) == (opened, 7, 0)
    assert seg.frames_path == path[: -len(".json")] + ".can"
    assert segments.parse(segments.segment_path(str(tmp_path), opened, 7, 2)).dup == 2


def test_parse_reads_legacy_hourly_files_and_ignores_the_rest():
    seg = segments.parse("/x/2024-02-08.21.json")
    assert (seg.opened, seg.index) == (DT(2024, 2, 8, 21), None)
    for name in ["2024-13-08.21.json", "notes.txt", "2026-12-10.14-03-22.000.can", "2026-12-10.14-03-22.json"]:
        assert segments.parse(name) is None


def test_list_segments_is_oldest_first_across_days_and_formats(tmp_path):
    names = [
        "2026-12-10.00-00-00.001.json",
        "2026-12-09.23-15-00.000.json",
        "2026-12-09.22.json",
        "2026-12-10.00-00-00.001-1.json",
    ]
    _touch(str(tmp_path), *names)
    (tmp_path / "2026" / "12" / "10" / "README").write_text("not a segment")
    got = [os.path.basename(s.path) for s in segments.list_segments(str(tmp_path))]
    assert got == [
        "2026-12-09.22.json",
        "2026-12-09.23-15-00.000.json",
        "2026-12-10.00-00-00.001.json",
        "2026-12-10.00-00-00.001-1.json",
    ]


def test_list_segments_of_a_missing_directory_is_empty(tmp_path):
    assert segments.list_segments(str(tmp_path / "none")) == []


def test_playback_files_take_the_rest_of_the_run(tmp_path):
    paths = _touch(
        str(tmp_path),
        "2026-12-09.23-30-00.000.json",
        "2026-12-10.00-00-00.001.json",
        "2026-12-10.01-00-00.002.json",
        "2026-12-10.01-20-00.000.json",
    )
    assert segments.playback_files(str(tmp_path), DT(2026, 12, 10, 0, 10)) == paths[1:3]
    assert segments.playback_files(str(tmp_path), DT(2026, 12, 9, 23, 30)) == paths[0:3]
    assert segments.playback_files(str(tmp_path), DT(2026, 12, 10, 2, 0)) == paths[3:]
    assert segments.playback_files(str(tmp_path), DT(2026, 12, 9, 23, 0)) == []


def test_playback_files_follow_legacy_hours_only_while_unbroken(tmp_path):
    paths = _touch(
        str(tmp_path),
        "2024-02-08.19.json",
        "2024-02-08.20.json",
        "2024-02-08.22.json",
    )
    assert segments.playback_files(str(tmp_path), DT(2024, 2, 8, 19, 59, 50)) == paths[0:2]
    # A legacy file covers its own hour and no more
    assert segments.playback_files(str(tmp_path), DT(2024, 2, 8, 21, 30)) == []


def test_runs_group_each_gateway_run_in_order(tmp_path):
    root = str(tmp_path)
    t = datetime.datetime(2026, 12, 11, 9, 0, 0)
    names = [
        segments.segment_path(root, t, 0),
        segments.segment_path(root, t + datetime.timedelta(hours=1), 1),
        segments.segment_path(root, t + datetime.timedelta(hours=2), 0),
        # Legacy hourly files: a run while each follows the hour before
        os.path.join(root, "2026", "12", "10", "2026-12-10.07.json"),
        os.path.join(root, "2026", "12", "10", "2026-12-10.08.json"),
        os.path.join(root, "2026", "12", "10", "2026-12-10.10.json"),
    ]
    for n in names:
        os.makedirs(os.path.dirname(n), exist_ok=True)
        open(n, "w").close()
    runs = [[os.path.basename(s.path) for s in r] for r in segments.runs(root)]
    assert runs == [
        ["2026-12-10.07.json", "2026-12-10.08.json"],
        ["2026-12-10.10.json"],
        ["2026-12-11.09-00-00.000.json", "2026-12-11.10-00-00.001.json"],
        ["2026-12-11.11-00-00.000.json"],
    ]
    assert segments.runs(str(tmp_path / "none")) == []
