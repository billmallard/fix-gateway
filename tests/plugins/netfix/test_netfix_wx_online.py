"""
The netfix weather requests answered from an internet store (WXNET1):
@xweather, @xstations and @xnexrad name the source and report the fetch, not
FIS-B reception.  Through a real netfix server and socket.
"""
import json
import time

import pytest

from fixgw.plugins.stratux import nexrad, weather


def _ask(sock, line):
    sock.sendall(line.encode())
    res = b""
    while not res.endswith(b"\n"):
        chunk = sock.recv(65536)
        if not chunk:
            break
        res += chunk
    assert res.endswith(b"\n"), res
    return res[:-1].decode()


@pytest.fixture
def internet():
    now = time.time()
    store = weather.WeatherStore(source=weather.SOURCE_INTERNET, fresh_s=660)
    obs = now - 600
    text = "METAR KORD %sZ 13005KT 10SM BKN250 15/10 A3002" % time.strftime(
        "%d%H%M", time.gmtime(obs))
    store.put([weather.metar_product("METAR", "KORD", text, obs, now - 30)])
    store.last_fetch = now - 30
    mosaic = nexrad.Mosaic(source=weather.SOURCE_INTERNET, fresh_s=660)
    # one regional block, 41.87-41.93N 88.0-87.2W (block row 628, column 340)
    number = 628 * nexrad.BLOCKS_PER_RING + 340
    north, west, height, width = nexrad.block_location(number, 0)
    block = nexrad.Block(63, number, 0, north, west, height, width, bytes([3]) * 128)
    assert mosaic.replace([block], now - 240, now - 30)
    mosaic.last_fetch = now - 30
    assert weather.register(store) is None
    nexrad.register(mosaic)
    yield now
    nexrad.unregister(mosaic)
    weather.unregister(store)


def test_weather_reply_says_internet(plugin, internet):
    line = _ask(plugin.sock, "@xweather;KORD\n")
    assert line.startswith("@xweather;KORD;")
    r = json.loads(line[len("@xweather;KORD;"):])
    assert r["source"] == "internet"
    assert r["fisb"] is None
    assert r["internet"]["fetching"] is True
    assert '"source":"internet"' in line and '"fisb":null' in line
    (p,) = r["products"]
    assert p["kind"] == "METAR" and p["state"] == "current"


def test_stations_reply_says_internet(plugin, internet):
    line = _ask(plugin.sock, "@xstations\n")
    r = json.loads(line[len("@xstations;"):])
    assert (r["source"], r["fisb"]) == ("internet", None)
    assert [s["station"] for s in r["stations"]] == ["KORD"]


def test_nexrad_reply_says_internet(plugin, internet):
    line = _ask(plugin.sock, "@xnexrad;41,-89,43,-86\n")
    r = json.loads(line[len("@xnexrad;41,-89,43,-86;"):])
    assert (r["source"], r["fisb"]) == ("internet", None)
    assert r["internet"]["fetching"] is True
    (b,) = r["blocks"]
    assert b["bins"] == "3" * 128 and b["state"] == "current"
