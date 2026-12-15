"""The IEM radar mosaic cut into FIS-B NEXRAD blocks (WXNET1)."""

import calendar
import os
import struct
import zlib

import numpy as np
import pytest

from fixgw.plugins.stratux import nexrad
from fixgw.plugins.wx_online import radar
from tests.plugins.wx_online import png

DATA = os.path.join(os.path.dirname(__file__), "data")
REG, CONUS = nexrad.PRODUCT_REGIONAL, nexrad.PRODUCT_CONUS


def index_of(dbz):
    """The IEM pixel value of a reflectivity."""
    return int(round(dbz * 2 + 65))


# --- levels ------------------------------------------------------------------


@pytest.mark.parametrize("dbz, regional, conus", [
    (-32.0, 0, 1), (4.5, 0, 1), (5.0, 1, 1), (19.5, 1, 1), (20.0, 2, 2),
    (29.5, 2, 2), (30.0, 3, 3), (39.5, 3, 3), (40.0, 4, 4), (44.5, 4, 4),
    (45.0, 5, 5), (49.5, 5, 5), (50.0, 6, 6), (54.5, 6, 6), (55.0, 7, 7),
    (95.0, 7, 7),
])
def test_levels_are_the_fisb_decoders_bands(dbz, regional, conus):
    v = index_of(dbz)
    assert radar.dbz_of_index(v) == dbz
    assert radar.LEVELS[REG][v] == regional
    assert radar.LEVELS[CONUS][v] == conus


def test_missing_is_level_zero_in_both_products():
    assert radar.dbz_of_index(0) is None
    assert radar.LEVELS[REG][0] == 0
    assert radar.LEVELS[CONUS][0] == 0  # CONUS 0: no data


# --- geometry ----------------------------------------------------------------

STEP = 0.005


def _image(rows, cols, hot=(), west=-100.0, north=40.0):
    """A blank image with pixels set: hot is [(lat, lon, value)]."""
    pixels = np.zeros((rows, cols), dtype=np.uint8)
    for lat, lon, value in hot:
        r = int((north - lat) / STEP)
        c = int((lon - west) / STEP)
        pixels[r, c] = value
    return pixels


def _centre(lat, lon, west=-100.0, north=40.0):
    r = int((north - lat) / STEP)
    c = int((lon - west) / STEP)
    return north - (r + 0.5) * STEP, west + (c + 0.5) * STEP


def _with_bins(blocks, product):
    return [b for b in blocks if b.product_id == product and b.bins is not None
            and any(b.bins)]


def test_one_hot_pixel_lands_in_its_own_bin_in_both_products():
    lat, lon = 38.71, -98.37
    blocks = radar.cut(_image(600, 1200, [(lat, lon, index_of(45.0))]),
                       -100.0, 40.0, STEP)
    plat, plon = _centre(lat, lon)
    for product, half_h, half_w, scale in ((REG, 0.5, 0.75, 0), (CONUS, 2.5, 3.75, 1)):
        (b,) = _with_bins(blocks, product)
        assert b.scale == scale
        # placed exactly as the decoder places a received block
        assert nexrad.block_location(b.block_number, b.scale) == (
            b.north, b.west, b.height, b.width)
        hot = [i for i, v in enumerate(b.bins) if v]
        assert len(hot) == 1
        assert b.bins[hot[0]] == 5
        blat, blon = nexrad.bin_center(b, hot[0])
        assert abs(blat - plat) <= half_h / 60.0
        assert abs(blon - plon) <= half_w / 60.0


def test_regional_blocks_go_only_where_the_conus_picture_draws():
    lat, lon = 38.71, -98.37
    blocks = radar.cut(_image(600, 1200, [(lat, lon, index_of(45.0))]),
                       -100.0, 40.0, STEP)
    regional = [b for b in blocks if b.product_id == REG]
    # the hot CONUS bin (7.5' x 5') covers at most two block rows of one
    # block column; the other blocks it touches are sent empty
    assert 1 <= len(regional) <= 4
    assert sum(1 for b in regional if b.bins is not None) == 1
    for b in regional:
        assert b.north / 60.0 - b.height / 60.0 - 5 / 60.0 < lat < b.north / 60.0 + 5 / 60.0
    # every CONUS block the image touches is sent, empty where nothing is
    conus = [b for b in blocks if b.product_id == CONUS]
    assert len(conus) == len({b.block_number for b in conus})
    assert sum(1 for b in conus if b.bins is not None) == 1


def test_light_echo_sends_no_regional_block():
    # 15 dBZ: regional and CONUS level 1, which the display does not draw
    blocks = radar.cut(_image(600, 1200, [(38.71, -98.37, index_of(15.0))]),
                       -100.0, 40.0, STEP)
    assert [b for b in blocks if b.product_id == REG] == []
    (b,) = _with_bins(blocks, CONUS)
    assert max(b.bins) == 1


def test_a_regional_block_the_image_covers_in_part_is_not_sent():
    # the image starts at 99.9W, inside the block from 100.0W to 99.2W: that
    # block is part outside, so only the CONUS picture is sent there
    west = -99.9
    blocks = radar.cut(_image(600, 1200, [(38.71, -99.85, index_of(50.0))], west=west),
                       west, 40.0, STEP)
    assert all(b.west >= -99.2 * 60 for b in blocks if b.product_id == REG)
    (b,) = _with_bins(blocks, CONUS)
    assert max(b.bins) == 6


def test_a_bin_outside_the_image_is_conus_no_data():
    blocks = radar.cut(_image(600, 1200), -100.0, 40.0, STEP)
    assert {b.product_id for b in blocks} == {CONUS}
    assert all(b.bins is None for b in blocks)


# --- the real image ----------------------------------------------------------

CROP_WEST, CROP_NORTH = -126.0 + 6200 * STEP, 50.0 - 3600 * STEP  # 95W, 32N


def _crop():
    with open(os.path.join(DATA, "n0q_crop.png"), "rb") as f:
        return radar.decode_png(f.read())


def test_real_crop_bins_hold_the_highest_pixel_in_them():
    pixels = _crop()
    assert pixels.shape == (400, 400)
    blocks = radar.cut(pixels, CROP_WEST, CROP_NORTH, STEP)
    regional = _with_bins(blocks, REG)
    assert len(regional) > 10
    lat = CROP_NORTH - (np.arange(400) + 0.5) * STEP
    lon = CROP_WEST + (np.arange(400) + 0.5) * STEP
    checked = 0
    for b in regional[:12]:
        for i in range(nexrad.BINS):
            row, col = divmod(i, nexrad.COLS)
            n = (b.north - row * b.height / nexrad.ROWS) / 60.0
            s = n - b.height / nexrad.ROWS / 60.0
            w = (b.west + col * b.width / nexrad.COLS) / 60.0
            e = w + b.width / nexrad.COLS / 60.0
            rows = (lat < n) & (lat >= s)
            cols = (lon >= w) & (lon < e)
            assert rows.any() and cols.any()
            top = int(pixels[np.ix_(rows, cols)].max())
            assert b.bins[i] == radar.LEVELS[REG][top]
            checked += 1
    assert checked == 12 * 128
    assert max(max(b.bins) for b in regional) >= 5  # the storms are in it


def test_parse_valid_reads_the_image_time():
    with open(os.path.join(DATA, "n0q_0.json"), "rb") as f:
        assert radar.parse_valid(f.read()) == calendar.timegm((2026, 12, 3, 21, 45, 0))
    assert radar.parse_valid(b"{}") is None
    assert radar.parse_valid(b"not json") is None
    assert radar.parse_valid(b'{"meta": {"valid": 5}}') is None


# --- the PNG reader ----------------------------------------------------------


def test_sub_and_up_filters_decode():
    rng = np.random.default_rng(7)
    pixels = rng.integers(0, 256, size=(6, 9), dtype=np.uint8)
    data = png.write(pixels, filters=[0, 1, 2, 1, 2, 0])
    assert (radar.decode_png(data) == pixels).all()


def _raw_png(raw, width, height, colour=3):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(
            ">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_paeth_and_average_are_refused():
    for f in (3, 4):
        with pytest.raises(ValueError, match="Average or Paeth"):
            radar.decode_png(_raw_png(bytes([f, 1, 2]), 2, 1))


def test_a_damaged_or_foreign_png_is_refused():
    good = png.write(np.zeros((2, 2), dtype=np.uint8))
    bad = bytearray(good)
    bad[-20] ^= 0xFF  # inside the IDAT chunk
    with pytest.raises(ValueError):
        radar.decode_png(bytes(bad))
    with pytest.raises(ValueError, match="not a PNG"):
        radar.decode_png(b"<html>")
    with pytest.raises(ValueError, match="8-bit"):
        radar.decode_png(_raw_png(bytes([0, 1, 2, 3, 4, 5, 6]), 2, 1, colour=2))
