"""The aircraft page's recordings and recent log (WEB2, AER-7815, fix-gateway#443).

Recordings: listed newest first with date, time and size; each downloads
byte-identical to the file on disk; a file still being written downloads
what is on disk now; with the recorder off or nothing recorded the page says
so.  A request for any path outside the recorder's directory is refused:
``..``, an absolute path, and a symlink out, a file one and a directory one.

Recent log: the ring's records, filtered by level and logger, as a page, as
JSON and as a text download, escaped on the page.
"""

import datetime
import hashlib
import http.client
import json
import logging
import os

import pytest

import fixgw.plugins.aircraft_page as ap
import fixgw.plugins.data_recorder as data_recorder
import fixgw.status as status
from fixgw import logring

OLD = "2026-12-10.09-00-00.000.json"
NEW = "2026-12-11.14-30-05.002.json"
LEGACY = "2026-12-09.17.json"


def request(port, method, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def place(root, name, data):
    d = root / name[0:4] / name[5:7] / name[8:10]
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return d / name


@pytest.fixture
def page(database, tmp_path):
    started = []

    def start(recorder=None, ring=None):
        p = ap.Plugin("aircraft_page", {"host": "127.0.0.1", "port": 0,
                                        "pack_status": str(tmp_path / "none.json")}, {})
        p.reader.recorder = lambda: recorder
        p.reader.ring = lambda: ring
        p.run()
        started.append(p)
        return p.server.server_address[1]

    yield start
    for p in started:
        p.stop()


@pytest.fixture
def fdr(tmp_path):
    root = tmp_path / "fdr"
    files = {
        OLD: place(root, OLD, b'{"frequency":"500"}\n' * 3),
        NEW: place(root, NEW, bytes(range(256)) * 40),
        LEGACY: place(root, LEGACY, b"legacy\n"),
    }
    frames = files[NEW].with_suffix(".can")
    frames.write_bytes(b"(1.0) can0 18F#0102\n")
    files["frames"] = frames
    (root / "2026" / "12" / "11" / "notes.txt").write_text("not a recording")
    return root, files


def rec(root, open_name=None, running=True):
    return {"root": str(root), "running": running,
            "open": str(root / open_name[0:4] / open_name[5:7] / open_name[8:10] / open_name) if open_name else None}


# --- the listing ---------------------------------------------------------------------


def test_files_are_listed_newest_first_with_date_time_and_size(page, fdr):
    root, files = fdr
    port = page(rec(root, NEW))
    status_, headers, body = request(port, "GET", "/api/recordings")
    doc = json.loads(body)
    assert doc["state"] == "on" and doc["directory"] == str(root) and doc["recording"] == NEW
    assert [f["name"] for f in doc["files"]] == [NEW, OLD, LEGACY]
    new, old, legacy = doc["files"]
    assert (new["date"], new["opened"], new["index"], new["bytes"]) == ("2026-12-11", "14:30:05", 2, 10240)
    assert new["recording"] is True and old["recording"] is False
    assert new["frames"] == {"name": NEW[:-5] + ".can", "bytes": files["frames"].stat().st_size}
    assert (legacy["date"], legacy["opened"], legacy["index"]) == ("2026-12-09", "17:00:00", None)
    assert legacy["frames"] is None
    assert doc["count"] == 3 and doc["bytes"] == sum(f.stat().st_size for f in files.values())
    _, _, html = request(port, "GET", "/recordings")
    html = html.decode()
    assert html.index(NEW) < html.index(OLD) < html.index(LEGACY)
    assert '<a href="/recordings/%s">' % NEW in html and "(being written)" in html
    assert "notes.txt" not in html


def test_every_listed_file_downloads_byte_identical(page, fdr):
    root, files = fdr
    port = page(rec(root))
    for f in files.values():
        status_, headers, body = request(port, "GET", "/recordings/" + f.name)
        assert status_ == 200, f.name
        assert hashlib.sha256(body).digest() == hashlib.sha256(f.read_bytes()).digest()
        assert headers["Content-Length"] == str(f.stat().st_size)
        assert headers["Content-Disposition"] == 'attachment; filename="%s"' % f.name
        status_, headers, body = request(port, "HEAD", "/recordings/" + f.name)
        assert status_ == 200 and body == b"" and headers["Content-Length"] == str(f.stat().st_size)


def test_a_file_being_written_downloads_what_is_on_disk_now(page, fdr):
    root, files = fdr
    port = page(rec(root, NEW))
    first = request(port, "GET", "/recordings/" + NEW)[2]
    with open(files[NEW], "ab") as f:
        f.write(b'{"ALT":[1000,0,0,0,0,0]}\n')
    second = request(port, "GET", "/recordings/" + NEW)[2]
    assert second == first + b'{"ALT":[1000,0,0,0,0,0]}\n' == files[NEW].read_bytes()


def test_a_download_bigger_than_one_chunk_is_whole(page, tmp_path):
    root = tmp_path / "fdr"
    data = os.urandom(ap.CHUNK * 3 + 17)
    place(root, NEW, data)
    port = page(rec(root))
    assert request(port, "GET", "/recordings/" + NEW)[2] == data


def test_the_recorder_off_says_so(page):
    port = page(None)
    doc = json.loads(request(port, "GET", "/api/recordings")[2])
    assert doc["state"] == "off" and doc["files"] == []
    assert b"No recordings: the data recorder is off on this gateway." in request(port, "GET", "/recordings")[2]
    assert request(port, "GET", "/recordings/" + NEW)[0] == 404


def test_an_empty_or_missing_directory_says_so(page, tmp_path):
    for root in (tmp_path / "empty", tmp_path / "missing"):
        if root.name == "empty":
            root.mkdir()
        port = page(rec(root))
        doc = json.loads(request(port, "GET", "/api/recordings")[2])
        assert doc["state"] == "empty" and doc["reason"] == "no recordings yet", root
        assert b"No recordings: no recordings yet." in request(port, "GET", "/recordings")[2]


def test_files_left_by_a_stopped_recorder_are_still_listed(page, fdr):
    root, _ = fdr
    port = page(rec(root, NEW, running=False))
    doc = json.loads(request(port, "GET", "/api/recordings")[2])
    assert doc["state"] == "stopped" and doc["recording"] is None and doc["count"] == 3
    assert b"The recorder is not running." in request(port, "GET", "/recordings")[2]


# --- nothing outside the directory ----------------------------------------------------


def test_paths_outside_the_directory_are_refused(page, fdr, tmp_path):
    root, _ = fdr
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    # Named like a recording, but outside the directory.
    outside = tmp_path / "elsewhere" / NEW
    outside.parent.mkdir()
    outside.write_bytes(b"outside")
    port = page(rec(root))
    for path in ("/recordings/../secret.txt", "/recordings/..%2Fsecret.txt", "/recordings/%2e%2e/secret.txt",
                 "/recordings/../../" + str(secret), "/recordings/" + str(secret), "/recordings//" + str(secret),
                 "/recordings/" + str(outside), "/recordings/%2F" + str(outside).lstrip("/"),
                 "/recordings/2026/12/11/" + NEW, "/recordings/notes.txt", "/recordings/"):
        status_, _, body = request(port, "GET", path)
        assert status_ == 404 and b"secret" not in body and b"outside" not in body, path


def test_a_symlink_out_is_neither_listed_nor_served(page, fdr, tmp_path):
    root, _ = fdr
    secret = tmp_path / "secret.json"
    secret.write_text("secret")
    linked = "2026-12-11.15-00-00.003.json"
    os.symlink(secret, root / "2026" / "12" / "11" / linked)
    # A directory symlink out, holding a file named like a recording.
    away = tmp_path / "away"
    away.mkdir()
    (away / "2026-12-12.08-00-00.000.json").write_text("away")
    os.symlink(away, root / "2026" / "12" / "12")
    port = page(rec(root))
    doc = json.loads(request(port, "GET", "/api/recordings")[2])
    assert [f["name"] for f in doc["files"]] == [NEW, OLD, LEGACY]
    for name in (linked, "2026-12-12.08-00-00.000.json"):
        status_, _, body = request(port, "GET", "/recordings/" + name)
        assert status_ == 404 and body == b"Not found.\n", name


def test_the_symlink_test_would_see_a_followed_link(page, fdr, tmp_path, monkeypatch):
    # The control for the test above: without the regular-file check the
    # link is listed and its target served.
    root, _ = fdr
    secret = tmp_path / "secret.json"
    secret.write_text("secret")
    linked = "2026-12-11.15-00-00.003.json"
    os.symlink(secret, root / "2026" / "12" / "11" / linked)
    monkeypatch.setattr(ap, "_regular_inside", lambda path, real_root: os.path.exists(path))
    monkeypatch.setattr(ap.os, "O_NOFOLLOW", 0, raising=False)
    port = page(rec(root))
    assert request(port, "GET", "/recordings/" + linked)[2] == b"secret"


def test_the_running_recorder_is_found_from_the_gateway_status(database, tmp_path, monkeypatch):
    monkeypatch.setattr(status, "__status", None)
    assert ap._running_recorder() is None
    config = {"key_prefixes": ["ALT"], "frequency": 500, "filepath": "{CONFIG}/fdr", "CONFIGPATH": str(tmp_path)}
    p = data_recorder.Plugin("recorder", config, {})
    status.initialize({"recorder": p}, {})
    try:
        assert ap._running_recorder() == {"root": str(tmp_path) + "/fdr", "running": False, "open": None}
        p.thread.open_store()
        p.thread.store.start_segment(datetime.datetime(2026, 12, 11, 14, 30, 5))
        found = ap._running_recorder()
        assert found["open"].endswith("/2026/12/11/2026-12-11.14-30-05.000.json")
    finally:
        monkeypatch.setattr(status, "__status", None)


# --- the recent log -------------------------------------------------------------------


@pytest.fixture
def ring():
    h = logring.RingHandler(5)
    for name, level, msg in (("fixgw", logging.WARNING, "started"), ("fixgw.netfix", logging.INFO, "client"),
                             ("fixgw.netfix", logging.ERROR, "lost <b>link</b>"),
                             ("fixgw.canfix", logging.ERROR, "bus off"), ("fixgw.netfixer", logging.ERROR, "x")):
        h.handle(logging.LogRecord(name, level, __file__, 1, msg, None, None))
    return h


def test_the_log_filters_by_level_and_logger(page, ring):
    port = page(ring=ring)
    doc = json.loads(request(port, "GET", "/api/log")[2])
    assert (doc["state"], doc["capacity"], doc["held"], doc["count"]) == ("on", 5, 5, 5)
    assert [r["message"] for r in doc["records"]][0] == "started"
    doc = json.loads(request(port, "GET", "/api/log?level=error&logger=fixgw.netfix")[2])
    assert [(r["level"], r["logger"], r["message"]) for r in doc["records"]] == [
        ("ERROR", "fixgw.netfix", "lost <b>link</b>")]
    assert doc["held"] == 5 and doc["count"] == 1
    doc = json.loads(request(port, "GET", "/api/log?level=40")[2])
    assert doc["count"] == 3


def test_the_log_downloads_as_text(page, ring):
    port = page(ring=ring)
    status_, headers, body = request(port, "GET", "/log.txt?logger=fixgw.canfix")
    assert status_ == 200 and headers["Content-Type"] == "text/plain; charset=utf-8"
    assert headers["Content-Disposition"] == 'attachment; filename="fixgw-recent.log"'
    lines = body.decode().splitlines()
    assert len(lines) == 1 and lines[0].startswith("ERROR:") and lines[0].endswith(":fixgw.canfix - bus off")


def test_the_log_page_is_newest_first_and_escaped(page, ring):
    port = page(ring=ring)
    html = request(port, "GET", "/log")[2].decode()
    assert "lost &lt;b&gt;link&lt;/b&gt;" in html and "<b>link" not in html
    assert html.index(">x</div>") < html.index("bus off") < html.index("started")
    assert '<a href="/log.txt?level=&amp;logger=">Download as text</a>' in html


def test_the_log_off_says_so(page):
    port = page(ring=None)
    assert json.loads(request(port, "GET", "/api/log")[2])["state"] == "off"
    assert b"The recent log is off" in request(port, "GET", "/log")[2]
    assert request(port, "GET", "/log.txt")[2] == b""
