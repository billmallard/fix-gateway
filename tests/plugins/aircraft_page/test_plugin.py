"""The aircraft page on the real database (WEB1, AER-7732, fix-gateway#442).

Read-only: every route refuses POST and the other writing methods, and after
a run that exercises every route the plugin's name is in no key's writers
and no callback was added. A missing pack status file reads "unknown". The
HTTP tests run the real server on loopback.
"""

import http.client
import json
import logging
import socket

import pytest

import fixgw.plugins.aircraft_page as ap
import fixgw.plugins.fpl_exchange as fx

LOG = logging.getLogger("test.aircraft_page")
GETS = ["/", "/keys", "/keys?q=alt", "/keys?all=1", "/keys?all=1&q=FPLIMP1", "/api", "/api/status",
        "/api/keys", "/api/keys?q=alt&all=1", "/api/packs", "/recordings", "/api/recordings", "/log",
        "/log?level=ERROR&logger=fixgw", "/log.txt", "/api/log"]
ROUTES = ["/", "/keys", "/api", "/api/status", "/api/keys", "/api/packs", "/recordings",
          "/recordings/2026-12-11.10-00-00.000.json", "/api/recordings", "/log", "/log.txt", "/api/log", "/nowhere"]

PACK_DOC = {
    "ok": True,
    "generated": "2026-12-01T00:00:00Z",
    "worst": "white",
    "a_field_from_a_later_version": {"x": 1},
    "packs": [
        {"id": "faa-nasr", "name": "FAA NASR", "kind": "navdata", "status": "current", "severity": "none",
         "cycle": "2612", "expires": "2026-12-24", "days": 14, "detail": "28-day cycle", "also_new": True},
        "not a pack",
    ],
    "advisories": {"enabled": True, "checked": "2026-12-02T09:15:03Z", "error": None,
                   "active": [{"id": "MPA-2026-001", "severity": "warning", "title": "Bad obstacle cycle",
                               "applies": "yes", "action": "Update the obstacle pack.", "affects": []}]},
}


@pytest.fixture
def served(database, tmp_path):
    plugins = []

    def start(module=ap, name="aircraft_page", **config):
        config.setdefault("host", "127.0.0.1")
        config.setdefault("port", 0)
        if module is ap:
            config.setdefault("pack_status", str(tmp_path / "no-such" / "status.json"))
        p = module.Plugin(name, config, {})
        p.run()
        plugins.append(p)
        return p, p.server.server_address[1]

    yield start
    for p in plugins:
        p.stop()


def request(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def get_json(port, path):
    status, headers, body = request(port, "GET", path)
    assert status == 200 and headers["Content-Type"] == "application/json", path
    doc = json.loads(body)
    assert doc["api"] == ap.API_VERSION
    return doc


def callbacks(database):
    return sum(len(database.get_raw_item(k).callbacks) for k in database.listkeys())


# --- read-only ------------------------------------------------------------------------


def test_every_route_refuses_post_and_the_other_writing_methods(database, served):
    _, port = served()
    for path in ROUTES:
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            status, headers, body = request(port, method, path, body=b"ALT=1000")
            assert status == 405, (method, path)
            assert headers["Allow"] == "GET, HEAD"


def test_the_page_writes_nothing_and_subscribes_to_nothing(database, served, tmp_path):
    # Another plugin's writes are on the bus, so writers() is not empty.
    fx.Exchange(database.read, database.write, LOG, 131072).receive_route("KSBA V27 KSMX", "127.0.0.1")
    before = callbacks(database)
    pack = tmp_path / "status.json"
    pack.write_text(json.dumps(PACK_DOC))
    _, port = served(pack_status=str(pack))
    for path in GETS:
        for method in ("GET", "HEAD"):
            assert request(port, method, path)[0] == 200, (method, path)
        assert request(port, "POST", path, body=b"x")[0] == 405
    writers = database.writers()
    assert writers["FPLRTE"] == ["fpl_exchange"]
    assert not [k for k, w in writers.items() if any(x.startswith("aircraft_page") for x in w)]
    assert callbacks(database) == before


def test_the_read_only_check_would_see_a_write(database, served, monkeypatch):
    # The control for the test above: a write made while a request is
    # served is attributed to this plugin, so the check above can fail.
    real = ap.Reader.keys

    def writing_keys(self, *args):
        database.write("ALT", 1234)
        return real(self, *args)

    monkeypatch.setattr(ap.Reader, "keys", writing_keys)
    _, port = served()
    assert request(port, "GET", "/api/keys")[0] == 200
    assert database.writers()["ALT"] == ["aircraft_page"]


# --- what it shows --------------------------------------------------------------------


def test_a_missing_status_file_renders_unknown(database, served):
    _, port = served()
    status, headers, body = request(port, "GET", "/")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert b"Pack currency: unknown (no status file on this box)." in body
    doc = get_json(port, "/api/packs")
    assert doc["state"] == "unknown" and doc["packs"] == [] and doc["reason"] == "no status file on this box"


def test_the_status_file_is_read_and_unknown_fields_are_ignored(tmp_path):
    pack = tmp_path / "status.json"
    pack.write_text(json.dumps(PACK_DOC))
    doc = ap.Reader(str(pack)).packs()
    assert doc["state"] == "known" and doc["generated"] == "2026-12-01T00:00:00Z" and doc["worst"] == "white"
    assert doc["packs"] == [{"id": "faa-nasr", "name": "FAA NASR", "kind": "navdata", "status": "current",
                             "severity": "none", "cycle": "2612", "effective": None, "expires": "2026-12-24",
                             "days": 14, "next_cycle": None, "next_effective": None, "detail": "28-day cycle"}]
    assert doc["advisories"]["active"] == [{"id": "MPA-2026-001", "severity": "warning",
                                            "title": "Bad obstacle cycle", "applies": "yes",
                                            "action": "Update the obstacle pack."}]
    page = ap._packs_html(doc)
    assert "FAA NASR" in page and "2612" in page and "MPA-2026-001" in page


@pytest.mark.parametrize("text, reason", [
    ("{not json", "the status file cannot be read (JSONDecodeError)"),
    ("[1, 2]", "the status file has no pack list"),
    ('{"packs": {"a": 1}}', "the status file has no pack list"),
    ('{"ok": false, "error": "catalog unreachable", "packs": []}', "the last status check failed: catalog unreachable"),
])
def test_a_bad_status_file_reads_unknown(tmp_path, text, reason):
    pack = tmp_path / "status.json"
    pack.write_text(text)
    doc = ap.Reader(str(pack)).packs()
    assert (doc["state"], doc["reason"]) == ("unknown", reason)
    assert "Pack currency: unknown" in ap._packs_html(doc)


def test_status_lists_every_plugin_and_the_load_failures():
    raw = {"Version": "x", "Configuration File": "default.yaml", "Performance": {"CPU Percent": "1.00"},
           "Connection: demo": {"Running": True, "Points": 5},
           "Connection: xplane": {"Running": False},
           "Connection: gpsd": {"Running": False, "Error": "ImportError: No module named 'gps'"}}
    s = ap.Reader("x", get_status=lambda: raw,
                  get_failures=lambda: {"gpsd": "ImportError: No module named 'gps'"}).status()
    assert s["plugins"] == [{"name": "demo", "running": True, "status": {"Points": 5}},
                            {"name": "xplane", "running": False, "status": {}}]
    assert s["load_failures"] == [{"name": "gpsd", "error": "ImportError: No module named 'gps'"}]
    assert "Version" not in s["gateway"] and s["gateway"]["Configuration File"] == "default.yaml"
    page = ap._status_html(s, ap.Reader("missing").packs())
    assert "demo" in page and "xplane" in page and "NO" in page and "No module named" in page


def test_keys_show_value_units_flags_and_writer(database):
    database.get_raw_item("ALT").set(4500, old=True, bad=True)
    database.write("IAS", float("nan"))
    r = ap.Reader("x", writers=lambda: {"ALT": ["xplane"], "IAS": ["demo", "xplane"]})
    doc = r.keys("alt")
    assert doc["count"] == 1 and doc["total"] == len(database.listkeys())
    row = doc["keys"][0]
    assert (row["key"], row["value"], row["units"], row["writers"]) == ("ALT", 4500.0, database.get_raw_item("ALT").units, ["xplane"])
    assert (row["old"], row["bad"], row["fail"], row["secfail"]) == (True, True, False, False)
    # The default is the keys a plugin has written; all=1 is every key.
    assert [k["key"] for k in r.keys()["keys"]] == ["ALT", "IAS"]
    assert r.keys("", every=True)["count"] == len(database.listkeys())
    # A non-finite value goes out as text, so the reply is still JSON.
    assert r.keys("IAS")["keys"][0]["value"] == "nan"
    json.dumps(r.keys(every=True), allow_nan=False)
    page = ap._keys_html(doc)
    assert "OLD BAD" in page and "xplane" in page and "4500.0" in page


def test_the_key_filter_is_bounded_and_escaped(database, served):
    _, port = served()
    status, _, body = request(port, "GET", "/keys?q=%3Cscript%3E&all=1")
    assert status == 200 and b"<script>" not in body and b"&lt;script&gt;" in body
    doc = get_json(port, "/api/keys?all=1&q=" + "A" * 500)
    assert doc["filter"] == "A" * ap.FILTER_MAX


def test_the_page_needs_no_internet(database, served, tmp_path):
    pack = tmp_path / "status.json"
    pack.write_text(json.dumps(PACK_DOC))
    _, port = served(pack_status=str(pack))
    for path in ("/", "/keys", "/keys?all=1"):
        body = request(port, "GET", path)[2].lower()
        for needle in (b"<script", b"src=", b"<link", b"@import", b"url(", b"https:"):
            assert needle not in body, (path, needle)


def test_head_has_no_body_and_unknown_paths_are_404(database, served):
    _, port = served()
    status, headers, body = request(port, "HEAD", "/api/status")
    assert status == 200 and body == b"" and int(headers["Content-Length"]) > 0
    for path in ("/nowhere", "/api/", "/../config", "/keys/ALT"):
        assert request(port, "GET", path)[0] == 404, path


# --- the network ----------------------------------------------------------------------


def refused(port):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        return s.recv(100) == b""
    except ConnectionResetError:
        return True
    finally:
        s.close()


def test_the_allow_list_drops_other_networks(database, served, caplog):
    p, port = served(allow=["10.0.0.0/8"])
    assert refused(port) and p.server.dropped == 1
    with caplog.at_level(logging.ERROR):
        _, port2 = served(allow=["127.0.0.0/8", "wifi"])
    assert refused(port2) and "refusing every client" in caplog.text
    _, port3 = served(allow=["127.0.0.0/8"])
    assert not refused(port3)


def test_the_two_pages_link_to_each_other(database, served):
    page, page_port = served()
    _, fpl_port = served(fx, "fpl_exchange")
    assert ("http://127.0.0.1:%d/" % fpl_port).encode() in request(page_port, "GET", "/")[2]
    assert ('<a href="http://127.0.0.1:%d/">Aircraft status</a>' % page_port).encode() in \
        request(fpl_port, "GET", "/")[2]
    page.stop()
    assert b"Aircraft status" not in request(fpl_port, "GET", "/")[2]


def test_the_worker_serves_until_shutdown(database, tmp_path):
    p = ap.Plugin("aircraft_page", {"host": "127.0.0.1", "port": 0,
                                    "pack_status": str(tmp_path / "none.json")}, {})
    p.start()
    try:
        assert p.is_running()
        port = p.server.server_address[1]
        assert request(port, "GET", "/api")[0] == 200
        assert p.get_status()["Listening"] == "127.0.0.1:%d" % port
        assert p.get_status()["Pack status file"] == "not on this box"
    finally:
        p.shutdown()
    assert not p.is_running()
    with pytest.raises(OSError):
        request(port, "GET", "/api")
