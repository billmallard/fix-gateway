"""The wx_online plugin (WXNET1): fetching into the weather stores, the
replies it answers, failing closed, and one weather source per installation.

No network: every request goes to a fake opener serving the recorded
responses in data/ (make_fixtures.py), or failing as told.
"""

import calendar
import errno
import functools
import io
import os
import socket
import time
import urllib.error
from unittest.mock import MagicMock

import numpy as np
import pytest

import fixgw.plugins.stratux as stratux
import fixgw.plugins.wx_online as wx_online
from fixgw.plugins.stratux import nexrad, weather
from fixgw.plugins.wx_online import Plugin, awc, radar
from tests.plugins.wx_online import png

DATA = os.path.join(os.path.dirname(__file__), "data")


def _t(y, mo, d, h, mi):
    return float(calendar.timegm((y, mo, d, h, mi, 0)))


VALID = _t(2026, 12, 3, 21, 45)  # the recorded image's time
NOW = _t(2026, 12, 3, 21, 50)
ARCHIVE = time.strftime(radar.ARCHIVE_PNG, time.gmtime(VALID))


def _read(name):
    with open(os.path.join(DATA, name), "rb") as f:
        return f.read()


_full_image = None


def full_image():
    """A full-size image, blank but for a 45 dBZ cell at 35N 97W."""
    global _full_image
    if _full_image is None:
        pixels = np.zeros((radar.HEIGHT, radar.WIDTH), dtype=np.uint8)
        r = int((radar.NORTH - 35.0) / radar.STEP)
        c = int((-97.0 - radar.WEST) / radar.STEP)
        pixels[r:r + 20, c:c + 20] = 155  # (155 - 65) / 2 = 45 dBZ
        _full_image = png.write(pixels)
    return _full_image


class Response(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}


class Opener:
    """Serves a body per URL; fail is a set of URLs that raise, or True for
    every URL; not_modified a set answered 304."""

    def __init__(self, bodies):
        self.bodies = dict(bodies)
        self.fail = set()
        self.not_modified = set()
        self.requests = []

    def __call__(self, request, timeout=None):
        url = request.full_url
        self.requests.append((url, dict(request.header_items())))
        if self.fail is True or url in self.fail:
            raise urllib.error.URLError("no route to host")
        if url in self.not_modified:
            raise urllib.error.HTTPError(url, 304, "Not Modified", {}, None)
        if url not in self.bodies:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return Response(self.bodies[url], {"ETag": '"%x"' % len(self.bodies[url])})


def recorded():
    return {
        awc.METARS: _read("metars.cache.xml.gz"),
        awc.TAFS: _read("tafs.cache.xml.gz"),
        awc.PIREPS: _read("aircraftreports.cache.xml.gz"),
        awc.ADVISORIES: _read("airsigmets.cache.xml.gz"),
        radar.CURRENT_JSON: _read("n0q_0.json"),
        ARCHIVE: full_image(),
    }


class Clock:
    def __init__(self, t):
        self.t = t
        self.mono = 1000.0

    def advance(self, s):
        self.t += s
        self.mono += s


@pytest.fixture
def clean_registry():
    yield
    with weather._stores_lock:
        weather._stores.clear()
    with nexrad._mosaics_lock:
        nexrad._mosaics.clear()


def make(config=None, bodies=None, clock=None):
    clock = clock or Clock(NOW)
    p = Plugin("wx_online", dict(config or {}), None)
    p.log = MagicMock()
    opener = Opener(recorded() if bodies is None else bodies)
    p.fetcher.opener = opener
    p.wall_clock = lambda: clock.t
    p.monotonic = lambda: clock.mono
    return p, opener, clock


def test_ships_off_and_documented():
    import yaml
    root = os.path.join(os.path.dirname(__file__), "..", "..", "..", "src", "fixgw", "config")
    def load(*path):
        with open(os.path.join(root, *path)) as f:
            return yaml.safe_load(f)

    conn = load("connections", "wx_online.yaml")["wx_online"]
    assert conn["load"] == "WX_ONLINE"
    assert conn["module"] == "fixgw.plugins.wx_online"
    prefs = load("preferences.yaml")
    assert prefs["enabled"]["WX_ONLINE"] is False
    assert prefs["includes"]["WX_ONLINE_CONFIG"] == "connections/wx_online.yaml"
    default = load("default.yaml")
    assert "WX_ONLINE_CONFIG" in default["connections"]["include"]


def test_fills_the_stores_and_every_reply_says_internet(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    p.poll()
    r = weather.station_reply("KORD", clock.t)
    assert r["source"] == "internet"
    # the reception state never claims FIS-B: the fetch is reported instead
    assert r["fisb"] is None
    assert r["internet"] == {"last_fetch": weather._iso(NOW), "fetching": True}
    kinds = {x["kind"]: x for x in r["products"]}
    assert set(kinds) == {"METAR", "TAF"}
    assert kinds["METAR"]["text"].startswith("METAR KORD 032051Z")
    assert kinds["METAR"]["state"] == "current"
    assert kinds["METAR"]["issued"] == "2026-12-03T20:51:00Z"
    # the SIGMETs, listed with every reply, no station
    assert len(r["area"]) == 3
    s = weather.station_list_reply(clock.t)
    assert s["source"] == "internet" and s["fisb"] is None
    assert {x["station"] for x in s["stations"]} >= {"KORD", "KATL", "KSWF"}
    n = nexrad.box_reply((34.0, -98.0, 36.0, -96.0), clock.t)
    assert n["source"] == "internet" and n["fisb"] is None
    assert n["internet"] == {"last_fetch": weather._iso(NOW), "fetching": True}
    drawn = [b for b in n["blocks"] if b["bins"] and set(b["bins"]) - {"0"}]
    assert {b["product"] for b in drawn} == {63, 64}
    assert all(b["observed"] == "2026-12-03T21:45:00Z" for b in n["blocks"])
    assert max(max(b["bins"]) for b in drawn) == "5"


def test_requests_name_the_software_only_and_the_image_by_its_time(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    p.poll()
    urls = [u for u, _h in opener.requests]
    assert urls == [awc.METARS, awc.TAFS, awc.PIREPS, awc.ADVISORIES,
                    radar.CURRENT_JSON, ARCHIVE]
    assert ARCHIVE.endswith("/2026/12/03/GIS/uscomp/n0q_202612032145.png")
    assert {h["User-agent"] for _u, h in opener.requests} == {"fix-gateway-wx_online"}


def test_polls_no_faster_than_the_products_update(clean_registry):
    p, opener, clock = make({"metar_s": 10, "radar_s": 60})
    assert p.feeds["metar"].period_s == 60
    assert p.radar_feed.period_s == 300
    p.worker_setup()
    p.poll()
    n = len(opener.requests)
    clock.advance(59)
    p.poll()
    assert len(opener.requests) == n
    clock.advance(1)
    p.poll()
    # the METAR feed, and nothing else, is due again
    assert [u for u, _h in opener.requests[n:]] == [awc.METARS]
    clock.advance(240)
    p.poll()
    # the radar time is asked again; the image it names is held, not fetched
    later = [u for u, _h in opener.requests[n + 1:]]
    assert radar.CURRENT_JSON in later and ARCHIVE not in later


def test_a_failed_fetch_keeps_what_is_held_until_it_ages_out(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    p.poll()
    opener.fail = True
    clock.advance(600)
    p.poll()
    assert p.feeds["metar"].failing and p.radar_feed.failing
    p.log.warning.assert_called()
    r = weather.station_reply("KORD", clock.t)
    # within two periods and a minute of the last success: still fetching
    assert r["internet"]["last_fetch"] == weather._iso(NOW)
    clock.advance(p.store.fresh_s)
    p.poll()
    r = weather.station_reply("KORD", clock.t)
    assert r["internet"] == {"last_fetch": weather._iso(NOW), "fetching": False}
    # the METAR observed 20:51 is old at 22:06, and never shown as current
    metar = [x for x in r["products"] if x["kind"] == "METAR"]
    assert [x["state"] for x in metar] == ["old"]
    # the radar picture held is gone 30 minutes after its image time
    n = nexrad.box_reply((34.0, -98.0, 36.0, -96.0), clock.t)
    assert n["blocks"] == [] and n["internet"]["fetching"] is False
    # and the store stays registered: the request is answered, not !005
    assert n is not None
    clock.advance(2 * 3600)
    p.poll()
    # the METAR is gone two hours after its observation; the TAF, valid to
    # 24Z tomorrow, stays
    kinds = [x["kind"] for x in weather.station_reply("KORD", clock.t)["products"]]
    assert kinds == ["TAF"]


def test_a_stale_image_is_not_stored(clean_registry):
    clock = Clock(VALID + nexrad.NEXRAD_OLD_S + 60)
    p, opener, clock = make(clock=clock)
    p.worker_setup()
    p.poll()
    assert p.radar_feed.failing
    assert p.radar_feed.last_ok is None
    assert ARCHIVE not in [u for u, _h in opener.requests]
    n = nexrad.box_reply((34.0, -98.0, 36.0, -96.0), clock.t)
    assert n["blocks"] == []
    assert n["internet"] == {"last_fetch": None, "fetching": False}


def test_a_held_image_that_stops_updating_is_a_failed_fetch(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    p.poll()
    assert not p.radar_feed.failing
    clock.advance(nexrad.NEXRAD_OLD_S)
    p.poll()
    # IEM still names the 21:45 image, now 35 minutes old
    assert p.radar_feed.failing
    assert nexrad.box_reply((34.0, -98.0, 36.0, -96.0), clock.t)["blocks"] == []


def test_an_unreadable_body_is_a_failed_fetch(clean_registry):
    bodies = recorded()
    import gzip
    bodies[awc.METARS] = gzip.compress(b"<html>down for maintenance</html>")
    p, opener, clock = make(bodies=bodies)
    p.worker_setup()
    p.poll()
    assert p.feeds["metar"].failing
    assert not p.feeds["taf"].failing
    # one feed failing: the store is not fetching
    assert weather.station_reply("KORD", clock.t)["internet"]["fetching"] is False


def test_not_modified_receives_the_held_products_again(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    p.poll()
    opener.not_modified = {awc.ADVISORIES}
    clock.advance(3000)
    p.poll()
    clock.advance(660)  # 22:51, 61 minutes after the first fetch
    p.poll()
    # the 304s refreshed the SIGMETs' last reception, so the 60-minute
    # retention has not dropped them; they are old by their valid time
    # (21:55) and kept marked old until 22:55
    held = [x for x, _s in p.store.stationless(clock.t)]
    assert len(held) == 3
    assert {x.last_rx for x in held} == {clock.t}
    assert {x.first_rx for x in held} == {NOW}
    sent = [h for u, h in opener.requests if u == awc.ADVISORIES]
    assert "If-none-match" in sent[-1]


def test_stop_unregisters(clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    assert weather._stores == [p.store] and nexrad._mosaics == [p.mosaic]
    p.stop()
    assert weather._stores == [] and nexrad._mosaics == []
    assert weather.station_reply("KORD", clock.t) is None


# --- retrying a failed fetch (WXNET3) ----------------------------------------


def _warnings(p):
    return [c.args[0] for c in p.log.warning.call_args_list]


def _box(clock):
    return nexrad.box_reply((34.0, -98.0, 36.0, -96.0), clock.t)


def _radar_tries(opener):
    return [u for u, _h in opener.requests].count(radar.CURRENT_JSON)


def test_a_failure_then_a_success_inside_the_period_keeps_fetching(clean_registry):
    p, opener, clock = make({"text": False})
    p.worker_setup()
    p.poll()
    clock.advance(300)
    opener.fail = {radar.CURRENT_JSON}
    p.poll()
    assert p.radar_feed.failing
    assert _warnings(p) == ["radar: fetch failed (no route to host); retrying in 15 s, "
                            "keeping what is held until it ages out"]
    opener.fail = set()
    clock.advance(14)
    p.poll()
    assert _radar_tries(opener) == 2
    clock.advance(1)
    p.poll()
    # tried again 15 s after the failure, not a period later
    assert _radar_tries(opener) == 3
    assert not p.radar_feed.failing
    assert _box(clock)["internet"] == {"last_fetch": weather._iso(clock.t), "fetching": True}
    assert _warnings(p)[1] == "radar: fetching again after 1 failed try, 315 s since the last success"
    assert p.radar_feed.retries == 1


def test_a_first_ever_failure_recovers_without_waiting_a_period(clean_registry):
    p, opener, clock = make({"text": False})
    opener.fail = {radar.CURRENT_JSON}
    p.worker_setup()
    p.poll()
    assert _box(clock)["internet"] == {"last_fetch": None, "fetching": False}
    opener.fail = set()
    clock.advance(15)
    p.poll()
    assert _box(clock)["internet"] == {"last_fetch": weather._iso(clock.t), "fetching": True}
    assert len(_box(clock)["blocks"]) > 0
    assert _warnings(p)[-1] == "radar: fetching after 1 failed try since the start"


def test_retries_stay_inside_the_period_and_never_follow_a_success(clean_registry):
    p, opener, clock = make({"text": False})
    opener.fail = True
    p.worker_setup()
    start = clock.mono
    tries = []
    for _ in range(700):
        if clock.mono - start == 315:
            opener.fail = set()
        n = _radar_tries(opener)
        p.poll()
        if _radar_tries(opener) > n:
            tries.append(clock.mono - start)
        clock.advance(1)
    # 15, 30 and 60 s after each failure, then the next period; after the
    # success at 315 s, a full period
    assert tries == [0, 15, 45, 105, 300, 315, 615]
    # one warning for the outage, one for the recovery
    assert len(_warnings(p)) == 2
    assert "retrying in 15 s" in _warnings(p)[0]


def test_a_short_period_keeps_only_the_retries_that_fit(clean_registry):
    p, opener, clock = make({"radar": False, "metar_s": 60})
    opener.fail = {awc.METARS}
    p.worker_setup()
    start = clock.mono
    tries = []
    for _ in range(130):
        n = [u for u, _h in opener.requests].count(awc.METARS)
        p.poll()
        if [u for u, _h in opener.requests].count(awc.METARS) > n:
            tries.append(clock.mono - start)
        clock.advance(1)
    # 45 + 60 s would start after the period ends: the next try is the period's
    assert tries == [0, 15, 45, 60, 75, 105, 120]


class AddressSocket:
    """A socket whose connect to IPv4 times out and to IPv6 has no route,
    as on the bench with a radar host ignoring a SYN."""

    def __init__(self, family, _kind, _proto):
        self.family = family

    def settimeout(self, _t):
        pass

    def close(self):
        pass

    def connect(self, _addr):
        if self.family == socket.AF_INET:
            raise TimeoutError("timed out")
        raise OSError(errno.ENETUNREACH, "Network is unreachable")


def _resolve(host, port, *_a):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", port)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::10", port, 0, 0))]


def test_an_ipv4_timeout_beside_an_unroutable_ipv6_reads_as_a_timeout(monkeypatch, clean_registry):
    monkeypatch.setattr(wx_online, "connect", functools.partial(
        wx_online.connect, resolve=_resolve, new_socket=AddressSocket))
    p, opener, clock = make({"text": False})
    # the shipped opener, down to the socket connects
    p.fetcher.opener = wx_online._urlopen
    p.worker_setup()
    p.poll()
    assert p.radar_feed.failing
    assert _warnings(p) == [
        "radar: fetch failed (timed out (tried 192.0.2.10: timed out; 2001:db8::10: "
        "[Errno 101] Network is unreachable)); retrying in 15 s, keeping what is held "
        "until it ages out"]


def test_a_host_with_no_route_at_all_reads_as_unreachable():
    def no_route(family, _kind, _proto):
        s = AddressSocket(family, _kind, _proto)
        s.connect = lambda _a: (_ for _ in ()).throw(
            OSError(errno.ENETUNREACH, "Network is unreachable"))
        return s

    with pytest.raises(wx_online.ConnectError) as e:
        wx_online.connect(("x", 443), 10, resolve=_resolve, new_socket=no_route)
    assert str(e.value).startswith("[Errno 101] Network is unreachable (tried 192.0.2.10:")


# --- one weather source per installation ------------------------------------


class FakeSocket:
    def bind(self, _addr):
        pass

    def settimeout(self, _t):
        pass

    def close(self):
        pass

    def recvfrom(self, _size):
        raise socket.timeout


def _stratux(monkeypatch):
    parent = MagicMock()
    parent.config = {"traffic": False, "status": False, "fisb": True}
    parent.status = {}
    monkeypatch.setattr(stratux.socket, "socket", lambda *_a: FakeSocket())
    return stratux.MainThread(parent), parent


def test_online_stays_idle_while_fisb_runs(monkeypatch, clean_registry):
    fisb_store = weather.WeatherStore()
    assert weather.register(fisb_store) is None
    p, opener, clock = make()
    p.worker_setup()
    assert p.refused == "fisb"
    assert not p.registered
    p.log.error.assert_called_once()
    assert "fisb" in p.log.error.call_args[0][0]
    assert p.status["State"] == "off: fisb weather source running"
    p.stopping.set()
    p.loop_body()
    assert opener.requests == []
    assert weather._stores == [fisb_store] and nexrad._mosaics == []
    assert weather.station_reply("KORD", clock.t)["source"] == "fisb"
    p.stop()
    assert weather._stores == [fisb_store]


def test_fisb_stays_off_while_online_runs(monkeypatch, clean_registry):
    p, opener, clock = make()
    p.worker_setup()
    thread, parent = _stratux(monkeypatch)
    loops = []

    def tick():
        loops.append(thread.weather)
        thread.getout = True

    thread.report_drops = tick
    thread.run()
    # FIS-B is off, the rest of the plugin ran, and the online store is the
    # only one registered
    assert loops == [None]
    assert thread.nexrad is None
    parent.log.error.assert_called_once()
    assert "internet" in parent.log.error.call_args[0][0]
    assert parent.status["FIS-B"] == "off: internet weather source running"
    assert weather._stores == [p.store] and nexrad._mosaics == [p.mosaic]
    p.stop()


def test_registry_refuses_a_second_source_but_not_a_second_store():
    a = weather.WeatherStore()
    b = weather.WeatherStore()
    c = weather.WeatherStore(source=weather.SOURCE_INTERNET)
    try:
        assert weather.register(a) is None
        assert weather.register(b) is None  # two receivers, one source
        assert weather.register(c) == "fisb"
        assert c not in weather._stores
    finally:
        weather.unregister(a)
        weather.unregister(b)
    assert weather.register(c) is None
    weather.unregister(c)
