# The radar mosaic from the Iowa Environmental Mesonet's CONUS composite
# (WXNET1), cut into FIS-B NEXRAD blocks.
#
# Source: IEM's N0Q composite of the NWS WSR-88D radars, a new image every 5
# minutes (https://mesonet.agron.iastate.edu/docs/nexrad_mosaic/).  It is a
# paletted PNG, 12200 x 5400 pixels of 0.005 degrees, its north-west corner at
# 50N 126W (the world file n0q_0.wld).  Pixel value 0 is missing; value v is
# (v - 65) / 2 dBZ (IEM's raster table, rasters.php?rid=2).  n0q_0.json gives
# the current image's valid time, and the archive holds every image under
# that time, so the image fetched is always the one the time names.
#
# The picture is cut as the FIS-B decoder delivers it (stratux/nexrad.py), so
# the radar layer draws it unchanged: the bins are the regional product's
# (1.5 by 1 arcminutes) and the CONUS product's (7.5 by 5), each the highest
# reflectivity of the pixels whose centres fall in it, at the levels of
# nexrad.LEVEL_FLOORS_DBZ.  Every CONUS block the image touches is sent; a
# bin outside the image is CONUS level 0, no data.  A regional block is sent
# where the CONUS picture under it has something the display draws (level 2,
# 20 dBZ, and up), and only when the image covers it whole, so the display
# shows the fine picture wherever there is weather.  A block with nothing at
# level 1 or above is sent empty (no bins), as FIS-B sends one.
#
# Limit: IEM's missing value covers both clear air and places no radar sees,
# so an empty block here is "no echo", not proof of coverage.

import json
import struct
import zlib

import numpy as np

from fixgw.plugins.stratux import nexrad
from fixgw.plugins.wx_online import awc

BASE = "https://mesonet.agron.iastate.edu/"
CURRENT_JSON = BASE + "data/gis/images/4326/USCOMP/n0q_0.json"
ARCHIVE_PNG = BASE + "archive/data/%Y/%m/%d/GIS/uscomp/n0q_%Y%m%d%H%M.png"

# The image's geometry (n0q_0.wld).  A PNG of another size is refused: the
# geometry would be a guess.
WEST = -126.0
NORTH = 50.0
STEP = 0.005
WIDTH = 12200
HEIGHT = 5400


def dbz_of_index(index):
    """The reflectivity a pixel value stands for, or None for missing."""
    return None if index == 0 else (index - 65) / 2.0


def level_table(product_id):
    """A 256-entry pixel-value-to-level table for product_id."""
    floors = nexrad.LEVEL_FLOORS_DBZ[product_id]
    table = np.zeros(256, dtype=np.uint8)
    for v in range(1, 256):
        table[v] = int(np.searchsorted(floors, dbz_of_index(v), side="right"))
    return table


LEVELS = {p: level_table(p) for p in nexrad.PRODUCTS}


def parse_valid(json_bytes):
    """The image's valid time, UTC epoch seconds, from n0q_0.json, or None."""
    try:
        meta = json.loads(json_bytes.decode("utf-8"))["meta"]
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None
    if not isinstance(meta, dict) or not isinstance(meta.get("valid"), str):
        return None
    return awc.parse_time(meta["valid"])


def decode_png(data):
    """The pixel values (HEIGHT x WIDTH uint8) of an 8-bit paletted or grey
    PNG with no interlace, or ValueError.  Rows filtered None, Sub or Up are
    decoded; Average and Paeth are refused (IEM writes every row unfiltered,
    and a pure-numpy decoder of those two is a per-pixel loop)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    header = None
    idat = []
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        crc = data[pos + 8 + length:pos + 12 + length]
        if len(body) != length or len(crc) != 4:
            raise ValueError("truncated PNG")
        if zlib.crc32(kind + body) != struct.unpack(">I", crc)[0]:
            raise ValueError("bad CRC in %r" % kind)
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if header is None or not idat:
        raise ValueError("PNG has no IHDR or IDAT")
    width, height, depth, colour, _comp, _filt, interlace = header
    if depth != 8 or colour not in (0, 3) or interlace != 0:
        raise ValueError("PNG is not 8-bit paletted or grey without interlace")
    raw = zlib.decompress(b"".join(idat))
    if len(raw) != height * (width + 1):
        raise ValueError("PNG data is the wrong length")
    rows = np.frombuffer(raw, dtype=np.uint8).reshape(height, width + 1)
    filters = rows[:, 0]
    pixels = rows[:, 1:]
    if not filters.any():
        return pixels
    if (filters > 2).any():
        raise ValueError("PNG uses the Average or Paeth filter")
    out = np.empty_like(pixels)
    prev = np.zeros(width, dtype=np.uint8)
    for r in range(height):
        f = filters[r]
        if f == 0:
            out[r] = pixels[r]
        elif f == 1:
            out[r] = np.cumsum(pixels[r], dtype=np.uint8)
        else:
            out[r] = pixels[r] + prev
        prev = out[r]
    return out


def _group_max(a, keys, axis):
    """The maximum of a over each run of equal keys along axis, and the
    runs' keys."""
    starts = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])
    return np.maximum.reduceat(a, starts, axis=axis), keys[starts]


def regional_bins(pixels, west=WEST, north=NORTH, step=STEP):
    """(grid, row_keys, col_keys): the highest pixel value in each regional
    bin the image touches.  A bin's row key r is the arcminute of latitude
    [r, r + 1) it covers, north row first; its column key c the 1.5
    arcminutes of longitude [1.5 c, 1.5 (c + 1)), west first.  Bins are
    anchored on whole arcminutes, as the block grid is."""
    height, width = pixels.shape
    lat = north - (np.arange(height) + 0.5) * step
    lon = west + (np.arange(width) + 0.5) * step
    row_keys = np.floor(lat * 60.0).astype(np.int64)
    col_keys = np.floor(lon * 40.0).astype(np.int64)
    grid, row_keys = _group_max(pixels, row_keys, 0)
    grid, col_keys = _group_max(grid, col_keys, 1)
    return grid, row_keys, col_keys


def _tiles(grid, row_keys, col_keys, fill):
    """grid cut into blocks of 4 rows by 32 columns on the block grid: a
    block's top row key is one below a multiple of 4, its west column key a
    multiple of 32.  Cells outside grid are fill.  Returns (tiles, covered,
    north, west): tiles is (rows, cols, 4, 32), covered the same shape and
    True where grid had a cell, and north and west the first tile's top
    edge and west column, in keys."""
    top = int(row_keys[0])
    left = int(col_keys[0])
    north = -(-(top + 1) // 4) * 4
    west = (left // 32) * 32
    pad_top = north - 1 - top
    pad_left = left - west
    rows = -(-(pad_top + grid.shape[0]) // 4) * 4
    cols = -(-(pad_left + grid.shape[1]) // 32) * 32
    tiles = np.full((rows, cols), fill, dtype=grid.dtype)
    covered = np.zeros((rows, cols), dtype=bool)
    tiles[pad_top:pad_top + grid.shape[0], pad_left:pad_left + grid.shape[1]] = grid
    covered[pad_top:pad_top + grid.shape[0], pad_left:pad_left + grid.shape[1]] = True

    def split(a):
        return a.reshape(rows // 4, 4, cols // 32, 32).swapaxes(1, 2)

    return split(tiles), split(covered), north, west


def _block(product_id, scale, north_m, west_m, bins):
    """A nexrad.Block for the block whose north-west corner is north_m,
    west_m (arcminutes), placed by nexrad.block_location as a decoded one
    is.  None below the equator or at 60N and above, which FIS-B does not
    send either."""
    row = north_m // nexrad.BLOCK_HEIGHT - 1
    col = (west_m // nexrad.BLOCK_WIDTH) % nexrad.BLOCKS_PER_RING
    number = row * nexrad.BLOCKS_PER_RING + col
    where = nexrad.block_location(number, scale) if row >= 0 else None
    if where is None:
        return None
    north, west, height, width = where
    return nexrad.Block(product_id, number, scale, north, west, height, width, bins)


def _bins(levels):
    """The bins of a 4 x 32 level tile, or None (an empty block) when no bin
    is at level 1 or above."""
    if not levels.any():
        return None
    return levels.astype(np.uint8).tobytes()


def cut(pixels, west=WEST, north=NORTH, step=STEP):
    """The image's FIS-B blocks: [nexrad.Block], CONUS (scale 1) then
    regional (scale 0)."""
    grid, rk, ck = regional_bins(pixels, west, north, step)
    # CONUS bins are 5 x 5 regional bins, on whole multiples of 5 keys
    cgrid, crk = _group_max(grid, rk // 5, 0)
    cgrid, cck = _group_max(cgrid, ck // 5, 1)
    clevels = LEVELS[nexrad.PRODUCT_CONUS][cgrid]
    blocks = []

    ctiles, ccovered, cnorth, cwest = _tiles(clevels, crk, cck, 0)
    for i, j in zip(*np.nonzero(ccovered.any(axis=(2, 3)))):
        # a CONUS bin is 5 arcminutes tall and 7.5 wide: a block's north edge
        # is 5 * key, its west 7.5 * key
        north_m = (cnorth - 4 * int(i)) * 5
        west_m = int((cwest + 32 * int(j)) * 7.5)
        b = _block(nexrad.PRODUCT_CONUS, 1, north_m, west_m, _bins(ctiles[i, j]))
        if b is not None:
            blocks.append(b)

    # the CONUS level under each regional bin: where the display would draw
    # the coarse picture, send the fine one
    under = clevels[(crk[0] - rk // 5)[:, None], (ck // 5 - cck[0])[None, :]]
    rlevels = LEVELS[nexrad.PRODUCT_REGIONAL][grid]
    rtiles, rcovered, rnorth, rwest = _tiles(rlevels, rk, ck, 0)
    drawn = _tiles((under >= 2).astype(np.uint8), rk, ck, 0)[0]
    send = rcovered.all(axis=(2, 3)) & drawn.any(axis=(2, 3))
    for i, j in zip(*np.nonzero(send)):
        north_m = rnorth - 4 * int(i)
        west_m = int((rwest + 32 * int(j)) * 1.5)
        b = _block(nexrad.PRODUCT_REGIONAL, 0, north_m, west_m, _bins(rtiles[i, j]))
        if b is not None:
            blocks.append(b)
    return blocks
