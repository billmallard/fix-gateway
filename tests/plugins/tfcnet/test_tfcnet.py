"""The tfcnet plugin (TFCNET2, AER-8760): synthetic readsb responses
(data/readsb_synthetic.json) through the stratux TrafficWriter into the
real database's traffic source slot 2 (TFCNET4), dead reckoning on a fake
clock, liveness against a slow local HTTP server, and the one-source-per-
slot refusal.
"""

import http.server
import json
import os
import threading
import time
import urllib.error

import pytest
import yaml

import fixgw.plugins.stratux as stratux
import fixgw.plugins.tfcnet as tfcnet
from fixgw import autopilot, geo
from fixgw.plugins.stratux import traffic
from fixgw.plugins.stratux.traffic import TrafficWriter
from tests.waiting import wait_until

# tfcnet's traffic source slot, TFS2 by default (TFCNET4).
def S(key):
    return traffic.slot_key(2, key)


DATA = os.path.join(os.path.dirname(__file__), "data", "readsb_synthetic.json")
CONFIG = "src/fixgw/config"


@pytest.fixture(scope="module")
def responses():
    with open(DATA) as f:
        return json.load(f)


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make(database, clock=None, **config):
    p = tfcnet.Plugin("tfcnet", config, {})
    if clock is not None:
        p.monotonic = clock
        if p.writer is not None:  # built on the real clock
            p.writer.last_heartbeat = p.writer.next_tick = clock()
    return p


def set_position(database, lat, lon):
    database.write("LAT", lat)
    database.write("LONG", lon)


def server_s(response):
    return response["now"] / 1000.0


def deliver(p, response, rx, delay=0.5):
    """A poll's outcome as the poll thread queues it: received at
    monotonic rx, delay seconds after the provider stamped it."""
    p.results.put((rx, server_s(response) + delay, response, None))


def slots(database):
    """{address: slot n} for every occupied slot."""
    out = {}
    for n in range(1, 33):
        tgt = database.read(S("TFC%dTGT" % n))[0]
        if tgt != -1:
            out[tgt & 0xFFFFFF] = n
    return out


def field(database, n, f):
    return database.read(S("TFC%d%s" % (n, f)))


# --- shipping ----------------------------------------------------------------


def test_it_ships_off_and_loads_after_stratux():
    with open(os.path.join(CONFIG, "connections/tfcnet.yaml")) as f:
        conn = yaml.safe_load(f)["tfcnet"]
    assert conn["load"] == "TFCNET" and conn["module"] == "fixgw.plugins.tfcnet"
    assert conn["provider"] == "adsb.fi"
    with open(os.path.join(CONFIG, "preferences.yaml")) as f:
        prefs = yaml.safe_load(f)
    assert prefs["enabled"]["TFCNET"] is False
    assert prefs["includes"]["TFCNET_CONFIG"] == "connections/tfcnet.yaml"
    with open(os.path.join(CONFIG, "default.yaml")) as f:
        include = yaml.safe_load(f)["connections"]["include"]
    # The traffic block goes to the source that loads first: a receiver.
    assert include.index("STRATUX_CONFIG") < include.index("TFCNET_CONFIG")


def test_the_shipped_config_constructs(database):
    with open(os.path.join(CONFIG, "connections/tfcnet.yaml")) as f:
        conn = yaml.safe_load(f)["tfcnet"]
    p = make(database, **conn)
    assert p.writer is not None and p.provider == "adsb.fi"
    assert p.period_s == 2.0 and p.radius_nm == 40 and p.dr_max_s == 6.0
    assert p.url.startswith("https://opendata.adsb.fi/api/v3/lat/")
    assert p.writer.heartbeat_timeout == 7.0
    p.stop()


# --- one traffic source ---------------------------------------------------------


def stratux_plugin(**config):
    return stratux.Plugin("stratux", dict({"host": "127.0.0.1", "port": 0}, **config), {})


def test_it_runs_beside_stratux_traffic_each_on_its_own_slot(database):
    # The receiver on slot 1, the internet on slot 2: compute's traffic
    # select chooses between them (TFCNET4).
    s = stratux_plugin()
    assert s.thread.traffic is not None and s.thread.traffic.prefix == "TFS1_"
    p = make(database)
    assert p.writer is not None and p.writer.prefix == "TFS2_"
    assert p.status["Slot"] == 2
    p.stop()
    s.thread.s.close()


def test_startup_refuses_it_on_a_slot_another_source_holds(database, caplog):
    s = stratux_plugin(traffic_slot=2)
    assert s.thread.traffic is not None
    p = make(database)
    assert p.writer is None
    assert p.status["State"] == "off: traffic slot 2 is already stratux's"
    assert any("traffic slot 2 is already stratux's; not polling" in r.getMessage()
               for r in caplog.records if r.levelname == "ERROR")
    # it runs, idle: nothing polled, nothing written
    p.run()
    time.sleep(0.6)
    p.stop()
    assert p.poller is None
    assert database.read(S("TFCSRC"))[0] == 0
    s.thread.s.close()


def test_a_stratux_loaded_after_it_on_its_slot_writes_no_traffic(database):
    p = make(database)
    s = stratux_plugin(traffic_slot=2)
    assert s.thread.traffic is None
    assert s.status["Traffic"] == "off: traffic slot 2 is already tfcnet's"
    s.thread.s.close()
    # released at stop: a later load gets it
    p.stop()
    assert traffic.claim("stratux", object(), 2) is None


def test_a_second_instance_of_one_plugin_is_refused_its_slot(database):
    # Two stratux connections both left on traffic_slot 1 would be two
    # TrafficWriters allocating targets in the same TFS1 keys: the claim is
    # by holder, as a position slot's is.
    a, b = object(), object()
    assert traffic.claim("stratux", a, 1) is None
    assert traffic.claim("stratux", b, 1) == "stratux"
    assert traffic.claim("stratux", a, 1) is None   # the holder again: still its
    traffic.release(a)
    assert traffic.claim("stratux", b, 1) is None
    traffic.release(b)
    s1, s2 = stratux_plugin(), stratux_plugin()
    try:
        assert s1.thread.traffic is not None and s2.thread.traffic is None
        assert s2.status["Traffic"] == "off: traffic slot 1 is already stratux's"
    finally:
        s1.thread.s.close()
        s2.thread.s.close()


def test_the_demo_keeps_slot_1_while_it_runs(database):
    make(database)
    assert traffic.claim("demo", object(), 2) == "tfcnet"
    assert traffic.claim("demo", object(), 1) is None


@pytest.mark.parametrize("value", [0, 3, "2", True])
def test_a_bad_traffic_slot_leaves_it_off(database, value):
    p = make(database, traffic_slot=value)
    assert p.writer is None and p.status["State"] == "off: bad traffic_slot"


# --- the block -----------------------------------------------------------------


def test_a_poll_fills_the_block(database, responses):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6367, -84.4281)
    # f00002's position is 5.8 s old in the snapshot: received 0.1 s after
    # it was stamped, it is inside dr_max (6 s); 0.5 s after, it is not.
    deliver(p, responses["atl"], clock.t, delay=0.1)
    p.step()
    occupied = slots(database)
    assert set(occupied) == {0xF00001, 0xF00002, 0xF00003}
    n = occupied[0xF00001]
    assert field(database, n, "CS")[0] == "TEST01"
    assert field(database, n, "ALT")[0] == 4650.0 and not field(database, n, "ALT")[3]
    assert field(database, n, "TTYP")[0] == 1
    n = occupied[0xF00002]
    assert field(database, n, "ALT")[3] and not field(database, n, "AIR")[0]
    assert field(database, n, "TRK")[3]  # no track: dashed, dir not used
    assert database.read(S("TFCCOUNT"))[0] == 3 and not database.read(S("TFCCOUNT"))[4]
    assert database.read(S("TFCSRC"))[0] == 2
    assert p.status["Aircraft in last poll"] == 3
    # every write is tfcnet's, though the TrafficWriter made it
    w = database.writers()
    assert w[S("TFCCOUNT")] == ["tfcnet"] and w[S("TFCSRC")] == ["tfcnet"]
    assert w[S("TFC%dTGT" % n)] == ["tfcnet"]
    p.stop()


def test_the_snapshot_age_counts_toward_dr_max(database, responses):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6367, -84.4281)
    deliver(p, responses["atl"], clock.t, delay=0.5)
    p.step()
    assert set(slots(database)) == {0xF00001, 0xF00003}
    p.stop()


def test_a_position_older_than_dr_max_is_never_slotted(database, responses):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 32.90, -97.04)
    a = responses["dfw"]["ac"][0]
    assert a["seen_pos"] > 6  # 54 s: a parked airliner the feeders lost
    deliver(p, responses["dfw"], clock.t)
    p.step()
    assert slots(database) == {}
    p.stop()


def test_ownship_is_filtered_by_its_address(database, responses):
    clock = FakeClock()
    p = make(database, clock, ownship_address="F00001")
    set_position(database, 33.6367, -84.4281)
    deliver(p, responses["atl"], clock.t, delay=0.1)
    p.step()
    assert 0xF00001 not in slots(database) and len(slots(database)) == 2
    p.stop()


def test_dead_reckoning_moves_each_target_once_a_second_then_lets_it_go(database, responses):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6367, -84.4281)
    a = [x for x in responses["atl"]["ac"] if x["hex"] == "f00001"][0]
    deliver(p, responses["atl"], clock.t, delay=0.5)
    p.step()
    n = slots(database)[0xF00001]
    age0 = 0.5 + a["seen_pos"]  # snapshot age plus the position's age in it
    seen = []
    tgt_writes = []
    database.callback_add(
        "t", S("TFC%dTGT" % n),
        lambda k, v, u: tgt_writes.append(clock.t) if v[0] != -1 else None, None)
    for step in range(1, 17):
        clock.t += 1.0
        # polls keep succeeding with nothing newer for it: the source is
        # live, so only dead reckoning decides
        p.writer.heartbeat()
        p.step()
        lat, lon = field(database, n, "LAT")[0], field(database, n, "LON")[0]
        seen.append((clock.t, lat, lon, field(database, n, "EXTR")[0]))
    # while fresh, each write is the position projected to that second
    for t, lat, lon, extr in seen:
        age = t - 1000.0 + age0
        if age > 6.0:
            break
        moved = geo.distance_nm(a["lat"], a["lon"], lat, lon)
        assert moved == pytest.approx(a["gs"] * age / 3600.0, rel=1e-4)
        assert extr is (age > 1.0)
    # past dr_max (6 s) it is no longer re-reported
    last = max(t for t in tgt_writes)
    assert last - 1000.0 + age0 <= 6.0 < last + 1.0 - 1000.0 + age0
    # and the writer evicts it evict_s (10 s) after the last report
    assert 0xF00001 not in slots(database)
    assert seen[-1][0] - last >= 10.0
    p.stop()


def test_a_newer_poll_replaces_an_older_position_never_the_reverse(database, responses):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6367, -84.4281)
    r1 = json.loads(json.dumps(responses["atl"]))
    deliver(p, r1, clock.t)
    p.step()
    held = p.targets[0xF00001].pos_time
    # a later response that carries an older position for the same aircraft
    r2 = json.loads(json.dumps(r1))
    for x in r2["ac"]:
        x["seen_pos"] += 3.0
    clock.t += 1.0
    deliver(p, r2, clock.t, delay=0.5 + 1.0)
    p.step()
    assert p.targets[0xF00001].pos_time == held
    p.stop()


def test_a_host_clock_that_is_not_set_is_logged_once_and_ages_come_from_seen_pos(
        database, responses, caplog):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6367, -84.4281)
    deliver(p, responses["atl"], clock.t, delay=-3600.0)
    deliver(p, responses["atl"], clock.t, delay=-3600.0)
    p.step()
    a = [x for x in responses["atl"]["ac"] if x["hex"] == "f00001"][0]
    assert p.targets[0xF00001].pos_time == pytest.approx(clock.t - a["seen_pos"])
    assert sum("clock is" in r.getMessage() for r in caplog.records) == 1
    p.stop()


# --- liveness ------------------------------------------------------------------


def test_three_missed_polls_and_a_second_fail_the_source(database, responses):
    clock = FakeClock()
    p = make(database, clock)  # adsb.fi, 2 s: fails past 7 s
    set_position(database, 33.6367, -84.4281)
    deliver(p, responses["atl"], clock.t)
    p.step()
    start = clock.t
    for _ in range(18):
        clock.t += 0.5
        p.step()
        failed = database.read(S("TFCCOUNT"))[4]
        # the writer ticks once a second, so the fail lands in (7 s, 8 s]
        if clock.t - start <= 7.0:
            assert not failed, clock.t - start
        elif clock.t - start >= 8.0:
            assert failed, clock.t - start
    n = slots(database).get(0xF00003)
    p.results.put((clock.t, server_s(responses["atl"]), None, tfcnet.FetchError("HTTP 503")))
    p.step()
    assert database.read(S("TFCCOUNT"))[4]
    assert p.status["Failed polls"] == 1
    # the next good poll clears it
    deliver(p, responses["atl"], clock.t)
    clock.t += 1.0
    p.step()
    assert not database.read(S("TFCCOUNT"))[4]
    assert n is not None
    p.stop()


def test_an_unreadable_body_is_a_failed_poll(database):
    clock = FakeClock()
    p = make(database, clock)
    set_position(database, 33.6, -84.4)
    p.results.put((clock.t, 0.0, {"message": "rate limited"}, None))
    p.step()
    assert p.status["Failed polls"] == 1 and p.failing
    p.stop()


class Server:
    """A readsb point query on 127.0.0.1 whose answer and delay can change."""

    def __init__(self, body):
        self.body = body
        self.delay = 0.0
        self.requests = []
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                server.requests.append((time.monotonic(), self.path, dict(self.headers)))
                time.sleep(server.delay)
                b = json.dumps(dict(server.body, now=time.time() * 1000.0)).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers()
                    self.wfile.write(b)
                except OSError:
                    pass  # the client gave up first

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = "http://127.0.0.1:%d/v2/point/{lat}/{lon}/{nm}" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def live_body(responses):
    """The Atlanta response with its positions fresh (seen_pos 0.2 s)."""
    body = json.loads(json.dumps(responses["atl"]))
    for a in body["ac"]:
        a["seen_pos"] = 0.2
    return body


class Ownship:
    """A position source: LAT/LONG rewritten every 0.2 s, inside their tol."""

    def __init__(self, database, lat, lon):
        self.done = threading.Event()

        def keep():
            while not self.done.is_set():
                set_position(database, lat, lon)
                self.done.wait(0.2)

        threading.Thread(target=keep, daemon=True).start()

    def stop(self):
        self.done.set()


def test_liveness_on_a_slow_server(database, responses):
    srv = Server(live_body(responses))
    own = Ownship(database, 33.6367, -84.4281)
    wait_until(lambda: not database.read("LAT")[2] and database.read("LAT")[0] != 0)
    # 1 s polls: the source fails 4 s after the last good one
    p = make(database, url=srv.url, period_s=1, timeout_s=0.8)
    count = []
    database.callback_add("t", S("TFCCOUNT"), lambda k, v, u: count.append((time.monotonic(), v[4])), None)
    p.run()
    try:
        wait_until(lambda: database.read(S("TFCCOUNT"))[0] == 3, timeout=10,
                   message="the first poll's targets")
        assert not database.read(S("TFCCOUNT"))[4] and database.read(S("TFCSRC"))[0] == 2
        assert srv.requests[0][1].startswith("/v2/point/33.6367/-84.4281/40")
        assert srv.requests[0][2]["User-Agent"] == "fix-gateway-tfcnet"

        # The server now answers after 3 s, past the 0.8 s timeout: every
        # poll fails, and the source is failed about 4 s after the last
        # good poll.
        srv.delay = 3.0
        slow_at = time.monotonic()
        wait_until(lambda: database.read(S("TFCCOUNT"))[4], timeout=10,
                   message="the source failed")
        failed_at = time.monotonic()
        assert 3.0 < failed_at - slow_at < 7.0
        # The writes did not wait for the server: TFCCOUNT went on once a
        # second while the requests hung.
        during = [t for t, _ in count if slow_at <= t <= failed_at]
        assert len(during) >= int(failed_at - slow_at) - 1
        assert p.status["Failed polls"] >= 1

        # Slow but inside the timeout and the liveness window: a 2.5 s
        # answer to a 1 s poll, with a 5 s timeout, keeps the source live.
        srv.delay = 2.5
        p.fetch.timeout_s = 5.0
        wait_until(lambda: not database.read(S("TFCCOUNT"))[4], timeout=10,
                   message="the source live again")
        back = time.monotonic()
        time.sleep(6.0)
        after = [(t, f) for t, f in count if t > back + 0.1]
        assert after and not any(f for t, f in after)
        # and the hung requests never held a write up: TFCCOUNT once a
        # second throughout
        times = [t for t, _ in count if t >= slow_at]
        assert max(b - a for a, b in zip(times, times[1:])) < 1.6
    finally:
        p.stop()
        own.stop()
        srv.close()


def test_no_position_no_poll(database):
    calls = []
    p = make(database)
    p.fetch = lambda url: calls.append(url)
    assert p.poll_once() == 2.0 and calls == []
    set_position(database, 35.966, -83.265)
    p.step()
    p.poll_once()
    assert calls == ["https://opendata.adsb.fi/api/v3/lat/35.9660/lon/-83.2650/dist/40"]
    # a position gone old or bad stops it again
    database.get_raw_item("LAT").bad = True
    p.step()
    assert p.centre is None and p.status["State"] == "waiting for a position"
    p.stop()


def test_retry_after_holds_the_next_poll(database):
    p = make(database)
    set_position(database, 35.0, -83.0)
    p.step()

    def refuse(url):
        raise tfcnet.FetchError("HTTP 429", retry_after=30.0)

    p.fetch = refuse
    assert p.poll_once() == 30.0
    p.stop()


# --- providers -----------------------------------------------------------------


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(seen, body=b'{"now": 1, "ac": []}', error=None):
    def opener(request, timeout):
        seen.append((request.full_url, dict(request.header_items()), timeout))
        if error is not None:
            raise error
        return FakeResponse(body)

    return opener


def test_adsb_lol_is_slow_without_a_key_and_sends_one_in_x_api_key(database, caplog):
    p = make(database, provider="adsb.lol", period_s=2)
    assert p.period_s == 173.0  # 500 requests a day
    assert any("faster than adsb.lol allows without a key" in r.getMessage()
               for r in caplog.records)
    p.stop()
    autopilot.release_all()
    p = make(database, provider="adsb.lol", api_key="k-123")
    assert p.period_s == 12.0
    seen = []
    p.fetch.opener = opener_for(seen)
    p.fetch(p.url.format(lat=35.0, lon=-83.0, nm=40))
    url, headers, _ = seen[0]
    assert url == "https://api.adsb.lol/v2/point/35.0000/-83.0000/40"
    assert headers["X-api-key"] == "k-123"
    p.stop()


def test_adsb_fi_takes_no_key(database, caplog):
    p = make(database, api_key="k-123")
    seen = []
    p.fetch.opener = opener_for(seen)
    p.fetch(p.url.format(lat=35.0, lon=-83.0, nm=40))
    assert "X-api-key" not in seen[0][1]
    assert any("adsb.fi takes no key" in r.getMessage() for r in caplog.records)
    p.stop()


def test_a_bad_provider_or_url_leaves_it_off(database):
    p = make(database, provider="opensky")
    assert p.writer is None and p.status["State"] == "off: unknown provider opensky"
    p = make(database, url="https://example.invalid/{lat}/{lon}/{radius}")
    assert p.writer is None and p.status["State"] == "off: bad url"
    # neither took its slot
    assert traffic.claim("stratux", object(), 2) is None


def test_the_radius_and_period_are_bounded(database):
    p = make(database, radius_nm=900, period_s=0.1)
    assert p.radius_nm == 250 and p.period_s == 1.0
    p.stop()


def test_http_errors_and_bad_bodies_raise_fetch_error():
    import email.message

    f = tfcnet.Fetcher(1.0)
    headers = email.message.Message()
    headers["Retry-After"] = "20"
    f.opener = opener_for([], error=urllib.error.HTTPError("u", 429, "too many", headers, None))
    with pytest.raises(tfcnet.FetchError) as e:
        f("http://x/")
    assert e.value.retry_after == 20.0 and "429" in str(e.value)
    f.opener = opener_for([], body=b"<html>")
    with pytest.raises(tfcnet.FetchError):
        f("http://x/")
    f.opener = opener_for([], error=urllib.error.URLError("no route"))
    with pytest.raises(tfcnet.FetchError):
        f("http://x/")


# --- the shared writer ---------------------------------------------------------


def test_the_writer_says_receiver_unless_told_otherwise(database):
    w = TrafficWriter(database.get_raw_item, None)
    w.tick()
    assert database.read("TFCSRC")[0] == 1


def test_the_liveness_timeout_and_its_name_are_the_drivers(database, caplog):
    import logging

    clock = FakeClock()
    w = TrafficWriter(database.get_raw_item, logging.getLogger("t"), clock=clock,
                      heartbeat_timeout=7.0, liveness="successful traffic poll")
    clock.t += 6.9
    w.tick()
    assert not database.read("TFCCOUNT")[4]
    clock.t += 1.0
    w.tick()
    assert database.read("TFCCOUNT")[4]
    assert any("no successful traffic poll for 8 s" in r.getMessage() for r in caplog.records)
