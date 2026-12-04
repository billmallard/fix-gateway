"""
The netfix station-list request, @xstations (WXD5, AER-7106).

Every station with a current METAR or SPECI comes back with its flight
category per AIM 7-1-7 a, computed by the gateway.  The tests go through a
real netfix server and socket, with products built by the store's own
parser and dated from the real clock, as in test_netfix_weather.py.
"""
import gzip
import json
import os
import time
from collections import namedtuple

import pytest

from fixgw.plugins.stratux import fisb, weather


def _ask(sock, line):
    """Send one request and return the one reply line, without its newline."""
    sock.sendall(line.encode())
    res = b""
    while not res.endswith(b"\n"):
        chunk = sock.recv(65536)
        if not chunk:
            break
        res += chunk
    assert res.endswith(b"\n"), res
    assert res.count(b"\n") == 1, res
    return res[:-1].decode()


def _reply(sock):
    line = _ask(sock, "@xstations\n")
    assert line.startswith("@xstations;"), line
    return json.loads(line[len("@xstations;"):])


def _by_station(sock):
    return {s["station"]: s for s in _reply(sock)["stations"]}


def _ddhhmm(t):
    return time.strftime("%d%H%M", time.gmtime(t))


Apdu = namedtuple("Apdu", ["product_id", "hour"])


@pytest.fixture
def store():
    s = weather.WeatherStore()
    weather.register(s)
    yield s
    weather.unregister(s)


def _put_text(store, text, rx):
    p = weather.text_product(text, Apdu(fisb.PRODUCT_TEXT, None), rx)
    assert p is not None, text
    store._put(p, text)
    return p


def _metar(station, groups, age_min=10, kind="METAR"):
    now = time.time()
    return "%s %s %sZ 27008KT %s 12/08 A3001 RMK AO2=" % (
        kind, station, _ddhhmm(now - age_min * 60), groups)


def test_no_store_is_an_explicit_reply(plugin):
    assert weather._stores == []
    assert _ask(plugin.sock, "@xstations\n") == "@xstations!005"


def test_an_argument_is_refused(plugin, store):
    # There is no box: FIS-B METARs carry no position.
    assert _ask(plugin.sock, "@xstations;37.0,-122.5,38.5,-120.0\n") == "@xstations!003"


def test_reply_fields(plugin, store):
    now = time.time()
    p = _put_text(store, _metar("KSCK", "10SM CLR"), now)
    r = _reply(plugin.sock)
    assert set(r) == {"now", "source", "fisb", "internet", "stations"}
    assert r["source"] == "fisb" and r["internet"] is None
    assert set(r["fisb"]) == {"last_uplink", "receiving"}
    (s,) = r["stations"]
    assert s == {
        "station": "KSCK",
        "category": "VFR",
        "kind": "METAR",
        "issued": weather._iso(p.issued),
        "old_at": weather._iso(p.old_at),
    }


# Every AIM 7-1-7 a boundary, through the wire.  Each station's other element
# is VFR, so the element under test decides its category.
BOUNDARIES = [
    ("KA01", "10SM OVC004", "LIFR"),
    ("KA02", "10SM OVC005", "IFR"),
    ("KA03", "10SM BKN009", "IFR"),
    ("KA04", "10SM BKN010", "MVFR"),
    ("KA05", "10SM BKN030", "MVFR"),
    ("KA06", "10SM BKN031", "VFR"),
    ("KB01", "3/4SM SKC", "LIFR"),
    ("KB02", "1SM SKC", "IFR"),
    ("KB03", "2 1/2SM SKC", "IFR"),
    ("KB04", "3SM SKC", "MVFR"),
    ("KB05", "5SM SKC", "MVFR"),
    ("KB06", "6SM SKC", "VFR"),
]


def test_every_boundary_comes_back_with_its_category(plugin, store):
    now = time.time()
    for station, groups, _ in BOUNDARIES:
        _put_text(store, _metar(station, groups), now)
    got = {k: v["category"] for k, v in _by_station(plugin.sock).items()}
    assert got == {station: expected for station, _, expected in BOUNDARIES}


def test_no_current_metar_no_station(plugin, store):
    now = time.time()
    # 80 minutes after its observation a METAR is old (the 75-minute limit).
    _put_text(store, _metar("KOLD", "1/4SM FG OVC001", age_min=80), now - 79 * 60)
    _put_text(store, _metar("KNEW", "1/4SM FG OVC001"), now)
    assert list(_by_station(plugin.sock)) == ["KNEW"]


def test_only_metar_and_speci_are_listed(plugin, store):
    now = time.time()
    start, end = now - 3600, now + 23 * 3600
    period = "%s/%s" % (time.strftime("%d%H", time.gmtime(start)),
                        time.strftime("%d%H", time.gmtime(end)))
    _put_text(store, "TAF KTAF %sZ %s 13006KT 1/2SM OVC002=" % (_ddhhmm(now - 1800), period), now)
    _put_text(store, _metar("KSPC", "2SM BR OVC006", kind="SPECI"), now)
    (s,) = _reply(plugin.sock)["stations"]
    assert (s["station"], s["kind"], s["category"]) == ("KSPC", "SPECI", "IFR")


def test_undecidable_report_is_listed_without_a_category(plugin, store):
    # No visibility group: the report is current, but a clear sky alone could
    # still be IFR, so the gateway says nothing rather than VFR.
    now = time.time()
    _put_text(store, "METAR KBAN %sZ AUTO 00000KT CLR M02/M14 A3049 RMK AO2=" % _ddhhmm(now - 600), now)
    (s,) = _reply(plugin.sock)["stations"]
    assert s["station"] == "KBAN"
    assert s["category"] is None


def test_newest_report_wins_across_stores(plugin, store):
    now = time.time()
    second = weather.WeatherStore()
    weather.register(second)
    try:
        # The SPECI after the METAR is in the second-registered store, so a
        # reply that took the first store's report would read VFR.
        _put_text(store, _metar("KSCK", "10SM CLR", age_min=40), now)
        speci = _put_text(second, _metar("KSCK", "1SM BR OVC003", age_min=5, kind="SPECI"), now)
        (s,) = _reply(plugin.sock)["stations"]
        assert (s["kind"], s["category"]) == ("SPECI", "LIFR")
        assert s["issued"] == weather._iso(speci.issued)
    finally:
        weather.unregister(second)


def test_tg30_capture(plugin, store):
    # The real capture through the store's own decode, read at its last
    # uplink: every station whose newest report is still current.
    path = os.path.join(os.path.dirname(__file__), "..", "stratux", "data",
                        "fisb-decode-tg30-2020.978.gz")
    with gzip.open(path, "rt") as f:
        lines = [ln.strip() for ln in f if ln.startswith("+")]
    rx = None
    for ln in lines:
        rx = float(ln.rsplit("t=", 1)[1].rstrip(";"))
        msg = bytes([fisb.UPLINK, 0x12, 0x34, 0x00]) + bytes.fromhex(ln[1:].split(";")[0])
        uplink = fisb.parse_uplink_message(msg)
        if uplink is not None:
            store.ingest(uplink, rx)
    r = weather.station_list_reply(rx)
    assert r["fisb"]["receiving"] is True
    got = {s["station"]: s["category"] for s in r["stations"]}
    assert len(got) == len(r["stations"])
    # Read by eye from each report's visibility and sky groups.
    assert got["KJZP"] == "MVFR"  # 10SM OVC010
    assert got["KSCX"] == "IFR"  # 5SM BR OVC007
    assert got["KLNP"] == "LIFR"  # 10SM OVC004
    assert got["K2G4"] == "LIFR"  # 1/2SM OVC001
    assert got["KKY8"] is None  # 10SM, no sky condition
    # The whole capture, as a regression golden.
    counts = {}
    for v in got.values():
        counts[v] = counts.get(v, 0) + 1
    assert counts == {"VFR": 300, "MVFR": 205, "IFR": 29, "LIFR": 8, None: 10}
    # Every listed report is current at the reply's time.
    for s in r["stations"]:
        assert s["kind"] in ("METAR", "SPECI")
        assert weather._iso(rx) < s["old_at"]
    assert len(json.dumps(r, separators=(",", ":"))) < 70000
