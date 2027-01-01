"""Each flight on the aircraft page as a G3X CSV (BRF55, AER-7863, fix-gateway#472).

A flight is a gateway run: its CSV link sits on the run's first recording,
covers every recording of the run, and is found by name in a fresh listing,
so no other name, ``..`` included, reaches anything.
"""

import csv
import datetime
import json
import os

import pytest

import fixgw.plugins.aircraft_page as ap
from fixgw.plugins.data_recorder import g3x, segments

from . import test_recordings

page = test_recordings.page  # the fixture
request = test_recordings.request


def segment(root, opened, index, ias):
    path = segments.segment_path(str(root), opened, index)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(json.dumps({"frequency": "500", "starttime": opened.isoformat()}) + "\n")
        # The first line is the snapshot, here the first value
        for v in ias:
            f.write(json.dumps({"IAS": [v, 0, 0, 0, 0, 0]}) + "\n")
    return path


@pytest.fixture
def flights(tmp_path):
    root = tmp_path / "fdr"
    t0 = datetime.datetime(2026, 12, 11, 9, 0, 0)
    segment(root, t0, 0, [80.0, 81.0, 82.0, 83.0])
    segment(root, t0 + datetime.timedelta(seconds=2), 1, [90.0, 91.0, 92.0, 93.0])
    segment(root, t0 + datetime.timedelta(hours=3), 0, [100.0])
    return root


def test_the_first_recording_of_each_run_names_its_csv(database, page, flights):
    port = page({"root": str(flights), "running": False, "open": None})
    _, _, body = request(port, "GET", "/api/recordings")
    files = json.loads(body)["files"]
    by_name = {f["name"]: f["g3x"] for f in files}
    assert by_name == {
        "2026-12-11.12-00-00.000.json": {"name": "2026-12-11.12-00-00.000.csv", "segments": 1},
        "2026-12-11.09-00-02.001.json": None,
        "2026-12-11.09-00-00.000.json": {"name": "2026-12-11.09-00-00.000.csv", "segments": 2},
    }
    _, _, html = request(port, "GET", "/recordings")
    assert b'href="/flights/2026-12-11.09-00-00.000.csv"' in html
    assert b"this and the next 1 recordings" in html


def test_a_flight_downloads_as_one_csv_over_its_run(database, page, flights):
    port = page({"root": str(flights), "running": False, "open": None})
    code, headers, body = request(port, "GET", "/flights/2026-12-11.09-00-00.000.csv")
    assert code == 200
    assert headers["Content-Type"] == "text/csv; charset=utf-8"
    assert headers["Content-Disposition"] == 'attachment; filename="log_20261211_090000_FIXGW.csv"'
    lines = body.decode("utf-8").splitlines()
    assert lines[:3] == [x.rstrip("\n") for x in g3x.header()]
    rows = list(csv.reader(lines[3:]))
    ias = [c[1] for c in g3x.COLUMNS].index("IAS")
    assert [r[1] for r in rows] == ["09:00:00", "09:00:01", "09:00:02", "09:00:03"]
    assert [r[ias] for r in rows] == ["81.0", "82.0", "90.0", "92.0"]

    code, headers, body = request(port, "HEAD", "/flights/2026-12-11.09-00-00.000.csv")
    assert code == 200 and body == b""


def test_the_ident_names_the_file(database, page, flights, tmp_path):
    p = ap.Plugin("aircraft_page", {"host": "127.0.0.1", "port": 0, "aircraft_ident": "N123AB",
                                    "pack_status": str(tmp_path / "none.json")}, {})
    assert p.reader.ident == "N123AB"


@pytest.mark.parametrize("path", [
    "/flights/2026-12-11.09-00-02.001.csv",  # not a run's first recording
    "/flights/2026-12-11.09-00-00.000.json",
    "/flights/../2026/12/11/2026-12-11.09-00-00.000.json",
    "/flights/%2e%2e%2f%2e%2e%2fetc%2fpasswd",
    "/flights/",
])
def test_no_other_name_is_a_flight(database, page, flights, path):
    port = page({"root": str(flights), "running": False, "open": None})
    assert request(port, "GET", path)[0] == 404


def test_no_recorder_no_flights(database, page):
    port = page(None)
    assert request(port, "GET", "/flights/2026-12-11.09-00-00.000.csv")[0] == 404
