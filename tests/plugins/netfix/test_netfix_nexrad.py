"""
The netfix NEXRAD box request, @xnexrad;<south>,<west>,<north>,<east>
(AER-7012).

Every test goes through a real netfix server and socket.  The blocks are put
in a real Mosaic, dated from the real clock, because the server decides which
blocks are current at the moment it replies.  The last test runs the tg30
capture through the plugin's own decode.
"""
import calendar
import gzip
import json
import math
import os
import time
from collections import namedtuple

import pytest

from fixgw.plugins.stratux import fisb, nexrad, weather


def _ask(sock, line):
    """Send one request and return the one reply line, without its newline."""
    sock.sendall(line.encode())
    res = b""
    while not res.endswith(b"\n"):
        chunk = sock.recv(65536)
        if not chunk:  # the server closed the connection
            break
        res += chunk
    assert res.endswith(b"\n"), res[-200:]
    assert res.count(b"\n") == 1, res[-200:]
    return res[:-1].decode()


def _reply(sock, box):
    line = _ask(sock, "@xnexrad;%s\n" % box)
    prefix = "@xnexrad;%s;" % box
    assert line.startswith(prefix), line[:200]
    return json.loads(line[len(prefix):])


def _iso_t(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


@pytest.fixture
def mosaic():
    m = nexrad.Mosaic()
    nexrad.register(m)
    yield m
    nexrad.unregister(m)


BINS = bytes([0, 1, 2, 3, 4, 5, 6, 7] * 16)


def _number(lat, lon, scale=0):
    """The block number whose block holds lat, lon at scale."""
    step = nexrad.SCALES[scale]
    row = int(lat * 60 // nexrad.BLOCK_HEIGHT)
    col = int((lon % 360) * 60 // nexrad.BLOCK_WIDTH)
    # a block number names the block's north-west cell, step - 1 rows up
    row = row // step * step + step - 1
    col = col // step * step
    return row * nexrad.BLOCKS_PER_RING + col


def _put(mosaic, lat, lon, observed, rx=None, product=63, scale=0, bins=BINS):
    number = _number(lat, lon, scale)
    north, west, height, width = nexrad.block_location(number, scale)
    block = nexrad.Block(product, number, scale, north, west, height, width, bins)
    mosaic._put(block, observed, observed + 60 if rx is None else rx)
    return block


def test_no_mosaic_is_an_explicit_reply(plugin):
    assert nexrad._mosaics == []
    assert _ask(plugin.sock, "@xnexrad;37,-122,38,-121\n") == "@xnexrad;37,-122,38,-121!005"


def test_block_comes_back_with_every_field(plugin, mosaic):
    now = time.time()
    obs = now - 300
    block = _put(mosaic, 37.9, -121.3, obs, rx=obs + 90)
    before = time.time()
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert set(r) == {"box", "now", "source", "fisb", "internet", "sequence",
                      "max_blocks", "total", "held", "truncated", "blocks"}
    assert r["source"] == "fisb" and r["internet"] is None
    assert r["box"] == [37.0, -122.0, 38.0, -121.0]
    assert before - 1 <= _iso_t(r["now"]) <= time.time() + 1
    assert (r["total"], r["truncated"], r["max_blocks"]) == (1, False, nexrad.MAX_BLOCKS)
    (b,) = r["blocks"]
    assert set(b) == {"product", "block", "scale", "north", "south", "west", "east",
                      "observed", "first_received", "last_received", "state", "bins"}
    assert (b["product"], b["block"], b["scale"]) == (63, block.block_number, 0)
    # 48 arcminutes by 4, its north-west corner on the grid
    assert b["north"] == pytest.approx(block.north / 60.0, abs=1e-6)
    assert b["north"] - b["south"] == pytest.approx(4 / 60.0, abs=1e-6)
    assert b["east"] - b["west"] == pytest.approx(48 / 60.0, abs=1e-6)
    assert b["south"] <= 37.9 < b["north"] and b["west"] <= -121.3 < b["east"]
    assert b["observed"] == weather._iso(obs)
    assert b["first_received"] == b["last_received"] == weather._iso(obs + 90)
    assert b["state"] == "current"
    assert b["bins"] == "".join(str(v) for v in BINS)
    assert len(b["bins"]) == 128


def test_held_counts_every_current_block_in_the_box_or_not(plugin, mosaic):
    """WXD4b: held tells a display "no radar yet" from "no radar here"."""
    now = time.time()
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert (r["total"], r["held"]) == (0, 0)  # nothing received yet
    _put(mosaic, 37.5, -121.5, now - 60)
    _put(mosaic, 40.5, -121.5, now - 60)  # outside the box
    _put(mosaic, 37.5, -100.5, now - 60, product=64, scale=1, bins=None)
    _put(mosaic, 30.5, -90.5, now - nexrad.NEXRAD_OLD_S - 60)  # old, unpurged
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert (r["total"], r["held"]) == (1, 3)
    r = _reply(plugin.sock, "10,-10,11,-9")
    assert (r["total"], r["held"], r["blocks"]) == (0, 3, [])


def test_empty_block_has_null_bins(plugin, mosaic):
    _put(mosaic, 37.5, -121.5, time.time() - 60, bins=None)
    (b,) = _reply(plugin.sock, "37,-122,38,-121")["blocks"]
    assert b["bins"] is None


def test_only_blocks_in_the_box(plugin, mosaic):
    now = time.time()
    inside = _put(mosaic, 37.5, -121.5, now - 60)
    _put(mosaic, 40.5, -121.5, now - 60)  # north of the box
    _put(mosaic, 37.5, -100.5, now - 60)  # east of it
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert [b["block"] for b in r["blocks"]] == [inside.block_number]
    assert r["total"] == 1


def test_block_overlapping_the_edge_is_in_and_one_touching_it_is_not(plugin, mosaic):
    now = time.time()
    # A CONUS block is 4 degrees by 20 arcminutes: one that starts west of
    # the box still has rain inside it.
    big = _put(mosaic, 37.5, -123.5, now - 60, product=64, scale=1)
    b_west = big.west / 60.0
    b_east = (big.west + big.width) / 60.0
    assert b_west < -122 < b_east
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert [b["block"] for b in r["blocks"]] == [big.block_number]
    # a box whose west edge is the block's east edge shares no area with it
    r = _reply(plugin.sock, "37,%g,38,%g" % (b_east, b_east + 1))
    assert r["blocks"] == []


def test_old_block_is_never_returned_even_before_the_purge(plugin, mosaic):
    now = time.time()
    fresh = _put(mosaic, 37.5, -121.5, now - 29 * 60)
    _put(mosaic, 37.7, -121.5, now - 31 * 60)  # past the 30-minute expiry
    assert len(mosaic.cells) == 2  # the purge has not run
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert [b["block"] for b in r["blocks"]] == [fresh.block_number]
    assert r["total"] == 1 and r["truncated"] is False


def test_capped_reply_says_it_is_truncated(plugin, mosaic):
    # one more block than the cap, every one in the box
    now = time.time()
    n = nexrad.MAX_BLOCKS + 1
    for k in range(n):
        row, col = divmod(k, 60)  # 120W to 72W, 30N up
        number = (int(30 * 60 // 4) + row) * nexrad.BLOCKS_PER_RING + (nexrad.BLOCKS_PER_RING - 150 + col)
        north, west, height, width = nexrad.block_location(number, 0)
        mosaic._put(nexrad.Block(63, number, 0, north, west, height, width, BINS), now - 60, now)
    assert len(mosaic.cells) == n
    line = _ask(plugin.sock, "@xnexrad;20,-130,60,-60\n")
    r = json.loads(line[len("@xnexrad;20,-130,60,-60;"):])
    assert r["total"] == n
    assert r["truncated"] is True
    assert r["max_blocks"] == nexrad.MAX_BLOCKS
    assert len(r["blocks"]) == nexrad.MAX_BLOCKS
    assert len({b["block"] for b in r["blocks"]}) == nexrad.MAX_BLOCKS
    # the size the cap is sized by: under 400 bytes a block
    assert len(line) / nexrad.MAX_BLOCKS < 400, len(line)


def test_at_the_cap_nothing_is_truncated(plugin, mosaic, monkeypatch):
    monkeypatch.setattr(nexrad, "MAX_BLOCKS", 3)
    now = time.time()
    for lat in (37.1, 37.3, 37.5):
        _put(mosaic, lat, -121.5, now - 60)
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert (r["total"], r["truncated"], len(r["blocks"])) == (3, False, 3)
    _put(mosaic, 37.7, -121.5, now - 60)
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert (r["total"], r["truncated"], len(r["blocks"]), r["max_blocks"]) == (4, True, 3, 3)


def test_a_cut_keeps_the_blocks_nearest_the_centre(plugin, mosaic, monkeypatch):
    monkeypatch.setattr(nexrad, "MAX_BLOCKS", 2)
    now = time.time()
    far_s = _put(mosaic, 30.1, -121.5, now - 60)
    near = _put(mosaic, 35.0, -121.5, now - 60)
    next_ = _put(mosaic, 36.0, -121.5, now - 60)
    far_n = _put(mosaic, 39.9, -121.5, now - 60)
    r = _reply(plugin.sock, "30,-122,40,-121")
    assert [b["block"] for b in r["blocks"]] == [near.block_number, next_.block_number]
    assert far_s.block_number not in [b["block"] for b in r["blocks"]]
    assert far_n.block_number not in [b["block"] for b in r["blocks"]]


def test_box_across_the_180th_meridian(plugin, mosaic):
    now = time.time()
    east = _put(mosaic, 20.5, 179.5, now - 60)
    west = _put(mosaic, 20.5, -179.5, now - 60)
    _put(mosaic, 20.5, 170.0, now - 60)
    r = _reply(plugin.sock, "20,179,21,-179")
    assert sorted(b["block"] for b in r["blocks"]) == sorted([east.block_number, west.block_number])


def test_both_products_come_back(plugin, mosaic):
    now = time.time()
    _put(mosaic, 37.5, -121.5, now - 60, product=63, scale=0)
    _put(mosaic, 37.5, -121.5, now - 60, product=64, scale=1)
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert sorted(b["product"] for b in r["blocks"]) == [63, 64]


def test_sequence_moves_with_the_picture_and_not_with_a_resend(plugin, mosaic):
    now = time.time()
    _put(mosaic, 37.5, -121.5, now - 120, rx=now - 100)
    s1 = _reply(plugin.sock, "37,-122,38,-121")["sequence"]
    assert _reply(plugin.sock, "37,-122,38,-121")["sequence"] == s1
    # the same block from the same image again: the picture is unchanged
    _put(mosaic, 37.5, -121.5, now - 120, rx=now - 50)
    assert _reply(plugin.sock, "37,-122,38,-121")["sequence"] == s1
    # a newer image changes it, and so does a purge that drops a block
    _put(mosaic, 37.5, -121.5, now - 60)
    s2 = _reply(plugin.sock, "37,-122,38,-121")["sequence"]
    assert s2 != s1
    _put(mosaic, 37.7, -121.5, now - 31 * 60)
    s3 = _reply(plugin.sock, "37,-122,38,-121")["sequence"]
    mosaic.purge(now)
    assert _reply(plugin.sock, "37,-122,38,-121")["sequence"] != s3


Uplink = namedtuple("Uplink", ["apdus"])


@pytest.mark.parametrize("age,receiving", [(0, True), (25, True), (35, False)])
def test_reception_state(plugin, mosaic, age, receiving):
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert r["fisb"] == {"last_uplink": None, "receiving": False}
    rx = time.time() - age
    mosaic.ingest(Uplink([]), rx)
    r = _reply(plugin.sock, "37,-122,38,-121")
    assert r["fisb"] == {"last_uplink": weather._iso(rx), "receiving": receiving}


@pytest.mark.parametrize("box", [
    "",
    "37,-122,38",
    "37,-122,38,-121,5",
    "38,-122,37,-121",  # south above north
    "37,-122,37,-121",  # no height
    "37,-122,38,-122",  # no width
    "-91,-122,38,-121",
    "37,-122,91,-121",
    "37,-181,38,-121",
    "37,-122,38,181",
    "37,x,38,-121",
    "nan,-122,38,-121",
    "37,-inf,38,-121",
])
def test_bad_box_is_refused(plugin, mosaic, box):
    assert _ask(plugin.sock, "@xnexrad;%s\n" % box) == "@xnexrad;%s!003" % box


def test_bare_command_is_refused(plugin, mosaic):
    assert _ask(plugin.sock, "@xnexrad\n") == "@xnexrad;!003"


def test_weather_request_is_unchanged(plugin, mosaic):
    # the NEXRAD mosaic is not a weather store: @xweather still has none
    assert _ask(plugin.sock, "@xweather;KSCK\n") == "@xweather;KSCK!005"


def test_tg30_capture_through_the_decode(plugin, mosaic):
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
            mosaic.ingest(uplink, rx)
    current = mosaic.current(rx)
    assert current
    # a box round all of it, at the capture's own time
    r = nexrad.box_reply((20.0, -130.0, 55.0, -60.0), rx)
    assert r["total"] == len(current) and r["truncated"] is False
    assert r["fisb"] == {"last_uplink": weather._iso(rx), "receiving": True}
    by_key = {(c.block.product_id, c.block.block_number): c for c, _age in current}
    for b in r["blocks"]:
        c = by_key[(b["product"], b["block"])]
        assert b["observed"] == weather._iso(c.observed)
        if c.block.bins is None:
            assert b["bins"] is None
        else:
            assert [int(ch) for ch in b["bins"]] == list(c.block.bins)
        # each block's centre lies inside its own reported edges
        lat, lon = nexrad.bin_center(c.block, 0)
        assert b["south"] < lat < b["north"] and b["west"] < lon < b["east"]
    # the reply is nearest the box's centre first
    box_m = nexrad._box_minutes((20.0, -130.0, 55.0, -60.0))
    d = [nexrad._distance(by_key[(b["product"], b["block"])].block, box_m) for b in r["blocks"]]
    assert d == sorted(d)
    # half an hour after the newest image nothing is current
    newest = max(c.observed for c, _ in current)
    gone = nexrad.box_reply((20.0, -130.0, 55.0, -60.0), newest + nexrad.NEXRAD_OLD_S)
    assert (gone["total"], gone["blocks"], gone["truncated"]) == (0, [], False)
    assert math.isfinite(r["sequence"])
